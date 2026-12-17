# Proposal

## Why

Cadence-skills 要求完整 Design 与完整 change+Plan 各经过两份独立审查，但当前分发的 L1 协作规则把「选角、派工、审查与复核方式」指向仓库外的用户级配置实体 `cadence-subagents-config`。Cadence-skills 仓库本身不含 agent 定义或派工规则，同事环境没有这份配置时，流程只剩「必须双审」的门槛，却没有可执行的审查路径。

完整技术方案已完成独立双审并按本任务确认策略放行：`cadence/designs/2026-12-16_技术方案_双审执行机制去耦_v1.3.md`（冻结 sha256 `f00092488ce660f3cf87ba92560697c2702f98493e87f2aab28429472fd23f64`；该文件 §11 记录用户决定，含「跳过本任务剩余人工确认，Design 双审与联合双审照常执行」）。本 change 把该 Design 的契约面落成可引用的 requirement 与 scenario。

## What Changes

- L1 协作规则由 v2 升到 v3：双审相关段落改写为「Cadence-skills 定义双审结果契约与最低执行要求，宿主负责执行方式」，删除对外部配置实体的直接依赖；规则不再点名任何角色名、模型、轮转、派工或加载逻辑。
- 双审契约写明：两份审查针对同一冻结版本、审查者未参与执笔且彼此独立、结论提交前不互相传阅、每份结果列出所审版本/覆盖范围/依据/阻断项/建议项并明确通过与否；两份均通过、阻断关闭、审后差异核验记录齐备后才可签收。
- 宿主能力选择与无能力降级：宿主能提供两个独立审查上下文时按宿主机制派审；不能时不读取、不猜测宿主私人配置路径，向用户说明需要两份独立审查并请求安排两名审查者或两个独立会话。
- 不足两份独立审查时停在「待审」并报告缺口；作者自审、复读、自我总结、模型自检、单份审查或未执行的审查一律不得计作通过，也不得把「没有审查工具」当作豁免。
- 复核人与集成人分离：复核人必须是未参与该批材料执笔的一方，执笔人不得复核自己材料的实质结论；集成人对仅错字/格式/链接差异的事实核对不构成独立复核。
- 迁移输入补齐：当前分发的 v2 正文（sha256 `455bbd9d…`，来自 commit `e9004587`）与既有历史快照 `workflow-v2-f6a0d281.md` 不是同一份正文，须新增逐字副本作为历史来源，使无本地基线的 v2 项目升级时不再把框架行静默抽进用户 overlay。
- OpenSpec 上下文迁移闭环：模板 context 中「已按代理协议核验」旧句改写为与 v3 复核契约一致，被取代的旧行按字段级退役清单登记（登记值为去掉 YAML 缩进后的整行），避免已安装项目新旧两句静默并存。
- 版本字样与条款对账同步（L1 当前版本、受支持旧版、历史来源范围、退役 context 行计数），`merge-semantics.md` §12 按该节惯例**追加**本次对账条目，不改写既有带日期条目。
- 本仓根 `openspec/config.yaml` 按脚本口径与合并候选一致（`verify` 的 `openspec_config` 项为 ok），不按字节比较。
- 测试覆盖两套夹具（已分发 v2 正文纯框架 / 加用户追加行）与两条路径（有 manifest 基线 / 无基线），以及退役条款精确迁移、用户改写保留、dry-run 与 apply 计划一致、二次 apply 幂等与 `verify` 健康。

### 非目标

- 不修改外部配置仓库，不复制其 agent 定义、角色表、模型配置、派工比例、通道运维或停派窗口到 Cadence-skills。
- 不要求 Cadence-skills 调用宿主 API、读取用户级配置目录、探测本地 agent 文件，或安装/配置宿主。
- 不更改双审门槛本身：Design 与联合包仍各需两份独立审查；用户免确认只免人工确认，不免双审。
- 不修改 `eval/` 中用于回放/评分的角色名与转录夹具。
- 不改 L0 v6 的通用双审路由短句，不新增 L0 版本；不改 OpenSpec receipt schema、pre-check 行为或其他 skill；不改跨客户端子代理 MCP 可见性说明。
- 不回写历史设计、归档 OpenSpec、legacy 入口、既有历史快照与 `merge-semantics.md` §12 的历史对账条目。
- 不新增运行时服务、插件、Hook 或 Cadence-skills 自带 agent 配置。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `routing-conformance`: 修改「OpenSpec 工作包与 Superpowers Plan 必须可追溯」——审后差异第一档范围由「仅测试路径」扩为「实施位置或测试路径」，复核主体由「代理协议规定的接地侧」改为「结论受影响的那一侧原审查者」，授权语义变更的核对依据由「代理协议」改为本仓复核契约；并往「配置升级精确迁移旧工作流条款」补一条场景，钉死被取代 context 旧行的字段级精确迁移口径。
- `managed-rule-lifecycle`: 往既有 requirement「L1 框架规则升级必须保护无法识别的本地内容」新增场景——已分发 v2 正文在无本地基线时的升级判定与基线来源、含用户追加行时的 `replace` 判定与 overlay 边界、有 manifest 基线时的升级路径；既有 v1 场景保留。
- `progressive-context-routing`: 修改「路由门禁必须失败关闭」与「任务人工确认与交付去向」——不足两份独立审查时停止当前阶段并报告待审、宿主无派审能力时的降级路径、双审记录要素、签收条件（两份均通过、阻断关闭、审后差异核验记录齐备）、复核人资格与集成人事实核对的边界。

## Impact

- 规则模板与投影：`cadence-init/skills/rule-config/references/rules/openspec-superpowers-workflow.md`（L1 当前模板，v2 → v3）、`.claude/rules/openspec-superpowers-workflow.md`（当前生效投影，与模板逐字节一致）。
- 历史迁移输入：`cadence-init/skills/rule-config/references/rules/l1-history/workflow-v2-e9004587.md`（新增，当前分发 v2 正文逐字副本）。
- 安装器：`cadence-init/skills/rule-config/scripts/rule-config.py`（仅在字段级退役清单常量登记被取代的 OpenSpec context 旧行；不改 L1 分类与历史识别逻辑）。
- OpenSpec 配置模板与本仓根配置：`cadence-init/skills/rule-config/references/openspec/config.yaml`、`openspec/config.yaml`。
- 文档与对账：`cadence-init/skills/rule-config/SKILL.md`、`cadence-init/skills/rule-config/references/merge-semantics.md`、`cadence-init/skills/rule-config/tests/skill-clause-map.md`、`README.md`。
- 测试：`cadence-init/skills/rule-config/tests/test_workflow_overlay_history.py`、`cadence-init/skills/rule-config/tests/test_workflow_upgrade.py`；`verify-managed-lifecycle.sh` 的模板/投影一致性断言（D6）无需新增。
- 无 **BREAKING** 契约变更：L1 仍走既有「manifest 优先、历史快照兜底、用户差异入 overlay、apply 幂等」语义；双审门槛不变，只改变审查执行方式的归属与无能力时的诚实降级。
