# rule-config 脚本纯函数库单元测试（RED 骨架）
#
# 用例清单来源：tests/skill-clause-map.md（Task 1 产物）。
# 每个测试方法的 docstring 第一行标注对应 ut-* 测试 ID 与条款编号。
# 加载方式与签名由 Plan 全局约束冻结，Task 4-9 必须逐字实现：
#   rc.merge_markdown / rc.merge_yaml / rc.l0_block / rc.precheck_openspec_structure
#   rc.backup_file / rc.atomic_write / rc.sha256_file / rc.classify_l1
#   rc.detect_project / rc.locate_templates  （Task 5 实现）

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import re
from pathlib import Path

import yaml

from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "rule-config.py"
spec = importlib.util.spec_from_file_location("rule_config", SCRIPT_PATH)
rc = importlib.util.module_from_spec(spec); spec.loader.exec_module(rc)

TPL = (Path(__file__).resolve().parents[1] / "references" / "openspec" / "config.yaml").read_text()
L0_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules" / "agent-routing-kernel.md").read_text()
L0_V1_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules" / "l0-history" / "agent-routing-kernel-v1.md").read_text()
L1_V1 = (Path(__file__).resolve().parents[1] / "references" / "rules" / "openspec-superpowers-workflow.md").read_text()

# L0 受管区块标记（CURRENT_* 为当前版本 v7；v6/v5/v4/v3/v2/v1 为受支持旧版本，v0 为合成样本）
V1_START = "<!-- cadence-managed:openspec-superpowers-routing:v1:start -->"
V1_END = "<!-- cadence-managed:openspec-superpowers-routing:v1:end -->"
V2_START = "<!-- cadence-managed:openspec-superpowers-routing:v2:start -->"
V2_END = "<!-- cadence-managed:openspec-superpowers-routing:v2:end -->"
V0_START = "<!-- cadence-managed:openspec-superpowers-routing:v0:start -->"
V0_END = "<!-- cadence-managed:openspec-superpowers-routing:v0:end -->"

# L1 版本标记（单行，位于文件首行）
V1_L1_MARKER = "<!-- cadence-framework-rule:openspec-superpowers-workflow:v1 -->"
V0_L1_MARKER = "<!-- cadence-framework-rule:openspec-superpowers-workflow:v0 -->"
V0_L1_TEXT = V0_L1_MARKER + "\n# 旧版协作规则\n旧版正文\n"


class TestArtifactPathOverrides(unittest.TestCase):
    def test_three_sources_verbatim_consistent(self):
        """ut-override-3src：内核/document-storage/脚本常量三源映射表逐字一致。"""
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        kernel = (refs / "agent-routing-kernel.md").read_text()
        doc_storage = (refs / "document-storage.md").read_text()
        table = rc.ARTIFACT_PATH_OVERRIDE_TABLE
        self.assertIn(table, kernel)
        self.assertIn(table, doc_storage)
        self.assertIn("docs/superpowers/specs/", table)
        self.assertIn("cadence/designs/", table)
        self.assertIn("docs/superpowers/plans/", table)
        self.assertIn("cadence/plans/", table)
        self.assertIn("优先级高于任何 Skill 正文", kernel)

    def test_openspec_path_preserved_in_kernel(self):
        """ut-override-no-skill-rewrite：覆盖声明不改写 Skill 路径（openspec 保留）。"""
        kernel = (Path(__file__).resolve().parents[1] / "references" / "rules"
                  / "agent-routing-kernel.md").read_text()
        self.assertIn("openspec/", kernel)
        self.assertIn("优先级高于任何 Skill 正文", kernel)


class TestCanonicalRules(unittest.TestCase):
    def test_base_rendered_from_canonical_rules(self):
        """验证关键规则条目存在，且渲染结果无 serena 残留。"""
        for entry in ("CLAUDE.md", "AGENTS.md"):
            rendered = rc.render_base_entry(entry, "non-coding", set())
            self.assertIn("### 1. 语言规则", rendered)
            self.assertIn("### 7. 代码阅读规则", rendered)
            self.assertNotIn("serena", rendered.lower())

    def test_rule6_identity_marker(self):
        """ut-rule6-marker：规则 6 以 cadence/project-rules/ 为身份 marker。"""
        markers = dict()
        for m, title, _c, _a in rc.CANONICAL_RULES:
            markers[title] = m
        self.assertIn("cadence/project-rules/", markers["项目个性化规则"])

    def test_playwright_conditional(self):
        """ut-canonical-playwright：playwright.md 存在时清单含第 8 条。"""
        with_pw = rc._canonical_rules_for({"playwright.md"})
        without = rc._canonical_rules_for(set())
        self.assertEqual(len(with_pw), len(without) + 1)
        self.assertIn("playwright.md", with_pw[-1][0])

    def test_retired_list_seed(self):
        """ut-retired-seed：退役清单初始含 serena-usage.md。"""
        self.assertEqual(rc.RETIRED_RULE_FILES, ["serena-usage.md"])

    def test_mcp_servers_authoritative_image_route_wording(self):
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        text = (refs / "mcp-servers.md").read_text(encoding="utf-8")
        self.assertIn("图片识别路由与 MCP 可用性状态", text)
        self.assertNotIn("项目必须先执行", text)

    def test_mcp_configuration_delegates_canonical_route_and_cache(self):
        skill = Path(__file__).resolve().parents[2] / "mcp-configuration" / "SKILL.md"
        text = skill.read_text(encoding="utf-8")
        self.assertFalse(
            "追加到" in text
            and ".claude/rules/mcp-servers.md" in text
            and "文件末尾" in text
        )
        self.assertNotIn("已有段落则跳过", text)
        self.assertIn(
            "`.claude/rules/mcp-servers.md` 的内容唯一由 `rule-config` 权威模板统一生成",
            text,
        )
        self.assertIn("cadence/cache/mcp-availability/", text)


class TestMergeMarkdown(unittest.TestCase):
    """merge_markdown 纯函数兼容测试；适用范围已收窄，不再用于框架受管规则文件。"""

    def test_appends_project_only_sections_in_order(self):
        """ut-merge_markdown-keep-project-sections / NC-02"""
        tpl = "# T\n\n## A\ntpl-a\n\n## B\ntpl-b\n"
        old = "# T\n\n## A\nold-a\n\n## C\nold-c\n"
        out = rc.merge_markdown(tpl, old)
        self.assertIn("tpl-a", out); self.assertIn("## C", out)
        self.assertLess(out.index("## B"), out.index("## C"))
    def test_same_name_section_gets_project_supplement(self):
        """ut-merge_markdown-same-section-append / NC-03"""
        tpl = "## 1. 规则\ntpl-line\n"
        old = "## 1. 规则\ntpl-line\nold-line\n"
        out = rc.merge_markdown(tpl, old)
        self.assertEqual(out.count("tpl-line"), 1)  # 去重
        self.assertIn("项目补充", out); self.assertIn("old-line", out)
    def test_numbering_stripped_for_identity(self):
        """ut-merge_markdown-section-identity / NB-01（去除开头编号后判同名）"""
        self.assertIn("old", rc.merge_markdown("## 规则\nx\n", "## 3. 规则\nx\nold\n"))
    def test_unparseable_returns_none(self):
        """ut-merge_markdown-unparseable-fallback / NC-08（函数级终止信号，备份与标准结构回退由调用方执行）"""
        self.assertIsNone(rc.merge_markdown("# T\nx\n", "\x00\x01binary"))

    def test_target_missing_returns_template(self):
        """ut-merge_markdown-target-missing / NC-01"""
        tpl = "# T\n\n## A\ntpl-a\n"
        self.assertEqual(rc.merge_markdown(tpl, None), tpl)

    def test_duplicate_content_kept_once(self):
        """ut-merge_markdown-dedupe / NC-07"""
        out = rc.merge_markdown("## A\nsame-line\n", "## A\nsame-line\n")
        self.assertEqual(out.count("same-line"), 1)

    def test_different_heading_level_not_same_section(self):
        """ut-merge_markdown-section-identity / NB-01（级别不同不判同名，项目章节原样保留）"""
        out = rc.merge_markdown("## 规则\ntpl\n", "### 规则\nold\n")
        self.assertIn("### 规则", out)
        self.assertIn("old", out)

    def test_mandatory_conflict_template_wins_user_config_preserved(self):
        """ut-merge_markdown-mandatory-override / NC-04"""
        tpl = "## 强制规则\n- 必须使用中文回答 → 详见 `.claude/rules/language.md`\n"
        old = "## 强制规则\n- 旧摘要\n\n## 项目技术栈\n- Python\n"
        out = rc.merge_markdown(tpl, old)
        self.assertIn("必须使用中文回答", out)
        self.assertIn("## 项目技术栈", out)
        self.assertIn("- Python", out)
        self.assertLess(out.index("必须使用中文回答"), out.index("## 项目技术栈"))

    def test_project_only_duplicate_lines_deduped_in_supplement(self):
        """ut-merge_markdown-project-supplement-dedup / NC-07（项目补充部分对项目侧独有行也去重）"""
        # 项目侧同名章节内同一独有行出现两次 → 合并结果只保留一次。
        tpl = "## A\ntpl-line\n"
        old = "## A\ntpl-line\n项目独有X\n项目独有X\n"
        out = rc.merge_markdown(tpl, old)
        self.assertEqual(out.count("项目独有X"), 1)
        self.assertIn("项目补充", out)

    def test_project_multiple_same_name_sections_merged(self):
        """ut-merge_markdown-project-multiple-same-name / NC-02+NC-07（项目侧多个同名章节内容都保留，去重）"""
        # 项目侧两个同名 ## 备注 章节 → 两段内容都保留（去重），不整个丢失。
        tpl = "# T\n\n## 主\n主文\n"
        old = "# T\n\n## 备注\n备注一\n\n## 备注\n备注二\n"
        out = rc.merge_markdown(tpl, old)
        # 两个备注行都保留
        self.assertIn("备注一", out)
        self.assertIn("备注二", out)
        # 只有一个 ## 备注 章节标题（项目独有同名章节合并为一个）
        self.assertEqual(out.count("## 备注"), 1)

    def test_project_multiple_same_name_sections_dedup_overlapping(self):
        """ut-merge_markdown-project-multiple-same-name-dedup / NC-07（多同名章节重叠行去重）"""
        # 项目侧两个同名章节含重叠行 → 重叠行只保留一次。
        tpl = "# T\n\n## 主\n主文\n"
        old = "# T\n\n## 备注\n共享行\n备注一\n\n## 备注\n共享行\n备注二\n"
        out = rc.merge_markdown(tpl, old)
        self.assertEqual(out.count("共享行"), 1)
        self.assertIn("备注一", out)
        self.assertIn("备注二", out)

    def test_no_headings_returns_none(self):
        """ut-merge_markdown-no-headings-fallback / NC-08 + 终审 I-1
        （existing 无任何 ATX 标题但有实质内容 → None，走 NC-08 fallback，不静默丢弃原文）"""
        tpl = "# T\n\n## A\ntpl-a\n"
        self.assertIsNone(rc.merge_markdown(tpl, "无标题用户内容"))
        # 多行无标题内容同样返回 None
        self.assertIsNone(rc.merge_markdown(tpl, "第一行\n第二行\n"))

    def test_substantial_preamble_returns_none(self):
        """ut-merge_markdown-preamble-fallback / NC-08 + 终审 I-1
        （首个标题前有实质前言 → None；parse_sections 会舍弃前言，合并将丢失原文）"""
        tpl = "# T\n\n## A\ntpl-a\n"
        old = "重要前言说明\n\n## A\nold-a\n"
        self.assertIsNone(rc.merge_markdown(tpl, old))

    def test_blank_preamble_still_merges(self):
        """ut-merge_markdown-blank-preamble-ok / 终审 I-1 边界
        （首个标题前仅空白行 → 正常章节合并，不误伤）"""
        tpl = "# T\n\n## A\ntpl-a\n"
        old = "\n\n## A\nold-a\n"
        out = rc.merge_markdown(tpl, old)
        self.assertIsNotNone(out)
        self.assertIn("old-a", out)

    def test_empty_existing_still_returns_template_merge(self):
        """ut-merge_markdown-empty-existing-ok / 终审 I-1 边界
        （existing 为空/纯空白 → 无内容可丢，返回模板合并结果而非 None）"""
        tpl = "# T\n\n## A\ntpl-a\n"
        # render_sections 不保留末尾换行 → 期望为 rstrip 后的模板
        self.assertEqual(rc.merge_markdown(tpl, ""), tpl.rstrip("\n"))
        self.assertEqual(rc.merge_markdown(tpl, "\n\n"), tpl.rstrip("\n"))

    def test_rerun_is_idempotent(self):
        """ut-merge_markdown-rerun-idempotent / NC-03（重跑幂等：merge(t, merge(t, x)) == merge(t, x)）"""
        tpl = "## 规则A\n\n模板行1\n模板行2\n\n## 规则B\n\n模板行3\n"
        old = "## 规则A\n\n模板行1\n模板行2\n\n项目独有行X\n\n## 规则B\n\n模板行3\n\n项目独有行Y\n"
        run1 = rc.merge_markdown(tpl, old)
        run2 = rc.merge_markdown(tpl, run1)
        run3 = rc.merge_markdown(tpl, run2)
        self.assertEqual(run1, run2)
        self.assertEqual(run2, run3)
        # 每个含项目补充的同名章节恰好一个标记行
        self.assertEqual(run2.count("**项目补充**"), 2)

    def test_polluted_file_self_heals(self):
        """ut-merge_markdown-polluted-self-heal / NC-03（历史重复标记污染 → 合并自愈为单标记且内容不丢）"""
        tpl = "## 规则A\n\n模板行1\n"
        polluted = "## 规则A\n\n模板行1\n\n\n**项目补充**\n**项目补充**\n项目独有行X\n"
        out = rc.merge_markdown(tpl, polluted)
        self.assertEqual(out.count("**项目补充**"), 1)
        self.assertIn("项目独有行X", out)
        self.assertEqual(out, rc.merge_markdown(tpl, out))


class TestL0Block(unittest.TestCase):
    def test_skip_when_v2_block_matches_source(self):
        """ut-l0_block-read-source / L0-P1 + L0-P6（v2 标记对且区块与规范源逐字一致）"""
        text = "# CLAUDE.md\n\n文件说明\n\n" + L0_SOURCE + "\n## 强制规则\n- x\n"
        self.assertEqual(rc.l0_block(text, L0_SOURCE), "skip")

    def test_drift_when_v2_markers_but_content_differs(self):
        """ut-l0_block-drift / L0-P7（v2 标记对但区块内容不同）"""
        text = V2_START + "\n本地修改内容\n" + V2_END + "\n"
        self.assertEqual(rc.l0_block(text, L0_SOURCE), "drift")

    def test_insert_when_no_markers(self):
        """ut-l0_block-insert / L0-05（两个标记都不存在）"""
        self.assertEqual(rc.l0_block("# 入口\n无标记内容\n", L0_SOURCE), "insert")

    def test_insert_position_two_branches(self):
        """ut-l0_block-insert-position / L0-P8（有/无 `## 强制规则` 均判 insert；无章节时插在 H1 简介之后）"""
        with_rules = "# 入口\n文件说明\n\n## 强制规则\n- x\n"
        without_rules = "# 入口\n文件说明\n"
        self.assertEqual(rc.l0_block(with_rules, L0_SOURCE), "insert")
        self.assertEqual(rc.l0_block(without_rules, L0_SOURCE), "insert")
        out = rc._insert_l0_block(without_rules, L0_SOURCE)
        self.assertEqual(out, "# 入口\n文件说明\n\n" + L0_SOURCE)

    def test_upgrade_when_v0_old_version_markers(self):
        """ut-l0_block-upgrade / L0-P9（v0 无真实规范源，成对标记维持 upgrade）。"""
        text = V0_START + "\n旧版区块内容\n" + V0_END + "\n"
        self.assertEqual(rc.l0_block(text, L0_SOURCE), "upgrade")

    def test_broken_when_single_side_marker(self):
        """ut-l0_block-broken / L0-P10（当前版本单侧标记）"""
        self.assertEqual(rc.l0_block(V2_START + "\n内容\n", L0_SOURCE), "broken")
        self.assertEqual(rc.l0_block("内容\n" + V2_END + "\n", L0_SOURCE), "broken")

    def test_broken_when_markers_out_of_order(self):
        """ut-l0_block-broken / L0-P10（当前版本标记顺序错误）"""
        text = V2_END + "\n内容\n" + V2_START + "\n"
        self.assertEqual(rc.l0_block(text, L0_SOURCE), "broken")

    def test_skip_requires_verbatim_match_no_strip(self):
        """ut-l0_block-verbatim / L0-P6（逐字比对：首尾空白差异即 drift，不 strip）"""
        # 区块内容与 source 逐字一致 → skip
        text = "# CLAUDE.md\n\n" + L0_SOURCE + "\n## 强制规则\n- x\n"
        self.assertEqual(rc.l0_block(text, L0_SOURCE), "skip")
        # 区块首部多一个空格（被 strip 吞掉的差异）→ 必须判 drift，不能误判 skip
        source_with_leading_space = CURRENT_START + " " + L0_SOURCE[len(CURRENT_START):]
        text_drift = "# CLAUDE.md\n\n" + source_with_leading_space + "\n## 强制规则\n- x\n"
        self.assertEqual(rc.l0_block(text_drift, L0_SOURCE), "drift")


class TestL0V2Migration(unittest.TestCase):
    def test_v1_history_source_loaded(self):
        """ut-l0-v2-history-source：脚本加载冻结 v1 内核全文用于升级前比对。"""
        self.assertEqual(rc.L0_OLD_SOURCES["v1"], L0_V1_SOURCE)

    def test_v1_pair_is_upgrade(self):
        """ut-l0-v2-upgrade：完整 v1 规范块对 v2 源判 upgrade（非 drift）。"""
        self.assertEqual(rc.l0_block(L0_V1_SOURCE, L0_SOURCE), "upgrade")

    def test_v1_pair_with_drift_is_drift(self):
        """ut-l0-v2-v1-drift：v1 成对但正文漂移必须判 drift。"""
        v1_drift = V1_START + "\n旧路由内容\n" + V1_END + "\n"
        self.assertEqual(rc.l0_block(v1_drift, L0_SOURCE), "drift")

    def test_upgrade_yields_single_v2_block(self):
        """ut-l0-v2-single：升级后恰好一个当前版本区块且区块外保留。"""
        v1_text = "# 头\n\n" + V1_START + "\n旧路由\n" + V1_END + "\n\n## 用户章节\nx\n"
        out, warns = rc._normalize_l0_to_single_block(v1_text, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        self.assertIn("## 用户章节", out)
        block = out[out.index(CURRENT_START):out.index(CURRENT_END) + len(CURRENT_END)]
        self.assertNotIn("旧路由", block)
        self.assertIn("旧路由", out)
        self.assertTrue(any(w["code"] == "L0_USER_LINES_RELOCATED" for w in warns))

    def test_broken_nested_begin_preserves_user_section(self):
        """ut-l0-v2-nested-broken：孤儿 begin 不得跨块吞掉用户章节。"""
        broken = (
            CURRENT_START + "\nbroken\n\n## 用户章节\nx\n\n"
            + CURRENT_START + "\nfull\n" + CURRENT_END
        )
        out, _ = rc._normalize_l0_to_single_block(broken, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        self.assertIn("## 用户章节", out)
        self.assertIn("x", out)
        block = out[out.index(CURRENT_START):out.index(CURRENT_END) + len(CURRENT_END)]
        self.assertNotIn("full", block)

    def test_upgrade_orphan_between_v1_pairs_preserves_user_section(self):
        """ut-l0-v2-upgrade-orphan：旧版孤儿 begin 不得跨块吞掉用户章节。"""
        upgrade = (
            L0_V1_SOURCE + "\n\n" + V1_START
            + "\n## 用户章节\nx\n\n" + L0_V1_SOURCE
        )
        self.assertEqual(rc.l0_block(upgrade, L0_SOURCE), "upgrade")
        out, _ = rc._normalize_l0_to_single_block(upgrade, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        self.assertIn("## 用户章节", out)
        self.assertIn("x", out)

    def test_overlapping_orphan_end_preserves_all_user_content(self):
        """ut-l0-v2-overlap：完整旧块内的异版孤儿 end 不得使重叠删除吞文本。"""
        overlap = "A\n" + V1_START + "\nX\n" + V2_END + "\nY\n" + V1_END + "\nB\n"
        out, _ = rc._normalize_l0_to_single_block(overlap, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        for user_text in ("A", "X", "Y", "B"):
            self.assertIn(user_text, out)

    def test_orphan_current_marker_emits_l0_dedup(self):
        """ut-l0-v2-orphan-dedup：成对块加单侧当前标记会记录 L0_DEDUP。"""
        current_with_orphan = L0_SOURCE + "\n\n" + CURRENT_START + "\n残留用户内容\n"
        out, warns = rc._normalize_l0_to_single_block(current_with_orphan, L0_SOURCE)
        warning = next(w for w in warns if w["code"] == "L0_DEDUP")
        self.assertEqual(warning["detail"]["orphan_markers"], 1)
        self.assertIn("残留用户内容", out)

    def test_mixed_markers_not_broken_residue(self):
        """ut-l0-v2-mixed：旧版成对+当前单侧残留 → 归并为一个规范区块。"""
        mixed = V1_START + "\n旧\n" + V1_END + "\n\n" + CURRENT_START + "\n残留单侧\n"
        out, _ = rc._normalize_l0_to_single_block(mixed, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)

    def test_current_pair_with_old_residue_is_not_skip(self):
        """ut-l0-v2-current-old-residue：当前规范块外旧标记残留必须进入归并路径。"""
        current_with_old_residue = L0_SOURCE + "\n" + V1_START + "\n旧残留\n"
        self.assertEqual(rc.l0_block(current_with_old_residue, L0_SOURCE), "broken")

    def test_duplicate_current_blocks_deduped(self):
        """ut-l0-v2-dedup：重复当前版本区块保留首个 + L0_DEDUP warning。"""
        first = CURRENT_START + "\n首个当前块\n" + CURRENT_END
        second = CURRENT_START + "\n重复当前块\n" + CURRENT_END
        dup = first + "\n\n## 中间\n\n" + second
        out, warns = rc._normalize_l0_to_single_block(dup, L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        self.assertTrue(any(w["code"] == "L0_DEDUP" for w in warns))
        self.assertIn("首个当前块", out)
        block = out[out.index(CURRENT_START):out.index(CURRENT_END) + len(CURRENT_END)]
        self.assertNotIn("重复当前块", block)
        self.assertIn("重复当前块", out)
        self.assertIn("## 中间", out)

    def test_duplicate_current_blocks_classified_for_normalization(self):
        """ut-l0-v2-dedup-state：重复 v2 成对块走确定性 dedup，不可误判 skip/drift。"""
        dup = L0_SOURCE + "\n\n" + L0_SOURCE
        self.assertEqual(rc.l0_block(dup, L0_SOURCE), "dedup")

    def test_v2_skip_idempotent(self):
        """ut-l0-v2-skip：v2 与源一致判 skip。"""
        self.assertEqual(rc.l0_block(L0_SOURCE, L0_SOURCE), "skip")


L0_V2_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "l0-history" / "agent-routing-kernel-v2.md").read_text()
V3_START = "<!-- cadence-managed:openspec-superpowers-routing:v3:start -->"
V3_END = "<!-- cadence-managed:openspec-superpowers-routing:v3:end -->"
L0_V3_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "l0-history" / "agent-routing-kernel-v3.md").read_text()
V4_START = "<!-- cadence-managed:openspec-superpowers-routing:v4:start -->"
V4_END = "<!-- cadence-managed:openspec-superpowers-routing:v4:end -->"
V5_START = "<!-- cadence-managed:openspec-superpowers-routing:v5:start -->"
V5_END = "<!-- cadence-managed:openspec-superpowers-routing:v5:end -->"
L0_V5_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "l0-history" / "agent-routing-kernel-v5.md").read_text()
L0_V4_SOURCE = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "l0-history" / "agent-routing-kernel-v4.md").read_text()
CURRENT_START = "<!-- cadence-managed:openspec-superpowers-routing:v7:start -->"
CURRENT_END = "<!-- cadence-managed:openspec-superpowers-routing:v7:end -->"


class TestL0V3Migration(unittest.TestCase):
    def test_v2_history_source_loaded(self):
        """ut-l0-v3-history-source：脚本加载冻结 v2 内核全文用于升级前比对。"""
        self.assertEqual(rc.L0_OLD_SOURCES["v2"], L0_V2_SOURCE)

    def test_verbatim_v2_pair_is_upgrade(self):
        """ut-l0-v3-upgrade：完整 v2 规范块对 v3 源判 upgrade（非 drift）。"""
        self.assertEqual(rc.l0_block(L0_V2_SOURCE, L0_SOURCE), "upgrade")

    def test_drifted_v2_pair_is_drift_and_upgrades_to_v3(self):
        """ut-l0-v3-v2-drift：v2 成对含手加 KB 门禁行判 drift，归一化后为唯一 v3 块。"""
        kb_line = "`knowledge-base-context` 前置门禁：项目手加行示例。\n"
        drifted = L0_V2_SOURCE.replace("<!-- cadence-managed:openspec-superpowers-routing:v2:end -->",
                                       kb_line + "<!-- cadence-managed:openspec-superpowers-routing:v2:end -->")
        self.assertNotEqual(drifted, L0_V2_SOURCE)
        self.assertEqual(rc.l0_block(drifted, L0_SOURCE), "drift")
        out, _ = rc._normalize_l0_to_single_block("# 头\n\n" + drifted + "\n\n## 用户\nx\n", L0_SOURCE)
        self.assertEqual(out.count(CURRENT_START), 1)
        self.assertEqual(out.count(CURRENT_END), 1)
        self.assertIn("## 用户", out)
        self.assertNotIn("v2:start", out)

    def test_kernel_v3_required_content(self):
        """ut-kernel-v3-content：铁律/联合双审门禁/KB 门禁/客户端短说明/阶段切换齐备。"""
        for needle in (
            "同版联合双审", "失败测试", "新鲜",
            "knowledge-base-context", "manifest.yaml",
            "Claude/Kimi", "重新路由", "优先级高于任何 Skill 正文",
        ):
            self.assertIn(needle, L0_SOURCE)


class TestL0V4Migration(unittest.TestCase):
    def test_v3_history_source_loaded(self):
        """ut-l0-v4-history-source：脚本加载冻结 v3 内核全文用于升级前比对。"""
        self.assertEqual(rc.L0_OLD_SOURCES["v3"], L0_V3_SOURCE)

    def test_v4_history_source_loaded(self):
        """ut-l0-v5-history-v4：脚本加载冻结 v4 内核全文（v5 升级前比对）。"""
        self.assertEqual(rc.L0_OLD_SOURCES["v4"], L0_V4_SOURCE)

    def test_v5_history_source_loaded(self):
        """ut-l0-v6-history-v5：脚本加载冻结 v5 内核全文（v6 升级前比对）。"""
        self.assertEqual(rc.L0_OLD_SOURCES["v5"], L0_V5_SOURCE)

    def test_current_version_is_v7(self):
        """ut-l0-v7-current：当前版本升为 v7，v6/v5 进入可升级旧版本清单。"""
        self.assertEqual(rc.L0_CURRENT_VERSION, "v7")
        self.assertEqual(rc.L0_OLD_VERSIONS, ["v6", "v5", "v4", "v3", "v2", "v1", "v0"])

    def test_verbatim_v4_pair_is_upgrade(self):
        """ut-l0-v7-upgrade-v4：完整 v4 规范块对 v7 源判 upgrade（非 drift），两模式同动作。"""
        self.assertEqual(rc.l0_block(L0_V4_SOURCE, L0_SOURCE), "upgrade")

    def test_verbatim_v5_pair_is_upgrade(self):
        """ut-l0-v7-upgrade-v5：完整 v5 规范块对 v7 源判 upgrade（非 drift），两模式同动作。"""
        self.assertEqual(rc.l0_block(L0_V5_SOURCE, L0_SOURCE), "upgrade")

    def test_verbatim_v3_pair_is_upgrade(self):
        """ut-l0-v4-upgrade：完整 v3 规范块对 v4 源判 upgrade（非 drift），两模式同动作。"""
        self.assertEqual(rc.l0_block(L0_V3_SOURCE, L0_SOURCE), "upgrade")

    def test_kernel_is_current_with_visible_version_line(self):
        """ut-l0-v7-visible-line：内核标记为 v7，标记后首行为可见文本版本行。

        Claude Code 注入上下文时剥离 HTML 注释（2026-09-02 实验），版本必须
        以可见文本存在，回执才能自报版本。
        """
        kernel = L0_SOURCE
        self.assertTrue(kernel.startswith(CURRENT_START))
        self.assertTrue(kernel.rstrip("\n").endswith(CURRENT_END))
        lines = kernel.splitlines()
        self.assertEqual(lines[1], "Cadence L0 路由内核 v7")
        self.assertIn("Codex/pi/omp", kernel)  # v5：omp 客户端语义（skill:// 全文读取）
        self.assertNotIn("v3:start", kernel)
        self.assertNotIn("v3:end", kernel)
        self.assertNotIn("v5:start", kernel)
        self.assertNotIn("v5:end", kernel)
        self.assertLessEqual(len(kernel.encode("utf-8")), 2750)

    def test_kernel_is_v7_and_slim(self):
        """ut-kernel-v7：内核标记为 v7 且体量 ≤2750 字节（联合双审门禁行更新，预算不变）。"""
        kernel = L0_SOURCE
        self.assertTrue(kernel.startswith(CURRENT_START))
        self.assertLessEqual(len(kernel.encode("utf-8")), 2750)
        self.assertIn("产物自动提交", kernel)
        for banned in ("保持静默", "引导句", "事件之间", "重试"):
            self.assertNotIn(banned, kernel)


class TestL0InsertPosition(unittest.TestCase):
    def test_insert_after_intro_when_no_section(self):
        """ut-l0-pos：无 ## 强制规则 时 L0 位于 H1+简介之后、用户内容之前。"""
        text = "# KB\n\n项目简介段落。\n\n## NOTES\n\n- 用户内容\n"
        out = rc._insert_l0_block(text, L0_SOURCE)
        idx_l0 = out.index("<!-- cadence-managed")
        idx_notes = out.index("## NOTES")
        idx_intro = out.index("项目简介段落。")
        self.assertLess(idx_intro, idx_l0)
        self.assertLess(idx_l0, idx_notes)  # 不再追加到文件末尾

    def test_insert_at_start_without_h1(self):
        """无 H1 时防御性地将 L0 插入文首。"""
        out = rc._insert_l0_block("用户内容\n", L0_SOURCE)
        self.assertTrue(out.startswith(L0_SOURCE))

    def test_global_order_end_to_end(self):
        """ut-global-order：H1/说明 → L0 → 强制规则 → 用户内容。"""
        import tempfile, subprocess
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "AGENTS.md").write_text("# KB\n\n简介。\n\n## NOTES\n\n- 用户内容\n")
            subprocess.run(["python3", str(SCRIPT_PATH), "apply", "--project-root", str(root),
                            "--report", str(Path(td).parent / "r.json"), "--no-interrupt"], check=True)
            out = (root / "AGENTS.md").read_text()
            i1, i2, i3 = out.index("<!-- cadence-managed"), out.index("## 强制规则"), out.index("## NOTES")
            self.assertLess(i1, i2)
            self.assertLess(i2, i3)


