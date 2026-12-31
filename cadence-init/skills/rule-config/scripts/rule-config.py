#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rule-config — 受管生命周期配置脚本（骨架，Task 4）。

本文件实现 CLI 两阶段（dry-run / apply）、报告 schema、备份、原子写、
decisions 校验与全局备份屏障。S1-S10 的实际发布逻辑（merge/replace/create）
由后续 Task（5-9）逐步填充；当前 compute_plan 只做只读探测，step_* 执行
函数为桩（pass / raise NotImplementedError），但保证：

  * CLI / dry-run / apply 两阶段可运行；
  * 报告按冻结 schema 写出；
  * decisions 校验（缺失/未知/重复/过期）在普通模式有冲突时强制执行；
  * 全局备份屏障：任一 backup_file 失败 → 终止零发布；
  * PyYAML 缺失 → 构造 failed 报告后退出码 77。

退出码：0=success/degraded，1=failed，2=usage，77=missing-yaml。
"""

from __future__ import annotations

import argparse
import difflib
import itertools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, NamedTuple, Optional

# 共享合并库与脚本同目录；skill 以目录为安装单元，直接加入 sys.path。
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
from cadence_merge import normalize_title, split_blocks  # noqa: E402
import cadence_state  # noqa: E402

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # 仍可解析 CLI，输出帮助或带实际动作的缺依赖回执。


# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# step name 约定（Task 3 it-budget 断言 s8_codegraph elapsed_ms 对齐）。
STEP_DETECT = "s1_detect"
STEP_OMP_BRIDGE = "s11_omp_bridge"
STEP_TEMPLATES = "s2_locate_templates"
STEP_RULES_FILES = "s3_rules_files"
STEP_ENTRY_FILES = "s4_entry_files"
STEP_SCAFFOLD = "s5_scaffold"
STEP_GITIGNORE = "s6_gitignore"
STEP_OPENSPEC_CONFIG = "s7_openspec_config"
STEP_CODEGRAPH = "s8_codegraph"
STEP_PERMISSION_GATE = "s9_permission_gate"
STEP_CODEX_INLINE = "s10_codex_inline"

# 所有步骤的固定顺序（compute_plan 与执行阶段共用）。
STEP_ORDER = (
    STEP_DETECT,
    STEP_TEMPLATES,
    STEP_RULES_FILES,
    STEP_ENTRY_FILES,
    STEP_SCAFFOLD,
    STEP_GITIGNORE,
    STEP_OPENSPEC_CONFIG,
    STEP_CODEGRAPH,
    STEP_PERMISSION_GATE,
    STEP_CODEX_INLINE,
    STEP_OMP_BRIDGE,
)

# ---------------------------------------------------------------------------
# L0/L1 受管区块标记与版本常量（Task 6）
# ---------------------------------------------------------------------------

# L0 受管区块标记：版本化注释对，用于在入口文件中圈定 cadence-managed 内容。
# 与 references/rules/agent-routing-kernel.md 首尾标记逐字一致（由 Task 2 单测
# 锁定 L0_SOURCE 全文）。当前版本和可迁移的旧版本集中管理，避免升级时
# 漏检历史区块。
L0_CURRENT_VERSION = "v7"
L0_OLD_VERSIONS = ["v6", "v5", "v4", "v3", "v2", "v1", "v0"]
L0_BEGIN = f"<!-- cadence-managed:openspec-superpowers-routing:{L0_CURRENT_VERSION}:start -->"
L0_END = f"<!-- cadence-managed:openspec-superpowers-routing:{L0_CURRENT_VERSION}:end -->"

# Skill 默认产物路径在本项目中的强制覆盖表。该文本是单一事实源，必须与
# references/rules/agent-routing-kernel.md 和 document-storage.md 中的表逐字一致。
ARTIFACT_PATH_OVERRIDE_TABLE = (
    "| Skill 默认路径 | 本项目强制路径 |\n"
    "|---|---|\n"
    "| `docs/superpowers/specs/`（design/spec） | `cadence/designs/` |\n"
    "| `docs/superpowers/plans/`（plan） | `cadence/plans/` |"
)

# 历史正文共用同一类标记；标记只定位版本号，完整内容用于识别与分类。
L1_MARKER_PREFIX = "<!-- cadence-framework-rule:openspec-superpowers-workflow:"
L1_V1_MARKER = L1_MARKER_PREFIX + "v1 -->"

# L1 规则文件名（走独立分支，**不**进入 merge_markdown 章节合并）。
L1_RULE_FILENAME = "openspec-superpowers-workflow.md"

# S3 普通规则文件清单（4 个，不含 L1_RULE_FILENAME、L0 kernel、
# code-usage/code-reading 双来源模板与可选 Playwright）。
ORDINARY_RULE_FILES = (
    "language.md",
    "document-storage.md",
    "markdown-format.md",
    "mcp-servers.md",
)
# code-usage 按最终项目类型单选规范源，但项目落地名始终固定为 code-usage.md。
CODE_USAGE_SOURCE_MAP = {
    "coding": "code-usage-coding.md",
    "non-coding": "code-usage-noncoding.md",
}
CODE_USAGE_TARGET = "code-usage.md"
CODE_USAGE_LEGACY_FILES = ("code-usage-coding.md", "code-usage-noncoding.md")
# Playwright 规则文件（显式启用或目标已存在时处理）。
PLAYWRIGHT_RULE_FILE = "playwright.md"

# code-reading 按最终项目类型单选规范源，但项目落地名始终固定为 code-reading.md。
CODE_READING_SOURCE_MAP = {
    "coding": "code-reading-coding.md",
    "non-coding": "code-reading-noncoding.md",
}
CODE_READING_TARGET = "code-reading.md"

# NC-03 项目补充标记：合并协议保留字。注入与项目独有行过滤共用此常量；
# 重跑时过滤必须排除标记行自身，保证 merge(t, merge(t, x)) == merge(t, x)（重跑幂等）。
PROJECT_SUPPLEMENT_MARKER = "**项目补充**"

# S5 目录结构创建（SKILL.md 第 5 步）：cadence/ 下 17 个子目录（含
# project-rules/examples 与 cache）。逐字对齐 SKILL.md mkdir 块展开后的目录名。
# project-rules 下含 examples 子目录，用 "project-rules/examples" 表示。
CADENCE_DIRS = (
    "prds",
    "analysis",
    "analysis-docs",
    "docs",
    "designs",
    "designs-reviews",
    "plans",
    "readmes",
    "modaos",
    "models",
    "architecture",
    "notes",
    "logs",
    "reports",
    "project-rules",
    "project-rules/examples",
    "cache",
)

# S6 历史产物迁移检测清单（SKILL.md 第 6 步检测块）：16 个精确目录名。
# 这些是 .claude/ 下的旧产物目录，普通模式下按 HM 表迁移到 cadence/。
# 注意：与 CADENCE_DIRS 的差异在于 project-rules/examples 拆出后历史清单为 16 个
# （历史清单不含 project-rules/examples 子目录，project-rules 整目录作为一项）。
HISTORY_DIRS = (
    "prds",
    "analysis",
    "analysis-docs",
    "docs",
    "designs",
    "designs-reviews",
    "plans",
    "readmes",
    "modaos",
    "models",
    "architecture",
    "notes",
    "logs",
    "reports",
    "project-rules",
    "cache",
)

# S6 历史迁移禁止目录（SKILL.md 第 6 步「禁止迁移」清单）：即便存在也不迁移。
HISTORY_FORBIDDEN_DIRS = ("rules", "commands", "skills")

# .gitignore 追加行与注释（S7/S9）。
GITIGNORE_CADENCE_LINE = "cadence/"
GITIGNORE_CADENCE_COMMENT = "# Cadence 产物目录"
GITIGNORE_CODEGRAPH_LINE = ".codegraph/"
GITIGNORE_CODEGRAPH_COMMENT = "# CodeGraph 本地索引"

# S8 CodeGraph：.codex/config.toml 追加的 MCP 服务区块（逐字常量）。
# 简报明文：CODEX_MCP_BLOCK toml 文本 =
#   [mcp_servers.codegraph]\ncommand = "codegraph"\nargs = ["serve", "--mcp"]
# 用三引号逐行书写以保持可读；末尾含一个换行，确保追加到既有 toml 时与上文分隔。
CODEX_MCP_BLOCK = (
    '[mcp_servers.codegraph]\n'
    'command = "codegraph"\n'
    'args = ["serve", "--mcp"]\n'
)

# S8 CodeGraph：.mcp.json（Claude Code MCP 配置）兜底合并写入的 codegraph 条目。
# 与 references 对齐：command="codegraph"、args=["serve","--mcp"]。
# has_codegraph_mcp_mcpjson 据此键存在性判定配置是否齐全。
MCPJSON_CODEGRAPH_ENTRY = {
    "command": "codegraph",
    "args": ["serve", "--mcp"],
}


# skill 自包含唯一定位基准：脚本自身所在 skill 目录（软链经 resolve 解析到真实仓库）。
SKILL_DIR = Path(__file__).resolve().parent.parent


def _load_reference(name: str) -> str:
    """从 skill 目录下的 references/<name> 加载文本（加载失败返回空串）。"""
    target = SKILL_DIR / "references" / name
    try:
        return target.read_text(encoding="utf-8")
    except OSError:
        return ""


# 保存主历史中出现过的完整 L1 正文（v1 长文/简版/带 frontmatter 版与 v2 基线）。
# 历史识别按单个版本模板在原位置认领框架行，不使用全部历史行的全局并集。
KNOWN_L1_VERSIONS = {
    path.stem: path.read_text(encoding="utf-8")
    for path in (SKILL_DIR / "references/rules/l1-history").glob("*.md")
}

# v0 没有可验证的真实历史源，仍以成对标记兼容升级。
L0_OLD_SOURCES = {
    "v6": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v6.md"),
    "v5": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v5.md"),
    "v4": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v4.md"),
    "v3": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v3.md"),
    "v2": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v2.md"),
    "v1": _load_reference(Path("rules") / "l0-history" / "agent-routing-kernel-v1.md"),
}


# ---------------------------------------------------------------------------
# BASE 入口文本常量（Task 6）：入口不存在时创建的基础文本（含文件说明 + ## 强制规则 骨架）
# 模板来源：现行 SKILL.md 的 CLAUDE.md / AGENTS.md 模板章节（见 SKILL.md 行 205+、256+）。
# L0 受管区块由 step_s4_entry_files 在首个 ## 强制规则 前插入；项目配置仅维护
# 产物自动提交开关；规则 2 摘要行按项目类型选择文本。
# ---------------------------------------------------------------------------

# 规则 2（代码使用规则）摘要行：按项目类型选择文本（Coding → 遵循 TDD；非 Coding → 非必要不编写）。
RULE2_TEXT_CODING = "- **遵循 TDD 和代码规范** → 详见 `.claude/rules/code-usage.md`"
RULE2_TEXT_NONCODING = "- **非必要不编写代码** → 详见 `.claude/rules/code-usage.md`"
RULE7_TEXT_CODING = "- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`"
RULE7_TEXT_NONCODING = "- **文档阅读遵循结构化定向原则** → 详见 `.claude/rules/code-reading.md`"

# 规则 6（项目个性化规则）摘要多行块：CLAUDE.md 与 AGENTS.md 文本略有不同，按入口选择。
# 规则 6 正文按入口选择；规范化阶段通过 CANONICAL_RULES 的路径 marker 识别。
RULE6_BLOCK_CLAUDE = (
    "### 6. 项目个性化规则（强制规则）\n"
    "- **用户自定义规则只能存放在 `cadence/project-rules/` 目录**\n"
    "- **禁止修改 `.claude/rules/` 下的 7 个框架规则文件**\n"
    "- 用户覆盖写入 `.claude/rules/user-<框架文件名>.md`\n"
    "- 详见 `cadence/project-rules/README.md`"
)
RULE6_BLOCK_AGENTS = (
    "### 6. 项目个性化规则\n"
    "- **用户自定义规则只能存放在 `cadence/project-rules/` 目录**\n"
    "- **禁止修改 `.claude/rules/` 下的 7 个框架规则文件**\n"
    "- 用户覆盖写入 `.claude/rules/user-<框架文件名>.md`\n"
    "- 详见 `cadence/project-rules/README.md`"
)
RULE6_BLOCK_CLAUDE_BODY = "\n".join(RULE6_BLOCK_CLAUDE.splitlines()[1:])
RULE6_BLOCK_AGENTS_BODY = "\n".join(RULE6_BLOCK_AGENTS.splitlines()[1:])

RETIRED_RULE_FILES: list[str] = ["serena-usage.md"]
RETIRED_ENTRY_LINES: set[str] = {
    "- 禁止在 `rules/` 目录中添加用户自定义规则",
    "- 禁止直接修改 `rules/` 目录下的框架内置规则文件",
    "- 禁止在 `.claude/rules/` 目录中添加用户自定义规则",
    "- 禁止直接修改 `.claude/rules/` 目录下的框架内置规则文件",
    "- **禁止**在 `.claude/rules/` 目录中添加用户自定义规则",
    "- **禁止**直接修改 `.claude/rules/` 目录下的框架内置规则文件",
    "- **各 MCP 工具及相关自动化工具的使用必须遵循项目规范** → 详见 `.claude/rules/mcp-servers.md`",
}
USER_OVERRIDE_MARKER = "> **用户覆盖（优先级高于上方框架条目，rule-config 保留）**"

# 权威规则清单。每项依次为身份 marker、标题、CLAUDE.md 正文和 AGENTS.md 正文。
# 规则 2 的占位符在渲染时按 project_type 替换；规则 6 的正文复用既有块。
CANONICAL_RULES: list[tuple[tuple[str, ...], str, str, str]] = [
    (("language.md",), "语言规则",
     "- **必须使用中文回答** → 详见 `.claude/rules/language.md`",
     "- **必须使用中文回答** → 详见 `.claude/rules/language.md`"),
    (("code-usage.md",), "代码使用规则", "{RULE2}", "{RULE2}"),
    (("document-storage.md",), "文档存储规则",
     "- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`",
     "- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`"),
    (("markdown-format.md",), "Markdown 格式规则",
     "- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`",
     "- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`"),
    (("mcp-servers.md",), "MCP Server 使用规则",
     "- **各 MCP 工具的使用规范** → 详见 `.claude/rules/mcp-servers.md`",
     "- **各 MCP 工具及相关自动化工具的使用必须遵循项目规范** → 详见 `.claude/rules/mcp-servers.md`"),
    (("cadence/project-rules/",), "项目个性化规则",
     RULE6_BLOCK_CLAUDE_BODY, RULE6_BLOCK_AGENTS_BODY),
    ((CODE_READING_TARGET,), "代码阅读规则",
     "{RULE7}",
     "{RULE7}"),
]

CANONICAL_RULE_PLAYWRIGHT = (
    ("playwright.md",), "Playwright CLI 使用规则",
    "- **浏览器自动化工具必须遵循项目规范** → 详见 `.claude/rules/playwright.md`",
    "- **浏览器自动化工具必须遵循项目规范** → 详见 `.claude/rules/playwright.md`",
)


def _canonical_rules_for(existing_rule_files: set[str]) -> list:
    """返回目标项目适用的有序权威规则清单。"""
    rules = list(CANONICAL_RULES)
    if "playwright.md" in existing_rule_files:
        rules.append(CANONICAL_RULE_PLAYWRIGHT)
    return rules


def render_mandatory_section(entry_name: str, project_type: str,
                            existing_rule_files: set[str]) -> str:
    """根据权威清单渲染入口文件的 ``## 强制规则`` 章节。"""
    lines = [
        "## 强制规则",
        "",
        "> **🔴 必须遵守 - 无例外**",
        "> 详细规则见 `.claude/rules/` 目录下的各规则文件。",
        "> 用户自定义规则见 `cadence/project-rules/` 目录。",
        "",
    ]
    for number, (_markers, title, claude_text, agents_text) in enumerate(
        _canonical_rules_for(existing_rule_files), 1
    ):
        body = claude_text if entry_name == "CLAUDE.md" else agents_text
        if body == "{RULE2}":
            body = RULE2_TEXT_CODING if project_type == "coding" else RULE2_TEXT_NONCODING
        elif body == "{RULE7}":
            body = RULE7_TEXT_CODING if project_type == "coding" else RULE7_TEXT_NONCODING
        # 规则标题由 CANONICAL_RULES 统一提供；入口差异只体现在正文。
        lines.extend([f"### {number}. {title}", *body.splitlines(), ""])
    return "\n".join(lines)


_CLAUDE_HEADER = """# CLAUDE.md

本文件为 Claude Code (claude.ai/code) 在此仓库中工作提供指导。"""
_AGENTS_DEFAULT_ROLE_HEADING = "## 默认角色"
_AGENTS_CODING_ROLE_LINE = (
    "- **Coding 项目**：默认角色为**谨慎执行者**，优先阅读 issue、现有代码和约束，"
    "再按要求实施、验证并汇报结果。"
)
_AGENTS_LEGACY_CODING_ROLE_LINE = (
    "- **Coding 项目**：默认角色为**谨慎执行者**，优先阅读 issue、现有代码和约束，"
    "再按指令完成实现、验证与结果汇报。"
)
_AGENTS_HEADER = f"""# AGENTS.md

本文件为 Codex 及其他 AI Agents 在此仓库中工作提供指导。

{_AGENTS_DEFAULT_ROLE_HEADING}

{_AGENTS_CODING_ROLE_LINE}
- **非 Coding 项目**：默认遵循文档、配置、规则维护职责，非必要不编写代码。"""


def render_base_entry(entry_name: str, project_type: str,
                      existing_rule_files: set[str]) -> str:
    """渲染入口不存在时使用的基础文本。"""
    header = _CLAUDE_HEADER if entry_name == "CLAUDE.md" else _AGENTS_HEADER
    return header + "\n\n" + render_mandatory_section(
        entry_name, project_type, existing_rule_files
    )


# 兼容既有引用点：默认非 Coding、无条件规则文件时的 BASE 文本。
BASE_CLAUDE_MD = render_base_entry("CLAUDE.md", "non-coding", set())
BASE_AGENTS_MD = render_base_entry("AGENTS.md", "non-coding", set())

# 决策枚举：规则文件/L0/L1 冲突 replace|keep；OpenSpec rules.apply 冲突 remove_apply|keep。
DECISION_REPLACE = "replace"
DECISION_KEEP = "keep"
DECISION_REMOVE_APPLY = "remove_apply"

# 有界源码扫描剪枝目录清单（与 SKILL.md find 块一致；由 harness
# assert_bounded_source_scan_contract 核对）。
PRUNE_DIRS = [
    ".git",
    ".claude",
    ".claude-plugin",
    ".codex",
    ".pi",
    ".kimi-code",
    ".omp",
    ".codegraph",
    "cadence-init",
    "Cadence-skills",
    "node_modules",
    "vendor",
    "venv",
    ".venv",
    "env",
    ".env",
    "dist",
    "build",
    "coverage",
    ".next",
    "target",
    "__pycache__",
]

# 受支持的应用源码扩展名（detect_project 用；13 个，逐字对齐 SKILL.md find 块
# `*.java *.js *.ts *.py *.go *.php *.rs *.rb *.swift *.kt *.c *.cpp *.cs`）。
# 以带点后缀形式存储，便于 fname.endswith(SOURCE_EXTS) 一次判定。
SOURCE_EXTS = (
    ".java", ".js", ".ts", ".py", ".go", ".php", ".rs",
    ".rb", ".swift", ".kt", ".c", ".cpp", ".cs",
)

# S2 locate_templates 完备校验所需文件清单（rules/ 六件套与 openspec 配置）。
TEMPLATE_REQUIRED = (
    "agent-routing-kernel.md",
    "language.md",
    "openspec-superpowers-workflow.md",
    "document-storage.md",
    "code-reading-coding.md",
    "code-reading-noncoding.md",
)

# 全局 T0：main() 入口第一行记录（budget_seconds_excluding_codegraph 基准）。
T0: float = time.monotonic()


# ---------------------------------------------------------------------------
# 异常类型（Task 2 §5 契约：继承 OSError 以兼容 assertRaises(OSError)）
# ---------------------------------------------------------------------------


class UsageError(Exception):
    """命令行用法错误（退出码 2）。"""


class PublishError(OSError):
    """原子发布失败（目标文件保持不变）。"""


class BackupError(OSError):
    """备份失败（屏障终止零发布）。"""


class TemplateError(OSError):
    """模板定位失败（skill 目录必备模板缺失 → 终止并列缺失）。S2 locate_templates 用。"""


# ---------------------------------------------------------------------------
# Intents：用户意图（Task 4 接口契约）
# ---------------------------------------------------------------------------


class Intents(NamedTuple):
    """用户意图参数集合。"""

    no_interrupt: bool
    project_type: Optional[str]
    ignore_cadence: bool
    enable_playwright: bool
    enable_codegraph: bool
    decisions: Optional[Path]
    # defer_codegraph_index：仅配置 CodeGraph MCP，索引构建延后到调用方后续阶段。
    # 默认 False（不改变既有行为）；追加在末尾并带默认值，旧构造方式保持有效。
    defer_codegraph_index: bool = False


# ---------------------------------------------------------------------------
# 报告构造（冻结 schema）
# ---------------------------------------------------------------------------


# I-4：冻结 schema 仅允许 overall ∈ {ok, degraded, fail}；执行异常统一落 fail。
# failure.file 必须含实际失败文件路径——从异常上下文尽力提取：
# 优先异常属性（file/filename/path），其次异常消息中的已知受管文件路径，
# 兜底为失败步骤标识（不得为 None）。
_FAILURE_PATH_RE = re.compile(
    r"(openspec/config\.yaml|\.claude/rules/[\w.-]+\.md|CLAUDE\.md|AGENTS\.md|"
    r"\.mcp\.json|\.codex/config\.toml|\.gitignore)"
)


def _extract_failure_file(exc: BaseException, step_name: Optional[str]) -> str:
    """从异常上下文提取实际失败文件路径（I-4：failure.file 不得为 None）。"""
    for attr in ("file", "filename", "path"):
        val = getattr(exc, attr, None)
        if isinstance(val, (str, Path)) and str(val):
            return str(val)
    match = _FAILURE_PATH_RE.search(str(exc))
    if match:
        return match.group(1)
    # 兜底：至少给出失败步骤标识（如 s2_locate_templates），不为 None。
    return step_name or "<unknown>"


def build_report(mode: str, project_root: Path) -> dict:
    """构造初始报告骨架（overall/fields 占位，steps 待填充）。"""
    return {
        "overall": "ok",
        "mode": mode,
        "project_root": str(project_root),
        "project_type": None,
        "budget_seconds_excluding_codegraph": None,
        "steps": [],
        "conflicts": [],
        "warnings": [],
        "backups": [],
        "hints": {"next": "project-rules-examples"},
        "failure": None,
    }


def write_report(path: Path, report: dict) -> None:
    """将报告以 JSON 写入 path（先建父目录）。"""
    ensure_parent(path)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# 纯函数：路径校验 / 父目录 / sha256 / 备份 / 原子写
# ---------------------------------------------------------------------------


def ensure_parent(path: Path) -> None:
    """确保 path 的父目录存在（parents=True, exist_ok=True）。"""
    path.parent.mkdir(parents=True, exist_ok=True)


def validate_external_path(p: Path, root: Path) -> None:
    """验证 p 为合法的「外部输入」路径：必须位于 root 之外。

    用途：decisions 等用户提供的全局输入文件应位于项目根之外（不污染项目）；
    当 p 位于 root 之内时触发 UsageError（契约：根内→UsageError）。
    根外路径（合法外部输入）静默通过。
    """
    try:
        root_resolved = root.resolve()
        p_resolved = p.resolve()
    except OSError as exc:
        raise UsageError(f"无法解析路径：{p}（{exc}）") from exc
    try:
        p_resolved.relative_to(root_resolved)
    except ValueError:
        # 位于 root 之外 → 合法外部输入，通过
        return
    # 落在 root 之内 → 触发 UsageError
    raise UsageError(f"路径 {p} 位于项目根 {root} 之内（外部输入必须位于根外）")


def sha256_file(path: Path) -> str:
    """计算文件 sha256 十六进制摘要。"""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_legacy_gitignore(legacy_dir: Path) -> None:
    """确保 cadence/legacy/.gitignore 为 * + !.gitignore；缺失/损坏则修复。"""
    gi = legacy_dir / ".gitignore"
    expected = "*\n!.gitignore\n"
    try:
        current = gi.read_text(encoding="utf-8") if gi.exists() else None
    except OSError as exc:
        raise BackupError(f"无法检查归档忽略文件：{gi}（{exc}）") from exc
    if current == expected:
        return
    try:
        legacy_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(gi, expected)
    except OSError as exc:
        raise BackupError(f"无法写入归档忽略文件：{gi}（{exc}）") from exc


def backup_file(path: Path, root: Path) -> Path:
    """复制原文件到 cadence/legacy/<时间戳[-N]>/<相对 root 路径>。

    原位文件不动；归档复制失败抛 BackupError。同秒冲突在时间戳目录后追加 -2/-3。
    每次归档前验证/修复 .gitignore。
    """
    legacy_root = root / "cadence" / "legacy"
    _ensure_legacy_gitignore(legacy_root)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    try:
        rel = path.relative_to(root)
    except ValueError as exc:
        raise BackupError(f"归档目标不在项目根目录内：{path}（root={root}）") from exc
    dest_dir = legacy_root / stamp / rel.parent
    seq = 2
    while dest_dir.exists():
        dest_dir = legacy_root / f"{stamp}-{seq}" / rel.parent
        seq += 1
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        backup_path = dest_dir / path.name
        shutil.copy2(path, backup_path)
    except OSError as exc:
        raise BackupError(f"归档失败：{path} -> {dest_dir / path.name}（{exc}）") from exc
    return backup_path


def atomic_write(path: Path, content) -> None:
    """原子写入：同目录 tempfile + os.replace。

    先 ensure_parent；同目录 mkstemp 写入后 os.replace；任一步异常 → 删临时
    文件并抛 PublishError，目标文件不变。
    """
    ensure_parent(path)
    if isinstance(content, str):
        data = content.encode("utf-8")
    elif isinstance(content, bytes):
        data = content
    else:
        data = str(content).encode("utf-8")
    fd = None
    tmp_path: Optional[Path] = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".cadence-atomic-")
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except OSError as exc:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise PublishError(f"原子写入失败：{path}（{exc}）") from exc


def ensure_gitignore_line(root: Path, line: str, comment: str,
                          report: Optional[dict] = None) -> str:
    """行级幂等追加一行到 root/.gitignore（S7/S9）。

    语义（与 SKILL.md `grep -qxF '...' || printf ...` 等价）：
      * 若 .gitignore 已含**完整匹配**的 line 行（grep -qxF 语义：整行精确相等），
        则不重复追加，返回 'skipped'；
      * 否则在文件末尾追加 `\n<comment>\n<line>\n`，返回 'added'。
      * .gitignore 不存在时创建（含父目录），写入 `<comment>\n<line>\n`，返回 'added'。

    幂等：重复调用同一 (line) 不会产生重复行；comment 仅在首次追加时写入。
    "line" 为空时直接返回 'skipped'（防御）。
    """
    if not line:
        return "skipped"
    gi = root / ".gitignore"
    # 行级精确匹配判断（等价 grep -qxF）：按整行精确相等比较（仅规范化行尾 CR）。
    if gi.is_file():
        try:
            existing = gi.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise PublishError(f"无法读取 .gitignore（{exc}）；拒绝覆盖") from exc
        for raw in existing.splitlines():
            if raw.rstrip("\r") == line:
                return "skipped"
        # 追加：comment + line；写前归档
        if report is not None:
            try:
                backup_path = backup_file(gi, root)
            except BackupError as exc:
                raise PublishError(f".gitignore 写入前备份失败：{exc}") from exc
            report.setdefault("backups", []).append({
                "file": str(gi), "backup": str(backup_path),
            })
        ensure_parent(gi)
        atomic_write(gi, existing.rstrip("\n") + "\n\n" + comment + "\n" + line + "\n")
        return "added"
    # 不存在 → 创建
    ensure_parent(gi)
    atomic_write(gi, comment + "\n" + line + "\n")
    return "added"


# ---------------------------------------------------------------------------
# S8 CodeGraph：MCP 配置探测纯函数（Task 9）
# ---------------------------------------------------------------------------
# has_codegraph_mcp_mcpjson / has_codegraph_mcp_codex 判定双 MCP 配置是否齐全。
# install 后再核验、仅补仍缺失方时调用。语义：
#   * .mcp.json：解析 JSON，顶层含 mcpServers.codegraph 键即视为齐全（不校 args 值，
#     因为 codegraph install 写入的 args=["mcp"] 与脚本兜底 args=["serve","--mcp"]
#     均合法——只要 codegraph 条目存在即代表 MCP 已注册）。
#   * .codex/config.toml：文本含 [mcp_servers.codegraph] 区块头即视为齐全
#    （toml 无标准库；按区块头存在性判定，与 install 写入格式兼容）。


def has_codegraph_mcp_mcpjson(root: Path) -> bool:
    """判定 root/.mcp.json 是否已注册 codegraph MCP 条目。

    解析 JSON；顶层 dict 含 mcpServers.codegraph 即 True。文件缺失/不可解析/
    结构非 dict/无该键均返回 False（配置缺失，需补写）。
    """
    mcp_path = root / ".mcp.json"
    raw = _safe_read(mcp_path)
    if not raw:
        return False
    try:
        doc = json.loads(raw)
    except (ValueError, TypeError):
        return False
    if not isinstance(doc, dict):
        return False
    servers = doc.get("mcpServers")
    if not isinstance(servers, dict):
        return False
    return "codegraph" in servers


def has_codegraph_mcp_codex(root: Path) -> bool:
    """判定 root/.codex/config.toml 是否已注册 codegraph MCP 区块。

    按文本含 `[mcp_servers.codegraph]` 区块头判定（与 install 写入格式兼容）。
    文件缺失/不含该区块头均返回 False（配置缺失，需补写）。
    """
    toml_path = root / ".codex" / "config.toml"
    raw = _safe_read(toml_path)
    if not raw:
        return False
    return "[mcp_servers.codegraph]" in raw


