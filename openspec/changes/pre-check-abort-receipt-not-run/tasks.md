# Tasks

> 实施 Plan：`cadence/plans/2026-12-16_计划文档_实施_pre-check回执中止语义_v1.0.md`（下称 Plan）。
> 完整 Design：`cadence/designs/2026-12-16_技术方案_pre-check回执中止语义_v1.4.md`（下称 Design，§15 为用户裁决记录）。
> 每个工作包给出：对应 requirement / scenario、Design 验收场景编号、Plan 步骤，以及完成验证方式。

> **不产生工作包的 scenario（delta 拆分承接或原样保留的既有行为，实现零改动，由既有测试覆盖）：**
> 「阶段错误进入对应 error 字段」「Codex 层为扁平布局」「旧嵌套层条目被迁移」「verify 成功时只读且可跳过」「受管软链不可解析即失败」「系统技能目录不计入受管集合」「落后版本被升级并记录版本变化」「已是最新与固定版本不触发更新」「脚本不重建 codegraph 索引」（MODIFIED 块中原样保留）；
> 「已完成阶段携带阶段专属字段」（ADDED「阶段专属字段与 not-run 字段约束」中承接既有行为的 scenario）；
> 「四层软链与 Codex 扁平目录」「旧嵌套层迁空后删除」（ADDED「Superpowers 四层软链与 Codex 扁平布局」，既有 `TestSuperpowersLinks` 覆盖）。

## 1. 回执契约与中止收尾器

- [ ] 1.1 实现 `not-run` 条目序列化与阶段计划表（`append_not_run_phase`、`PHASE_PLAN`/`PHASE_PLAN_READY`），字段取值符合规格；验证：`test_finalizer_abort.py` 与 `test_pre_check.py` 的中止用例断言 `action=not-run`、`duration_ms=0`、四项计数为 0、`error=null`、不携带 Git/links 专属字段（对应 requirement「中止时未执行阶段写入 not-run 条目」「not-run 条目字段契约」「阶段专属字段与 not-run 字段约束」；scenario「no-interrupt 前置失败时下游显式 not-run」「not-run 条目字段取值固定」「not-run 条目不携带阶段专属字段」；Design §10 ③；Plan Task 1 Step 1–7）
- [ ] 1.2 接入 EXIT trap 单一收尾器 `finalize_abort`（EXIT trap **先捕获 `report_status=$?`、再 `trap '' HUP INT TERM`**，顺序不可颠倒——先执行 `trap` 会把 `$?` 清零，导致失败时 `emit_report` 不被调用且 `finalize_abort` 收到 0；新变量在 trap 定义前初始化、边界三档与 `reason` 三档解耦、幂等且不向 stdout 写非 JSON）；验证：`test_finalizer_abort.py` 的边界/幂等/兜底/信号原因用例通过，且成功路径回执仍为一份 JSON（对应 requirement「中止收尾的边界与补写规则」「非信号异常退出的 in-flight 缺席」；scenario「只补写边界之后且未记录的计划项」「正常完成路径收尾为空操作」「非信号异常退出时 in-flight 缺席且下游 not-run」「信号在首个阶段开始前到达时 reason 取 signal」；Design §10 ⑩、§11 不变量 5；Plan Task 1 Step 5–6）
- [ ] 1.3 落地 finalizer 级单测（按 Plan P2 的三哨兵区域抽取方式以受控状态直接调用收尾器，抽取完整性断言含起止标记各恰好一个且抽取结果以闭标记结尾）；验证：`cd cadence-init/skills/pre-check/tests && python3 -m unittest test_finalizer_abort -v` 全绿（对应 requirement「中止收尾的边界与补写规则」「非信号异常退出的 in-flight 缺席」；scenario「只补写边界之后且未记录的计划项」「非信号异常退出时 in-flight 缺席且下游 not-run」；Design §10 ⑩；Plan Task 1 Step 1–2、6）

## 2. abort cause 与信号终态

