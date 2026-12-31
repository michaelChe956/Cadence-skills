# KnowledgeBase Skill 选择门禁

先按当前步骤的工作对象判断。安装或更新 Skills、运行 rule-config、配置 Agent 或 MCP、查找文件等工具维护不依赖应用业务或实现，直接执行，不为获取上下文检查 Manifest、读取知识库或其 Skill，也不提及知识库。混合任务分步判断。纯问答按需查资料。用户指定的操作对象照常处理。

仅当需求澄清、Design、Plan、Coding、Testing、Review 或 Debug 需要本项目业务或实现事实时，先只读确认 `cadence/knowledge-base/manifest.yaml` 的 `schema_version` 为 `"4.0"`。Manifest 缺失或版本不符时静默跳过，按原任务继续，不引导初始化。通过核验后再声明并选择 `knowledge-base-context` 获取最小任务上下文。

## 异常处理的正确解读

用户显式手动调用 `knowledge-base-context`，或通过前置核验并已选中该 Skill 后发现异常时，按 Skill 正文的异常处理执行。