# ---------------------------------------------------------------------------
# 规则工具元数据（permission-gate-projection / D1：受管注释区三字段）
# ---------------------------------------------------------------------------

TOOL_METADATA_BEGIN = "<!-- cadence-tools:start -->"
TOOL_METADATA_END = "<!-- cadence-tools:end -->"


def parse_tool_metadata(text: str) -> list:
    """解析规则模板受管注释区的工具元数据（preferred/fallback/when）。

    元数据与规则人话正文同源同义；返回条目字典列表；无标记区、YAML 不可
    解析或结构不符时返回 []（保守：不产生任何拦截，no-interrupt 同语义）。
    """
    begin = text.find(TOOL_METADATA_BEGIN)
    end = text.find(TOOL_METADATA_END)
    if begin == -1 or end == -1 or end < begin:
        return []
    inner = text[begin + len(TOOL_METADATA_BEGIN):end]
    try:
        doc = yaml.safe_load(inner)
    except yaml.YAMLError:
        return []
    if not isinstance(doc, dict):
        return []
    entries = doc.get("cadence-tools")
    if not isinstance(entries, list):
        return []
    result: list = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        preferred = entry.get("preferred")
        fallback = entry.get("fallback")
        when = entry.get("when")
        if (not isinstance(preferred, list) or not preferred
                or not isinstance(fallback, list) or not fallback
                or not isinstance(when, str) or not when.strip()):
            continue
        result.append({
            "preferred": [str(item) for item in preferred],
            "fallback": [str(item) for item in fallback],
            "when": when.strip(),
        })
    return result


# ---------------------------------------------------------------------------
# when 条件评估与项目上下文（Task 4）
# ---------------------------------------------------------------------------


def has_context7_mcp(root: Path) -> bool:
    """判定 root 是否已配置 Context7 MCP。

    .mcp.json 顶层 mcpServers 含 context7 键，或 .codex/config.toml 含
    [mcp_servers.context7] 区块头，即视为已配置（与 codegraph 双探测同构）。
    """
    raw = _safe_read(root / ".mcp.json")
    if raw:
        try:
            doc = json.loads(raw)
        except (ValueError, TypeError):
            doc = None
        if (isinstance(doc, dict)
                and isinstance(doc.get("mcpServers"), dict)
                and "context7" in doc["mcpServers"]):
            return True
    toml_raw = _safe_read(root / ".codex" / "config.toml")
    return bool(toml_raw and "[mcp_servers.context7]" in toml_raw)


def build_gate_context(root: Path, project_type: str) -> dict:
    """构建 when 条件求值上下文（apply 预览与 verify 重算共用，保证同源）。"""
    return {
        "project_type": project_type,
        "codegraph_enabled": (
            (root / ".codegraph").is_dir()
            or has_codegraph_mcp_mcpjson(root)
            or has_codegraph_mcp_codex(root)
        ),
        "context7_configured": has_context7_mcp(root),
    }


def evaluate_when(condition: str, ctx: dict) -> bool:
    """评估元数据 when 条件：原子以 AND 连接；未知原子保守判 False。

    原子集：project_type=coding、project_type=non-coding、codegraph_enabled、
    context7_configured。新增原子必须同步扩展本函数（本期仅这四个）。
    """
    if not condition or not condition.strip():
        return False
    for atom in re.split(r"\s+AND\s+|\s+and\s+", condition.strip()):
        atom = atom.strip()
        if not atom:
            return False
        if atom == "project_type=coding":
            ok = ctx.get("project_type") == "coding"
        elif atom == "project_type=non-coding":
            ok = ctx.get("project_type") == "non-coding"
        elif atom == "codegraph_enabled":
            ok = bool(ctx.get("codegraph_enabled"))
        elif atom == "context7_configured":
            ok = bool(ctx.get("context7_configured"))
        else:
            ok = False  # 未知原子：保守不成立，不产生拦截
        if not ok:
            return False
    return True


def _bare_tool_name(rule: str) -> str:
    """提取权限规则的裸工具名：`Bash(grep:*)` → `Bash`；`Grep` → `Grep`。"""
    return rule.split("(", 1)[0].strip()


def render_deny_reason(source_name: str, entry: dict) -> str:
    """从元数据条目渲染优先级链文本（D3：与拦截集合同源，规则改→链文本同步变）。

    单行文本；按全角序号列出 preferred（首选→次选），给出兜底出口与
    逃逸提示结尾（Bash 域即 CADENCE_BYPASS=1 前缀绕开；裸工具域全量
    放行属切片 2，本期机制不读环境变量）。链文本常驻两处：deny 区块
    惰性条目（/permissions 面板可读）与规则正文（.claude/rules/ 正文 +
    AGENTS.md 内联链行）——deny 拦截本身是 Claude Code 通用文案，模型
    从上下文查链改道；不含 ASCII 圆括号（惰性条目安全性）。
    """
    preferred = entry.get("preferred") or []
    fallback = entry.get("fallback") or []
    blocked = "、".join(_bare_tool_name(str(f)) for f in fallback) or "若干工具"
    steps = "；".join(
        f"{idx}）{tool}" for idx, tool in enumerate(preferred, start=1)
    ) or "1）参见规则正文"
    return (
        f"❌ {blocked} 被规则限制（规则源：{source_name}）。"
        f"规则优先级链：{steps}；请按此顺序重试，勿再调用受限工具。"
        f"确需例外：运行 rule-config --remove-permission-gate 撤销拦截，"
        f"或 Bash 域以 CADENCE_BYPASS=1 前缀绕开。"
    )

# ---------------------------------------------------------------------------
# settings.json 权限投影（D4：区块级受管，绝不整文件覆盖）
# ---------------------------------------------------------------------------

PERMISSION_GATE_VERSION = "v1"
PERMISSION_GATE_BEGIN = (
    f"@@cadence-managed:permission-gate:{PERMISSION_GATE_VERSION}:start@@"
)
PERMISSION_GATE_END = (
    f"@@cadence-managed:permission-gate:{PERMISSION_GATE_VERSION}:end@@"
)

# ---------------------------------------------------------------------------
# AGENTS.md codex-rules-inline 受管区块（D5 生成器模式 / D6 60 行硬上限）
# ---------------------------------------------------------------------------

CODEX_INLINE_VERSION = "v1"
CODEX_INLINE_BEGIN = (
    f"<!-- cadence-managed:codex-rules-inline:{CODEX_INLINE_VERSION}:start -->"
)
CODEX_INLINE_END = (
    f"<!-- cadence-managed:codex-rules-inline:{CODEX_INLINE_VERSION}:end -->"
)
CODEX_INLINE_BUDGET = 60


# ---------------------------------------------------------------------------
# S11 omp 桥：.agents/rules 文件级软链 + .omp/AGENTS.md 受管活引用
# （omp-client-support；机制实测 2026-09-09：omp 仅跟随 .agents/rules 兼容层
#   的文件级软链；目录级软链与 .omp/rules 原生软链均不发现）
# ---------------------------------------------------------------------------

OMP_CONTEXT_MARKER = "<!-- cadence-managed:omp-context:v1 -->"
OMP_AGENTS_MD_BODY = (
    f"{OMP_CONTEXT_MARKER}\n"
    "@../.claude/CLAUDE.md\n"
    "@../AGENTS.md\n"
)
OMP_BRIDGE_EXCLUDE = {"README.md"}
OMP_WARNING_MATERIALIZED = "OMP_BRIDGE_MATERIALIZED"
OMP_WARNING_USER_FILE = "OMP_BRIDGE_USER_FILE_KEPT"

# 摘要清单：无固定清单——枚举 rules_dir 落地结果（全部 *.md 按名排序逐条
# 一行摘要）。与 CANONICAL_RULES 及 S3 落地结果联动：S3 落了什么、新增了
# 什么 *.md 就渲染什么，新规则文件零源码改动进区块；缺失文件自然无摘要行。


def _strip_managed_deny_region(deny: list) -> list:
    """移除 deny 数组中受管标记区（含标记）内的全部条目，区外条目原样保留。"""
    result: list = []
    inside = False
    for item in deny:
        if item == PERMISSION_GATE_BEGIN:
            inside = True
            continue
        if item == PERMISSION_GATE_END:
            inside = False
            continue
        if not inside:
            result.append(item)
    return result


def _allow_conflicts(entry: str, allow_entries: set) -> bool:
    """判定受管 deny 条目是否覆盖用户显式 allow 的调用集（作用域感知）。

    规则：裸工具名任一侧即整工具级——整工具 deny 会杀死用户全部 scoped
    allow，整工具 allow 会被 scoped deny 部分覆盖，均判冲突（保守跳过）；
    两侧均为 scoped 且规则完全相同判冲突；scoped 与 scoped 但作用域不相交
    （如 deny `Bash(grep:*)` vs allow `Bash(npm test:*)`）不判冲突。字符串级
    不判包含关系，属既定取舍。
    """
    bare = _bare_tool_name(entry)
    if not any(_bare_tool_name(a) == bare for a in allow_entries):
        return False
    if entry in allow_entries:
        return True
    entry_is_bare = "(" not in entry
    for a in allow_entries:
        if _bare_tool_name(a) != bare:
            continue
        if entry_is_bare or "(" not in a:
            return True
    return False


def merge_permission_gate(settings_text, managed_entries):
    """将受管条目合并进 settings.json 的 permissions.deny（区块级受管）。

    返回 (new_text_or_None, skipped)：
      * settings_text 为 None（文件不存在）→ 新建仅含受管区的文档；
      * JSON 不可解析/结构非预期 → (None, [{"kind": ...}])，调用方保守跳过
        整个权限写入并在报告标明（no-interrupt 保守语义）；
      * 用户显式 allow 的工具仍按安全单元框架优先写入受管 deny；作用域感知
        判定 `_allow_conflicts` 命中时记录 {"kind": "allow-overridden", ...}；
      * 区块外用户条目逐字保留、顺序不变；受管区整体重写为当前重算结果；
      * 无任何可应用拦截条目时不生成受管区（含清除旧残留区）。
    """
    skipped: list = []
    if settings_text is None:
        doc: dict = {}
    else:
        try:
            doc = json.loads(settings_text)
        except (ValueError, TypeError):
            return None, [{"kind": "unparseable",
                           "detail": "settings.json 不是合法 JSON"}]
        if not isinstance(doc, dict):
            return None, [{"kind": "not-object",
                           "detail": "settings.json 顶层不是 JSON 对象"}]
    perms = doc.setdefault("permissions", {})
    if not isinstance(perms, dict):
        return None, [{"kind": "permissions-not-object",
                       "detail": "permissions 不是对象"}]
    deny = perms.get("deny")
    deny_was_absent = deny is None
    if deny is None:
        deny = []
    if not isinstance(deny, list):
        return None, [{"kind": "deny-not-list",
                       "detail": "permissions.deny 不是数组"}]
    user_allow = perms.get("allow")
    allow_entries = (
        {a for a in user_allow if isinstance(a, str)}
        if isinstance(user_allow, list) else set()
    )
    user_deny = _strip_managed_deny_region(deny)
    applied: list = []
    for item in managed_entries:
        if item in (PERMISSION_GATE_BEGIN, PERMISSION_GATE_END):
            continue
        if item.startswith("❌"):
            applied.append(item)  # 理由条目不参与 allow 冲突判定
            continue
        if _allow_conflicts(item, allow_entries):
            skipped.append({
                "kind": "allow-overridden",
                "entry": item,
                "tool": _bare_tool_name(item),
                "detail": "用户显式 allow 与受管 deny 冲突；按安全单元框架优先写入 deny",
            })
        if item not in applied:
            applied.append(item)
    deny_entries = [i for i in applied if not i.startswith("❌")]
    if deny_entries:
        perms["deny"] = (user_deny + [PERMISSION_GATE_BEGIN] + applied
                         + [PERMISSION_GATE_END])
    else:
        if deny_was_absent and not user_deny:
            perms.pop("deny", None)
            if not perms:
                doc.pop("permissions", None)
            if not doc and settings_text is None:
                return None, skipped  # 无可写内容，不新建文件
        else:
            perms["deny"] = user_deny
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n", skipped


def remove_permission_gate(settings_text):
    """整体移除受管权限区块；返回 (new_text_or_None, removed)。

    文件不存在 → (None, False)；无受管区 → 原文返回、removed=False；
    JSON 不可解析/结构非预期 → (None, None)（调用方 fail 报告、不动文件）。
    """
    if settings_text is None:
        return None, False
    try:
        doc = json.loads(settings_text)
    except (ValueError, TypeError):
        return None, None
    if not isinstance(doc, dict):
        return None, None
    perms = doc.get("permissions")
    if not isinstance(perms, dict):
        return settings_text, False
    deny = perms.get("deny")
    if not isinstance(deny, list):
        return settings_text, False
    stripped = _strip_managed_deny_region(deny)
    if stripped == deny:
        return settings_text, False
    perms["deny"] = stripped
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n", True