class TestMergeYaml(unittest.TestCase):
    def test_appends_template_rules_dedup_preserving_order(self):
        """ut-merge_yaml-rules-append / OS-N7"""
        existing = "schema: spec-driven\ncontext: |\n  line1\nrules:\n  proposal:\n    - keep-me\n"
        merged, conflicts = rc.merge_yaml(TPL, existing)
        doc = yaml.safe_load(merged)
        self.assertEqual(doc["rules"]["proposal"][0], "keep-me")
        self.assertIn("记录 Why、范围、非目标和受影响 capability；不要写精确文件级实施步骤。", doc["rules"]["proposal"])
    def test_rules_apply_reported_as_conflict(self):
        """ut-merge_yaml-rules-apply-conflict / NC-05 + OS-N8（函数级只报告冲突，备份与移除由调用方执行）"""
        _, conflicts = rc.merge_yaml(TPL, "rules:\n  apply:\n    - x\n")
        self.assertEqual(conflicts[0]["kind"], "rules.apply")

    def test_preserve_existing_schema_context_and_extra_rules(self):
        """ut-merge_yaml-preserve-existing / NC-05"""
        existing = "schema: custom-schema\ncontext: |\n  项目上下文行\nrules:\n  proposal:\n    - 项目额外规则\n"
        merged, _ = rc.merge_yaml(TPL, existing)
        doc = yaml.safe_load(merged)
        self.assertEqual(doc["schema"], "custom-schema")
        self.assertIn("项目上下文行", doc["context"])
        self.assertIn("项目额外规则", doc["rules"]["proposal"])

    def test_unparseable_returns_abort_signal(self):
        """ut-merge_yaml-unparseable-abort / NC-06（函数级终止信号；目标文件 sha256 不变与备份由调用方保证）"""
        merged, _ = rc.merge_yaml(TPL, "rules: [unclosed\n")
        self.assertIsNone(merged)

    def test_schema_written_when_missing(self):
        """ut-merge_yaml-schema-default / OS-N5（缺失时写入 spec-driven）"""
        merged, _ = rc.merge_yaml(TPL, "context: |\n  x\n")
        self.assertEqual(yaml.safe_load(merged)["schema"], "spec-driven")

    def test_context_append_dedup_preserving_order(self):
        """ut-merge_yaml-context-append / OS-N6（按完整行去重，保留原顺序与项目上下文）"""
        first_tpl_line = "OpenSpec 是契约层：proposal 记录 Why、范围和非目标，design 记录架构边界与权衡，specs 记录 MUST/SHALL 验收场景，tasks 只记录高层工作包。"
        existing = "context: |\n  项目上下文行\n  " + first_tpl_line + "\n"
        merged, _ = rc.merge_yaml(TPL, existing)
        doc = yaml.safe_load(merged)
        self.assertEqual(doc["context"].count(first_tpl_line), 1)
        self.assertLess(doc["context"].index("项目上下文行"), doc["context"].index(first_tpl_line))

    def test_all_four_artifact_groups_present(self):
        """ut-merge_yaml-rules-append / OS-N7（四个 artifact 分组均补齐模板规则）"""
        merged, _ = rc.merge_yaml(TPL, "schema: spec-driven\n")
        doc = yaml.safe_load(merged)
        for group in ("proposal", "design", "specs", "tasks"):
            self.assertIn(group, doc["rules"])
            self.assertTrue(doc["rules"][group])

    def test_rules_append_dedup_and_extra_preserved(self):
        """ut-merge_yaml-rules-append / OS-N7（数组按完整字符串去重，顺序稳定）"""
        existing = "rules:\n  proposal:\n    - 记录 Why、范围、非目标和受影响 capability；不要写精确文件级实施步骤。\n    - 项目额外规则\n"
        merged, _ = rc.merge_yaml(TPL, existing)
        doc = yaml.safe_load(merged)
        self.assertEqual(doc["rules"]["proposal"].count("记录 Why、范围、非目标和受影响 capability；不要写精确文件级实施步骤。"), 1)
        self.assertEqual(doc["rules"]["proposal"][0], "记录 Why、范围、非目标和受影响 capability；不要写精确文件级实施步骤。")
        self.assertEqual(doc["rules"]["proposal"][1], "项目额外规则")

    def test_missing_pyyaml_exits_77(self):
        """ut-merge_yaml-missing-dependency / XC-06（PyYAML 缺失时退出码恰为 77 且 stderr 说明）"""
        code = (
            "import sys; sys.modules['yaml'] = None; "
            "import runpy; runpy.run_path(sys.argv[1], run_name='__main__')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code, str(SCRIPT_PATH)],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 77)
        self.assertIn("yaml", (proc.stderr + proc.stdout).lower())


class TestPrecheckOpenspecStructure(unittest.TestCase):
    def test_type_conflict_listed(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2"""
        self.assertIn("rules.proposal", rc.precheck_openspec_structure({"rules": {"proposal": "not-a-list"}}))

    def test_valid_full_document_passes(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2（合法文档零冲突；自定义键原样保留）"""
        doc = {
            "schema": "spec-driven",
            "context": "ctx",
            "rules": {"proposal": ["a"], "design": ["b"], "specs": ["c"], "tasks": ["d"]},
            "custom-key": {"anything": [1, 2]},
        }
        self.assertEqual(rc.precheck_openspec_structure(doc), [])

    def test_empty_document_passes(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2（全部字段缺失均合法）"""
        self.assertEqual(rc.precheck_openspec_structure({}), [])

    def test_schema_scalar_passes(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2（schema 可保留标量）"""
        self.assertEqual(rc.precheck_openspec_structure({"schema": 1}), [])

    def test_root_must_be_mapping(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2（根非映射必报冲突）"""
        self.assertTrue(rc.precheck_openspec_structure(["not-a-mapping"]))

    def test_schema_must_be_scalar(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2"""
        self.assertIn("schema", rc.precheck_openspec_structure({"schema": ["x"]}))

    def test_context_must_be_string(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2"""
        self.assertIn("context", rc.precheck_openspec_structure({"context": {"k": 1}}))

    def test_rules_must_be_mapping(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2"""
        self.assertIn("rules", rc.precheck_openspec_structure({"rules": "x"}))

    def test_artifact_items_must_be_strings(self):
        """ut-precheck_openspec_structure-type-matrix / OS-N2（四个 artifact 必须为字符串数组）"""
        self.assertIn("rules.design", rc.precheck_openspec_structure({"rules": {"design": [1]}}))


class TestBackupFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()

    def test_backup_naming_and_original_kept(self):
        """ut-backup_file-naming / NB-02（归档路径含时间戳；原文件仍在且 sha256 不变）"""
        p = self.root / "rule.md"
        p.write_text("content\n")
        before = rc.sha256_file(p)
        backup = rc.backup_file(p, self.root)
        self.assertRegex(
            str(backup.relative_to(self.root)),
            r"^cadence/legacy/\d{14}/rule\.md$",
        )
        self.assertTrue(p.exists())
        self.assertEqual(rc.sha256_file(p), before)
        self.assertEqual(Path(backup).read_text(), "content\n")

    def test_backup_openspec_naming(self):
        """ut-backup_file-openspec-naming / OS-B1（归档保留 openspec/config.yaml 相对路径）"""
        d = self.root / "openspec"
        d.mkdir()
        p = d / "config.yaml"
        p.write_text("schema: spec-driven\n")
        backup = rc.backup_file(p, self.root)
        self.assertRegex(
            str(backup.relative_to(self.root)),
            r"^cadence/legacy/\d{14}/openspec/config\.yaml$",
        )

    def test_backup_l1_naming(self):
        """ut-backup_file-l1-naming / L1-B1（归档保留 .claude/rules 相对路径）"""
        d = self.root / ".claude" / "rules"
        d.mkdir(parents=True)
        p = d / "openspec-superpowers-workflow.md"
        p.write_text(L1_V1)
        backup = rc.backup_file(p, self.root)
        self.assertRegex(
            str(backup.relative_to(self.root)),
            r"^cadence/legacy/\d{14}/\.claude/rules/openspec-superpowers-workflow\.md$",
        )

    def test_backup_copies_to_legacy_with_relative_path(self):
        """ut-backup_file-legacy-copy / B2：复制归档，原位不动，相对路径结构"""
        (self.root / ".claude" / "rules").mkdir(parents=True)
        target = self.root / ".claude" / "rules" / "mcp-servers.md"
        target.write_text("old content", encoding="utf-8")

        backup_path = rc.backup_file(target, self.root)

        self.assertIn("cadence/legacy", str(backup_path))
        self.assertIn(".claude/rules/mcp-servers.md", str(backup_path))
        self.assertEqual(backup_path.read_text(encoding="utf-8"), "old content")
        self.assertEqual(target.read_text(encoding="utf-8"), "old content")  # 原位不动

    def test_backup_creates_and_repairs_gitignore(self):
        """ut-backup_file-legacy-gitignore / 每次归档前验证/修复 .gitignore"""
        (self.root / ".claude" / "rules").mkdir(parents=True)
        target = self.root / ".claude" / "rules" / "language.md"
        target.write_text("x", encoding="utf-8")
        rc.backup_file(target, self.root)
        gi = self.root / "cadence" / "legacy" / ".gitignore"
        self.assertEqual(gi.read_text(encoding="utf-8"), "*\n!.gitignore\n")
        # 损坏后再次归档自动修复
        gi.write_text("wrong", encoding="utf-8")
        rc.backup_file(target, self.root)
        self.assertEqual(gi.read_text(encoding="utf-8"), "*\n!.gitignore\n")

    def test_backup_gitignore_write_failure_raises_backup_error(self):
        """ut-backup_file-legacy-gitignore-fail / .gitignore 写失败统一包装 BackupError"""
        target = self.root / "rule.md"
        target.write_text("content\n", encoding="utf-8")
        with mock.patch.object(rc, "atomic_write", side_effect=rc.PublishError("write failed")):
            with self.assertRaises(rc.BackupError):
                rc.backup_file(target, self.root)

    def test_backup_same_second_unique_suffix(self):
        """ut-backup_file-unique-suffix / codex 终审 C1
        （同秒同文件重复备份 → 时间戳目录追加 -2/-3，三个恢复点互不覆盖）"""
        p = self.root / "config.yaml"
        p.write_text("v1\n")
        fixed = rc.datetime(2026, 7, 31, 12, 0, 0)
        with mock.patch.object(rc, "datetime") as mdt:
            mdt.now.return_value = fixed
            b1 = rc.backup_file(p, self.root)
            p.write_text("v2\n")
            b2 = rc.backup_file(p, self.root)
            p.write_text("v3\n")
            b3 = rc.backup_file(p, self.root)
        # 三个归档路径两两不同且全部存在（首次恢复点未被覆盖）
        names = [str(b) for b in (b1, b2, b3)]
        self.assertEqual(len(set(names)), 3)
        for b in (b1, b2, b3):
            self.assertTrue(Path(b).exists())
        # 同秒冲突后缀加在时间戳目录，而不是文件名
        self.assertEqual(Path(b1).parent.name, "20260731120000")
        self.assertEqual(Path(b2).parent.name, "20260731120000-2")
        self.assertEqual(Path(b3).parent.name, "20260731120000-3")
        self.assertEqual(Path(b1).name, "config.yaml")
        self.assertEqual(Path(b2).name, "config.yaml")
        self.assertEqual(Path(b3).name, "config.yaml")
        # 内容未被覆盖：每个备份保留各自时点内容
        self.assertEqual(Path(b1).read_text(), "v1\n")
        self.assertEqual(Path(b2).read_text(), "v2\n")
        self.assertEqual(Path(b3).read_text(), "v3\n")


class TestAtomicWrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_publish_content_consistent(self):
        """ut-atomic_write-publish / OS-N11（原子创建，发布后内容一致）"""
        target = Path(self.tmp.name) / "new.yaml"
        rc.atomic_write(target, "schema: spec-driven\n")
        self.assertEqual(target.read_text(), "schema: spec-driven\n")

    def test_replace_existing_atomically(self):
        """ut-atomic_write-replace / XC-07（经原子替换覆盖已有目标）"""
        target = Path(self.tmp.name) / "f.txt"
        target.write_text("old\n")
        rc.atomic_write(target, "new\n")
        self.assertEqual(target.read_text(), "new\n")

    def test_fail_readonly_dir_keeps_original(self):
        """ut-atomic_write-fail / OS-N13（fx-readonly-target：chmod 555 复现发布失败，原文件保持）"""
        d = Path(self.tmp.name) / "readonly"
        d.mkdir()
        target = d / "config.yaml"
        target.write_text("original\n")
        os.chmod(d, 0o555)
        self.addCleanup(os.chmod, d, 0o755)
        with self.assertRaises(OSError):
            rc.atomic_write(target, "new\n")
        self.assertEqual(target.read_text(), "original\n")


class TestSha256File(unittest.TestCase):
    def test_sha256_matches_hashlib(self):
        """ut-sha256_file-basic / XC-07（结果与 hashlib/系统工具一致）"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "f.txt"
            p.write_bytes(b"hello cadence\n")
            self.assertEqual(rc.sha256_file(p), hashlib.sha256(b"hello cadence\n").hexdigest())


class TestClassifyL1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.known = {"v0": V0_L1_TEXT}

    def _write(self, content):
        p = Path(self.tmp.name) / "openspec-superpowers-workflow.md"
        p.write_text(content)
        return p

    def test_current_v1_returns_skip(self):
        """ut-classify_l1-current / L1-02（完整内容与当前框架 v1 一致）"""
        p = self._write(L1_V1)
        self.assertEqual(rc.classify_l1(p, L1_V1, self.known), "skip")

    def test_known_old_version_returns_upgrade(self):
        """ut-classify_l1-old-version / L1-03（完整内容与注入的 known_versions 旧版逐字一致）"""
        p = self._write(V0_L1_TEXT)
        self.assertEqual(rc.classify_l1(p, L1_V1, self.known), "upgrade")

    def test_old_marker_drift_returns_replace(self):
        """ut-classify_l1-old-marker-drift / L1-04（仅旧版标记匹配但内容不同 → 不匹配 → replace）"""
        p = self._write(V0_L1_MARKER + "\n# 漂移内容\n")
        self.assertEqual(rc.classify_l1(p, L1_V1, self.known), "replace")

    def test_v1_marker_drift_returns_replace(self):
        """ut-classify_l1-v1-marker-drift / L1-05（v1 标记存在但完整内容不同 → 不得当作 current）"""
        p = self._write(V1_L1_MARKER + "\n# 漂移内容\n")
        self.assertEqual(rc.classify_l1(p, L1_V1, self.known), "replace")

    def test_unmarked_returns_replace(self):
        """ut-classify_l1-unmarked / L1-06（无标记文件不得当作已知框架版本）"""
        p = self._write("# 无标记文件\ncontent\n")
        self.assertEqual(rc.classify_l1(p, L1_V1, self.known), "replace")

    def test_classification_by_full_content_not_marker(self):
        """ut-classify_l1-full-compare / L1-B2（标记只定位候选版本，最终识别必须比较完整内容）"""
        drift = self._write(V1_L1_MARKER + "\n篡改内容\n")
        self.assertEqual(rc.classify_l1(drift, L1_V1, self.known), "replace")
        exact_old = self._write(V0_L1_TEXT)
        self.assertEqual(rc.classify_l1(exact_old, L1_V1, self.known), "upgrade")


# ---------------------------------------------------------------------------
# Task 5：detect_project / locate_templates 纯函数单测（ut-detect_project-* / ut-locate_templates-*）
# 用例清单来源：tests/skill-clause-map.md §2.8（S1a-01~05 / S1b-01~04）与 §2.5/2.6（DF-01/02、IA-02）。
# 加载方式与 Task 4 一致；测试自建临时 fixture，不依赖仓库实际环境。
# ---------------------------------------------------------------------------

def _intents(**overrides):
    """构造 rc.Intents，默认空意图。"""
    defaults = dict(
        no_interrupt=False,
        project_type=None,
        ignore_cadence=False,
        enable_playwright=False,
        enable_codegraph=False,
        decisions=None,
    )
    defaults.update(overrides)
    return rc.Intents(**defaults)


class TestAuthoritativeOverwrite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for f in real_tpl.iterdir():
            if f.is_file():
                (self.rules_root / f.name).write_bytes(f.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )
        self.mcp_tpl = (self.rules_root / "mcp-servers.md").read_text(
            encoding="utf-8"
        )

    def _apply(self):
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            result = rc.run_apply(
                self.root, _intents(no_interrupt=True), report
            )
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def test_drift_overwrite_no_supplement(self):
        """ut-s3-authoritative-overwrite / RF-05：drift 全覆盖，无项目补充"""
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "mcp-servers.md").write_text(
            "### Serena MCP\nold\n", encoding="utf-8"
        )
        self._apply()
        content = (rules / "mcp-servers.md").read_text(encoding="utf-8")
        self.assertEqual(content, self.mcp_tpl)
        self.assertNotIn("Serena", content)
        self.assertNotIn("**项目补充**", content)
        self.assertTrue(
            any((self.root / "cadence" / "legacy").rglob("mcp-servers.md"))
        )

    def test_idempotent_skip_when_equal_template(self):
        """ut-s3-authoritative-idempotent / 内容==模板则跳过不归档"""
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "mcp-servers.md").write_text(
            self.mcp_tpl, encoding="utf-8"
        )
        self._apply()
        self.assertFalse((self.root / "cadence" / "legacy").exists())

    def test_legacy_code_usage_migrated_custom_kept(self):
        """历史 code-usage 双文件归档后移除；归档路径入报告；相似自定义文件保持不动。"""
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        coding_legacy = rules / "code-usage-coding.md"
        noncoding_legacy = rules / "code-usage-noncoding.md"
        coding_legacy.write_text(
            "legacy", encoding="utf-8"
        )
        noncoding_legacy.write_text(
            "legacy", encoding="utf-8"
        )
        (rules / "code-usage-extra.md").write_text(
            "user custom", encoding="utf-8"
        )
        report = self._apply()
        self.assertFalse(coding_legacy.exists())
        self.assertFalse(noncoding_legacy.exists())
        coding_archives = list(
            (self.root / "cadence" / "legacy").rglob(
                "code-usage-coding.md"
            )
        )
        noncoding_archives = list(
            (self.root / "cadence" / "legacy").rglob(
                "code-usage-noncoding.md"
            )
        )
        self.assertTrue(coding_archives)
        self.assertTrue(noncoding_archives)
        expected_backups = {
            (str(coding_legacy), str(coding_archives[0])),
            (str(noncoding_legacy), str(noncoding_archives[0])),
        }
        reported_backups = {
            (item.get("file"), item.get("backup"))
            for item in report["backups"]
        }
        self.assertTrue(expected_backups.issubset(reported_backups))
        s3 = next(
            step for step in report["steps"]
            if step["name"] == rc.STEP_RULES_FILES
        )
        migrated = {
            action["path"]: action.get("backup")
            for action in s3.get("actions", [])
            if action.get("action") == "migrated-legacy"
        }
        self.assertEqual(
            migrated[".claude/rules/code-usage-coding.md"],
            str(coding_archives[0]),
        )
        self.assertEqual(
            migrated[".claude/rules/code-usage-noncoding.md"],
            str(noncoding_archives[0]),
        )
        self.assertEqual(
            coding_archives[0].read_text(encoding="utf-8"), "legacy"
        )
        self.assertEqual(
            noncoding_archives[0].read_text(encoding="utf-8"), "legacy"
        )
        self.assertEqual(
            (rules / "code-usage-extra.md").read_text(encoding="utf-8"),
            "user custom",
        )


class TestCodeUsageSingleSource(unittest.TestCase):
    """Task 2：code-usage 单选来源、固定落地名与 S3 资产来源字段。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for template in real_tpl.iterdir():
            if template.is_file():
                (self.rules_root / template.name).write_bytes(template.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )

    def _apply(self, **overrides):
        report = rc.build_report(
            "no-interrupt" if overrides.get("no_interrupt") else "normal",
            self.root,
        )
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ), mock.patch.object(
            rc.subprocess,
            "run",
            return_value=mock.Mock(returncode=0),
        ):
            result = rc.run_apply(self.root, _intents(**overrides), report)
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def _compute(self, **overrides):
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            return rc.compute_plan(self.root, _intents(**overrides))

    def test_coding_project_gets_code_usage_md(self):
        self.root.mkdir(parents=True)
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8"
        )
        self._apply(no_interrupt=True)
        target = self.root / ".claude" / "rules" / "code-usage.md"
        self.assertTrue(target.exists())
        self.assertIn("遵循 TDD", target.read_text(encoding="utf-8"))
        self.assertFalse(
            (self.root / ".claude" / "rules" / "code-usage-coding.md").exists()
        )
        self.assertFalse(
            (self.root / ".claude" / "rules" / "code-usage-noncoding.md").exists()
        )

    def test_noncoding_project_gets_noncoding_source_at_fixed_name(self):
        self.root.mkdir(parents=True)
        self._apply(no_interrupt=True)
        target = self.root / ".claude" / "rules" / "code-usage.md"
        self.assertTrue(target.exists())
        self.assertIn("非必要不编写代码", target.read_text(encoding="utf-8"))
        self.assertFalse(
            (self.root / ".claude" / "rules" / "code-usage-coding.md").exists()
        )
        self.assertFalse(
            (self.root / ".claude" / "rules" / "code-usage-noncoding.md").exists()
        )

    def test_code_usage_asset_records_selected_template_source(self):
        self.root.mkdir(parents=True)
        plan = self._compute(project_type="coding")
        assets = plan["steps"][rc.STEP_RULES_FILES]["assets"]
        asset = next(a for a in assets if a["path"].endswith("/code-usage.md"))
        self.assertEqual(asset["template_source"], "code-usage-coding.md")
        self.assertEqual(Path(asset["path"]).name, "code-usage.md")

    def test_agent_routing_kernel_not_copied(self):
        self.root.mkdir(parents=True)
        self._apply(no_interrupt=True)
        self.assertFalse(
            (self.root / ".claude" / "rules" / "agent-routing-kernel.md").exists()
        )
        self.assertIn(
            "cadence-managed:openspec-superpowers-routing:v7",
            (self.root / "CLAUDE.md").read_text(encoding="utf-8"),
        )

    def test_existing_playwright_enters_unified_drift_detection(self):
        target = self.root / ".claude" / "rules" / rc.PLAYWRIGHT_RULE_FILE
        target.parent.mkdir(parents=True)
        target.write_text("# 项目自定义 Playwright\n", encoding="utf-8")
        plan = self._compute()
        assets = plan["steps"][rc.STEP_RULES_FILES]["assets"]
        asset = next(a for a in assets if a["path"].endswith("/playwright.md"))
        self.assertEqual(asset["action"], "replace")
        self.assertEqual(asset["conflict"], "drift")
        self.assertTrue(asset["backup_needed"])
        self.assertEqual(asset["template_source"], "playwright.md")


class TestCodeReadingSingleSource(unittest.TestCase):
    """code-reading 按最终项目类型单选来源，固定落地到 code-reading.md。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for template in real_tpl.iterdir():
            if template.is_file():
                (self.rules_root / template.name).write_bytes(template.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )

    def _apply(self, **overrides):
        report = rc.build_report(
            "no-interrupt" if overrides.get("no_interrupt") else "normal",
            self.root,
        )
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ), mock.patch.object(
            rc.subprocess,
            "run",
            return_value=mock.Mock(returncode=0),
        ):
            result = rc.run_apply(self.root, _intents(**overrides), report)
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def _compute(self, **overrides):
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            return rc.compute_plan(self.root, _intents(**overrides))

    def _asset(self, report):
        s3 = next(s for s in report["steps"] if s["name"] == rc.STEP_RULES_FILES)
        return next(a for a in s3["assets"] if a["path"].endswith("/code-reading.md"))

    def test_coding_project_gets_coding_source(self):
        self.root.mkdir(parents=True)
        (self.root / "main.py").write_text("print('x')\n", encoding="utf-8")
        report = self._apply(no_interrupt=True)
        target = self.root / ".claude" / "rules" / "code-reading.md"
        source = self.rules_root / "code-reading-coding.md"
        self.assertEqual(target.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))
        self.assertEqual(self._asset(report)["template_source"], "code-reading-coding.md")
        self.assertFalse((target.parent / "code-reading-coding.md").exists())
        self.assertFalse((target.parent / "code-reading-noncoding.md").exists())

    def test_noncoding_project_gets_noncoding_source(self):
        self.root.mkdir(parents=True)
        report = self._apply(no_interrupt=True)
        target = self.root / ".claude" / "rules" / "code-reading.md"
        source = self.rules_root / "code-reading-noncoding.md"
        content = target.read_text(encoding="utf-8")
        self.assertEqual(content, source.read_text(encoding="utf-8"))
        self.assertEqual(self._asset(report)["template_source"], "code-reading-noncoding.md")
        positive_requirements = re.compile(
            r"^- \*\*(全新 worktree 必须先初始化 CodeGraph|大范围检索优先使用 CodeGraph)"
        )
        self.assertEqual(
            [line for line in content.splitlines() if positive_requirements.search(line)],
            [],
        )
        codegraph_init_lines = [
            line for line in content.splitlines() if "codegraph init" in line.lower()
        ]
        self.assertTrue(all(
            re.search(r"不得执行|不应|MUST NOT|默认不得|不存在", line)
            for line in codegraph_init_lines
        ))

    def test_source_template_not_landed(self):
        self.root.mkdir(parents=True)
        self._apply(no_interrupt=True)
        rules_dir = self.root / ".claude" / "rules"
        self.assertEqual(
            {p.name for p in rules_dir.glob("code-reading-*.md")}, set()
        )

    def test_drift_compared_against_selected_source(self):
        self.root.mkdir(parents=True)
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "code-reading.md"
        target.write_text(
            (self.rules_root / "code-reading-coding.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        plan = self._compute(no_interrupt=True)
        asset = next(
            a for a in plan["steps"][rc.STEP_RULES_FILES]["assets"]
            if a["path"].endswith("/code-reading.md")
        )
        self.assertEqual(asset["template_source"], "code-reading-noncoding.md")
        self.assertEqual(asset["action"], "replace")
        self.assertEqual(asset["conflict"], "drift")
        self.assertTrue(asset["backup_needed"])
        report = {"steps": [], "overall": "ok"}
        rc._sync_plan_to_report(plan, report, _intents(no_interrupt=True))
        rc.step_s3_rules_files(self.root, _intents(no_interrupt=True), plan, report)
        self.assertEqual(
            target.read_text(encoding="utf-8"),
            (self.rules_root / "code-reading-noncoding.md").read_text(encoding="utf-8"),
        )

    def test_noncoding_explicit_codegraph_keeps_noncoding_source(self):
        self.root.mkdir(parents=True)
        report = self._apply(no_interrupt=True, enable_codegraph=True)
        target = self.root / ".claude" / "rules" / "code-reading.md"
        self.assertEqual(
            target.read_text(encoding="utf-8"),
            (self.rules_root / "code-reading-noncoding.md").read_text(encoding="utf-8"),
        )
        s8 = next(s for s in report["steps"] if s["name"] == rc.STEP_CODEGRAPH)
        self.assertTrue(any(a.get("action") == "install" for a in s8["actions"]))
        self.assertEqual(self._asset(report)["template_source"], "code-reading-noncoding.md")


class TestCodeReadingSummaryDualText(unittest.TestCase):
    """入口第 7 条摘要随最终 project_type 选择对应文案。"""

    def test_coding_summary_uses_codegraph_wording(self):
        rendered = rc.render_mandatory_section("CLAUDE.md", "coding", set())
        self.assertIn(rc.RULE7_TEXT_CODING, rendered)
        self.assertNotIn(rc.RULE7_TEXT_NONCODING, rendered)
        self.assertIn("大范围检索使用 CodeGraph", rendered)

    def test_noncoding_summary_uses_document_wording(self):
        rendered = rc.render_mandatory_section("CLAUDE.md", "non-coding", set())
        self.assertIn(rc.RULE7_TEXT_NONCODING, rendered)
        self.assertNotIn(rc.RULE7_TEXT_CODING, rendered)
        self.assertNotIn("CodeGraph", rendered)
        self.assertIn("文档阅读遵循结构化定向原则", rendered)


class TestDetectProject(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    # --- ut-detect_project-coding / DF-01（检测到源码 → Coding）---
    def test_source_file_detected_as_coding(self):
        """ut-detect_project-coding / DF-01（首命中源码即判 Coding；evidence 记录相对路径）"""
        (self.root / "app").mkdir()
        (self.root / "app" / "main.py").write_text("print('hi')\n")
        result = rc.detect_project(self.root, _intents())
        self.assertEqual(result["project_type"], "coding")
        self.assertIsInstance(result["evidence"], str)
        self.assertTrue(result["evidence"])  # 非空证据
        self.assertNotIn("tech_stack", result)

    # --- ut-detect_project-noncoding / DF-01（无源码无主配置 → 非 Coding）---
    def test_empty_project_is_noncoding(self):
        """ut-detect_project-noncoding / DF-01（无源码无主配置 → non-coding）"""
        (self.root / "README.md").write_text("docs only\n")
        result = rc.detect_project(self.root, _intents())
        self.assertEqual(result["project_type"], "non-coding")

    # --- ut-detect_project-bounded-scan / S1a-01（剪枝目录内源码不触发；首命中即停）---
    def test_pruned_dirs_skipped_and_first_match_stops(self):
        """ut-detect_project-bounded-scan / S1a-01（剪枝目录内源码不触发 Coding；首命中即返回）"""
        # node_modules 内有 .js（应被剪枝，不触发）
        nm = self.root / "node_modules" / "pkg"
        nm.mkdir(parents=True)
        (nm / "index.js").write_text("module.exports = 1;\n")
        # .venv 内有 .py（应被剪枝）
        venv = self.root / ".venv" / "lib"
        venv.mkdir(parents=True)
        (venv / "x.py").write_text("x = 1\n")
        result = rc.detect_project(self.root, _intents())
        self.assertEqual(result["project_type"], "non-coding")
        # 加入一个真实源码后应立即判 coding（首命中即停）
        src = self.root / "src"
        src.mkdir()
        (src / "a.ts").write_text("export const x = 1;\n")
        result2 = rc.detect_project(self.root, _intents())
        self.assertEqual(result2["project_type"], "coding")

    # --- ut-detect_project-main-config / S1a-03（仅主工程配置即判 Coding）---
    def test_main_config_without_source_is_coding(self):
        """ut-detect_project-main-config / S1a-03（仅 package.json/pyproject.toml 即判 Coding；evidence 记主配置）"""
        (self.root / "package.json").write_text('{"name": "demo"}\n', encoding="utf-8")
        result = rc.detect_project(self.root, _intents())
        self.assertEqual(result["project_type"], "coding")
        self.assertIn("package.json", result["evidence"])

    # --- ut-detect_project-ignores-cli / IA-02（重构：detect 只返回检测结果，CLI 完全不参与）---
    def test_detect_ignores_cli_project_type(self):
        """ut-detect_project-ignores-cli / IA-02 重构（detect_project 只做自动检测；
        intents.project_type 不影响检测结果，也不产生任何冲突）"""
        (self.root / "app.py").write_text("x = 1\n")  # 检测应为 coding
        # CLI 写 non-coding，检测结果仍应为 coding，且不再产 s1 冲突
        result = rc.detect_project(self.root, _intents(project_type="non-coding"))
        self.assertEqual(result["project_type"], "coding")
        self.assertIsNone(result.get("conflict"))

    # --- ut-detect_project-no-conflict-key / IA-02 重构（conflict 字段不再产生）---
    def test_detect_never_produces_project_type_conflict(self):
        """ut-detect_project-no-conflict / IA-02 重构（任意 detect+CLI 组合都不产冲突）

        用户裁决：删除 s1:project-type-conflict 机制；detect 只返回检测结果。
        """
        (self.root / "app.py").write_text("x = 1\n")  # 检测 coding + CLI non-coding
        for cli in (None, "coding", "non-coding"):
            result = rc.detect_project(self.root, _intents(project_type=cli))
            self.assertEqual(result["project_type"], "coding")
            self.assertIsNone(result.get("conflict"))



class TestLocateTemplates(unittest.TestCase):
    """ut-locate_templates-* / skill 自包含单源定位契约（S1b 重构）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _make_skill_dir(self, missing=()):
        """构造完整 skill 目录 fixture：<root>/skill/，可按 missing 缺件。"""
        skill = self.root / "skill"
        rules = skill / "references" / "rules"
        rules.mkdir(parents=True)
        for name in ("agent-routing-kernel.md", "language.md",
                     "openspec-superpowers-workflow.md", "document-storage.md",
                     "code-reading-coding.md", "code-reading-noncoding.md"):
            if name not in missing:
                (rules / name).write_text(f"tpl:{name}\n", encoding="utf-8")
        (skill / "references" / "openspec").mkdir(parents=True)
        if "config.yaml" not in missing:
            (skill / "references" / "openspec" / "config.yaml").write_text(
                "schema: spec-driven\n", encoding="utf-8"
            )
        return skill

    def test_skill_dir_templates_preferred(self):
        """ut-locate_templates-skill-dir / S1b-01（skill 目录完整 → 以其 references 为唯一模板源）"""
        skill = self._make_skill_dir()
        with mock.patch.object(rc, "SKILL_DIR", skill):
            rules_root, openspec_yaml = rc.locate_templates()
        self.assertEqual(rules_root, skill / "references" / "rules")
        self.assertEqual(
            openspec_yaml, skill / "references" / "openspec" / "config.yaml"
        )

    def test_missing_files_raise_template_error_with_list(self):
        """ut-locate_templates-incomplete / S1b-02（缺件 → TemplateError 且列出缺失清单与重装建议）"""
        skill = self._make_skill_dir(missing=(
            "document-storage.md", "code-reading-coding.md",
            "code-reading-noncoding.md", "config.yaml",
        ))
        with mock.patch.object(rc, "SKILL_DIR", skill):
            with self.assertRaises(rc.TemplateError) as ctx:
                rc.locate_templates()
        msg = str(ctx.exception)
        self.assertIn("document-storage.md", msg)
        self.assertIn("code-reading-coding.md", msg)
        self.assertIn("code-reading-noncoding.md", msg)
        self.assertIn("config.yaml", msg)
        self.assertIn("重新安装", msg)

    def test_no_home_dependency(self):
        """ut-locate_templates-no-home / S1b-03（HOME 为空目录仍命中 skill 目录）"""
        skill = self._make_skill_dir()
        empty_home = self.root / "empty-home"
        empty_home.mkdir()
        with mock.patch.object(rc, "SKILL_DIR", skill), \
                mock.patch.dict(os.environ, {"HOME": str(empty_home)}):
            rules_root, _ = rc.locate_templates()
        self.assertEqual(rules_root, skill / "references" / "rules")

    def test_stale_marketplace_copy_ignored(self):
        """ut-locate_templates-ignore-stale-marketplace / 回归（naruto 事故场景）：
        过期 marketplace 副本存在且内容不同，仍取 skill 目录模板。"""
        skill = self._make_skill_dir()
        stale_home = self.root / "home"
        mkt_rules = (
            stale_home / ".claude" / "plugins" / "marketplaces"
            / "cadence-skills-marketplace" / "cadence-init" / "skills"
            / "rule-config" / "references" / "rules"
        )
        mkt_rules.mkdir(parents=True)
        for name in ("agent-routing-kernel.md", "language.md",
                     "openspec-superpowers-workflow.md", "document-storage.md"):
            (mkt_rules / name).write_text("旧模板内容\n", encoding="utf-8")
        (mkt_rules.parent.parent / "openspec").mkdir(parents=True)
        (mkt_rules.parent.parent / "openspec" / "config.yaml").write_text(
            "schema: spec-driven\n", encoding="utf-8"
        )
        with mock.patch.object(rc, "SKILL_DIR", skill), \
                mock.patch.dict(os.environ, {"HOME": str(stale_home)}):
            rules_root, _ = rc.locate_templates()
        self.assertEqual(rules_root, skill / "references" / "rules")
        self.assertNotEqual(str(rules_root), str(mkt_rules))


# ---------------------------------------------------------------------------
# Task 6：step_s3_rules_files / step_s4_entry_files step 级集成断言
# 验证 S3（含 L1 独立分支红线）与 S4（双入口合成 + 幂等 + 漂移修复）的核心行为。
# 不重复 Task 2 纯函数单测；聚焦 step 函数对 plan/report 的驱动与文件产出。
# ---------------------------------------------------------------------------


class TestStepS3RulesFiles(unittest.TestCase):
    """step_s3_rules_files 集成断言：普通规则分支、L1 独立分支、Playwright。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # 模板根：复用 skill 自带 references/rules
        self.rules_root = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.kernel = (self.rules_root / "agent-routing-kernel.md").read_text(encoding="utf-8")
        self.l1_v1 = (self.rules_root / rc.L1_RULE_FILENAME).read_text(encoding="utf-8")
        self.language_tpl = (self.rules_root / "language.md").read_text(encoding="utf-8")
        self.playwright_tpl = (self.rules_root / "playwright.md").read_text(encoding="utf-8")

    def _base_plan(self, **overrides):
        plan = {
            "project_type": "non-coding",
            "templates": {"rules_root": str(self.rules_root)},
            "decisions_map": {},
            "steps": {},
        }
        plan.update(overrides)
        return plan

    def test_ordinary_rule_created_when_missing(self):
        """ut-step_s3-ordinary-create / RF-01（普通规则不存在 → 读模板创建）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "language.md"
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": ".claude/rules/language.md", "action": "create",
                    "conflict": None, "backup_needed": False, "is_l1": False,
                }],
            }
        })
        rc.step_s3_rules_files(self.root, _intents(), plan, {})
        self.assertEqual(target.read_text(encoding="utf-8"), self.language_tpl)

    def test_l1_independent_branch_no_merge_no_supplement(self):
        """ut-step_s3-l1-red-line / L1 独立分支红线（no-interrupt → 直接写 v1 模板；
        结果不得含「项目补充」，不调 merge_markdown）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / rc.L1_RULE_FILENAME
        # 项目旧版内容（漂移）
        target.write_text("# 被篡改的旧版\n项目内容\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": f".claude/rules/{rc.L1_RULE_FILENAME}", "action": "replace",
                    "conflict": "replace", "backup_needed": True, "is_l1": True,
                }],
            }
        })
        rc.step_s3_rules_files(self.root, _intents(no_interrupt=True), plan, {})
        result = target.read_text(encoding="utf-8")
        self.assertEqual(result, self.l1_v1)  # 逐字等于 v1 规范源
        self.assertNotIn("项目补充", result)  # 红线：不含项目补充

    def test_playwright_existing_not_overwritten(self):
        """ut-step_s3-playwright-no-overwrite / RF-02（已存在 playwright.md 不覆盖）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "playwright.md"
        custom = "# 自定义 playwright\n保留\n"
        target.write_text(custom, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": ".claude/rules/playwright.md", "action": "skip",
                    "conflict": None, "backup_needed": False, "is_l1": False,
                }],
            }
        })
        rc.step_s3_rules_files(
            self.root, _intents(no_interrupt=True, enable_playwright=True), plan, {}
        )
        self.assertEqual(target.read_text(encoding="utf-8"), custom)

    def test_ordinary_no_interrupt_overwrites_with_template(self):
        """ut-step_s3-authoritative-overwrite / RF-05（普通规则 no-interrupt → 模板权威全覆盖）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "language.md"
        target.write_text(self.language_tpl + "\n项目独有行\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": ".claude/rules/language.md", "action": "replace",
                    "conflict": "drift", "backup_needed": True, "is_l1": False,
                }],
            }
        })
        rc.step_s3_rules_files(self.root, _intents(no_interrupt=True), plan, {})
        result = target.read_text(encoding="utf-8")
        self.assertEqual(result, self.language_tpl)
        self.assertNotIn("项目补充", result)
        self.assertNotIn("项目独有行", result)

    def test_ordinary_normal_mode_overwrites_with_template(self):
        """ut-step_s3-authoritative-overwrite-normal / RF-05（普通模式无决策 → 模板权威全覆盖）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "language.md"
        target.write_text(self.language_tpl + "\n项目独有行\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": ".claude/rules/language.md", "action": "replace",
                    "conflict": "drift", "backup_needed": True, "is_l1": False,
                }],
            }
        })
        rc.step_s3_rules_files(self.root, _intents(), plan, {})
        result = target.read_text(encoding="utf-8")
        self.assertEqual(result, self.language_tpl)
        self.assertNotIn("项目补充", result)
        self.assertNotIn("项目独有行", result)

    def test_l1_normal_mode_replaced_with_v1(self):
        """ut-step_s3-l1-authoritative-normal / L1-04~06（普通模式无决策 → 替换为当前框架版本）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / rc.L1_RULE_FILENAME
        target.write_text("# 被篡改的旧版\n项目内容\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": f".claude/rules/{rc.L1_RULE_FILENAME}", "action": "replace",
                    "conflict": "replace", "backup_needed": True, "is_l1": True,
                }],
            }
        })
        rc.step_s3_rules_files(self.root, _intents(), plan, {})
        result = target.read_text(encoding="utf-8")
        self.assertEqual(result, self.l1_v1)
        self.assertNotIn("项目补充", result)

    def test_ordinary_no_interrupt_unchanged_skips_write(self):
        """ut-step_s3-ordinary-unchanged / RF-05（内容==模板 → 跳过写盘，报告 unchanged）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        target = rules_dir / "language.md"
        target.write_text(self.language_tpl, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_RULES_FILES: {
                "name": rc.STEP_RULES_FILES, "status": "ok",
                "assets": [{
                    "path": ".claude/rules/language.md", "action": "replace",
                    "conflict": "drift", "backup_needed": True, "is_l1": False,
                }],
            }
        })
        report = {"steps": [], "overall": "ok"}
        with mock.patch.object(rc, "atomic_write") as m_write:
            rc.step_s3_rules_files(self.root, _intents(no_interrupt=True), plan, report)
        m_write.assert_not_called()
        s3 = next(s for s in report["steps"] if s["name"] == rc.STEP_RULES_FILES)
        self.assertTrue(
            any(
                a.get("action") == "unchanged"
                and a.get("branch") == "authoritative-idempotent"
                for a in s3.get("actions", [])
            )
        )
        self.assertEqual(target.read_text(encoding="utf-8"), self.language_tpl)


