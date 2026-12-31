"""从真实初始化入口验收旧项目升级及二次发布。"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / 'scripts/rule-config.py'
OLD_CONTEXT = 'brainstorming 的确认结果必须持久化到 OpenSpec；OpenSpec 书面契约获批后才能调用 writing-plans。'
OLD_PLAN = '已存在 OpenSpec change 的多步实施必须先有位于 cadence/plans/ 的已确认 Plan；Plan 只能展开契约，不能重新定义范围、架构或验收。'
OLD_PROPOSAL = 'proposal 必须来自已经过用户确认的 brainstorming 结果。'
OLD_L1 = '4. 用户审阅 OpenSpec 契约后，下一 Skill 必须是 `writing-plans`。'
# v2 模板 context 第 8 条逻辑行（去掉 YAML 缩进后的整行），被 v3 复核契约表述取代。
OLD_CONTEXT_LINE = '交付和恢复以送审版为依据，核对最终版本的全部差异已按代理协议核验且阻断已关闭，沿用已记录的人工决定和有效结论。'
# 近似用户句：整行不等于旧句，必须保留。
NEAR_USER_CONTEXT_LINE = OLD_CONTEXT_LINE + '（仅适用历史部署）'
USER_CONTEXT_LINE = '本项目保留的领域上下文。'
USER_TASK_RULE = '本项目提案规则：附上工单号。'


def snapshot(root):
    return {p.relative_to(root): (p.lstat().st_mtime_ns,
                                  os.readlink(p) if p.is_symlink() else p.read_bytes())
            for p in root.rglob('*') if p.is_file() or p.is_symlink()}


class WorkflowUpgradeTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name) / 'project'
        self.root.mkdir()
        self.report = Path(home.name) / 'report.json'

    def run_cli(self, command, expected=0):
        proc = subprocess.run([sys.executable, str(SCRIPT), command, '--project-root',
                               str(self.root), '--report', str(self.report)],
                              capture_output=True, text=True, timeout=60,
                              env={**os.environ, "HOME": str(self.report.parent)})
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return json.loads(self.report.read_text())

    def assert_rerun(self):
        before = snapshot(self.root)
        self.assertEqual(self.run_cli('apply')['backups'], [])
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(self.run_cli('verify')['overall'], 'healthy')

    def test_fresh_project_and_rerun(self):
        self.run_cli('apply')
        for name in ('CLAUDE.md', 'AGENTS.md'):
            self.assertEqual((self.root / name).read_text().count('routing:v7:start'), 1)
        self.assertNotIn(OLD_CONTEXT, (self.root / 'openspec/config.yaml').read_text())
        self.assert_rerun()

    def test_upgrade_from_repository_preamble(self):
        """旧版查仓前置不得迁成用户覆盖，近似用户配置必须保留。"""
        rules = SKILL / 'references/rules'
        previous = (rules / 'l0-history/agent-routing-kernel-v6.md').read_text()
        name = 'openspec-superpowers-workflow.md'
        for entry in ('CLAUDE.md', 'AGENTS.md'):
            (self.root / entry).write_text(previous + '\n## 保留章节\n')
        directory = self.root / '.claude/rules'
        directory.mkdir(parents=True)
        old_rule = (rules / 'l1-history/workflow-v3-341aa8ce.md').read_text()
        (directory / name).write_text(old_rule + '项目自定义要求。\n')
        config = self.root / 'openspec/config.yaml'
        config.parent.mkdir()
        old = '需要仓库操作时必须先通过客户端原生机制调用 using-superpowers 和当前阶段全部必调 Skill，再输出首个用户可见路由回执，随后才读取规则和使用仓库工具。'
        user = old + '（仅适用发布）'
        config.write_text(yaml.safe_dump({'context': old + '\n' + user}))

        self.run_cli('apply')
        for entry in ('CLAUDE.md', 'AGENTS.md'):
            text = (self.root / entry).read_text()
            self.assertEqual(text.count('routing:v7:start'), 1)
            self.assertNotIn('routing:v6:', text)
            self.assertNotIn('cadence-user-l0-extra', text)
            self.assertIn('## 保留章节', text)
        overlay = (directory / ('user-' + name)).read_text()
        self.assertIn('项目自定义要求。', overlay)
        self.assertNotIn('每项任务先调用', overlay)
        lines = yaml.safe_load(config.read_text())['context'].splitlines()
        self.assertNotIn(old, lines)
        self.assertIn(user, lines)
        self.assert_rerun()

    def test_exact_field_scoped_migration(self):
        path = self.root / 'openspec/config.yaml'
        path.parent.mkdir()
        user_lines = ['保留项目领域上下文', OLD_CONTEXT + ' 仅适用历史部署。', ' ' + OLD_PLAN]
        old = {'schema': 'spec-driven', 'context': '\n'.join([OLD_CONTEXT, *user_lines, OLD_PLAN, OLD_CONTEXT]),
               'rules': {'proposal': [OLD_PROPOSAL, OLD_PROPOSAL + ' 项目例外'],
                         'tasks': [OLD_PROPOSAL]}, 'x-project': {'text': OLD_CONTEXT}}
        path.write_text(yaml.safe_dump(old, allow_unicode=True))
        before = snapshot(self.root)
        self.run_cli('dry-run')
        self.assertEqual(snapshot(self.root), before)
        self.run_cli('apply')
        new = yaml.safe_load(path.read_text())
        lines = new['context'].splitlines()
        self.assertNotIn(OLD_CONTEXT, lines)
        self.assertNotIn(OLD_PLAN, lines)
        self.assertEqual([s for s in lines if s in user_lines], user_lines)
        self.assertNotIn(OLD_PROPOSAL, new['rules']['proposal'])
        self.assertIn(OLD_PROPOSAL + ' 项目例外', new['rules']['proposal'])
        self.assertIn(OLD_PROPOSAL, new['rules']['tasks'])
        self.assertEqual(new['x-project'], old['x-project'])
        self.assert_rerun()

    def test_verify_detects_only_reverted_openspec_config(self):
        self.run_cli('apply')
        path = self.root / 'openspec/config.yaml'
        doc = yaml.safe_load(path.read_text())
        doc['context'] = OLD_CONTEXT + '\n项目自定义正文\n'
        doc['rules']['proposal'].append(OLD_PROPOSAL)
        doc['rules']['tasks'].append(OLD_PROPOSAL)
        doc['x-project'] = {'literal': OLD_CONTEXT}
        path.write_text(yaml.safe_dump(doc, allow_unicode=True))
        before = snapshot(self.root)
        self.assertIn('openspec/config.yaml', self.run_cli('dry-run')['planned_backups'])
        report = self.run_cli('verify', expected=1)
        self.assertEqual(report['overall'], 'drift')
        drift = [item['file'] for check in report['checks'] if check['status'] == 'drift'
                 for item in check['items']]
        self.assertEqual(drift, ['openspec/config.yaml'])
        self.assertEqual(snapshot(self.root), before)
        self.run_cli('apply')
        self.assertEqual(self.run_cli('verify')['overall'], 'healthy')
        current = yaml.safe_load(path.read_text())
        self.assertIn('项目自定义正文', current['context'].splitlines())
        self.assertNotIn(OLD_CONTEXT, current['context'].splitlines())
        self.assertNotIn(OLD_PROPOSAL, current['rules']['proposal'])
        self.assertIn(OLD_PROPOSAL, current['rules']['tasks'])
        self.assertEqual(current['x-project'], doc['x-project'])

    def upgrade_entry_and_rule(self, with_baseline):
        rules = self.root / '.claude/rules'
        rules.mkdir(parents=True)
        name = 'openspec-superpowers-workflow.md'
        old = '<!-- cadence-framework-rule:openspec-superpowers-workflow:v1 -->\n# OpenSpec 与 Superpowers 协作规则\n' + OLD_L1 + '\n'
        if not with_baseline:
            old = old.replace('v1 -->\n', 'v1 -->  \n')
        if with_baseline:
            state = self.root / 'cadence/framework-state'
            (state / 'base').mkdir(parents=True)
            digest = hashlib.sha256(old.encode()).hexdigest()
            (state / 'base' / digest).write_text(old)
            (state / 'manifest.json').write_text(json.dumps({'schema': 1, 'rules': {
                '.claude/rules/' + name: {'base_sha': digest}}}))
        user_rule = '项目覆盖：迁移申请附上工单。'
        (rules / name).write_text(old + user_rule + '\n')
        overlay = rules / ('user-' + name)
        manual = '# 合规覆盖\n\n财务项目需要财务负责人验收。\n'
        overlay.write_text(manual)
        old_gate = '| 契约获批 | `writing-plans` | Plan 写入 `cadence/plans/` |'
        toggle = '- **产物自动提交（design/plan/code）**：开启'
        intro = '# 自有入口\n\n```text\n示例第一段\n\n示例第二段\n```\n\n'
        for entry in ('CLAUDE.md', 'AGENTS.md'):
            (self.root / entry).write_text(intro + '<!-- cadence-managed:openspec-superpowers-routing:v5:start -->\n'
                + old_gate + '\n项目要求保留工单\n<!-- cadence-managed:openspec-superpowers-routing:v5:end -->\n\n## 项目配置\n\n' + toggle + '\n')
        preview = self.run_cli('dry-run')
        self.assertIn('.claude/rules/user-' + name, [a['path'] for a in preview['planned_actions']])
        self.run_cli('apply')
        for entry in ('CLAUDE.md', 'AGENTS.md'):
            text = (self.root / entry).read_text()
            self.assertNotIn(old_gate, text)
            self.assertNotIn('routing:v5:', text)
            self.assertEqual(text.count('routing:v7:start'), 1)
            self.assertEqual(text.count('项目要求保留工单'), 1)
            self.assertIn(toggle, text)
            self.assertTrue(text.startswith(intro), text[:200])
        self.assertNotIn(OLD_L1, (rules / name).read_text())
        self.assertNotIn(OLD_L1, overlay.read_text())
        self.assertIn(manual.strip(), overlay.read_text())
        self.assertIn(user_rule, overlay.read_text())
        self.assert_rerun()

    def test_upgrade_without_local_baseline(self):
        self.upgrade_entry_and_rule(False)

    def test_upgrade_with_local_baseline(self):
        self.upgrade_entry_and_rule(True)

    def test_openspec_context_retired_line_migrates_exactly(self):
        """OpenSpec context 旧句按字段级精确迁移：旧整行退役、近似用户句保留、新行唯一。"""
        path = self.root / 'openspec/config.yaml'
        path.parent.mkdir()
        old = {
            'schema': 'spec-driven',
            'context': '\n'.join([OLD_CONTEXT_LINE, NEAR_USER_CONTEXT_LINE, USER_CONTEXT_LINE]),
            'rules': {'tasks': [USER_TASK_RULE]},
            'x-project': {'owner': '平台组'},
        }
        original_text = yaml.safe_dump(old, allow_unicode=True)
        path.write_text(original_text, encoding='utf-8')

        # 模板新行按计数断言定位：改模板前为 0 条 → 明确断言失败（非 StopIteration）。
        tpl = yaml.safe_load(
            (SKILL / 'references/openspec/config.yaml').read_text(encoding='utf-8')
        )
        new_lines = [line for line in tpl['context'].splitlines() if '复核契约' in line]
        self.assertEqual(len(new_lines), 1, '模板尚无含复核契约的新行')
        NEW_LINE = new_lines[0]
        self.assertNotIn('代理协议', NEW_LINE, '新行不得残留代理协议表述')

        # 预演：零写入，且备份需求覆盖 S7 配置资产。
        before = snapshot(self.root)
        preview = self.run_cli('dry-run')
        self.assertEqual(snapshot(self.root), before, 'dry-run 必须零写入')
        planned = set(preview['planned_backups'])
        self.assertIn('openspec/config.yaml', planned, '预演备份需求未覆盖 S7 配置资产')

        # 发布：apply 备份屏障与预演备份需求完全一致（两边统一为相对项目根后做相等断言），
        # 归档文件存在且内容为改写前原文。
        report = self.run_cli('apply')
        root_resolved = self.root.resolve()
        applied = set()
        for entry in report['backups']:
            applied.add(str(Path(entry['file']).resolve().relative_to(root_resolved)))
            self.assertTrue(Path(entry['backup']).exists(), entry)
        self.assertEqual(planned, applied, f'预演备份 {planned} 与发布备份 {applied} 不一致')
        config_backup = next(entry['backup'] for entry in report['backups']
                              if Path(entry['file']).resolve() == (root_resolved / 'openspec/config.yaml'))
        self.assertEqual(Path(config_backup).read_text(encoding='utf-8'), original_text)

        # 迁移结果：旧整行 0 次、近似用户句保留、新行 1 次、项目自定义键与用户规则保留。
        new = yaml.safe_load(path.read_text(encoding='utf-8'))
        lines = new['context'].splitlines()
        self.assertNotIn(OLD_CONTEXT_LINE, lines, '旧完整行未退役')
        self.assertEqual([line for line in lines if '代理协议' in line],
                         [NEAR_USER_CONTEXT_LINE], '近似用户句必须保留')
        self.assertEqual(lines.count(NEW_LINE), 1, '新行必须且只能出现 1 次')
        self.assertIn(USER_CONTEXT_LINE, lines)
        self.assertEqual(new['x-project'], old['x-project'])
        self.assertIn(USER_TASK_RULE, new['rules']['tasks'])

        # S7 资产在 report["steps"] 的 s7_openspec_config 中；S7 动作不出现在 planned_actions。
        s7_steps = [step for step in report['steps'] if step['name'] == 's7_openspec_config']
        self.assertEqual(len(s7_steps), 1)
        self.assertIn('openspec/config.yaml', [asset['path'] for asset in s7_steps[0]['assets']])
        self.assertNotIn('openspec/config.yaml', [a['path'] for a in preview['planned_actions']],
                         'S7 动作不得用 planned_actions 判断')

        # 动作路径对账：dry-run 的 would-overwrite ↔ apply 的 overwritten，
        # overlay-extracted 两侧同名；两侧 path 集合必须一致。
        dry_paths = {a['path'] for a in preview['planned_actions']
                     if a['action'] in ('would-overwrite', 'overlay-extracted')}
        apply_actions = [a for step in report['steps'] for a in (step.get('actions') or [])]
        apply_paths = {a['path'] for a in apply_actions
                       if a['action'] in ('overwritten', 'overlay-extracted')}
        self.assertEqual(dry_paths, apply_paths, '预演与发布的动作路径集合不一致')
        self.assertEqual(dry_paths, set(), '夹具项目本次无 S3 资产变更，两侧动作集合应为空')

        self.assert_rerun()
