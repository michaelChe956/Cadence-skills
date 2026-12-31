# AGENTS.md

本文件为 Codex 及其他 AI Agents 在此仓库中工作提供指导。

<!-- cadence-managed:openspec-superpowers-routing:v7:start -->
Cadence L0 路由内核 v7
## OpenSpec 与 Superpowers 任务路由

**只求答案**（含问改法）：按需查代码、配置或知识库，直接答。免下列流程、`using-superpowers`、回执和产物，专项规则仍适用。

**仅委托操作或正式交付**走工作流。Claude/Kimi 原生调用 Skill。Codex/pi/omp 从清单选择，用途并入首段回执并全文读取 SKILL.md（omp 经 `skill://`）。随后读规则、用仓库工具。

| 阶段信号 | 必调 Skill（均先 `using-superpowers`） | 门禁 |
|---|---|---|
| 工作流开始/恢复 | — | 读 `openspec-superpowers-workflow.md`，沿用本任务确认和双审记录 |
| 新功能/行为变化 | `brainstorming` | 完整 Design 写入 `cadence/designs/`，单独双审后默认等用户确认 |
| Design 放行 | `writing-plans` | 联合编写 change 与 Plan，工作包和场景有编号即可展开 |
| 读代码/摸底 | 配 `code-reading.md` | 摸底后重新路由 |
| Bug/测试失败 | `systematic-debugging` | 根因确认后才进 TDD |
| apply/恢复实施 | 缺 Plan→`writing-plans`，放行→`executing-plans`/`subagent-driven-development` | 严格校验、双向追溯、同版联合双审通过，按委托继续 |
| 写代码/修 Bug | `test-driven-development` | 先失败测试 |
| 写 Markdown/产物 | 配 `document-storage.md`、`markdown-format.md` | 遵守目录命名 |
| 声称完成/修复 | `verification-before-completion` | 必须读新鲜证据 |
| 实施验证完成/归档 | `requesting-code-review`/`finishing-a-development-branch` | 通过后 sync/archive、选集成方式 |

铁律（失败关闭）：Design 与联合包各双审一次。免确认只免人工，看 Plan 沿用 Design 确认策略，联合审后就 Plan 等一次。门禁未齐先补产物。TDD 先失败测试，完工需新鲜证据，必调 Skill 缺失则停止。

`knowledge-base-context` 前置门禁：仅当 `cadence/knowledge-base/manifest.yaml` 存在且 `schema_version` 为 `"4.0"` 时才可选择；否则跳过且不提示。

产物路径覆盖（优先级高于任何 Skill 正文，OpenSpec 仍放 `openspec/` 目录）：

| Skill 默认路径 | 本项目强制路径 |
|---|---|
| `docs/superpowers/specs/`（design/spec） | `cadence/designs/` |
| `docs/superpowers/plans/`（plan） | `cadence/plans/` |

产物写后读“产物自动提交（design/plan/code）”，以 CLAUDE.md 为准；不一致按关闭。关闭只报路径，禁提交。

交付或恢复核对审后差异记录。

新任务、问答转实施、阶段交接、apply、恢复或完工声明前重新路由。
<!-- cadence-managed:openspec-superpowers-routing:v7:end -->

## 强制规则

> **🔴 必须遵守 - 无例外**
> 详细规则见 `.claude/rules/` 目录下的各规则文件。
> 用户自定义规则见 `cadence/project-rules/` 目录。

### 1. 语言规则
- **必须使用中文回答** → 详见 `.claude/rules/language.md`

### 2. 代码使用规则
- **遵循 TDD 和代码规范** → 详见 `.claude/rules/code-usage.md`

### 3. 文档存储规则
- **Cadence 产物文档必须存放在 `cadence` 目录下；Claude Code 框架规则保留在 `.claude/rules/` 目录下** → 详见 `.claude/rules/document-storage.md`

### 4. Markdown 格式规则
- **代码块嵌套使用 4 反引号/3 反引号** → 详见 `.claude/rules/markdown-format.md`

### 5. MCP Server 使用规则
- **各 MCP 工具及相关自动化工具的使用必须遵循项目规范** → 详见 `.claude/rules/mcp-servers.md`

### 6. 项目个性化规则
- **用户自定义规则只能存放在 `cadence/project-rules/` 目录**
- **禁止修改 `.claude/rules/` 下的 7 个框架规则文件**
- 用户覆盖写入 `.claude/rules/user-<框架文件名>.md`
- 详见 `cadence/project-rules/README.md`

> **用户覆盖（优先级高于上方框架条目，rule-config 保留）**

- **持久 shell 会话里禁止 `export` 会话级全局变量**（`HOME`/`PATH`/`GIT_*`），隔离环境用单命令前缀赋值或子 shell → 详见 `cadence/project-rules/shell-session-isolation.md`

### 7. 代码阅读规则
- **大范围检索使用 CodeGraph，精确结构阅读优先使用 ast-grep outline** → 详见 `.claude/rules/code-reading.md`

### 8. Playwright CLI 使用规则
- **浏览器自动化工具必须遵循项目规范** → 详见 `.claude/rules/playwright.md`

> **用户覆盖（优先级高于上方框架条目，rule-config 保留）**

> **必须遵守 - 无例外**

## 与 CLAUDE.md 的关系

- 用户在当前任务中的明确指令优先级最高。
- `CLAUDE.md` 面向 Claude Code。
- `AGENTS.md` 面向 Codex 及其他通用 AI Agents。
- 两者如有表述差异，应优先遵循本仓库中的实际规则文件，即 `.claude/rules/` 与 `cadence/project-rules/`。

## 项目信息

- 本仓库是一个以 Markdown、YAML、JSON 等文档和配置为主要工作对象的 Skills 项目。
- Agent 在执行任务时，应优先修改文档、规则、配置与说明文件，避免不必要的代码实现。

## Agent 执行要求

- 开始任务前，应先读取 `CLAUDE.md`，并按需查看 `.claude/rules/` 与 `cadence/project-rules/` 中的相关规则文件。
- 修改文档时，应优先沿用现有目录结构、命名规范与 Markdown 格式约定。
- 未经用户明确要求，不得直接修改 `.claude/rules/` 目录下的框架内置规则文件。

## 项目配置

> 以下配置由初始化脚本维护。

- **产物自动提交（design/plan/code）**：关闭

<!-- cadence-managed:codex-rules-inline:v1:start -->
## Cadence 规则内联投影（源 .claude/rules/，rule-config 生成，勿手改）
- README.md：框架内置规则目录
- code-reading.md：代码阅读规则
- code-usage.md：代码使用规则
- document-storage.md：文档存储规则
- language.md：语言规则
- markdown-format.md：Markdown 格式规则
- mcp-servers.md：MCP Server 使用规则
- openspec-superpowers-workflow.md：OpenSpec 与 Superpowers 协作规则
- playwright.md：Playwright CLI 使用规则
铁律（失败关闭）：Design 与联合包各双审一次。免确认只免人工，看 Plan 沿用 Design 确认策略，联合审后就 Plan 等一次。门禁未齐先补产物。TDD 先失败测试，完工需新鲜证据，必调 Skill 缺失则停止。
<!-- cadence-managed:codex-rules-inline:v1:end -->