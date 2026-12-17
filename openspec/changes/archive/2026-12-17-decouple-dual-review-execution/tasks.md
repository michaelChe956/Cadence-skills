# Tasks

> 实施 Plan：`cadence/plans/2026-12-16_计划文档_实施_双审执行机制去耦_v1.0.md`（下称 Plan，Task 编号与本文件工作包编号一一对应）。
> 完整 Design：`cadence/designs/2026-12-16_技术方案_双审执行机制去耦_v1.3.md`（下称 Design，冻结 sha256 `f00092488ce660f3cf87ba92560697c2702f98493e87f2aab28429472fd23f64`；§8 为验收场景，§11 为用户决定）。
> 本文件只列高层工作包；精确文件、接口、命令、测试与提交步骤由 Plan 承载，子项验证统一写作「见 Plan Task X Step Y」。

> **顺序硬约束**：工作包 1 必须先于工作包 2 完成——先采集实施前基线、再生成历史快照、最后才改模板。模板一旦改成 v3，就再也取不到已分发 v2 正文，历史识别会静默失效。

## 1. 历史迁移输入与实施前基线

> 指向：managed-rule-lifecycle「L1 框架规则升级必须保护无法识别的本地内容」；scenario「无基线项目升级已分发 v2 工作流」；Design §4.2、§7.2、§8 ⑥⑪。

- [x] 1.1 采集实施前基线：逐项记录本次必须保持不变的资产哈希，作为工作包 6 的对照依据；验证见 Plan Task 1 Step 1
- [x] 1.2 新增已分发 v2 正文的历史快照，断言其内容哈希等于登记值、既有历史来源未被改写；验证见 Plan Task 1 Step 4–6
- [x] 1.3 落地快照识别用例，证明脚本分类与历史识别逻辑零改动即可识别该正文；验证见 Plan Task 1 Step 2–5

## 2. L1 模板升 v3 与投影同步

> 指向：progressive-context-routing「路由门禁必须失败关闭」「任务人工确认与交付去向」；routing-conformance「OpenSpec 工作包与 Superpowers Plan 必须可追溯」；managed-rule-lifecycle「L1 框架规则升级必须保护无法识别的本地内容」；scenario「宿主提供独立审查上下文时按宿主机制派审」「宿主无派审能力时请求独立审查」「不足两份独立审查时停在待审」「双审的独立性与记录要素」「复核人资格」「集成人事实核对不构成复核」「两份审查通过且阻断关闭后签收」「路径变更的恢复」「授权语义变更」「无基线项目升级已分发 v2 工作流」「已分发 v2 正文含用户追加行」「有基线项目升级已分发 v2 工作流」；Design §6.1–§6.4、§8 ①–⑧。

- [x] 2.1 重写双审相关段落为 v3 契约并升版本标记，同步当前生效投影；验证见 Plan Task 2 Step 1–5
- [x] 2.2 逐场景核对双审行为：正常派审、人工或独立会话降级、仅有作者会话、阻断未关闭、复核人不可得——每种情形给出规则依据、允许或阻止的下一步与留证要求；验证见 Plan Task 2 Step 6
- [x] 2.3 落地四格迁移夹具（纯框架 / 含用户追加行 × 有基线 / 无基线），并对账预演与发布（预演零写入、预演动作与备份需求与发布实际结果对齐）；验证见 Plan Task 2 Step 7–8

## 3. OpenSpec context 模板与退役条款登记

> 指向：routing-conformance「配置升级精确迁移旧工作流条款」；scenario「被取代的 context 旧行按字段精确迁移」；Design §4.2、§7.1、§8 ⑨。

- [x] 3.1 改写 context 旧句，并按去掉 YAML 缩进后的整行登记字段级退役清单；验证见 Plan Task 3 Step 3–4
- [x] 3.2 证明精确迁移（旧完整行 0 次、新行 1 次、近似用户句与其他字段保留）并对账预演与发布；验证见 Plan Task 3 Step 1–2、5

## 4. 本仓根配置同步

> 指向：routing-conformance「配置升级精确迁移旧工作流条款」；scenario「被取代的 context 旧行按字段精确迁移」；Design §4.2、§8 ⑩。

- [x] 4.1 按现有报告字段核对预演范围、仅在允许范围内发布，并以独立取证确认二次发布零写入；验证见 Plan Task 4 Step 1–4

## 5. 版本字样与条款对账

> 指向：progressive-context-routing「任务人工确认与交付去向」；managed-rule-lifecycle「L1 框架规则升级必须保护无法识别的本地内容」；routing-conformance「配置升级精确迁移旧工作流条款」；Design §7.1、§8 ⑤⑪。

- [x] 5.1 同步 `SKILL.md` 与 `README.md` 的现行 L1 版本表述，并移除把审查执行归属外部配置实体的说法；验证见 Plan Task 5 Step 1–2
- [x] 5.2 同步 `merge-semantics.md` 的版本字样与对账，§12 只追加本次条目；验证见 Plan Task 5 Step 3
- [x] 5.3 同步 `tests/skill-clause-map.md` 的 L1 条款对账行与测试 ID；验证见 Plan Task 5 Step 4
- [x] 5.4 限定在现行 L1 口径的防遗漏扫描（排除 L0 行、覆盖加粗写法）；验证见 Plan Task 5 Step 5

## 6. 回归与基线守卫

> 指向：managed-rule-lifecycle「L1 框架规则升级必须保护无法识别的本地内容」；routing-conformance「配置升级精确迁移旧工作流条款」；Design §7.2、§8 ⑤⑧⑩⑪。

- [x] 6.1 全量回归与集成 harness（含模板与投影一致性断言）；验证见 Plan Task 6 Step 1–2
- [x] 6.2 对照实施前基线逐项核对不变资产（既有历史快照、§12 既有条目、`eval/`、归档 OpenSpec、legacy 入口、L0 区块）；验证见 Plan Task 6 Step 3

## Workflow follow-up

- 联合双审通过并实施完成后，按 OpenSpec sync/archive 收尾本 change。
- 归档后核对主 spec 中三个 MODIFIED 块整块替换、行为未丢失：`routing-conformance` 两个 requirement、`managed-rule-lifecycle` 一个 requirement、`progressive-context-routing` 两个 requirement。
