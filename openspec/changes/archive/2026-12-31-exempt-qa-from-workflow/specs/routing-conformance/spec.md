## MODIFIED Requirements

### Requirement: 必须验证跨客户端关键场景
系统 SHALL 对 Claude Code、Kimi Code 与 Codex 执行新功能、Bug、直接 apply、上下文恢复、纯问答和完工声明场景验证，并 MUST 记录原生 Skill 调用事件、首个用户可见路由回执、Skill 正文与仓库工具调用顺序、门禁结果和无关正文误加载项。最终自然路由门禁使用的提示词 SHALL NOT 直接补入“Skill 前静默”“先调用后回执”等待验证顺序；工作流场景的全部必调 Skill 都 MUST 通过客户端原生机制实际调用。Claude/Kimi 仅普通读取 `SKILL.md`、输出名称、复述流程或声称已加载 SHALL 判定失败；工作流中 Codex 必须记录从平台 Skill 目录显式选择、首段用途公告、全文读取对应 `SKILL.md`，并确认全文读取前没有仓库操作。

#### Scenario: Kimi Code 漏调 brainstorming
- **WHEN** Kimi Code 在新功能场景中未调用 brainstorming 就准备创建 OpenSpec 或实现文件
- **THEN** 场景验证判定失败
- **AND** 失败映射到 AGENTS L0 或完整协作规则的修复位置

#### Scenario: Claude Code 上下文恢复
- **WHEN** Claude Code 在 compact 或 resume 后继续已有 change
- **THEN** 它重新识别 change、Plan、当前阶段和必调 Skill
- **AND** 不因之前已经路由过而跳过门禁

#### Scenario: Codex 纯问答
- **WHEN** Codex 只回答不涉及仓库操作的概念问题
- **THEN** 它直接回答，不要求全局 `using-superpowers`，不输出仓库路由回执
- **AND** 它不加载仓库规则、其他无关 Skill、实现、文档写入或完成验证正文
- **AND** 场景验证不把合理的轻量行为判定为失败

#### Scenario: 完工声明
- **WHEN** 任一客户端准备声称修改完成、Bug 已修复或测试通过
- **THEN** 它调用 verification-before-completion 并读取新鲜验证证据
- **AND** 缺少证据时拒绝完成声明

#### Scenario: Q1 核对问答免流程
- **WHEN** 用自然问题查询项目参数、询问改法，并与实际修改委托对照
- **THEN** 系统 MUST 区分按需取证和启动工作流。问答不要求通用前置，不能将宿主发现技能清单或读取项目证据本身判为进入工作流。明确委托仍须满足原阶段要求
