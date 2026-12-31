<!-- cadence-knowledge-base:start -->
## 项目 KnowledgeBase

先按当前步骤的工作对象判断。安装或更新 Skills、运行 rule-config、配置 Agent 或 MCP、查找文件等工具维护不依赖应用业务或实现，直接执行，不为获取上下文检查 Manifest、读取知识库、其使用规则或相关 Skill，也不提及知识库。混合任务分步判断。纯问答按需查资料。用户指定的操作对象照常处理。

仅当需求澄清、Design、Plan、Coding、Testing、Review 或 Debug 需要本项目业务或实现事实时，先确认 `cadence/knowledge-base/manifest.yaml` 的 `schema_version` 为 `"4.0"`，缺失或不符则静默跳过以下要求。确认后再使用 `knowledge-base-context` 获取最小任务上下文。
修改应用代码前读取 `cadence/knowledge-base/README.md`，按需读取相关文档。涉及表时查字段级表文档与结构证据，涉及应用运行配置时查服务配置文档与当前快照证据。
项目业务或实现变更后，由用户显式指定唯一变更标识，在 `cadence/knowledge-base/user-input/updates/CHANGE-变更标识/` 准备五份不可合并或省略的固定文件，再使用 `knowledge-base-update` 执行 Update。
详细规则见 `cadence/project-rules/knowledge-base-usage.md`。
<!-- cadence-knowledge-base:end -->
