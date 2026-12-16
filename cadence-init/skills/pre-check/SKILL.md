---
name: pre-check
description: Use when setting up development environments or incrementally configuring npx/uvx/ast-grep/codegraph/openspec/superpowers tools without requiring user interaction. IMPORTANT - All user interactions MUST be in Chinese (中文) - triggers when tools need installation.
---

# 前置条件检查

## 概述

本 Skill 通过关联脚本完成前置条件检查、OpenSpec 客户端产物补齐、Superpowers 同步和结构化复核。模型侧只负责定位脚本、在项目根调用一次脚本，以及读取报告并向用户呈现结果；确定性的安装、写入、同步和验证均由脚本处理。

脚本默认不收集任何私密信息，也不修改用户全局配置。`run` 可能在项目根写入 OpenSpec 客户端产物，并在需要时准备 Superpowers 来源及其技能链接；`check` 仅探测，不执行写入。Playwright 默认不启用，只有用户明确要求时才可选择。

## 参数边界

- 参数中的完整 token `no-interrupt` 或 `--no-interrupt` 表示无人工中断模式。
- 普通模式和 `--no-interrupt` 模式的失败语义不同，不能混用。
- 不询问、不收集、不验证 API Key、Token 或密码；真实密钥由用户自行在后续配置中替换占位符。
- `unsupported` 必须明确报告为需要人工处理，不静默改由模型自由编排。

## 执行契约

### 步骤 1：定位 skill 目录与绝对路径

在项目根执行 `pwd -P`，记为 `<PROJECT_ROOT>`；从当前 skill 目录拼出 `<PRE_CHECK_SH>=<skill-dir>/scripts/pre-check.sh`。不要进入 skill 目录或复制脚本；脚本依赖同目录 `scripts/mirrors/{default,cn}.sh`。

### 步骤 2：在项目根一次调用脚本

仅执行一次与参数相符的命令：

```bash
cd "<PROJECT_ROOT>" && bash "<PRE_CHECK_SH>" run [--mirror cn] [--no-interrupt]
```

仅探测用 `check`；升级只在明确要求时添加 `--upgrade`。stdout 为一份 JSON，stderr 为中文摘要；不得自行改写安装、OpenSpec、Git 或软链命令。

`--upgrade` 的升级范围：ast-grep、codegraph、openspec、pi-mcp-adapter 与 uv 本体。pi-mcp-adapter 经 pi 自带的更新机制升级并沿用当前镜像的 npm 源，固定版本写法（`npm:pi-mcp-adapter@x.y.z`）视为用户的有意选择，不改动；升级后版本未追到 latest 按升级失败报告。

`--upgrade` 的升级结果同时体现在 `phases[]` 的 `upgrade` 条目与 `steps[]` 的逐工具项上：`upgrade` phase 给出汇总状态与计数（成功升级数、无需升级数），失败摘要落在 phase `error`，逐工具版本以 `steps[]` 为准；必须核对逐工具结果与汇总是否一致，失败摘要中的版本值应与 `steps[]` 中对应失败项逐字一致。不一致时以脚本回执为准如实呈现，不得由模型侧补写或推测版本号。

脚本调用必须保持项目根 cwd。除显式传入的 `--mirror cn`、`--no-interrupt` 和 `--upgrade` 外，不自行拼接额外流程；报告文件由调用方按既有生命周期管理。

### 步骤 3：读取 JSON 报告并呈现

读取 `overall`、原有 `steps[]`、五项 `phases[]`（传 `--upgrade` 时多一项 `upgrade`，位于 `base-tools` 与 `openspec` 之间）、顶层 `warnings[]` 与 `backups[]`，呈现 `result/action/duration_ms/created/updated/skipped/conflicts`；Superpowers phase 呈现 `origin/branch/before_revision/after_revision`。`overall=success` 且全部阶段通过（`--upgrade` 时含 `upgrade` 项）才报告完成；重跑以 phase `skipped`/`all-skipped` 和产物无变化证明幂等。

呈现 `not-run` 条目时必须说明该阶段未执行，并给出该条目的 `reason`（上游失败为 `upstream-failed:<phase>`、信号中断为 `signal:<SIG>`、非预期退出为 `unexpected-exit:rc=<n>`）；不得把 `not-run` 呈现为已跳过或无变更。

