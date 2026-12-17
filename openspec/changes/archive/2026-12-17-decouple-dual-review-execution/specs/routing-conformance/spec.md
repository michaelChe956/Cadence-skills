# routing-conformance 规格增量

## MODIFIED Requirements

### Requirement: OpenSpec 工作包与 Superpowers Plan 必须可追溯
系统 MUST 在同一阶段编写 change 与 Plan。工作包与 Plan 步骤 SHALL 双向引用，并能定位到 change、requirement 和 scenario。

#### Scenario: writing-plans 展开工作包
- **WHEN** Design 双审已通过且所需人工确认已满足，change 已有可引用的 requirement、scenario 和工作包编号
- **THEN** 立即调用 `writing-plans`，在 `cadence/plans/` 展开文件、接口、实施顺序和验证方法，草稿可在 Design 边界内相互校正

#### Scenario: Plan 与 OpenSpec 冲突
- **WHEN** Plan 的细化导致 change 与 Plan 出现分歧
- **THEN** 在已审 Design 边界内联合修订草稿，涉及 Design 范围、架构或验收边界变化时返回 Design 阶段

#### Scenario: 同版联合送审
- **WHEN** change 和 Plan 均完整，`openspec validate <change-id> --strict` 通过且每个工作包与 Plan 可以双向追溯
- **THEN** 将两份产物作为同一版本一次联合双审，按委托和人工决定继续

#### Scenario: 路径变更的恢复
- **WHEN** 联合双审后的修订只改变实施位置或测试路径，契约、场景映射和验收保持一致
- **THEN** 恢复时接受结论受影响的那一侧原审查者核对新入口或测试路径的复核记录，并沿用另一侧原结论

#### Scenario: 文本修订的签收
- **WHEN** 只修正错字或链接且语义一致
- **THEN** 集成人核验实际差异及链接目标后记录最终版本，恢复时沿用该记录

#### Scenario: 授权语义变更
- **WHEN** 送审后修改授权语义
- **THEN** 按本仓复核契约核对所有结论受影响的审查者的复核结果，授权语义改变时两侧并行核对实现行为与权限契约。超出已确认 Design 边界时先回 Design 阶段，再按新边界准备联合包

#### Scenario: 直接 apply 时联合包未就绪
- **WHEN** 恢复时仅有 change、该 change 严格校验失败或双向追溯缺失
- **THEN** 回联合编写补 Plan、修正 change 或补齐映射，重新校验后再联合送审，实施保持阻塞

### Requirement: 配置升级精确迁移旧工作流条款
系统 MUST 仅在所属字段迁移已知框架的完整 context 行与完整 artifact 规则项。用户 context、额外规则、扩展字段、独立覆盖规则和提交开关保留。

#### Scenario: 旧项目混入用户配置
- **WHEN** 项目重跑正常初始化且含可识别的旧框架条款和部分文字相似的用户规则
- **THEN** 原文件经备份后发布唯一的新框架流程，近似用户规则及其他字段保留

#### Scenario: 再次初始化
- **WHEN** 同一版本再次运行
- **THEN** 已发布内容和文件写入时间保持一致，新增备份为零

#### Scenario: 被取代的 context 旧行按字段精确迁移
- **WHEN** 已安装项目的 `openspec/config.yaml` 含被当前框架版本取代的旧 context 行，且该旧行以去掉 YAML 缩进后的整行登记在字段级退役清单中
- **THEN** 重跑后的 `openspec/config.yaml` 中该旧行出现 0 次、当前模板的新行出现 1 次
- **AND** 用户 context 行、额外规则、扩展字段与提交开关保留，二次 apply 零写入且 `verify` 不报告该配置漂移