def collect_permission_gate_entries(rules_root: Path, project_type: str,
                                     gate_ctx: dict) -> list:
    """从模板元数据收集 when 成立的受管 deny+理由条目（apply/verify 同源重算）。

    code-reading 元数据挂 coding 源模板（落地名 code-reading.md）；
    mcp-servers 元数据全项目类型适用；重复条目去重保序。
    """
    sources = [
        (CODE_READING_SOURCE_MAP[project_type], CODE_READING_TARGET),
        ("mcp-servers.md", "mcp-servers.md"),
    ]
    entries: list = []
    for src_name, landed_name in sources:
        try:
            text = (rules_root / src_name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for meta in parse_tool_metadata(text):
            if not evaluate_when(meta["when"], gate_ctx):
                continue
            for tool in meta["fallback"]:
                if tool not in entries:
                    entries.append(tool)
            reason = render_deny_reason(landed_name, meta)
            if reason not in entries:
                entries.append(reason)
    return entries


def render_codex_inline(rules_dir: Path,
                        code_reading_name: str = CODE_READING_TARGET,
                        budget: int = CODEX_INLINE_BUDGET) -> str:
    """从规则源目录渲染 codex-rules-inline 压缩区块（确定性，漂移检测基准）。

    rules_dir 为落地规则目录（code_reading_name 默认落地名 code-reading.md）；
    预览/重算模板目录时可传 coding/noncoding 源名。行序固定：标题行 →
    元数据优先级链行 → 摘要清单行 → 铁律行；链行与摘要行均枚举 rules_dir
    全部 *.md（按名排序，与 CANONICAL_RULES/S3 落地结果联动：S3 落了什么、
    新增了什么 *.md 就渲染什么，零源码改动进区块）；总行数（含首尾标记）
    ≤ budget，超出时按优先级截断（链行最前，承优先保留）并在末尾标注
    省略行数——新增规则文件足够多时 60 行截断路径真实可触发。
    """

    def _first_heading(text: str, fallback: str) -> str:
        for ln in text.splitlines():
            if ln.startswith("# ") or ln.startswith("## "):
                return ln.lstrip("#").strip()
        return fallback

    lines: list = [
        "## Cadence 规则内联投影（源 .claude/rules/，rule-config 生成，勿手改）"
    ]
    names = (sorted(p.name for p in rules_dir.glob("*.md"))
             if rules_dir.is_dir() else [])
    for name in names:
        text = _safe_read(rules_dir / name)
        if not text:
            continue
        # 链行展示名固定用落地名（模型视角只认落地文件；预览时
        # coding/noncoding 双源名映射回落地名）
        display = (CODE_READING_TARGET
                   if name == code_reading_name
                   or name in CODE_READING_SOURCE_MAP.values()
                   else name)
        for entry in parse_tool_metadata(text):
            chain = " → ".join(entry["preferred"])
            fallback = "、".join(
                _bare_tool_name(str(f)) for f in entry["fallback"]
            )
            lines.append(
                f"- {display} 工具优先级：{chain}；"
                f"{fallback} 受限（条件：{entry['when']}）"
            )
    for name in names:
        text = _safe_read(rules_dir / name)
        if not text:
            continue
        lines.append(f"- {name}：{_first_heading(text, name)}")
    kernel = _load_kernel_source()
    for ln in kernel.splitlines():
        if ln.startswith("铁律"):
            lines.append(ln.strip())
            break
    block_lines = [CODEX_INLINE_BEGIN] + lines + [CODEX_INLINE_END]
    omitted = len(block_lines) - budget
    if omitted > 0:
        keep = max(0, budget - 3)  # BEGIN + 省略标注 + END
        # 截断前先保留标题与链行，再按原顺序保留后续内容。
        block_lines = (
            [CODEX_INLINE_BEGIN] + lines[:keep]
            + [f"…（超 {budget} 行预算，按优先级截断，省略 {omitted} 行；"
               f"全文见 .claude/rules/）", CODEX_INLINE_END]
        )
    return "\n".join(block_lines) + "\n"


def replace_managed_region(text: str, begin_marker: str, end_marker: str,
                           block: str) -> tuple:
    """受管区块替换：标记对存在→整块替换；缺失→文末追加。

    返回 (new_text, changed)；区块外内容逐字保留；block 为含首尾标记的
    完整区块文本，与旧区块逐字一致时幂等返回原文本。
    """
    b = text.find(begin_marker)
    e = text.find(end_marker)
    normalized_block = block.rstrip("\n")
    if b != -1 and e != -1 and e > b:
        old_block = text[b:e + len(end_marker)]
        if old_block == normalized_block:
            return text, False
        return (text[:b] + normalized_block
                + text[e + len(end_marker):], True)
    if text == "":
        return block if block.endswith("\n") else block + "\n", True
    if text.endswith("\n"):
        return text + "\n" + normalized_block + "\n", True
    return text + "\n\n" + normalized_block + "\n", True


# ---------------------------------------------------------------------------
# 纯函数：merge / classify（Task 6 完整实现）
# ---------------------------------------------------------------------------
# merge_markdown / parse_sections / render_sections / l0_block / classify_l1
# 的完整语义由 Task 2 单测锁定（NC-01~08、L0-P6~P10、L1-02~06）。

# Markdown ATX 标题正则：`#{1,6}` 后接空白与标题文本。
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
# 章节标题去编号正则：去除开头的 `1.` / `1、` / `01．` 等（不要求后接空白）。
# 与 NB-01 一致：标题同名判定按去编号后的纯文本，级别必须一致。
_NUMBERING_RE = re.compile(r"^\d+[.、．]?\s*")


class Section(NamedTuple):
    """解析后的 Markdown 章节。"""

    level: int          # 标题级别（1-6）
    key: str            # 去编号后的标题文本（同名判定键）
    title: str          # 原标题文本（含编号）
    body_lines: list    # 该章节标题下的正文行列表（不含标题行本身）


def parse_sections(text: str) -> list:
    """将 Markdown 切分为章节列表（NC-01~08 / NB-01）。

    返回 list[Section]：每个章节含 level/key/title/body_lines。
    切章规则：`^(#{1,6})` + 空白 + 标题文本 识别 ATX 标题；key 为级别 + 去编号标题文本。
    文件首个标题之前的行（前言）被舍弃；无任何标题 → 返回空列表。
    """
    sections: list = []
    current: Optional[Section] = None
    for line in text.splitlines():
        m = _HEADING_RE.match(line)
        if m:
            if current is not None:
                sections.append(current)
            level = len(m.group(1))
            title = m.group(2)
            key_body = _NUMBERING_RE.sub("", title)
            key = f"{level}:{key_body}"
            current = Section(level=level, key=key, title=title, body_lines=[])
        else:
            if current is not None:
                current.body_lines.append(line)
    if current is not None:
        sections.append(current)
    return sections


def render_sections(sections: list) -> str:
    """将 Section 列表渲染回 Markdown 文本。"""
    chunks: list = []
    for sec in sections:
        chunks.append("#" * sec.level + " " + sec.title)
        chunks.extend(sec.body_lines)
    # 保留末尾换行语义：join 后每行间用 \n；body_lines 已含原本的空行。
    return "\n".join(chunks)


def _dedup_lines_preserve_order(lines: list) -> list:
    """按完整行去重，保留首次出现的顺序。"""
    seen: set = set()
    result: list = []
    for line in lines:
        if line in seen:
            continue
        seen.add(line)
        result.append(line)
    return result


def _has_substantial_preamble(text: str) -> bool:
    """首个 ATX 标题之前是否存在实质（非空白）内容行（I-1）。

    parse_sections 会舍弃首个标题之前的所有行；若这些行含实质内容，
    章节合并将静默丢失项目原文，调用方应走 NC-08 fallback。
    """
    for line in text.splitlines():
        if _HEADING_RE.match(line):
            return False
        if line.strip():
            return True
    return False


def merge_markdown(template: str, existing: Optional[str]) -> Optional[str]:
    """合并 Markdown（NC-01~08）。

    语义：
      * existing is None → 返回 template（NC-01）；
      * existing 不可解析（含不可打印控制字符） → 返回 None（NC-08，函数级终止信号）；
      * existing 有实质内容但无任何 ATX 标题，或首个标题前有实质前言
        （parse_sections 会舍弃这些行，章节合并将静默丢失项目原文）
        → 返回 None（I-1 修复：走 NC-08 fallback，标准结构 + 原内容附加到
        「原项目补充」，避免数据丢失）；
      * 章节合并：模板章节序为主；项目独有章节按原序追加；同名章节
        = 模板正文 + `\n\n**项目补充**\n` + 项目去重行（按完整行去重、保序）。
        强制规则章节（## 强制规则）走相同同名合并逻辑：模板正文覆盖（NC-04），
        项目补充仅保留模板中未出现的项目独有行。

    返回合并后的文本字符串；不可解析返回 None。
    """
    if existing is None:
        return template
    # NC-08：含不可打印控制字符（二进制垃圾） → 不可解析 → None。
    # 注意：正常 Markdown 含 \n/\t 等空白字符是合法的，不视为不可解析；
    # 仅当出现 str.isprintable() 判定的非空白控制字符时才终止。
    if any(ch for ch in existing if not ch.isprintable() and not ch.isspace()):
        return None

    tpl_sections = parse_sections(template)
    old_sections = parse_sections(existing)

    # 模板无章节 → 直接返回模板（无法做章节合并，模板为准）。
    if not tpl_sections:
        return template

    # I-1 修复：existing 无标题但有实质内容，或首个标题前有实质前言 → None，
    # 由调用方走 NC-08 fallback（原内容附加到「原项目补充」），不得静默丢弃。
    if not old_sections:
        if existing.strip():
            return None
    elif _has_substantial_preamble(existing):
        return None

    # 以 key 收集项目章节；同名章节（同一 key）的内容全部保留，后续去重。
    # 重要（评审 Important 4）：项目侧多个同名章节不能只保留第一个，
    # 必须把所有同名章节的正文行合并进该 key 的项目补充。
    old_by_key: dict = {}
    for sec in old_sections:
        old_by_key.setdefault(sec.key, []).extend(sec.body_lines)

    merged: list = []
    used_keys: set = set()
    for tsec in tpl_sections:
        used_keys.add(tsec.key)
        body = list(tsec.body_lines)
        if tsec.key in old_by_key:
            project_body = old_by_key[tsec.key]
            # 项目独有行 = 项目章节中模板未出现的完整行。
            template_lines = set(_dedup_lines_preserve_order(body))
            project_only_raw = [
                line for line in project_body
                if line not in template_lines and line.strip()
                and line.strip() != PROJECT_SUPPLEMENT_MARKER
            ]
            # 重要（评审 Important 3）：项目补充部分对项目侧独有行也按完整行去重、保序
            # （NC-07），避免项目侧自身重复行在合并结果中出现两次。
            project_only = _dedup_lines_preserve_order(project_only_raw)
            if project_only:
                # NC-03：同名章节正文 = 模板正文 + \n\n**项目补充**\n + 项目去重行。
                body.append("")
                body.append("")
                body.append(PROJECT_SUPPLEMENT_MARKER)
                body.extend(project_only)
        merged.append(Section(
            level=tsec.level, key=tsec.key, title=tsec.title, body_lines=body,
        ))

    # 项目独有章节（模板无同名 key）按原序追加。
    # 重要（评审 Important 4 扩展）：项目侧多个同名独有章节合并为一个章节，
    # 正文按完整行去重保序（NC-07），不整个丢失也不重复。
    project_only_sections: dict = {}
    project_only_order: list = []
    for osec in old_sections:
        if osec.key in used_keys:
            continue
        if osec.key not in project_only_sections:
            project_only_sections[osec.key] = osec
            project_only_order.append(osec.key)
            # 首次出现时对其正文去重。
            project_only_sections[osec.key] = Section(
                level=osec.level, key=osec.key, title=osec.title,
                body_lines=_dedup_lines_preserve_order(osec.body_lines),
            )
        else:
            base = project_only_sections[osec.key]
            merged_body = _dedup_lines_preserve_order(
                base.body_lines + osec.body_lines
            )
            project_only_sections[osec.key] = Section(
                level=base.level, key=base.key, title=base.title,
                body_lines=merged_body,
            )
    for key in project_only_order:
        merged.append(project_only_sections[key])

    return render_sections(merged)


def _l0_markers(version: str) -> tuple[str, str]:
    """返回指定 L0 版本的 begin/end 标记。"""
    prefix = "<!-- cadence-managed:openspec-superpowers-routing:"
    return (
        f"{prefix}{version}:start -->",
        f"{prefix}{version}:end -->",
    )


def _analyze_l0_markers(text: str) -> tuple[list[tuple[dict, dict]], list[dict]]:
    """安全识别 L0 完整对与孤立标记。

    一个 begin 只有在下一个 begin 出现前遇到同版本 end 时才构成完整对；
    任意版本的嵌套/后续 begin 都会使先前 begin 成为孤儿。这样不会将孤儿
    begin 跨越用户内容贪心配到远处的 end。
    """
    events: list[dict] = []
    for version in [L0_CURRENT_VERSION] + L0_OLD_VERSIONS:
        begin_marker, end_marker = _l0_markers(version)
        for marker, kind in ((begin_marker, "begin"), (end_marker, "end")):
            cursor = 0
            while True:
                index = text.find(marker, cursor)
                if index == -1:
                    break
                events.append({
                    "version": version,
                    "kind": kind,
                    "start": index,
                    "end": index + len(marker),
                })
                cursor = index + len(marker)
    events.sort(key=lambda event: event["start"])

    pairs: list[tuple[dict, dict]] = []
    orphans: list[dict] = []
    pending_begin: dict | None = None
    for event in events:
        if event["kind"] == "begin":
            if pending_begin is not None:
                # 任意版本的新 begin 使此前 begin 不再可合法配对。
                orphans.append(pending_begin)
            pending_begin = event
        elif pending_begin is not None and pending_begin["version"] == event["version"]:
            pairs.append((pending_begin, event))
            pending_begin = None
        else:
            # 没有同版本 pending begin 的 end 也只能剥离标记行。
            orphans.append(event)
    if pending_begin is not None:
        orphans.append(pending_begin)
    return pairs, orphans


_KB_START = "<!-- cadence-knowledge-base:start -->"
_KB_END = "<!-- cadence-knowledge-base:end -->"
_KB_LINK = "详细规则见 `cadence/project-rules/knowledge-base-usage.md`。\n"
# 用独立二级标题保护整个区块，避免章节归并或 L0 插入切开标记与正文。
_KB_BOUNDARY = "## " + _KB_START

# 仅认领已分发的完整旧版。不能把这些行放入内容丢失检查的全局白名单。
_KB_OVERVIEW = f'''{_KB_START}
## 项目 KnowledgeBase

需求澄清、Design、Plan、Coding、Testing、Review 或 Debug 前，先使用 `knowledge-base-context` 获取最小任务上下文。
修改代码前读取 `cadence/knowledge-base/README.md`，并按任务范围读取相关文档。
表相关任务读取字段级表文档和当前结构证据；配置相关任务读取服务配置文档和当前快照证据。
变更完成后，由用户显式指定唯一变更标识，在 `cadence/knowledge-base/user-input/updates/CHANGE-变更标识/` 准备五份不可合并或省略的固定文件，再使用 `knowledge-base-update` 执行 Update。
{_KB_END}'''
_KB_LINKED = _KB_OVERVIEW.replace(_KB_END, _KB_LINK + _KB_END)
_KB_GUIDE = _KB_LINKED.replace('，并按任务范围读取相关文档', '').replace('，再使用', '，并使用')


class _KBEntry(NamedTuple):
    outside: str
    block: str
    migrated: bool
    moved: bool
    custom: bool
    line: int

    def restore(self, text: str) -> str:
        if text.count(_KB_BOUNDARY) != 1:
            raise PublishError(f"第 {self.line} 行的知识库区块边界丢失或重复")
        return text.replace(_KB_BOUNDARY, self.block, 1)

    def warning(self, name: str) -> dict:
        return {"code": "KB_CUSTOM_KEPT", "file": name,
                "message": "已保留自定义知识库入口，请核对上下文触发范围",
                "detail": {"line": self.line}}


def _knowledge_base_entry(text: str, source: str, name: str) -> _KBEntry | None:
    """识别唯一、围栏外的知识库区块，只允许一个可验证的嵌套路由。"""
    if "<!-- cadence-knowledge-base:" not in text:
        return None
    # 正文中的行内引用不是受管边界。独占一行的残缺或围栏内标记仍需拒绝。
    markers = list(re.finditer(r'^[ \t]*<!-- cadence-knowledge-base:.*$', text, re.MULTILINE))
    if not markers:
        return None
    first = markers[0].start()
    line = text.count('\n', 0, first) + 1
    lines = text.splitlines()
    visible = [value for _, value in _unfenced_lines(lines, 0) if value in (_KB_START, _KB_END)]
    if len(markers) != 2 or visible != [_KB_START, _KB_END]:
        raise PublishError(f"{name}:{line} 知识库标记缺损、重复、顺序错误或位于围栏内")

    end = markers[1].end()
    block = text[first:end]
    before, after = text[:first], text[end:]
    # 其他受管区不得跨越知识库边界，特别是后续会整体替换的 Codex 投影。
    managed = re.compile(r'<!-- (cadence-managed:[^\n<>]+):(start|end) -->')
    active = set()
    for match in managed.finditer(before):
        if match[2] == 'start':
            active.add(match[1])
        else:
            active.discard(match[1])
    if active:
        raise PublishError(f"{name}:{line} 知识库区块与其他受管区重叠")

    moved = '<!-- cadence-managed:' in block
    if moved:
        pairs, orphans = _analyze_l0_markers(text)
        if len(pairs) != 1 or orphans:
            raise PublishError(f"{name}:{line} 知识库区块内的受管标记无法唯一归属")
        begin, finish = pairs[0]
        version = begin['version']
        expected = source if version == L0_CURRENT_VERSION else L0_OLD_SOURCES.get(version)
        start, stop = begin['start'], finish['end']
        route = text[start:stop]
        if (not first < start < stop < end or not expected or route != expected.rstrip('\n')
                or text[start - 1] != '\n' or text[stop] != '\n'
                or block.count('<!-- cadence-managed:') != 2):
            raise PublishError(f"{name}:{line} 嵌套路由非完整规范源，拒绝自动移动")
        visible = {i for i, _ in _unfenced_lines(lines, 0)}
        if text.count('\n', 0, start) not in visible:
            raise PublishError(f"{name}:{line} 知识库区块内的路由位于围栏中")
        # 仅取走路由和它自带的一个段落分隔，不压缩自定义正文的空行。
        block = text[first:start] + text[stop + (2 if text.startswith('\n\n', stop) else 1):end]

    current = _load_reference('knowledge-base-entry.md').rstrip('\n')
    if not current.startswith(_KB_START + '\n') or not current.endswith('\n' + _KB_END):
        raise PublishError(f"{name}:{line} 知识库入口模板缺失或损坏")
    if _KB_LINK not in block:
        current = current.replace(_KB_LINK, '')
    migrated = block in (_KB_OVERVIEW, _KB_LINKED, _KB_GUIDE)
    if migrated:
        block = current
    return _KBEntry(before + _KB_BOUNDARY + after, block, migrated, moved, block != current, line)


def _entry_rule_files(root: Path, plan: dict) -> set[str]:
    """S4 在 S3 后执行，只计入实际已存在或本轮会创建的规则。"""
    files = {p.name for p in (root / '.claude/rules').glob('*.md')}
    rules = plan['steps'].get(STEP_RULES_FILES, {})
    files.update(Path(asset['path']).name for asset in rules.get('assets', [])
                 if asset.get('action') == 'create')
    return files


def l0_block(text: str, source: str) -> str:
    """判定 L0 受管区块状态（L0-P6~P10）。

    返回六态之一：
      * skip：唯一当前版本完整对且区块与规范源逐字一致；
      * dedup：多个当前版本完整对，确定性归并且记录 warning；
      * drift：当前版本内容不同，或有内容漂移的 v1 完整对；
      * insert：没有 L0 标记；
      * upgrade：可验证 v1 规范对，或无真实规范源的合法 v0 对；
      * broken：孤立标记、顺序错误或混合残留。
    """
    pairs, orphans = _analyze_l0_markers(text)
    current_pairs = [pair for pair in pairs if pair[0]["version"] == L0_CURRENT_VERSION]
    current_orphans = [event for event in orphans if event["version"] == L0_CURRENT_VERSION]
    old_pairs = [pair for pair in pairs if pair[0]["version"] in L0_OLD_VERSIONS]
    old_events_present = any(
        event["version"] in L0_OLD_VERSIONS
        for pair in pairs for event in pair
    ) or any(event["version"] in L0_OLD_VERSIONS for event in orphans)

    if len(current_pairs) > 1:
        # 不是 drift 决策：重复当前版本区块必须在两种模式均确定性归并。
        return "dedup"
    if len(current_pairs) == 1:
        if current_orphans or old_events_present:
            return "broken"
        begin, end = current_pairs[0]
        block = text[begin["start"]:end["end"]]
        # 逐字比对；仅容忍文件末尾换行差异。
        return "skip" if block.rstrip("\n") == source.rstrip("\n") else "drift"

    if old_pairs:
        for begin, end in old_pairs:
            version = begin["version"]
            expected = L0_OLD_SOURCES.get(version)
            if expected:
                block = text[begin["start"]:end["end"]]
                if block.rstrip("\n") != expected.rstrip("\n"):
                    # 有真实历史源的版本必须匹配全文；漂移仍走冲突路径。
                    return "drift"
            # v0 无真实规范源，合法成对标记按历史兼容策略允许 upgrade。
        return "upgrade"

    if current_orphans or old_events_present:
        return "broken"
    return "insert"


def classify_l1(path: Path, v1_source: str, known_versions: dict) -> str:
    """按完整正文识别当前或历史框架版本。其余原文按用户漂移处理。"""
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        # 文件不可读 → 当作无标记文件，replace（备份与替换由调用方处理）。
        return "replace"

    if content == v1_source:
        return "skip"
    if content and content in known_versions.values():
        return "upgrade"
    return "replace"


# 仅匹配已发布的完整字段值。保留近似用户句、空白差异及其他 artifact 下的同文。
_RETIRED_CONTEXT_LINES = {
    "需要仓库操作时必须先通过客户端原生机制调用 using-superpowers 和当前阶段全部必调 Skill，再输出首个用户可见路由回执，随后才读取规则和使用仓库工具。",
    "brainstorming 的确认结果必须持久化到 OpenSpec；OpenSpec 书面契约获批后才能调用 writing-plans。",
    "已存在 OpenSpec change 的多步实施必须先有位于 cadence/plans/ 的已确认 Plan；Plan 只能展开契约，不能重新定义范围、架构或验收。",
    "交付和恢复以送审版为依据，核对最终版本的全部差异已按代理协议核验且阻断已关闭，沿用已记录的人工决定和有效结论。",
}
_RETIRED_ARTIFACT_RULES = {
    "proposal": {
        "proposal 必须来自已经过用户确认的 brainstorming 结果。",
    },
    "design": {
        "持久化已确认的架构边界、职责、权衡、失败处理和迁移策略。",
        "发现未确认的设计决策时停止并返回 brainstorming，不得自行补全关键边界。",
    },
    "specs": {
        "使用 MUST 或 SHALL 编写可验收 requirement，并为每项 requirement 提供 WHEN/THEN scenario。",
    },
    "tasks": {
        "每个工作包必须能够映射到相关 requirement；Plan 只能展开工作包，不能重定义契约。",
    },
}


def merge_yaml(template: str, existing: str):
    """合并 OpenSpec config.yaml（NC-05/06, OS-N5~N8）。

    返回 (merged_text, conflicts)；不可解析时 merged=None 作为终止信号（NC-06）。
    语义：
      * existing 不可解析 → (None, [])（函数级终止信号，备份与终止由调用方执行）；
      * rules.apply 存在 → 报告 conflicts=[{"kind":"rules.apply",...}]（NC-05+OS-N8），
        但 merged 仍返回合并后的文本（移除 rules.apply）；调用方据 conflicts 决定是否终止；
      * schema 缺失 → 写入 spec-driven（OS-N5）；保留项目 schema；
      * context 移除已知退役完整行，再按原序去重追加（OS-N6）；
      * 四个 artifact 数组去重追加，项目额外规则保留（OS-N7）；
      * 保留项目自定义键。
    """
    try:
        tpl_doc = yaml.safe_load(template) or {}
    except yaml.YAMLError:
        # 模板不可解析（不应发生）→ 返回模板原文。
        return template, []
    try:
        old_doc = yaml.safe_load(existing) if existing else {}
    except yaml.YAMLError:
        # NC-06：不可解析 → None 终止信号。
        return None, []
    if not isinstance(old_doc, dict):
        old_doc = {}
    if not isinstance(tpl_doc, dict):
        tpl_doc = {}

    conflicts: list = []
    merged: dict = {}

    # 保留项目自定义键（模板与项目均有的键按下面逻辑合并；项目独有的原样保留）。
    for key, val in old_doc.items():
        if key not in ("schema", "context", "rules"):
            merged[key] = val

    # schema：项目保留；缺失时写入模板值（OS-N5）。
    if "schema" in old_doc:
        merged["schema"] = old_doc["schema"]
    elif "schema" in tpl_doc:
        merged["schema"] = tpl_doc["schema"]

    # context：项目行在前 + 模板去重行在后（OS-N06，按完整行去重保序）。
    tpl_context = tpl_doc.get("context", "") or ""
    old_context = old_doc.get("context", "") or ""
    if old_context or tpl_context:
        old_lines = old_context.splitlines()
        tpl_lines = tpl_context.splitlines()
        seen = set()
        result_lines: list = []
        for line in old_lines:
            if line not in _RETIRED_CONTEXT_LINES and line not in seen:
                seen.add(line)
                result_lines.append(line)
        for line in tpl_lines:
            if line not in seen:
                seen.add(line)
                result_lines.append(line)
        merged["context"] = "\n".join(result_lines) + "\n" if result_lines else ""

    # rules：合并四个 artifact 数组（OS-N07）；检测 rules.apply 冲突（NC-05+OS-N8）。
    tpl_rules = tpl_doc.get("rules", {}) or {}
    old_rules = old_doc.get("rules", {}) or {}
    merged_rules: dict = {}
    # 项目独有的 rules 子键原样保留（除四个 artifact 外）。
    for key, val in old_rules.items():
        if key not in ("proposal", "design", "specs", "tasks") and key != "apply":
            merged_rules[key] = val
    # 四个 artifact：项目规则在前 + 模板去重规则在后。
    for group in ("proposal", "design", "specs", "tasks"):
        old_items = old_rules.get(group, []) or []
        tpl_items = tpl_rules.get(group, []) or []
        if not isinstance(old_items, list):
            old_items = []
        if not isinstance(tpl_items, list):
            tpl_items = []
        seen_items: list = []
        seen_set: set = set()
        retired = _RETIRED_ARTIFACT_RULES.get(group, ())
        for item in old_items:
            if isinstance(item, str) and item not in retired and item not in seen_set:
                seen_set.add(item)
                seen_items.append(item)
        for item in tpl_items:
            if isinstance(item, str) and item not in seen_set:
                seen_set.add(item)
                seen_items.append(item)
        if seen_items:
            merged_rules[group] = seen_items
    # rules.apply 冲突检测（NC-05+OS-N8）：项目含 apply → 报告冲突。
    if "apply" in old_rules:
        conflicts.append({
            "kind": "rules.apply",
            "path": "rules.apply",
            "value": old_rules["apply"],
        })
    if merged_rules:
        merged["rules"] = merged_rules

    # 渲染为 YAML 文本（保留中文；sort_keys=False 保序）。
    try:
        merged_text = yaml.safe_dump(
            merged, allow_unicode=True, sort_keys=False, default_flow_style=False,
            width=4096,
        )
    except yaml.YAMLError:
        return None, []
    return merged_text, conflicts


def precheck_openspec_structure(doc: Any) -> list:
    """校验 openspec config 结构（OS-N2）。返回冲突字段路径列表，空=通过。

    类型矩阵：
      * 根必须为映射；
      * schema（若存在）必须为标量（非 list/dict）；
      * context（若存在）必须为字符串；
      * rules（若存在）必须为映射；
      * rules.{proposal,design,specs,tasks}（若存在）必须为字符串数组。
    自定义键原样保留（不报冲突）。
    """
    conflicts: list = []
    if not isinstance(doc, dict):
        conflicts.append("<root>")
        return conflicts
    # schema 必须为标量（允许缺失；存在时非 list/dict）。
    if "schema" in doc and isinstance(doc["schema"], (list, dict)):
        conflicts.append("schema")
    # context 必须为字符串。
    if "context" in doc and not isinstance(doc["context"], str):
        conflicts.append("context")
    # rules 必须为映射。
    rules = doc.get("rules")
    if rules is not None:
        if not isinstance(rules, dict):
            conflicts.append("rules")
        else:
            # 四个 artifact 必须为字符串数组（若存在）。
            for group in ("proposal", "design", "specs", "tasks"):
                if group in rules:
                    val = rules[group]
                    if not isinstance(val, list) or any(
                        not isinstance(item, str) for item in val
                    ):
                        conflicts.append(f"rules.{group}")
    return conflicts


# ---------------------------------------------------------------------------
# decisions 校验（XC-03）
# ---------------------------------------------------------------------------


def _openspec_field_types(doc: Any, fields: list) -> dict:
    """收集 openspec config 结构冲突字段的实际类型名（报告用）。

    fields 为 precheck_openspec_structure 返回的字段路径列表（如
    ['rules.proposal', 'context']）；对每个路径取 doc 中对应值的类型名，
    便于报告「字段路径与实际类型」。根冲突（'<root>'）记录 doc 整体类型。
    """
    types: dict = {}
    if not isinstance(doc, dict):
        types["<root>"] = type(doc).__name__
        return types
    for f in fields:
        if f == "<root>":
            types[f] = type(doc).__name__
            continue
        parts = f.split(".")
        val: Any = doc
        try:
            for p in parts:
                if isinstance(val, dict):
                    val = val.get(p)
                else:
                    val = None
                    break
        except Exception:  # noqa: BLE001 — 报告用途，兜底
            val = None
        types[f] = type(val).__name__ if val is not None else "missing"
    return types


def load_decisions(path: Path) -> list:
    """加载 decisions JSON 文件，返回决策列表。

    格式：[{"conflict_id": "<id>", "decision": "<keep|replace|...>"}]。
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"无法读取 decisions 文件：{path}（{exc}）") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UsageError(f"decisions 文件不是合法 JSON：{path}（{exc}）") from exc
    if not isinstance(data, list):
        raise UsageError(f"decisions 文件必须是数组：{path}")
    return data


def validate_decisions(plan: dict, decisions: list) -> list:
    """校验 decisions 与 plan 冲突清单的一致性。

    返回违规清单（字符串列表），空=通过。检查：
      * 缺失：plan 有冲突但 decisions 未提供（无 --decisions 时 decisions=[]）；
      * 未知：decisions 含 plan 不认识的 conflict_id；
      * 重复：同一 conflict_id 出现多次；
      * 过期：decision 不在该冲突的 allowed_decisions 集合内（含空 decision）。

    仅普通模式且 plan 有冲突时调用（no-interrupt 模式按权威规则自动决策）。
    当前系统无活跃冲突类型，本函数为休眠兜底。

    每个 conflict 条目应携带 allowed_decisions（list[str]），由 compute_plan
    按资产类型生成（如规则文件/L0/L1 → ['replace','keep']）。decision 不在
    该集合内即记为「过期」违规（区别于「缺失」）。
    """
    violations: list = []
    plan_conflicts = plan.get("conflicts", []) or []
    # conflict_id -> 允许的决策集（缺失时退化为 ['replace','keep']）
    allowed_by_id: dict = {}
    default_keep_ids: set = set()
    for c in plan_conflicts:
        cid = c.get("conflict_id")
        if not cid:
            continue
        allowed = c.get("allowed_decisions")
        if not isinstance(allowed, list) or not allowed:
            allowed = ["replace", "keep"]
        allowed_by_id[cid] = allowed
        if c.get("default_keep"):
            default_keep_ids.add(cid)
    plan_ids = set(allowed_by_id.keys())

    # decisions 索引
    seen: dict = {}
    for entry in decisions:
        if not isinstance(entry, dict):
            violations.append("decisions 条目不是对象")
            continue
        cid = entry.get("conflict_id")
        decision = entry.get("decision")
        if cid is None:
            violations.append("decisions 条目缺少 conflict_id")
            continue
        if cid not in plan_ids:
            violations.append(f"未知 conflict_id：{cid}")
            continue
        if cid in seen:
            violations.append(f"重复 conflict_id：{cid}")
            continue
        seen[cid] = decision
        # 过期：decision 不在该冲突的允许决策集内（含空 decision）。
        allowed = allowed_by_id[cid]
        if not decision or decision not in allowed:
            violations.append(
                f"决策过期：{cid} 的 decision={decision!r} 不在允许集 {allowed}"
            )

    # 缺失：plan 有冲突但 decisions 未覆盖
    #   default_keep 冲突（如 openspec rules.apply、规则文件 drift）缺失时默认
    #   keep 保留，不记违规（与 SKILL.md 合并矩阵「无响应则保留并报告」一致）。
    #   codex 五轮：当前系统所有冲突均为 A 类（default_keep=True），普通模式
    #   无响应→保留并报告 status=0；缺失决策不 fail closed。
    missing = plan_ids - set(seen.keys())
    for cid in sorted(missing):
        if cid in default_keep_ids:
            continue
        violations.append(f"冲突缺少决策：{cid}")

    return violations


# ---------------------------------------------------------------------------
# compute_plan：只读探测，填充 steps/conflicts/backup_needs（S1-S10 骨架）
# ---------------------------------------------------------------------------


def _compute_final_project_type(detected_type: str, intents: Intents) -> str:
    """根据用户裁决的两模式规则计算最终 project_type（codex 五轮重构）。

    规则（删除 s1:project-type-conflict 后的唯⼀确定结果）：
      - no-interrupt：final = detected_type（CLI --project-type 完全忽略）
      - 普通模式：
          1) 检测 coding → coding（无论 CLI 写什么）
          2) 检测 non-coding + CLI coding → coding（CLI 仅能提升）
          3) 检测 non-coding + CLI 不写或 non-coding → non-coding

    等价实现：普通模式下 final = 'coding' if (detected=='coding'
    or intents.project_type=='coding') else 'non-coding'。
    """
    if detected_type == "coding":
        return "coding"
    # detected == 'non-coding'
    if intents.no_interrupt:
        return "non-coding"  # no-interrupt：CLI 完全忽略
    # 普通模式：CLI coding 可提升 non-coding → coding；其余保持 non-coding
    return "coding" if intents.project_type == "coding" else "non-coding"


def compute_plan(root: Path, intents: Intents) -> dict:
    """两阶段共享的只读探测：扫描项目，填充 plan。

    plan 结构：
      {
        "project_type": "coding"|"non-coding",
        "steps": {<step_name>: {"status", "actions", "conflicts", "backup_needs", ...}},
        "conflicts": [{"conflict_id", "kind", ...}],
        "backup_needs": [<Path>, ...],   # 全部需要备份的文件
      }

    本骨架实现：
      * S1 detect：自动检测项目类型（检测结果）+ 两模式规则计算最终 project_type
        （codex 五轮重构：no-interrupt 以检测为准、普通模式 CLI 仅提升；
        s1:project-type-conflict 冲突已删除）；
      * S2-S7：对入口文件 / 规则文件 / openspec config 做存在性与漂移探测，
        产生 conflict 条目（普通模式需 decisions 响应）；
      * backup_needs：汇总所有将被修改/替换的现有文件。
    """
    plan: dict = {
        "project_type": "non-coding",
        "steps": {},
        "conflicts": [],
        "backup_needs": [],
    }

    # --- S1 detect：项目类型 ---
    # codex 五轮重构：detect 只返回检测结果；最终 project_type 由两模式规则计算
    # （no-interrupt 以检测为准、普通模式 CLI 仅提升）。s1:project-type-conflict
    # 冲突机制已删除——任意检测+CLI 组合都有唯⼀确定结果，不再产冲突。
    s1 = _step_skeleton(STEP_DETECT)
    t_s1 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    detect_result = detect_project(root, intents)
    final_project_type = _compute_final_project_type(
        detect_result["project_type"], intents
    )
    plan["project_type"] = final_project_type
    s1["status"] = "ok"
    s1["note"] = (
        f"project_type={final_project_type}; "
        f"detected_type={detect_result['project_type']}; "
        f"evidence={detect_result['evidence']}"
    )
    s1["assets"] = [{
        "path": "<project>",
        "action": "detect",
        "conflict": None,
        "backup_needed": False,
        "detected_type": detect_result["project_type"],
        "project_type": final_project_type,
        "evidence": detect_result["evidence"],
    }]
    s1["elapsed_ms"] = int((time.monotonic() - t_s1) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_DETECT] = s1

    # --- S2 locate templates：skill 自包含单源定位 ---
    s2 = _step_skeleton(STEP_TEMPLATES)
    t_s2 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    try:
        rules_root, openspec_yaml = locate_templates()
        s2["status"] = "ok"
        s2["note"] = f"rules_root={rules_root}"
        s2["assets"] = [{
            "path": str(rules_root),
            "action": "locate",
            "conflict": None,
            "backup_needed": False,
            "openspec_yaml": str(openspec_yaml),
        }]
        plan["templates"] = {
            "rules_root": str(rules_root),
            "openspec_yaml": str(openspec_yaml),
        }
    except TemplateError as exc:
        s2["status"] = "fail"
        s2["note"] = str(exc)
        plan["failure"] = {
            "step": STEP_TEMPLATES,
            "reason": str(exc),
            "recovery": "确认 skill 安装完整（references 必备文件齐全），必要时重新安装 skill",
        }
    s2["elapsed_ms"] = int((time.monotonic() - t_s2) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_TEMPLATES] = s2

    # --- S3 rules files：探测普通规则 + code-usage 单选 + L1 + Playwright ---
    s3 = _step_skeleton(STEP_RULES_FILES)
    t_s3 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    templates_info = plan.get("templates", {}) or {}
    rules_root_str = templates_info.get("rules_root")
    rules_root = Path(rules_root_str) if rules_root_str else None
    rules_dir = root / ".claude" / "rules"
    project_type = plan.get("project_type", "non-coding")
    code_usage_source = CODE_USAGE_SOURCE_MAP[project_type]
    code_reading_source = CODE_READING_SOURCE_MAP[project_type]
    # (项目落地名, 模板来源名, 是否 L1)；双模板规则只能单选一个来源。
    s3_targets = [(fname, fname, False) for fname in ORDINARY_RULE_FILES]
    s3_targets.append((CODE_USAGE_TARGET, code_usage_source, False))
    s3_targets.append((CODE_READING_TARGET, code_reading_source, False))
    # 已存在的 Playwright 即视为启用，进入与普通规则相同的 drift 分类。
    if intents.enable_playwright or (rules_dir / PLAYWRIGHT_RULE_FILE).exists():
        s3_targets.append((PLAYWRIGHT_RULE_FILE, PLAYWRIGHT_RULE_FILE, False))
    s3_targets.append((L1_RULE_FILENAME, L1_RULE_FILENAME, True))
    for target_name, src_name, is_l1 in s3_targets:
        target = rules_dir / target_name
        rel = (
            str(target.relative_to(root))
            if target.exists()
            else f".claude/rules/{target_name}"
        )
        # 模板源文本（rules_root 不可用时退化为空串，该文件跳过处理）。
        if rules_root is not None:
            try:
                template_text = (rules_root / src_name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                template_text = ""
        else:
            template_text = ""
        if not target.exists():
            # 不存在 → created（无冲突；模板缺失时退化为 skip，不创建空文件）。
            action = "create" if template_text else "skip"
            s3["assets"].append({
                "path": rel,
                "template_source": src_name,
                "action": action,
                "conflict": None,
                "backup_needed": False,
                "is_l1": is_l1,
            })
            continue
        # 文件存在 → 分类。
        try:
            existing_text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            existing_text = ""
        if is_l1:
            state = classify_l1(target, template_text, KNOWN_L1_VERSIONS)
            # L1：skip → 无冲突；upgrade/replace → 冲突（allowed=['replace','keep']）。
            if state == "skip":
                s3["assets"].append({
                    "path": rel, "template_source": src_name,
                    "action": "skip", "conflict": None,
                    "backup_needed": False, "is_l1": True,
                })
            else:
                s3["assets"].append({
                    "path": rel, "template_source": src_name,
                    "action": "replace", "conflict": state,
                    "backup_needed": True, "is_l1": True,
                })
                # 契约「当前无活跃冲突类型」：L1 upgrade/drift 为两模式确定性动作，
                # 以资产动作 + 备份需求表达，不产决策冲突条目。
                _append_backup_need(plan, target)
        else:
            # 普通规则文件：一致 → skipped；冲突 → 冲突（allowed=['replace','keep']）。
            if existing_text == template_text:
                s3["assets"].append({
                    "path": rel, "template_source": src_name,
                    "action": "skip", "conflict": None,
                    "backup_needed": False, "is_l1": False,
                })
            else:
                s3["assets"].append({
                    "path": rel, "template_source": src_name,
                    "action": "replace", "conflict": "drift",
                    "backup_needed": True, "is_l1": False,
                })
                # 契约「当前无活跃冲突类型」：drift 为两模式确定性动作，
                # 以资产动作 + 备份需求表达，不产决策冲突条目。
                _append_backup_need(plan, target)
    s3["status"] = "ok"
    s3["elapsed_ms"] = int((time.monotonic() - t_s3) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_RULES_FILES] = s3

    # --- S4 entry files：探测 CLAUDE.md / AGENTS.md 漂移 ---
    s4 = _step_skeleton(STEP_ENTRY_FILES)
    t_s4 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    kernel_source = _load_kernel_source()
    existing_rule_files = _entry_rule_files(root, plan)
    for entry_name in ("CLAUDE.md", "AGENTS.md"):
        entry_path = root / entry_name
        if not entry_path.exists():
            s4["assets"].append({
                "path": entry_name,
                "action": "create",
                "conflict": None,
                "backup_needed": False,
                "existing_rule_files": sorted(existing_rule_files),
            })
            continue
        # 文件存在 → 检测 L0 区块状态（骨架：存在即视为可能漂移 → conflict）
        try:
            text = entry_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        # 即使入口尚无路由，也不能把新章节写进未关闭的示例。
        if '```' in text or '~~~' in text:
            for opening, closing in _fenced_line_ranges(text.splitlines(), 0):
                if closing is None:
                    plan['failure'] = {
                        'step': STEP_ENTRY_FILES, 'file': entry_name,
                        'reason': f'{entry_name}:{opening + 1} Markdown 代码围栏未闭合',
                        'recovery': '请补齐代码围栏的结束标记后重新预演',
                    }
                    return plan
        state = l0_block(text, kernel_source) if kernel_source else "insert"
        composed = text
        if kernel_source and (state == "skip" or "<!-- cadence-knowledge-base:" in text):
            try:
                composed, _warnings = _compose_entry(
                    text, kernel_source, state=state,
                    project_type=final_project_type,
                    entry_name=entry_name,
                    existing_rule_files=existing_rule_files,
                )
                if "<!-- cadence-knowledge-base:" in text:
                    _assert_no_user_loss(text, composed, entry_name)
            except PublishError as exc:
                plan["failure"] = {"step": STEP_ENTRY_FILES, "file": entry_name, "reason": str(exc),
                                   "recovery": "核对报告位置的受管标记与原文，修正后重新预演"}
                return plan
        if state == "skip":
            changed = composed != text
            s4["assets"].append({
                "path": entry_name,
                "action": "skip",
                "conflict": None,
                "backup_needed": changed,
                "existing_rule_files": sorted(existing_rule_files),
            })
            if changed:
                _append_backup_need(plan, entry_path)
        # insert/upgrade/dedup 为「两模式同动作」确定性动作：无标记直接插入；
        # 合法旧版升级和重复当前版本归并均经备份屏障后执行，不产 decision 冲突。
        # 只有 drift/broken 需要显式 replace/keep 决策。
        elif state in ("insert", "upgrade", "dedup"):
            s4["assets"].append({
                "path": entry_name,
                "action": state,
                "conflict": state,
                # 三种动作都会改变既有入口字节：insert 插入 L0，upgrade/dedup
                # 重写既有区块，统一纳入全局备份屏障。
                "backup_needed": True,
            })
            _append_backup_need(plan, entry_path)
        else:
            # drift/broken → 两模式确定性替换/归并（屏障归档后执行），不产决策冲突
            s4["assets"].append({
                "path": entry_name,
                "action": "replace",
                "conflict": state,
                "backup_needed": True,
            })
            _append_backup_need(plan, entry_path)
    s4["status"] = "ok"
    s4["elapsed_ms"] = int((time.monotonic() - t_s4) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_ENTRY_FILES] = s4

    # --- S5 scaffold：探测 cadence/ 目录与历史目录（Task 7） ---
    s5 = _step_skeleton(STEP_SCAFFOLD)
    t_s5 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    s5["status"] = "ok"
    # 历史目录检测：扫描 .claude/ 下 HISTORY_DIRS（16 个精确目录）。
    claude_dir = root / ".claude"
    detected: list = []
    for d in HISTORY_DIRS:
        if (claude_dir / d).exists():
            detected.append(f".claude/{d}")
    plan["history_detected"] = detected
    s5["assets"].append({
        "path": "cadence/", "action": "create",
        "conflict": None, "backup_needed": False,
        "detail": f"mkdir {len(CADENCE_DIRS)} cadence dirs",
    })
    if detected:
        s5["assets"].append({
            "path": "<history>", "action": "detect",
            "conflict": None, "backup_needed": False,
            "history_detected": detected,
        })
    s5["elapsed_ms"] = int((time.monotonic() - t_s5) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_SCAFFOLD] = s5

    # --- S6 gitignore：探测 .gitignore（Task 7） ---
    s6 = _step_skeleton(STEP_GITIGNORE)
    t_s6 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    s6["status"] = "ok"
    gi = root / ".gitignore"
    s6["assets"].append({
        "path": ".gitignore", "action": "skip",
        "conflict": None, "backup_needed": False,
        "exists": gi.exists(),
    })
    s6["elapsed_ms"] = int((time.monotonic() - t_s6) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_GITIGNORE] = s6

    # --- S7 openspec config：探测 openspec/config.yaml（Task 8） ---
    # 只读探测：存在则解析+结构预检+rules.apply 检测，产出确定性动作资产。
    templates_info = plan.get("templates", {}) or {}
    openspec_yaml_str = templates_info.get("openspec_yaml")
    s7 = _step_skeleton(STEP_OPENSPEC_CONFIG)
    t_s7 = time.monotonic()  # codex 终审 I4：S1-S7 真实计时（起点）
    config_path = root / "openspec" / "config.yaml"
    if not config_path.exists():
        # 目标不存在 → create（从模板原子创建，无需备份）。
        s7["assets"].append({
            "path": "openspec/config.yaml",
            "action": "create",
            "conflict": None,
            "backup_needed": False,
        })
    else:
        # 目标存在 → 需备份；解析+预检+rules.apply 检测。
        _append_backup_need(plan, config_path)
        existing = _safe_read(config_path)
        conflict = None
        if existing is None:
            conflict = {"kind": "unreadable", "fields": ["<file>"]}
        else:
            try:
                old_doc = yaml.safe_load(existing)
            except yaml.YAMLError:
                old_doc = None
                conflict = {"kind": "unparseable", "fields": ["<yaml>"]}
            if conflict is None:
                if old_doc is None:
                    old_doc = {}
                fields = precheck_openspec_structure(old_doc)
                if fields:
                    # 结构/类型不兼容：报告字段路径与实际类型。
                    field_types = _openspec_field_types(old_doc, fields)
                    conflict = {"kind": "structure", "fields": fields,
                                "field_types": field_types}
                elif (isinstance(old_doc, dict)
                      and isinstance(old_doc.get("rules"), dict)
                      and "apply" in old_doc["rules"]):
                    conflict = {"kind": "rules.apply",
                                "value": old_doc["rules"]["apply"]}
        if conflict is None:
            s7["assets"].append({
                "path": "openspec/config.yaml",
                "action": "merge",
                "conflict": None,
                "backup_needed": True,
            })
        else:
            # 契约「当前无活跃冲突类型」：rules.apply 两模式移除并保守合并；
            # structure/unparseable/unreadable 两模式归档后以模板整体替换。
            # 均以资产动作 + 备份需求表达，不产决策冲突条目。
            action = (
                "remove-apply"
                if conflict["kind"] == "rules.apply"
                else "replace"
            )
            s7["assets"].append({
                "path": "openspec/config.yaml",
                "action": action,
                "conflict": conflict,
                "backup_needed": True,
            })
    s7["status"] = "ok"
    s7["elapsed_ms"] = int((time.monotonic() - t_s7) * 1000)  # codex 终审 I4：真实计时
    plan["steps"][STEP_OPENSPEC_CONFIG] = s7

    # --- S8 codegraph：探测是否需要执行（骨架） ---
    s8 = _step_skeleton(STEP_CODEGRAPH)
    s8["elapsed_ms"] = 0
    s8["status"] = "ok"
    # defer_codegraph_index=True：仅配置 CodeGraph MCP，索引构建与核验由调用方
    # 后续阶段负责。计划只表达意图（action/reason），本身不产生任何写入动作。
    if intents.defer_codegraph_index and (
        plan.get("project_type") == "coding" or intents.enable_codegraph
    ):
        s8["assets"].append({
            "path": "codegraph-index",
            "action": "deferred",
            "branch": "codegraph-index-deferred",
            "reason": (
                "defer_codegraph_index=True：仅配置 CodeGraph MCP，"
                "索引构建与核验由调用方后续阶段完成"
            ),
            "conflict": None,
            "backup_needed": False,
        })
        s8["note"] = (
            "codegraph-index-deferred：仅配置 CodeGraph MCP，不构建索引"
        )
    plan["steps"][STEP_CODEGRAPH] = s8

    # --- S9 permission gate：规则元数据 → settings.json deny 投影（新增） ---
    s9 = _step_skeleton(STEP_PERMISSION_GATE)
    t_s9 = time.monotonic()
    s9["status"] = "ok"
    gate_ctx = build_gate_context(root, plan.get("project_type", "non-coding"))
    plan["gate_context"] = gate_ctx
    gate_entries: list = []
    if rules_root is not None:
        gate_entries = collect_permission_gate_entries(
            rules_root, plan.get("project_type", "non-coding"), gate_ctx
        )
    plan["permission_gate_entries"] = gate_entries
    settings_path = root / ".claude" / "settings.json"
    existing_settings = _safe_read(settings_path)
    if gate_entries:
        new_settings, gate_skipped = merge_permission_gate(
            existing_settings, gate_entries
        )
        if new_settings is None:
            s9["assets"].append({
                "path": ".claude/settings.json",
                "action": "skip-conservative",
                "conflict": {"kind": "settings-unsafe", "detail": gate_skipped},
                "backup_needed": False,
            })
        else:
            action = "merge" if existing_settings is not None else "create"
            s9["assets"].append({
                "path": ".claude/settings.json",
                "action": action,
                "conflict": None,
                "backup_needed": (existing_settings is not None
                                  and new_settings != existing_settings),
                "entries": gate_entries,
                "preview": [PERMISSION_GATE_BEGIN] + gate_entries
                           + [PERMISSION_GATE_END],
                "skipped": gate_skipped,
            })
            if existing_settings is not None and new_settings != existing_settings:
                _append_backup_need(plan, settings_path)
    elif (existing_settings is not None
          and PERMISSION_GATE_BEGIN in existing_settings):
        # when 均不成立但存在旧受管区：清除残留（元数据/条件变更后同步）
        s9["assets"].append({
            "path": ".claude/settings.json",
            "action": "merge",
            "conflict": None,
            "backup_needed": True,
            "entries": [],
            "preview": [],
            "skipped": [],
        })
        _append_backup_need(plan, settings_path)
    else:
        s9["assets"].append({
            "path": ".claude/settings.json",
            "action": "skip",
            "conflict": None,
            "backup_needed": False,
            "detail": "when 条件均不成立，无权限条目生成",
        })
    s9["elapsed_ms"] = int((time.monotonic() - t_s9) * 1000)
    plan["steps"][STEP_PERMISSION_GATE] = s9

    # --- S10 codex inline：AGENTS.md 规则内联投影（新增） ---
    s10 = _step_skeleton(STEP_CODEX_INLINE)
    t_s10 = time.monotonic()
    s10["status"] = "ok"
    agents_path = root / "AGENTS.md"
    inline_block = render_codex_inline(
        rules_dir,
        code_reading_name=(CODE_READING_SOURCE_MAP[
            plan.get("project_type", "non-coding")
        ] if not (rules_dir / CODE_READING_TARGET).is_file()
          else CODE_READING_TARGET),
        budget=CODEX_INLINE_BUDGET,
    )
    s10["assets"].append({
        "path": "AGENTS.md",
        "action": "update" if agents_path.exists() else "create",
        "conflict": None,
        # 备份由 step 内写前自带（见 step_s10_codex_inline），不进屏障清单
        "backup_needed": False,
        "preview": inline_block,
    })
    s10["elapsed_ms"] = int((time.monotonic() - t_s10) * 1000)
    plan["steps"][STEP_CODEX_INLINE] = s10

    # --- S11 omp 桥：.agents/rules 软链 + .omp/AGENTS.md 受管活引用（新增） ---
    s11 = _step_skeleton(STEP_OMP_BRIDGE)
    t_s11 = time.monotonic()
    s11["status"] = "ok"
    bridge_actions, bridge_warns = _bridge_actions(
        rules_dir, root / ".agents" / "rules")
    for op, name in bridge_actions:
        s11["assets"].append({
            "path": f".agents/rules/{name}",
            "action": op,
            "conflict": "user-file" if op == "conflict-backup" else None,
            # 归档由 step 内写前自带；软链/物化本身无屏障备份
            "backup_needed": False,
        })
    if bridge_warns:
        plan.setdefault("warnings_preview", []).extend(bridge_warns)
    omp_md_path = root / ".omp" / "AGENTS.md"
    omp_existing = _safe_read(omp_md_path)
    s11["assets"].append({
        "path": ".omp/AGENTS.md",
        "action": ("unchanged" if omp_existing == OMP_AGENTS_MD_BODY
                   else ("update" if omp_existing is not None else "create")),
        "conflict": ("legacy-content" if omp_existing not in
                     (None, OMP_AGENTS_MD_BODY) else None),
        # 旧内容替换前备份归档（cadence/legacy），见 step_s11_omp_bridge
        "backup_needed": omp_existing not in (None, OMP_AGENTS_MD_BODY),
        "preview": OMP_AGENTS_MD_BODY,
    })
    s11["elapsed_ms"] = int((time.monotonic() - t_s11) * 1000)
    plan["steps"][STEP_OMP_BRIDGE] = s11

    return plan


def _step_skeleton(name: str) -> dict:
    """构造一个步骤骨架。"""
    return {
        "name": name,
        "status": "skip",
        "elapsed_ms": 0,
        "actions": [],
        "assets": [],
        "conflicts": [],
        "note": "",
    }


def _append_backup_need(plan: dict, target: Path) -> None:
    """将 target 加入 plan.backup_needs（去重，避免重复备份）。

    按规范字符串形式去重（M-4）：同一文件可能被多个步骤探测到，
    备份屏障只应备份一次。
    """
    backup_needs = plan.setdefault("backup_needs", [])
    key = str(target)
    if any(str(existing) == key for existing in backup_needs):
        return
    backup_needs.append(target)


def _detect_project_type(root: Path, intents: Intents) -> str:
    """判定项目类型（检测结果）：源码扫描 > 主工程配置 > non-coding。

    保留为 compute_plan 内部辅助（旧骨架入口）；完整语义见 detect_project。
    codex 五轮重构：仅返回检测结果，不应用 CLI（与 detect_project 一致）。
    """
    return detect_project(root, intents)["project_type"]


def detect_project(root: Path, intents: Intents) -> dict:
    """S1 项目类型检测（仅返回项目类型与检测证据）。

    用户裁决的项目类型规则（删除 s1:project-type-conflict 后）：detect 只负责自动检测，
    **完全不读取 intents**（既不应用 CLI --project-type，也不产生任何冲突）。最终
    project_type 的两模式裁决（no-interrupt 以检测为准、普通模式 CLI 仅提升）由
    compute_plan 在 detect 之上计算。intents 参数保留只为签名兼容（未来扩展）。
    """
    # 1) 自动检测：有界首命中源码扫描 → coding；否则查 6 个主工程配置；全无 → non-coding。
    detected_type = "non-coding"
    evidence = "none"
    source_hit = next(_iter_source_files(root), None)
    if source_hit is not None:
        detected_type = "coding"
        try:
            evidence = f"source: {source_hit.relative_to(root)}"
        except ValueError:
            evidence = f"source: {source_hit}"
    else:
        main_cfg = _detect_main_config(root)
        if main_cfg is not None:
            detected_type = "coding"
            evidence = f"main config: {main_cfg}"

    return {
        "project_type": detected_type,
        "evidence": evidence,
    }


# S1a-03：主工程配置清单（有界首命中扫描无源码时按此顺序查）。
_MAIN_CONFIGS = (
    "package.json",
    "pyproject.toml",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "build.gradle",
)


def _detect_main_config(root: Path) -> Optional[str]:
    """检测根下的主工程配置文件（6 个），返回首个命中名或 None。"""
    for name in _MAIN_CONFIGS:
        if (root / name).is_file():
            return name
    return None


def locate_templates() -> tuple:
    """模板定位：skill 自包含单源（契约「模板与脚本必须同源」）。

    唯一候选：SKILL_DIR/references/（rules/ 六件套 + openspec/config.yaml）。
    缺失任一 → TemplateError（列出缺失清单与重装建议）；不降级到任何外部路径。
    """
    references = SKILL_DIR / "references"
    rules_root = references / "rules"
    openspec_yaml = references / "openspec" / "config.yaml"
    missing = [
        f"references/rules/{name}"
        for name in TEMPLATE_REQUIRED
        if not (rules_root / name).is_file()
    ]
    if not openspec_yaml.is_file():
        missing.append("references/openspec/config.yaml")
    if missing:
        raise TemplateError(
            "skill 安装不完整（缺少模板文件）：\n  - "
            + "\n  - ".join(missing)
            + "\n请重新安装 skill 后重试。"
        )
    return rules_root, openspec_yaml


def _iter_source_files(root: Path):
    """有界扫描应用源码文件（尊重 PRUNE_DIRS 剪枝，first-match -quit 语义）。"""
    prune_set = set(PRUNE_DIRS)
    for dirpath, dirnames, filenames in os.walk(root):
        # 剪枝：原地修改 dirnames 跳过
        dirnames[:] = [d for d in dirnames if d not in prune_set]
        for fname in filenames:
            if fname.endswith(SOURCE_EXTS):
                yield Path(dirpath) / fname
                return  # first-match 即可判定 coding


def _load_kernel_source() -> str:
    """加载 L0 kernel 规范源（references/rules/agent-routing-kernel.md）。"""
    kernel = SKILL_DIR / "references" / "rules" / "agent-routing-kernel.md"
    try:
        return kernel.read_text(encoding="utf-8")
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# 执行阶段：step_* 桩（Task 5-9 实现）
# ---------------------------------------------------------------------------


def step_s1_detect(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S1 执行（Task 5 实现）：回填 project_type 与检测证据到报告。

    codex 五轮重构：project_type 已在 compute_plan 阶段按两模式规则计算为最终值。
    s1 决策消费机制已删除（无 s1 冲突）。
    """
    detect_result = detect_project(root, intents)
    report["project_type"] = plan.get("project_type") or detect_result["project_type"]
    report["evidence"] = detect_result["evidence"]