stdout 整份解析为一个 JSON 对象。顶层 `schema` 固定为 `cadence.skill-receipt/v1`，`skill` 为 `pre-check`。`action` 取已解析的 `run` 或 `check`，用法错误使动作无法确定时为 `null`。`run_id` 原样回传环境变量 `CADENCE_SKILL_RUN_ID`，未设置为 `null`，显式空串为 `""`。

`exit_code` 是进程的整数退出码。普通模式出现部分失败时，回执为 `partial / 0`。无人值守模式失败时，`overall` 为 `failed`，`exit_code` 为实际非零值。`--help` 将帮助写入 stderr 并以 0 退出。

脚本在预检期间收到 `SIGHUP`、`SIGINT`（Ctrl+C）或 `SIGTERM` 时，回执为 `failed`，进程与回执的退出码分别为 129、130、143。正在执行的阶段以 `error="interrupted:<SIG>"` 收尾，该条目只带九个基础字段（不含 Git 与软链的阶段专属字段），其后计划内阶段记为 `not-run`（`reason=signal:<SIG>`）；该阶段可能存在部分写入，呈现时必须如实提示。

`--no-interrupt` 任一 phase failed 或脚本非零立即停止，报告失败原因、已完成 phase 和恢复建议；停止时计划内未执行的 phase 会在回执中显式出现为 `result=not-run` 并带 `reason`（上游失败为 `upstream-failed:<phase>`），呈现时必须逐条列出，不得省略或改写为已跳过。普通模式也不自行执行未覆盖写入。`unsupported` 必须报告人工处理，不静默回退模型自由编排。

Playwright 仅用户明确要求时 opt-in，未要求不安装、不写入。API Key 只展示 `your_zhipu_api_key`、`your_minimax_api_key` 占位符和安全提醒，不询问、不收集、不验证真实密钥。

## 报告与边界说明

脚本报告保留兼容的 `steps[]`，并提供固定顺序的五项 `phases[]`：`base-tools`、`openspec`、`superpowers-git`、`superpowers-links`、`verify`（传 `--upgrade` 时在 `base-tools` 与 `openspec` 之间多一项 `upgrade`）。呈现 phase 时以脚本返回的 `result` 和计数为准，不根据模型侧猜测补写状态。phase 的 `result` 取值集合为 `success`、`partial`、`skipped`、`failed`、`not-run`：`skipped` 表示已执行但无变更，`not-run` 表示未执行。模型不得把 `not-run` 推断为成功或跳过。

普通模式下，失败 phase 可被记录为 `partial` 并继续脚本规定的后续阶段，最终必须如实报告整体状态；这不表示成功，也不允许自行补做脚本未覆盖的写入。`--no-interrupt` 下失败立即阻断下游写入。阶段错误应说明失败原因、已完成 phase 和恢复建议。

软链拓扑以解析后最终等价为准：现网直连源路径、兼容中转链均视为同一有效拓扑；已有正确链接应保持幂等，非目标用户内容不得被触碰。冲突和不可支持的布局按报告语义转人工处理。

### OpenSpec 共享技能布局

OpenSpec 2.x 将项目技能统一写入 `.agents/skills/`，并通过 `.openspec-target` 逐行登记已配置客户端（首字段为工具名，可带 `own-files`）。已登记 Pi/Kimi 的就绪检查以六项共享核心技能（`apply-change`、`archive-change`、`explore`、`propose`、`sync-specs`、`update-change`）的可读非空 `SKILL.md` 为准，不要求已退役的 `.pi/prompts/` 或客户端副本；共享技能不完整时不得回退旧目录。未登记对应客户端时仍验证完整旧布局，兼容1.x只登记Codex的marker。投影由 OpenSpec CLI 管理，Agent 不手工补建旧目录。

OpenSpec CLI 2.1.0 起初始化默认把技能装入用户家目录的全局作用域（`~/.agents/skills`），项目根只剩 `openspec/` 骨架，四端复核无法通过。脚本在探测到 CLI 版本 ≥ 2.1.0 时，会为缺失客户端的初始化调用显式钉住项目作用域（`--scope project`）；更早版本不认识该参数，脚本不会追加。复核失败时 phase `error` 会点明该原因并给出补救方向。Agent 不手工传入作用域参数，也不手工补建投影。