- [ ] 2.1 信号 trap 与阶段屏障显式写入中止原因（`ABORT_SIGNAL` / `ABORT_PHASE`），禁止由回执内容反推；验证：新增用例断言阶段函数自身返回 143 时条目为 `failed` + `phase-failed:<phase>:rc=143` 且无 `interrupted:` 前缀（该用例的 `phase-run` 区域 harness 在 **Plan Task 1 Step 1** 落地，本工作包只负责使脚本行为与之对齐）（对应 requirement「中止原因显式写入与信号判定边界」；scenario「phase 自身返回 129/130/143 不被当作信号」；Design §10 ⑨、§6.4 路径 ④；Plan Task 1 Step 1、Task 2 Step 1–5）
- [ ] 2.2 信号中断时关闭 in-flight phase 为 `failed` + `error="interrupted:<SIG>"`（只带九个基础字段），其后计划内未执行 phase 写 `not-run`（`reason=signal:<SIG>`），部分写入提示只写 stderr；验证：信号用例断言 in-flight 清单七项（恰好一条、`interrupted:` 前缀、非负 `duration_ms`、其后 `not-run`、无重复、名字序列等于完整计划序列、已完成条目原样）、条目不含 Git/links 专属字段、stdout 仍为一份 JSON、退出码 129/130/143；「计划建立前信号」用例额外断言 fake `basename` 在 `load_mirror` 内恰好被调用一次；「收尾窗口内二次信号」改由专用 shell harness 确定性验证（harness 由 `tests/test_finalizer_abort.py` 生成并运行，属本工作包文件范围；不得只靠 `sleep`）（对应 requirement「信号中断的 in-flight 终态」「阶段专属字段与 not-run 字段约束」「中止失败必须绑定 phase 条目」「中止收尾的边界与补写规则」；scenario「信号中断时 in-flight 收尾且下游 not-run」「信号发生在计划建立之前」「被信号打断的 in-flight 条目只带九个基础字段」「信号中断时失败绑定到 in-flight 条目」「信号在首个阶段开始前到达时 reason 取 signal」「首个阶段开始前收到信号时不适用绑定要求」；Design §10 ⑤；Plan Task 2 Step 1–5）
- [ ] 2.3 路径 ①②④⑥ 的 `reason=upstream-failed:<phase>` 与「失败必须绑定 phase」（范围＝路径 ①②③④⑥，仅路径 ⑤ 与「首个阶段开始前收到信号」不适用）落地；验证：三处原截断断言改为五项齐全并断言 `reason`；「全部已记录 + 非零退出 → 收尾器不新增不改写任何条目」由 finalizer 级单测覆盖（**端到端不可达**：实测 `superpowers-source-missing --no-interrupt` 在 `superpowers-git` 即失败并留下 pending、`links-correct` 全绿，现有 fixture 无「前四阶段成功、verify 失败」组合，故不设端到端断言）（对应 requirement「中止失败必须绑定 phase 条目」「中止收尾的边界与补写规则」与 MODIFIED「只读 verify 与失败快返」；scenario「尾部非零退出必须有 phase 归属」「尾部非零退出且全部已记录时不补写」「非信号异常退出路径不适用绑定要求」「首个阶段开始前收到信号时不适用绑定要求」「no-interrupt 前置失败阻断下游」；Design §10 ③、§6.4 路径 ①②⑥；Plan Task 1 Step 1、Task 2 Step 1、3–4）

## 3. 条件阶段 upgrade

