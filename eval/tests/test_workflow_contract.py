"""Eval CI 的所有入口都只运行离线检查。"""
import unittest
from pathlib import Path

WF = Path(".github/workflows/eval.yml")


class TestWorkflowContract(unittest.TestCase):
    def test_tier0_zero_real_cli(self):
        """ut-wf-tier0：Tier-0 步骤只有 python 单测/冒烟/离线重跑，无端调用。"""
        doc = self._load()
        steps = doc["jobs"]["eval-tier0"]["steps"]
        script = "\n".join(str(s.get("run", "")) for s in steps)
        for banned in ("claude -p", "codex exec", "kimi -p", "pi -p", "omp -p",
                       "eval/docker/night.py", "eval.runner.cli night"):
            self.assertNotIn(banned, script)
        self.assertIn("unittest discover", script)
        self.assertIn("eval.runner.cli smoke", script)
        self.assertIn("eval.runner.cli rerun", script)

    def test_eval_uses_only_hosted_tier0(self):
        """PR、主分支推送和手动运行均不再排队等待自托管夜测。"""
        doc = self._load()
        self.assertEqual(set(doc["jobs"]), {"eval-tier0"})
        self.assertEqual(doc["jobs"]["eval-tier0"]["runs-on"], "ubuntu-latest")

    def test_ci_yml_untouched(self):
        """ut-wf-noci：既有 ci.yml 车道零改动（R9；Tier-0 是新增 workflow 文件）。"""
        text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("eval", text)

    def _load(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("本地无 PyYAML；CI 车道内执行本契约")
        return yaml.safe_load(WF.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
