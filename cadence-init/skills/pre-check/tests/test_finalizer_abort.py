"""pre-check 中止收尾器（finalize_abort）的区域级单测。

按 Plan P2 约定：测试侧从脚本抽取哨兵区域后 source，断言 not-run 序列化、
收尾边界三档与原因三档；生产脚本零行为变更、无测试专用入口或环境变量。
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "pre-check.sh"
REGIONS = ("json-escape", "phase-run", "finalize-abort")
PLAN_FIVE = "base-tools openspec superpowers-git superpowers-links verify"


def _markers(name):
    return f"# >>> precheck-test-region: {name}", f"# <<< precheck-test-region: {name}"


def _extract(tmp, names=REGIONS):
    text = SCRIPT.read_text(encoding="utf-8")
    parts = []
    for name in names:
        start, end = _markers(name)
        assert text.count(start) == 1, f"开标记必须恰好出现一次：{name}"
        assert text.count(end) == 1, f"闭标记必须恰好出现一次：{name}"
        out = subprocess.run(
            ["sed", "-n", f"/^{start}$/,/^{end}$/p", str(SCRIPT)],
            capture_output=True, text=True, check=True).stdout
        assert out.strip() and out.rstrip().endswith(end), f"抽取结果必须以闭标记结尾：{name}"
        parts.append(out)
    return "".join(parts)


BASE_STATE = (
    'FAILED_COUNT=0; PHASES_JSON=""; PHASE_CURRENT_ACTION=""; '
    'ABORT_SIGNAL=""; ABORT_PHASE=""; PHASE_PLAN=""; PHASE_PLAN_READY=0; '
    'PHASE_INFLIGHT=""; PHASE_INFLIGHT_FN=""; ABORT_FINALIZED=0; REPORT_STATUS=0; '
    'PHASE_CURRENT_STARTED_S=0; PHASE_CURRENT_CREATED=0; PHASE_CURRENT_UPDATED=0; '
    'PHASE_CURRENT_SKIPPED=0; PHASE_CURRENT_CONFLICTS=0; PHASE_CURRENT_RESULT=""; '
    'PHASE_CURRENT_ERROR=""; PHASE_CURRENT_SOURCE_ENTRIES=0; PHASE_CURRENT_LAYERS_JSON=""; '
    'PHASE_CURRENT_FAILURE_RECORDED=0; '
)


def _run(tmp, setup, body, names=REGIONS):
    """setup 设定状态；body **必须调用本用例的被测函数**（`finalize_abort "$REPORT_STATUS"`、
    `run_phase <phase> <fn>` 或 `phase_begin`），否则被测行为根本不会发生、断言只会看到原始 PHASES_JSON。"""
    lib = tmp / "lib.sh"; lib.write_text(_extract(tmp, names), encoding="utf-8")
    script = ('set -u; . "$0"; ' + BASE_STATE + setup + '; ' + body
              + '; printf "%s\\n" "$PHASES_JSON"')
    proc = subprocess.run(["bash", "-c", script, str(lib)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads("[" + proc.stdout.strip() + "]")


def _phase_json(phase, result="success", error="null"):
    """构造一条与 phase_finish 同构的九字段阶段条目（用于预置 PHASES_JSON）。"""
    return (
        '{"phase":"%s","result":"%s","action":"%s","duration_ms":0,'
        '"created":0,"updated":0,"skipped":0,"conflicts":0,"error":%s}'
        % (phase, result, phase, error)
    )


def _setup(phases=(), plan=PLAN_FIVE, plan_ready=1, signal="", abort_phase="",
           inflight="", status=0):
    """构造状态设定串：PHASES_JSON / 计划表 / 中止原因档位 / 退出码。"""
    items = ",".join(phases)
    return (
        "PHASES_JSON='%s'; PHASE_PLAN='%s'; PHASE_PLAN_READY=%d; ABORT_SIGNAL='%s'; "
        "ABORT_PHASE='%s'; PHASE_INFLIGHT='%s'; REPORT_STATUS=%d"
        % (items, plan, plan_ready, signal, abort_phase, inflight, status)
    )


# 收尾窗口内二次信号的专用 harness：第二个信号由包装函数在真实收尾器返回之后、
# EXIT trap 剩余语句之前确定性发出（不靠 sleep）；此时信号已被 trap "" 吸收。
SIGNAL_HARNESS = r'''
emit_report() { printf '{"phases":[%s]}\n' "$PHASES_JSON"; }
eval "$(declare -f finalize_abort | sed '1s/^finalize_abort/_real_finalize_abort/')"
finalize_abort() { _real_finalize_abort "$@"; kill -s INT $$; }
trap 'ABORT_SIGNAL=SIGINT; exit 130' INT
trap 'report_status=$?; trap "" HUP INT TERM; finalize_abort "$report_status"; [ "$report_status" -eq 0 ] || emit_report "$report_status"' EXIT
kill -s INT $$
'''


def _run_signal_harness(tmp):
    """生成并运行 finalizer-signal-harness.sh；ABORT_SIGNAL 只来自真实 INT handler，不得预置。"""
    state = ('PHASE_PLAN="base-tools tail"; PHASE_PLAN_READY=1; '
             'PHASE_INFLIGHT="base-tools"; PHASE_INFLIGHT_FN="do_base_tools"')
    harness = tmp / "finalizer-signal-harness.sh"
    harness.write_text("set -u\n" + _extract(tmp) + "\n" + BASE_STATE + state + "\n" + SIGNAL_HARNESS,
                       encoding="utf-8")
    return subprocess.run(["bash", str(harness)], capture_output=True, text=True, timeout=10)


# run_phase 命令边界的专用 harness：DEBUG trap 在每条命令之前运行（functrace 让函数内也生效），
# 先核对不变量，再在 FIRE_WHEN 首次成立的那条命令之前发出真实 SIGINT，信号落在精确的命令边界上，不靠 sleep。
# 不变量（收尾器启动后信号已被吸收，窗口不再可观测，故只查到那之前）：
#   ① 条目已追加的阶段不得仍标记 in-flight（「条目已追加但 in-flight 未清」）；
#   ② 阶段体跑完后、条目落盘前不得撤下 in-flight（「in-flight 已清但条目未追加」）。
PHASE_WINDOW_HARNESS = r'''
set -o functrace
_fired=0
_violation=""
_body_done=0
PHASE_PLAN="stub tail"; PHASE_PLAN_READY=1
stub_phase() { _body_done=1; }
fire_once() {
  if [ "$ABORT_FINALIZED" = "1" ]; then return 0; fi
  if [ -n "$PHASE_INFLIGHT" ] && phase_recorded "$PHASE_INFLIGHT"; then
    _violation="recorded-while-inflight:$PHASE_INFLIGHT"
  fi
  if [ "$_body_done" -eq 1 ] && [ -z "$PHASE_INFLIGHT" ] && ! phase_recorded stub; then
    _violation="cleared-before-commit:stub"
  fi
  if [ "$_fired" -eq 0 ] && FIRE_WHEN; then
    _fired=1
    kill -s INT $$
  fi
}
emit() { printf '{"violation":"%s","phases":[%s]}\n' "$_violation" "$PHASES_JSON"; }
trap fire_once DEBUG
trap 'ABORT_SIGNAL=SIGINT; exit 130' INT
trap 'report_status=$?; trap "" HUP INT TERM; finalize_abort "$report_status"; emit' EXIT
run_phase "stub" stub_phase
'''


def _run_phase_signal_window(tmp, fire_when):
    """run_phase 内 `fire_when` 首次成立的那条命令之前收到真实 SIGINT；返回 {violation, phases}。"""
    harness = tmp / "finalizer-signal-harness.sh"
    harness.write_text(
        "set -u\n" + _extract(tmp) + "\n" + BASE_STATE
        + PHASE_WINDOW_HARNESS.replace("FIRE_WHEN", fire_when),
        encoding="utf-8")
    proc = subprocess.run(["bash", str(harness)], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 130, (proc.returncode, proc.stdout, proc.stderr)
    return json.loads(proc.stdout)


class TestFinalizeAbort(unittest.TestCase):
    """收尾器：边界三档 + 原因三档 + not-run 字段契约。"""

    def _finalize(self, tmp, setup, body='finalize_abort "$REPORT_STATUS"'):
        return _run(tmp, setup, body)

    def test_fallback_boundary_writes_not_run_with_unexpected_exit_reason(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(
                Path(td), _setup(phases=[_phase_json("base-tools", "failed")], status=1))
        self.assertEqual(
            [i["phase"] for i in items],
            ["base-tools", "openspec", "superpowers-git", "superpowers-links", "verify"],
        )
        self.assertEqual(items[0]["result"], "failed")
        for item in items[1:]:
            self.assertEqual(item["result"], "not-run")
            self.assertEqual(item["reason"], "unexpected-exit:rc=1")

    def test_no_recorded_phase_makes_all_plan_items_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(status=1))
        self.assertEqual([i["phase"] for i in items], PLAN_FIVE.split())
        for item in items:
            self.assertEqual(item["result"], "not-run")
            self.assertEqual(item["reason"], "unexpected-exit:rc=1")

    def test_signal_before_first_phase_begin_uses_signal_reason(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(signal="SIGINT", status=130))
        self.assertEqual([i["phase"] for i in items], PLAN_FIVE.split())
        for item in items:
            self.assertEqual(item["result"], "not-run")
            self.assertEqual(item["reason"], "signal:SIGINT")
            self.assertNotIn("unexpected-exit", item["reason"])

    def test_upstream_failed_reason_uses_abort_phase(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(
                phases=[_phase_json("base-tools", "failed"), _phase_json("openspec", "failed")],
                abort_phase="openspec", status=1))
        self.assertEqual(
            [i["phase"] for i in items],
            ["base-tools", "openspec", "superpowers-git", "superpowers-links", "verify"],
        )
        for item in items[2:]:
            self.assertEqual(item["result"], "not-run")
            self.assertEqual(item["reason"], "upstream-failed:openspec")

    def test_inflight_is_excluded_from_not_run_candidates(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(
                phases=[_phase_json("base-tools", "failed")], inflight="openspec", status=1))
        self.assertEqual(
            [i["phase"] for i in items],
            ["base-tools", "superpowers-git", "superpowers-links", "verify"],
        )
        self.assertNotIn("openspec", [i["phase"] for i in items])

    def test_boundary_item_itself_is_never_written(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(
                phases=[_phase_json("base-tools", "failed"), _phase_json("openspec", "failed", '"boom"')],
                abort_phase="openspec", status=1))
        self.assertEqual(
            [i["phase"] for i in items],
            ["base-tools", "openspec", "superpowers-git", "superpowers-links", "verify"],
        )
        # 边界项本身既不补写也不改写。
        self.assertEqual(items[1]["result"], "failed")
        self.assertEqual(items[1]["error"], "boom")

    def test_tail_nonzero_exit_with_all_phases_recorded_adds_nothing(self):
        recorded = [_phase_json(name) for name in PLAN_FIVE.split()]
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(phases=recorded, status=1))
        self.assertEqual(items, [json.loads(item) for item in recorded])

    def test_plan_not_ready_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(
                phases=[_phase_json("base-tools", "failed")], plan_ready=0, status=1))
        self.assertEqual([i["phase"] for i in items], ["base-tools"])

    def test_finalizer_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(
                Path(td), _setup(phases=[_phase_json("base-tools", "failed")], status=1),
                body='finalize_abort "$REPORT_STATUS"; finalize_abort "$REPORT_STATUS"')
        self.assertEqual(
            [i["phase"] for i in items],
            ["base-tools", "openspec", "superpowers-git", "superpowers-links", "verify"],
        )

    def test_normal_completion_is_noop(self):
        recorded = [_phase_json(name) for name in PLAN_FIVE.split()]
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(phases=recorded, status=0))
        self.assertEqual(items, [json.loads(item) for item in recorded])

    def test_signal_closes_inflight_phase_with_terminal_entry(self):
        """信号中断：未记录的 in-flight 阶段先关闭为九字段终态条目（action 回落阶段函数名）。"""
        for action, expected in (("init-update-verify", "init-update-verify"),
                                 ("", "do_openspec_phase")):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as td:
                counters = ('PHASE_CURRENT_ACTION="%s"; PHASE_INFLIGHT_FN="do_openspec_phase"; '
                            'PHASE_CURRENT_CREATED=1; PHASE_CURRENT_UPDATED=2; '
                            'PHASE_CURRENT_SKIPPED=3; PHASE_CURRENT_CONFLICTS=4' % action)
                items = self._finalize(
                    Path(td),
                    _setup(signal="SIGINT", inflight="openspec", status=130) + "; " + counters)
            self.assertEqual(
                [i["phase"] for i in items],
                ["openspec", "superpowers-git", "superpowers-links", "verify"],
            )
            inflight = items[0]
            self.assertEqual(inflight["result"], "failed")
            self.assertEqual(inflight["action"], expected)
            self.assertEqual(inflight["error"], "interrupted:SIGINT")
            self.assertIsInstance(inflight["duration_ms"], int)
            self.assertGreaterEqual(inflight["duration_ms"], 0)
            for key, value in (("created", 1), ("updated", 2), ("skipped", 3), ("conflicts", 4)):
                self.assertEqual(inflight[key], value)
            for forbidden in ("reason", "origin", "branch", "before_revision", "after_revision",
                              "source_entries", "layers"):
                self.assertNotIn(forbidden, inflight)
            for item in items[1:]:
                self.assertEqual(item["result"], "not-run")
                self.assertEqual(item["reason"], "signal:SIGINT")

    def test_second_signal_inside_finalize_window_keeps_single_json(self):
        with tempfile.TemporaryDirectory() as td:
            proc = _run_signal_harness(Path(td))
        self.assertEqual(proc.returncode, 130, proc.stderr)
        # stdout 恰好一份 JSON：收尾被截断或追加第二份回执都会让 json.loads 失败。
        doc = json.loads(proc.stdout)
        phases = doc["phases"]
        # 每个 phase 名恰好一次：第二个信号既未截断收尾器，也未产生重复条目。
        self.assertEqual([p["phase"] for p in phases], ["base-tools", "tail"])
        inflight, tail = phases
        self.assertEqual(inflight["error"], "interrupted:SIGINT")
        self.assertEqual(tail["reason"], "signal:SIGINT")

    def test_finalize_region_is_self_contained(self):
        with tempfile.TemporaryDirectory() as td:
            text = _extract(Path(td), ("finalize-abort",))
        # 区域必须自包含：不得依赖回执输出与阶段执行包装器。
        # 收尾器自有函数名 append_not_run_phase 内含 "run_phase" 子串，
        # 故先剔除本区域自有函数名再做子串检查（否则与约定的函数名自相矛盾）。
        stripped = text
        for own in ("append_not_run_phase", "append_interrupted_phase"):
            stripped = stripped.replace(own, "")
        for forbidden in ("emit_report", "phase_finish", "run_phase"):
            self.assertNotIn(forbidden, stripped)

    def test_not_run_entry_field_contract(self):
        with tempfile.TemporaryDirectory() as td:
            items = self._finalize(Path(td), _setup(
                phases=[_phase_json("base-tools", "failed")], status=1))
        not_run = [item for item in items if item["result"] == "not-run"]
        self.assertTrue(not_run)
        for item in not_run:
            self.assertEqual(item["action"], "not-run")
            self.assertEqual(item["duration_ms"], 0)
            for key in ("created", "updated", "skipped", "conflicts"):
                self.assertEqual(item[key], 0)
            self.assertIsNone(item["error"])
            self.assertIn("reason", item)
            for forbidden in ("origin", "branch", "before_revision", "after_revision",
                              "source_entries", "layers"):
                self.assertNotIn(forbidden, item)


class TestPhaseRunRegion(unittest.TestCase):
    """phase-run 区域：phase_begin 复位 action；阶段自身返回 143 不被当作信号。"""

    def test_phase_begin_clears_action(self):
        with tempfile.TemporaryDirectory() as td:
            # 检查失败必须让进程非零退出：harness 末尾的 printf 会吞掉 body 的退出码。
            _run(Path(td), setup='PHASE_CURRENT_ACTION="stale"',
                 body='phase_begin; test -z "$PHASE_CURRENT_ACTION" || exit 7',
                 names=("json-escape", "phase-run"))

    def test_stub_phase_returning_143_is_failed_not_interrupted(self):
        setup = ('PHASE_PLAN="stub tail"; PHASE_PLAN_READY=1; ABORT_PHASE="stub"; '
                 'REPORT_STATUS=143; stub_phase() { return 143; }')
        body = 'run_phase "stub" stub_phase; finalize_abort "$REPORT_STATUS"'
        with tempfile.TemporaryDirectory() as td:
            items = _run(Path(td), setup, body)
        stub = items[0]
        self.assertEqual(stub["phase"], "stub")
        self.assertEqual(stub["result"], "failed")
        self.assertEqual(stub["error"], "phase-failed:stub:rc=143")
        self.assertNotIn("interrupted:", stub["error"])
        tail = items[1]
        self.assertEqual(tail["phase"], "tail")
        self.assertEqual(tail["result"], "not-run")
        self.assertEqual(tail["reason"], "upstream-failed:stub")

    def test_signal_right_after_inflight_publish_falls_back_to_phase_function(self):
        """PHASE_INFLIGHT 发布后的第一条命令边界收到信号：函数名必须已就位，action 不得为空。"""
        with tempfile.TemporaryDirectory() as td:
            doc = _run_phase_signal_window(Path(td), '[ -n "$PHASE_INFLIGHT" ]')
        self.assertEqual(doc["violation"], "")
        items = doc["phases"]
        self.assertEqual([i["phase"] for i in items], ["stub", "tail"])
        self.assertEqual(items[0]["error"], "interrupted:SIGINT")
        self.assertEqual(items[0]["action"], "stub_phase")
        self.assertEqual(items[1]["result"], "not-run")
        self.assertEqual(items[1]["reason"], "signal:SIGINT")

    def test_signal_before_inflight_publish_leaves_phase_not_run(self):
        """函数名已记、in-flight 尚未发布的窗口收到信号：阶段体未执行，按 not-run 收尾。"""
        with tempfile.TemporaryDirectory() as td:
            doc = _run_phase_signal_window(
                Path(td),
                '[ -n "$PHASE_INFLIGHT_FN" ] && [ -z "$PHASE_INFLIGHT" ] && [ -z "$PHASES_JSON" ]')
        self.assertEqual(doc["violation"], "")
        self.assertEqual([i["phase"] for i in doc["phases"]], ["stub", "tail"])
        for item in doc["phases"]:
            self.assertEqual(item["result"], "not-run")
            self.assertEqual(item["reason"], "signal:SIGINT")

    def test_signal_before_phase_entry_committed_is_interrupted(self):
        """条目落盘前的最后一个命令边界（下一条命令即落盘）收到信号：条目尚未写入，
        必须是 interrupted 终态，既不被标成 success/skipped，也不被错标成 not-run。"""
        with tempfile.TemporaryDirectory() as td:
            doc = _run_phase_signal_window(
                Path(td), '[ "${BASH_COMMAND#PHASES_JSON=}" != "$BASH_COMMAND" ]')
        self.assertEqual(doc["violation"], "")
        stub, tail = doc["phases"]
        self.assertEqual([i["phase"] for i in doc["phases"]], ["stub", "tail"])
        self.assertEqual(stub["result"], "failed")
        self.assertEqual(stub["error"], "interrupted:SIGINT")
        self.assertEqual(stub["action"], "stub_phase")
        self.assertEqual(tail["result"], "not-run")
        self.assertEqual(tail["reason"], "signal:SIGINT")

    def test_signal_after_phase_entry_committed_keeps_committed_entry(self):
        """条目落盘后的第一条命令边界收到信号：阶段终态已提交，原条目保留、下游 not-run；
        且任何命令边界都不得出现「条目已追加但 in-flight 未清」。"""
        with tempfile.TemporaryDirectory() as td:
            doc = _run_phase_signal_window(Path(td), 'phase_recorded stub')
        self.assertEqual(doc["violation"], "")
        self.assertEqual([i["phase"] for i in doc["phases"]], ["stub", "tail"])
        stub, tail = doc["phases"]
        self.assertEqual(stub["result"], "skipped")
        self.assertIsNone(stub["error"])
        self.assertNotIn("reason", stub)
        self.assertEqual(tail["result"], "not-run")
        self.assertEqual(tail["reason"], "signal:SIGINT")

    def test_phase_run_region_is_self_contained(self):
        with tempfile.TemporaryDirectory() as td:
            text = _extract(Path(td), ("json-escape", "phase-run"))
        self.assertNotIn("emit_report", text)


if __name__ == "__main__":
    unittest.main()
