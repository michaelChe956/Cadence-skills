# progressive-context-routing Specification

## Purpose
定义项目入口如何根据当前任务和已有产物选择工作阶段。代理在开始或恢复任务时读取所需规则，按设计与联合包的审查记录、用户确认决定和委托范围选择下一步。

## Requirements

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

### Requirement: 关键阶段必须重新路由
系统 SHALL 要求 Agent 在新任务、从讨论转为修改文件、Design 双审、联合编写和联合双审交接、开始或恢复 apply、上下文恢复和完工声明前重新判断当前阶段，不得依赖更早阶段的隐含路由结果。

#### Scenario: 上下文压缩后恢复实施
- **WHEN** 会话发生 resume、clear、compact 或 Agent 无法确认之前的路由状态
- **THEN** Agent 读取当前任务的 Design、change、Plan 和交接记录，按委托类型、显式人工决定、送审版双审结论及最终版相对送审版的差异核验记录重新路由
- **AND** 在门禁恢复前不继续修改实现文件

#### Scenario: 从分析转为修改文件
- **WHEN** Agent 完成只读调查并准备首次创建或修改文件
- **THEN** Agent 重新判断任务是否需要 OpenSpec、Plan、TDD 或文档规则
- **AND** 满足对应前置条件后才开始写入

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

### Requirement: 路由门禁必须失败关闭
系统 MUST 要求 Agent 在必调 Skill 不可用、Design 双审或必要确认待办、联合包缺件、严格校验失败、追溯或联合双审待办、不足两份独立审查、实施发现契约变化或缺少完成证据时停止当前阶段，而不是静默降级或模拟已完成的流程。

#### Scenario: 必调 Skill 未加载
- **WHEN** 当前任务命中必调 Skill 但 Agent 未加载或无法调用该 Skill
- **THEN** Agent 报告缺失项并停止依赖该 Skill 的后续动作
- **AND** 不得用普通回答声称已经执行该 Skill

#### Scenario: 实施发现验收标准变化
- **WHEN** 实施过程中发现需要改变 OpenSpec 中的范围、架构边界或验收标准
- **THEN** Agent 停止当前实施
- **AND** 涉及 Design 边界时返回 Design 双审和该版确认策略，修订 change 与 Plan 后按同版重新校验、追溯和联合双审

#### Scenario: 缺少新鲜验证证据
- **WHEN** Agent 准备声称任务完成、Bug 已修复或测试通过，但没有读取与声明对应的新鲜验证输出
- **THEN** Agent 不作完成声明并调用 `superpowers:verification-before-completion`

#### Scenario: 不足两份独立审查时停在待审
- **WHEN** 当前批材料（完整 Design 或完整 change+Plan）尚未取得两份独立审查结论
- **THEN** Agent 停止当前阶段，报告缺少哪份审查并把该批状态记为待审
- **AND** 不得把作者自审、复读、自我总结、模型自检、单份审查或未执行的审查计作通过
- **AND** 不得因当前没有审查工具而豁免双审或降级为单一上下文审查

#### Scenario: 宿主无派审能力时请求独立审查
- **WHEN** 当前会话不能派发独立审查者
- **THEN** Agent 不读取、不猜测宿主的私人配置路径，向用户说明需要两份独立审查并请求安排两名审查者或两个独立会话
- **AND** Agent 向两者提供同一冻结版本与相同的审查要求
- **AND** 该批交接记录 MUST 额外记录采用的人工或独立会话方式

#### Scenario: 宿主提供独立审查上下文时按宿主机制派审
- **WHEN** 当前会话能调用两个独立审查上下文
- **THEN** Agent 按宿主现有机制派审，角色名、工具名、模型选择与调用方式由宿主及其现有配置决定
- **AND** 规则 MUST NOT 点名、探测或依赖任何特定配置仓库的名称或内部实现

### Requirement: 流程必须支持明确的轻量豁免
系统 SHALL 对纯问答、只读调查、无语义文档修正和恢复既有明确契约的小型 Bug 提供明确的 OpenSpec 豁免，同时 MUST 要求新行为、公共接口或数据变化、跨模块重构和架构或验收边界变化使用 OpenSpec。

#### Scenario: 恢复既有契约的小型 Bug
- **WHEN** Bug 修复只恢复已有且明确的行为，不改变公共契约或验收边界
- **THEN** Agent 可以不创建新 OpenSpec change
- **AND** 仍按 systematic-debugging、TDD 和完成前验证流程执行

#### Scenario: 新增公共行为
- **WHEN** 变更新增公共行为、修改接口或数据结构，或改变验收标准
- **THEN** Agent 不得使用轻量豁免
- **AND** 必须完成 Design、联合编写和联合双审门禁

### Requirement: 任务人工确认与交付去向
系统 MUST 将人工确认与双审分别记录。当前任务最近的明确用户决定适用于剩余确认点，恢复时沿用已经满足的决定和当前版本的审查凭据。双审凭据 MUST 含两份独立审查的审查者或上下文标识、审查视角、结论与阻断项；复核人与集成人 MUST 分别记录。

#### Scenario: 默认实施与文档委托
- **WHEN** 用户未指定额外确认点
- **THEN** 仅在完整 Design 单独双审后等待用户一次，联合双审通过后按委托直接实施或交付文档

#### Scenario: 免除剩余人工确认
- **WHEN** 用户说“这次不用确认，直接继续”
- **THEN** 后续人工询问为零，完整 Design 独立双审与同版联合双审仍各执行一次

#### Scenario: 用户要求查看 Plan
- **WHEN** 用户说“Plan 写完给我确认”
- **THEN** 在联合双审通过后就该 Plan 等待一次，恢复时沿用已给出的答复

#### Scenario: 已经确认 Design
- **WHEN** 用户针对当前版 Design 说“Design 没问题，继续”且该版双审已通过
- **THEN** 记录该决定，直接联合编写 change 与 Plan

#### Scenario: 双审的独立性与记录要素
- **WHEN** 一批材料取得两份独立审查结论
- **THEN** 两份审查针对同一冻结版本，审查者均未参与该批材料执笔且彼此不同，并在独立上下文中形成判断
- **AND** 两份结果提交前审查者之间不互相传阅对方结论，两者收到相同的材料清单、版本标识和上游用户决定
- **AND** 每份结果列出所审版本、覆盖范围、依据、阻断项与建议项并明确通过或未通过

#### Scenario: 复核人资格
- **WHEN** 审后修订需要定向复核
- **THEN** 复核人必须是未参与该批材料执笔的一方，执笔人不得复核自己材料的实质结论
- **AND** 定向复核优先由结论受影响的原审查者执行；原审查者不可得时由另一名未参与执笔的审查者执行；仍不可得时该批保持待审、不得签收

#### Scenario: 集成人事实核对不构成复核
- **WHEN** 审后差异仅为错字、格式或链接且语义不变
- **THEN** 集成人核验实际差异及链接目标并记录最终版本
- **AND** 该核对不构成独立复核，不得记为复核通过，也不得替代复核人

#### Scenario: 两份审查通过且阻断关闭后签收
- **WHEN** 一批材料的两份独立审查均已返回
- **THEN** 只有两份结论都通过、全部阻断项已关闭、审后差异已按复核契约核验并记录时，该批才可签收
- **AND** 任一条件未满足时 MUST NOT 签收，也 MUST NOT 进入下一阶段
