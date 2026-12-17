# Design

> 权威来源：`cadence/designs/2026-12-16_技术方案_双审执行机制去耦_v1.3.md`（冻结 sha256 `f00092488ce660f3cf87ba92560697c2702f98493e87f2aab28429472fd23f64`）。本文件只持久化该 Design 的架构边界、职责、权衡、失败处理与迁移策略，不重新设计；动机见 `proposal.md`。

## Context

- 当前分发 L1 模板 `references/rules/openspec-superpowers-workflow.md` 与生效投影 `.claude/rules/openspec-superpowers-workflow.md` 逐字节相同（sha256 `455bbd9d…`，来自 commit `e9004587`），版本标记为 HTML 注释行 `<!-- cadence-framework-rule:openspec-superpowers-workflow:v2 -->`。
- 该正文与既有历史快照 `references/rules/l1-history/workflow-v2-f6a0d281.md`（sha256 `5b6103ae…`，#119 送审版正文）**不是同一份**，差异在第 33、37、41–42 行；已分发正文当前不在任何历史来源中。
- `rule-config` 的 L1 识别有两处并行逻辑：`classify_l1`（内容等于当前模板 → `skip`；命中任一历史正文 → `upgrade`；否则 → `replace`）与 overlay 基线 `_rule_overlay_base` → `_historical_l1_base`（优先 manifest 基线，其次按 `KNOWN_L1_VERSIONS` 认领框架行）。`KNOWN_L1_VERSIONS` 由 `references/rules/l1-history/*.md` 目录 glob 自动加载。
- 后果：无本地 manifest 基线的 v2 项目升级时，已分发正文既不等于新模板也不命中历史正文，第 33、37、41、42 行（含点名外部配置实体的第 41 行）会被当作项目差异抽进 overlay，且基线来源仍报 `historical-v2`、不触发 `BASE_MISSING`——静默泄漏。
- OpenSpec 配置合并 `merge_yaml` 按 `splitlines()` 精确比较退役清单 `_RETIRED_CONTEXT_LINES` / `_RETIRED_ARTIFACT_RULES`；登记值带 YAML 缩进会静默不命中，导致新旧两句并存且 `verify` 不报漂移。
- 根 `openspec/config.yaml` 经 `yaml.safe_dump` 重渲染，键序与引号风格与模板不同，一致性只能按脚本口径判定。

## Goals / Non-Goals

**Goals:**

- 把「双审要达到什么结果」留在 Cadence-skills，把「宿主如何启动独立审查者」交给当前客户端；规则不点名任何角色名、模型、轮转、派工或加载逻辑。
- 为两批材料（完整 Design、完整 change+Plan）各自定义审查视角、独立性、通过条件、复核人与集成人，以及审后差异的三档核验范围。
- 宿主无自动派审能力时给出诚实可执行的降级路径；不足两份独立审查时停在「待审」并报告缺口。
- 按既有迁移方式把 L1 从 v2 升到 v3，保护已安装项目的用户改写、overlay 与重跑幂等，并让 OpenSpec 主规格与实现同步。

**Non-Goals:**

- 不修改外部配置仓库，不复制其 agent 定义、角色表、模型、派工比例、通道运维或停派窗口。
- 不要求 Cadence-skills 调用宿主 API、读取用户级配置目录、探测本地 agent 文件或安装/配置宿主。
- 不改双审门槛本身，不改 `eval/` 的角色名与转录夹具，不改 L0 v6、不新增 L0 版本，不改 OpenSpec receipt schema、pre-check 行为或跨客户端 MCP 说明。
- 不回写历史设计、归档 OpenSpec、legacy 入口、既有历史快照与 `merge-semantics.md` §12 的历史对账条目。

## Decisions

### D1 契约归属：Cadence-skills 定义结果契约，宿主负责执行方式

- **选择**：规则只定义审查对象、两个独立视角、独立性与通过条件；支持派发的宿主用自己的工具与配置，不支持时由用户安排两个独立审查上下文/审查者。
- **备选**：A 只删去外部仓库名（把具体缺失依赖换成抽象缺失依赖，无配置环境仍无路径）；C 把 agent 配置作为可选组件分发（把宿主专有实现重新带进通用 skill 包，与独立用户级配置重复）。均不选。

### D2 历史迁移输入与执行顺序

- 新增 `references/rules/l1-history/workflow-v2-e9004587.md`，内容为当前分发 v2 正文的**逐字副本**（后缀沿用既有约定＝产生该正文的 commit sha 前缀）；既有 `workflow-v2-f6a0d281.md` 与 v1 五份快照原文不改写。
- `KNOWN_L1_VERSIONS` 由目录 glob 自动加载，**不改** `classify_l1` / `_historical_l1_base` 的分类与历史识别逻辑。
- **执行顺序不可颠倒**：先逐字复制当前模板生成新快照并断言 sha256 为 `455bbd9d…`，再改模板与投影。顺序颠倒会使快照取到 v3 正文，历史识别静默失效。

### D3 退役条款登记的值口径

- 改写 `references/openspec/config.yaml` 的 context 行时，被取代的旧行登记进 `_RETIRED_CONTEXT_LINES`（若涉及 artifact 规则则进 `_RETIRED_ARTIFACT_RULES`）。
- **登记值必须是去掉 YAML 缩进后的整行**：`merge_yaml` 按 `splitlines()` 精确比较，带缩进会静默不命中。
- 登记只改常量，不触碰分类与历史识别逻辑。

### D4 本仓根配置的一致性口径

