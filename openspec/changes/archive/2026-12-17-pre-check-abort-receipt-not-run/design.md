# Design

## Context

本 change 的架构边界、权衡与失败处理全部来自已独立双审并经用户确认的完整 Design：`cadence/designs/2026-12-16_技术方案_pre-check回执中止语义_v1.4.md`（送审版 sha256 `619eb98c1a77a527aa87b35d70b1511c73d66ff985a98394b94b4604e52dc4b6`，该文件 §15 记录用户对 Q1–Q5c 的裁决）。本文件只做引用与浓缩，**不另起一套设计**；动机见 `proposal.md` 的 Why，行为契约见 `specs/pre-check-scripted-execution/spec.md`。

已核实的现状约束（详见 Design §3）：

- 脚本 `cadence-init/skills/pre-check/scripts/pre-check.sh` 使用 `set -u`、**不使用** `set -e`；EXIT trap 定义在 `PHASE_CURRENT_*` 初始化之前，收尾器引用的新变量必须在 trap 之前初始化，否则中止时 stdout 无 JSON。
- 升级块夹在 `base-tools` 与 `openspec` 之间，**不被 `run_phase` 包裹**；三个升级 helper 成功升级返回 `2`、普通模式失败落到 `return 0`、`--no-interrupt` 下直接 `exit 1`（绕过 `phase_finish`）。
- `run_phase` 把任意非零 rc 判 `failed`；`handle_failure` 按 phase 去重记录失败，`FAILED_COUNT` 只服务 `overall` 与尾部退出判定。
- 消费方：`eval/install/assertions.py`（`expected_phases` 五项、`result` 与计数字段校验、Git 四字段、投影/链接实体锚点）、`tests/test_pre_check.py`（三处截断断言、`:1128` 闭集断言、信号回执断言）、`tests/integration_pre_check.sh`（幂等重跑）、`SKILL.md` 呈现契约、`tests/skill-clause-map.md` 条款对账。

## Goals / Non-Goals

**Goals:**

- 升级钩子获得独立 phase 条目，失败在两种模式下都有 phase 归属与非空 `error`。
- 中止时计划内未执行阶段显式写入 `not-run` 条目并附可机读 `reason`；信号中断时 in-flight 有终态条目；非信号异常退出时 in-flight 缺席但下游仍有 `not-run`。
- `result` 单字段即可区分「已执行且零变更」（`skipped`）与「未执行」（`not-run`）。
- 成功、幂等与 `check` 路径的回执结构不变。

**Non-Goals:**

- 不改探针解析与升级判定（PR #123 已定）、不改五阶段执行顺序与写入行为、不改 `run_phase` 默认 `result` 判定与 `phase_finish` 九字段拼装。
- 不改 `warnings[]` 语义、信号退出码（129/130/143）与用法错误退出码（2）。
- 不引入新依赖，不使用关联数组（macOS bash 3.2 兼容）。
- 不在脚本内预判或放宽 eval 断言器的判定严格度（见 Decisions D8）。

## Decisions

**D1｜`not-run` 表达方式：方案 A（`result` 闭集 4→5）+ 子方案 A-1（`reason` 字段）。**
`skipped` 继续表示「已执行且零变更」，幂等与 verify 验收线一字不改。否决方案 B（新增 `ran` 布尔字段：语义二分落在第二字段，只读 `result` 的消费方继续分不清，且字段增长更多）与方案 C（把 `skipped` 改名 `noop`：需整体重写幂等基线验收线，与本 change 目标无因果关系）。`error` 保持 `null`，中止原因不占 `error`（反 A3）。依据：Design §4.1、§6.2。

**D2｜条件阶段 `upgrade`：仅 `--upgrade` 时出现，位置固定在 `base-tools` 与 `openspec` 之间。**
未传 `--upgrade` 时 `phases[]` MUST NOT 出现该条目（不写 `not-run`，以免稀释语义）。位置不可移动：投影布局随 CLI 版本变化，升级必须先于 `openspec`，否则 `--no-interrupt` 下 phase 失败先于升级发生，`--upgrade` 永不可达。依据：Design §4.2、§6.1。

**D3｜单一写入点：EXIT trap 内的收尾器 `finalize_abort`，在 `emit_report` 之前调用。**
信号路径只有 EXIT trap 必经；再在主流程或屏障各写一份会形成三个漂移源。配合把三个升级 helper 的 `exit 1` 改为 `return 1`，使正常中止路径的 phase 条目仍由 `phase_finish`（唯一生产者）产生，收尾器只承担「关闭被信号打断的 in-flight phase」与「补写计划内未记录的 phase」。`report_status=$?` MUST 在调用收尾器之前捕获。依据：Design §4.3、§4.3.3。