class TestCommitToggle(unittest.TestCase):
    def test_default_written_when_missing(self):
        """ut-toggle-default：缺失时写默认值 关闭。"""
        out, _ = rc._ensure_commit_toggle("# x\n", "CLAUDE.md")
        self.assertIn("- **产物自动提交（design/plan/code）**：关闭", out)
        self.assertIn("## 项目配置", out)
        self.assertGreater(out.index("## 项目配置"), out.index("# x"))
        self.assertTrue(out.endswith(rc.TOGGLE_PREFIX + "关闭\n"))

    def test_user_value_preserved(self):
        """ut-toggle-keep：用户值 开启 保留。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan/code）**：开启\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertIn("：开启", out)
        self.assertEqual(warns, [])

    def test_invalid_value_kept_with_warning(self):
        """ut-toggle-invalid：非法值保留原文 + INVALID_TOGGLE。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan/code）**：也许\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertIn("：也许", out)
        self.assertTrue(any(w["code"] == "INVALID_TOGGLE" for w in warns))

    def test_orphan_toggle_is_merged_into_config_section(self):
        """ut-toggle-orphan：章节外合法开关归并到项目配置并保留值。"""
        text = "# x\n\n" + rc.TOGGLE_PREFIX + "开启\n\n## 项目配置\n\n内容\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertEqual(out.count(rc.TOGGLE_PREFIX), 1)
        section = out.split("## 项目配置", 1)[1]
        self.assertIn("内容", section)
        self.assertIn(rc.TOGGLE_PREFIX + "开启", section)
        self.assertEqual(warns, [])

    def test_orphan_and_section_same_value_are_deduped(self):
        """ut-toggle-orphan-same：章节外与章节内同值归并为一行。"""
        text = (
            rc.TOGGLE_PREFIX + "开启\n\n"
            "## 项目配置\n\n"
            + rc.TOGGLE_PREFIX + "开启\n"
        )
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertEqual(out.count(rc.TOGGLE_PREFIX), 1)
        self.assertIn(rc.TOGGLE_PREFIX + "开启", out)
        self.assertEqual(warns, [])

    def test_orphan_and_section_conflict_defaults_closed(self):
        """ut-toggle-orphan-conflict：孤儿与章节值冲突时关闭并告警。"""
        text = (
            rc.TOGGLE_PREFIX + "开启\n\n"
            "## 项目配置\n\n"
            + rc.TOGGLE_PREFIX + "关闭\n"
        )
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertEqual(out.count(rc.TOGGLE_PREFIX), 1)
        self.assertIn(rc.TOGGLE_PREFIX + "关闭", out)
        warning = next(w for w in warns if w["code"] == "INVALID_TOGGLE")
        self.assertIn("冲突", warning["detail"]["reason"])

    def test_orphan_toggle_merge_is_idempotent(self):
        """ut-toggle-orphan-idempotent：孤儿开关归并后二次运行逐字不变。"""
        text = rc.TOGGLE_PREFIX + "开启\n\n## 项目配置\n\n内容\n"
        once, _ = rc._ensure_commit_toggle(text, "CLAUDE.md")
        twice, warns = rc._ensure_commit_toggle(once, "CLAUDE.md")
        self.assertEqual(once, twice)
        self.assertEqual(warns, [])

    def test_toggle_after_techstack_block(self):
        """ut-toggle-position：落点在 ### 项目技术栈 块之后、章节末尾。"""
        text = ("## 项目配置\n\n### 项目技术栈\n- **语言**：Java\n\n## 其他\n")
        out, _ = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertLess(out.index("### 项目技术栈"), out.index(rc.TOGGLE_PREFIX))
        self.assertLess(out.index(rc.TOGGLE_PREFIX), out.index("## 其他"))

    def test_duplicate_toggle_deduped(self):
        """ut-toggle-dup：重复开关行保留首个。"""
        text = ("## 项目配置\n\n- **产物自动提交（design/plan/code）**：开启\n"
                "- **产物自动提交（design/plan/code）**：关闭\n")
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertEqual(out.count(rc.TOGGLE_PREFIX), 1)
        self.assertIn("：开启", out)

    def test_multiple_project_config_sections(self):
        """ut-toggle-multi-section：多个 ## 项目配置 仅处理首个 + DUPLICATE_H2。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan/code）**：开启\n\n## 项目配置\n\nx\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertTrue(any(w["code"] == "DUPLICATE_H2" for w in warns))
        self.assertIn("：开启", out)
        self.assertIn("## 项目配置\n\nx\n", out)

    def test_idempotent(self):
        """ut-toggle-idempotent：幂等。"""
        once, _ = rc._ensure_commit_toggle("# x\n", "CLAUDE.md")
        twice, _ = rc._ensure_commit_toggle(once, "CLAUDE.md")
        self.assertEqual(once, twice)


class TestToggleLegacyMigration(unittest.TestCase):
    def test_legacy_prefix_migrates_and_preserves_on(self):
        """ut-toggle-migrate-on：旧名开启行迁移为新名并保留 开启。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan）**：开启\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertIn("- **产物自动提交（design/plan/code）**：开启", out)
        self.assertNotIn("design/plan）", out.replace("design/plan/code）", ""))

    def test_legacy_prefix_migrates_and_preserves_off(self):
        """ut-toggle-migrate-off：旧名关闭行迁移为新名并保留 关闭。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan）**：关闭\n"
        out, _ = rc._ensure_commit_toggle(text, "AGENTS.md")
        self.assertIn("- **产物自动提交（design/plan/code）**：关闭", out)

    def test_legacy_invalid_value_preserved_with_warning(self):
        """ut-toggle-migrate-invalid：旧名非法值迁移为新名、保留原文并 warning。"""
        text = "## 项目配置\n\n- **产物自动提交（design/plan）**：也许\n"
        out, warns = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertIn("- **产物自动提交（design/plan/code）**：也许", out)
        self.assertTrue(any(w.get("code") == "INVALID_TOGGLE" for w in warns))

    def test_legacy_and_current_coexist_dedup(self):
        """ut-toggle-migrate-dedup：旧名+新名并存归并为恰好一行新名，取首个值。"""
        text = ("## 项目配置\n\n- **产物自动提交（design/plan）**：开启\n"
                "- **产物自动提交（design/plan/code）**：关闭\n")
        out, _ = rc._ensure_commit_toggle(text, "CLAUDE.md")
        self.assertEqual(out.count("产物自动提交"), 1)
        self.assertIn("- **产物自动提交（design/plan/code）**：开启", out)

    def test_no_toggle_writes_default_off(self):
        """ut-toggle-migrate-default：无开关行写入默认 关闭（新名）。"""
        out, _ = rc._ensure_commit_toggle("# X\n", "CLAUDE.md")
        self.assertIn("- **产物自动提交（design/plan/code）**：关闭", out)


class TestComposeEntryWarnings(unittest.TestCase):
    def test_existing_techstack_content_is_preserved(self):
        """入口已有用户技术栈章节时逐字保留，且开关仍落位。"""
        user_config = (
            "### 项目技术栈\n- 用户自定义技术栈\n\n"
            "### 包管理器规则\n- 用户指定 pnpm\n"
        )
        text = "# CLAUDE.md\n\n## 项目配置\n\n" + user_config
        out, warns = rc._compose_entry(
            text, rc._load_kernel_source(), state="skip",
            project_type="non-coding", entry_name="CLAUDE.md",
            existing_rule_files=set())
        self.assertIn(user_config, out)
        self.assertIn(rc.TOGGLE_PREFIX + "关闭", out)
        self.assertEqual(warns, [])

    def test_no_techstack_block_is_script_generated(self):
        """无技术栈块入口处理后不得出现脚本生成的技术栈字段。"""
        out, _warns = rc._compose_entry(
            "# CLAUDE.md\n", rc._load_kernel_source(), state="create",
            project_type="non-coding", entry_name="CLAUDE.md",
            existing_rule_files=set())
        self.assertNotIn("### 项目技术栈", out)
        self.assertNotIn("### 包管理器规则", out)
        self.assertNotIn("覆盖率阈值", out)

    def test_compose_returns_warnings(self):
        """ut-compose-warnings：_compose_entry 返回 (text, warnings)。"""
        text, warns = rc._compose_entry(
            "## 笔记\n\n遵循 TDD 和代码规范 保留我\n", rc._load_kernel_source(),
            state="insert", project_type="non-coding",
            entry_name="CLAUDE.md", existing_rule_files=set())
        self.assertIsInstance(warns, list)
        self.assertIn("遵循 TDD 和代码规范 保留我", text)  # 章节外不被全文替换

    def test_step_s4_aggregates_warnings_to_report(self):
        """ut-s4-warnings：S4 执行后 report['warnings'] 汇总入口类 warning。"""
        # 用 Task 1 的临时项目方式跑 apply，断言 report JSON 含 warnings 数组
        import tempfile, subprocess, json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "AGENTS.md").write_text("## 强制规则\n\n- 我的行 `.claude/rules/my-x.md`\n")
            report_path = Path(td).parent / "r.json"
            subprocess.run(["python3", str(SCRIPT_PATH), "apply", "--project-root", str(root),
                            "--report", str(report_path), "--no-interrupt"], check=True)
            rep = json.loads(report_path.read_text())
            self.assertIn("warnings", rep)
            self.assertTrue(any(w["code"] == "USER_LINES_KEPT" for w in rep["warnings"]))
            self.assertEqual(rep["overall"], "ok")  # warning 不影响 overall


class TestStepS4EntryFiles(unittest.TestCase):
    """step_s4_entry_files 集成断言：双入口合成、幂等、漂移修复。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.rules_root = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.kernel = (self.rules_root / "agent-routing-kernel.md").read_text(encoding="utf-8")

    def _base_plan(self, **overrides):
        plan = {
            "project_type": "non-coding",
            "templates": {"rules_root": str(self.rules_root)},
            "decisions_map": {},
            "steps": {},
        }
        plan.update(overrides)
        return plan

    def test_entry_created_from_base_when_missing(self):
        """ut-step_s4-base-created / L0-P5（入口不存在 → BASE 基线 + L0 + 强制规则）"""
        plan = self._base_plan(steps={
            rc.STEP_ENTRY_FILES: {
                "name": rc.STEP_ENTRY_FILES, "status": "ok",
                "assets": [{
                    "path": "CLAUDE.md", "action": "create",
                    "conflict": None, "backup_needed": False,
                }],
            }
        })
        rc.step_s4_entry_files(self.root, _intents(no_interrupt=True), plan, {})
        text = (self.root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn(rc.L0_BEGIN, text)
        self.assertIn(rc.L0_END, text)
        self.assertIn("## 强制规则", text)

    def test_fresh_agents_omits_kimi_1026_trigger(self):
        """新建 AGENTS.md 避免已知触发 Kimi Code 1026 的措辞。"""
        intents = _intents(project_type="coding")
        plan = rc.compute_plan(self.root, intents)
        rc.step_s4_entry_files(self.root, intents, plan, {})
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("再按指令完成实现、验证与结果汇报。", agents)

    def test_rerun_migrates_legacy_agents_role_with_backup(self):
        """重跑迁移框架旧行，保留项目补充和代码围栏中的历史示例。"""
        (self.root / "main.py").write_text("pass\n", encoding="utf-8")
        intents = _intents(no_interrupt=True, defer_codegraph_index=True)

        def apply():
            report = rc.build_report("no-interrupt", self.root)
            self.assertEqual(rc.run_apply(self.root, intents, report), 0, report.get("failure"))
            return report

        apply()
        entry = self.root / "AGENTS.md"
        role_prefix = "- **Coding 项目**：默认角色为**谨慎执行者**，优先阅读 issue、现有代码和约束，"
        old_role = role_prefix + "再按指令完成实现、验证与结果汇报。"
        new_role = role_prefix + "再按要求实施、验证并汇报结果。"
        expected = entry.read_text(encoding="utf-8").replace(
            "## 默认角色\n\n",
            f"## 默认角色\n\n- 发布前由项目负责人确认。\n\n```markdown\n{old_role}\n```\n\n",
            1,
        )
        original = expected.replace(new_role, old_role, 1).encode("utf-8")
        entry.write_bytes(original)

        preview = rc.build_report("dry-run", self.root)
        self.assertEqual(rc.run_dry_run(self.root, intents, preview), 0, preview.get("failure"))
        self.assertEqual(entry.read_bytes(), original)
        self.assertIn("AGENTS.md", preview["planned_backups"])

        report = apply()
        self.assertEqual(entry.read_bytes(), expected.encode("utf-8"))
        (backup,) = [item for item in report["backups"] if item["file"] == str(entry)]
        self.assertEqual(Path(backup["backup"]).read_bytes(), original)
        self.assertFalse(any(item["file"] == str(entry) for item in apply()["backups"]))

    def test_skip_state_idempotent_no_change(self):
        """ut-step_s4-skip-idempotent / L0-P6+SM-01（skip 且摘要已收敛 → 幂等零写入）"""
        entry = self.root / "CLAUDE.md"
        # 构造收敛态入口（L0=规范源 + 全部摘要行）：skip 状态零写入
        converged, _warnings = rc._compose_entry(
            rc.BASE_CLAUDE_MD, self.kernel, state="create",
            project_type="non-coding", entry_name="CLAUDE.md",
        )
        entry.write_text(converged, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_ENTRY_FILES: {
                "name": rc.STEP_ENTRY_FILES, "status": "ok",
                "assets": [{
                    "path": "CLAUDE.md", "action": "skip",
                    "conflict": None, "backup_needed": False,
                }],
            }
        })
        rc.step_s4_entry_files(
            self.root, _intents(no_interrupt=True), plan, {},
        )
        self.assertEqual(entry.read_text(encoding="utf-8"), converged)

    def test_skip_state_backfills_missing_summary(self):
        """ut-step_s4-skip-backfill：skip 状态仍补齐缺失摘要，不生成技术栈。"""
        entry = self.root / "CLAUDE.md"
        base = (
            "# CLAUDE.md\n\n说明\n\n" + self.kernel
            + "\n## 强制规则\n\n- 用户自定义规则\n"
        )
        entry.write_text(base, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_ENTRY_FILES: {
                "name": rc.STEP_ENTRY_FILES, "status": "ok",
                "assets": [{
                    "path": "CLAUDE.md", "action": "skip",
                    "conflict": None, "backup_needed": False,
                }],
            }
        })
        rc.step_s4_entry_files(self.root, _intents(no_interrupt=True), plan, {})
        result = entry.read_text(encoding="utf-8")
        self.assertIn(
            "- **必须使用中文回答** → 详见 `.claude/rules/language.md`",
            result,
        )
        self.assertIn("- 用户自定义规则", result)
        self.assertNotIn("### 项目技术栈", result)
        begin = result.index(rc.L0_BEGIN)
        end = result.index(rc.L0_END, begin) + len(rc.L0_END)
        self.assertEqual(result[begin:end].strip(), self.kernel.strip())

    def test_drift_replaced_block_matches_source_outside_preserved(self):
        """ut-step_s4-drift-replace / L0-P7+L0-B2+codex 终审 I2
        （no-interrupt 修复 drift：区块=规范源，区块外用户内容保留；缺失摘要按 SM-02 补齐）"""
        entry = self.root / "CLAUDE.md"
        # 构造 drift：L0 区块内含漂移内容
        drift_block = rc.L0_BEGIN + "\n漂移内容\n" + rc.L0_END
        original = "# CLAUDE.md\n\n文件说明\n\n" + drift_block + "\n## 强制规则\n\n- 用户规则\n"
        entry.write_text(original, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_ENTRY_FILES: {
                "name": rc.STEP_ENTRY_FILES, "status": "ok",
                "assets": [{
                    "path": "CLAUDE.md", "action": "replace",
                    "conflict": "drift", "backup_needed": True,
                }],
            }
        })
        rc.step_s4_entry_files(self.root, _intents(no_interrupt=True), plan, {})
        result = entry.read_text(encoding="utf-8")
        # 区块 = 规范源
        begin = result.index(rc.L0_BEGIN)
        end = result.index(rc.L0_END, begin) + len(rc.L0_END)
        self.assertEqual(result[begin:end].strip(), self.kernel.strip())
        # 区块外保留用户内容（漂移行迁出区块后保留）
        self.assertNotIn("漂移内容", result[begin:end])
        self.assertIn("漂移内容", result)
        self.assertIn("- 用户规则", result)
        # I2：缺失摘要按 SM-02 补齐（L0 处理与摘要补全是独立动作）
        self.assertIn("- **必须使用中文回答** → 详见 `.claude/rules/language.md`", result)

    def test_drift_replaced_normal_mode_outside_preserved(self):
        """ut-step_s4-drift-replace-normal / L0-03（普通模式无决策 → 区块=规范源，区块外保留）"""
        entry = self.root / "CLAUDE.md"
        drift_block = rc.L0_BEGIN + "\n漂移内容\n" + rc.L0_END
        original = "# CLAUDE.md\n\n文件说明\n\n" + drift_block + "\n## 强制规则\n\n- 用户规则\n"
        entry.write_text(original, encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_ENTRY_FILES: {
                "name": rc.STEP_ENTRY_FILES, "status": "ok",
                "assets": [{
                    "path": "CLAUDE.md", "action": "replace",
                    "conflict": "drift", "backup_needed": True,
                }],
            }
        })
        rc.step_s4_entry_files(self.root, _intents(), plan, {})
        result = entry.read_text(encoding="utf-8")
        begin = result.index(rc.L0_BEGIN)
        end = result.index(rc.L0_END, begin) + len(rc.L0_END)
        self.assertEqual(result[begin:end].strip(), self.kernel.strip())
        self.assertNotIn("漂移内容", result[begin:end])
        self.assertIn("漂移内容", result)
        self.assertIn("- 用户规则", result)