- [ ] 3.1 三个升级 helper 的返回码契约统一为「`2`＝成功升级、`0`＝无需升级、`1`＝升级失败（两种模式都不再 `exit 1`）」，失败记录统一走 `handle_failure`；验证：现成落点 `TestUpgradePiMcpAdapter`、`TestUpgradeVerdictKeepsProbeAuthoritative` 仍绿且新增断言 helper 失败在普通模式下也使阶段返回非零（对应 requirement「升级阶段条目、计数与失败摘要」；scenario「升级失败时 phase 摘要与 steps 一致」；Design §4.2 C4、§10 ⑦；Plan Task 3 Step 1–5）
- [ ] 3.2 实现 `do_upgrade_phase` 并以 `run_required_phase "upgrade" do_upgrade_phase` 接入 `base-tools` 与 `openspec` 之间，维护 `updated`/`skipped`/`failures`/`attempted_count`（`failures` MUST NOT 复用 `FAILED_COUNT`；no-interrupt 首错快返时未被调用的目标不计任何计数）、`action` 二值与固定格式 `error` 摘要；验证：普通模式用例断言 `result=skipped`+`action=upgrade-checked`+`skipped=5`（全部已最新）与 `result=success`+`action=upgrade-tools`+`updated≥1` 且 `updated + skipped + 失败工具数 == 5`，失败用例断言 phase `error` 与 `steps[]` 同名 `failed` 项的 tool/latest/current 三元组相等，快返用例断言 `skipped == 0`（对应 requirement「升级阶段条目、计数与失败摘要」与 MODIFIED「五阶段编排与结构化阶段报告」「升级范围与镜像透传」；scenario「全部工具已最新时 upgrade 条目为已执行无变更」「至少一个工具成功升级时计数为正」「升级失败时 phase 摘要与 steps 一致」「no-interrupt 首错快返不伪计 skipped」「未传 --upgrade 时不出现 upgrade 条目」「首次运行完成五阶段并报告 Git 与链接元数据」；Design §10 ⑥、⑦；Plan Task 3 Step 1–5）
- [ ] 3.3 升级失败的中止与续跑语义落地：`--no-interrupt` 记 `failed` 并把下游四项记为 `not-run`（`reason=upstream-failed:upgrade`），普通模式记 `partial` 并继续；验证：`run --upgrade --no-interrupt` 用例断言六项顺序、`overall=failed`、`exit_code=1`、下游零写入，普通模式用例断言 `upgrade.result=partial` 且下游继续（对应 requirement「中止时未执行阶段写入 not-run 条目」与 MODIFIED「升级范围与镜像透传」「只读 verify 与失败快返」；scenario「升级钩子失败时下游显式 not-run」「升级未达 latest 记为失败」「普通模式 partial 续跑并统一输出」；Design §10 ②；Plan Task 3 Step 1、3–4）

## 4. eval 断言器与 eval 单测

- [ ] 4.1 调整 `eval/install/assertions.py`：字段/`result`/`error`/计数检查覆盖报告中出现的全部 phase 条目（含 `upgrade`）、`result` 五值闭集且未知值判红、`not-run` 与 `error` 以 `interrupted:` 开头的条目跳过「零写入应 `skipped`」与「Git 四字段非空」检查、正写入允许 `success`/`partial`/`failed`（只改诊断文案）、中止回执判据钉死为「存在 `result=not-run` 条目」、投影/链接实体锚点保持判红仅换精确文案；验证：`python3 -m unittest discover -s eval/tests -t . -v` 中新增用例全绿且 `phases: []` 仍判红（对应 requirement「not-run 条目字段契约」「中止时未执行阶段写入 not-run 条目」「阶段专属字段与 not-run 字段约束」；scenario「not-run 条目字段取值固定」「not-run 不得被读成自身失败或已执行无变更」「被信号打断的 in-flight 条目只带九个基础字段」；Design §9.1；Plan Task 4 Step 3–4）
- [ ] 4.2 新增 eval 单测覆盖：含 `not-run` 条目不判红、含 `upgrade` 条目（`success`/`skipped`/`partial`+正写入）字段与计数校验生效、`not-run` 回执的实体锚点仍判红且文案含「阶段未执行(not-run)」、`phases: []` 仍判红、未知 `result` 取值判红、含 `interrupted:` 条目不因缺 Git 字段判红；验证：同一 eval 单测命令全绿（对应 requirement「not-run 条目字段契约」「阶段专属字段与 not-run 字段约束」；scenario「not-run 条目字段取值固定」「not-run 不得被读成自身失败或已执行无变更」「被信号打断的 in-flight 条目只带九个基础字段」；Design §9.2；Plan Task 4 Step 1–2、4）