**D4｜abort cause 显式写入，禁止反推。**
信号 trap 先写 `ABORT_SIGNAL` 再 `exit 129/130/143`；阶段屏障在返回非零前写 `ABORT_PHASE`。禁止由回执内容反推**中止原因**；但允许且要求从 `PHASES_JSON` 解析**已记录 phase 集合**——两者是不同对象。阶段自身返回 129/130/143 一律按普通 rc 处理（`ABORT_SIGNAL` 为空），保证与真实信号互不串味。依据：Design §4.3.1、§6.4 路径 ④。

**D5｜「每 phase 恰好一条」采用单一 canonical 状态（`PHASES_JSON`）。**
`phase_finish` 只追加 `PHASES_JSON`，不维护第二状态变量；收尾器按条目前缀 `{"phase":"<name>"` 解析已记录集合。不选 critical section 方案：临时 `trap '' HUP INT TERM` 会丢弃窗口内信号，削弱「信号必中止」。依据：Design §4.3.3 第 3 条。

**D6｜边界与补写算法。**
边界按序取：in-flight 名（信号、异常退出）→ `ABORT_PHASE`（屏障路径，`phase_finish` 已清空 in-flight）→ 计划中最后一个已记录 phase；前两者皆空且无已记录项时边界视为计划起点之前（全部计划项为候选）。只补「边界之后且未记录」的计划项；不补已记录项，不补边界之前（含边界本身）的项。边界本身不补 `not-run`：in-flight 由终态条目或缺席处理，`ABORT_PHASE` 已由 `phase_finish` 记为 `failed`。依据：Design §4.3.2。

**D7｜`schema` 保持 `cadence.skill-receipt/v1`（用户裁决 Q4）。**
`not-run` 取值与 `reason` 字段是该 schema 的增量扩展；未知 `result` 取值按非成功处理。代价：仓库外严格枚举 `result` 的消费方仅在中止回执上受影响（残余风险）；收益：严格比对 `schema` 的消费方（含 Aria）在所有回执上不受影响，四技能无需协同。依据：Design §4.4、§15。

**D8｜eval 断言器的判据钉死为「报告中存在 `result=not-run` 条目」。**
缺项检查仍只针对固定五项；字段/`result`/`error`/计数检查覆盖报告中出现的全部 phase 条目（含条件阶段 `upgrade`）；`result` 合法集合为五值闭集，未知值判红（失败关闭）；`not-run` 开零写入与 Git 四字段例外；「有写入必须 `success`」放宽为允许 `partial`/`failed`（用户裁决 Q5b，verdict-neutral，只改诊断文案）；投影/链接实体锚点**保持判红**，仅换精确文案。禁止把判据写成「`overall != success` 或存在 `not-run`」——那会让普通模式 `partial` 回执跳过锚点核对。依据：Design §9.1、§9.2。

**D9｜升级计数与失败摘要。**
`attempted_count` 每实际调用一个升级目标 +1；`failures` 每个失败目标单独 +1，**MUST NOT 复用 `FAILED_COUNT`**（`handle_failure` 按 phase 去重，不能代表升级目标失败数）。成功升级计 `updated`、无需升级计 `skipped`、失败两者都不计；`created`/`conflicts` 恒 0。普通模式跑完五目标时 `updated + skipped + failures == 5`；`--no-interrupt` 首错快返时等于 `attempted_count`，未被调用的目标 MUST NOT 伪计 `skipped`。失败 phase `error` 为固定格式 `<tool>: <latest> → <current>`，多工具以 `; ` 连接，且与 `steps[]` 同名 `failed` 项的 latest/current 逐字一致（同一次探测结果，不得二次探测）。`action` 取二值（用户裁决 Q5a）。依据：Design §4.2、§6.3、§15。

**D10｜delta 结构受 OpenSpec 严格校验的 500 字符描述上限约束。**
「五阶段编排与结构化阶段报告」的描述需同时承载条件阶段、五值闭集与 schema 规则，原文已超上限；按 OpenSpec 指令，把阶段专属字段约束与四层软链/Codex 扁平布局拆为两个 ADDED requirement（各自带 scenario），MODIFIED 块保留原 header 与全部原有 scenario。同理，「升级阶段条目、计数与失败摘要」以 ADDED requirement 承载，原「升级范围与镜像透传」只在 scenario 层补中止语义。**行为不丢失、不新增契约面**，只是 delta 的分块方式。delta 共 5 个 MODIFIED + **10 个 ADDED** requirement。依据：OpenSpec specs 指令（MODIFIED 保留整块、移除的行为另立 ADDED）。

**D11｜中止原因三档与边界三档解耦（补 D6 的原因绑定）。**
边界（补写范围）与原因（`reason` 取值）是两个独立维度：边界按序取 in-flight 名 → `ABORT_PHASE` → 计划中最后一个已记录 phase → 无已记录项时为计划起点之前；`reason` 按中止原因三档取 `ABORT_SIGNAL` 非空 → `signal:<SIG>`；否则 `ABORT_PHASE` 非空 → `upstream-failed:<phase>`；两者皆空 → `unexpected-exit:rc=<n>`。**计划已建立但首个 `phase_begin` 之前收到信号**（in-flight 空、屏障空、无已记录项）因此落「全部计划项为候选 + `reason=signal:<SIG>`」，不得判成 `unexpected-exit`。依据：Design §4.3.2 第 3 条、§4.3.3 第 1 条；Plan P5。

