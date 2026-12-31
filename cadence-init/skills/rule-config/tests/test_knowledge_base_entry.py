"""用已分发过的项目入口验证知识库区块与 L0 的独立升级。"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / 'scripts/rule-config.py'
spec = importlib.util.spec_from_file_location('rule_config', SCRIPT)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

BEGIN = '<!-- cadence-knowledge-base:start -->'
END = '<!-- cadence-knowledge-base:end -->'
LINK = '详细规则见 `cadence/project-rules/knowledge-base-usage.md`。\n'
OLD = f'''{BEGIN}
## 项目 KnowledgeBase

需求澄清、Design、Plan、Coding、Testing、Review 或 Debug 前，先使用 `knowledge-base-context` 获取最小任务上下文。
修改代码前读取 `cadence/knowledge-base/README.md`，并按任务范围读取相关文档。
表相关任务读取字段级表文档和当前结构证据；配置相关任务读取服务配置文档和当前快照证据。
变更完成后，由用户显式指定唯一变更标识，在 `cadence/knowledge-base/user-input/updates/CHANGE-变更标识/` 准备五份不可合并或省略的固定文件，再使用 `knowledge-base-update` 执行 Update。
{LINK}{END}'''
GUIDE = OLD.replace('，并按任务范围读取相关文档', '').replace('，再使用', '，并使用')
OVERVIEW = OLD.replace(LINK, '')
NEW = (SKILL.parent / 'knowledge-base-overview/assets/knowledge-base-entry.md').read_text().rstrip('\n')
KERNEL = (SKILL / 'references/rules/agent-routing-kernel.md').read_text().rstrip('\n')
PREVIOUS = (SKILL / 'references/rules/l0-history/agent-routing-kernel-v6.md').read_text().rstrip('\n')


def nested(block, kernel):
    return block.replace('## 项目 KnowledgeBase\n\n', f'## 项目 KnowledgeBase\n\n{kernel}\n\n')


class KnowledgeBaseEntryTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name) / 'project'
        self.root.mkdir()
        self.entries = [self.root / name for name in ('CLAUDE.md', 'AGENTS.md')]
        self.report = self.root.parent / 'report.json'

    def cli(self, action, *flags, expected=0):
        result = subprocess.run([sys.executable, str(SCRIPT), action, '--project-root',
                                 str(self.root), '--report', str(self.report), *flags],
                                env={**os.environ, 'HOME': str(self.root.parent)},
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(self.report.read_text())

    def seed(self, *blocks):
        for path, block in zip(self.entries, blocks):
            path.write_text(f'# {path.name}\n\n{block}\n\n## 团队约定\n\n保留这段项目说明。\n')

    def test_migrate_standalone_and_nested_with_backups(self):
        usage = self.root / 'cadence/project-rules/knowledge-base-usage.md'
        usage.parent.mkdir(parents=True)
        usage.write_text('本项目规定。\n')
        for flags, first, second in [
            ([], GUIDE, nested(OLD, KERNEL)),
            (['--no-interrupt'], nested(OVERVIEW, PREVIOUS), KERNEL + '\n\n' + OLD),
        ]:
            with self.subTest(flags=flags):
                self.seed(first, second)
                originals = {str(p): p.read_bytes() for p in self.entries}
                preview = self.cli('dry-run', *flags)
                self.assertTrue({'AGENTS.md', 'CLAUDE.md'}.issubset(preview['planned_backups']))
                self.assertEqual(originals, {str(p): p.read_bytes() for p in self.entries})
                result = self.cli('apply', *flags)
                archives = {b['file']: Path(b['backup']) for b in result['backups']}
                for path in self.entries:
                    self.assertEqual(archives[str(path)].read_bytes(), originals[str(path)])
                    text = path.read_text()
                    wanted = NEW if LINK.encode() in originals[str(path)] else NEW.replace(LINK, '')
                    self.assertIn(wanted, text)
                    self.assertEqual(text.count(KERNEL), 1)
                    self.assertEqual(text.count(BEGIN), 1)
                    self.assertIn('保留这段项目说明。', text)
                    self.assertNotIn('routing:v6:', text)
                self.assertEqual(usage.read_text(), '本项目规定。\n')
                self.assertEqual(self.cli('verify')['overall'], 'healthy')
                self.assertEqual(self.cli('apply', *flags)['backups'], [])

    def test_current_route_cannot_hide_stale_or_nested_entry(self):
        self.cli('apply')
        path = self.entries[1]
        current = path.read_text()
        for block in (OLD, nested(NEW, KERNEL)):
            with self.subTest(nested=KERNEL in block):
                prefix = current.replace(KERNEL, '') if KERNEL in block else current
                path.write_text(prefix + '\n' + block + '\n')
                self.assertEqual(self.cli('verify', expected=1)['overall'], 'drift')
                self.cli('apply')
                self.assertIn(NEW, path.read_text())
                self.assertEqual(self.cli('verify')['overall'], 'healthy')

    def test_custom_body_is_opaque_and_not_a_migration_candidate(self):
        custom = OLD.replace(LINK, '## 强制规则\n\n团队只读自己的配置。\n' + LINK)
        self.seed(nested(custom, KERNEL), '没有知识库入口。')
        for action in ('dry-run', 'apply', 'verify'):
            result = self.cli(action)
            self.assertTrue(any(w['code'] == 'KB_CUSTOM_KEPT' for w in result['warnings']))
        text = self.entries[0].read_text()
        self.assertIn(custom, text)
        self.assertEqual(text.count(KERNEL), 1)
        self.assertNotIn(BEGIN, self.entries[1].read_text())
        self.assertEqual(self.cli('apply')['backups'], [])

    def test_move_nested_route_outside_existing_mandatory_section(self):
        self.seed('## 强制规则\n\n' + nested(OLD, KERNEL), nested(GUIDE, PREVIOUS))
        self.cli('apply')
        for path in self.entries:
            text = path.read_text()
            self.assertEqual(text.count(KERNEL), 1)
            self.assertLess(text.index(KERNEL), text.index('## 强制规则'))
            self.assertIn(NEW, text)
        self.assertEqual(self.cli('verify')['overall'], 'healthy')
        self.assertEqual(self.cli('apply')['backups'], [])

    def test_route_and_rules_stay_outside_intro_examples(self):
        example = '~~~md\n第一段\n\n第二段\n~~~'
        headings = '```markdown\n## 强制规则\n示例正文\n```'
        self.seed(example + '\n\n' + nested(OLD, KERNEL), headings + '\n\n' + GUIDE)
        self.cli('apply')
        for path, original in zip(self.entries, [example, headings]):
            text = path.read_text()
            self.assertIn(original, text)
            self.assertIn(NEW, text)
            self.assertGreater(text.index(KERNEL), text.index(original) + len(original))
            self.assertIn('## 强制规则', text.split(KERNEL)[1])
        self.assertEqual(self.cli('verify')['overall'], 'healthy')
        self.assertEqual(self.cli('apply')['backups'], [])

    def test_inline_code_and_indented_examples_keep_existing_rules_stable(self):
        self.cli('apply')
        examples = ['```make test``` 运行测试。', '示例：\n\n    ```\n    literal']
        for path, example in zip(self.entries, examples):
            heading, rest = path.read_text().split('\n', 1)
            path.write_text(f'{heading}\n\n{example}\n{rest}')
        originals = [p.read_bytes() for p in self.entries]
        for flags in ([], ['--no-interrupt']):
            self.assertEqual(self.cli('apply', *flags)['backups'], [])
            self.assertEqual([p.read_bytes() for p in self.entries], originals)

    def test_full_width_space_after_heading_does_not_duplicate_rules(self):
        self.cli('apply')
        for path in self.entries:
            text = path.read_text().replace('## 强制规则\n', '## 强制规则\u3000\n', 1)
            path.write_text(text)
        self.cli('apply')
        for path in self.entries:
            self.assertEqual(path.read_text().count('## 强制规则'), 1)
            self.assertEqual(path.read_text().count('### 1. 语言规则'), 1)
        self.assertEqual(self.cli('apply')['backups'], [])

    def test_indented_list_code_does_not_split_the_rules_section(self):
        self.cli('apply')
        example = '### 团队命令\n\n- 步骤\n\n    ```bash\n    # 安装依赖\n    make\n    ```'
        for entry in self.entries:
            entry.write_text(entry.read_text().replace('## 强制规则\n', '## 强制规则\n\n' + example + '\n', 1))
        self.cli('apply')
        expected = [entry.read_bytes() for entry in self.entries]
        for entry in self.entries:
            self.assertIn(example, entry.read_text())
            self.assertEqual(entry.read_text().count('### 1. 语言规则'), 1)
        for flags in ([], ['--no-interrupt']):
            self.assertEqual(self.cli('apply', *flags)['backups'], [])
            self.assertEqual([entry.read_bytes() for entry in self.entries], expected)

    def test_fences_opened_by_list_markers_keep_their_examples_and_following_rules(self):
        for prefix in ('- ', '1. ', '10. ', '100) '):
            with self.subTest(prefix=prefix):
                indent = ' ' * len(prefix)
                example = f'{prefix}```bash\n{indent}# 示例\n{indent}make\n{indent}```'
                self.seed(example, OLD + '\n\n## 强制规则\n\n### 团队命令\n\n' + example
                          + '\n\n### 代码规范补充\n\n必须执行构建。')
                self.cli('dry-run')
                self.cli('apply')
                for entry in self.entries:
                    text = entry.read_text()
                    self.assertIn(example, text)
                    self.assertEqual(text.count('### 1. 语言规则'), 1)
                self.assertIn('### 代码规范补充\n\n必须执行构建。', self.entries[1].read_text())
                self.assertEqual(self.cli('apply', '--no-interrupt')['backups'], [])
                self.assertEqual(self.cli('verify')['overall'], 'healthy')

    def test_unclosed_fence_stops_before_appending_invisible_rules(self):
        for intro in ('```bash\nmake\n```bash', '   ~~~~\n内容\n~~~'):
            with self.subTest(intro=intro):
                self.seed(GUIDE, intro + '\n\n' + KERNEL + '\n\n## 强制规则')
                before = {p: p.read_bytes() for p in self.entries}
                for action in ('dry-run', 'apply'):
                    failure = self.cli(action, expected=1)['failure']
                    self.assertIn('AGENTS.md:3', failure['reason'])
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, before)
                self.assertEqual(self.cli('verify', expected=1)['overall'], 'drift')

    def test_prose_mentioning_markers_is_not_a_managed_block(self):
        note = f'请勿修改 `{BEGIN}` 到 `{END}` 之间的内容。'
        self.seed(note, note + '\n\n' + OLD)
        self.cli('apply')
        for path in self.entries:
            self.assertIn(note, path.read_text())
        self.assertNotIn(NEW, self.entries[0].read_text())
        self.assertIn(NEW, self.entries[1].read_text())
        self.assertEqual(self.cli('verify')['overall'], 'healthy')
        self.assertEqual(self.cli('apply')['backups'], [])

    def test_missing_optional_template_does_not_create_dangling_reference(self):
        bundle = self.root.parent / 'standalone'
        shutil.copytree(SKILL, bundle, ignore=shutil.ignore_patterns('tests', '__pycache__'))
        (bundle / 'references/rules/playwright.md').unlink()
        self.seed(OLD, GUIDE)
        result = subprocess.run([sys.executable, str(bundle / 'scripts/rule-config.py'),
                                 'apply', '--project-root', str(self.root), '--enable-playwright',
                                 '--report', str(self.report)], capture_output=True, text=True,
                                env={**os.environ, 'HOME': str(self.report.parent)}, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / '.claude/rules/playwright.md').exists())
        for entry in self.entries:
            self.assertNotIn('playwright.md', entry.read_text())

    def test_playwright_backfill_uses_same_backup_set(self):
        self.cli('apply')
        self.entries[0].write_text(self.entries[0].read_text() + '\n' + OLD + '\n')
        before = {str(p): p.read_bytes() for p in self.entries}
        flags = ['--enable-playwright', '--no-interrupt']
        self.assertTrue({'AGENTS.md', 'CLAUDE.md'}.issubset(self.cli('dry-run', *flags)['planned_backups']))
        result = self.cli('apply', *flags)
        backups = {row['file']: Path(row['backup']) for row in result['backups']}
        for path in self.entries:
            self.assertEqual(backups[str(path)].read_bytes(), before[str(path)])
            self.assertIn('playwright.md', path.read_text())

    def test_ambiguous_markers_stop_before_either_entry_is_published(self):
        bad = [BEGIN, END, END + '\n' + BEGIN, OLD + '\n' + OLD, '```md\n' + OLD + '\n```',
               '~~~md\n~~~示例\n' + OLD + '\n~~~',
               nested(OLD, KERNEL.replace('路由内核', '自定义路由')),
               nested(OLD, KERNEL.replace(':v7:', ':v0:')),
               nested(OLD, KERNEL + '\n' + KERNEL),
               KERNEL.replace(rc.L0_END, BEGIN + '\n' + rc.L0_END) + '\n' + END,
               nested(OLD, rc.CODEX_INLINE_BEGIN + '\n' + rc.CODEX_INLINE_END)]
        for i, block in enumerate(bad):
            with self.subTest(case=i):
                self.seed(GUIDE, block)
                before = {p: p.read_bytes() for p in self.entries}
                flags = ['--no-interrupt'] if i % 2 else []
                for action in ('dry-run', 'apply'):
                    failure = self.cli(action, *flags, expected=1)['failure']
                    self.assertRegex(failure['reason'], r'AGENTS\.md:\d+')
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, before)
                self.assertEqual(self.cli('verify', expected=1)['overall'], 'drift')

    def test_backup_failure_does_not_publish_first_entry(self):
        self.seed(OLD, GUIDE)
        original = [p.read_bytes() for p in self.entries]
        real_backup = rc.backup_file

        def archive(path, root):
            if path.name == 'AGENTS.md':
                raise rc.BackupError('第二个入口归档失败')
            return real_backup(path, root)

        intents = rc.Intents(False, None, False, False, False, None)
        with patch.object(rc, 'backup_file', side_effect=archive):
            report = rc.build_report('normal', self.root)
            self.assertEqual(rc.run_apply(self.root, intents, report), 1)
        self.assertEqual(original, [p.read_bytes() for p in self.entries])
