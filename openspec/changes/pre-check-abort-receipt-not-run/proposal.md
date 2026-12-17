# Proposal

## Why

pre-check 的回执在成功路径上可审计，在中止路径上不可审计：升级钩子夹在 `base-tools` 与 `openspec` 之间却没有任何 phase 条目；中止后的下游阶段在 `phases[]` 中完全缺席；`result=skipped` 同时承担「已执行且零变更」与（靠缺席表达的）「未执行」。读者无法区分「下游被阻断」与「下游不在本次计划内」，信号中断时正在执行的阶段连条目都不留。

完整技术方案已完成独立双审并经用户确认：`cadence/designs/2026-12-16_技术方案_pre-check回执中止语义_v1.4.md`（送审版 sha256 `619eb98c1a77a527aa87b35d70b1511c73d66ff985a98394b94b4604e52dc4b6`；该文件 §15 记录用户对 Q1–Q5c 的裁决）。本 change 把该 Design 的契约面落成可引用的 requirement 与 scenario。

## What Changes

- `result` 闭集新增 `not-run`；`skipped` 语义不变（已执行且零变更）。
- 中止时为本次计划内尚未执行的每个 phase 写入一条 `not-run` 条目，并附专属 `reason` 字段（`upstream-failed:<phase>`、`signal:<SIG>`、`unexpected-exit:rc=<n>`）。
- `--upgrade` 时在 `base-tools` 与 `openspec` 之间执行条件阶段 `upgrade`；未传 `--upgrade` 时 `phases[]` MUST NOT 出现该条目。
- 升级失败在两种模式下都归属 `upgrade` phase：`--no-interrupt` 记 `failed`、普通模式记 `partial`；`error` 为固定格式 `<tool>: <latest> → <current>` 的阶段级摘要；`action` 取二值 `upgrade-tools` / `upgrade-checked`，失败由 `result` 与 `error` 承载。
- 信号中断（129/130/143）时，正在执行的阶段记 `failed` + `error="interrupted:<SIG>"`，其后计划内 phase 记 `not-run`（`reason=signal:<SIG>`）。
- 非信号异常退出（如 `set -u` 未绑定变量）时，正在执行的阶段条目缺席，其后计划内 phase 记 `not-run`（`reason=unexpected-exit:rc=<n>`）。
- 中止原因由信号 trap 与阶段屏障显式写入，MUST NOT 由回执内容反推；阶段自身返回 129/130/143 按普通返回码处理。
- 顶层 `schema` 保持 `cadence.skill-receipt/v1`；`not-run` 取值与 `reason` 字段是该 schema 的增量扩展，未知 `result` 取值按非成功处理。
- eval 断言器按「报告中存在 `result=not-run` 条目」识别中止回执；「有写入必须 `success`」放宽为允许 `partial`/`failed`（verdict-neutral，只改诊断文案）；`phases: []` 仍判红。

### 非目标

- 不改 `probe_version` 的 PATH 可执行文件解析与 `upgrade_npm_tool` 以 PATH 探针为准的升级判定（PR #123 已定）。
- 不改五阶段的执行顺序与写入行为，不改 `run_phase` 的默认 `result` 判定与 `phase_finish` 的九字段拼装。
- 不改 `warnings[]` 语义、信号退出码（129/130/143）与用法错误退出码（2）。
- 不引入新依赖：保持 macOS bash 3.2 兼容，不使用关联数组。
- 不改 `check` 模式语义（`check --upgrade` 仍以 2 退出）。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `pre-check-scripted-execution`: 修改「五阶段编排与结构化阶段报告」「SKILL.md 三步调用契约」「幂等重跑与 precheck-v2 基线守卫」「只读 verify 与失败快返」「升级范围与镜像透传」五个 requirement；新增**十个** requirement——「阶段专属字段与 not-run 字段约束」「Superpowers 四层软链与 Codex 扁平布局」（二者为 delta 拆分承接的既有行为，行为不变）、「升级阶段条目、计数与失败摘要」「中止时未执行阶段写入 not-run 条目」「not-run 条目字段契约」「中止原因显式写入与信号判定边界」「信号中断的 in-flight 终态」「非信号异常退出的 in-flight 缺席」「中止收尾的边界与补写规则」「中止失败必须绑定 phase 条目」。

## Impact

- 脚本：`cadence-init/skills/pre-check/scripts/pre-check.sh`（条件阶段 `upgrade`、中止收尾器、abort cause 变量、升级 helper 返回码契约）。
- 呈现契约：`cadence-init/skills/pre-check/SKILL.md`。
- 测试：`cadence-init/skills/pre-check/tests/`（`test_pre_check.py`、新增 `test_finalizer_abort.py`、`skill-clause-map.md`）；`integration_pre_check.sh` 的成功重跑路径不变。
- eval：`eval/install/assertions.py`、`eval/tests/test_stage1_assertions.py`；`eval/runner/mock_cli.py` 不改。
- 外部契约：`cadence.skill-receipt/v1` 保持不变；中止回执新增 `not-run` 取值与 `reason` 字段，仓库外严格枚举 `result` 的消费方仅在中止回执上受影响。
- 无 **BREAKING** 契约变更：成功、幂等与 `check` 路径的回执结构不变。
