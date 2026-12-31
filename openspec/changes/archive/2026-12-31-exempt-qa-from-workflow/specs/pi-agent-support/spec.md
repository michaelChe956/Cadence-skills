## MODIFIED Requirements

### Requirement: 路由规则包含 pi 客户端行为约定

rule-config 的路由规则模板（`agent-routing-kernel.md` 与 `openspec-superpowers-workflow.md`）MUST 在 "Claude/Kimi" 与 "Codex" 之外定义 pi 客户端的 Skill 调用与回执行为：工作流中 pi 以显式选择并全文读取对应 SKILL.md 作为 Skill 调用，Skill 用途并入首段路由回执，Skill 未读完前不得读取仓库规则或使用仓库工具。

#### Scenario: pi 客户端按约定路由

- **WHEN** pi 客户端执行用户委托的操作或正式交付任务并按规则模板生成的路由规则工作
- **THEN** 规则文本中存在针对 pi 的明确约定：显式选择 Skill、用途并入首段路由回执、立即全文读取 SKILL.md、读完后才允许仓库操作

#### Scenario: codegraph 与 MCP 规则说明 pi 差异

- **WHEN** 读者查阅 rule-config 的 codegraph 章节或 `mcp-servers.md` 模板
- **THEN** 文档注明 `codegraph install --target` 不支持 pi（pi 经 `.mcp.json` + adapter 消费），且 MCP 使用规则中的客户端特定表述覆盖 pi 或改为中性表述

#### Scenario: Q1 pi 查询项目
- **WHEN** pi 为回答问题读取仓库
- **THEN** 系统 MUST 允许按需查证后直接回答，不要求阶段回执