class TestStepS7OpenspecConfig(unittest.TestCase):
    """step_s7_openspec_config 集成断言：create/merge/rules.apply/结构冲突。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.openspec_yaml = Path(__file__).resolve().parents[1] / "references" / "openspec" / "config.yaml"
        self.tpl = self.openspec_yaml.read_text(encoding="utf-8")

    def _base_plan(self, **overrides):
        plan = {
            "project_type": "non-coding",
            "templates": {"openspec_yaml": str(self.openspec_yaml)},
            "decisions_map": {},
            "steps": {},
        }
        plan.update(overrides)
        return plan

    def test_create_when_missing(self):
        """ut-step_s7-create / OS-01（目标不存在 → 候选=模板，原子创建）"""
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "create",
                    "conflict": None, "backup_needed": False,
                }],
            }
        })
        rc.step_s7_openspec_config(self.root, _intents(no_interrupt=True), plan, {})
        target = self.root / "openspec" / "config.yaml"
        self.assertTrue(target.exists())
        # 内容应为模板的安全 dump 形式（merge_yaml 幂等点）
        merged, _ = rc.merge_yaml(self.tpl, "")
        self.assertEqual(target.read_text(encoding="utf-8"), merged)

    def test_merge_no_conflict_publishes(self):
        """ut-step_s7-merge / OS-02（无冲突 → 保守合并去重发布）"""
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("schema: spec-driven\ncontext: |\n  项目上下文\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "merge",
                    "conflict": None, "backup_needed": True,
                }],
            }
        })
        rc.step_s7_openspec_config(self.root, _intents(no_interrupt=True), plan, {})
        doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        self.assertIn("项目上下文", doc["context"])
        self.assertEqual(doc["schema"], "spec-driven")

    def test_rules_apply_no_interrupt_removed(self):
        """ut-step_s7-rules-apply-remove / OS-N8（no-interrupt → 候选移除 rules.apply）"""
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(
            "schema: spec-driven\nrules:\n  proposal:\n    - custom\n  apply:\n    - x\n",
            encoding="utf-8",
        )
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "remove-apply",
                    "conflict": {"kind": "rules.apply", "value": ["x"]},
                    "backup_needed": True,
                }],
            }
        })
        rc.step_s7_openspec_config(self.root, _intents(no_interrupt=True), plan, {})
        doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        self.assertNotIn("apply", doc.get("rules", {}))
        self.assertIn("custom", doc["rules"]["proposal"])

    def test_rules_apply_normal_removed(self):
        """ut-step_s7-rules-apply-remove-normal / OS-04（普通模式无决策 → 移除 rules.apply 并保守合并）"""
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(
            "schema: spec-driven\nrules:\n  proposal:\n    - custom\n  apply:\n    - x\n",
            encoding="utf-8",
        )
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "remove-apply",
                    "conflict": {"kind": "rules.apply", "value": ["x"]},
                    "backup_needed": True,
                }],
            }
        })
        rc.step_s7_openspec_config(self.root, _intents(), plan, {})
        doc = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        self.assertNotIn("apply", doc.get("rules", {}))
        self.assertIn("custom", doc["rules"]["proposal"])

    def test_structure_conflict_no_interrupt_replaced(self):
        """ut-step_s7-structure-replace / OS-03/05（no-interrupt 结构冲突 → 归档+模板整体替换）"""
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("schema: spec-driven\nrules:\n  proposal: invalid-string\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "replace",
                    "conflict": {
                        "kind": "structure", "fields": ["rules.proposal"],
                        "field_types": {"rules.proposal": "str"},
                    },
                    "backup_needed": True,
                }],
            }
        })
        rc.step_s7_openspec_config(self.root, _intents(no_interrupt=True), plan, {})
        expected, _ = rc.merge_yaml(self.tpl, "")
        self.assertEqual(cfg.read_text(encoding="utf-8"), expected)

    def test_structure_conflict_normal_replaced(self):
        """ut-step_s7-structure-replace-normal / OS-03/05（普通模式结构冲突 → 归档+模板整体替换，不记录冲突）"""
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("schema: spec-driven\nrules:\n  proposal: invalid-string\n", encoding="utf-8")
        plan = self._base_plan(steps={
            rc.STEP_OPENSPEC_CONFIG: {
                "name": rc.STEP_OPENSPEC_CONFIG, "status": "ok",
                "assets": [{
                    "path": "openspec/config.yaml", "action": "replace",
                    "conflict": {
                        "kind": "structure", "fields": ["rules.proposal"],
                        "field_types": {"rules.proposal": "str"},
                    },
                    "backup_needed": True,
                }],
            }
        })
        report = {"steps": [rc._step_skeleton(rc.STEP_OPENSPEC_CONFIG)]}
        rc.step_s7_openspec_config(self.root, _intents(), plan, report)
        expected, _ = rc.merge_yaml(self.tpl, "")
        self.assertEqual(cfg.read_text(encoding="utf-8"), expected)
        # 不再记录决策冲突
        s7_conflicts = report["steps"][0].get("conflicts", [])
        self.assertFalse(any(c.get("kind") == "structure" for c in s7_conflicts))

    def test_publish_candidate_precheck_fail_raises(self):
        """ut-s7-publish-or-abort-precheck-fail / OS-N12（候选结构预检失败→终止、原文件不变）

        codex 三轮 Important：_s7_publish_or_abort 的候选 precheck fail-closed 分支
        （scripts/rule-config.py:2700-2710）无直接测试。该分支为「保险层」——
        候选来自封闭来源（模板 + 预检通过的 existing 经 merge_yaml 去重追加），
        正常应总能通过；极端情况（如 merge_yaml 渲染异常）下候选结构非法时
        MUST raise PublishError 且原文件不变。本单测直接注入非法候选验证该分支。
        """
        cfg = self.root / "openspec" / "config.yaml"
        cfg.parent.mkdir(parents=True)
        original = "schema: spec-driven\ncontext: original\n"
        cfg.write_text(original, encoding="utf-8")
        # 构造非法候选：rules 为非映射（字符串），结构预检必失败
        invalid_candidate = "schema: spec-driven\nrules: not-a-mapping\n"
        report = {"steps": [rc._step_skeleton(rc.STEP_OPENSPEC_CONFIG)]}
        actions_log: list = []
        with self.assertRaises(rc.PublishError):
            rc._s7_publish_or_abort(
                cfg, invalid_candidate, report, actions_log,
                "openspec/config.yaml", branch="merge",
            )
        # 原文件不变（候选未发布）
        self.assertEqual(cfg.read_text(encoding="utf-8"), original)
        # 动作日志记录了 precheck 失败与字段路径
        self.assertTrue(any(
            a.get("action") == "aborted" and "fields" in a
            and "rules" in a.get("fields", [])
            for a in actions_log
        ))


class TestSummaryDedup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir(parents=True)
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for f in real_tpl.iterdir():
            if f.is_file():
                (self.rules_root / f.name).write_bytes(f.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references"
            / "openspec"
            / "config.yaml"
        )

    def test_different_wording_same_ref_not_duplicated(self):
        claude = self.root / "CLAUDE.md"
        custom_line = (
            "- **文档存放（项目措辞）** -> 详见 "
            "`.claude/rules/document-storage.md`"
        )
        standard_line = (
            "- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code "
            "框架规则保留在 `.claude/rules/` 目录下** → 详见 "
            "`.claude/rules/document-storage.md`"
        )
        claude.write_text(
            "# CLAUDE.md\n\n## 强制规则\n\n" + custom_line + "\n",
            encoding="utf-8",
        )
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            rc.run_apply(self.root, _intents(no_interrupt=True), report)
        section = claude.read_text(encoding="utf-8")
        self.assertEqual(
            section.count(".claude/rules/document-storage.md"), 2
        )
        self.assertIn(standard_line, section.splitlines())
        self.assertIn(custom_line, section.splitlines())

    def test_duplicate_ref_deduped(self):
        claude = self.root / "CLAUDE.md"
        first_line = "- **A（保留首个）** -> 详见 language.md"
        duplicate_line = "- **B（删除后续）** -> 详见 language.md"
        claude.write_text(
            "# CLAUDE.md\n\n## 强制规则\n\n"
            + first_line + "\n" + duplicate_line + "\n",
            encoding="utf-8",
        )
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            rc.run_apply(self.root, _intents(no_interrupt=True), report)
        section = claude.read_text(encoding="utf-8")
        self.assertEqual(section.count("language.md"), 3)
        self.assertIn(first_line, section.splitlines())
        self.assertIn(duplicate_line, section.splitlines())
        self.assertIn("- **必须使用中文回答** → 详见 `.claude/rules/language.md`", section.splitlines())


class TestNormalizeMandatoryRulesLegacy(unittest.TestCase):
    """迁移自 _ensure_summary_lines 的规则 2/6 回归断言。"""

    def _base_rules_section(self, drop_lines=()):
        """构造一个含规则 1/3/4/5/7 但缺规则 2/6 的 ## 强制规则 章节（CLAUDE.md 风格）。"""
        lines = [
            "# CLAUDE.md",
            "",
            "说明",
            "",
            "## 强制规则",
            "",
            "> **🔴 必须遵守 - 无例外**",
            "",
            "### 1. 语言规则",
            "- **必须使用中文回答** → 详见 `.claude/rules/language.md`",
            "",
            "### 3. 文档存储规则",
            "- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`",
            "",
            "### 4. Markdown 格式规则",
            "- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`",
            "",
            "### 5. MCP Server 使用规则",
            "- **各 MCP 工具的使用规范** → 详见 `.claude/rules/mcp-servers.md`",
            "",
            "### 7. 代码阅读规则",
            "- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`",
            "",
        ]
        return "\n".join(lines)

    def test_missing_rule2_and_rule6_are_added_claude_noncoding(self):
        """ut-ensure_summary-missing-rule2-rule6 / Important 1（CLAUDE.md 非 Coding：补回规则 2 非必要 + 规则 6 块）"""
        text = self._base_rules_section()
        out = rc._normalize_mandatory_rules(text, "CLAUDE.md", "non-coding", set())[0]
        # 规则 2（非 Coding 文本）被补回
        self.assertIn(rc.RULE2_TEXT_NONCODING, out)
        self.assertNotIn(rc.RULE2_TEXT_CODING, out)
        # 规则 6 多行块被补回（至少首行 + 末行）
        self.assertIn("### 6. 项目个性化规则", out)
        self.assertIn("- 详见 `cadence/project-rules/README.md`", out)

    def test_rule6_restored_when_only_standard_reference_block_remains(self):
        """回归：标准引用块的 cadence/project-rules/ 路径不应伪装成规则 6 正文。"""
        text = (
            "# CLAUDE.md\n\n## 强制规则\n\n"
            "> **🔴 必须遵守 - 无例外**\n"
            "> 详细规则见 `.claude/rules/` 目录下的各规则文件。\n"
            "> 用户自定义规则见 `cadence/project-rules/` 目录。\n\n"
            "### 1. 语言规则\n"
            "- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n\n"
            "### 2. 代码使用规则\n" + rc.RULE2_TEXT_NONCODING + "\n\n"
            "### 3. 文档存储规则\n"
            "- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`\n\n"
            "### 4. Markdown 格式规则\n"
            "- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`\n\n"
            "### 5. MCP Server 使用规则\n"
            "- **各 MCP 工具的使用规范** → 详见 `.claude/rules/mcp-servers.md`\n\n"
            "### 7. 代码阅读规则\n"
            "- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`\n"
        )
        out = rc._normalize_mandatory_rules(text, "CLAUDE.md", "non-coding", set())[0]
        self.assertIn("### 6. 项目个性化规则", out)

    def test_missing_rule2_coding_variant_added_for_coding_project(self):
        """ut-ensure_summary-rule2-coding / Important 1（Coding 项目补回规则 2 = 遵循 TDD）"""
        text = self._base_rules_section()
        out = rc._normalize_mandatory_rules(text, "CLAUDE.md", "coding", set())[0]
        self.assertIn(rc.RULE2_TEXT_CODING, out)
        self.assertNotIn(rc.RULE2_TEXT_NONCODING, out)

    def test_complete_section_unchanged(self):
        """ut-ensure_summary-complete-unchanged / Important 1（7 类摘要齐全则不动）"""
        # BASE_CLAUDE_MD 本身含 7 条摘要 → 不应改动
        out = rc._normalize_mandatory_rules(rc.BASE_CLAUDE_MD, "CLAUDE.md", "non-coding", set())[0]
        self.assertEqual(out, rc.BASE_CLAUDE_MD)

    def test_rule6_heading_is_canonical_for_both_entries(self):
        """规则 6 标题由权威清单统一渲染，入口差异仅保留在正文。"""
        for entry_name, base in (("CLAUDE.md", rc.BASE_CLAUDE_MD), ("AGENTS.md", rc.BASE_AGENTS_MD)):
            with self.subTest(entry_name=entry_name):
                out, _ = rc._normalize_mandatory_rules(base, entry_name, "non-coding", set())
                self.assertEqual(out.count("### 6. 项目个性化规则"), 1)
                self.assertNotIn("### 6. 项目个性化规则（强制规则）", out)

    def test_multi_marker_dedup_recomputes_missing_from_result(self):
        """含多个 marker 的用户行保留，同时补回规范条目。"""
        combined_line = "- **组合引用** language.md + code-usage.md"
        text = rc.BASE_CLAUDE_MD.replace(rc.RULE2_TEXT_NONCODING, combined_line)
        out = rc._normalize_mandatory_rules(text, "CLAUDE.md", "non-coding", set())[0]
        self.assertIn(combined_line, out.splitlines())
        self.assertIn(rc.RULE2_TEXT_NONCODING, out.splitlines())
        self.assertEqual(out.count("code-usage.md"), 2)

    def test_agents_rule6_block_variant(self):
        """ut-ensure_summary-agents-rule6 / Important 1（AGENTS.md 规则 6 块文本与 CLAUDE.md 不同）"""
        # 构造 AGENTS.md 风格、缺规则 6 的章节
        text = (
            "# AGENTS.md\n\n说明\n\n## 强制规则\n\n"
            "### 1. 语言规则\n- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n\n"
            "### 2. 代码使用规则\n" + rc.RULE2_TEXT_NONCODING + "\n\n"
            "### 3. 文档存储规则\n- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`\n\n"
            "### 4. Markdown 格式规则\n- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`\n\n"
            "### 5. MCP Server 使用规则\n- **各 MCP 工具及相关自动化工具的使用必须遵循项目规范** → 详见 `.claude/rules/mcp-servers.md`\n\n"
            "### 7. 代码阅读规则\n- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`\n"
        )
        out = rc._normalize_mandatory_rules(text, "AGENTS.md", "non-coding", set())[0]
        self.assertIn("### 6. 项目个性化规则\n", out)
        self.assertIn("- **禁止修改 `.claude/rules/` 下的 7 个框架规则文件**", out)