## 5. 呈现契约与条款对账

- [ ] 5.1 同步 `SKILL.md` 呈现契约（`--upgrade` 条件阶段、`not-run` 呈现规则与 `reason`、信号 in-flight 提示可能存在部分写入且该条目只带九个基础字段、`skipped` 与 `not-run` 的区分、完成声明不得把 `not-run` 或 in-flight `failed` 算作通过）；验证：`TestSkillContract` 新增断言通过且禁用短语闭集不回归（对应 MODIFIED requirement「SKILL.md 三步调用契约」与 ADDED「信号中断的 in-flight 终态」；scenario「模型用项目根的一次调用完成 pre-check」「调用上限与失败不得被临场编排绕过」「未传 --upgrade 时不出现 upgrade 条目」「信号中断时 in-flight 收尾且下游 not-run」；Design §8；Plan Task 5 Step 1–5）
- [ ] 5.2 修订 `tests/skill-clause-map.md`：`PC-REPORT-01`/`PC-SKILL-03` 随条件阶段改措辞，新增 `PC-REPORT-06`（not-run 字段契约）、`PC-REPORT-07`（条件阶段 upgrade 与 action/计数）、`PC-FAIL-03`（中止可审计、abort cause 与 in-flight 收尾）、`PC-UPG-01`（升级 phase 计数公式与 error 一致性）；验证：表中每条新增条款行均指向本 change 落地后的实际测试名（对应 MODIFIED requirement「SKILL.md 三步调用契约」；scenario「模型用项目根的一次调用完成 pre-check」；Design §7.8；Plan Task 5 Step 3–4）

## 6. 回归与基线守卫

- [ ] 6.1 把 `tests/test_pre_check.py:1128` 的 `result` 闭集断言防御级扩展为含 `not-run`，新增用法错误回执 `phases == []` 断言（`test_usage_errors_missing_unknown_duplicate_and_help`、`test_usage_error_after_parsed_subcommand_keeps_action`），并核对 `schema` 相关断言（`:1189/1204/1236/1245/1277`）与 `SKILL.md` 顶层 `schema` 零改动；验证：该组用例仍绿且 `grep -n 'cadence.skill-receipt/v1'` 结果与改动前一致（对应 MODIFIED requirement「五阶段编排与结构化阶段报告」与 ADDED「中止时未执行阶段写入 not-run 条目」；scenario「未传 --upgrade 时不出现 upgrade 条目」「计划未建立时不写 not-run」；Design §9.3、§4.4、§10 ⑧；Plan Task 6 Step 1、3）
- [ ] 6.2 全量回归与基线自检：pre-check 单测、eval 单测、`tests/integration_pre_check.sh`、`bash -n` 与 bash 3.2 兼容自检（无关联数组、无 Bash 4+ 特性、`set -u` 下收尾器不失败）；验证：全部命令返回 0，幂等重跑仍为五项 `skipped`、零 `not-run`、目标树 diff 为空，用法错误回执 `phases[]` 仍为 `[]`（对应 MODIFIED requirement「幂等重跑与 precheck-v2 基线守卫」「只读 verify 与失败快返」与 ADDED「中止时未执行阶段写入 not-run 条目」；scenario「已初始化项目二次运行零写入」「幂等重跑不产生 not-run 条目」「基线对照拒绝非目标变更」「计划未建立时不写 not-run」；Design §10 ①、④、⑧、§11；Plan Task 6 Step 2–4）

## Workflow follow-up

- 联合双审通过并实施完成后，按 OpenSpec sync/archive 收尾本 change。
- 归档后核对主 spec 中 5 个 MODIFIED 块整块替换、10 个 ADDED requirement 并入且行为未丢失。
