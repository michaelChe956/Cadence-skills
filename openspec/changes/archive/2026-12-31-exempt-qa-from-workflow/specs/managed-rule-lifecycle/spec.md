## MODIFIED Requirements

### Requirement: L0 区块必须包含可见文本版本行

自 v4 起,L0 受管区块首行 MUST 包含可见文本版本标识(如 `Cadence L0 路由内核 v7`),与既有 HTML 注释标记并存:注释标记供脚本解析与受管识别,可见文本供 agent 在上下文中自报版本;v7 延续该要求。当前版本的 Skill 调用客户端语义 MUST 覆盖五端(omp 归 pi 同类:经 `skill://` 全文读取)。既有确定性升级机制 MUST 将 v6 及更早版本升级为 v7;历史版本规范 MUST 归档进 `l0-history/`。框架升级 L0 版本时,eval 断言层(`eval/install/assertions.py` 的 L0 标记常量、当前标记对应的断言名、升级文案与其测试 fixture)MUST 同步升版,不得留旧版断言名并行。

动机:Claude Code 注入上下文时剥离 HTML 注释(2026-09-02 实测);omp 调用 skill=全文读取 `skill://`(2026-09-09 omp 内置文档与实测)。

#### Scenario: v3 确定性升级为 v4

- **WHEN** 入口文件包含成对 v3 标记且完整区块内容与 v3 规范源一致,而框架当前版本为 v4
- **THEN** 系统 MUST 不经用户决策将区块升级为 v4 规范源,普通模式与 no-interrupt 模式同动作

#### Scenario: v4 确定性升级为 v5

- **WHEN** 入口文件包含成对 v4 标记且完整区块内容与 v4 规范源一致,而框架当前版本为 v5
- **THEN** 系统 MUST 不经用户决策将区块升级为 v5 规范源,普通模式与 no-interrupt 模式同动作

#### Scenario: eval 断言层随版本同步

- **WHEN** 框架 L0 当前版本为 v7
- **THEN** eval stage1 断言以 v7 标记判定入口区块，断言名为 `l0.v7`，退役 `l0.v6`

#### Scenario: Claude Code 回执可自报版本

- **WHEN** Claude Code 会话被要求复述当前生效的 L0 版本
- **THEN** 其可从上下文中的可见文本版本行读出版本号 v7,不依赖 HTML 注释标记

#### Scenario: v5 项目升级工作流
- **WHEN** 旧项目的双入口使用 v5 内核
- **THEN** 两个入口都升级为唯一 v7 区块，保留区块内用户追加、区块外内容和项目提交开关

#### Scenario: Q3 升级问答前置
- **WHEN** 现有项目已安装 v6 入口和 v3 协作规则
- **THEN** 系统 MUST 升级到 v7 入口和 v4 协作规则，按完整行退役配置中不区分问答的前置要求，保留近似用户句，重复更新无新增备份