KB_AGENTS = "# KB\n\nEnglish knowledge base content.\n\n## NOTES\n\n- keep me\n"


class TestNormalizeMandatoryRules(unittest.TestCase):
    def _norm(self, text, entry="AGENTS.md", ptype="non-coding", files=set()):
        return rc._normalize_mandatory_rules(text, entry, ptype, files)

    def test_create_section_when_missing(self):
        """ut-norm-create：无章节时创建（全局顺序在 Task 5 集成验证）。"""
        out, warns = self._norm(KB_AGENTS)
        self.assertIn("## 强制规则", out)
        self.assertIn("### 1. 语言规则", out)
        self.assertIn("### 7. 代码阅读规则", out)
        self.assertIn("English knowledge base content.", out)

    def test_serena_removed(self):
        """ut-norm-retired：退役清单命中删除。"""
        text = "## 强制规则\n\n### 5. Serena 使用规则\n- **禁止分析 .git 目录** → 详见 `.claude/rules/serena-usage.md`\n"
        out, _ = self._norm(text, "CLAUDE.md")
        self.assertNotIn("serena-usage.md", out)
        self.assertNotIn("Serena", out)

    def test_forward_reference_kept(self):
        """ut-norm-forward-ref：未在退役清单的不存在文件引用按用户内容保留。"""
        text = "## 强制规则\n\n### 9. 自定义规则\n- **我的规则** → 详见 `.claude/rules/my-future.md`\n"
        out, warns = self._norm(text)
        self.assertIn("my-future.md", out)
        self.assertTrue(any(w["code"] == "USER_LINES_KEPT" for w in warns))

    def test_renumber_1_to_9(self):
        """ut-norm-renumber：1-9 错乱重排为权威 1-7。"""
        text = ("## 强制规则\n\n### 5. Serena 使用规则\n- x `.claude/rules/serena-usage.md`\n"
                "### 1. 语言规则\n- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n")
        out, _ = self._norm(text, "CLAUDE.md", "coding", set())
        self.assertIn("### 1. 语言规则", out)
        self.assertIn("### 2. 代码使用规则", out)
        self.assertIn("遵循 TDD", out)
        self.assertNotIn("### 8.", out)

    def test_dedup_same_ref(self):
        """ut-norm-user-ref：用户重复引用行保留，规范条目同时存在。"""
        text = ("## 强制规则\n\n- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n"
                "- 重复行 `.claude/rules/language.md`\n")
        out, _ = self._norm(text)
        self.assertEqual(out.count("language.md"), 2)
        self.assertIn("- 重复行 `.claude/rules/language.md`", out)

    def test_idempotent(self):
        """ut-norm-idempotent：二次运行逐字不变。"""
        once, _ = self._norm(KB_AGENTS)
        twice, warns2 = self._norm(once)
        self.assertEqual(once, twice)

    def test_idempotent_preserves_user_line_adjacent_to_canonical_h3(self):
        """ut-norm-idempotent-adjacent：权威 H3 尾部用户行不可在第二次收敛时丢失。"""
        text = (
            "## 强制规则\n\n"
            "### 7. 代码阅读规则\n"
            "- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`\n\n"
            "> **必须遵守 - 无例外**\n"
            "### 7. Playwright CLI 使用规则\n"
            "- **浏览器自动化工具必须遵循项目规范** → 详见 `.claude/rules/playwright.md`\n"
        )
        once, _ = self._norm(text)
        twice, _ = self._norm(once)
        self.assertEqual(once, twice)
        self.assertIn("> **必须遵守 - 无例外**", twice)

    def test_rule2_coding_switch(self):
        """ut-norm-rule2：规则 2 按 project_type 选文案。"""
        text = "## 强制规则\n\n- **非必要不编写代码** → 详见 `.claude/rules/code-usage.md`\n"
        out, _ = self._norm(text, "CLAUDE.md", "coding", set())
        self.assertIn("遵循 TDD", out)
        self.assertNotIn("非必要不编写代码", out)

    def test_playwright_included_when_file_exists(self):
        """ut-norm-playwright：条件项。"""
        out, _ = self._norm(KB_AGENTS, files={"playwright.md"})
        self.assertIn("Playwright", out)
        out2, _ = self._norm(KB_AGENTS)
        self.assertNotIn("Playwright", out2)

    def test_user_h3_block_moved_as_whole(self):
        """ut-norm-user-h3：用户 H3 小节整块保留，不拆散。"""
        text = ("## 强制规则\n\n### 1. 语言规则\n- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n"
                "### 我的自定义小节\n正文第一行\n正文第二行\n")
        out, warns = self._norm(text)
        idx_custom = out.index("### 我的自定义小节")
        idx_rule7 = out.index("### 7. 代码阅读规则")
        self.assertLess(idx_custom, idx_rule7)
        self.assertIn("正文第一行\n正文第二行", out)

    def test_orphan_rule6_outside_section_warns(self):
        """ut-norm-orphan-rule6：章节外孤立规则 6 H2 保留 + ORPHAN_RULE6。"""
        text = ("## 强制规则\n\n- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n\n"
                "## 项目个性化规则（强制规则）\n\n- 旧文案\n")
        out, warns = self._norm(text)
        self.assertIn("## 项目个性化规则（强制规则）", out)
        self.assertTrue(any(w["code"] == "ORPHAN_RULE6" for w in warns))

    def test_duplicate_h2_only_first_normalized(self):
        """ut-norm-dup-h2：多个 ## 强制规则 仅规范化首个 + DUPLICATE_H2。"""
        text = "## 强制规则\n\n- x `.claude/rules/language.md`\n\n## 强制规则\n\n- 旧 `.claude/rules/serena-usage.md`\n"
        out, warns = self._norm(text)
        self.assertTrue(any(w["code"] == "DUPLICATE_H2" for w in warns))
        self.assertEqual(out.count("## 强制规则"), 2)
        self.assertIn("serena-usage.md", out.split("## 强制规则")[2])

    def test_rule6_old_wording_replaced(self):
        """ut-norm-rule6-old：旧 CLAUDE/AGENTS 规则 6 文案识别并替换为权威块。"""
        old = "## 强制规则\n\n### 6. 项目个性化规则（强制规则）\n- **用户自定义规则只能存放在 `cadence/project-rules/` 目录**\n- 禁止在 `rules/` 目录中添加用户自定义规则\n- 详见 `cadence/project-rules/README.md`\n"
        out, _ = self._norm(old, "CLAUDE.md")
        self.assertIn("### 6. 项目个性化规则", out)
        self.assertNotIn("（强制规则）", out.split("## 强制规则")[1])

    def test_rule2_text_outside_section_untouched(self):
        """ut-norm-outside-rule2：章节外规则 2 旧文案不被修改。"""
        text = "## 强制规则\n\n- x `.claude/rules/language.md`\n\n## 笔记\n\n遵循 TDD 和代码规范 是我的座右铭\n"
        out, _ = self._norm(text, "CLAUDE.md", "non-coding", set())
        self.assertIn("遵循 TDD 和代码规范 是我的座右铭", out)

    def test_empty_retired_list_no_deletion(self):
        """ut-norm-retired-empty：退役清单为空时无删除。"""
        with mock.patch.object(rc, "RETIRED_RULE_FILES", []):
            text = "## 强制规则\n\n- x `.claude/rules/serena-usage.md`\n"
            out, _ = self._norm(text)
            self.assertIn("serena-usage.md", out)

    def test_claude_agents_wording_differs(self):
        """ut-norm-wording：MCP/规则 6 双入口文案差异。"""
        out_c, _ = self._norm(KB_AGENTS, "CLAUDE.md")
        out_a, _ = self._norm(KB_AGENTS, "AGENTS.md")
        self.assertIn("各 MCP 工具的使用规范", out_c)
        self.assertIn("各 MCP 工具及相关自动化工具的使用必须遵循项目规范", out_a)


class TestEnsureGitignoreLine(unittest.TestCase):
    """ensure_gitignore_line 行级幂等（grep -qxF 等价）：
    已含整行→skipped；未含或不存在→added（创建/追加 comment+line）。
    """

    def setUp(self):
        self._tmpdirs = []

    def tearDown(self):
        import shutil
        for d in self._tmpdirs:
            shutil.rmtree(d, ignore_errors=True)

    def _mkroot(self):
        d = tempfile.mkdtemp()
        self._tmpdirs.append(d)
        return Path(d)

    def test_adds_line_when_gitignore_absent(self):
        """ut-gitignore-create / S7-02（.gitignore 不存在→创建含 comment+line）"""
        root = self._mkroot()
        status = rc.ensure_gitignore_line(root, "cadence/", "# Cadence 产物目录")
        self.assertEqual(status, "added")
        gi = (root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("# Cadence 产物目录", gi)
        self.assertIn("cadence/", gi)

    def test_skipped_when_exact_line_exists(self):
        """ut-gitignore-idempotent-exact / S7-02（整行精确匹配→skipped，幂等）"""
        root = self._mkroot()
        rc.ensure_gitignore_line(root, "cadence/", "# Cadence 产物目录")
        status2 = rc.ensure_gitignore_line(root, "cadence/", "# Cadence 产物目录")
        self.assertEqual(status2, "skipped")
        # 内容不重复（只有一个 cadence/ 行）
        gi = (root / ".gitignore").read_text(encoding="utf-8")
        self.assertEqual(gi.count("cadence/"), 1)

    def test_added_when_line_is_substring_only(self):
        """ut-gitignore-qxf-semantics / S7-02（grep -qxF 语义：仅作为子串/前缀不算匹配→added）

        例：已有 `cadence/foo` 不会让 `cadence/` 判为已存在；整行必须精确相等。
        """
        root = self._mkroot()
        (root / ".gitignore").write_text("cadence/foo\n", encoding="utf-8")
        status = rc.ensure_gitignore_line(root, "cadence/", "# Cadence 产物目录")
        self.assertEqual(status, "added")
        gi = (root / ".gitignore").read_text(encoding="utf-8")
        # 两行都保留：原 cadence/foo 与新增 cadence/（grep -qxF 语义下二者不同）
        self.assertIn("cadence/foo", gi)
        # 整行精确为 cadence/ 的行恰一条（不计 cadence/foo 这种子串行）
        exact = [ln for ln in gi.splitlines() if ln == "cadence/"]
        self.assertEqual(len(exact), 1)


class TestComputePlanFinalReview(unittest.TestCase):
    """终审修复回归：C-1 recommendation 保守默认；I-2 L0 insert/upgrade 确定性动作。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"
        self.rules_root = self.refs / "rules"
        self.openspec_yaml = self.refs / "openspec" / "config.yaml"
        # 隔离 locate_templates 的真实 HOME 三级搜索，固定指向 skill 自带 references
        patcher = mock.patch.object(
            rc, "locate_templates", return_value=(self.rules_root, self.openspec_yaml)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _conflicts_by_id(self, plan):
        return {c["conflict_id"]: c for c in plan.get("conflicts", [])}

    def test_managed_drift_produces_no_conflicts(self):
        """ut-compute-plan-managed-no-conflict / 契约「当前无活跃冲突类型」
        （s3 普通 drift / s3 L1 / s4 L0 drift / s7 rules.apply 均不产冲突条目，
        资产以确定性动作 + 备份需求表达）"""
        rules_dir = self.root / ".claude" / "rules"
        rules_dir.mkdir(parents=True)
        (rules_dir / "language.md").write_text("本地漂移\n", encoding="utf-8")
        (rules_dir / rc.L1_RULE_FILENAME).write_text("L1 本地漂移\n", encoding="utf-8")
        (self.root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n" + V2_START + "\n漂移\n" + V2_END + "\n", encoding="utf-8"
        )
        (self.root / "AGENTS.md").write_text("# AGENTS.md\n无标记\n", encoding="utf-8")
        (self.root / "openspec").mkdir()
        (self.root / "openspec" / "config.yaml").write_text(
            "schema: spec-driven\nrules:\n  apply:\n    - x\n", encoding="utf-8"
        )
        plan = rc.compute_plan(self.root, _intents())
        conflicts = self._conflicts_by_id(plan)
        # 四类受管 drift 均不产决策冲突
        self.assertFalse(
            any(cid.startswith(("s3:", "s4:", "s7:")) for cid in conflicts),
            f"不应再有冲突条目: {list(conflicts)}",
        )
        # 资产以确定性动作 + 备份需求表达
        s3_assets = {a["path"]: a for a in plan["steps"][rc.STEP_RULES_FILES]["assets"]}
        self.assertEqual(s3_assets[".claude/rules/language.md"]["action"], "replace")
        self.assertTrue(s3_assets[".claude/rules/language.md"]["backup_needed"])
        self.assertEqual(
            s3_assets[f".claude/rules/{rc.L1_RULE_FILENAME}"]["action"], "replace"
        )
        s4_assets = {a["path"]: a for a in plan["steps"][rc.STEP_ENTRY_FILES]["assets"]}
        self.assertEqual(s4_assets["CLAUDE.md"]["action"], "replace")
        self.assertTrue(s4_assets["CLAUDE.md"]["backup_needed"])
        s7_assets = {
            a["path"]: a for a in plan["steps"][rc.STEP_OPENSPEC_CONFIG]["assets"]
        }
        self.assertEqual(s7_assets["openspec/config.yaml"]["action"], "remove-apply")
        self.assertTrue(s7_assets["openspec/config.yaml"]["backup_needed"])

    def test_insert_is_deterministic_action_not_conflict(self):
        """ut-compute_plan-l0-insert-deterministic / 终审 I-2 + L0-05
        （无 L0 标记 → insert 确定性动作：不产冲突、不要求备份）"""
        (self.root / "CLAUDE.md").write_text("# CLAUDE.md\n\n用户内容\n", encoding="utf-8")
        (self.root / "AGENTS.md").write_text("# AGENTS.md\n\n用户内容\n", encoding="utf-8")
        plan = rc.compute_plan(self.root, _intents())
        conflicts = self._conflicts_by_id(plan)
        self.assertNotIn("s4:CLAUDE.md", conflicts)
        self.assertNotIn("s4:AGENTS.md", conflicts)
        assets = {
            a["path"]: a for a in plan["steps"][rc.STEP_ENTRY_FILES]["assets"]
        }
        self.assertEqual(assets["CLAUDE.md"]["action"], "insert")
        self.assertEqual(assets["CLAUDE.md"]["backup_needed"], True)
        self.assertIn(self.root / "CLAUDE.md", plan["backup_needs"])

    def test_upgrade_is_deterministic_action_with_backup(self):
        """ut-compute_plan-l0-upgrade-deterministic / 终审 I-2 + L0-04
        （旧版标记成对 → upgrade 确定性动作：不产冲突、纳入备份屏障）"""
        (self.root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n" + V0_START + "\n旧版\n" + V0_END + "\n", encoding="utf-8"
        )
        plan = rc.compute_plan(self.root, _intents())
        conflicts = self._conflicts_by_id(plan)
        self.assertNotIn("s4:CLAUDE.md", conflicts)
        assets = {
            a["path"]: a for a in plan["steps"][rc.STEP_ENTRY_FILES]["assets"]
        }
        self.assertEqual(assets["CLAUDE.md"]["action"], "upgrade")
        self.assertEqual(assets["CLAUDE.md"]["backup_needed"], True)
        self.assertIn(self.root / "CLAUDE.md", plan["backup_needs"])

    def test_duplicate_current_blocks_are_deterministic_not_conflicts(self):
        """ut-compute-plan-l0-dedup：重复 v2 块必须直接归并，普通模式不要求决策。"""
        duplicate = L0_SOURCE + "\n\n## 用户章节\nx\n\n" + L0_SOURCE
        (self.root / "CLAUDE.md").write_text(duplicate, encoding="utf-8")
        plan = rc.compute_plan(self.root, _intents())
        conflicts = self._conflicts_by_id(plan)
        self.assertNotIn("s4:CLAUDE.md", conflicts)
        asset = next(
            a for a in plan["steps"][rc.STEP_ENTRY_FILES]["assets"]
            if a["path"] == "CLAUDE.md"
        )
        self.assertEqual(asset["action"], "dedup")
        self.assertTrue(asset["backup_needed"])
        self.assertIn(self.root / "CLAUDE.md", plan["backup_needs"])

    def test_l0_drift_is_deterministic_action_not_conflict(self):
        """ut-compute_plan-l0-drift-deterministic / 契约「当前无活跃冲突类型」
        （drift/broken 不产 decision 冲突，以 replace 确定性动作 + 备份屏障表达）"""
        (self.root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n" + V2_START + "\n漂移\n" + V2_END + "\n", encoding="utf-8"
        )
        plan = rc.compute_plan(self.root, _intents())
        conflicts = self._conflicts_by_id(plan)
        self.assertNotIn("s4:CLAUDE.md", conflicts)
        asset = next(
            a for a in plan["steps"][rc.STEP_ENTRY_FILES]["assets"]
            if a["path"] == "CLAUDE.md"
        )
        self.assertEqual(asset["action"], "replace")
        self.assertTrue(asset["backup_needed"])
        self.assertIn(self.root / "CLAUDE.md", plan["backup_needs"])

    def test_step_s4_insert_executes_in_normal_mode_without_decisions(self):
        """ut-step_s4-insert-normal-executes / 终审 I-2 + L0-05
        （普通模式无 decisions：insert 确定性执行，L0 插入且用户内容保留）"""
        entry = self.root / "CLAUDE.md"
        entry.write_text("# CLAUDE.md\n\n用户自定义内容\n", encoding="utf-8")
        plan = {
            "project_type": "non-coding",
            "templates": {"rules_root": str(self.rules_root)},
            "decisions_map": {},
            "steps": {
                rc.STEP_ENTRY_FILES: {
                    "name": rc.STEP_ENTRY_FILES, "status": "ok",
                    "assets": [{
                        "path": "CLAUDE.md", "action": "insert",
                        "conflict": "insert", "backup_needed": False,
                    }],
                }
            },
        }
        rc.step_s4_entry_files(self.root, _intents(), plan, {})
        text = entry.read_text(encoding="utf-8")
        self.assertIn(rc.L0_BEGIN, text)
        self.assertIn("用户自定义内容", text)


class TestStepS8BinaryMissing(unittest.TestCase):
    """终审 C-2：codegraph 二进制缺失 → install 失败降级路径（CS-07），不 crashed。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_binary_missing_degraded_with_dual_configs(self):
        """ut-step_s8-binary-missing-degraded / 终审 C-2 + CS-07
        （subprocess 抛 FileNotFoundError → overall=degraded + 双配置补齐 + note，不抛错）"""
        plan = {"project_type": "coding"}
        report = {"overall": "ok", "steps": []}
        with mock.patch.object(
            rc.subprocess, "run", side_effect=FileNotFoundError("codegraph")
        ):
            rc.step_s8_codegraph(self.root, _intents(no_interrupt=True), plan, report)
        self.assertEqual(report["overall"], "degraded")
        self.assertTrue((self.root / ".mcp.json").is_file())
        self.assertTrue((self.root / ".codex" / "config.toml").is_file())
        step = next(s for s in report["steps"] if s["name"] == rc.STEP_CODEGRAPH)
        self.assertEqual(step["status"], "degraded")
        self.assertIn("codegraph", step["reason"])
        self.assertIn("elapsed_ms", step)


class TestFailureSchemaFinalReview(unittest.TestCase):
    """终审 I-4：overall 收敛 ok/degraded/fail；failure.file 从异常上下文提取。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"

    def test_extract_failure_file_from_message(self):
        """ut-extract-failure-file-message / 终审 I-4（从异常消息提取受管文件路径）"""
        exc = rc.PublishError("openspec/config.yaml unparseable，无法无损规范化")
        self.assertEqual(
            rc._extract_failure_file(exc, "s7_openspec_config"), "openspec/config.yaml"
        )
        exc2 = rc.PublishError("原子写入失败：.claude/rules/language.md（mock）")
        self.assertEqual(
            rc._extract_failure_file(exc2, "s3_rules_files"), ".claude/rules/language.md"
        )

    def test_extract_failure_file_fallbacks(self):
        """ut-extract-failure-file-fallback / 终审 I-4（属性优先；兑底步骤标识，不为 None）"""
        exc = OSError("disk error")
        exc.filename = "CLAUDE.md"
        self.assertEqual(rc._extract_failure_file(exc, None), "CLAUDE.md")
        # 无属性、无已知路径 → 兑底为步骤标识
        self.assertEqual(
            rc._extract_failure_file(Exception("boom"), "s2_locate_templates"),
            "s2_locate_templates",
        )
        self.assertIsNotNone(rc._extract_failure_file(Exception("boom"), None))

    def test_run_apply_exception_lands_fail_with_file(self):
        """ut-run_apply-fail-schema / 终审 I-4
        （执行异常 → overall=fail（非 crashed）+ failure.file 非 None 且为实际文件）"""
        rules_root = self.refs / "rules"
        openspec_yaml = self.refs / "openspec" / "config.yaml"
        report = rc.build_report("no-interrupt", self.root)

        def _boom(root, intents, plan, report):
            raise rc.PublishError("原子写入失败：.claude/rules/language.md（mock）")

        patched_funcs = dict(rc.STEP_FUNCS)
        patched_funcs[rc.STEP_RULES_FILES] = _boom
        with mock.patch.object(
            rc, "locate_templates", return_value=(rules_root, openspec_yaml)
        ), mock.patch.dict(rc.STEP_FUNCS, patched_funcs, clear=True):
            code = rc.run_apply(self.root, _intents(no_interrupt=True), report)
        self.assertEqual(code, 1)
        self.assertIn(report["overall"], ("ok", "degraded", "fail"))
        self.assertEqual(report["overall"], "fail")
        self.assertEqual(report["failure"]["file"], ".claude/rules/language.md")
        self.assertTrue(report["failure"]["reason"])
        self.assertTrue(report["failure"]["recovery"])


class TestS8EnsureMcpConfigs(unittest.TestCase):
    """codex 终审 C2：.mcp.json 重写前必须备份（含无效 JSON），备份失败即终止。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_invalid_mcpjson_backed_up_before_rewrite(self):
        """无效 .mcp.json → 先备份，保持原文件不重建，整体 degraded。"""
        mcp = self.root / ".mcp.json"
        mcp.write_text("{invalid json\n", encoding="utf-8")
        report = {"backups": []}
        actions: list = []
        rc._s8_ensure_mcp_configs(self.root, report, actions)
        backups = list(
            (self.root / "cadence" / "legacy").glob("*/.mcp.json")
        )
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{invalid json\n")
        self.assertEqual(mcp.read_text(encoding="utf-8"), "{invalid json\n")
        self.assertEqual(report["overall"], "degraded")
        self.assertTrue(any(
            w.get("code") == "UNIT_UNPARSEABLE"
            for w in report.get("warnings", [])
        ))
        self.assertEqual(report["backups"][0]["file"], str(mcp))
        self.assertEqual(report["backups"][0]["backup"], str(backups[0]))

    def test_valid_mcpjson_without_codegraph_backed_up_before_merge(self):
        """ut-s8-mcpjson-valid-backup / codex 终审 C2
        （有效但缺 codegraph 的 .mcp.json → 合并重写前同样备份，其他 server 保留）"""
        mcp = self.root / ".mcp.json"
        mcp.write_text(
            '{ "mcpServers": { "other": { "command": "other" } } }\n',
            encoding="utf-8",
        )
        report = {"backups": []}
        rc._s8_ensure_mcp_configs(self.root, report, [])
        backups = list(
            (self.root / "cadence" / "legacy").glob("*/.mcp.json")
        )
        self.assertEqual(len(backups), 1)
        doc = json.loads(mcp.read_text(encoding="utf-8"))
        self.assertIn("codegraph", doc["mcpServers"])
        self.assertIn("other", doc["mcpServers"])

    def test_missing_mcpjson_created_without_backup(self):
        """ut-s8-mcpjson-create-no-backup / codex 终审 C2（.mcp.json 不存在 → 原子创建，无原文件不备份）"""
        report = {"backups": []}
        rc._s8_ensure_mcp_configs(self.root, report, [])
        self.assertTrue((self.root / ".mcp.json").is_file())
        self.assertEqual(
            list((self.root / "cadence" / "legacy").glob("*/.mcp.json")), []
        )
        self.assertEqual(report["backups"], [])


class TestFilterBackupNeeds(unittest.TestCase):
    """codex 终审 I3：备份屏障只收集真实写入需求（keep 决策与幂等不备份）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"

    def _plan(self, s3_assets=None, s4_assets=None, s7_assets=None, decisions=None):
        return {
            "templates": {
                "rules_root": str(self.refs / "rules"),
                "openspec_yaml": str(self.refs / "openspec" / "config.yaml"),
            },
            "decisions_map": decisions or {},
            "backup_needs": [],
            "steps": {
                rc.STEP_RULES_FILES: {"assets": s3_assets or []},
                rc.STEP_ENTRY_FILES: {"assets": s4_assets or []},
                rc.STEP_OPENSPEC_CONFIG: {"assets": s7_assets or []},
            },
        }

    def test_s3_drift_always_backed_up(self):
        """ut-filter-backup-s3-drift / 契约（drift 两模式均写入 → 均备份，与决策无关）"""
        target = self.root / ".claude" / "rules" / "language.md"
        plan = self._plan(
            s3_assets=[{
                "path": ".claude/rules/language.md", "action": "replace",
                "conflict": "drift", "backup_needed": True,
            }],
        )
        plan["backup_needs"] = [target]
        self.assertEqual(rc._filter_backup_needs(plan, _intents(), self.root), [target])
        self.assertEqual(
            rc._filter_backup_needs(plan, _intents(no_interrupt=True), self.root),
            [target],
        )

    def test_s7_idempotent_merge_not_backed_up(self):
        """ut-filter-backup-s7-idempotent / codex 终审 I3（候选==现状 → 零备份；候选有差异 → 备份）"""
        config = self.root / "openspec" / "config.yaml"
        config.parent.mkdir(parents=True)
        tpl = (self.refs / "openspec" / "config.yaml").read_text(encoding="utf-8")
        merged, _ = rc.merge_yaml(tpl, "")
        config.write_text(merged, encoding="utf-8")
        plan = self._plan(s7_assets=[{
            "path": "openspec/config.yaml", "action": "merge",
            "conflict": None, "backup_needed": True,
        }])
        plan["backup_needs"] = [config]
        self.assertEqual(
            rc._filter_backup_needs(plan, _intents(no_interrupt=True), self.root), [],
        )
        # 候选确有差异 → 保留备份需求
        config.write_text("schema: spec-driven\ncontext: |\n  custom\n", encoding="utf-8")
        self.assertEqual(
            rc._filter_backup_needs(plan, _intents(no_interrupt=True), self.root),
            [config],
        )

    def test_s7_remove_apply_always_backed_up(self):
        """ut-filter-backup-s7-remove-apply / 契约（移除禁用键两模式均写入 → 均备份）"""
        config = self.root / "openspec" / "config.yaml"
        config.parent.mkdir(parents=True)
        config.write_text(
            "schema: spec-driven\nrules:\n  apply:\n    - x\n", encoding="utf-8",
        )
        plan = self._plan(s7_assets=[{
            "path": "openspec/config.yaml", "action": "remove-apply",
            "conflict": {"kind": "rules.apply"}, "backup_needed": True,
        }])
        plan["backup_needs"] = [config]
        self.assertEqual(rc._filter_backup_needs(plan, _intents(), self.root), [config])
        self.assertEqual(
            rc._filter_backup_needs(plan, _intents(no_interrupt=True), self.root),
            [config],
        )

    def test_s7_replace_always_backed_up(self):
        """ut-filter-backup-s7-replace / 契约（模板整体替换两模式均写入 → 均备份）"""
        config = self.root / "openspec" / "config.yaml"
        config.parent.mkdir(parents=True)
        config.write_text("schema: [1]\n", encoding="utf-8")
        plan = self._plan(s7_assets=[{
            "path": "openspec/config.yaml", "action": "replace",
            "conflict": {"kind": "structure", "fields": ["schema"]},
            "backup_needed": True,
        }])
        plan["backup_needs"] = [config]
        self.assertEqual(rc._filter_backup_needs(plan, _intents(), self.root), [config])
        self.assertEqual(
            rc._filter_backup_needs(plan, _intents(no_interrupt=True), self.root),
            [config],
        )

    def test_s4_upgrade_and_drift_always_backed_up(self):
        """ut-filter-backup-s4-states / 契约（upgrade/drift 两模式均写入 → 均备份，与决策无关）"""
        entry = self.root / "CLAUDE.md"
        plan = self._plan(s4_assets=[{
            "path": "CLAUDE.md", "action": "upgrade",
            "conflict": "upgrade", "backup_needed": True,
        }])
        plan["backup_needs"] = [entry]
        self.assertEqual(rc._filter_backup_needs(plan, _intents(), self.root), [entry])
        plan2 = self._plan(s4_assets=[{
            "path": "CLAUDE.md", "action": "replace",
            "conflict": "drift", "backup_needed": True,
        }])
        plan2["backup_needs"] = [entry]
        self.assertEqual(rc._filter_backup_needs(plan2, _intents(), self.root), [entry])
        self.assertEqual(
            rc._filter_backup_needs(plan2, _intents(no_interrupt=True), self.root),
            [entry],
        )

    def test_unmatched_target_conservatively_kept(self):
        """ut-filter-backup-unmatched / codex 终审 I3（无法归属的备份需求保守保留，不放宽屏障）"""
        stray = self.root / "stray.txt"
        plan = self._plan()
        plan["backup_needs"] = [stray]
        self.assertEqual(rc._filter_backup_needs(plan, _intents(), self.root), [stray])


class TestFinalProjectTypeTwoModeRules(unittest.TestCase):
    """ut-final-project-type / IA-02 重构（codex 五轮）

    用户裁决的项目类型规则（删除 s1:project-type-conflict 后的唯一确定结果）：
      - no-interrupt：final = 检测结果（CLI --project-type 完全忽略）
      - 普通模式：检测 coding → coding（无论 CLI）；检测 non-coding + CLI coding → coding；
        检测 non-coding + CLI 不写或 non-coding → non-coding
    覆盖范围 = 两模式行表 + no-interrupt 忽略 CLI。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"

    def _coding_root(self):
        (self.root / "application").mkdir(exist_ok=True)
        (self.root / "application" / "app.py").write_text("x = 1\n")

    def _noncoding_root(self):
        (self.root / "README.md").write_text("docs only\n")

    def _compute(self, **intents_overrides):
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.refs / "rules", self.refs / "openspec" / "config.yaml"),
        ):
            return rc.compute_plan(self.root, _intents(**intents_overrides))

    # --- 行表 1：no-interrupt + 检测 non-coding + CLI coding → non-coding（CLI 被忽略）---
    def test_no_interrupt_ignores_cli_coding_when_detected_noncoding(self):
        self._noncoding_root()
        plan = self._compute(no_interrupt=True, project_type="coding")
        self.assertEqual(plan["project_type"], "non-coding")

    # --- 行表 2：no-interrupt + 检测 coding → coding（CLI 忽略，无论写什么）---
    def test_no_interrupt_detected_coding_ignores_cli_noncoding(self):
        self._coding_root()
        plan = self._compute(no_interrupt=True, project_type="non-coding")
        self.assertEqual(plan["project_type"], "coding")

    # --- 行表 3：普通模式 + 检测 non-coding + CLI coding → coding（CLI 提升）---
    def test_normal_cli_promotes_noncoding_to_coding(self):
        self._noncoding_root()
        plan = self._compute(no_interrupt=False, project_type="coding")
        self.assertEqual(plan["project_type"], "coding")

    # --- 行表 4：普通模式 + 检测 coding → coding（无论 CLI）---
    def test_normal_detected_coding_stays_coding(self):
        self._coding_root()
        plan = self._compute(no_interrupt=False, project_type="non-coding")
        self.assertEqual(plan["project_type"], "coding")

    # --- 行表 5：普通模式 + 检测 non-coding + 无 CLI → non-coding ---
    def test_normal_detected_noncoding_no_cli_stays_noncoding(self):
        self._noncoding_root()
        plan = self._compute(no_interrupt=False, project_type=None)
        self.assertEqual(plan["project_type"], "non-coding")

    # --- 行表 5b：普通模式 + 检测 non-coding + CLI non-coding → non-coding ---
    def test_normal_detected_noncoding_cli_noncoding_stays_noncoding(self):
        self._noncoding_root()
        plan = self._compute(no_interrupt=False, project_type="non-coding")
        self.assertEqual(plan["project_type"], "non-coding")

    # --- 连带：重构后 compute_plan 不再产 s1:project-type-conflict ---
    def test_compute_plan_no_s1_project_type_conflict(self):
        self._coding_root()
        for cli in (None, "coding", "non-coding"):
            for ni in (True, False):
                plan = self._compute(no_interrupt=ni, project_type=cli)
                ids = [c.get("conflict_id") for c in plan.get("conflicts", [])]
                self.assertNotIn("s1:project-type-conflict", ids)