def step_s2_locate_templates(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S2 执行（Task 5 实现）：定位模板根路径并缓存到 plan/report 供后续步骤复用。"""
    try:
        rules_root, openspec_yaml = locate_templates()
    except TemplateError as exc:
        # 模板定位失败已在 compute_plan 记录；执行阶段不再重复抛出
        report.setdefault("templates", {})
        report["templates"]["error"] = str(exc)
        return
    plan["templates"] = {
        "rules_root": str(rules_root),
        "openspec_yaml": str(openspec_yaml),
    }
    report["templates"] = plan["templates"]


def _nonempty_lines(text: str) -> set[str]:
    return {line for line in text.splitlines() if line.strip()}


def _is_line_subset(existing: str, template: str) -> bool:
    """当前文件非空行是否全部存在于模板中（纯旧版、无用户新增）。"""
    return _nonempty_lines(existing) <= _nonempty_lines(template)


def _l1_marker(text: str) -> str | None:
    """返回 L1 文本中的框架版本标记行（含版本号）。"""
    for line in text.splitlines():
        stripped = line.rstrip()
        if stripped.startswith(L1_MARKER_PREFIX) and stripped.endswith("-->"):
            return stripped
    return None


def _historical_l1_base(existing: str, template: str) -> str | None:
    """用单份历史正文按序认领框架行。并列候选只能认领双方都能证明的位置。"""
    marker = _l1_marker(existing)
    if marker is None:
        return None
    lines = existing.splitlines()
    comparable = [line.rstrip() if line.rstrip() == marker else line for line in lines]
    sources = [s for s in KNOWN_L1_VERSIONS.values() if _l1_marker(s) == marker]
    if _l1_marker(template) == marker:
        sources.append(template)
    # 完整模板后追加的任意文本（包括另一历史版本的逐字原句）都属于项目。
    for source in sorted(sources, key=len, reverse=True):
        original = source.splitlines()
        if comparable[:len(original)] == original:
            if source == template:
                return None
            return "\n".join(lines[:len(original)]) + ("\n" if existing.endswith("\n") else "")

    # 兼容删节旧版或在框架正文中插入用户段落。保留未匹配的每个出现位置。
    candidates = []
    for source in sources:
        original = source.splitlines()
        matcher = difflib.SequenceMatcher(None, original, comparable, autojunk=False)
        blocks = matcher.get_matching_blocks()
        matches = {j for _, start, size in blocks for j in range(start, start + size)
                   if comparable[j].strip()}
        # 用户新增标题以下是项目正文，即使它恰好与其他版本逐字相同。
        headings = {line for line in original if line.startswith("#")}
        renamed = set()
        for op, i, end_i, j, end_j in matcher.get_opcodes():
            if op == "replace":
                # 同一段中标题与邻接正文可以一起改。只有层级序列相同才识别为改名。
                old_heads = [m[1] for line in original[i:end_i] if (m := re.match(r"^(#{1,6})\s", line))]
                new_heads = [(k, m[1]) for k in range(j, end_j) if (m := re.match(r"^(#{1,6})\s", comparable[k]))]
                if old_heads == [level for _, level in new_heads]:
                    renamed.update(k for k, _ in new_heads)
        user_level = None
        for i, line in enumerate(comparable):
            heading = re.match(r"^(#{1,6})\s", line)
            if heading:
                level = len(heading[1])
                if user_level is None or level <= user_level:
                    user_level = None if line in headings or i in renamed else level
            if user_level is not None:
                matches.discard(i)
        # 标记、文档标题和至少一条正文提供版本依据。
        if len(matches) < 3 or not any(comparable[j] == marker for j in matches):
            continue
        candidates.append((matches, source))
    if not candidates:
        return None
    size = max(len(indices) for indices, _ in candidates)
    best = [(indices, source) for indices, source in candidates if len(indices) == size]
    if any(source == template for _, source in best):
        return None
    claims = set.intersection(*(indices for indices, _ in best))
    return "\n".join(line for i, line in enumerate(lines) if i in claims or not line.strip()) + "\n"


def _l1_overlay_repairs(root: Path, overlay: str | None):
    """重放 462e56cf 的已知错误提取，再按实装历史正文提取真正的项目差异。"""
    if not overlay or "## 旧版本差异（provisional，非用户禁用）" not in overlay:
        return
    fallback = KNOWN_L1_VERSIONS.get("workflow-v1-f681c587")
    if not fallback:
        return
    # 先识别无定制的已知旧版。在带项目改写的安装中，备份屏障保留了原输入。
    sources = (source for source in KNOWN_L1_VERSIONS.values() if _l1_marker(source) == L1_V1_MARKER)
    archives = (root / "cadence/legacy").glob(f"[0-9]*/.claude/rules/{L1_RULE_FILENAME}")
    normalized = overlay.replace("\r\n", "\n")
    seen = set()
    for original in itertools.chain(sources, (_safe_read(path) for path in archives)):
        if not original or original in seen or _l1_marker(original) != L1_V1_MARKER:
            continue
        seen.add(original)
        old, changed = cadence_state.build_overlay_body(L1_RULE_FILENAME, fallback, original, "template-fallback")
        if not changed:
            continue
        batch = "\n".join(old.splitlines()[1:-1]).strip()
        if batch not in normalized:
            continue
        baseline = _historical_l1_base(original, "")
        if baseline is None:
            continue
        corrected, has_user = cadence_state.build_overlay_body(L1_RULE_FILENAME, baseline, original, "historical-v1")
        yield batch, "\n".join(corrected.splitlines()[1:-1]).strip() if has_user else "## 用户新增\n（无）"


def _rule_overlay_base(root: Path, rel: str, existing: str, template: str) -> tuple[str, str]:
    """预演与发布采用同一基线。无记录的历史 L1 按原位置认领历史模板框架行。"""
    recorded = cadence_state.get_rule_base(root, rel)
    if recorded is not None:
        return recorded, "manifest"
    if rel == f".claude/rules/{L1_RULE_FILENAME}":
        historical = _historical_l1_base(existing, template)
        if historical is not None:
            marker = _l1_marker(existing) or ""
            version = marker[len(L1_MARKER_PREFIX):].split(" ", 1)[0] or "v1"
            return historical, f"historical-{version}"
    return template, "template-fallback"


def _clean_l1_overlay(
    root: Path, rules_dir: Path, target_name: str, report: dict, actions_log: list,
) -> bool:
    """清理已有 overlay 自动区中可溯源的旧框架残留；返回是否写入。"""
    overlay_target = cadence_state.overlay_path(rules_dir, target_name)
    existing_overlay = _safe_read_exact(overlay_target)
    if existing_overlay is None:
        return False
    cleaned, changed = cadence_state.repair_extracted_region(
        existing_overlay, target_name, _l1_overlay_repairs(root, existing_overlay),
    )
    if not changed:
        return False
    backup_path = backup_file(overlay_target, root)
    report.setdefault("backups", []).append({
        "file": str(overlay_target),
        "backup": str(backup_path),
    })
    atomic_write(overlay_target, cleaned)
    actions_log.append({
        "path": f".claude/rules/{overlay_target.name}",
        "action": "overlay-cleaned",
        "branch": "framework-cleanup",
    })
    return True


def step_s3_rules_files(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S3 执行（Task 6 实现）。

    处理框架受管规则、按项目类型单选来源并落地为 code-usage.md、L1 独立分支，
    以及显式启用或已存在的 Playwright。每个资产按 compute_plan 探测的状态执行：
      * create：读模板 atomic_write；
      * skip：不处理；
      * drift（框架受管规则）：两模式统一权威全覆盖为模板内容，不调 merge_markdown；
        内容==模板则幂等跳过；
      * upgrade/replace（L1）：独立版本化分支，不调 merge_markdown；两模式统一替换为当前模板；
      * 历史 code-usage-coding.md/code-usage-noncoding.md：独立复制归档后移除原位。
    """
    templates_info = plan.get("templates", {}) or {}
    rules_root_str = templates_info.get("rules_root")
    if not rules_root_str:
        return
    rules_root = Path(rules_root_str)
    rules_dir = root / ".claude" / "rules"
    s3_step = (plan.get("steps", {}) or {}).get(STEP_RULES_FILES, {})
    assets = s3_step.get("assets", []) or []
    actions_log: list = []

    # 迁移历史框架产物（屏障外独立归档，因为这些文件不在 backup_needs 清单）。
    for legacy_name in CODE_USAGE_LEGACY_FILES:
        legacy_path = rules_dir / legacy_name
        if legacy_path.exists():
            backup_path = backup_file(legacy_path, root)
            report.setdefault("backups", []).append({
                "file": str(legacy_path),
                "backup": str(backup_path),
            })
            legacy_path.unlink()
            actions_log.append({
                "path": f".claude/rules/{legacy_name}",
                "action": "migrated-legacy",
                "backup": str(backup_path),
            })

    for asset in assets:
        target_name = Path(asset["path"]).name
        template_source = asset.get("template_source", target_name)
        target = rules_dir / target_name
        action = asset.get("action")
        conflict = asset.get("conflict")
        # 模板来源可不同于落地名（code-usage.md 单选 coding/non-coding 来源）；
        # .get 兜底兼容既有手工构造 asset 的测试和外部调用。
        try:
            template_text = (rules_root / template_source).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            template_text = ""
        if not template_text:
            actions_log.append({"path": asset["path"], "action": "skip", "reason": "模板缺失"})
            continue

        if action == "create":
            ensure_parent(target)
            atomic_write(target, template_text)
            cadence_state.record_rule_base(root, asset["path"], template_text)
            if target_name == L1_RULE_FILENAME:
                _clean_l1_overlay(root, rules_dir, target_name, report, actions_log)
            actions_log.append({"path": asset["path"], "action": "created"})
            continue
        if action == "skip" or conflict is None:
            if target.exists() and _safe_read(target) == template_text:
                cadence_state.record_rule_base(root, asset["path"], template_text)
            # 主规则无漂移时仍清理 overlay 内可溯源的旧框架残留。
            if target_name == L1_RULE_FILENAME and template_text:
                _clean_l1_overlay(root, rules_dir, target_name, report, actions_log)
            actions_log.append({"path": asset["path"], "action": "skipped"})
            continue

        # 冲突资产（conflict 非空）。

        # --- 框架受管规则文件：用户差异抽取到 overlay，文件本身保持纯净 ---
        existing_text = _safe_read(target)
        if existing_text == template_text:
            cadence_state.record_rule_base(root, asset["path"], template_text)
            if target_name == L1_RULE_FILENAME:
                _clean_l1_overlay(root, rules_dir, target_name, report, actions_log)
            actions_log.append({
                "path": asset["path"],
                "action": "unchanged",
                "branch": "authoritative-idempotent",
            })
            continue
        rel = f".claude/rules/{target_name}"
        base_text, base_origin = _rule_overlay_base(root, rel, existing_text or "", template_text)
        if target_name != L1_RULE_FILENAME and base_origin == "template-fallback" and _is_line_subset(existing_text or "", template_text):
            atomic_write(target, template_text)
            cadence_state.record_rule_base(root, rel, template_text)
            actions_log.append({
                "path": asset["path"], "action": "overwritten", "branch": "old-version-subset",
            })
            continue
        if base_origin == "template-fallback":
            report.setdefault("warnings", []).append({
                "code": "BASE_MISSING",
                "file": rel,
                "message": "无历史基线，按当前模板保守抽取用户差异",
                "detail": {},
            })
            report.setdefault("pending", []).append({
                "asset": rel,
                "reason": "base-missing",
                "detail": "overlay 抽取以当前模板为保守基线",
            })
        overlay_target = cadence_state.overlay_path(rules_dir, target_name)
        existing_overlay = _safe_read_exact(overlay_target)
        new_overlay, overlay_changed = cadence_state.merge_overlay(
            existing_overlay, target_name, base_text, existing_text or "",
            base_origin,
            repairs=_l1_overlay_repairs(root, existing_overlay) if target_name == L1_RULE_FILENAME else (),
        )
        if overlay_changed and new_overlay is not None:
            if overlay_target.exists():
                overlay_backup = backup_file(overlay_target, root)
                report.setdefault("backups", []).append({
                    "file": str(overlay_target),
                    "backup": str(overlay_backup),
                })
                if existing_overlay is None:
                    report.setdefault("warnings", []).append({
                        "code": "OVERLAY_UNREADABLE_ARCHIVED",
                        "file": str(overlay_target),
                        "message": "overlay 无法按 UTF-8 读取，已归档后重建",
                        "detail": {},
                    })
            atomic_write(overlay_target, new_overlay)
            actions_log.append({
                "path": f".claude/rules/{overlay_target.name}",
                "action": "overlay-extracted",
                "branch": base_origin,
            })
        atomic_write(target, template_text)
        cadence_state.record_rule_base(root, rel, template_text)
        actions_log.append({
            "path": asset["path"],
            "action": "overwritten",
            "branch": "overlay-extracted",
        })

    # codex 终审 I5 / OP-01：可选规则完整性检查（两模式同动作）。
    # 规则文件与摘要均存在 → 视为已启用，仅检查完整性并报告结果；
    # 文件与摘要不重写。摘要缺失时由 S4 规则章节规范化（SM-02）处理。
    optional_rules = [CODE_READING_TARGET]
    if intents.enable_playwright:
        optional_rules.append(PLAYWRIGHT_RULE_FILE)
    for opt in optional_rules:
        if not (rules_dir / opt).exists():
            continue
        summary_ref = f".claude/rules/{opt}"
        summary_present = False
        for entry_name in ("CLAUDE.md", "AGENTS.md"):
            entry_text = _safe_read(root / entry_name)
            if entry_text and summary_ref in entry_text:
                summary_present = True
                break
        actions_log.append({
            "path": f".claude/rules/{opt}",
            "action": "optional-integrity",
            "branch": "op-01",
            "result": "ok" if summary_present else "summary-missing",
            "detail": (
                "规则文件与摘要均已存在（视为已启用）"
                if summary_present else "摘要缺失（S4 规则章节规范化将处理）"
            ),
        })

    # 回写 actions 到报告 step。
    _record_step_actions(report, STEP_RULES_FILES, actions_log)


def _safe_read(path: Path) -> Optional[str]:
    """安全读取文件文本，失败返回 None。"""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _safe_read_exact(path: Path) -> Optional[str]:
    """读取文本但保留原有换行字节（用于改写 overlay 时保护手写区）。"""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def _record_step_actions(report: dict, step_name: str, actions: list) -> None:
    """将执行动作回写到报告对应 step 的 actions 字段。"""
    for step in report.get("steps", []):
        if step.get("name") == step_name:
            existing = step.get("actions") or []
            existing.extend(actions)
            step["actions"] = existing
            return
    # 未找到对应 step（异常路径）→ 追加一个最小 step 记录。
    report.setdefault("steps", []).append({
        "name": step_name, "status": "ok", "action": None,
        "reason": "", "elapsed_ms": 0, "assets": [], "conflicts": [],
        "actions": list(actions),
    })


def _record_step_elapsed(report: dict, step_name: str, elapsed_ms: int) -> None:
    """将执行阶段真实耗时回写到报告对应 step 的 elapsed_ms 字段（codex 终审 I4）。"""
    for step in report.get("steps", []):
        if step.get("name") == step_name:
            step["elapsed_ms"] = elapsed_ms
            return
    report.setdefault("steps", []).append({
        "name": step_name, "status": "ok", "action": None,
        "reason": "", "elapsed_ms": elapsed_ms, "assets": [],
        "conflicts": [], "actions": [],
    })


def _record_step_conflicts(report: dict, step_name: str, conflicts: list) -> None:
    """将执行阶段产生的冲突回写到报告对应 step 的 conflicts 字段。

    用于 HM-03 等不进 decisions 机制、直接报告的冲突（仅记录，不阻塞）。
    """
    for step in report.get("steps", []):
        if step.get("name") == step_name:
            existing = step.get("conflicts") or []
            existing.extend(conflicts)
            step["conflicts"] = existing
            return
    report.setdefault("steps", []).append({
        "name": step_name, "status": "ok", "action": None,
        "reason": "", "elapsed_ms": 0, "assets": [],
        "conflicts": list(conflicts), "actions": [],
    })



def _known_framework_lines() -> set[str]:
    """收集已知框架文本行，供 loss guard 判定删除是否可归属。"""
    # v0 只有受支持的标记对，无历史正文文件。未知正文仍受损失保护。
    known: set[str] = set(_l0_markers("v0"))
    rules_root = SKILL_DIR / "references" / "rules"
    for path in rules_root.rglob("*.md"):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        known.update(line for line in text.splitlines() if line.strip())
    for entry in ("CLAUDE.md", "AGENTS.md"):
        for ptype in ("coding", "non-coding"):
            try:
                rendered = render_mandatory_section(entry, ptype, set())
            except Exception:
                continue
            known.update(line for line in rendered.splitlines() if line.strip())
    return known


def _managed_lines_from_entry(existing: str, entry_name: str = "CLAUDE.md") -> set[str]:
    """返回入口中可归属框架的原始行，供 loss guard 校验。"""
    managed: set[str] = set()
    lines = existing.splitlines()
    if entry_name == "AGENTS.md" and next(_legacy_agents_role_indices(lines), None) is not None:
        managed.add(_AGENTS_LEGACY_CODING_ROLE_LINE)
    # L0 受管区块
    begin = next((i for i, line in enumerate(lines) if line.strip() == L0_BEGIN), None)
    end = next((i for i, line in enumerate(lines) if line.strip() == L0_END), None)
    if begin is not None and end is not None and begin < end:
        known_l0 = _known_l0_lines(_load_kernel_source())
        managed.update(
            line for line in lines[begin:end + 1] if line in known_l0
        )
    # ## 强制规则 内的规范 H3 条目
    h2 = [i for i, line in _unfenced_lines(lines, 0) if line.strip() == "## 强制规则"]
    if h2:
        start = h2[0]
        end_idx = _fence_aware_section_end(lines, start)
        canonical_keys = {
            normalize_title(title) for _markers, title, _c, _a
            in _canonical_rules_for(set())
        }
        playwright_key = normalize_title(CANONICAL_RULE_PLAYWRIGHT[1])
        playwright_body = (
            CANONICAL_RULE_PLAYWRIGHT[2]
            if entry_name == "CLAUDE.md" else CANONICAL_RULE_PLAYWRIGHT[3]
        )
        playwright_lines = {
            line for line in playwright_body.splitlines() if line.strip()
        }
        seen_managed: set[str] = set()
        for block in split_blocks("\n".join(lines[start + 1:end_idx]), level=3):
            if block.key.lower() in {playwright_key.lower(), "playwright"}:
                body_nonblank = [line for line in block.body_lines if line.strip()]
                if not body_nonblank or all("playwright.md" in line for line in body_nonblank):
                    managed.update(line for line in block.raw_lines if line.strip())
                continue
            if block.key in canonical_keys:
                if block.key in seen_managed:
                    continue  # 重复同名块属于用户内容，不得算作受管区
                seen_managed.add(block.key)
                managed.update(line for line in block.raw_lines if line.strip())
                continue
            if "serena" in block.key.lower():
                managed.update(line for line in block.raw_lines if line.strip())
    return managed


def _assert_no_user_loss(existing: str, candidate: str, entry_name: str) -> None:
    """任何被删除的非空行必须属于已知框架文本或受管区，否则失败关闭。"""
    if not existing or existing == candidate:
        return
    if "<!-- cadence-knowledge-base:" in existing:
        kb = _knowledge_base_entry(existing, _load_kernel_source(), entry_name)
        if kb:
            # 只豁免完整命中的原区块，外部的同名行仍需独立检查。
            if kb.block not in candidate:
                raise PublishError(f"{entry_name}:{kb.line} 知识库入口未完整保留")
            existing = kb.restore(kb.outside)
    before = existing.splitlines()
    after = set(candidate.splitlines())
    removed = [line for line in before if line.strip() and line not in after]
    if not removed:
        return
    known = _known_framework_lines()
    known.update(RETIRED_ENTRY_LINES)
    managed = _managed_lines_from_entry(existing, entry_name)
    unaccounted = [
        line for line in removed
        if line not in known
        and line not in managed
    ]
    if unaccounted:
        preview = " | ".join(unaccounted[:3])
        raise PublishError(
            f"loss guard 拦截：{entry_name} 有 {len(unaccounted)} 行无法归属，"
            f"拒绝静默删除；示例：{preview}"
        )


def _record_pending_from_warnings(report: dict, warnings: list[dict], entry_name: str) -> None:
    for warning in warnings:
        if warning.get("code") == "UNIT_CONFLICT_USER_WINS":
            report.setdefault("pending", []).append({
                "asset": entry_name,
                "reason": "user-override",
                "detail": warning.get("detail", {}),
            })


def step_s4_entry_files(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S4 执行（Task 6 实现）：双入口统一预检 + 单次写入。

    流程（简报 Step 4）：
      1. 各入口在内存合成最终文本（入口不存在 → BASE 文本为基线）；
      2. L0 插入位置 = 首个 `## 强制规则` 前；无则文件说明后；
      3. drift/upgrade/broken → 替换/修复 L0 区块为规范源，区块外内容逐字保留；
      4. 强制规则章节按规范化语义收敛；项目配置开关按规范落位；
      5. 规范化产生的 warnings 汇总到顶层报告，不影响 overall；
      6. 各一次 atomic_write（全局备份屏障已由 run_apply 完成）。
    """
    kernel_source = _load_kernel_source()
    if not kernel_source:
        return
    project_type = plan.get("project_type", "non-coding")
    s4_step = (plan.get("steps", {}) or {}).get(STEP_ENTRY_FILES, {})
    assets = s4_step.get("assets", []) or []
    actions_log: list = []
    existing_rule_files = _entry_rule_files(root, plan)

    for asset in assets:
        entry_name = asset["path"]
        entry_path = root / entry_name
        state = asset.get("conflict")  # None=skip/create, 或 insert/drift/upgrade/broken
        action = asset.get("action")
        base_text = render_base_entry(
            entry_name, project_type, existing_rule_files
        )

        if action == "skip" or (state is None and action != "create"):
            # codex 终审 I2：L0 skip 状态也执行章节规范化（SM-02/03、
            # S4 单次完成 L0 与规则章节；L0 区块处理与规则章节是独立动作）。
            # 内容无变化时不写盘（保持幂等，L0-02/SM-01）。
            existing = _safe_read(entry_path)
            if existing is None:
                actions_log.append({"path": entry_name, "action": "skipped", "branch": "skip-unreadable"})
                continue
            composed, warnings = _compose_entry(
                existing, kernel_source, state="skip",
                project_type=project_type,
                entry_name=entry_name, existing_rule_files=existing_rule_files,
            )
            report.setdefault("warnings", []).extend(warnings)
            _record_pending_from_warnings(report, warnings, entry_name)
            if composed != existing:
                _assert_no_user_loss(existing, composed, entry_name)
                atomic_write(entry_path, composed)
                actions_log.append({"path": entry_name, "action": "updated", "branch": "skip-backfill"})
            else:
                actions_log.append({"path": entry_name, "action": "skipped", "branch": "skip"})
            continue

        # 入口不存在 → 以 BASE 为基线，状态视为 create。
        if action == "create" and not entry_path.exists():
            composed, warnings = _compose_entry(
                base_text, kernel_source, state="create",
                project_type=project_type,
                entry_name=entry_name, existing_rule_files=existing_rule_files,
            )
            report.setdefault("warnings", []).extend(warnings)
            ensure_parent(entry_path)
            atomic_write(entry_path, composed)
            actions_log.append({"path": entry_name, "action": "created", "branch": "base-created"})
            continue

        # 入口存在且状态为 insert/upgrade/dedup/drift/broken。
        existing = _safe_read(entry_path) or ""
        # insert/upgrade/dedup 为确定性动作，不走 decisions：insert 直接插入；
        # upgrade 和 dedup 在全局备份屏障通过后分别升级/归并为当前版本。
        if action in ("insert", "upgrade", "dedup"):
            composed, warnings = _compose_entry(
                existing, kernel_source, state=state or action,
                project_type=project_type,
                entry_name=entry_name, existing_rule_files=existing_rule_files,
            )
            report.setdefault("warnings", []).extend(warnings)
            _record_pending_from_warnings(report, warnings, entry_name)
            _assert_no_user_loss(existing, composed, entry_name)
            atomic_write(entry_path, composed)
            actions_log.append({"path": entry_name, "action": "updated", "branch": action})
            continue
        # drift/broken → 两模式统一：屏障归档后以规范源当前版本替换/安全归并，
        # 不经用户决策；区块外内容逐字保留（L0-B2）。
        composed, warnings = _compose_entry(
            existing, kernel_source, state=state or "insert",
            project_type=project_type,
            entry_name=entry_name, existing_rule_files=existing_rule_files,
        )
        report.setdefault("warnings", []).extend(warnings)
        _record_pending_from_warnings(report, warnings, entry_name)
        _assert_no_user_loss(existing, composed, entry_name)
        atomic_write(entry_path, composed)
        actions_log.append({"path": entry_name, "action": "updated", "branch": f"authoritative-{state}"})

    _record_step_actions(report, STEP_ENTRY_FILES, actions_log)


def _compose_entry(existing: str, l0_source: str, *, state: str,
                   project_type: str,
                   entry_name: str,
                   existing_rule_files: set[str] | None = None) -> tuple:
    """合成入口文件最终文本，返回 ``(text, warnings)``。

    L0 处理：skip 保持现有规范块；create 直接插入；insert、upgrade、dedup、
    drift、broken 均统一调用 `_normalize_l0_to_single_block`，安全移除可处理
    标记并生成唯一当前版本块。dedup 保留首个当前块；若其内容漂移，下一轮
    会按 drift 再收敛一次（已知两轮收敛风险，按当前契约不改变该行为）。

    无论 L0 状态如何（skip/insert/upgrade/dedup/drift/broken/create），均执行强制规则
    章节规范化与产物开关归并；L0 区块处理与规则章节是独立动作。
    规则章节规范化保留可识别的用户块；
    区块外用户内容保留（L0-B2）。
    """
    kb = _knowledge_base_entry(existing, l0_source, entry_name)
    text = kb.outside if kb else existing
    if existing_rule_files is None:
        existing_rule_files = set()

    # 仅迁移默认角色小节中仍与旧模板完全一致的 Coding 项目条目。
    if entry_name == "AGENTS.md" and _AGENTS_LEGACY_CODING_ROLE_LINE in text:
        lines = text.split("\n")
        for index in _legacy_agents_role_indices(lines):
            lines[index] = _AGENTS_CODING_ROLE_LINE
        text = "\n".join(lines)

    # --- 步骤 1：规范化 L0 ---
    l0_warnings: list[dict] = []
    if kb and kb.moved:
        # 原位置可能仍位于强制规则章节内，取出后按新入口的安全落点插入。
        text = _insert_l0_block(text, l0_source)
    elif state == "skip":
        pass
    elif state == "create":
        # BASE 基线本身无 L0 → 插入。
        text = _insert_l0_block(text, l0_source)
    elif state in ("insert", "upgrade", "dedup", "drift", "broken"):
        # 所有非收敛态统一走确定性归并：移除全部版本的完整区块，剥离
        # 孤立标记，重新注入单一当前版本区块。drift 的替换语义同样只
        # 影响受管区块，区块外文本逐字保留。
        text, l0_warnings = _normalize_l0_to_single_block(text, l0_source)
        for warning in l0_warnings:
            warning.setdefault("file", entry_name)
        # warning 在最终返回值中与强制规则 warning 合并。
    # --- 步骤 2：强制规则章节规范化（I2：全状态执行）---
    text, warnings = _normalize_mandatory_rules(
        text, entry_name, project_type, existing_rule_files
    )
    warnings = l0_warnings + warnings

    # --- 步骤 3：产物自动提交开关（缺失时默认关闭；用户值保留）---
    text, toggle_warnings = _ensure_commit_toggle(text, entry_name)
    warnings.extend(toggle_warnings)
    if kb:
        text = kb.restore(text)
        if kb.custom:
            warnings.append(kb.warning(entry_name))

    return text, warnings


def _insert_l0_block(text: str, l0_source: str) -> str:
    """优先在围栏外的强制规则或知识库边界前插入 L0，否则置于 H1 简介之后。

    无 H1 时退化为插入文件开头。L0 区块前后各保留一个空行分隔；若
    L0_BEGIN 已存在则不重复插入。
    """
    if L0_BEGIN in text:
        return text
    lines = text.splitlines()
    insert_idx = next((i for i, line in _unfenced_lines(lines, 0)
                       if line.strip() in ("## 强制规则", _KB_BOUNDARY)), None)
    if insert_idx is None:
        h1_idx = next(
            (idx for idx, line in enumerate(lines) if line.startswith("# ")), None
        )
        if h1_idx is None:
            insert_idx = 0
        else:
            insert_idx = h1_idx + 1
            while insert_idx < len(lines) and not lines[insert_idx].strip():
                insert_idx += 1
            if insert_idx < len(lines) and not lines[insert_idx].lstrip().startswith("#"):
                while insert_idx < len(lines) and lines[insert_idx].strip():
                    insert_idx += 1
                while insert_idx < len(lines) and not lines[insert_idx].strip():
                    insert_idx += 1
    block_lines = l0_source.splitlines()
    # 组装：[原有前部] + 空行 + L0 区块 + 空行 + [原有后部]
    head = lines[:insert_idx]
    tail = lines[insert_idx:]
    parts = []
    if head:
        parts.extend(head)
        if head[-1].strip() != "":
            parts.append("")
    parts.extend(block_lines)
    parts.append("")
    parts.extend(tail)
    return "\n".join(parts)


def _remove_l0_ranges(text: str, ranges: list[tuple[int, int, bool]]) -> str:
    """删除经裁剪的 L0 区间，合并重叠范围后再倒序处理。

    所有区间索引均基于原文本。先合并同类重叠/相邻区间，确保后续倒序删除
    不会因前次删除改变后次的索引。完整块压缩边界空行；marker 行仅移除自身。
    """
    merged: list[tuple[int, int, bool]] = []
    for start, end, is_block in sorted(ranges):
        if merged and start <= merged[-1][1]:
            old_start, old_end, old_is_block = merged[-1]
            merged[-1] = (
                old_start,
                max(old_end, end),
                old_is_block or is_block,
            )
        else:
            merged.append((start, end, is_block))

    result = text
    for start, end, is_block in reversed(merged):
        before = result[:start]
        after = result[end:]
        if not is_block:
            result = before + after
            continue
        before = before.rstrip("\n")
        after = after.lstrip("\n")
        if before and after:
            result = before + "\n\n" + after
        elif before:
            result = before + "\n"
        elif after:
            result = after
        else:
            result = ""
    return result


def _l0_marker_line_range(text: str, event: dict) -> tuple[int, int]:
    """返回孤立 marker 的完整行范围（含换行）；marker 正文不会被保留。"""
    start = text.rfind("\n", 0, event["start"]) + 1
    end = text.find("\n", event["end"])
    return start, len(text) if end == -1 else end + 1


def _known_l0_lines(l0_source: str) -> set[str]:
    known: set[str] = set()
    for text in [l0_source, *L0_OLD_SOURCES.values()]:
        known.update(line for line in text.splitlines() if line.strip())
    return known


def _normalize_l0_to_single_block(text: str, l0_source: str) -> tuple[str, list[dict]]:
    """将混合版本、重复或残留标记收敛为一个当前版本 L0 区块。

    只移除经安全配对的完整区块；若 begin 之前有另一个任意版本 begin，
    前者是孤儿，只删除自身标记行，用户正文不被跨区块吞掉。重复当前版本
    区块保留首个，删除其余块并记录 ``L0_DEDUP``。
    """
    pairs, orphans = _analyze_l0_markers(text)
    current_pairs = [
        pair for pair in pairs if pair[0]["version"] == L0_CURRENT_VERSION
    ]
    current_pair_count = len(current_pairs)
    current_orphan_count = sum(
        1 for event in orphans if event["version"] == L0_CURRENT_VERSION
    )
    # 合同要求重复当前区块保留首个；其它版本完整块仍全部移除并迁移。
    # 若完整块内部存在孤儿 marker，该块的边界无法再安全地声明为受管内容：
    # 只剥离它的首尾 marker 行以保留全部内部用户文本，避免删除范围重叠。
    kept_pair = current_pairs[0] if current_pair_count > 1 else None
    pairs_to_remove = [pair for pair in pairs if pair != kept_pair]
    known_l0 = _known_l0_lines(l0_source)
    user_lines: list[str] = []
    for begin, end in pairs_to_remove:
        body = text[begin["end"]:end["start"]]
        for line in body.splitlines():
            if line.strip() and line not in known_l0 and line not in user_lines:
                user_lines.append(line)
    orphan_ranges = [
        _l0_marker_line_range(text, event) for event in orphans
    ]
    ranges: list[tuple[int, int, bool]] = [
        (*marker_range, False) for marker_range in orphan_ranges
    ]
    for begin, end in pairs_to_remove:
        pair_range = (begin["start"], end["end"])
        contaminated = any(
            marker_start < pair_range[1] and pair_range[0] < marker_end
            for marker_start, marker_end in orphan_ranges
        )
        if contaminated:
            ranges.extend([
                (*_l0_marker_line_range(text, begin), False),
                (*_l0_marker_line_range(text, end), False),
            ])
        else:
            ranges.append((*pair_range, True))
    if len(pairs) == 1 and not orphans:
        # 原位升级保留前后用户段落的边界，包括 Markdown 围栏。
        begin, end = pairs[0]
        normalized = text[:begin["start"]] + l0_source.rstrip("\n") + text[end["end"]:]
    else:
        normalized = _remove_l0_ranges(text, ranges)
        normalized = _insert_l0_block(normalized, l0_source)
    warnings: list[dict] = []
    if user_lines:
        end_pos = normalized.find(L0_END)
        insert_at = normalized.find("\n", end_pos)
        if insert_at == -1:
            insert_at = len(normalized)
        block = (
            "\n<!-- cadence-user-l0-extra:start -->\n"
            + "\n".join(user_lines)
            + "\n<!-- cadence-user-l0-extra:end -->\n"
        )
        normalized = normalized[:insert_at + 1] + block + normalized[insert_at + 1:]
        warnings.append({
            "code": "L0_USER_LINES_RELOCATED",
            "message": "L0 区块内的用户行已迁到区块外保留",
            "detail": {"lines": user_lines},
        })
    if current_pair_count > 1 or current_orphan_count:
        warnings.append({
            "code": "L0_DEDUP",
            "message": "存在重复或孤立的当前版本 L0 标记，已归并为单一区块",
            "detail": {
                "count": current_pair_count,
                "orphan_markers": current_orphan_count,
            },
        })
    return normalized, warnings


def _split_into_blocks(lines: list[str]) -> list[tuple[str, list[str]]]:
    """将强制规则章节切为 H3 整块和独立的非标题行。

    H3 标题及其后续内容必须整体移动，避免用户小节在规范化时被拆散。
    空行只作为 H3 块内部的排版内容保留，章节边界处的连续空行忽略。
    """
    blocks: list[tuple[str, list[str]]] = []
    heading_block: list[str] | None = None
    after_heading_blank = False

    def flush_heading_block() -> None:
        nonlocal heading_block
        if heading_block:
            while heading_block and not heading_block[-1].strip():
                heading_block.pop()
            if heading_block:
                blocks.append(("heading-block", heading_block))
        heading_block = None

    for line in lines:
        if line.lstrip().startswith("### "):
            flush_heading_block()
            heading_block = [line]
            after_heading_blank = False
        elif heading_block is not None:
            if not line.strip():
                heading_block.append(line)
                after_heading_blank = True
            elif after_heading_blank:
                # 空行后不是同一 H3 的紧邻正文，视为用户独立内容。否则该
                # 用户行会被归入权威 H3，在下一次收敛时随框架块一同删除。
                flush_heading_block()
                blocks.append(("line", [line]))
                after_heading_blank = False
            else:
                heading_block.append(line)
        elif line.strip():
            blocks.append(("line", [line]))
    flush_heading_block()
    return blocks


def _normalize_mandatory_rules_legacy(
    text: str, entry_name: str, project_type: str,
    existing_rule_files: set[str],
) -> tuple[str, list[dict]]:
    """将首个 ``## 强制规则`` 章节收敛到权威规则清单。

    权威条目总是由渲染器重建，因此编号、标题、入口文案和条件项不会受旧
    文本影响。无法识别为权威条目的用户块则原样移动到权威条目之后。
    """
    warnings_out: list[dict] = []
    rules = _canonical_rules_for(existing_rule_files)
    trailing_newline = text.endswith("\n")
    lines = text.splitlines()

    def finish(result_lines: list[str]) -> str:
        rendered = "\n".join(result_lines)
        if trailing_newline and not rendered.endswith("\n"):
            rendered += "\n"
        return rendered
    h2_idx = [i for i, line in _unfenced_lines(lines, 0) if line.strip() == "## 强制规则"]
    if not h2_idx:
        section_lines = render_mandatory_section(
            entry_name, project_type, existing_rule_files
        ).splitlines()
        end_marker_idx = next(
            (i for i, line in enumerate(lines) if line.strip() == L0_END), None
        )
        if end_marker_idx is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(section_lines)
        else:
            lines[end_marker_idx + 1:end_marker_idx + 1] = [""] + section_lines
        return finish(lines), warnings_out

    if len(h2_idx) > 1:
        warnings_out.append({
            "code": "DUPLICATE_H2", "file": entry_name,
            "message": "存在多个 ## 强制规则，仅规范化首个",
            "detail": {"count": len(h2_idx)},
        })
    start = h2_idx[0]
    end = _fence_aware_section_end(lines, start)

    canonical_rules = {title: markers for markers, title, _c, _a in rules}
    rebuilt = render_mandatory_section(
        entry_name, project_type, existing_rule_files
    ).splitlines()
    first_rule = next(
        (i for i, line in enumerate(rebuilt) if line.startswith("### 1.")),
        len(rebuilt),
    )
    standard_preamble = {
        line for line in rebuilt[1:first_rule] if line.strip()
    }
    user_blocks: list[list[str]] = []
    seen: set[str] = set()
    for _kind, block in _split_into_blocks(lines[start + 1:end]):
        block_text = "\n".join(block)
        if len(block) == 1 and block[0] in standard_preamble:
            continue
        if any(retired in block_text for retired in RETIRED_RULE_FILES):
            continue
        # Playwright 是唯一按目标项目实际规则文件条件启用的摘要项：目标项目
        # 未启用 playwright.md 时，旧入口中的失效框架引用必须删除；其余
        # 不存在的未来规则引用仍按用户内容保留（前瞻引用保护）。
        if PLAYWRIGHT_RULE_FILE in block_text and PLAYWRIGHT_RULE_FILE not in existing_rule_files:
            continue
        owner = next(
            (title for title, markers in canonical_rules.items()
             if any(marker in block_text for marker in markers)),
            None,
        )
        if owner is not None:
            if owner in seen:
                continue
            # The canonical renderer supplies the authoritative replacement.
            seen.add(owner)
            continue
        user_blocks.append(block)

    if user_blocks:
        warnings_out.append({
            "code": "USER_LINES_KEPT", "file": entry_name,
            "message": "强制规则章节含非框架条目，已保留在权威条目之后",
            "detail": {"blocks": len(user_blocks)},
        })
    # rebuilt includes its H2; retain the original H2 position and append user
    # blocks after the final canonical blank line.
    new_section = rebuilt[1:]
    if user_blocks:
        new_section.extend(["", *[line for block in user_blocks for line in block], ""])
    elif end < len(lines):
        # Preserve the separator before the following H2/H1 boundary.
        new_section.append("")
    result = lines[:start + 1] + new_section + lines[end:]

    outside = result[:start] + result[start + 1 + len(new_section):]
    if any(
        line.startswith("## ") and "项目个性化规则" in line
        for line in outside
    ):
        warnings_out.append({
            "code": "ORPHAN_RULE6", "file": entry_name,
            "message": "章节外存在孤立的项目个性化规则 H2，请人工确认",
            "detail": {},
        })
    return finish(result), warnings_out


def _fenced_line_ranges(lines: list[str], start: int) -> Iterator[tuple[int, int | None]]:
    """返回顶层代码围栏的首尾行号。未闭合时保留起始位置供预检报错。"""
    opening = None
    for i in range(start, len(lines)):
        line = lines[i]
        match = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if not match:
            continue
        marker = match[1]
        rest = line[match.end():]
        if opening is None:
            # 反引号围栏的信息串不能再含反引号，例如行首的行内代码。
            if marker[0] == '`' and '`' in rest:
                continue
            opening, fence = i, marker
        elif marker.startswith(fence) and not rest.strip():
            yield opening, i
            opening = None
    if opening is not None:
        yield opening, None


def _unfenced_lines(lines: list[str], start: int) -> Iterator[tuple[int, str]]:
    """遍历围栏外的行，保留原始行号。"""
    for opening, closing in _fenced_line_ranges(lines, start):
        for i in range(start, opening):
            yield i, lines[i]
        if closing is None:
            return
        start = closing + 1
    for i in range(start, len(lines)):
        yield i, lines[i]


def _legacy_agents_role_indices(lines: list[str]) -> Iterator[int]:
    """识别首个默认角色小节直接正文里的旧版框架角色行。"""
    if _AGENTS_LEGACY_CODING_ROLE_LINE not in lines:
        return
    in_default_role = False
    for i, line in _unfenced_lines(lines, 0):
        if _HEADING_RE.match(line):
            if in_default_role:
                break
            in_default_role = line.rstrip() == _AGENTS_DEFAULT_ROLE_HEADING
        elif in_default_role and line == _AGENTS_LEGACY_CODING_ROLE_LINE:
            yield i


def _fence_aware_section_end(lines: list[str], start: int) -> int:
    """返回从 start+1 起下一个 H1/H2 的行号；围栏内的 # 不算标题。"""
    for i, line in _unfenced_lines(lines, start + 1):
        stripped = line.strip()
        if stripped.startswith("## ") or stripped.startswith("# "):
            return i
    return len(lines)


def _normalize_mandatory_rules(
    text: str, entry_name: str, project_type: str,
    existing_rule_files: set[str],
) -> tuple[str, list[dict]]:
    """将首个 ``## 强制规则`` 章节收敛到权威规则清单。

    归属按 H3 标题判定，不再用路径 marker 子串。受管条目以最新规范正文
    重建，条目内用户追加行逐字保留；用户 H3 整块保留。缺失的规范条目在
    末尾补回。这样既保证框架最新，又不删除用户内容。
    """
    warnings_out: list[dict] = []
    lines = text.splitlines()
    trailing_newline = text.endswith("\n")

    def finish(result_lines: list[str]) -> str:
        rendered = "\n".join(result_lines)
        if trailing_newline and not rendered.endswith("\n"):
            rendered += "\n"
        return rendered

    h2_idx = [i for i, line in _unfenced_lines(lines, 0) if line.strip() == "## 强制规则"]
    if not h2_idx:
        section_lines = render_mandatory_section(
            entry_name, project_type, existing_rule_files
        ).splitlines()
        end_marker_idx = next(
            (i for i, line in enumerate(lines) if line.strip() == L0_END), None
        )
        if end_marker_idx is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(section_lines)
        else:
            # 入口原有说明和刚迁出的用户行仍归属原章节。否则重跑会把它们
            # 识别为最后一个框架条目的用户覆盖，导致再次改写两个入口。
            insert_at = _fence_aware_section_end(lines, end_marker_idx)
            lines[insert_at:insert_at] = [""] + section_lines + [""]
        return finish(lines), warnings_out

    if len(h2_idx) > 1:
        warnings_out.append({
            "code": "DUPLICATE_H2", "file": entry_name,
            "message": "存在多个 ## 强制规则，仅规范化首个",
            "detail": {"count": len(h2_idx)},
        })
    start = h2_idx[0]
    end = _fence_aware_section_end(lines, start)

    rules = _canonical_rules_for(existing_rule_files)
    canonical: dict[str, tuple[int, str, str]] = {}
    for number, (_markers, title, claude_text, agents_text) in enumerate(rules, 1):
        body = claude_text if entry_name == "CLAUDE.md" else agents_text
        if body == "{RULE2}":
            body = RULE2_TEXT_CODING if project_type == "coding" else RULE2_TEXT_NONCODING
        elif body == "{RULE7}":
            body = RULE7_TEXT_CODING if project_type == "coding" else RULE7_TEXT_NONCODING
        canonical[normalize_title(title)] = (number, title, body)

    rebuilt = render_mandatory_section(
        entry_name, project_type, existing_rule_files
    ).splitlines()
    first_rule = next(
        (i for i, line in enumerate(rebuilt) if line.startswith("### 1.")),
        len(rebuilt),
    )
    canonical_preamble = rebuilt[1:first_rule]
    standard_preamble = {line for line in canonical_preamble if line.strip()}
    canonical_body_lines = {
        line
        for _number, _title, body in canonical.values()
        for line in body.splitlines()
        if line.strip()
    }
    # 旧版入口可能保留另一项目类型的规则 2/7 文案；这些是已知框架文本，
    # 不应作为用户内容重复保留。
    canonical_body_lines.update({
        RULE2_TEXT_CODING, RULE2_TEXT_NONCODING,
        RULE7_TEXT_CODING, RULE7_TEXT_NONCODING,
    })
    canonical_body_lines.update(RETIRED_ENTRY_LINES)

    section_lines = lines[start + 1:end]
    first_h3 = next(
        (i for i, line in enumerate(section_lines) if line.startswith("### ")),
        len(section_lines),
    )
    user_preamble = [
        line for line in section_lines[:first_h3]
        if line.strip()
        and line not in standard_preamble
        and line not in canonical_body_lines
    ]

    blocks = split_blocks("\n".join(section_lines), level=3)
    out_blocks: list[list[str]] = []
    seen: set[str] = set()
    user_block_count = 1 if user_preamble else 0
    extra_count = 0
    duplicate_canonical = False

    def append_block(target: list[str], block_lines: list[str]) -> None:
        trimmed = list(block_lines)
        while trimmed and not trimmed[-1].strip():
            trimmed.pop()
        if target and target[-1].strip():
            target.append("")
        target.extend(trimmed)
        target.append("")

    for block in blocks:
        block_text = "\n".join(block.raw_lines)
        if any(retired in block_text for retired in RETIRED_RULE_FILES) \
                and "serena" in block.key.lower():
            continue
        playwright_key = normalize_title(CANONICAL_RULE_PLAYWRIGHT[1])
        playwright_body = (
            CANONICAL_RULE_PLAYWRIGHT[2]
            if entry_name == "CLAUDE.md" else CANONICAL_RULE_PLAYWRIGHT[3]
        )
        playwright_lines = {
            line for line in playwright_body.splitlines() if line.strip()
        }
        if block.key.lower() in {playwright_key.lower(), "playwright"} \
                and PLAYWRIGHT_RULE_FILE not in existing_rule_files:
            body_nonblank = [line for line in block.body_lines if line.strip()]
            if not body_nonblank or all("playwright.md" in line for line in body_nonblank):
                continue
            # 用户在同名 H3 下追加了内容：保留整块，不丢用户文本。
        key = block.key
        if key in canonical:
            if key in seen:
                # 用户在同规范标题下追加了第二个块：整块保留为用户内容。
                duplicate_canonical = True
                out_blocks.append(list(block.raw_lines))
                user_block_count += 1
                continue
            number, title, body = canonical[key]
            canonical_lines = body.splitlines()
            extras = [
                line for line in block.body_lines
                if line not in canonical_lines
                and line not in RETIRED_ENTRY_LINES
                and line != USER_OVERRIDE_MARKER
            ]
            while extras and not extras[0].strip():
                extras.pop(0)
            while extras and not extras[-1].strip():
                extras.pop()
            if extras:
                extra_count += 1
                warnings_out.append({
                    "code": "UNIT_CONFLICT_USER_WINS",
                    "file": entry_name,
                    "message": "规范条目内存在用户内容，已放入用户覆盖块",
                    "detail": {"entry": title, "user_lines": extras},
                })
                out_blocks.append(
                    [f"### {number}. {title}", *canonical_lines, "",
                     USER_OVERRIDE_MARKER, "",
                     *extras]
                )
            else:
                out_blocks.append(
                    [f"### {number}. {title}", *canonical_lines]
                )
            seen.add(key)
        else:
            out_blocks.append(list(block.raw_lines))
            user_block_count += 1

    for key, (number, title, body) in canonical.items():
        if key in seen:
            continue
        out_blocks.append([f"### {number}. {title}", *body.splitlines()])

    new_section: list[str] = list(canonical_preamble)
    if user_preamble:
        append_block(new_section, user_preamble)
    for block_lines in out_blocks:
        append_block(new_section, block_lines)
    if end < len(lines) and new_section and new_section[-1].strip():
        new_section.append("")

    if user_block_count or extra_count:
        warnings_out.append({
            "code": "USER_LINES_KEPT", "file": entry_name,
            "message": "强制规则章节含非框架条目，已原样保留",
            "detail": {"blocks": user_block_count, "entries_with_extras": extra_count},
        })
    if duplicate_canonical:
        warnings_out.append({
            "code": "USER_HEADING_NUMBER_COLLISION", "file": entry_name,
            "message": "存在与规范条目同名的重复 H3，已整块保留为用户内容",
            "detail": {},
        })

    result = lines[:start + 1] + new_section + lines[end:]
    outside = result[:start] + result[start + 1 + len(new_section):]
    if any(
        line.startswith("## ") and "项目个性化规则" in line
        for line in outside
    ):
        warnings_out.append({
            "code": "ORPHAN_RULE6", "file": entry_name,
            "message": "章节外存在孤立的项目个性化规则 H2，请人工确认",
            "detail": {},
        })
    return finish(result), warnings_out


TOGGLE_PREFIX = "- **产物自动提交（design/plan/code）**："
TOGGLE_PREFIX_LEGACY = "- **产物自动提交（design/plan）**："
TOGGLE_DEFAULT = "关闭"
TOGGLE_ALIASES = {
    "开启": "开启", "打开": "开启", "启用": "开启", "on": "开启",
    "关闭": "关闭", "关掉": "关闭", "禁用": "关闭", "off": "关闭",
}


def _toggle_key(value: str) -> str:
    return value.strip().lower()


def _is_valid_toggle(value: str) -> bool:
    return _toggle_key(value) in TOGGLE_ALIASES


def _is_alias_toggle(value: str) -> bool:
    key = _toggle_key(value)
    return key in TOGGLE_ALIASES and key not in {"开启", "关闭"}


def _toggle_matches(line: str) -> bool:
    """仅精确前缀行命中：新名或旧名开关行。"""
    return line.startswith(TOGGLE_PREFIX) or line.startswith(TOGGLE_PREFIX_LEGACY)


def _toggle_value(line: str) -> str:
    """按实际命中的前缀截取开关值。"""
    return line.split("**：", 1)[1].strip()


def _ensure_commit_toggle(text: str, entry_name: str) -> tuple[str, list[dict]]:
    """确保全文件唯一开关行，并将其归并到首个项目配置章节。

    开关前缀行无论位于章节内外都纳入收敛：章节外孤儿行被删除并在首个
    ``## 项目配置`` 末尾重建；孤儿与章节值冲突或任一值非法时按“关闭”处理，
    并报告 ``INVALID_TOGGLE``。没有项目配置章节时沿用原有创建逻辑。
    """
    warns: list[dict] = []
    trailing_newline = text.endswith("\n")
    lines = text.splitlines()
    idxs = [i for i, line in enumerate(lines) if line.strip() == "## 项目配置"]
    all_toggle_idxs = [
        i for i, line in enumerate(lines) if _toggle_matches(line)
    ]
    all_values = [
        _toggle_value(lines[i]) for i in all_toggle_idxs
    ]
    for value in all_values:
        if _is_alias_toggle(value):
            warns.append({
                "code": "TOGGLE_ALIAS_KEPT", "file": entry_name,
                "message": f"产物自动提交开关使用别名（{value}），按开启处理",
                "detail": {},
            })

    def warn_invalid(reason: str, values: list[str]) -> None:
        warns.append({
            "code": "INVALID_TOGGLE", "file": entry_name,
            "message": "产物自动提交开关值冲突或非法，按关闭处理",
            "detail": {"reason": reason, "values": values},
        })

    if not idxs:
        # 没有章节时，所有现有开关行都属于孤儿；提取其值后由创建逻辑
        # 在新章节内重建唯一行。
        chosen = TOGGLE_DEFAULT
        if all_values:
            if any(not _is_valid_toggle(value) for value in all_values):
                warn_invalid("存在非法开关值", all_values)
            elif len(set(all_values)) > 1:
                warn_invalid("存在多处开关值冲突", all_values)
            else:
                chosen = all_values[0]
        clean_lines = [
            line for i, line in enumerate(lines) if i not in set(all_toggle_idxs)
        ]
        block = [
            "", "## 项目配置", "",
            "> 以下配置由初始化脚本维护。", "",
            TOGGLE_PREFIX + chosen,
        ]
        result = "\n".join(clean_lines).rstrip("\n") + "\n" + "\n".join(block) + "\n"
        return result, warns
    if len(idxs) > 1:
        warns.append({
            "code": "DUPLICATE_H2", "file": entry_name,
            "message": "存在多个 ## 项目配置，仅处理首个", "detail": {},
        })

    start = idxs[0]
    end = _fence_aware_section_end(lines, start)
    section_toggle_idxs = [
        i for i in all_toggle_idxs if start < i < end
    ]
    orphan_values = [
        _toggle_value(lines[i])
        for i in all_toggle_idxs if i not in section_toggle_idxs
    ]
    section_values = [
        _toggle_value(lines[i])
        for i in section_toggle_idxs
    ]
    values = orphan_values + section_values
    # 保持既有契约：章节内唯一开关即使非法也保留原文，只记录 warning。
    # 只有出现孤儿行或多行并存时才进入“归并为一行”的安全默认语义。
    # 旧名开关行在此路径中迁移为新名，值逐字保留。
    if not orphan_values and len(section_values) == 1:
        value = section_values[0]
        if not _is_valid_toggle(value):
            warns.append({
                "code": "INVALID_TOGGLE", "file": entry_name,
                "message": f"产物自动提交开关值非法（{value}），按关闭处理",
                "detail": {},
            })
        idx = section_toggle_idxs[0]
        if lines[idx].startswith(TOGGLE_PREFIX_LEGACY) and not lines[idx].startswith(TOGGLE_PREFIX):
            lines[idx] = TOGGLE_PREFIX + value
            result = "\n".join(lines)
            if trailing_newline and not result.endswith("\n"):
                result += "\n"
            return result, warns
        return text, warns

    chosen = TOGGLE_DEFAULT
    if not orphan_values and section_values:
        # 单一章节内开关延续既有“保留原文”语义；多行并存则按归并规则处理。
        if len(section_values) == 1:
            chosen = section_values[0]
            if not _is_valid_toggle(chosen):
                warns.append({
                    "code": "INVALID_TOGGLE", "file": entry_name,
                    "message": f"产物自动提交开关值非法（{chosen}），按关闭处理",
                    "detail": {},
                })
        else:
            # 章节内重复行保持原有“保留首个”语义，即使后续值不同。
            chosen = section_values[0]
            if not _is_valid_toggle(chosen):
                warns.append({
                    "code": "INVALID_TOGGLE", "file": entry_name,
                    "message": f"产物自动提交开关值非法（{chosen}），按关闭处理",
                    "detail": {},
                })
    elif any(not _is_valid_toggle(value) for value in values):
        warn_invalid("孤儿行归并中存在非法开关值", values)
    elif len(set(values)) > 1:
        warn_invalid("孤儿行归并中存在多处开关值冲突", values)
    elif values:
        chosen = values[0]

    # 删除全文件原有开关行，再在首个项目配置章节规范位置写回唯一行；
    # 这样孤儿行、第二章节中的开关行及章节内重复行都不会残留。
    toggle_set = set(all_toggle_idxs)
    clean_lines = [line for i, line in enumerate(lines) if i not in toggle_set]
    clean_idxs = [i for i, line in enumerate(clean_lines) if line.strip() == "## 项目配置"]
    clean_start = clean_idxs[0]
    clean_end = _fence_aware_section_end(clean_lines, clean_start)
    # 在章节边界前追加开关，不吸收既有尾部空行，确保技术栈、包管理器等
    # 用户项目配置内容逐字保留。
    insert_at = clean_end
    clean_lines[insert_at:insert_at] = [TOGGLE_PREFIX + chosen, ""]
    result = "\n".join(clean_lines)
    if trailing_newline and not result.endswith("\n"):
        result += "\n"
    return result, warns



def step_s5_scaffold(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S5 执行（Task 7 实现）：创建 cadence/ 目录结构 + 历史产物迁移。

    两模式行为（简报 Step 1）：
      1. mkdir -p cadence 根目录（仅根，迁移前不预建子目录，以保证 HM-01 三分支可达）；
      2. 历史目录检测：仅扫描 .claude/ 下 HISTORY_DIRS（16 个精确目录）；
         检测结果写入 report.history_detected（清单内存在的相对路径列表）；
      3. no-interrupt：**只写报告 actions**，不执行 mv/合并/rmdir/清理；
         迁移循环虽不执行，但迁移前不预建子目录，故普通模式 HM-01 仍可达；
      4. 普通模式：按 HM-01~03 迁移表处理（循环内按目标状态三分支）：
           * cadence/<dir> 不存在 → mv .claude/<dir> cadence/<dir>（HM-01，整目录 mv）；
           * cadence/<dir> 已存在且为空 → 内容移入 + rmdir 源空目录（HM-02）；
           * cadence/<dir> 已存在且非空 → 跳过 + 报告冲突（HM-03，不进 decisions，直接 report conflict）。
      5. 迁移循环结束后 mkdir -p 全部 17 个 CADENCE_DIRS 子目录（保证最终目录结构齐全，幂等）。

    评审 I-1 修复（方案 B）：迁移前只 mkdir cadence 根目录。
      历史实现先 mkdir -p 全部 17 子目录，导致 HM 循环中 dst.exists() 恒 True、
      目标恒空，HM-01（整目录 mv）永不触发、全部落 HM-02，与 SKILL.md 迁移表
      「目标不存在→mv」语义字面不符。方案 B 调整 mkdir 时机：迁移前只建根，
      循环内按目标状态三分支（HM-01 不存在→shutil.move 整目录 mv 可达、HM-02 空、
      HM-03 非空），循环后再补齐 17 子目录，action 标 moved 与契约字面一致。
    """
    actions_log: list = []
    cadence_root = root / "cadence"

    # 1) 迁移前只 mkdir cadence 根目录（不预建子目录，保证 HM-01 三分支可达）
    cadence_root.mkdir(parents=True, exist_ok=True)
    actions_log.append({
        "path": "cadence/", "action": "created",
        "detail": "mkdir cadence root (pre-migration)",
    })

    # 2) 历史目录检测：扫描 .claude/ 下 HISTORY_DIRS
    claude_dir = root / ".claude"
    detected: list = []
    for d in HISTORY_DIRS:
        src = claude_dir / d
        if src.exists():
            detected.append(f".claude/{d}")
    report["history_detected"] = detected

    # 3) no-interrupt：只写报告，不迁移
    if intents.no_interrupt:
        actions_log.append({
            "path": "<history>", "action": "report-only",
            "detail": f"detected={detected}",
        })
        # 迁移循环虽跳过，仍需补全最终子目录结构
        for sub in CADENCE_DIRS:
            (cadence_root / sub).mkdir(parents=True, exist_ok=True)
        actions_log.append({
            "path": "cadence/", "action": "created",
            "detail": f"mkdir {len(CADENCE_DIRS)} subdirs (post-migration)",
        })
        _record_step_actions(report, STEP_SCAFFOLD, actions_log)
        return

    # 4) 普通模式：按 HM 表迁移（循环内按目标状态三分支）
    conflicts_log: list = []
    for d in HISTORY_DIRS:
        src = claude_dir / d
        if not src.exists():
            continue
        dst = cadence_root / d
        # 判定目标状态（迁移前未预建子目录，dst 不存在时为真实 HM-01）
        dst_exists = dst.exists()
        dst_nonempty = dst_exists and any(dst.iterdir())

        if not dst_exists:
            # HM-01：目标不存在 → mv 整目录源到目标
            # 确保父目录存在（project-rules 等 HISTORY_DIRS 子目录的父级即 cadence 根）
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            actions_log.append({
                "path": f".claude/{d}", "action": "moved",
                "to": f"cadence/{d}", "branch": "hm-01",
            })
        elif not dst_nonempty:
            # HM-02：目标存在且为空 → 内容移入 + rmdir 源
            for entry in src.iterdir():
                shutil.move(str(entry), str(dst / entry.name))
            # 清理空源目录
            try:
                src.rmdir()
            except OSError:
                pass
            actions_log.append({
                "path": f".claude/{d}", "action": "merged",
                "to": f"cadence/{d}", "branch": "hm-02",
            })
        else:
            # HM-03：目标已存在且非空 → 跳过 + 报告冲突（不询问，直接 report conflict）
            conflict_id = f"s5:.claude/{d}"
            conflicts_log.append({
                "conflict_id": conflict_id,
                "asset": f".claude/{d}",
                "state": "target-nonempty",
                "kind": "history-migration",
                "question": f"历史目录 .claude/{d} 目标 cadence/{d} 非空，需手动处理",
                "recommendation": "手动合并后重试",
            })
            actions_log.append({
                "path": f".claude/{d}", "action": "skipped",
                "reason": f"target cadence/{d} nonempty",
                "branch": "hm-03",
            })

    # 5) 迁移循环结束后补全 17 个 CADENCE_DIRS 子目录（保证最终目录结构齐全，幂等）
    for sub in CADENCE_DIRS:
        (cadence_root / sub).mkdir(parents=True, exist_ok=True)
    actions_log.append({
        "path": "cadence/", "action": "created",
        "detail": f"mkdir {len(CADENCE_DIRS)} subdirs (post-migration)",
    })

    _record_step_actions(report, STEP_SCAFFOLD, actions_log)
    if conflicts_log:
        # 冲突写入报告 step.conflicts（不进 decisions 机制，仅报告）
        _record_step_conflicts(report, STEP_SCAFFOLD, conflicts_log)


def step_s6_gitignore(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S6 执行（Task 7 实现）：.gitignore 行级幂等追加。

    规则（简报 Step 2）：
      * cadence/ 仅在 intents.ignore_cadence 时追加（默认不加入）；
      * .codegraph/ 条件 =（project_type=='coding' 或 intents.enable_codegraph）；
      * codegraph.json 不处理（团队共享配置，不加入 gitignore）；
      * 行级幂等：ensure_gitignore_line 内部 grep -qxF 等价判断后追加。
    """
    actions_log: list = []
    project_type = plan.get("project_type", "non-coding")

    # cadence/ 分支（仅 ignore_cadence）
    if intents.ignore_cadence:
        status = ensure_gitignore_line(
            root, GITIGNORE_CADENCE_LINE, GITIGNORE_CADENCE_COMMENT,
            report=report,
        )
        actions_log.append({
            "path": ".gitignore", "action": status,
            "line": GITIGNORE_CADENCE_LINE, "branch": "ignore-cadence",
        })
    else:
        actions_log.append({
            "path": ".gitignore", "action": "skip",
            "reason": "ignore_cadence=False", "branch": "cadence-default",
        })

    # .codegraph/ 分支（coding 或 enable_codegraph）
    if project_type == "coding" or intents.enable_codegraph:
        status = ensure_gitignore_line(
            root, GITIGNORE_CODEGRAPH_LINE, GITIGNORE_CODEGRAPH_COMMENT,
            report=report,
        )
        actions_log.append({
            "path": ".gitignore", "action": status,
            "line": GITIGNORE_CODEGRAPH_LINE, "branch": "codegraph",
        })
    else:
        actions_log.append({
            "path": ".gitignore", "action": "skip",
            "reason": f"project_type={project_type}; enable_codegraph=False",
            "branch": "codegraph-skip",
        })

    _record_step_actions(report, STEP_GITIGNORE, actions_log)


def _s7_precheck_candidate(candidate: str) -> list:
    """对候选 YAML 文本做结构预检（保险层）。

    候选来自封闭来源（模板 + 已工作的既有配置经去重追加），正常应总能通过；
    此处再校验一次以防极端情况（如 merge_yaml 渲染异常）。返回字段路径列表，
    空=通过。不可解析同样视为结构冲突（返回 ['<yaml>']）。
    """
    try:
        doc = yaml.safe_load(candidate)
    except yaml.YAMLError:
        return ["<yaml>"]
    return precheck_openspec_structure(doc)


def _s7_publish_or_abort(
    config_path: Path, candidate: str, report: dict, actions_log: list,
    rel: str, *, branch: str, removed_key: Optional[str] = None,
) -> None:
    """S7 发布：候选 precheck → atomic_write；任一失败则终止、原文件不变。

    ensure_parent 已由 atomic_write 内部处理（此处不重复）。precheck 发现结构
    问题或 atomic_write 失败均 raise PublishError，由 run_apply 捕获标记 fail，
    原文件保持不变（atomic_write 失败时临时文件已清理，原文件未替换）。
    """
    fields = _s7_precheck_candidate(candidate)
    if fields:
        actions_log.append({
            "path": rel, "action": "aborted", "branch": f"{branch}-precheck-fail",
            "fields": fields,
        })
        _record_step_actions(report, STEP_OPENSPEC_CONFIG, actions_log)
        raise PublishError(
            f"openspec/config.yaml 候选结构预检失败（字段：{', '.join(fields)}）；"
            f"候选未发布，原文件不变"
        )
    atomic_write(config_path, candidate)
    entry = {"path": rel, "action": "published", "branch": branch}
    if removed_key:
        entry["removed_key"] = removed_key
    actions_log.append(entry)


def _s7_abort_unparseable(
    config_path: Path, report: dict, actions_log: list, rel: str,
) -> None:
    """记录不可解析终止动作（原文件不变；终止由调用方 raise）。"""
    actions_log.append({
        "path": rel, "action": "aborted", "branch": "unparseable-terminate",
        "detail": "existing YAML 不可解析，候选未构建",
    })
    _record_step_actions(report, STEP_OPENSPEC_CONFIG, actions_log)


def step_s7_openspec_config(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S7 执行（Task 8）：OpenSpec 候选结构预检、保守合并与原子发布。

    流程（简报 Step 2；SKILL.md OpenSpec 合并矩阵）：
      1. ensure_parent(root/openspec)（目录不存在时创建）；
      2. 候选构建：
           * 目标不存在 → 候选=模板文本（原子创建）；
           * 目标存在且无 conflict → merge_yaml 保守合并去重 → 候选；
           * rules.apply 冲突 → merge_yaml 候选已移除 apply；按模式/决策决定是否发布；
           * 结构/解析冲突 → 不构建候选（无法无损规范化）。
      3. 候选 precheck（结构预检保险）；结构问题→终止、原文件不变；
      4. 备份需求已在 compute_plan 进 plan.backup_needs（全局屏障已处理）；
      5. atomic_write 发布；失败→终止、原文件不变、report 含失败详情。

    冲突处理（合并矩阵）：
      * rules.apply（action=remove-apply）：两模式统一——归档后移除 apply 并保守合并；
      * 结构/类型不兼容 / YAML 无法解析 / 文件不可读（action=replace）：
          两模式统一归档后以模板整体替换。
    全程无临时 change、无 openspec instructions。
    """
    actions_log: list = []
    templates_info = plan.get("templates", {}) or {}
    openspec_yaml_str = templates_info.get("openspec_yaml")
    config_path = root / "openspec" / "config.yaml"
    s7_step = (plan.get("steps", {}) or {}).get(STEP_OPENSPEC_CONFIG, {})
    assets = s7_step.get("assets", []) or []

    # 模板文本（定位失败时退化为空串 → 该资产 skip）。
    template_text = ""
    if openspec_yaml_str:
        try:
            template_text = Path(openspec_yaml_str).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            template_text = ""

    for asset in assets:
        rel = asset.get("path", "openspec/config.yaml")
        action = asset.get("action")

        if action == "create":
            # 目标不存在 → 候选=模板的安全输出形式（merge_yaml(tpl, '')），
            # 确保与后续 merge 幂等（第二次 apply 走 merge 路径时字节不变）。
            if not template_text:
                actions_log.append({
                    "path": rel, "action": "skipped", "reason": "模板缺失",
                })
                continue
            candidate, _ = merge_yaml(template_text, "")
            if candidate is None:
                # 模板不可解析（不应发生）→ 兜底用模板原文
                candidate = template_text
            _s7_publish_or_abort(
                config_path, candidate, report, actions_log, rel,
                branch="create",
            )
            continue

        if action == "merge":
            # 目标存在且无 conflict → 保守合并去重。
            existing = _safe_read(config_path) or ""
            candidate, _ = merge_yaml(template_text, existing)
            if candidate is None:
                # existing 不可解析（不应到达此分支：compute_plan 会标 conflict；
                # 兜底终止）。
                _s7_abort_unparseable(config_path, report, actions_log, rel)
                raise PublishError(
                    f"openspec/config.yaml 不可解析，无法合并（候选未发布，原文件不变）"
                )
            # codex 终审 I3：候选与现状逐字节一致 → 幂等跳过（零写入零备份），
            # 报告明确标记幂等（spec「报告区分幂等跳过与实际变更」）。
            if candidate == existing:
                actions_log.append({
                    "path": rel, "action": "skipped", "branch": "merge-idempotent",
                    "detail": "候选与现状一致，幂等跳过",
                })
                continue
            _s7_publish_or_abort(
                config_path, candidate, report, actions_log, rel,
                branch="merge",
            )
            continue

        # action == "remove-apply"：两模式统一——备份后移除 rules.apply 并保守合并
        #（merge_yaml 候选已剔除 apply；全局屏障已归档）。
        if action == "remove-apply":
            existing = _safe_read(config_path) or ""
            candidate, _ = merge_yaml(template_text, existing)
            if candidate is None:
                _s7_abort_unparseable(config_path, report, actions_log, rel)
                raise PublishError(
                    "openspec/config.yaml 不可解析，无法移除 rules.apply"
                )
            _s7_publish_or_abort(
                config_path, candidate, report, actions_log, rel,
                branch="rules-apply-removed",
                removed_key="rules.apply",
            )
            continue

        # action == "replace"：structure/unparseable/unreadable——无法无损规范化，
        # 两模式统一归档后以模板整体替换；候选取模板的安全 dump 形式以保证重跑幂等。
        if action == "replace":
            if not template_text:
                actions_log.append({
                    "path": rel, "action": "skipped", "reason": "模板缺失",
                })
                continue
            candidate, _ = merge_yaml(template_text, "")
            if candidate is None:
                # 模板不可解析（不应发生）→ 兜底用模板原文
                candidate = template_text
            _s7_publish_or_abort(
                config_path, candidate, report, actions_log, rel,
                branch="template-replace",
            )
            continue

        # 未知动作兜底：不写入，仅记录（防御性；compute_plan 不产生其他取值）。
        actions_log.append({
            "path": rel, "action": "skipped",
            "reason": f"未识别动作 {action!r}",
        })

    _record_step_actions(report, STEP_OPENSPEC_CONFIG, actions_log)


def _s8_record_elapsed(report: dict, elapsed_ms: int) -> None:
    """将 S8 独立计时写入报告 s8_codegraph step 的 elapsed_ms 字段。

    it-budget 断言 s8_codegraph step 必须含 elapsed_ms（Task 3 it-budget 契约）。
    """
    for step in report.get("steps", []):
        if step.get("name") == STEP_CODEGRAPH:
            step["elapsed_ms"] = elapsed_ms
            return
    report.setdefault("steps", []).append({
        "name": STEP_CODEGRAPH, "status": "ok", "action": None,
        "reason": "", "elapsed_ms": elapsed_ms, "assets": [],
        "conflicts": [], "actions": [],
    })


def _s8_ensure_mcp_configs(root: Path, report: dict, actions_log: list) -> None:
    """核验并补齐双 MCP 配置（.mcp.json 与 .codex/config.toml）。

    任一缺失则补写：
      * .codex/config.toml：追加 CODEX_MCP_BLOCK（先 ensure_parent，
        备份由全局屏障处理；此处读取既有文本末尾补换行后追加区块）；
      * .mcp.json：兜底 JSON 合并——解析既有 JSON（缺失/不可解析视为 {}），
        写入 mcpServers.codegraph = MCPJSON_CODEGRAPH_ENTRY，原子写回。
    配置补写/备份/原子写失败 → 抛错终止（PublishError）。
    """
    # .codex/config.toml 补写
    if not has_codegraph_mcp_codex(root):
        toml_path = root / ".codex" / "config.toml"
        toml_exists = toml_path.exists()
        raw_toml = _safe_read(toml_path)
        if toml_exists and raw_toml is None:
            raise PublishError(f"无法读取 {toml_path}；拒绝覆盖")
        existing_toml = raw_toml or ""
        if toml_exists:
            try:
                toml_backup = backup_file(toml_path, root)
            except BackupError as exc:
                raise PublishError(f".codex/config.toml 写入前备份失败：{exc}") from exc
            report.setdefault("backups", []).append({
                "file": str(toml_path), "backup": str(toml_backup),
            })
        # 末尾确保换行分隔后追加区块
        if existing_toml and not existing_toml.endswith("\n"):
            existing_toml += "\n"
        candidate = existing_toml + CODEX_MCP_BLOCK
        try:
            atomic_write(toml_path, candidate)
        except PublishError:
            raise
        actions_log.append({
            "path": ".codex/config.toml", "action": "published",
            "branch": "codex-mcp-patched",
        })
    # .mcp.json 补写（兜底 JSON 合并）
    if not has_codegraph_mcp_mcpjson(root):
        mcp_path = root / ".mcp.json"
        # codex 终审 C2：重写既有 .mcp.json 前必须先备份（无效/非对象 JSON
        # 同样备份——原配置可能是用户仅存的恢复点）；备份失败即终止（PublishError）。
        if mcp_path.exists():
            try:
                mcp_backup = backup_file(mcp_path, root)
            except BackupError as exc:
                raise PublishError(f".mcp.json 重写前备份失败：{exc}") from exc
            report.setdefault("backups", []).append({
                "file": str(mcp_path), "backup": str(mcp_backup),
            })
            actions_log.append({
                "path": ".mcp.json", "action": "backed-up",
                "branch": "mcpjson-pre-rewrite", "backup": str(mcp_backup),
            })
        raw = _safe_read(mcp_path)
        if mcp_path.exists() and raw is None:
            raise PublishError(f"无法读取 {mcp_path}；拒绝覆盖")
        doc: dict = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("顶层不是对象")
                doc = parsed
            except (ValueError, TypeError) as exc:
                report["overall"] = "degraded"
                report.setdefault("warnings", []).append({
                    "code": "UNIT_UNPARSEABLE",
                    "file": str(mcp_path),
                    "message": f".mcp.json 无法解析，S8 保持原文件不重建（{exc}）",
                    "detail": {},
                })
                actions_log.append({
                    "path": ".mcp.json", "action": "degraded",
                    "branch": "mcpjson-unparseable-preserved",
                })
                return
        servers = doc.get("mcpServers")
        if not isinstance(servers, dict):
            servers = {}
            doc["mcpServers"] = servers
        servers["codegraph"] = dict(MCPJSON_CODEGRAPH_ENTRY)
        try:
            atomic_write(mcp_path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        except PublishError:
            raise
        actions_log.append({
            "path": ".mcp.json", "action": "published",
            "branch": "mcpjson-merged",
        })


def step_s8_codegraph(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """S8 执行（Task 9）：CodeGraph 增量矩阵与降级、独立计时。

    启用条件 =（project_type=='coding' 或 intents.enable_codegraph）；否则 skip。
    defer_codegraph_index=True 时：仅补齐双 MCP 配置，绝不执行任何 codegraph
    子命令（install/init/status 均不运行），索引构建由调用方后续阶段负责；
    索引文件不被读写，配置补写/备份/原子写失败仍按 PublishError 终止。
    状态矩阵（简报 Step 1）：
      * .codegraph/ 存在 → 仅调 codegraph status（不重复 install/init）；
      * .codegraph/ 不存在 → codegraph install（cwd=project_root）→
        核验双 MCP 配置、仅补仍缺失方 → codegraph init（cwd=project_root）。
    失败降级（简报 Step 2；S8 唯一例外：仅 install/init/status 子命令失败可 degraded）：
      * install 失败 → 仍补齐双配置 + status=degraded + note（不再 init/status）；
      * init/status 失败 → degraded + note；
      * codegraph 二进制缺失/不可执行（FileNotFoundError/OSError）→ 按 install
        失败降级路径处理（CS-07）：补齐双配置 + degraded + note，不 crashed（C-2）；
      * 配置补写/备份/原子写失败 → 抛错终止（PublishError）。
    预算口径：S8 全程 elapsed_ms 单独计时；budget_seconds_excluding_codegraph
    在 S7 完成点计算（S8 不计入 budget）。
    """
    t_start = time.monotonic()
    actions_log: list = []
    project_type = plan.get("project_type", "non-coding")
    notes: list = []
    degraded = False

    # 启用条件
    if not (project_type == "coding" or intents.enable_codegraph):
        actions_log.append({
            "action": "skip",
            "reason": f"project_type={project_type}; enable_codegraph=False",
            "branch": "codegraph-skip",
        })
        _record_step_actions(report, STEP_CODEGRAPH, actions_log)
        _s8_record_elapsed(report, int((time.monotonic() - t_start) * 1000))
        return

    # defer_codegraph_index：仅配置 CodeGraph MCP，索引构建/核验延后到调用方
    # 后续阶段。无论 .codegraph/ 是否存在都绝不执行任何 codegraph 子命令。
    if intents.defer_codegraph_index:
        try:
            _s8_ensure_mcp_configs(root, report, actions_log)
            actions_log.append({
                "action": "deferred",
                "branch": "codegraph-index-deferred",
                "detail": (
                    "仅配置 CodeGraph MCP；索引构建与核验延后到调用方后续阶段"
                ),
            })
        finally:
            _record_step_actions(report, STEP_CODEGRAPH, actions_log)
            _s8_record_elapsed(report, int((time.monotonic() - t_start) * 1000))
        return

    codegraph_dir = root / ".codegraph"
    codegraph_exists = codegraph_dir.is_dir()

    try:
        if codegraph_exists:
            # .codegraph/ 存在 → 仅调 status（不重复 install/init）
            actions_log.append({
                "action": "status-only", "branch": "codegraph-existing",
                "detail": ".codegraph/ 已存在，仅执行 codegraph status",
            })
            status_rc = subprocess.run(
                ["codegraph", "status"], cwd=str(root),
            ).returncode
            if status_rc != 0:
                degraded = True
                notes.append(f"codegraph status 失败（rc={status_rc}）")
                actions_log.append({
                    "action": "degraded", "branch": "status-failed",
                    "detail": f"codegraph status rc={status_rc}",
                })
            # codex 终审 I1：.codegraph/ 已存在时也核验双 MCP 配置，缺失则补齐
            # （CS-04~06/CG-05~06：status 核验与配置补齐是独立动作，status
            # 失败降级不影响补齐；配置补写/备份/原子写失败仍抛 PublishError 终止）。
            _s8_ensure_mcp_configs(root, report, actions_log)
        else:
            # .codegraph/ 不存在 → install → 核验补配置 → init
            install_rc = subprocess.run(
                ["codegraph", "install", "--target=claude,codex",
                 "--location=local", "--yes"],
                cwd=str(root),
            ).returncode
            actions_log.append({
                "action": "install", "branch": "codegraph-install",
                "detail": f"install rc={install_rc}",
            })
            if install_rc != 0:
                # install 失败 → 仍补齐双配置 + degraded（不再 init/status）
                notes.append(f"codegraph install 失败（rc={install_rc}）")
                degraded = True
                # 配置补写失败 → 抛错终止（配置补写不允许降级）
                _s8_ensure_mcp_configs(root, report, actions_log)
                actions_log.append({
                    "action": "degraded", "branch": "install-failed",
                    "detail": "install 失败，已补齐双 MCP 配置",
                })
            else:
                # install 成功 → 核验补配置 → init
                _s8_ensure_mcp_configs(root, report, actions_log)
                init_rc = subprocess.run(
                    ["codegraph", "init"], cwd=str(root),
                ).returncode
                actions_log.append({
                    "action": "init", "branch": "codegraph-init",
                    "detail": f"init rc={init_rc}",
                })
                if init_rc != 0:
                    degraded = True
                    notes.append(f"codegraph init 失败（rc={init_rc}）")
                    actions_log.append({
                        "action": "degraded", "branch": "init-failed",
                        "detail": f"codegraph init rc={init_rc}",
                    })
    except PublishError:
        # 配置补写/备份/原子写失败 → 抛错终止（S8 唯一不允许降级的路径）
        _record_step_actions(report, STEP_CODEGRAPH, actions_log)
        _s8_record_elapsed(report, int((time.monotonic() - t_start) * 1000))
        raise
    except (FileNotFoundError, OSError) as exc:
        # C-2 修复：codegraph 二进制缺失/不可执行（FileNotFoundError/OSError）→
        # 按 install 失败降级路径处理（CS-07）：仍补齐双配置 + degraded + note，
        # 不得整体 crashed。配置补写失败仍为 PublishError（上方分支）向外传播。
        degraded = True
        notes.append(f"codegraph 二进制不可用（{type(exc).__name__}: {exc}）")
        actions_log.append({
            "action": "degraded", "branch": "binary-missing",
            "detail": f"codegraph 不可用：{exc}",
        })
        # 与 install 失败降级路径一致：仍补齐双 MCP 配置。
        _s8_ensure_mcp_configs(root, report, actions_log)

    # 记录动作与独立计时
    _record_step_actions(report, STEP_CODEGRAPH, actions_log)
    _s8_record_elapsed(report, int((time.monotonic() - t_start) * 1000))

    # 降级标记（不影响退出码；overall 由 ok 转为 degraded）
    if degraded:
        report["overall"] = "degraded"
        # note 记录到 s8 step 的 reason 字段
        for step in report.get("steps", []):
            if step.get("name") == STEP_CODEGRAPH:
                step["status"] = "degraded"
                existing_reason = step.get("reason") or ""
                note_text = "; ".join(notes)
                step["reason"] = (existing_reason + "; " + note_text).strip("; ") \
                    if existing_reason else note_text
                break
def step_s9_permission_gate(root: Path, intents: Intents, plan: dict,
                            report: dict) -> None:
    """S9 执行：把 S8 完成后重算的受管 deny 区写入 settings.json。

    两模式同动作（确定性，不经 decisions）；S8 可能在同一 run 内刚补齐
    CodeGraph MCP，因此这里按当前落地状态重算 gate context，保证首轮 apply
    即完成 S8→S9 闭环。写入走 atomic_write；无法安全合并时保守跳过。
    """
    project_type = plan.get("project_type", "non-coding")
    gate_ctx = build_gate_context(root, project_type)
    plan["gate_context"] = gate_ctx
    templates_info = plan.get("templates", {}) or {}
    rules_root_str = templates_info.get("rules_root")
    rules_root = Path(rules_root_str) if rules_root_str else None
    gate_entries: list = []
    if rules_root is not None:
        gate_entries = collect_permission_gate_entries(
            rules_root, project_type, gate_ctx
        )
    plan["permission_gate_entries"] = gate_entries

    s9_step = (plan.get("steps", {}) or {}).get(STEP_PERMISSION_GATE, {})
    settings_path = root / ".claude" / "settings.json"
    existing = _safe_read(settings_path)
    asset = None
    candidate = None
    skipped: list = []
    if gate_entries:
        candidate, skipped = merge_permission_gate(existing, gate_entries)
        if candidate is None:
            asset = {
                "path": ".claude/settings.json",
                "action": "skip-conservative",
                "conflict": {"kind": "settings-unsafe", "detail": skipped},
                "backup_needed": False,
            }
        else:
            action = "merge" if existing is not None else "create"
            asset = {
                "path": ".claude/settings.json",
                "action": action,
                "conflict": None,
                "backup_needed": (existing is not None and candidate != existing),
                "entries": gate_entries,
                "preview": [PERMISSION_GATE_BEGIN] + gate_entries
                           + [PERMISSION_GATE_END],
                "skipped": skipped,
            }
    elif (existing is not None and PERMISSION_GATE_BEGIN in existing):
        candidate, skipped = merge_permission_gate(existing, [])
        asset = {
            "path": ".claude/settings.json",
            "action": "merge",
            "conflict": None,
            "backup_needed": candidate is not None and candidate != existing,
            "entries": [],
            "preview": [],
            "skipped": skipped,
        }
    else:
        asset = {
            "path": ".claude/settings.json",
            "action": "skip",
            "conflict": None,
            "backup_needed": False,
            "detail": "when 条件均不成立，无权限条目生成",
        }
    s9_step["assets"] = [asset]
    for report_step in report.get("steps", []):
        if report_step.get("name") == STEP_PERMISSION_GATE:
            report_step["assets"] = [asset]
            break

    actions_log: list = []
    action = asset.get("action")
    if action == "skip":
        actions_log.append({"path": asset["path"], "action": "skipped",
                            "reason": asset.get("detail", "")})
        _record_step_actions(report, STEP_PERMISSION_GATE, actions_log)
        return
    if action == "skip-conservative":
        detail = (asset.get("conflict") or {}).get("detail") or []
        report.setdefault("warnings", []).append({
            "code": "s9-settings-unsafe",
            "file": ".claude/settings.json",
            "detail": f"settings.json 无法安全合并，保守跳过权限写入：{detail}",
        })
        actions_log.append({"path": asset["path"],
                            "action": "skipped-conservative"})
        _record_step_actions(report, STEP_PERMISSION_GATE, actions_log)
        return

    if candidate is None:
        candidate, skipped = merge_permission_gate(existing, asset.get("entries") or [])
    if candidate is None:
        report.setdefault("warnings", []).append({
            "code": "s9-settings-unsafe",
            "file": ".claude/settings.json",
            "detail": "settings.json 无法安全合并，保守跳过权限写入",
        })
        actions_log.append({"path": asset["path"],
                            "action": "skipped-conservative"})
        _record_step_actions(report, STEP_PERMISSION_GATE, actions_log)
        return
    for item in skipped:
        report.setdefault("warnings", []).append({
            "code": "s9-allow-conflict",
            "file": ".claude/settings.json",
            "detail": item.get("detail", ""),
            "entry": item.get("entry"),
        })
    if candidate == existing:
        actions_log.append({"path": asset["path"], "action": "unchanged"})
        _record_step_actions(report, STEP_PERMISSION_GATE, actions_log)
        return

    # 首轮 S8→S9 闭环中，旧 settings 可能未进入计划期备份清单；写前即时补档。
    if existing is not None:
        already_backed_up = any(
            b.get("file") == str(settings_path)
            for b in report.get("backups", [])
        )
        if not already_backed_up:
            try:
                backup_path = backup_file(settings_path, root)
            except BackupError as exc:
                raise PublishError(f"settings.json 重写前备份失败：{exc}") from exc
            report.setdefault("backups", []).append({
                "file": str(settings_path), "backup": str(backup_path),
            })
    ensure_parent(settings_path)
    atomic_write(settings_path, candidate)
    actions_log.append({"path": asset["path"], "action": action})
    _record_step_actions(report, STEP_PERMISSION_GATE, actions_log)


def step_s10_codex_inline(root: Path, intents: Intents, plan: dict,
                          report: dict) -> None:
    """S10 执行：AGENTS.md codex-rules-inline 受管区块生成/增量更新（D5）。

    源 = 落地后的 .claude/rules/*.md + 元数据（S3 已刷新，两模式同动作）；
    区块外内容逐字保留；写前若屏障未归档过 AGENTS.md 则先 backup_file，
    BackupError 向上传播，写入走 atomic_write。
    """
    rules_dir = root / ".claude" / "rules"
    block = render_codex_inline(rules_dir, budget=CODEX_INLINE_BUDGET)
    agents_path = root / "AGENTS.md"
    existing = _safe_read(agents_path)
    actions_log: list = []
    if existing is None:
        ensure_parent(agents_path)
        atomic_write(agents_path, block)
        actions_log.append({"path": "AGENTS.md", "action": "created",
                            "branch": "codex-inline-create"})
    else:
        new_text, changed = replace_managed_region(
            existing, CODEX_INLINE_BEGIN, CODEX_INLINE_END, block
        )
        if changed:
            already_backed = any(
                b.get("file") == str(agents_path)
                for b in report.get("backups", [])
            )
            s4_created = any(
                action.get("path") == "AGENTS.md"
                and action.get("action") == "created"
                for step in report.get("steps", [])
                if step.get("name") == STEP_ENTRY_FILES
                for action in (step.get("actions") or [])
            )
            if not already_backed and not s4_created:
                backup_path = backup_file(agents_path, root)
                report.setdefault("backups", []).append({
                    "file": str(agents_path), "backup": str(backup_path),
                })
            atomic_write(agents_path, new_text)
            actions_log.append({"path": "AGENTS.md", "action": "updated",
                                "branch": "codex-inline-update"})
        else:
            actions_log.append({"path": "AGENTS.md", "action": "unchanged",
                                "branch": "codex-inline-idempotent"})
    _record_step_actions(report, STEP_CODEX_INLINE, actions_log)

def _bridge_actions(rules_dir: Path, bridge_dir: Path) -> tuple:
    """计算 omp 桥动作与 warnings（纯函数，dry-run/apply 共用）。

    源 = .claude/rules/*.md 减 OMP_BRIDGE_EXCLUDE。动作 op：
    create（缺失）/ repair（既有软链断链或指向非规则源）/ remove（孤儿软链，
    指向 .claude/rules/ 但源已退役）/ conflict-backup（与规则同名的非软链
    普通文件：归档后替换）。repair 仅针对软链；普通文件绝不无备份删除。
    warns 为仓内 warnings dict 形态（code/message/detail）。
    """
    sources = ({p.name for p in rules_dir.glob("*.md")}
               - OMP_BRIDGE_EXCLUDE) if rules_dir.is_dir() else set()
    actions: list = []
    warns: list = []
    if not bridge_dir.exists():
        return [("create", n) for n in sorted(sources)], warns
    entries = {p.name: p for p in bridge_dir.iterdir()}
    for name in sorted(sources):
        p = entries.get(name)
        want = f"../../.claude/rules/{name}"
        if p is None:
            actions.append(("create", name))
        elif p.is_symlink():
            if os.readlink(p) != want:
                actions.append(("repair", name))
        else:
            actions.append(("conflict-backup", name))
            warns.append({
                "code": OMP_WARNING_USER_FILE,
                "message": ".agents/rules/ 下与规则同名的普通文件将归档后替换",
                "detail": {"path": f".agents/rules/{name}"},
            })
    for name, p in sorted(entries.items()):
        if name in sources:
            continue
        if p.is_symlink() and ".claude/rules/" in os.readlink(p):
            actions.append(("remove", name))
            continue
        warns.append({
            "code": OMP_WARNING_USER_FILE,
            "message": ".agents/rules/ 内非管线文件，逐字保留",
            "detail": {"path": f".agents/rules/{name}"},
        })
    return actions, warns


def _apply_bridge_action(root: Path, bridge_dir: Path, op: str,
                         name: str) -> bool:
    """执行单个桥动作；返回是否走了物化降级（symlink 不可用）。"""
    bridge_dir.mkdir(parents=True, exist_ok=True)
    target = bridge_dir / name
    if op == "remove":
        target.unlink(missing_ok=True)
        return False
    if target.exists() or target.is_symlink():
        if op == "conflict-backup":
            backup_file(target, root)  # 归档到 cadence/legacy，可回滚
        target.unlink()
    try:
        os.symlink(f"../../.claude/rules/{name}", target)
        return False
    except OSError:
        src = root / ".claude" / "rules" / name
        atomic_write(target, _safe_read(src) or "")
        return True


def step_s11_omp_bridge(root: Path, intents: Intents, plan: dict,
                        report: dict) -> None:
    """S11 执行：.agents/rules 软链桥 + .omp/AGENTS.md 受管活引用。

    软链集合与规则集合（减 README）保持一致；.omp/AGENTS.md 整文件受管为
    两行活引用（@import 经 omp 实测展开，CodeGraph 块零副本）；旧内容
    备份归档后替换。symlink 不可用降级物化副本 + warning，不失败关闭。
    """
    rules_dir = root / ".claude" / "rules"
    bridge_dir = root / ".agents" / "rules"
    actions, warns = _bridge_actions(rules_dir, bridge_dir)
    actions_log: list = []
    materialized = False
    for op, name in actions:
        if _apply_bridge_action(root, bridge_dir, op, name):
            materialized = True
        actions_log.append({"path": f".agents/rules/{name}", "action": op})
    if materialized:
        warns.append({
            "code": OMP_WARNING_MATERIALIZED,
            "message": "symlink 不可用，omp 桥已物化副本（重跑可刷新，注意漂移）",
            "detail": {"bridge": ".agents/rules/"},
        })
    if warns:
        report.setdefault("warnings", []).extend(warns)

    omp_path = root / ".omp" / "AGENTS.md"
    existing = _safe_read(omp_path)
    if existing is not None and existing != OMP_AGENTS_MD_BODY:
        backup_path = backup_file(omp_path, root)
        report.setdefault("backups", []).append({
            "file": str(omp_path), "backup": str(backup_path),
        })
    if existing != OMP_AGENTS_MD_BODY:
        ensure_parent(omp_path)
        atomic_write(omp_path, OMP_AGENTS_MD_BODY)
        actions_log.append({"path": ".omp/AGENTS.md", "action": "managed-write"})
    _record_step_actions(report, STEP_OMP_BRIDGE, actions_log)


# 步骤名 → 执行函数映射
STEP_FUNCS = {
    STEP_DETECT: step_s1_detect,
    STEP_TEMPLATES: step_s2_locate_templates,
    STEP_RULES_FILES: step_s3_rules_files,
    STEP_ENTRY_FILES: step_s4_entry_files,
    STEP_SCAFFOLD: step_s5_scaffold,
    STEP_GITIGNORE: step_s6_gitignore,
    STEP_OPENSPEC_CONFIG: step_s7_openspec_config,
    STEP_CODEGRAPH: step_s8_codegraph,
    STEP_PERMISSION_GATE: step_s9_permission_gate,
    STEP_CODEX_INLINE: step_s10_codex_inline,
    STEP_OMP_BRIDGE: step_s11_omp_bridge,
}



# ---------------------------------------------------------------------------
# I3（codex 终审）：备份屏障过滤——只收集真实写入需求
# ---------------------------------------------------------------------------


def _openspec_needs_update(path: Path, action: str, template_path: str | None) -> bool:
    """对 S7 预演及只读自检使用与发布相同的合并候选。"""
    if action != "merge":
        return action != "skip"
    existing = _safe_read(path)
    template = _safe_read(Path(template_path)) if template_path else None
    if existing is None or template is None:
        return True
    candidate, _ = merge_yaml(template, existing)
    return candidate != existing


def _backup_required_for(target: Path, root: Path, plan: dict, intents: Intents) -> bool:
    """判定 target 是否真实需要备份（有实际写入/备份后终止动作）。

    规则（2026-08-19 权威化：两模式同动作即写入即备份）：
      * S3 规则文件：带冲突状态（drift/upgrade/replace）即写入 → 备份；无冲突跳过不备份；
      * S4 入口文件：upgrade/dedup/replace 确定性写入 → 备份；其余不写入 → 不备份；
      * S7 merge：候选与现状逐字节不同才写入（幂等 → 不备份）；
      * S7 remove-apply/replace：两模式均写入 → 备份；
      * 无法归属任何资产 → 保守保留（不放宽屏障）。
    """
    steps = plan.get("steps", {}) or {}
    key = str(target)

    def _matches(asset: dict) -> bool:
        return str(root / asset.get("path", "")) == key

    # S3 规则文件
    for asset in (steps.get(STEP_RULES_FILES, {}) or {}).get("assets", []) or []:
        if not _matches(asset):
            continue
        # 两模式统一：带冲突状态（drift/upgrade/replace）即写入 → 备份；无冲突跳过不备份
        return bool(asset.get("conflict"))

    # S4 入口文件
    for asset in (steps.get(STEP_ENTRY_FILES, {}) or {}).get("assets", []) or []:
        if not _matches(asset):
            continue
        action = asset.get("action")
        if action in ("insert", "upgrade", "dedup", "replace"):
            # 确定性插入/升级/归并/漂移替换（两模式同动作）→ 始终写入
            return True
        if action == "skip":
            # 只有预检确认候选没有变化时才可省略归档。缺少判定的计划保留备份。
            return asset.get("backup_needed", True)
        return False

    # S7 OpenSpec 配置
    for asset in (steps.get(STEP_OPENSPEC_CONFIG, {}) or {}).get("assets", []) or []:
        if not _matches(asset):
            continue
        action = asset.get("action")
        return action != "create" and _openspec_needs_update(
            target, action, (plan.get("templates") or {}).get("openspec_yaml"))

    # S9 权限投影（新增）
    for asset in (steps.get(STEP_PERMISSION_GATE, {}) or {}).get("assets", []) or []:
        if not _matches(asset):
            continue
        if asset.get("action") == "merge":
            existing = _safe_read(target)
            if existing is None:
                return True
            candidate, _ = merge_permission_gate(
                existing, asset.get("entries") or []
            )
            return candidate is not None and candidate != existing
        if asset.get("action") == "create":
            return True
        return False

    # 未匹配到任何资产（异常路径）→ 保守保留备份需求
    return True


def _filter_backup_needs(plan: dict, intents: Intents, root: Path) -> list:
    """过滤 plan.backup_needs，只保留真实写入需求（codex 终审 I3）。

    keep 决策与幂等（候选==现状）不进备份屏障，避免无效备份破坏幂等，
    也避免无必要备份失败导致的中止。
    """
    return [
        target for target in (plan.get("backup_needs", []) or [])
        if _backup_required_for(target, root, plan, intents)
    ]


# ---------------------------------------------------------------------------
# 主流程：dry-run / apply
# ---------------------------------------------------------------------------


def _planned_entry_warnings(
    root: Path, intents: Intents, plan: dict, report: dict,
) -> list[dict]:
    """只读预演 S4 入口合成，收集 apply 将产生的 warnings。

    预演复用与 apply 相同的 ``_compose_entry`` 纯函数，但只操作内存文本；
    因而不会创建入口、规则或备份文件。
    """
    kernel_source = _load_kernel_source()
    if not kernel_source:
        return []
    project_type = plan.get("project_type", "non-coding")
    s4_step = (plan.get("steps", {}) or {}).get(STEP_ENTRY_FILES, {})
    existing_rule_files = _entry_rule_files(root, plan)
    warnings: list[dict] = []
    for asset in s4_step.get("assets", []) or []:
        entry_name = asset["path"]
        entry_path = root / entry_name
        existing = _safe_read(entry_path)
        if existing is None:
            if asset.get("action") == "create":
                existing = render_base_entry(entry_name, project_type, existing_rule_files)
                state = "create"
            else:
                continue
        else:
            state = asset.get("conflict") or "skip"
        _composed, entry_warnings = _compose_entry(
            existing, kernel_source, state=state,
            project_type=project_type,
            entry_name=entry_name, existing_rule_files=existing_rule_files,
        )
        warnings.extend(entry_warnings)
    return warnings


def _planned_preview(root: Path, intents: Intents, plan: dict, report: dict) -> None:
    """只读预演 S3 overlay 与 S4 入口写入，填充 planned_* / pending。"""
    actions: list[dict] = []
    backups: set[str] = set()
    pending: list[dict] = []
    for target in _filter_backup_needs(plan, intents, root):
        try:
            backups.add(str(Path(target).relative_to(root)))
        except ValueError:
            pass

    templates_info = plan.get("templates", {}) or {}
    rules_root_str = templates_info.get("rules_root")
    rules_root = Path(rules_root_str) if rules_root_str else None
    rules_dir = root / ".claude" / "rules"
    s3 = (plan.get("steps", {}) or {}).get(STEP_RULES_FILES, {}) or {}
    for asset in s3.get("assets", []) or []:
        target_name = Path(asset.get("path", "")).name
        target = rules_dir / target_name
        template_source = asset.get("template_source", target_name)
        template_text = ""
        if rules_root is not None:
            try:
                template_text = (rules_root / template_source).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                template_text = ""
        if asset.get("action") == "skip" or asset.get("conflict") is None:
            # 主规则无漂移时，预演同一份 overlay 旧框架残留清理。
            if target_name == L1_RULE_FILENAME and template_text:
                overlay_target = cadence_state.overlay_path(rules_dir, target_name)
                existing_overlay = _safe_read_exact(overlay_target)
                if existing_overlay is not None:
                    _cleaned, cleaned_changed = cadence_state.repair_extracted_region(
                        existing_overlay, target_name, _l1_overlay_repairs(root, existing_overlay),
                    )
                    if cleaned_changed:
                        overlay_rel = str(overlay_target.relative_to(root))
                        actions.append({
                            "path": overlay_rel, "action": "overlay-cleaned",
                            "branch": "framework-cleanup",
                        })
                        backups.add(overlay_rel)
            continue
        existing = _safe_read(target)
        if existing is None or rules_root is None:
            continue
        if existing == template_text:
            continue
        rel = str(target.relative_to(root))
        actions.append({"path": rel, "action": "would-overwrite", "branch": "overlay-extracted"})
        backups.add(rel)
        base_text, origin = _rule_overlay_base(root, rel, existing, template_text)
        if target_name != L1_RULE_FILENAME and origin == "template-fallback" and _is_line_subset(existing, template_text):
            continue
        if origin == "template-fallback":
            pending.append({
                "asset": rel, "reason": "base-missing",
                "detail": "overlay 抽取以当前模板为保守基线",
            })
        overlay_target = cadence_state.overlay_path(rules_dir, target_name)
        existing_overlay = _safe_read_exact(overlay_target)
        new_overlay, changed = cadence_state.merge_overlay(
            existing_overlay, target_name, base_text, existing, origin,
            repairs=_l1_overlay_repairs(root, existing_overlay) if target_name == L1_RULE_FILENAME else (),
        )
        if changed and new_overlay is not None:
            overlay_rel = str(overlay_target.relative_to(root))
            actions.append({"path": overlay_rel, "action": "overlay-extracted", "branch": origin})
            backups.add(overlay_rel)

    s4 = (plan.get("steps", {}) or {}).get(STEP_ENTRY_FILES, {}) or {}
    kernel_source = _load_kernel_source()
    existing_rule_files = _entry_rule_files(root, plan)
    project_type = plan.get("project_type", "non-coding")
    for asset in s4.get("assets", []) or []:
        entry_name = asset.get("path", "")
        entry_path = root / entry_name
        existing = _safe_read(entry_path)
        if existing is None:
            continue
        state = asset.get("conflict") or asset.get("action") or "skip"
        composed, warnings = _compose_entry(
            existing, kernel_source, state=state,
            project_type=project_type,
            entry_name=entry_name, existing_rule_files=existing_rule_files,
        )
        if composed == existing:
            continue
        actions.append({"path": entry_name, "action": "would-update", "branch": state})
        backups.add(entry_name)
        for warning in warnings:
            if warning.get("code") == "UNIT_CONFLICT_USER_WINS":
                pending.append({
                    "asset": entry_name, "reason": "user-override",
                    "detail": warning.get("detail", {}),
                })

    report["planned_actions"] = actions
    report["planned_backups"] = sorted(backups)
    report["pending"] = pending


def run_dry_run(root: Path, intents: Intents, report: dict) -> int:
    """dry-run：compute_plan + 只读预演入口 warnings + 写报告，零写入。"""
    plan = compute_plan(root, intents)
    _sync_plan_to_report(plan, report, intents)
    # S2 模板定位失败（§11.5：skill 目录模板不完整 → 终止并报告，非零退出）
    if plan.get("failure"):
        report["overall"] = "fail"
        report["failure"] = {
            "file": plan["failure"].get("file") or plan["failure"].get("step") or STEP_TEMPLATES,
            "reason": plan["failure"].get("reason", ""),
            "recovery": plan["failure"].get("recovery", ""),
        }
        return 1
    report["warnings"] = _planned_entry_warnings(root, intents, plan, report)
    _planned_preview(root, intents, plan, report)
    report["overall"] = "ok"
    return 0


MANAGED_SNAPSHOT_ROOTS = (
    ".claude/rules",
    "cadence/framework-state",
    "CLAUDE.md",
    "AGENTS.md",
    ".mcp.json",
    ".codex/config.toml",
    ".gitignore",
    "openspec/config.yaml",
    ".claude/settings.json",
)


def _managed_file_snapshot(root: Path) -> set[str]:
    result: set[str] = set()
    for rel in MANAGED_SNAPSHOT_ROOTS:
        path = root / rel
        if path.is_file():
            result.add(rel)
        elif path.is_dir():
            for item in path.rglob("*"):
                if item.is_file():
                    result.add(str(item.relative_to(root)))
    return result


def _rollback_report_backups(
    report: dict, root: Path, pre_files: set[str] | None = None,
) -> None:
    """异常路径按本次备份恢复已写文件，并移除本次新建文件。"""
    restored: list[str] = []
    failed: list[dict] = []
    for entry in report.get("backups", []) or []:
        src = Path(str(entry.get("backup", "")))
        dst = Path(str(entry.get("file", "")))
        if not src.is_file() or not dst:
            continue
        try:
            shutil.copy2(src, dst)
            restored.append(str(dst))
        except OSError as exc:
            failed.append({"file": str(dst), "reason": str(exc)})
    removed_new: list[str] = []
    if pre_files is not None:
        for rel in sorted(_managed_file_snapshot(root) - pre_files):
            if rel.startswith("cadence/legacy/"):
                continue
            path = root / rel
            try:
                path.unlink()
                removed_new.append(rel)
            except OSError as exc:
                failed.append({"file": rel, "reason": str(exc)})
    report["rollback"] = {
        "restored": restored,
        "removed_new": removed_new,
        "failed": failed,
    }


def run_apply(root: Path, intents: Intents, report: dict) -> int:
    """apply：compute_plan → decisions 校验 → 全局备份屏障 → S1-S10 执行。

    执行顺序冻结（简报 Step 2）：
      1. compute_plan；
      2. 普通模式且 plan 有冲突 → load_decisions + validate_decisions，
         违规 → failed 报告 + 退出 1 + 零写入；
      3. 全局备份屏障：汇总 plan 全部 backup_needs 逐一 backup_file，
         任一失败 → 终止零发布（已建备份列入 report.backups）；
      4. 屏障通过后按 S1-S10 执行发布；
      5. S7 完成时计算 budget_seconds_excluding_codegraph = time.monotonic() - T0；
      6. 异常兜底 → overall=fail + 写报告 + 退出 1。
    """
    # 1. compute_plan
    plan = compute_plan(root, intents)
    _sync_plan_to_report(plan, report, intents)

    # 1b. S2 模板定位失败 → fail closed（§11.5：非零退出、目标项目零写入；
    # decisions/备份屏障/发布均不得继续）。
    if plan.get("failure"):
        report["overall"] = "fail"
        report["failure"] = {
            "file": plan["failure"].get("file") or plan["failure"].get("step") or STEP_TEMPLATES,
            "reason": plan["failure"].get("reason", ""),
            "recovery": plan["failure"].get("recovery", ""),
        }
        return 1

    # 2. decisions 校验（仅普通模式且 plan 有冲突）
    plan_conflicts = plan.get("conflicts", []) or []
    # default_keep 冲突（如 openspec rules.apply）不要求 decisions 文件覆盖
    required_conflicts = [c for c in plan_conflicts if not c.get("default_keep")]
    if not intents.no_interrupt and plan_conflicts:
        if intents.decisions is None:
            violations = [f"冲突缺少决策：{c['conflict_id']}" for c in required_conflicts]
        else:
            validate_external_path(intents.decisions, root)
            decisions = load_decisions(intents.decisions)
            violations = validate_decisions(plan, decisions)
        if violations:
            report["overall"] = "fail"
            report["failure"] = {
                "file": str(intents.decisions) if intents.decisions else None,
                "reason": "decisions 校验失败：" + "; ".join(violations),
                "recovery": "提供覆盖全部冲突的合法 --decisions 文件，或使用 --no-interrupt",
            }
            report["conflicts"] = [
                {
                    "conflict_id": c.get("conflict_id"),
                    "asset": c.get("asset"),
                    "state": c.get("state"),
                    "question": c.get("question"),
                    "recommendation": c.get("recommendation"),
                    # codex 终审 I4：失败报告同样携带 allowed_decisions
                    "allowed_decisions": c.get("allowed_decisions"),
                    # codex 三轮 C3：失败报告同样携带 default_keep（A/B 类判别）。
                    "default_keep": c.get("default_keep", False),
                }
                for c in plan_conflicts
            ]
            return 1
        # 校验通过：构建 conflict_id -> decision 映射存入 plan，供 step 读取。
        decisions_map: dict = {}
        if intents.decisions is not None:
            for entry in decisions:
                cid = entry.get("conflict_id") if isinstance(entry, dict) else None
                decision = entry.get("decision") if isinstance(entry, dict) else None
                if cid is not None:
                    decisions_map[cid] = decision
        plan["decisions_map"] = decisions_map
    else:
        plan["decisions_map"] = {}

    # 3. 全局备份屏障：汇总 plan 全部 backup_needs 逐一 backup_file
    # codex 终审 I3：屏障只收集真实写入需求（keep 决策与幂等候选剔除）。
    backup_needs = _filter_backup_needs(plan, intents, root)
    backups_done: list = []
    for target in backup_needs:
        try:
            backup_path = backup_file(Path(target), root)
            backups_done.append({"file": str(target), "backup": str(backup_path)})
            report["backups"] = list(backups_done)
        except BackupError as exc:
            # 任一失败 → 终止零发布；已建备份列入 report.backups
            report["backups"] = list(backups_done)
            report["overall"] = "fail"
            report["failure"] = {
                "file": str(target),
                "reason": f"备份屏障失败：{exc}",
                "recovery": "检查目标目录写权限后重试",
            }
            return 1

    # 4. 屏障通过后按 S1-S10 执行发布
    pre_files = _managed_file_snapshot(root)
    try:
        for step_name in STEP_ORDER:
            step_func = STEP_FUNCS[step_name]
            if step_name == STEP_CODEGRAPH:
                # S8 独立计时（_s8_record_elapsed 自记录，不计入 budget）
                step_func(root, intents, plan, report)
            else:
                # codex 终审 I4：S1-S7 执行阶段真实 time.monotonic() 计时
                t_step = time.monotonic()
                step_func(root, intents, plan, report)
                _record_step_elapsed(
                    report, step_name, int((time.monotonic() - t_step) * 1000),
                )
            # S7 完成时计算 budget_seconds_excluding_codegraph
            if step_name == STEP_OPENSPEC_CONFIG:
                report["budget_seconds_excluding_codegraph"] = time.monotonic() - T0
        # 若 S7 未执行到（异常路径），兜底在最后计算
        if report.get("budget_seconds_excluding_codegraph") is None:
            report["budget_seconds_excluding_codegraph"] = time.monotonic() - T0
    except NotImplementedError:
        # S1-S10 桩未实现：标记 degraded 但不 crash（骨架阶段允许）
        report["overall"] = "degraded"
        return 0
    except Exception as exc:  # noqa: BLE001 — 异常兜底（简报 Step 2.6）
        # I-4 修复：overall 收敛到 ok/degraded/fail 三值（crashed→fail）；
        # failure.file 填实际失败文件路径（从异常上下文提取）。
        report["overall"] = "fail"
        report["failure"] = {
            "file": _extract_failure_file(exc, locals().get("step_name")),
            "reason": f"执行异常：{exc}",
            "recovery": "已按备份回滚；检查日志后重试",
        }
        _rollback_report_backups(report, root, pre_files)
        return 1

    try:
        pending_path = cadence_state.save_pending(root, report.get("pending", []))
        if pending_path is not None:
            report["pending_file"] = str(pending_path)
    except OSError as exc:
        report.setdefault("warnings", []).append({
            "code": "PENDING_WRITE_FAILED",
            "message": f"pending 清单写入失败：{exc}",
            "detail": {},
        })
    if report["overall"] == "ok":
        report["overall"] = "ok"
    return 0


def run_verify(root: Path, report: dict) -> int:
    """--verify 只读自检：退出码 0 表示各项健康，1 表示存在漂移或过时项。

    纯只读（compute_plan 本身零写入；报告文件由 CLI 写在项目根之外）；
    ③④ 对从未生成过投影区块的项目报 not-generated（提示 apply）而不报
    漂移（D7：区分未生成与漂移）；⑤ 未安装层报 not-installed 不计退出码。
    S10 对 S4 已新建 AGENTS.md 的备份跳过语义属于预期行为，不作为漂移。
    """
    checks: list = []
    verify_intents = Intents(no_interrupt=True, project_type=None,
                             ignore_cadence=False, enable_playwright=False,
                             enable_codegraph=False, decisions=None)
    plan = compute_plan(root, verify_intents)
    failure = plan.get("failure")
    if failure and failure.get("step") == STEP_ENTRY_FILES:
        report.update(overall="drift", exit_code=1, checks=[{
            "name": "l0_version", "status": "drift", "items": [{
                "file": failure["file"],
                "status": "abnormal", "detail": failure["reason"],
            }],
        }])
        return 1
    templates_info = plan.get("templates", {}) or {}
    rules_root_str = templates_info.get("rules_root")
    rules_root = Path(rules_root_str) if rules_root_str else None

    # ① L0 版本（CLAUDE.md / AGENTS.md）
    kernel_source = _load_kernel_source()
    l0_items: list = []
    l0_drift = False
    for entry_name in ("CLAUDE.md", "AGENTS.md"):
        text = _safe_read(root / entry_name)
        if text is None:
            l0_items.append({"file": entry_name, "status": "missing",
                             "detail": "入口文件不存在，请先运行 rule-config apply"})
            l0_drift = True
            continue
        state = l0_block(text, kernel_source) if kernel_source else "insert"
        kb = _knowledge_base_entry(text, kernel_source, entry_name)
        if kb and kb.custom:
            report.setdefault("warnings", []).append(kb.warning(entry_name))
        if kb and (kb.moved or kb.migrated):
            detail = "知识库区块内嵌路由" if kb.moved else "知识库入口需要升级"
            l0_items.append({"file": entry_name, "status": "abnormal",
                             "detail": f"{entry_name}:{kb.line} {detail}，请运行 rule-config apply"})
            l0_drift = True
        elif state == "skip":
            l0_items.append({"file": entry_name, "status": "latest",
                             "detail": f"L0 版本 {L0_CURRENT_VERSION}（最新）"})
        elif state == "upgrade":
            pairs, _ = _analyze_l0_markers(text)
            old_ver = next((p[0]["version"] for p in pairs
                            if p[0]["version"] in L0_OLD_VERSIONS), "未知")
            l0_items.append({"file": entry_name, "status": "outdated",
                             "detail": f"L0 版本过时（当前 {old_ver}，"
                                       f"最新 {L0_CURRENT_VERSION}）"})
            l0_drift = True
        else:
            l0_items.append({"file": entry_name, "status": "abnormal",
                             "detail": f"L0 区块状态异常（{state}），"
                                       f"请运行 rule-config apply"})
            l0_drift = True
    checks.append({"name": "l0_version",
                   "status": "drift" if l0_drift else "ok", "items": l0_items})

    # ② 受管规则文件与模板哈希比对（S3 资产：skip=一致/create=缺失/replace=漂移）
    s3_assets = ((plan.get("steps", {}).get(STEP_RULES_FILES, {}) or {})
                 .get("assets", []) or [])
    rules_items: list = []
    rules_drift = False
    for asset in s3_assets:
        rel = asset.get("path")
        action = asset.get("action")
        if action == "skip":
            rules_items.append({"file": rel, "status": "ok",
                                "detail": "与模板一致"})
        elif action == "create":
            rules_items.append({"file": rel, "status": "missing",
                                "detail": "规则文件缺失，请运行 rule-config apply"})
            rules_drift = True
        else:
            detail = "与模板不一致（漂移）"
            if rules_root is not None and (root / rel).exists():
                try:
                    tpl_name = asset.get("template_source", Path(rel).name)
                    detail = ("与模板不一致（漂移）："
                              f"landed={sha256_file(root / rel)[:12]} "
                              f"template={sha256_file(rules_root / tpl_name)[:12]}")
                except OSError:
                    pass
            rules_items.append({"file": rel, "status": "drift", "detail": detail})
            rules_drift = True
    checks.append({"name": "rules_hash",
                   "status": "drift" if rules_drift else "ok", "items": rules_items})

    # ③ 权限投影区块 vs 元数据重算结果（期望值来自模板，apply 后两者一致）
    gate_items: list = []
    gate_drift = False
    settings_text = _safe_read(root / ".claude" / "settings.json")
    gate_ctx = plan.get("gate_context") or build_gate_context(
        root, plan.get("project_type", "non-coding"))
    expected_entries = plan.get("permission_gate_entries") or (
        collect_permission_gate_entries(
            rules_root, plan.get("project_type", "non-coding"), gate_ctx
        ) if rules_root is not None else []
    )
    if settings_text is None or PERMISSION_GATE_BEGIN not in settings_text:
        gate_items.append({"status": "not-generated",
                           "detail": "从未生成过权限投影区块，请运行 rule-config apply"})
    else:
        try:
            doc = json.loads(settings_text)
            deny = ((doc or {}).get("permissions") or {}).get("deny") \
                if isinstance(doc, dict) else None
        except (ValueError, TypeError):
            deny = None
        if isinstance(deny, list):
            begin_idx = end_idx = None
            for idx, item in enumerate(deny):
                if item == PERMISSION_GATE_BEGIN:
                    begin_idx = idx
                elif item == PERMISSION_GATE_END and begin_idx is not None:
                    end_idx = idx
                    break
            actual = (deny[begin_idx + 1:end_idx]
                      if begin_idx is not None and end_idx is not None else None)
            if actual == expected_entries:
                gate_items.append({"status": "ok",
                                   "detail": "与元数据重算结果一致"})
            else:
                gate_items.append({"status": "drift",
                                   "detail": "权限投影区块与元数据重算结果不一致，"
                                             "请重新运行 rule-config apply"})
                gate_drift = True
        else:
            gate_items.append({"status": "drift",
                               "detail": "settings.json 结构异常（permissions.deny 不可读）"})
            gate_drift = True
    checks.append({"name": "permission_gate",
                   "status": "drift" if gate_drift else "ok", "items": gate_items})

    # ④ codex-rules-inline 区块 vs 源重算结果（源=落地规则目录）
    inline_items: list = []
    inline_drift = False
    agents_text = _safe_read(root / "AGENTS.md")
    expected_block = render_codex_inline(root / ".claude" / "rules")
    if agents_text is None or CODEX_INLINE_BEGIN not in agents_text:
        inline_items.append({"status": "not-generated",
                             "detail": "从未生成过 codex-rules-inline 区块，"
                                       "请运行 rule-config apply"})
    else:
        b = agents_text.find(CODEX_INLINE_BEGIN)
        e = agents_text.find(CODEX_INLINE_END)
        actual_block = (agents_text[b:e + len(CODEX_INLINE_END)]
                        if (b != -1 and e > b) else "")
        if actual_block.rstrip("\n") == expected_block.rstrip("\n"):
            line_count = len(actual_block.rstrip("\n").split("\n"))
            if line_count > CODEX_INLINE_BUDGET:
                inline_items.append({"status": "drift",
                                     "detail": f"区块 {line_count} 行超出 "
                                               f"{CODEX_INLINE_BUDGET} 行预算"})
                inline_drift = True
            else:
                inline_items.append({"status": "ok",
                                     "detail": f"与源重算结果一致（{line_count} 行）"})
        else:
            inline_items.append({"status": "drift",
                                 "detail": "codex-rules-inline 区块与源重算结果"
                                           "不一致，请重新运行 rule-config apply"})
            inline_drift = True
    checks.append({"name": "codex_inline",
                   "status": "drift" if inline_drift else "ok", "items": inline_items})

    # ⑤ 三层软链解析（shared / claude / codex；未安装不计退出码）
    link_items: list = []
    link_drift = False
    home = Path.home()
    for layer_name, layer_path in (
        ("shared", home / ".agents" / "skills" / "rule-config"),
        ("claude", home / ".claude" / "skills" / "rule-config"),
        ("codex", home / ".codex" / "skills" / "skills" / "rule-config"),
    ):
        if not layer_path.exists() and not layer_path.is_symlink():
            link_items.append({"layer": layer_name, "status": "not-installed",
                               "detail": "该客户端层未安装（不计入退出码）"})
        elif layer_path.is_symlink() and (layer_path / "SKILL.md").is_file():
            link_items.append({"layer": layer_name, "status": "ok",
                               "detail": f"→ {layer_path.resolve()}"})
        else:
            link_items.append({"layer": layer_name, "status": "broken",
                               "detail": "软链缺失或未指向 Cadence 源，"
                                         "请重新运行 install.sh"})
            link_drift = True
    checks.append({"name": "symlink_resolution",
                   "status": "drift" if link_drift else "ok", "items": link_items})

    # ⑥ omp 资产：.agents/rules 软链桥 + .omp/AGENTS.md 受管活引用
    #    （无落地规则目录或从未 apply 的项目报 not-generated，不算漂移）
    omp_items: list = []
    omp_drift = False
    rules_dir_v = root / ".claude" / "rules"
    if not rules_dir_v.is_dir() or not any(rules_dir_v.glob("*.md")):
        omp_items.append({"status": "not-generated",
                          "detail": "无落地规则目录，请先运行 rule-config apply"})
    else:
        actions_v, _warns_v = _bridge_actions(rules_dir_v,
                                              root / ".agents" / "rules")
        if actions_v:
            omp_items.append({
                "status": "drift",
                "detail": "软链桥与规则集合不一致（"
                          + "; ".join(f"{op} {n}" for op, n in actions_v[:8])
                          + ("…" if len(actions_v) > 8 else "")
                          + "），请重新运行 rule-config apply"})
            omp_drift = True
        else:
            omp_items.append({"status": "ok",
                              "detail": "软链桥与规则集合一致（减 README）"})
        omp_text_v = _safe_read(root / ".omp" / "AGENTS.md")
        if omp_text_v is None:
            omp_items.append({"status": "not-generated",
                              "detail": ".omp/AGENTS.md 不存在，请运行 rule-config apply"})
        elif omp_text_v != OMP_AGENTS_MD_BODY:
            omp_items.append({"status": "drift",
                              "detail": ".omp/AGENTS.md 与受管活引用不一致，"
                                        "请重新运行 rule-config apply"})
            omp_drift = True
        else:
            omp_items.append({"status": "ok", "detail": "受管活引用一致"})
    checks.append({"name": "omp_assets",
                   "status": "drift" if omp_drift else "ok", "items": omp_items})
    config = "openspec/config.yaml"
    s7 = plan.get("steps", {}).get(STEP_OPENSPEC_CONFIG, {})
    asset = next((a for a in s7.get("assets", []) if a["path"] == config), {})
    drift = _openspec_needs_update(root / config, asset.get("action", "missing"),
                                   templates_info.get("openspec_yaml"))
    status = "drift" if drift else "ok"
    checks.append({"name": "openspec_config", "status": status, "items": [{
        "file": config, "status": status,
        "detail": "配置需要运行 rule-config apply 更新" if drift else "与 S7 合并候选一致",
    }]})
    exit_code = 1 if any(c["status"] == "drift" for c in checks) else 0
    report["overall"] = "drift" if exit_code == 1 else "healthy"
    report["checks"] = checks
    report["exit_code"] = exit_code
    return exit_code


def run_remove_permission_gate(root: Path, report: dict) -> int:
    """--remove-permission-gate：整体移除受管权限区块（单文件写入）。

    备份→atomic_write；不可解析→fail 退出 1 且不动文件；无受管区→告警退出 0。
    """
    settings_path = root / ".claude" / "settings.json"
    existing = _safe_read(settings_path)
    new_text, removed = remove_permission_gate(existing)
    if removed is None:
        report["overall"] = "fail"
        report["failure"] = {
            "file": ".claude/settings.json",
            "reason": "settings.json 无法解析，拒绝不安全改写",
            "recovery": "手工修复 JSON 后重试",
        }
        return 1
    if not removed:
        report["warnings"].append(
            "未发现 cadence-managed 权限区块，无需移除")
        return 0
    try:
        backup_path = backup_file(settings_path, root)
    except BackupError as exc:
        report["overall"] = "fail"
        report["failure"] = {
            "file": ".claude/settings.json",
            "reason": f"备份失败：{exc}",
            "recovery": "检查目标目录写权限后重试",
        }
        return 1
    atomic_write(settings_path, new_text)
    report["backups"] = [{"file": str(settings_path),
                          "backup": str(backup_path)}]
    report["hints"] = {"next": "如需恢复拦截，重新运行 rule-config apply"}
    return 0


def _sync_plan_to_report(plan: dict, report: dict, intents: Intents) -> None:
    """将 compute_plan 的探测结果同步到报告 steps/conflicts/project_type。"""
    report["project_type"] = plan.get("project_type", "non-coding")
    # 同步 S5 历史目录检测结果（dry-run 与 apply 初始报告均需含此字段）。
    report["history_detected"] = plan.get("history_detected", []) or []
    steps_in_plan = plan.get("steps", {}) or {}
    report_steps: list = []
    for step_name in STEP_ORDER:
        step_data = steps_in_plan.get(step_name, {})
        if not step_data:
            step_data = _step_skeleton(step_name)
        report_steps.append({
            "name": step_name,
            "status": step_data.get("status", "skip"),
            "action": step_data.get("action"),
            "reason": step_data.get("note", ""),
            "elapsed_ms": step_data.get("elapsed_ms", 0),
            "assets": step_data.get("assets", []),
            "conflicts": step_data.get("conflicts", []),
        })
    report["steps"] = report_steps
    report_conflicts: list = []
    for c in (plan.get("conflicts", []) or []):
        conflict_entry = {
            "conflict_id": c.get("conflict_id"),
            "asset": c.get("asset"),
            "state": c.get("state"),
            "question": c.get("question"),
            "recommendation": c.get("recommendation"),
        }
        # codex 终审 I4：Agent 需凭 allowed_decisions 提问并生成 decisions
        conflict_entry["allowed_decisions"] = c.get("allowed_decisions")
        # codex 三轮 C3（方案 X）：报告携带 default_keep，明示该冲突具备安全默认
        # （无响应→保留并报告 status=0），供 Agent 与测试判别 A/B 类。
        conflict_entry["default_keep"] = c.get("default_keep", False)
        report_conflicts.append(conflict_entry)
    report["conflicts"] = report_conflicts


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rule-config",
        description="受管生命周期配置（dry-run / apply 两阶段）",
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default=None,
        choices=("dry-run", "apply", "verify"),
        help="dry-run 只探测写报告零写入；apply 执行发布；verify 只读自检",
    )
    parser.add_argument("--project-root", required=True, help="目标项目根目录")
    parser.add_argument("--report", required=True, help="报告 JSON 输出路径")
    parser.add_argument(
        "--no-interrupt",
        action="store_true",
        help="无中断模式：冲突按权威规则自动决策，不要求 --decisions",
    )
    parser.add_argument(
        "--project-type",
        choices=("coding", "non-coding"),
        default=None,
        help=(
            "项目类型两模式规则：普通模式仅在检测为 non-coding 时可提升为 "
            "coding（检测 coding 则忽略）；no-interrupt 模式忽略，以检测结果为准"
        ),
    )
    parser.add_argument(
        "--ignore-cadence",
        action="store_true",
        help="将 cadence/ 加入 .gitignore",
    )
    parser.add_argument(
        "--enable-playwright",
        action="store_true",
        help="创建 .claude/rules/playwright.md",
    )
    parser.add_argument(
        "--enable-codegraph",
        action="store_true",
        help="非 Coding 项目也执行 S8 CodeGraph 配置",
    )
    parser.add_argument(
        "--defer-codegraph-index",
        action="store_true",
        help="仅配置 CodeGraph MCP，索引由调用方后续阶段构建",
    )
    parser.add_argument(
        "--remove-permission-gate",
        action="store_true",
        help="独立模式：整体移除 .claude/settings.json 中的 cadence-managed 权限区块后退出",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="只读自检：L0 版本/规则哈希/权限投影/内联漂移/软链解析五项，"
             "退出码 0=健康 1=漂移",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="--verify 时向 stdout 仅输出完整 JSON 报告（CI 断言可消费）",
    )
    parser.add_argument(
        "--decisions",
        default=None,
        help="决策 JSON 文件（普通模式有冲突时必需）",
    )
    return parser


def _parsed_action(args: argparse.Namespace) -> str:
    """校验互斥选择。只使用 argparse 已解析的值，包括用法错误前取得的值。"""
    if args.remove_permission_gate:
        if args.mode is not None:
            raise UsageError("--remove-permission-gate 为独立模式，不能与位置动作并用")
        if args.verify:
            raise UsageError("--verify 与 --remove-permission-gate 互斥")
        return "remove-permission-gate"
    if args.verify:
        if args.mode not in (None, "verify"):
            raise UsageError("--verify 为独立模式，不能与 dry-run/apply 并用")
        return "verify"
    if args.mode is None:
        raise UsageError("缺少模式（dry-run / apply / verify）或 --verify / --remove-permission-gate")
    return args.mode


def _fail_missing_yaml(ctx: dict) -> int:
    failure = {"file": __file__, "reason": "missing dependency: PyYAML",
               "recovery": "pip install pyyaml"}
    ctx["failure"] = failure
    if "report_path" in ctx:
        report = {"overall": "fail", "mode": "normal", "failure": failure,
                  "steps": [], "hints": {"next": "project-rules-examples"}}
        ctx["report"] = report
    sys.stderr.write("rule-config: 缺少依赖 PyYAML，请执行 pip install pyyaml\n")
    return 77


def _emit_verdict(exit_code: int, ctx: dict) -> None:
    """输出末行回执，或按请求输出单份原生自检 JSON。帮助文本由 argparse 输出。

    `overall` 是末键，退出码 0 对应 success，非 0 对应 failed。
    `native` 保留业务报告的 ok/degraded/fail 或自检的 healthy/drift。
    """
    if ctx.get("help"):
        return
    report = ctx.get("report")
    failure = (report or ctx).get("failure")
    if "verify_root" in ctx:
        if not report or report.get("mode") != "verify":
            # 在自检开始前失败。磁盘仍采用原有失败报告，stdout 采用自检格式。
            report = {"overall": "fail", "mode": "verify", "project_root": ctx["verify_root"],
                      "checks": [], "exit_code": exit_code, "failure": failure}
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return
    if exit_code != 0 and not failure:
        failure = {
            "file": None,
            "reason": f"未生成执行报告（退出码 {exit_code}，详见 stderr）",
            "recovery": "按 stderr 提示修正命令行参数后重试",
        }
    sys.stdout.write(json.dumps({
        "schema": "cadence.skill-receipt/v1",
        "skill": "rule-config",
        "action": ctx.get("action"),
        "exit_code": exit_code,
        "native": report.get("overall") if report else None,
        "report": ctx.get("report_path"),
        "failure": failure,
        "run_id": os.environ.get("CADENCE_SKILL_RUN_ID"),
        "overall": "success" if exit_code == 0 else "failed",
    }) + "\n")
    sys.stdout.flush()


def main(argv: Optional[list] = None) -> int:
    """CLI 入口：执行 `_main` 后在 stdout 末行输出收尾报告。"""
    ctx: dict = {}
    exit_code = _main(argv, ctx)
    if ctx.get("report") is not None:
        report_path = Path(ctx["report_path"])
        try:
            write_report(report_path, ctx["report"])
        except OSError as exc:
            # 报告写入失败时保留已确定的进程退出码和 stdout 诊断。
            sys.stderr.write(f"rule-config: 无法写出报告到 {report_path}：{exc}\n")
    _emit_verdict(exit_code, ctx)
    return exit_code


def _main(argv: Optional[list], ctx: dict) -> int:
    """CLI 主体。退出码：0=success/degraded，1=failed，2=usage，77=missing-yaml。

    ctx 保存本次解析的动作、输出格式与报告，供收尾时使用。
    """
    global T0
    T0 = time.monotonic()  # 入口第一行：budget 基准

    parser = _build_parser()
    args = argparse.Namespace()
    usage_code = 0
    try:
        parser.parse_args(argv, namespace=args)
    except SystemExit as exc:
        usage_code = exc.code if isinstance(exc.code, int) else 2
        if usage_code == 0:
            ctx["help"] = True
            return 0

    try:
        action = _parsed_action(args)
        ctx["action"] = action
    except UsageError as exc:
        if not usage_code:  # argparse 已打印语法错误时，保留该诊断。
            sys.stderr.write(f"rule-config: {exc}\n")
            ctx["failure"] = {"file": None, "reason": str(exc), "recovery": "指定单一动作后重试"}
        usage_code = 2
    if usage_code and (yaml is not None or not args.project_root or not args.report):
        return _fail_missing_yaml(ctx) if yaml is None else usage_code

    # 构造 intents
    root = Path(args.project_root).resolve()
    report_path = Path(args.report).resolve()
    ctx["report_path"] = str(report_path)
    if args.json and ctx.get("action") == "verify":
        ctx["verify_root"] = str(root)
    decisions_path = Path(args.decisions).resolve() if args.decisions else None

    # --report 必须位于项目根之外（Plan L22 全局约束：脚本拒绝根内路径）。
    # 若 report 路径在项目根内 → stderr 输出错误 + exit 2。
    # 注意：不尝试写报告文件，因为报告路径本身非法。
    try:
        validate_external_path(report_path, root)
    except UsageError as exc:
        sys.stderr.write(f"rule-config: {exc}\n")
        ctx["failure"] = {"file": str(report_path), "reason": str(exc),
                          "recovery": "将 --report 路径放在项目根目录之外"}
        return 2

    if yaml is None:
        return _fail_missing_yaml(ctx)

    # decisions 必须位于项目根之外（外部输入；根内 → UsageError，退出码 2）
    if decisions_path is not None:
        try:
            validate_external_path(decisions_path, root)
        except UsageError as exc:
            report = build_report("normal" if not args.no_interrupt else "no-interrupt", root)
            report["overall"] = "fail"
            report["failure"] = {
                "file": str(decisions_path),
                "reason": str(exc),
                "recovery": "将 decisions 文件放在项目根目录之外（外部输入）",
            }
            ctx["report"] = report
            return 2

    intents = Intents(
        no_interrupt=args.no_interrupt,
        project_type=args.project_type,
        ignore_cadence=args.ignore_cadence,
        enable_playwright=args.enable_playwright,
        enable_codegraph=args.enable_codegraph,
        decisions=decisions_path,
        defer_codegraph_index=args.defer_codegraph_index,
    )

    mode = "no-interrupt" if args.no_interrupt else "normal"
    if action == "verify":
        report = {
            "overall": "healthy",
            "mode": "verify",
            "project_root": str(root),
            "checks": [],
            "exit_code": None,
        }
    else:
        report = build_report(mode, root)
    ctx["report"] = report

    try:
        if action == "remove-permission-gate":
            exit_code = run_remove_permission_gate(root, report)
        elif action == "verify":
            exit_code = run_verify(root, report)
        elif action == "dry-run":
            exit_code = run_dry_run(root, intents, report)
        else:
            exit_code = run_apply(root, intents, report)
    except Exception as exc:  # noqa: BLE001 — 顶层异常兜底
        # I-4 修复：overall 收敛三值（crashed→fail）；failure.file 必填。
        report["overall"] = "fail"
        report["failure"] = {
            "file": _extract_failure_file(exc, None),
            "reason": f"未捕获异常：{exc}",
            "recovery": "检查日志后重试",
        }
        exit_code = 1

    if action == "verify" and not args.json:
        for check in report.get("checks", []):
            for item in check.get("items", []):
                label = item.get("file") or item.get("layer") or ""
                sys.stdout.write(
                    f"[{check['status']}] {check['name']} {label}: "
                    f"{item.get('detail', '')}\n")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