**D12｜阶段专属字段只对「已完成」阶段强制；in-flight 条目只带九个基础字段。**
`phase_finish` 未执行时阶段专属字段尚未产出，因此 `error` 以 `interrupted:` 开头的 in-flight 条目与 `not-run` 条目一样 MUST NOT 携带 Git 四字段或 `source_entries`/`layers[]`；eval 断言器的 Git 四字段非空检查对这两类条目一并跳过（verdict-neutral：中止回执的实体锚点断言仍判红）。「部分写入可能存在」的提示只写 stderr，不新增 JSON 字段。依据：Design §4.3.5、§7.7、§9.1。

**D13｜「失败必须绑定 phase 条目」的适用范围＝路径 ①②③④⑥ 的**阶段执行期间**；路径 ⑤ 与「首个阶段开始前收到信号」不适用。**
Q3(a) 已定案后信号路径在**阶段执行期间**有 in-flight 终态条目、序列完整，因此适用绑定要求；非信号异常退出（in-flight 缺席）不适用；**计划已建立但首个阶段尚未开始时收到信号**时全部计划项都是 `not-run`、不存在可绑定的 `failed` 条目，该窗口同样不适用。依据：Design §4.3.4、§15（Q3/Q5c 裁决）；Plan P3。

## Risks / Trade-offs

- **[仓库外消费方严格枚举 `result`]** → 保持 v1 的残余风险，仅中止回执携带 `not-run`；缓解：规格写明未知值按非成功处理，eval 断言器未知值判红，仓库内唯一闭集断言（`tests/test_pre_check.py:1128`）按防御级纳入 `not-run`。
- **[收尾器自身在 `set -u` 下失败，导致中止时 stdout 无 JSON]** → 所有新变量在 EXIT trap 定义前初始化；`report_status=$?` 在收尾器之前捕获；收尾器不向 stdout 写任何非 JSON 内容。
- **[重复条目或顺序错乱]** → 单一 canonical 状态 + 「按计划顺序一次性遍历」；v1.0 的「先补 not-run、后关闭 in-flight」顺序已废止。
- **[信号窗口丢信号 / `$?` 被清零]** → 不使用临时 `trap ''` 的 critical section；`emit_report` 与 `finalize_abort` 入口各自 `trap '' HUP INT TERM` 保持；EXIT trap 的顺序固定为「**先 `report_status=$?`、再 `trap '' HUP INT TERM`**」——`trap` 是成功返回的命令，若先执行它，`$?` 会被清零（实测 bash 5.3：`trap 'trap "" INT TERM; s=$?; …' EXIT; exit 143` 捕获到 0，改成先捕获再忽略则捕获到 143），导致失败时 `emit_report` 不被调用、`finalize_abort` 收到 0 写出 `unexpected-exit:rc=0`。两者之间只隔一条赋值，窗口可忽略。
- **[升级计数伪计 `skipped` 把「未执行」写成「已执行且无变更」]** → 计数口径写进规格与不变量；no-interrupt 快返下未被调用的目标不计任何项。
- **[eval 锚点核对被静默放宽]** → 判据钉死为「存在 `not-run` 条目」，投影/链接实体断言保持判红，只改文案；`phases: []` 必须继续判红。
- **[SKILL.md 同步引入禁用短语导致 `TestSkillContract` 假红]** → 呈现文案只描述报告字段与语义，不写安装/软链/流程命令字面量。

## Migration Plan

1. 先落回执契约与收尾器骨架（`not-run` 序列化、计划表、EXIT trap 接入），再落 abort cause 与信号终态，再落条件阶段 `upgrade` 与 helper 返回码契约——每步都有独立可跑的测试与提交。
2. eval 断言器与 SKILL.md/条款对账表在脚本行为稳定后同步；`eval/runner/mock_cli.py` 与 `tests/integration_pre_check.sh` 的成功路径**不改**。
3. 回滚：各步骤为独立提交；回滚按提交逆序即可，成功/幂等/`check` 路径的回执在任一中间步骤都不变，无数据迁移。
4. 归档时 delta 的 5 个 MODIFIED 块整块替换主 spec 对应 requirement；10 个 ADDED requirement（含拆分承接的「阶段专属字段与 not-run 字段约束」「Superpowers 四层软链与 Codex 扁平布局」与新增的「升级阶段条目、计数与失败摘要」）并入主 spec，行为不丢失。

## Open Questions

无。Q1–Q5c 已由用户裁决（见 Design §15）；实现细节层面的定案（P1–P8）由实施 Plan `cadence/plans/2026-12-16_计划文档_实施_pre-check回执中止语义_v1.0.md` 给出并回指 Design 章节。
