## MODIFIED Requirements

### Requirement: 入口必须常驻动作型路由内核
系统 MUST 在生成的 `CLAUDE.md` 与 `AGENTS.md` 中直接内嵌短小的动作型路由内核，将任务和阶段信号映射到必读规则、必调 Superpowers Skill 和后续门禁；系统 MUST NOT 仅使用"按需查看规则"或文件列表代替触发映射。路由内核中的代码阅读摘要条目 MUST 与目标项目类型一致：Coding 项目引导代码图与结构化大纲工具链，非 Coding 项目引导文档与配置的结构化定向阅读且不包含默认代码图要求。

#### Scenario: 新功能先进入 brainstorming
- **WHEN** 用户委托新增功能、改变既有行为或正式交付实施方案
- **THEN** Agent 在创建实现文件或 OpenSpec artifacts 前调用 `superpowers:brainstorming`
- **AND** 将完整 Design 写入 `cadence/designs/`，单独双审后等待 Design 确认，明确免确认时直接进入联合编写

#### Scenario: 架构摸底先加载代码阅读规则
- **WHEN** 用户要求进行架构摸底、调用链分析或影响面分析
- **THEN** Agent 大范围读取前加载 `.claude/rules/code-reading.md`
- **AND** Coding 项目按该规则在 CodeGraph、`ast-grep outline` 与精确文本检索间选择；非 Coding 项目遵循该规则的文档与配置阅读指引，MUST NOT 因此初始化或构建代码图

#### Scenario: 非 Coding 项目不受代码工具摘要误导
- **WHEN** 非 Coding 项目的 Agent 读取入口文件的代码阅读条目
- **THEN** 该条目 MUST 呈现文档结构化阅读语义而非代码检索工具链
- **AND** 条目顺序 MUST NOT 被解读为代码工具适用于该项目

#### Scenario: 直接 apply 不得跳过 Plan
- **WHEN** 用户或 Agent 准备执行 `/opsx:apply`
- **THEN** Agent 重新加载协作规则并检查当前 OpenSpec change 的严格校验、Plan、双向追溯、送审版双审结果、交付版差异核验及本任务确认记录
- **AND** 缺 Plan 回联合编写，调用 `superpowers:writing-plans`

### Requirement: 有操作的任务必须输出路由回执

仅当用户委托操作、实施或正式交付，或 Agent 准备作出完工声明时，系统 SHALL 要求 Agent 通过客户端原生机制选择 `using-superpowers` 和当前阶段全部必调 Skill,并将包含阶段、change、Plan、Skill 与用途的简短路由回执作为首个用户可见段落;系统 MUST 要求回执先于仓库规则读取和仓库工具调用。L0 路由内核对客户端调用方式差异 MUST 仅保留中性短说明(Claude/Kimi 使用原生 Skill 调用;Codex/pi/omp 从清单显式选择后全文读取对应 `SKILL.md` 作为调用,omp 经 `skill://`),MUST NOT 包含静默要求、引导句禁令、事件间隙约束或重试静默等不可验证的姿态类条款。

#### Scenario: 开始实施已有 change

- **WHEN** Agent 准备实施名为 `sample-change` 的 OpenSpec change
- **THEN** Agent 按客户端原生机制选择 `using-superpowers` 和执行类 Skill
- **AND** 首个用户可见段落的路由回执明确显示阶段为实施、change 名称、Plan 路径、执行类 Skill 和用途
- **AND** Skill 调用完成后才读取仓库规则或使用仓库工具

#### Scenario: 纯概念问答

- **WHEN** 用户只要求解释概念且不需要读取仓库、创建文件、执行命令或声称完成
- **THEN** Agent 直接回答，不要求 `using-superpowers` 或仓库路由回执
- **AND** 不加载仓库规则、其他无关 Skill、代码修改、文档存储或验证正文

#### Scenario: L0 内核不含姿态类条款

- **WHEN** 比对 L0 路由内核当前版本模板全文
- **THEN** 模板包含客户端调用方式的中性短说明
- **AND** 不包含"保持静默""禁止输出引导句""事件之间""重试静默"类姿态条款

#### Scenario: omp 会话按中性短说明调用 Skill

- **WHEN** omp 会话进入工作流中需要必调 Skill 的阶段
- **THEN** 它从 Skill 清单选择后全文读取对应 `skill://<名>` 作为调用,用途并入首段回执
- **AND** Skill 未读完前不得读取仓库规则或使用仓库工具

#### Scenario: Q1 只为回答而查项目
- **WHEN** 用户只问现状、原因、改法或意见，包括在已有任务中插问
- **THEN** 系统 MUST 允许直接回答，按需只读查项目或知识库，不要求通用工作流 Skill、协作规则、阶段回执或产物；仍遵守实际适用的专项规则。查证不授权修改，不推进待确认事项

#### Scenario: Q2 从咨询转为委托
- **WHEN** 用户明确要求动手，包括先查再改或询问改法后又要求代改
- **THEN** 系统 MUST 按委托进入相应工作流，不以问句形式豁免操作