OpenSpec CLI 2.1.0 起的初始化与更新需要克隆 GitHub 上对应版本的技能，而 CLI 自身没有网络超时。脚本因此对这类调用设置单次超时（默认 60 秒，可用 `CADENCE_OPENSPEC_TIMEOUT_S` 调整）和阶段级网络预算（默认 180 秒，可用 `CADENCE_OPENSPEC_BUDGET_S` 调整，初始化与更新共享），超时按失败报告，phase `error` 会写明已尝试次数和下一步。`--mirror cn` 时按序尝试镜像配置里的 GitHub 加速代理（`CADENCE_GITHUB_PROXIES`），仅作用于该次调用的子进程环境，不写入任何 git 配置；官方源直连。更早版本的 CLI 不需要克隆，保持原有直接调用。

其余两处依赖外网的环节同样跟随当前镜像：安装 pi-mcp-adapter 时让 pi 内部的 npm 使用镜像源；codegraph 的 npm 包在镜像缺少平台子包时，其 npm shim 会回退为从 GitHub Releases 下载运行时，`--mirror cn` 下脚本按序让该下载经 GitHub 加速代理（shim 的 `CODEGRAPH_DOWNLOAD_BASE`），用户已自行设置该变量时不覆盖。脚本不执行 codegraph 的初始化、索引或同步，索引由 `rule-config` 等后续阶段决定。

### 投影保护与 `warnings[]`

`run` 模式在执行 OpenSpec 外部命令（`init`/`update`）前，对客户端投影做只读哈希快照并暂存既有文件前像：`.claude/commands/opsx/` 全量、`.claude`/`.agents`/`.codex`/`.pi`/`.kimi-code` 下的 `openspec-*` skill 目录、`.pi/prompts/opsx-*.md`。命令结束后重新快照并比较；被改写或删除的既有文件，改前内容归档到 `cadence/legacy/<14位时间戳>/<相对路径>`，并在 `warnings[]` 记录 `EXTERNAL_PROJECTION_USER_EDIT_OVERWRITTEN`（附 `path` 与 `archive`），同时在该记录的 `backups[]` 中写入 `{path, archive, reason}`。内容未变化时零归档、零警告，保持幂等；`check` 模式不执行外部命令，因此不触发保护逻辑。归档目录沿用 `rule-config` 约定：`cadence/legacy/.gitignore` 内容为 `*` 与 `!.gitignore`，同秒已有归档目录时追加 `-2`/`-3` 后缀，不覆盖既有归档。

`warnings[]` 是内容级关注项：不改变 `overall` 与退出码。呈现时必须逐条告知用户，并提示可从 `archive` 路径取回被覆盖的手改内容。保护逻辑自身失败只记录 `PROJECTION_GUARD_FAILED`，绝不阻断 phase 与主流程。

默认 Playwright 行为是跳过，不安装、不写入；只有用户明确提出浏览器自动化需求时才执行 opt-in。API Key 仅保留以下安全提醒：

- 智普配置使用 `your_zhipu_api_key` 占位符。
- MiniMax 配置使用 `your_minimax_api_key` 占位符。
- 不收集真实密钥，用户应自行替换占位符。

🔴 安全提醒：请不要将 API Key 直接告诉 Claude Code。稍后在 MCP 配置步骤中，配置文件会使用占位符，您需要自行替换为真实密钥。

## 失败处理

- 基础工具 phase 失败时，按当前模式遵循脚本报告：无人工中断模式停止并返回非零；普通模式保留 `partial`/`failed` 状态和恢复建议。
- OpenSpec、Superpowers 或复核 phase 失败时，不将失败降级为成功，也不执行脚本之外的替代写入。
- `unsupported`、冲突、来源不可用或验证失败均须明确标注人工处理边界。
- 任何完成声明都必须同时满足 `overall=success`、五项 phase 通过和报告中的产物状态要求；传 `--upgrade` 时还须 `upgrade` phase 通过。`not-run` 一律不算通过，中断收尾的 in-flight `failed` 条目同样不算通过。
