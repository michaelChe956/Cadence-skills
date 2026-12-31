# knowledge-base-context-gating Specification

## Purpose

定义 `knowledge-base-context` Skill 的选择前置门禁，避免未启用 KnowledgeBase 的项目误选该 Skill，同时保持 Schema 4.0 KnowledgeBase 项目的正常上下文流程。

## Requirements

### Requirement: Skill description 选择前置门禁

`knowledge-base-context` 的描述、正文、概览入口及详细使用规则 MUST 先判断当前步骤是否需要项目业务或实现事实，再判断 Schema。入口 MUST 能在技能描述不可见时独立生效。L0 v7 的 Schema 限制继续有效。

#### Scenario: G1 工具维护和纯问答

- **WHEN** 安装或更新技能、运行 rule-config、配置 Agent 或 MCP、查找文件等不需要应用事实
- **THEN** MUST NOT 为获取上下文探测 Manifest、加载知识库或其 Skill、读取知识库使用规则、输出知识库提示，用户点名的操作对象仍可处理
- **AND** 知识库变更包要求只适用于项目业务或实现变更
- **AND** 纯问答按需查资料，不强制加载上下文包

#### Scenario: G2 混合任务与研发

- **WHEN** 当前步骤进入需要项目事实的需求澄清、Design、Plan、Coding、Testing、Review 或 Debug
- **THEN** MUST 先确认 `cadence/knowledge-base/manifest.yaml` 的 `schema_version` 为字符串 `4.0`，再声明并使用该技能，按需读取应用代码、表结构和运行配置证据
- **AND** 混合任务的前置工具步骤不得提前读取

#### Scenario: G3 未启用或显式调用

- **WHEN** 普通任务的 Manifest 缺失或 Schema 不匹配
- **THEN** MUST 静默继续，不选择、读取或调用该 Skill，不引导初始化
- **AND** 用户显式调用或选中后发现知识库异常时，按原异常流程报告

#### Scenario: 无 Manifest 项目的普通任务

- **WHEN** 普通研发任务需要项目事实但没有 Manifest
- **THEN** 依 G3 继续任务，不加载知识库技能也不输出知识库提示

#### Scenario: Manifest 为 Schema 4.0 的项目

- **WHEN** 项目版本为 4.0 且确需按 G2 开展项目研发工作
- **THEN** 获取最小项目上下文后继续原任务

#### Scenario: Skill 被显式手动调用但 Manifest 缺失

- **WHEN** 用户显式调用该技能但清单缺失或版本不符
- **THEN** 依 G3 运行已有异常处理并报告缺失路径或版本

### Requirement: L0 路由内核门禁

L0 受管区块模板 `cadence-init/skills/rule-config/references/rules/agent-routing-kernel.md`（当前版本 v3）MUST 在路由表之后包含 `knowledge-base-context` 选择前置门禁句，语义与 description 门禁一致：仅当 `cadence/knowledge-base/manifest.yaml` 存在且 `schema_version` 为 `"4.0"` 时才可选择该 Skill，否则跳过且不输出知识库相关提示。该门禁句自 v3 起为框架模板标准内容，所有新装与经升级机制到达 v3 的项目 MUST 统一携带，MUST NOT 依赖项目手写维护。本仓库 `CLAUDE.md` 与 `AGENTS.md` 的 L0 受管块内 MUST 逐字包含同一门禁句；受管块外内容 MUST NOT 修改。

#### Scenario: 消费项目升级受管块

- **WHEN** 消费项目执行 rule-config 且其 L0 受管块与新版模板不一致（含 v2 漂移区块）
- **THEN** 按既有 L0 升级机制替换为含门禁句的 v3 受管块，块外内容保留
- **AND** 升级后的门禁句来自框架模板，与项目此前的手写门禁行无关

#### Scenario: 本仓库入口与模板一致性

- **WHEN** 比对本仓库 `CLAUDE.md`、`AGENTS.md` 的 L0 受管块与 `agent-routing-kernel.md`
- **THEN** 三处门禁句逐字一致，rule-config 不将其判为本地修改

#### Scenario: 无 KnowledgeBase 项目无副作用

- **WHEN** 不存在 `cadence/knowledge-base/manifest.yaml` 的项目携带 v3 受管块
- **THEN** 门禁句为条件性描述，不产生知识库相关提示或额外动作

### Requirement: 项目规则文档化兜底

本仓库 MUST 存在 `cadence/project-rules/knowledge-base-gating.md`，内容 MUST 包含：选择前置门禁的判定条件与禁止行为；"Manifest 缺失则停止"属于已确认需要知识库或显式调用时的异常处理、不得用于阻断普通任务的解读。`cadence/project-rules/README.md` 的文件说明 MUST 登记该规则文件。框架 MUST NOT 在消费项目的 `cadence/project-rules/` 强制创建该文件。

#### Scenario: Agent 读取项目规则

- **WHEN** Agent 在本仓库读取 `cadence/project-rules/README.md`
- **THEN** 能发现 `knowledge-base-gating.md` 并理解门禁意图及异常处理的正确解读
