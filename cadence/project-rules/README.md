# 项目个性化规则文档

## 强制约束

> **🔴 以下规则必须遵守**

### 规则目录划分

| 目录 | 用途 | 管理者 |
|------|------|--------|
| `.claude/rules/` | 框架内置规则文件 | 框架维护者 |
| `.claude/rules/user-<name>.md` | 对框架规则文件的局部覆盖，优先级高于同名框架文件 | 用户 |
| `cadence/project-rules/` | 用户自定义规则文件 | 用户 |

### 禁止行为

- ❌ **禁止**修改或新增 `.claude/rules/` 下的框架内置规则文件
- ❌ **禁止**在项目根目录创建规则文件

### 正确做法

- ✅ 用户自定义规则放在 `cadence/project-rules/` 目录
- ✅ 需要覆盖框架规则时，写入 `.claude/rules/user-<框架文件名>.md`
- ✅ 从 `examples/` 目录复制模板并修改
- ✅ 在 `CLAUDE.md` 中添加规则引用以启用

## 📖 目录说明

本目录用于存放项目个性化的规则文档，包括模板、规范、约定等。

## 🎯 使用方法

### 步骤 1：浏览示例

查看 `examples/` 目录中的示例文件，了解可以定制的内容。

### 步骤 2：创建您的规则

1. 复制 `examples/` 中的模板到本目录
2. 根据您的项目需求修改内容
3. 重命名为合适的文件名（不含 `examples/` 前缀）

### 步骤 3：在 CLAUDE.md 中启用

在项目根目录的 `CLAUDE.md` 中添加规则，指导 Claude 使用您的定制文档。

**示例：**

```markdown
## 项目个性化规则

### 需求文档格式
使用 `cadence/project-rules/requirement-template.md` 作为需求文档格式，
不要使用 requirement skill 中的通用格式。

### 设计文档格式
使用 `cadence/project-rules/design-template.md` 作为设计文档模板。

### 代码开发规范
所有代码开发必须遵循 `cadence/project-rules/coding-standards.md` 中的规范。
```

## 📁 文件说明

### requirement-template.md
需求文档模板，定义需求文档的格式和内容结构。

### design-template.md
设计文档模板，定义设计文档的格式和内容结构。

### coding-standards.md
代码开发规范，包括命名规范、代码风格、注释规范等。

### test-standards.md
测试规范，包括测试覆盖率要求、测试类型要求、测试命名规范等。

### knowledge-base-gating.md
按当前步骤的工作对象判断知识库是否适用。纯工具维护直接执行，混合任务分步判断，纯问答按需查资料，用户指定的操作对象照常处理。仅当需求澄清、Design、Plan、Coding、Testing、Review 或 Debug 确需本项目业务或实现事实时，才在声明或选择 `knowledge-base-context` 前核验 `cadence/knowledge-base/manifest.yaml` 的 Schema 4.0。缺失或不符时静默跳过。专项规则同时说明显式手动调用和选中后的异常处理。

### real-machine-gating.md
真机实测门禁：判断改动需要真机实测还是 CI 通过即可。凡改动 `install.sh` 的删除/
清理/所有权判定/卸载逻辑、软链层结构或新增 agent 层，必须走五步真机流程
（快照 → dry-run → 实装 → diff → 四 agent 留档）；skill 内容与文档改动 CI 即可。

### ci-trigger-gating.md
CI 触发门禁：纯文档变更不触发任何工作流；仅安装脚本、测试、Skills 源
（`cadence-init/**`，含 rule-config 规则模板）与工作流自身的变更触发 CI。
`.claude/rules/` 等生成投影不单独触发。含 `[skip ci]` 使用边界与触发集合维护约定。

### three-platform-gating.md
三端兼容门禁：任何可执行内容（脚本、CI、测试 fixture、文档示例命令）必须同时
兼容 Linux、macOS Intel、macOS Apple Silicon。bash 层以 macOS 自带 bash 3.2 为
基线（禁 `declare -A`/`mapfile` 等），工具层禁 GNU 专用参数（`mv -T`/`sed -i`/
`readlink -f` 等），并附 bash:3.2 容器验证固定方法。

### shell-session-isolation.md
Shell 会话环境隔离门禁：持久会话里不得 `export` 会话级全局变量（`HOME`/`PATH`/
`GIT_*` 等），隔离环境只用单命令前缀赋值或子 shell；临时目录用完即删且不得让
`HOME` 仍指向已删目录。附「环境配置丢失」类症状的排查顺序（先查 `HOME`，不得
直接断定用户配置有问题）。

## 💡 提示

- 只创建您需要的规则文档，不必全部创建
- 规则文档可以根据项目需求随时调整
- 在 CLAUDE.md 中明确说明何时使用哪个规则文档

## 📝 示例文件

所有示例文件都在 `examples/` 目录中，包含详细的注释和说明。