class TestReportCompleteness(unittest.TestCase):
    """codex 终审 I4：报告 conflicts 含 allowed_decisions；S1-S7 真实计时。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"

    def test_sync_plan_conflicts_include_allowed_decisions(self):
        """ut-report-conflicts-allowed-decisions / codex 终审 I4
        （报告顶层 conflicts 含 allowed_decisions，供 Agent 生成 decisions）"""
        plan = {
            "project_type": "non-coding",
            "steps": {},
            "conflicts": [{
                "conflict_id": "s3:.claude/rules/language.md",
                "asset": ".claude/rules/language.md",
                "state": "drift",
                "allowed_decisions": ["replace", "keep"],
                "question": "q", "recommendation": "keep",
            }],
        }
        report: dict = {}
        rc._sync_plan_to_report(plan, report, _intents())
        self.assertEqual(
            report["conflicts"][0]["allowed_decisions"], ["replace", "keep"],
        )

    def test_compute_plan_steps_have_real_elapsed(self):
        """ut-compute-plan-real-elapsed / codex 终审 I4
        （S1-S7 以 time.monotonic() 真实计时；单调时钟递进时各步 elapsed_ms>0）"""
        ticks = iter(range(0, 1000000, 5))
        with mock.patch.object(
            rc.time, "monotonic", side_effect=lambda: next(ticks) / 1000.0
        ), mock.patch.object(
            rc, "locate_templates",
            return_value=(self.refs / "rules", self.refs / "openspec" / "config.yaml"),
        ):
            plan = rc.compute_plan(self.root, _intents())
        for name in (
            rc.STEP_DETECT, rc.STEP_TEMPLATES, rc.STEP_RULES_FILES,
            rc.STEP_ENTRY_FILES, rc.STEP_SCAFFOLD, rc.STEP_GITIGNORE,
            rc.STEP_OPENSPEC_CONFIG,
        ):
            step = plan["steps"][name]
            self.assertIsInstance(step["elapsed_ms"], int)
            self.assertGreater(step["elapsed_ms"], 0, f"{name} 未真实计时")


class TestValidateDecisionsDormant(unittest.TestCase):
    """决策机制休眠兜底：以合成冲突直接驱动 validate_decisions（当前无活跃冲突类型，
    机制保留供未来复用；未知/重复/过期仍失败关闭，default_keep 缺失不违规）。"""

    def _plan_with_conflict(self):
        return {"conflicts": [{
            "conflict_id": "sX:synthetic", "asset": "synthetic",
            "allowed_decisions": ["replace", "keep"],
            "recommendation": "keep", "default_keep": True,
        }]}

    def test_unknown_conflict_id_rejected(self):
        violations = rc.validate_decisions(
            self._plan_with_conflict(),
            [{"conflict_id": "sX:unknown", "decision": "keep"}],
        )
        self.assertTrue(any("未知" in v for v in violations))

    def test_duplicate_conflict_id_rejected(self):
        violations = rc.validate_decisions(
            self._plan_with_conflict(),
            [
                {"conflict_id": "sX:synthetic", "decision": "keep"},
                {"conflict_id": "sX:synthetic", "decision": "replace"},
            ],
        )
        self.assertTrue(any("重复" in v for v in violations))

    def test_stale_decision_rejected(self):
        violations = rc.validate_decisions(
            self._plan_with_conflict(),
            [{"conflict_id": "sX:synthetic", "decision": "keep-foreign-value"}],
        )
        self.assertTrue(any("过期" in v for v in violations))

    def test_missing_decision_default_keep_passes(self):
        self.assertEqual(rc.validate_decisions(self._plan_with_conflict(), []), [])


class TestTask6RegressionMatrix(unittest.TestCase):
    """Task 6：dry-run 字段、幂等与跨资产失败关闭回归矩阵。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir(parents=True)
        self.rules_root = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references"
            / "openspec"
            / "config.yaml"
        )

    def _apply(self, *, coding=False):
        report = rc.build_report("no-interrupt", self.root)
        patches = [
            mock.patch.object(
                rc,
                "locate_templates",
                return_value=(self.rules_root, self.openspec_yaml),
            )
        ]
        if coding:
            patches.append(
                mock.patch.object(
                    rc.subprocess, "run", return_value=mock.Mock(returncode=0)
                )
            )
        with patches[0]:
            if coding:
                with patches[1]:
                    code = rc.run_apply(
                        self.root, _intents(no_interrupt=True), report
                    )
            else:
                code = rc.run_apply(
                    self.root, _intents(no_interrupt=True), report
                )
        return code, report

    def _snapshot_files(self):
        return {
            str(path): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    @staticmethod
    def _snapshot_paths(root):
        if not root.exists():
            return set()
        return {str(path) for path in root.rglob("*")}

    def test_dry_run_drift_plan_no_conflict_replace_action(self):
        """drift 计划：两模式 dry-run 均无冲突条目，资产动作 replace + 备份需求"""
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "mcp-servers.md").write_text("drift", encoding="utf-8")
        for ni in (False, True):
            report = {}
            with mock.patch.object(
                rc, "locate_templates",
                return_value=(self.rules_root, self.openspec_yaml),
            ):
                code = rc.run_dry_run(
                    self.root, _intents(no_interrupt=ni), report
                )
            self.assertEqual(code, 0)
            self.assertFalse(
                any("mcp-servers" in c.get("conflict_id", "")
                    for c in report.get("conflicts", []))
            )
            step = next(
                s for s in report["steps"] if s["name"] == rc.STEP_RULES_FILES
            )
            asset = next(a for a in step["assets"] if "mcp-servers" in a["path"])
            self.assertEqual(asset["action"], "replace")
            self.assertTrue(asset["backup_needed"])

    def test_double_apply_idempotent(self):
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8"
        )
        code, report = self._apply(coding=True)
        self.assertEqual(code, 0, report.get("failure"))
        snapshot1 = self._snapshot_files()
        legacy_root = self.root / "cadence" / "legacy"
        legacy_paths1 = self._snapshot_paths(legacy_root)

        with mock.patch.object(
            rc, "atomic_write", wraps=rc.atomic_write
        ) as atomic_write_spy:
            code, report = self._apply(coding=True)

        self.assertEqual(code, 0, report.get("failure"))
        atomic_write_spy.assert_not_called()
        snapshot2 = self._snapshot_files()
        self.assertEqual(set(snapshot1), set(snapshot2))
        for path, content in snapshot1.items():
            self.assertEqual(snapshot2[path], content, f"changed: {path}")
        self.assertEqual(
            self._snapshot_paths(legacy_root), legacy_paths1
        )

    def test_drift_overwrite_then_rerun_no_archive(self):
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "mcp-servers.md").write_text(
            "### Serena\nold\n", encoding="utf-8"
        )
        code, report = self._apply()
        self.assertEqual(code, 0, report.get("failure"))
        snapshot1 = self._snapshot_files()
        legacy_root = self.root / "cadence" / "legacy"
        legacy_paths1 = self._snapshot_paths(legacy_root)

        with mock.patch.object(
            rc, "atomic_write", wraps=rc.atomic_write
        ) as atomic_write_spy:
            code, report = self._apply()

        self.assertEqual(code, 0, report.get("failure"))
        self.assertEqual(atomic_write_spy.call_count, 0)
        snapshot2 = self._snapshot_files()
        self.assertEqual(set(snapshot1), set(snapshot2))
        for path, content in snapshot1.items():
            self.assertEqual(snapshot2[path], content, f"changed: {path}")
        self.assertEqual(
            self._snapshot_paths(legacy_root), legacy_paths1
        )

    def test_type_switch_then_rerun_stable(self):
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "code-usage.md").write_text(
            "非必要不编写代码", encoding="utf-8"
        )
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8"
        )
        code, report = self._apply(coding=True)
        self.assertEqual(code, 0, report.get("failure"))
        snapshot1 = self._snapshot_files()
        legacy_root = self.root / "cadence" / "legacy"
        legacy_dirs_before = (
            {path.name for path in legacy_root.iterdir() if path.is_dir()}
            if legacy_root.exists()
            else set()
        )

        with mock.patch.object(
            rc, "atomic_write", wraps=rc.atomic_write
        ) as atomic_write_spy:
            code, report = self._apply(coding=True)

        self.assertEqual(code, 0, report.get("failure"))
        self.assertEqual(atomic_write_spy.call_count, 0)
        snapshot2 = self._snapshot_files()
        self.assertEqual(set(snapshot1), set(snapshot2))
        for path, content in snapshot1.items():
            self.assertEqual(snapshot2[path], content, f"changed: {path}")
        legacy_dirs_after = (
            {path.name for path in legacy_root.iterdir() if path.is_dir()}
            if legacy_root.exists()
            else set()
        )
        self.assertEqual(legacy_dirs_after, legacy_dirs_before)

    def test_l0_second_archive_failure_keeps_both(self):
        """L0 双入口：第二个归档失败时两入口都不写入（构造 drift 触发备份）"""
        for entry in ("CLAUDE.md", "AGENTS.md"):
            (self.root / entry).write_text(
                f"# {entry}\n\n{rc.L0_BEGIN}\nDRIFTED\n{rc.L0_END}\n\n## 强制规则\n", encoding="utf-8")
        orig = rc.backup_file; calls = []
        def fail_second(path, r):
            calls.append(path)
            if len(calls) == 2:
                raise rc.BackupError("simulated")
            return orig(path, r)
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc, "backup_file", side_effect=fail_second
        ), mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            code = rc.run_apply(
                self.root, _intents(no_interrupt=True), report
            )
        self.assertEqual(code, 1)
        # 两入口 L0 仍是 drift 状态（未写入）
        self.assertIn("DRIFTED", (self.root / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertIn("DRIFTED", (self.root / "AGENTS.md").read_text(encoding="utf-8"))

    def test_atomic_write_failure_keeps_original(self):
        rules = self.root / ".claude" / "rules"; rules.mkdir(parents=True)
        target = rules / "mcp-servers.md"
        target.write_text("old", encoding="utf-8")
        original_atomic_write = rc.atomic_write

        def fail_target(path, content):
            if Path(path) == target:
                raise OSError("simulated")
            return original_atomic_write(path, content)

        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(rc, "atomic_write", side_effect=fail_target), \
             mock.patch.object(rc, "locate_templates", return_value=(self.rules_root, self.openspec_yaml)):
            rc.run_apply(self.root, _intents(no_interrupt=True), report)
        self.assertEqual(target.read_text(encoding="utf-8"), "old")  # 原文件不变
        self.assertTrue(any((self.root / "cadence" / "legacy").rglob("mcp-servers.md")))  # 归档保留

    def test_legacy_unlink_failure_keeps_file(self):
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        legacy_file = rules / "code-usage-coding.md"
        legacy_file.write_text("legacy", encoding="utf-8")
        original_unlink = rc.Path.unlink
        unlink_calls = []

        def fail_legacy_unlink(path, *args, **kwargs):
            unlink_calls.append(Path(path))
            if Path(path) == legacy_file:
                raise OSError("simulated")
            return original_unlink(path, *args, **kwargs)

        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc.Path, "unlink", new=fail_legacy_unlink
        ), mock.patch.object(
            rc,
            "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            code = rc.run_apply(
                self.root, _intents(no_interrupt=True), report
            )

        self.assertEqual(code, 1)
        self.assertEqual(report["overall"], "fail")
        self.assertIn(legacy_file, unlink_calls)
        self.assertTrue(legacy_file.exists())
        self.assertFalse((rules / "code-usage.md").exists())
        self.assertTrue(
            any(
                (self.root / "cadence" / "legacy").rglob(
                    "code-usage-coding.md"
                )
            )
        )

    def test_same_second_conflict_suffix(self):
        rules = self.root / ".claude" / "rules"; rules.mkdir(parents=True)
        target = rules / "language.md"; target.write_text("old", encoding="utf-8")
        # 固定时钟，确保两次归档确实发生在同一秒。
        fixed = rc.datetime(2026, 8, 1, 12, 0, 0)
        with mock.patch.object(rc, "datetime") as mocked_datetime:
            mocked_datetime.now.return_value = fixed
            rc.backup_file(target, self.root)
            rc.backup_file(target, self.root)
        legacy = self.root / "cadence" / "legacy"
        dirs = sorted(d.name for d in legacy.iterdir() if d.is_dir())
        self.assertEqual(dirs, ["20260801120000", "20260801120000-2"])


class TestCodegraphSectionUnifiedMerge(unittest.TestCase):
    """RF-04 去特判：缺 CodeGraph 段落的 code-reading.md 回归普通规则文件统一 drift 处理。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "code-reading.md").write_text(
            "# 旧版代码阅读规则\n\n仅 ast-grep，无其他内容。\n", encoding="utf-8",
        )

    def _compute(self):
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.refs / "rules", self.refs / "openspec" / "config.yaml"),
        ):
            return rc.compute_plan(self.root, _intents())

    def test_missing_codegraph_section_is_plain_drift(self):
        """ut-s3-codegraph-section-unified-drift / RF-04（缺 CodeGraph 段落 → 普通 drift 动作，进备份需求，不产冲突）"""
        plan = self._compute()
        s3 = plan["steps"][rc.STEP_RULES_FILES]
        asset = next(a for a in s3["assets"] if a["path"].endswith("code-reading.md"))
        self.assertEqual(asset["action"], "replace")
        self.assertEqual(asset["conflict"], "drift")
        self.assertTrue(asset["backup_needed"])
        self.assertTrue(
            any(str(b).endswith("code-reading.md") for b in plan["backup_needs"])
        )
        # codegraph-section-missing 冲突类型已移除
        self.assertFalse(
            any(c.get("kind") == "codegraph-section-missing"
                or c.get("conflict") == "codegraph-section-missing"
                for c in s3["conflicts"])
        )

    def test_no_interrupt_execute_merges_codegraph_section(self):
        """ut-s3-codegraph-section-unified-merge / RF-05（no-interrupt 权威覆盖为完整模板）"""
        plan = self._compute()
        report = {"steps": [], "overall": "ok"}
        rc._sync_plan_to_report(plan, report, _intents(no_interrupt=True))
        rc.step_s3_rules_files(self.root, _intents(no_interrupt=True), plan, report)
        result = (self.root / ".claude" / "rules" / "code-reading.md").read_text(encoding="utf-8")
        template = (self.refs / "rules" / "code-reading-noncoding.md").read_text(encoding="utf-8")
        self.assertEqual(result, template)
        self.assertNotIn("仅 ast-grep", result)


class TestEndToEndRegression(unittest.TestCase):
    """ut-e2e-entry-kb / ut-e2e-entry-claude：问题入口文件端到端回归。

    fixture 来源于初始化问题现场的 /tmp/AGENTS.md 与 /tmp/CLAUDE.md；报告路径
    特意放在项目根外，覆盖真实 CLI ``apply --no-interrupt`` 而非仅调用内部函数。
    """

    FIXTURES = Path(__file__).resolve().parent / "fixtures"

    def _run(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / "package.json").write_text(
            '{"scripts":{"test":"vitest","lint":"oxlint src"}}',
            encoding="utf-8",
        )
        (root / "AGENTS.md").write_text(
            (self.FIXTURES / "entry-kb-agents.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (root / "CLAUDE.md").write_text(
            (self.FIXTURES / "entry-drift-claude.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        report_fd, report_name = tempfile.mkstemp(
            prefix="rule-config-entry-e2e-", suffix=".json"
        )
        os.close(report_fd)
        report = Path(report_name)
        self.addCleanup(lambda: report.unlink(missing_ok=True))
        self.assertNotIn(root, report.parents)
        subprocess.run(
            [
                "python3",
                str(SCRIPT_PATH),
                "apply",
                "--project-root",
                str(root),
                "--report",
                str(report),
                "--no-interrupt",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        result = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(result["overall"], "ok")
        return root, result

    def test_kb_agents_gets_full_section(self):
        """ut-e2e-kb：KB 型 AGENTS.md 获得完整强制规则且用户内容保留。"""
        root, _report = self._run()
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        for number, title in (
            (1, "语言规则"),
            (2, "代码使用规则"),
            (3, "文档存储规则"),
            (4, "Markdown 格式规则"),
            (5, "MCP Server 使用规则"),
            (6, "项目个性化规则"),
            (7, "代码阅读规则"),
        ):
            self.assertIn(f"### {number}. {title}", agents)
        self.assertIn(CURRENT_START, agents)
        self.assertIn(CURRENT_END, agents)
        self.assertIn("## WHERE TO LOOK", agents)  # 用户 KB 内容保留
        self.assertIn("产物自动提交（design/plan/code）**：关闭", agents)
        self.assertNotIn("serena-usage.md", agents)

    def test_dry_run_warnings_match_apply(self):
        """ut-e2e-warnings：dry-run 与无中断 apply 的 planned warnings 完全一致。"""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        (root / "package.json").write_text(
            '{"scripts":{"test":"vitest","lint":"oxlint src"}}',
            encoding="utf-8",
        )
        # 构造会触发纯函数 warnings 的入口：重复强制规则 H2、孤立规则 6，
        # 并保留正常用户内容以覆盖 warnings 的 code/file 字段。
        (root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n"
            "## 强制规则\n\n"
            "### 1. 语言规则\n"
            "- **必须使用中文回答** → 详见 `.claude/rules/language.md`\n\n"
            "## 强制规则\n\n"
            "- 用户自定义说明\n\n"
            "## 项目个性化规则（强制规则）\n\n"
            "- 孤立说明\n",
            encoding="utf-8",
        )
        dry_fd, dry_name = tempfile.mkstemp(prefix="rule-config-dry-", suffix=".json")
        apply_fd, apply_name = tempfile.mkstemp(prefix="rule-config-apply-", suffix=".json")
        os.close(dry_fd); os.close(apply_fd)
        dry_report = Path(dry_name); apply_report = Path(apply_name)
        self.addCleanup(lambda: dry_report.unlink(missing_ok=True))
        self.addCleanup(lambda: apply_report.unlink(missing_ok=True))
        common = [
            "python3", str(SCRIPT_PATH), "--project-root", str(root),
        ]
        subprocess.run(
            common[:2] + ["dry-run"] + common[2:] + ["--report", str(dry_report)],
            check=True, capture_output=True, text=True,
        )
        subprocess.run(
            common[:2] + ["apply"] + common[2:] + [
                "--report", str(apply_report), "--no-interrupt",
            ],
            check=True, capture_output=True, text=True,
        )
        dry_warnings = json.loads(dry_report.read_text(encoding="utf-8"))["warnings"]
        apply_warnings = json.loads(apply_report.read_text(encoding="utf-8"))["warnings"]
        self.assertEqual(dry_warnings, apply_warnings)
        self.assertTrue(dry_warnings)
        self.assertEqual(
            {(item["code"], item["file"]) for item in dry_warnings},
            {(item["code"], item["file"]) for item in apply_warnings},
        )

    def test_claude_serena_removed_and_renumbered(self):
        """ut-e2e-claude：CLAUDE.md Serena 清理与规则重排。"""
        root, _report = self._run()
        claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("Serena", claude)
        self.assertNotIn("serena-usage.md", claude)
        self.assertIn("### 1. 语言规则", claude)
        self.assertNotIn("### 8. Playwright", claude)  # 项目无 playwright.md
        self.assertNotIn("playwright.md", claude)
        self.assertIn(CURRENT_START, claude)
        self.assertIn(CURRENT_END, claude)


class TestOptionalRuleIntegrity(unittest.TestCase):
    """codex 终审 I5 / OP-01：可选规则文件+摘要均存在 → 仅检查完整性并报告，不重写。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.refs = Path(__file__).resolve().parents[1] / "references"
        rules = self.root / ".claude" / "rules"
        rules.mkdir(parents=True)
        self.template = (self.refs / "rules" / "code-reading-noncoding.md").read_text(encoding="utf-8")
        (rules / "code-reading.md").write_text(self.template, encoding="utf-8")

    def _plan(self):
        return {
            "templates": {"rules_root": str(self.refs / "rules")},
            "decisions_map": {},
            "steps": {
                rc.STEP_RULES_FILES: {
                    "name": rc.STEP_RULES_FILES, "status": "ok",
                    "assets": [{
                        "path": ".claude/rules/code-reading.md", "action": "skip",
                        "conflict": None, "backup_needed": False, "is_l1": False,
                    }],
                },
            },
        }

    def _run(self):
        report = {"steps": []}
        rc.step_s3_rules_files(self.root, _intents(), self._plan(), report)
        s3 = next(s for s in report["steps"] if s["name"] == rc.STEP_RULES_FILES)
        return [a for a in s3["actions"] if a.get("action") == "optional-integrity"]

    def test_integrity_ok_when_rule_and_summary_present(self):
        """ut-s3-optional-integrity-ok / OP-01 + codex 终审 I5
        （规则文件+摘要均存在 → 报告完整性检查 ok，文件与摘要不重写）"""
        (self.root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n" + rc.RULE7_TEXT_NONCODING + "\n",
            encoding="utf-8",
        )
        rule_path = self.root / ".claude" / "rules" / "code-reading.md"
        entry_path = self.root / "CLAUDE.md"
        before_rule = rc.sha256_file(rule_path)
        before_entry = rc.sha256_file(entry_path)
        integrity = self._run()
        self.assertTrue(integrity)
        self.assertEqual(integrity[0]["result"], "ok")
        self.assertEqual(rc.sha256_file(rule_path), before_rule)
        self.assertEqual(rc.sha256_file(entry_path), before_entry)

    def test_integrity_summary_missing_reported(self):
        """ut-s3-optional-integrity-summary-missing / OP-01 + codex 终审 I5
        （规则文件存在但摘要缺失 → 报告 summary-missing，不重写规则文件）"""
        integrity = self._run()
        self.assertTrue(integrity)
        self.assertEqual(integrity[0]["result"], "summary-missing")




class TestToolMetadata(unittest.TestCase):
    def test_code_reading_template_has_metadata(self):
        """ut-meta-code-reading：coding 模板已移除 cadence-tools 元数据（实验撤除物理拦截）。"""
        text = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "code-reading-coding.md").read_text(encoding="utf-8")
        self.assertNotIn("cadence-tools", text)
        self.assertEqual(rc.parse_tool_metadata(text), [])

    def test_mcp_servers_template_has_metadata(self):
        """ut-meta-mcp-servers：MCP 模板已移除 cadence-tools 元数据（实验撤除物理拦截）。"""
        text = (Path(__file__).resolve().parents[1] / "references" / "rules"
                / "mcp-servers.md").read_text(encoding="utf-8")
        self.assertNotIn("cadence-tools", text)
        self.assertEqual(rc.parse_tool_metadata(text), [])

    def test_no_markers_returns_empty(self):
        """ut-meta-absent：无标记区返回空（保守：不产生拦截）。"""
        self.assertEqual(rc.parse_tool_metadata("# 无元数据\n正文\n"), [])

    def test_unparseable_yaml_returns_empty(self):
        """ut-meta-broken：YAML 残缺返回空，不抛异常。"""
        text = (rc.TOOL_METADATA_BEGIN + "\ncadence-tools:\n  - preferred: [broken\n"
                + rc.TOOL_METADATA_END)
        self.assertEqual(rc.parse_tool_metadata(text), [])

    def test_malformed_entry_skipped(self):
        """ut-meta-malformed：缺字段/类型不对的条目被剔除，不阻断其余条目。"""
        inner = ("cadence-tools:\n"
                 "  - preferred: [codegraph]\n"
                 "    fallback: [Grep]\n"
                 "  - preferred: 42\n"
                 "    fallback: [Grep]\n"
                 "    when: context7_configured\n")
        text = rc.TOOL_METADATA_BEGIN + "\n" + inner + rc.TOOL_METADATA_END
        self.assertEqual(rc.parse_tool_metadata(text), [])