- 模板改写后本仓重跑 rule-config apply；一致性以脚本口径判定：**根配置与 S7 合并候选一致、`verify` 的 `openspec_config` 项为 ok**，不按字节比较（根文件经 `yaml.safe_dump` 重渲染）。

### D5 对账文档：同步版本字样，§12 只追加

- `merge-semantics.md` 同步当前版本字样（§0.1 L1 版本行、§3 前言、L1-01~L1-07 表含 L1-03 历史来源范围、§11.6、§11.7 退役 context 旧行计数、OS-N6 的已退役工作流条款计数）；**§12 不改写既有带日期条目，按该节惯例追加本次对账条目**。
- 版本字样散落多处：实施时若发现本 Design 未列出的新位置，须一并同步，不得只改已列位置。

### D6 复核人、集成人与审后差异三档

- 复核人必须是未参与该批材料执笔的一方；**执笔人不得复核自己材料的实质结论**。定向复核优先由结论受影响的原审查者执行；原审查者不可得时由另一名未参与执笔的审查者执行；仍不可得时该批保持「待审」，不得签收。
- 集成人负责合并本批材料，对仅错字、格式或链接的差异做事实核对；该核对**不构成独立复核**，不得记为「复核通过」，也不得替代复核人。
- 三档范围（与既有 `routing-conformance` 规格对齐）：仅实施位置或测试路径改变、契约/场景映射/验收不变 → 结论受影响的那一侧原审查者；权限、授权、旧数据行为或验收语义改变 → 所有结论受影响的审查者（授权语义改变时两侧并行核对实现行为与权限契约）；仅错字、格式或链接 → 集成人事实核对。
- 无派审能力时定向复核同样走人工/独立会话路径；凑不齐复核人时保持「待审」。

### D7 记录要求

- 每批交接记录含：材料文件清单与冻结版本；两份审查的审查者/上下文标识、审查视角、结论及阻断项；每项阻断的处置依据；审后到交付版的差异、受影响结论、复核人与结果；无派审能力时额外记录「人工/独立会话」方式；尚未完成两份审查时记录待审状态与阻塞原因，不得记录为通过。
- 记录默认落在该批产物自身的交接记录中；项目已另有评审记录约定时从其约定，不强制新建目录。

### D8 测试夹具矩阵

- 四格夹具（两套正文 × 两条路径）：A1 纯框架＋无基线（判 `upgrade`、来源 `historical-v2`）、A2 纯框架＋manifest 基线（判 `upgrade`、来源 `manifest`）、B1 纯框架＋用户追加行＋无基线（判 `replace`、来源 `historical-v2`）、B2 纯框架＋用户追加行＋manifest 基线（判 `replace`、来源 `manifest`）。A1/A2 的 overlay 不发生写入；B1/B2 的用户行完整保留在 overlay，框架行不得混入。
- 观察点：分类取 S3 资产的 `conflict` 字段（`upgrade` / `replace` 的发布动作同为 `replace`）；基线来源取 `_rule_overlay_base` 的返回值——纯框架场景没有 overlay 写入记录，不能从报告动作的 `branch` 推断。
- 另覆盖：OpenSpec context 退役条款精确迁移（旧完整行 0 次、新行 1 次、近似用户句与其他字段保留）、用户改写保留、dry-run 与 apply 计划一致（预演零写入、预演动作与备份需求与发布实际结果对齐）、二次 apply 幂等、`verify` 健康。

## Risks / Trade-offs

- **无自动派审能力的环境增加人工协调成本** → 这是避免把「缺少工具」伪装成「审查通过」的明确代价；规则只承诺结果契约，不承诺每个客户端都能自动派审。
- **迁移正确性依赖「已分发 v2 正文被识别为历史正文」** → 用两套夹具 × 两条路径覆盖；含用户行的正文仍走 `replace` 分支，两者语义不同不得合并成一套夹具。
- **遗漏退役登记或登记值带缩进 → 新旧两句静默并存且 `verify` 不报** → 列为验收场景并写进 Plan 的验证命令（重跑后旧句 0 次、新句 1 次）。
- **保留历史 v2 快照意味着 skill 包历史资料仍可检索到旧配置名** → 这是版本迁移所需的历史记录，不表示当前规则仍依赖它。
- **版本字样散落多处** → §7.1 已列全部识别位置；实施时发现新位置须一并同步。

## Migration Plan

1. 生成 `workflow-v2-e9004587.md` 逐字副本并断言 sha256 为 `455bbd9d…`（模板与投影此时未改）。
2. 重写 L1 模板双审相关段落、版本标记升 v3，并同步 `.claude/rules/` 投影（保持逐字节一致）。
3. 改写 `references/openspec/config.yaml` 的 context 旧句，并在脚本字段级退役清单登记被取代旧行（去缩进整行）。
4. 本仓重跑 rule-config apply，使根 `openspec/config.yaml` 与合并候选一致；`verify` 的 `openspec_config` 项为 ok。
5. 同步 `SKILL.md`、`merge-semantics.md`（§12 追加）、`tests/skill-clause-map.md`、`README.md` 的版本字样与对账行。
6. 跑 rule-config 测试与 `verify-managed-lifecycle.sh`（含 D6 模板/投影一致性）。

**回滚**：目标项目的原文件已按既有备份屏障归档到 `cadence/legacy/<时间戳>/`；本仓侧回滚为还原模板、投影与新增快照，并移除本次新增的退役登记行（常量回退后已安装项目重跑会重新并存旧句，属已知且可接受的回滚后状态）。

## Open Questions

（无。用户决定已记录在 Design §11：方向、评测夹具、降级路径、L1 升 v3、确认策略与委托范围。）