class TestGateContext(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.root.mkdir()

    def test_evaluate_when_and_semantics(self):
        """ut-when-and：AND 大小写均接受；任一原子不成立则整体不成立。"""
        ctx = {"project_type": "coding", "codegraph_enabled": True,
               "context7_configured": False}
        self.assertTrue(rc.evaluate_when("project_type=coding AND codegraph_enabled", ctx))
        self.assertTrue(rc.evaluate_when("project_type=coding and codegraph_enabled", ctx))
        self.assertFalse(rc.evaluate_when("codegraph_enabled AND context7_configured", ctx))
        self.assertTrue(rc.evaluate_when("context7_configured",
                                         {"context7_configured": True}))

    def test_evaluate_when_unknown_atom_conservative_false(self):
        """ut-when-unknown：未知原子/空条件保守判 False（不产生拦截）。"""
        self.assertFalse(rc.evaluate_when("something_new", {"project_type": "coding"}))
        self.assertFalse(rc.evaluate_when("", {}))
        self.assertFalse(rc.evaluate_when("   ", {}))

    def test_context7_detected_from_mcpjson(self):
        """ut-ctx-context7：.mcp.json 注册 context7 即视为已配置。"""
        (self.root / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"context7": {}}}), encoding="utf-8")
        ctx = rc.build_gate_context(self.root, "non-coding")
        self.assertTrue(ctx["context7_configured"])
        self.assertFalse(ctx["codegraph_enabled"])
        self.assertEqual(ctx["project_type"], "non-coding")

    def test_context7_detected_from_codex_toml(self):
        """ut-ctx-context7-codex：codex toml 区块头也计入已配置。"""
        (self.root / ".codex").mkdir()
        (self.root / ".codex" / "config.toml").write_text(
            "[mcp_servers.context7]\ncommand = \"npx\"\n", encoding="utf-8")
        ctx = rc.build_gate_context(self.root, "non-coding")
        self.assertTrue(ctx["context7_configured"])

    def test_codegraph_enabled_via_mcpjson_or_dir(self):
        """ut-ctx-codegraph：.codegraph 目录或任一 MCP 注册部计为启用。"""
        (self.root / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"codegraph": {}}}), encoding="utf-8")
        self.assertTrue(rc.build_gate_context(self.root, "coding")["codegraph_enabled"])
        other = Path(self.tmp.name) / "proj2"
        (other / ".codegraph").mkdir(parents=True)
        self.assertTrue(rc.build_gate_context(other, "coding")["codegraph_enabled"])

    def test_codegraph_disabled_by_default(self):
        """ut-ctx-codegraph-off：无任何 codegraph 痕迹时为 False。"""
        ctx = rc.build_gate_context(self.root, "coding")
        self.assertFalse(ctx["codegraph_enabled"])
        self.assertFalse(ctx["context7_configured"])


class TestDenyReason(unittest.TestCase):
    def test_reason_contains_chain_and_bypass_tail(self):
        """ut-reason-chain：按全角序号列出 preferred，以 CADENCE_BYPASS=1 提示结尾。"""
        entry = {"preferred": ["codegraph", "ast-grep outline"],
                 "fallback": ["Grep", "Glob", "Bash(grep:*)"],
                 "when": "project_type=coding AND codegraph_enabled"}
        reason = rc.render_deny_reason("code-reading.md", entry)
        self.assertIn("1）codegraph", reason)
        self.assertIn("2）ast-grep outline", reason)
        self.assertIn("Grep", reason)
        self.assertIn("code-reading.md", reason)
        self.assertTrue(reason.endswith("CADENCE_BYPASS=1 前缀绕开。"))

    def test_reason_no_ascii_parens(self):
        """ut-reason-inert：理由不含 ASCII 圆括号（deny 数组惰性条目安全性）。"""
        entry = {"preferred": ["Context7"],
                 "fallback": ["WebSearch", "WebFetch"],
                 "when": "context7_configured"}
        reason = rc.render_deny_reason("mcp-servers.md", entry)
        self.assertNotIn("(", reason)
        self.assertNotIn(")", reason)
        self.assertIn("Context7", reason)

    def test_reason_empty_preferred_safe(self):
        """ut-reason-empty：preferred 为空时不抛异常，仍给出兜底出口。"""
        entry = {"preferred": [], "fallback": ["WebSearch"], "when": "x"}
        reason = rc.render_deny_reason("mcp-servers.md", entry)
        self.assertIn("WebSearch", reason)
        self.assertTrue(reason.endswith("CADENCE_BYPASS=1 前缀绕开。"))


class TestPermissionGateMerge(unittest.TestCase):
    def _entries(self):
        return ["Grep", "Glob", "Bash(grep:*)",
                "❌ Grep、Glob、Bash 被规则限制（规则源：code-reading.md）。"
                "规则优先级链：1）codegraph；2）ast-grep outline；确需例外时设置逃逸 CADENCE_BYPASS=1。"]

    def test_create_when_file_absent(self):
        """ut-gate-create：文件不存在时新建仅含受管区的文档。"""
        new_text, skipped = rc.merge_permission_gate(None, self._entries())
        self.assertEqual(skipped, [])
        doc = json.loads(new_text)
        deny = doc["permissions"]["deny"]
        self.assertEqual(deny[0], rc.PERMISSION_GATE_BEGIN)
        self.assertEqual(deny[-1], rc.PERMISSION_GATE_END)
        self.assertIn("Grep", deny)

    def test_user_entries_outside_region_preserved(self):
        """ut-gate-union：区块外用户条目逐字保留、顺序不变，受管区重算。"""
        existing = json.dumps({
            "permissions": {
                "allow": ["Bash(npm test:*)"],
                "deny": ["WebFetch(./private/**)", rc.PERMISSION_GATE_BEGIN,
                         "OldStaleDeny", rc.PERMISSION_GATE_END],
            },
            "env": {"FOO": "1"},
        }, ensure_ascii=False, indent=2)
        new_text, skipped = rc.merge_permission_gate(existing, self._entries())
        doc = json.loads(new_text)
        deny = doc["permissions"]["deny"]
        self.assertEqual(deny[0], "WebFetch(./private/**)")
        self.assertNotIn("OldStaleDeny", deny)
        self.assertEqual(deny.count(rc.PERMISSION_GATE_BEGIN), 1)
        self.assertIn("Grep", deny)
        self.assertEqual(doc["permissions"]["allow"], ["Bash(npm test:*)"])
        self.assertEqual(doc["env"], {"FOO": "1"})

    def test_scoped_allow_different_scope_not_conflict(self):
        """ut-gate-scoped-allow：作用域不相交的 allow 不阻断不同作用域的 deny。

        用户 allow `Bash(npm test:*)` 只放行 npm test；受管 deny
        `Bash(grep:*)` 只拦截 grep 前缀——两者调用集不相交，写 deny 不会
        覆盖用户的 allow；仅当任一侧为裸工具名或规则完全相同时才判冲突。
        """
        existing = json.dumps({
            "permissions": {"allow": ["Bash(npm test:*)"]},
        }, ensure_ascii=False, indent=2)
        new_text, skipped = rc.merge_permission_gate(existing, self._entries())
        self.assertEqual(skipped, [])
        deny = json.loads(new_text)["permissions"]["deny"]
        self.assertIn("Bash(grep:*)", deny)

    def test_unparseable_json_conservative_skip(self):
        """ut-gate-unparseable：JSON 残缺→返回 None+报告，绝不改写。"""
        new_text, skipped = rc.merge_permission_gate("{broken", self._entries())
        self.assertIsNone(new_text)
        self.assertEqual(skipped[0]["kind"], "unparseable")

    def test_allow_not_downgraded(self):
        """安全单元框架优先：用户显式 allow 仍写入受管 deny。"""
        existing = json.dumps({
            "permissions": {"allow": ["Grep"], "deny": []},
        }, ensure_ascii=False, indent=2)
        new_text, skipped = rc.merge_permission_gate(existing, self._entries())
        self.assertEqual([s["kind"] for s in skipped], ["allow-overridden"])
        self.assertEqual(skipped[0]["entry"], "Grep")
        deny = json.loads(new_text)["permissions"]["deny"]
        self.assertIn("Grep", deny)
        self.assertIn("Glob", deny)

    def test_all_denies_skipped_writes_no_region(self):
        """安全单元框架优先：全部冲突仍生成受管 deny 区。"""
        existing = json.dumps({
            "permissions": {"allow": ["Grep", "Glob", "Bash"]},
        }, ensure_ascii=False, indent=2)
        new_text, skipped = rc.merge_permission_gate(existing, self._entries())
        deny = json.loads(new_text).get("permissions", {}).get("deny")
        self.assertIsNotNone(deny)
        self.assertIn(rc.PERMISSION_GATE_BEGIN, deny)
        self.assertEqual([s["kind"] for s in skipped], ["allow-overridden"] * 3)

    def test_idempotent_rerun(self):
        """ut-gate-idempotent：同一批条目重复合并结果稳定。"""
        once, _ = rc.merge_permission_gate(None, self._entries())
        twice, _ = rc.merge_permission_gate(once, self._entries())
        self.assertEqual(once, twice)

    def test_remove_permission_gate(self):
        """ut-gate-remove：整体移除受管区，用户条目保留。"""
        merged, _ = rc.merge_permission_gate(None, self._entries())
        user = json.dumps({
            "permissions": {"deny": ["UserDeny"]},
        }, ensure_ascii=False, indent=2)
        with_user, _ = rc.merge_permission_gate(user, self._entries())
        new_text, removed = rc.remove_permission_gate(with_user)
        self.assertTrue(removed)
        self.assertEqual(json.loads(new_text)["permissions"]["deny"], ["UserDeny"])
        # 无受管区时为幂等空操作
        again, removed2 = rc.remove_permission_gate(new_text)
        self.assertFalse(removed2)
        self.assertEqual(again, new_text)

    def test_remove_unparseable_returns_none_flag(self):
        """ut-gate-remove-broken：不可解析→(None, None)，调用方 fail 报告。"""
        new_text, removed = rc.remove_permission_gate("not json")
        self.assertIsNone(new_text)
        self.assertIsNone(removed)
        new_text, removed = rc.remove_permission_gate(None)
        self.assertIsNone(new_text)
        self.assertFalse(removed)


class TestPermissionGateIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for f in real_tpl.iterdir():
            if f.is_file():
                (self.rules_root / f.name).write_bytes(f.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )
        self.root.mkdir(parents=True)
        (self.root / ".claude").mkdir()
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8")
        (self.root / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"codegraph": {}, "context7": {}}}),
            encoding="utf-8")

    def _apply(self, **overrides):
        report = rc.build_report(
            "no-interrupt" if overrides.get("no_interrupt") else "normal",
            self.root,
        )
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ), mock.patch.object(
            rc.subprocess, "run",
            return_value=mock.Mock(returncode=0),
        ):
            result = rc.run_apply(self.root, _intents(**overrides), report)
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def test_gate_generated_for_coding_codegraph_project(self):
        """ut-s9-generate：源模板无 cadence-tools 元数据时不生成任何 deny 区块（实验撤除拦截）。"""
        (self.root / ".claude" / "settings.json").write_text(json.dumps({
            "permissions": {"allow": ["Bash(npm test:*)"],
                            "deny": ["WebFetch(./private/**)"]},
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        self._apply(no_interrupt=True)
        doc = json.loads(
            (self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        deny = doc["permissions"]["deny"]
        self.assertEqual(deny, ["WebFetch(./private/**)"])
        self.assertNotIn(rc.PERMISSION_GATE_BEGIN, deny)
        for tool in ("Grep", "Glob", "Bash(grep:*)", "WebSearch"):
            self.assertNotIn(tool, deny)

    def test_first_apply_closes_s8_to_s9_loop(self):
        """ut-s9-first-apply：全新 coding 项目首轮 apply 即完成 S8→S9 闭环。"""
        (self.root / ".mcp.json").unlink()
        report = self._apply(no_interrupt=True)
        settings = self.root / ".claude" / "settings.json"
        if settings.exists():
            doc = json.loads(settings.read_text(encoding="utf-8"))
            self.assertNotIn(rc.PERMISSION_GATE_BEGIN,
                             doc.get("permissions", {}).get("deny", []))
        s9 = next(s for s in report["steps"] if s["name"] == rc.STEP_PERMISSION_GATE)
        self.assertIn(s9["status"], ("done", "ok"))

    def test_gate_not_generated_when_conditions_unmet(self):
        """ut-s9-when-false：非 coding 且无 MCP 配置不产生任何 deny 条目。"""
        other = Path(self.tmp.name) / "noncoding"
        other.mkdir()
        (other / "README.md").write_text("x", encoding="utf-8")
        report = rc.build_report("no-interrupt", other)
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            result = rc.run_apply(other, _intents(no_interrupt=True), report)
        self.assertEqual(result, 0, report.get("failure"))
        self.assertFalse((other / ".claude" / "settings.json").exists())

    def test_user_allow_not_downgraded_in_apply(self):
        """ut-s9-allow-keep：用户显式 allow 的工具不被写为 deny，报告标明。"""
        (self.root / ".claude" / "settings.json").write_text(json.dumps({
            "permissions": {"allow": ["Grep"]},
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        report = self._apply(no_interrupt=True)
        doc = json.loads(
            (self.root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["permissions"]["allow"], ["Grep"])
        self.assertNotIn("deny", doc["permissions"])

    def test_metadata_change_syncs_entries_and_reason(self):
        """ut-s9-sync：源模板无元数据时重 apply 不产生任何 deny 残留（实验撤除口径）。"""
        self._apply(no_interrupt=True)
        self._apply(no_interrupt=True)
        settings = self.root / ".claude" / "settings.json"
        if settings.exists():
            doc = json.loads(settings.read_text(encoding="utf-8"))
            self.assertNotIn(rc.PERMISSION_GATE_BEGIN,
                             doc.get("permissions", {}).get("deny", []))

    def test_rerun_idempotent_no_extra_backup(self):
        """ut-s9-idempotent：重跑 apply 区块稳定、无新增归档。"""
        self._apply(no_interrupt=True)
        legacy = self.root / "cadence" / "legacy"
        before = {p.name for p in legacy.iterdir() if p.is_dir()} if legacy.exists() else set()
        settings = self.root / ".claude" / "settings.json"
        text1 = settings.read_text(encoding="utf-8") if settings.exists() else None
        self._apply(no_interrupt=True)
        text2 = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.assertEqual(text1, text2)
        after = {p.name for p in legacy.iterdir() if p.is_dir()} if legacy.exists() else set()
        self.assertEqual(before, after)

    def test_dry_run_previews_gate_block(self):
        """ut-s9-preview：dry-run 报告展示完整区块预览且零写入。"""
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ):
            result = rc.run_dry_run(self.root, _intents(no_interrupt=True), report)
        self.assertEqual(result, 0, report.get("failure"))
        s9 = next(s for s in report["steps"] if s["name"] == rc.STEP_PERMISSION_GATE)
        preview_text = str(s9)
        self.assertNotIn("'Grep'", preview_text)
        self.assertFalse((self.root / ".claude" / "settings.json").exists())

    def test_remove_permission_gate_cli(self):
        """ut-cli-remove-gate：--remove-permission-gate 整体移除且保留用户内容。"""
        settings = self.root / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({
            "permissions": {"deny": [
                "UserDeny",
                rc.PERMISSION_GATE_BEGIN,
                "Grep",
                "❌ legacy 条目",
                rc.PERMISSION_GATE_END,
            ]},
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        doc = json.loads(settings.read_text(encoding="utf-8"))
        settings.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        report_fd, report_name = tempfile.mkstemp(prefix="rc-remove-gate-", suffix=".json")
        os.close(report_fd)
        report_path = Path(report_name)
        self.addCleanup(report_path.unlink)
        proc = subprocess.run(
            ["python3", str(SCRIPT_PATH), "--remove-permission-gate",
             "--project-root", str(self.root), "--report", str(report_path)],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = json.loads(settings.read_text(encoding="utf-8"))
        self.assertIn("UserDeny", after["permissions"]["deny"])
        self.assertNotIn(rc.PERMISSION_GATE_BEGIN, after["permissions"]["deny"])
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["overall"], "ok")
        self.assertTrue(any("settings.json" in b.get("file", "")
                            for b in report["backups"]))


class TestCodexInlineRender(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rules_dir = Path(self.tmp.name) / "rules"
        self.rules_dir.mkdir(parents=True)
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        for name in ("language.md", "mcp-servers.md", "document-storage.md",
                     "markdown-format.md", "openspec-superpowers-workflow.md"):
            (self.rules_dir / name).write_text(
                (refs / name).read_text(encoding="utf-8"), encoding="utf-8")
        # 落地名 code-reading.md 取 coding 源（fixture 模拟 coding 项目落地结果）
        (self.rules_dir / "code-reading.md").write_text(
            (refs / "code-reading-coding.md").read_text(encoding="utf-8"),
            encoding="utf-8")
        (self.rules_dir / "code-usage.md").write_text(
            (refs / "code-usage-coding.md").read_text(encoding="utf-8"),
            encoding="utf-8")

    def test_render_contains_markers_chain_and_ironlaw(self):
        """ut-inline-content：标记对 + 优先级链 + 规则摘要 + 铁律齐备。"""
        block = rc.render_codex_inline(self.rules_dir)
        self.assertTrue(block.startswith(rc.CODEX_INLINE_BEGIN))
        self.assertTrue(block.rstrip("\n").endswith(rc.CODEX_INLINE_END))
        self.assertNotIn("工具优先级：codegraph", block)
        self.assertNotIn("工具优先级：Context7", block)
        self.assertIn("mcp-servers.md：MCP Server 使用规则", block)
        self.assertIn("铁律", block)
        self.assertIn("language.md：语言规则", block)

    def test_render_within_budget(self):
        """ut-inline-budget：常规规则集渲染不超过 60 行（含标记）。"""
        block = rc.render_codex_inline(self.rules_dir)
        self.assertLessEqual(len(block.rstrip("\n").split("\n")),
                             rc.CODEX_INLINE_BUDGET)

    def test_render_truncates_with_omission_note(self):
        """ut-inline-truncate：超预算时截断至 60 行内并标注省略。"""
        for i in range(80):
            (self.rules_dir / f"zz-extra-{i:02d}.md").write_text(
                f"# 补充规则 {i}\n正文\n", encoding="utf-8")
        block = rc.render_codex_inline(self.rules_dir)
        lines = block.rstrip("\n").split("\n")
        self.assertLessEqual(len(lines), rc.CODEX_INLINE_BUDGET)
        self.assertTrue(any("超 60 行预算" in ln and "省略" in ln for ln in lines))
        # 链行优先保留
        self.assertIn("- code-reading.md：代码阅读规则", block)

    def test_render_deterministic(self):
        """ut-inline-deterministic：同一源两次渲染逐字一致（漂移检测前提）。"""
        self.assertEqual(rc.render_codex_inline(self.rules_dir),
                         rc.render_codex_inline(self.rules_dir))


class TestCodexInlineBlock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for f in real_tpl.iterdir():
            if f.is_file():
                (self.rules_root / f.name).write_bytes(f.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )
        self.root.mkdir(parents=True)
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8")
        (self.root / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"codegraph": {}, "context7": {}}}),
            encoding="utf-8")

    def _apply(self, **overrides):
        report = rc.build_report(
            "no-interrupt" if overrides.get("no_interrupt") else "normal",
            self.root,
        )
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ), mock.patch.object(
            rc.subprocess, "run",
            return_value=mock.Mock(returncode=0),
        ):
            result = rc.run_apply(self.root, _intents(**overrides), report)
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def test_block_created_within_budget_outside_preserved(self):
        """ut-s10-create：区块生成 ≤60 行，区块外内容逐字不变。"""
        (self.root / "AGENTS.md").write_text(
            "# AGENTS.md\n\n用户自有说明，不得改动。\n\n## 用户章节\n\n- 用户条目\n",
            encoding="utf-8")
        self._apply(no_interrupt=True)
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(rc.CODEX_INLINE_BEGIN, agents)
        self.assertIn(rc.CODEX_INLINE_END, agents)
        block = agents[agents.index(rc.CODEX_INLINE_BEGIN):]
        self.assertLessEqual(len(block.rstrip("\n").split("\n")),
                             rc.CODEX_INLINE_BUDGET)
        self.assertIn("用户自有说明，不得改动。", agents)
        self.assertIn("## 用户章节", agents)
        self.assertIn("- 用户条目", agents)
        self.assertNotIn("工具优先级：codegraph", agents)

    def test_add_rule_updates_block_automatically(self):
        """ut-s10-auto-update：新增规则文件重跑 apply，区块自动含其一行摘要。

        显式用例（打通“新规则文件零源码改动进区块”）：渲染器枚举落地
        结果而非固定清单（与 Task 8 同一机制）——新增 .claude/rules/*.md
        后重跑 apply，区块自动包含其摘要，无需改任何常量。
        """
        self._apply(no_interrupt=True)
        before = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        (self.root / ".claude" / "rules" / "zz-new-rule.md").write_text(
            "# 新增规则\n新正文\n", encoding="utf-8")
        self._apply(no_interrupt=True)
        after = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("zz-new-rule.md", before)
        self.assertIn("zz-new-rule.md：新增规则", after)

    def test_rerun_idempotent_and_tampered_region_repaired(self):
        """ut-s10-idempotent：重跑无变化零归档；手改区块后重跑修复且写前归档。"""
        report1 = self._apply(no_interrupt=True)
        text1 = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        legacy = self.root / "cadence" / "legacy"
        before = ({p.name for p in legacy.iterdir() if p.is_dir()}
                  if legacy.exists() else set())
        report2 = self._apply(no_interrupt=True)
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), text1)
        after = ({p.name for p in legacy.iterdir() if p.is_dir()}
                 if legacy.exists() else set())
        self.assertEqual(before, after)
        # 手改区块内首行（模拟漂移）→ 重跑修复为规范渲染，且写前有 AGENTS.md 归档
        (self.root / "AGENTS.md").write_text(
            text1.replace("Cadence 规则内联投影", "被手改的投影", 1),
            encoding="utf-8")
        report3 = self._apply(no_interrupt=True)
        self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), text1)
        self.assertTrue(any(b.get("file", "").endswith("AGENTS.md")
                            for b in report3["backups"]))
        self.assertFalse(any(b.get("file", "").endswith("AGENTS.md")
                              for b in report2["backups"]))
        self.assertEqual(report1["overall"], "ok")


class TestVerifyCommand(unittest.TestCase):
    """--verify 五项只读自检的测试夹具。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "proj"
        self.rules_root = Path(self.tmp.name) / "tpl"
        real_tpl = Path(__file__).resolve().parents[1] / "references" / "rules"
        self.rules_root.mkdir(parents=True)
        for f in real_tpl.iterdir():
            if f.is_file():
                (self.rules_root / f.name).write_bytes(f.read_bytes())
        self.openspec_yaml = (
            Path(__file__).resolve().parents[1]
            / "references" / "openspec" / "config.yaml"
        )
        self.root.mkdir(parents=True)
        (self.root / "package.json").write_text(
            '{"scripts":{"test":"jest"}}', encoding="utf-8")
        (self.root / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"codegraph": {}, "context7": {}}}),
            encoding="utf-8")

    def _apply(self):
        report = rc.build_report("no-interrupt", self.root)
        with mock.patch.object(
            rc, "locate_templates",
            return_value=(self.rules_root, self.openspec_yaml),
        ), mock.patch.object(
            rc.subprocess, "run",
            return_value=mock.Mock(returncode=0),
        ):
            result = rc.run_apply(self.root, _intents(no_interrupt=True), report)
        self.assertEqual(result, 0, report.get("failure"))
        return report

    def _verify_report(self):
        return {"overall": "healthy", "mode": "verify",
                "project_root": str(self.root), "checks": [], "exit_code": None}

    def _verify_cli(self, root):
        report_fd, report_name = tempfile.mkstemp(prefix="rc-verify-", suffix=".json")
        os.close(report_fd)
        report_path = Path(report_name)
        self.addCleanup(report_path.unlink)
        proc = subprocess.run(
            ["python3", str(SCRIPT_PATH), "--verify",
             "--project-root", str(root), "--report", str(report_path), "--json"],
            capture_output=True, text=True,
        )
        payload = json.loads(proc.stdout)
        return proc.returncode, payload

    def test_run_verify_green_after_apply(self):
        """ut-verify-green：apply 后五项全 ok、退出 0（HOME 隔离避免软链误报）。"""
        self._apply()
        report = self._verify_report()
        with mock.patch.object(Path, "home",
                               return_value=Path(self.tmp.name) / "home"), \
             mock.patch.object(rc, "locate_templates",
                               return_value=(self.rules_root, self.openspec_yaml)):
            code = rc.run_verify(self.root, report)
        self.assertEqual(
            code, 0, json.dumps(report.get("checks"), ensure_ascii=False))
        names = [c["name"] for c in report["checks"]]
        self.assertEqual(names, ["l0_version", "rules_hash", "permission_gate",
                                 "codex_inline", "symlink_resolution", "omp_assets", "openspec_config"])
        self.assertTrue(all(c["status"] == "ok" for c in report["checks"]))

    def test_outdated_l0_reports_and_exit_one(self):
        """ut-verify-outdated：L0 v3 报“版本过时（当前 v3，最新 v7）”且退出 1。"""
        (self.root / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n" + L0_V3_SOURCE + "\n\n## 强制规则\n- x\n",
            encoding="utf-8")
        (self.root / "AGENTS.md").write_text(
            "# AGENTS.md\n\n" + L0_V3_SOURCE + "\n", encoding="utf-8")
        report = self._verify_report()
        with mock.patch.object(Path, "home",
                               return_value=Path(self.tmp.name) / "home"), \
             mock.patch.object(rc, "locate_templates",
                               return_value=(self.rules_root, self.openspec_yaml)):
            code = rc.run_verify(self.root, report)
        self.assertEqual(code, 1)
        l0 = next(c for c in report["checks"] if c["name"] == "l0_version")
        self.assertEqual(l0["status"], "drift")
        for item in l0["items"]:
            self.assertIn("L0 版本过时（当前 v3，最新 v7）", item["detail"])

    def test_not_generated_not_drift_for_fresh_project(self):
        """ut-verify-not-generated：从未 apply 的项目③④报未生成，不误报漂移。"""
        fresh = Path(self.tmp.name) / "fresh"
        fresh.mkdir()
        report = {"overall": "healthy", "mode": "verify",
                  "project_root": str(fresh), "checks": [], "exit_code": None}
        with mock.patch.object(Path, "home",
                               return_value=Path(self.tmp.name) / "home"), \
             mock.patch.object(rc, "locate_templates",
                               return_value=(self.rules_root, self.openspec_yaml)):
            code = rc.run_verify(fresh, report)
        gate = next(c for c in report["checks"] if c["name"] == "permission_gate")
        inline = next(c for c in report["checks"] if c["name"] == "codex_inline")
        self.assertEqual(gate["items"][0]["status"], "not-generated")
        self.assertIn("apply", gate["items"][0]["detail"])
        self.assertEqual(inline["items"][0]["status"], "not-generated")
        self.assertEqual(code, 1)

    def test_drift_after_rule_edit_exit_one_json_consumable(self):
        """ut-verify-drift：apply 后改规则源→对应项漂移、退出 1、CLI JSON 可消费。"""
        self._apply()
        landed = self.root / ".claude" / "rules" / "mcp-servers.md"
        landed.write_text(
            landed.read_text(encoding="utf-8").replace(
                "## MCP Server 使用规则", "## MCP Server 使用规则X"),
            encoding="utf-8")
        code, payload = self._verify_cli(self.root)
        self.assertEqual(code, 1)
        self.assertEqual(payload["overall"], "drift")
        names = {c["name"] for c in payload["checks"]}
        self.assertEqual(names, {"l0_version", "rules_hash", "permission_gate",
                                 "codex_inline", "symlink_resolution", "omp_assets", "openspec_config"})
        rules_check = next(c for c in payload["checks"] if c["name"] == "rules_hash")
        self.assertEqual(rules_check["status"], "drift")
        inline_check = next(c for c in payload["checks"] if c["name"] == "codex_inline")
        self.assertEqual(inline_check["status"], "drift")
        gate_check = next(c for c in payload["checks"] if c["name"] == "permission_gate")
        self.assertEqual(gate_check["status"], "ok")

    def test_verify_readonly(self):
        """ut-verify-readonly：verify 全程零写入（文件集合与内容快照不变）。"""
        self._apply()
        snapshot = {str(p): p.read_bytes()
                    for p in sorted(self.root.rglob("*")) if p.is_file()}
        report = self._verify_report()
        with mock.patch.object(Path, "home",
                               return_value=Path(self.tmp.name) / "home"), \
             mock.patch.object(rc, "locate_templates",
                               return_value=(self.rules_root, self.openspec_yaml)):
            rc.run_verify(self.root, report)
        files_after = {str(p) for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(set(snapshot), files_after)
        for rel, content in snapshot.items():
            self.assertEqual(Path(rel).read_bytes(), content, rel)


class TestSubagentMcpAccessibilityDocs(unittest.TestCase):
    def test_mcp_configuration_contains_matrix_and_probe(self):
        """ut-wp5-skill-docs：四端矩阵、各端坑位与探针步骤齐备。"""
        skill = (Path(__file__).resolve().parents[2]
                 / "mcp-configuration" / "SKILL.md")
        text = skill.read_text(encoding="utf-8")
        self.assertIn("子代理 MCP 可达性", text)
        self.assertIn("mcp__<server>__*", text)  # Kimi glob 写法坑
        self.assertIn("已知限制", text)           # pi 不继承
        self.assertIn("#13898", text)             # Claude Code 项目级继承 bug
        self.assertIn("默认全量继承", text)        # Codex
        self.assertIn("子代理 MCP 可见性验证探针", text)
        self.assertIn("仅告警不阻断", text)
        self.assertIn("不继承父会话临时挂载", text)  # pi 机制（2026-09-02 实测修正）
        self.assertIn("随子会话自动加载", text)  # 项目 .mcp.json 经 adapter 加载

    def test_mcp_servers_template_contains_fallback_chain(self):
        """ut-wp5-accessibility-fallback：同一文档护栏覆盖 mcp-servers 兜底链。"""
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        text = (refs / "mcp-servers.md").read_text(encoding="utf-8")
        for needle in (
            "子代理兜底链",
            "web_search",
            "webSearchPrime",
            "搜索通道不可用",
            "不得放弃任务或编造结果",
        ):
            self.assertIn(needle, text)


class TestSubagentFallbackChainRule(unittest.TestCase):
    def test_mcp_servers_rule_contains_fallback_chain(self):
        """ut-wp5-fallback-chain：子代理兜底链三段式齐备（原生→MCP→报告）。"""
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        text = (refs / "mcp-servers.md").read_text(encoding="utf-8")
        self.assertIn("子代理兜底链", text)
        self.assertIn("web_search", text)
        self.assertIn("webSearchPrime", text)
        self.assertIn("搜索通道不可用", text)
        self.assertIn("不得放弃任务或编造结果", text)

    def test_metadata_still_parses_after_fallback_chain(self):
        """ut-wp5-meta-intact：增补后顶部元数据解析不受影响。"""
        refs = Path(__file__).resolve().parents[1] / "references" / "rules"
        entries = rc.parse_tool_metadata(
            (refs / "mcp-servers.md").read_text(encoding="utf-8"))
        self.assertEqual(entries, [])


class TestRuleTemplatesFrontmatter(unittest.TestCase):
    """共享 frontmatter 分桶契约（omp-client-support / managed-rule-lifecycle delta）。"""

    TEMPLATES = (
        "language.md", "code-usage-coding.md", "code-usage-noncoding.md",
        "code-reading-coding.md", "code-reading-noncoding.md",
        "document-storage.md", "markdown-format.md", "mcp-servers.md",
        "playwright.md", "openspec-superpowers-workflow.md",
    )

    def _text(self, name: str) -> str:
        return (Path(__file__).resolve().parents[1] / "references" / "rules"
                / name).read_text(encoding="utf-8")

    def test_all_rule_templates_have_frontmatter_with_description(self):
        """ut-fm-contract：每个规则模板含 frontmatter 且 description 非空。"""
        for name in self.TEMPLATES:
            with self.subTest(name=name):
                m = re.match(r"^---\n(.*?\n)---\n", self._text(name), re.S)
                self.assertIsNotNone(m, f"{name} 缺 frontmatter")
                self.assertRegex(m.group(1), r"description: \S")

    def test_language_resident_bucket(self):
        """ut-fm-language：常驻桶——alwaysApply 且无 paths。"""
        fm = re.match(r"^---\n(.*?\n)---\n", self._text("language.md"), re.S).group(1)
        self.assertIn("alwaysApply: true", fm)
        self.assertNotIn("paths:", fm)

    def test_behavioral_bucket_never_match_glob_and_no_framework_agents(self):
        """ut-fm-behavioral：行为路由桶——永不匹配 glob;框架模板不携带任何
        agent 限定(子代理默认可见全部规则、自行按需读取;agent 过滤能力仅由
        eval 测试 fixture 验证,不入框架)。"""
        for name in ("openspec-superpowers-workflow.md",
                     "code-usage-noncoding.md", "code-reading-noncoding.md"):
            with self.subTest(name=name):
                self.assertIn("zz-cadence-behavioral", self._text(name))
        for name in self.TEMPLATES:
            with self.subTest(no_agents=name):
                fm = re.match(r"^---\n(.*?\n)---\n", self._text(name), re.S)
                self.assertIsNotNone(fm, name)
                self.assertNotIn("agents:", fm.group(1), name)

    def test_conditional_buckets_have_nonempty_paths(self):
        """ut-fm-conditional：条件/媒体桶——非空 paths glob。"""
        for name in ("code-usage-coding.md", "code-reading-coding.md",
                     "document-storage.md", "markdown-format.md",
                     "playwright.md", "mcp-servers.md"):
            with self.subTest(name=name):
                fm = re.match(r"^---\n(.*?\n)---\n", self._text(name), re.S).group(1)
                self.assertRegex(fm, r'paths:\n(\s*#[^\n]*\n)?\s+- "')

    def test_readme_template_unchanged_no_frontmatter(self):
        """ut-fm-readme：README 模板不加 frontmatter（目录页常驻，不桥接）。"""
        self.assertFalse(self._text("README.md").startswith("---\n"))


class TestS11OmpBridge(unittest.TestCase):
    """S11 omp 桥：软链集合管理 + .omp/AGENTS.md 受管活引用（omp-client-support）。"""

    def _project(self, rule_names=("code-usage.md", "language.md")):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        rules = root / ".claude" / "rules"
        rules.mkdir(parents=True)
        (rules / "README.md").write_text("# 目录页\n", encoding="utf-8")
        for n in rule_names:
            (rules / n).write_text(f"---\ndescription: {n}\n---\n# {n}\n",
                                   encoding="utf-8")
        self.addCleanup(tmp.cleanup)
        return root

    def _run(self, root):
        report: dict = {"steps": []}
        plan: dict = {}
        rc.step_s11_omp_bridge(root, None, plan, report)
        return report

    def _actions(self, report):
        return next(s["actions"] for s in report["steps"]
                    if s["name"] == rc.STEP_OMP_BRIDGE)

    def test_creates_symlinks_for_all_rules_except_readme(self):
        """ut-s11-create：按规则集合创建软链，README 除外。"""
        root = self._project()
        self._run(root)
        bridge = root / ".agents" / "rules"
        self.assertEqual(sorted(p.name for p in bridge.iterdir()),
                         ["code-usage.md", "language.md"])
        for n in ("code-usage.md", "language.md"):
            p = bridge / n
            self.assertTrue(p.is_symlink(), n)
            self.assertEqual(os.readlink(p), f"../../.claude/rules/{n}")
            self.assertEqual(p.read_text(encoding="utf-8"),
                             (root / ".claude" / "rules" / n).read_text(encoding="utf-8"))
    def test_idempotent_second_run_no_actions(self):
        """ut-s11-idempotent：集合一致时二次运行动作为空、零写入。"""
        root = self._project()
        self._run(root)
        omp_md = root / ".omp" / "AGENTS.md"
        before = omp_md.read_text(encoding="utf-8")
        mtime = omp_md.stat().st_mtime_ns
        report = self._run(root)
        self.assertEqual(self._actions(report), [])
        self.assertEqual(omp_md.read_text(encoding="utf-8"), before)
        self.assertEqual(omp_md.stat().st_mtime_ns, mtime)


    def test_repairs_mistargeted_symlink(self):
        """ut-s11-repair：指向非规则源的软链被重定向。"""
        root = self._project(("code-usage.md",))
        bridge = root / ".agents" / "rules"
        bridge.mkdir(parents=True)
        os.symlink("../../elsewhere.md", bridge / "code-usage.md")
        self._run(root)
        self.assertEqual(os.readlink(bridge / "code-usage.md"),
                         "../../.claude/rules/code-usage.md")

    def test_removes_orphan_pointing_to_retired_rule(self):
        """ut-s11-remove：指向已退役规则的孤儿软链被删除。"""
        root = self._project(("code-usage.md",))
        bridge = root / ".agents" / "rules"
        bridge.mkdir(parents=True)
        os.symlink("../../.claude/rules/retired.md", bridge / "retired.md")
        self._run(root)
        self.assertFalse((bridge / "retired.md").exists())

    def test_keeps_unrelated_user_file_with_warning(self):
        """ut-s11-user-file：非管线文件逐字保留 + warning。"""
        root = self._project(("code-usage.md",))
        bridge = root / ".agents" / "rules"
        bridge.mkdir(parents=True)
        (bridge / "my-own.md").write_text("用户内容\n", encoding="utf-8")
        report = self._run(root)
        self.assertEqual((bridge / "my-own.md").read_text(encoding="utf-8"),
                         "用户内容\n")
        self.assertTrue(any(w["code"] == rc.OMP_WARNING_USER_FILE
                            for w in report.get("warnings", [])))

    def test_conflict_same_name_regular_file_backed_up_then_replaced(self):
        """ut-s11-conflict：同名普通文件归档后替换为软链 + warning。"""
        root = self._project(("code-usage.md",))
        bridge = root / ".agents" / "rules"
        bridge.mkdir(parents=True)
        (bridge / "code-usage.md").write_text("手工内容\n", encoding="utf-8")
        report = self._run(root)
        p = bridge / "code-usage.md"
        self.assertTrue(p.is_symlink())
        self.assertEqual(os.readlink(p), "../../.claude/rules/code-usage.md")
        legacy = list((root / "cadence" / "legacy").rglob("code-usage.md"))
        self.assertTrue(legacy, "cadence/legacy 无归档")
        self.assertEqual(legacy[0].read_text(encoding="utf-8"), "手工内容\n")
        self.assertTrue(any(w["code"] == rc.OMP_WARNING_USER_FILE
                            for w in report.get("warnings", [])))

    def test_materializes_when_symlink_unavailable(self):
        """ut-s11-materialize：symlink 失败降级物化副本 + warning，不失败关闭。"""
        root = self._project(("code-usage.md",))
        real_symlink = os.symlink
        with mock.patch.object(os, "symlink",
                               side_effect=OSError("no symlink support")):
            report = self._run(root)
        p = root / ".agents" / "rules" / "code-usage.md"
        self.assertFalse(p.is_symlink())
        self.assertIn("code-usage", p.read_text(encoding="utf-8"))
        self.assertTrue(any(w["code"] == rc.OMP_WARNING_MATERIALIZED
                            for w in report.get("warnings", [])))
        _ = real_symlink  # 保持引用可读

    def test_replaces_manual_omp_agents_md_with_backup(self):
        """ut-s11-omp-md-replace：手工过渡文件归档后替换为受管活引用。"""
        root = self._project(("code-usage.md",))
        (root / ".omp").mkdir()
        (root / ".omp" / "AGENTS.md").write_text(
            "## CodeGraph\n\n旧过渡文件副本\n\n@../AGENTS.md\n", encoding="utf-8")
        report = self._run(root)
        self.assertEqual((root / ".omp" / "AGENTS.md").read_text(encoding="utf-8"),
                         rc.OMP_AGENTS_MD_BODY)
        legacy = list((root / "cadence" / "legacy").rglob("AGENTS.md"))
        self.assertTrue(legacy)
        self.assertIn("旧过渡文件副本", legacy[0].read_text(encoding="utf-8"))
        self.assertTrue(any(b["file"].endswith(".omp/AGENTS.md")
                            for b in report.get("backups", [])))

    def test_creates_omp_agents_md_when_missing(self):
        """ut-s11-omp-md-create：缺失时创建受管活引用。"""
        root = self._project(("code-usage.md",))
        report = self._run(root)
        self.assertEqual((root / ".omp" / "AGENTS.md").read_text(encoding="utf-8"),
                         rc.OMP_AGENTS_MD_BODY)
        actions = self._actions(report)
        self.assertIn({"path": ".omp/AGENTS.md", "action": "managed-write"}, actions)

    def test_verify_omp_assets_drift_and_ok(self):
        """ut-s11-verify：verify 第⑥项——桥缺失/受管不一致判 drift，收敛判 ok。"""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rules = root / ".claude" / "rules"
            rules.mkdir(parents=True)
            (rules / "language.md").write_text(
                "---\ndescription: x\n---\n# y\n", encoding="utf-8")
            report: dict = {}
            rc.run_verify(root, report)
            omp = next(c for c in report["checks"]
                       if c["name"] == "omp_assets")
            self.assertEqual(omp["status"], "drift")
            self.assertEqual(omp["items"][0]["status"], "drift")
            # 收敛后判 ok
            rc.step_s11_omp_bridge(root, None, {}, report)
            report2: dict = {}
            rc.run_verify(root, report2)
            omp2 = next(c for c in report2["checks"]
                        if c["name"] == "omp_assets")
            self.assertEqual(omp2["status"], "ok")
            self.assertEqual([i["status"] for i in omp2["items"]],
                             ["ok", "ok"])
            # 篡改 .omp/AGENTS.md 判 drift
            (root / ".omp" / "AGENTS.md").write_text("tampered\n",
                                                     encoding="utf-8")
            report3: dict = {}
            rc.run_verify(root, report3)
            omp3 = next(c for c in report3["checks"]
                        if c["name"] == "omp_assets")
            self.assertEqual(omp3["status"], "drift")

    def test_bridge_actions_pure_function_shapes(self):
        """ut-s11-actions-shapes：_bridge_actions 纯函数各分支。"""
        root = self._project(("code-usage.md", "language.md"))
        rules_dir = root / ".claude" / "rules"
        # 目录不存在 → 全 create
        actions, warns = rc._bridge_actions(rules_dir, root / ".agents" / "rules")
        self.assertEqual(actions, [("create", "code-usage.md"),
                                   ("create", "language.md")])
        self.assertEqual(warns, [])

if __name__ == "__main__":
    unittest.main()
