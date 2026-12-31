# managed-rule-lifecycle Specification

## Purpose
定义 rule-config 如何生成、升级和恢复项目的受管入口与完整协作规则，使各客户端获得同一版本的工作流，同时保留项目自定义内容、用户覆盖与可恢复的原文件。

## Requirements

### Requirement: 完整协作规则必须有框架规范源
`rule-config` MUST 从 `cadence-init/skills/rule-config/references/rules/openspec-superpowers-workflow.md` 发布完整协作规则到 `.claude/rules/openspec-superpowers-workflow.md`。代码使用和阅读规则及其入口摘要以最终项目类型为唯一选择依据。L0 只插入项目入口。

#### Scenario: 初始化后的业务项目生成协作规则
- **WHEN** 已安装 OpenSpec 与 Superpowers 的业务项目运行 `rule-config`
- **THEN** 项目获得完整协作规则以及指向该规则的 L0 路由
- **AND** 该流程不重复安装 OpenSpec 或 Superpowers

#### Scenario: 当前仓库同步框架副本
- **WHEN** Cadence 维护者修改完整协作规则
- **THEN** 先修改 `cadence-init` 中的规范源
- **AND** 再从规范源同步当前仓库的 `.claude/rules/` 副本

#### Scenario: 非 Coding 项目仍获得代码阅读规则
- **WHEN** 最终项目类型裁决为非 Coding 且用户未显式启用 CodeGraph 开关
- **THEN** 系统 MUST 继续生成 `.claude/rules/code-reading.md` 与对应入口摘要以确保 L0 引用不悬空，其内容来自非 Coding 来源模板
- **AND** 该规则与摘要 MUST NOT 要求初始化、构建或优先使用 CodeGraph，MUST NOT 将结构化大纲命令设为 Markdown/YAML/JSON 等文档配置阅读的前置步骤
- **AND** 系统 SHALL 跳过 CodeGraph 安装与初始化，SHALL NOT 跳过代码阅读规则文件的生成

#### Scenario: 入口摘要随项目类型同步
- **WHEN** `rule-config` 渲染入口文件的代码阅读摘要条目
- **THEN** Coding 项目获得包含代码图与大范围检索语义的摘要文案
- **AND** 非 Coding 项目获得面向文档与配置定向阅读的摘要文案，两条文案 MUST 使用与所选规则来源一致的项目类型信号

#### Scenario: 代码使用规则按项目类型单选来源
- **WHEN** `rule-config` 完成项目类型检测并生成规则文件
- **THEN** 系统 MUST 只生成一个 `.claude/rules/code-usage.md`，其内容来自与该项目类型对应的来源模板
- **AND** `.claude/rules/` 下 MUST NOT 出现带项目类型后缀的代码使用规则文件
- **AND** 入口文件与 L0 受管区块对代码使用规则的引用 MUST 指向实际存在的 `code-usage.md`

#### Scenario: L0 插入源不复制为规则文件
- **WHEN** `rule-config` 在目标项目执行完成
- **THEN** `.claude/rules/` 下 MUST NOT 存在 L0 受管区块插入源的副本

### Requirement: L0 入口内容必须版本化且可安全升级

系统 MUST 用带版本的成对标记维护 `CLAUDE.md` 与 `AGENTS.md` 的 L0。两种模式均在双入口预检及必要备份成功后原子发布唯一的当前版，保留区块外内容与块内用户追加。

#### Scenario: 恢复失败的入口发布
- **WHEN** 系统处理旧入口或存在本地漂移
- **THEN** dry-run 显示漂移。发布前将原文件复制至 `cadence/legacy/<14 位时间戳>/<相对项目根路径>`，全部必要备份成功后再以 `atomic_write` 替换。归档或原子替换失败时保留原文件。

#### Scenario: 升级已有受管区块

- **WHEN** 已初始化项目重新运行包含新版路由的 `rule-config`
- **THEN** 系统将旧版 L0 替换为新版 L0
- **AND** 保留项目配置、命令、业务说明和用户自定义章节

#### Scenario: v2 区块确定性升级为 v3

（新增场景。）

- **WHEN** 入口文件包含成对 v2 标记且完整区块内容与 v2 历史规范源（`l0-history/agent-routing-kernel-v2.md`）逐字一致，而框架当前版本为 v3
- **THEN** 系统 MUST 不经用户决策将区块升级为 v3 规范源
- **AND** 普通模式与 no-interrupt 模式 MUST 执行相同升级动作
- **AND** 升级后入口文件 MUST 恰好包含一个 v3 受管区块

#### Scenario: v1 区块确定性升级为 v2

（历史命名保留；随版本推进，成对 v1 区块现升级目标为 v3。）

- **WHEN** 入口文件包含成对 v1 标记且完整区块内容与 v1 历史规范源一致，而框架当前版本为 v3
- **THEN** 系统 MUST 不经用户决策将区块升级为 v3 规范源
- **AND** 升级后入口文件 MUST 恰好包含一个 v3 受管区块

#### Scenario: v2 区块漂移仍确定性升级为 v3

- **WHEN** 入口文件包含成对 v2 标记，但区块内容与 v2 历史规范源不一致（例如含项目手加的 knowledge-base 门禁行），而框架当前版本为 v3
- **THEN** 系统 MUST 在 dry-run 报告中呈现漂移提示
- **AND** 归档成功后 MUST 以 v3 规范源权威覆盖该区块，两模式同动作、不经用户决策
- **AND** 覆盖后受管区块外内容 MUST 保持原样，入口文件 MUST 恰好包含一个 v3 受管区块

#### Scenario: 混合标记迁移

- **WHEN** 入口文件同时存在成对旧版区块与孤立的当前版本单侧标记
- **THEN** 系统 MUST 先移除旧版区块对并剥离孤立单侧标记行，再插入一个规范当前版本区块
- **AND** MUST NOT 因检测到当前版本 begin 标记而幂等返回导致区块残留 broken

#### Scenario: 重复当前版本区块归并

- **WHEN** 入口文件存在多个完整当前版本受管区块
- **THEN** 系统 MUST 保留与规范源一致的首个区块并移除其余
- **AND** 记录 warning 报告归并结果

#### Scenario: 重复运行同一版本

- **WHEN** 项目已包含当前版本 L0 且内容与规范源一致
- **THEN** 系统跳过写入
- **AND** 不重复插入或改写受管区块内容

#### Scenario: 当前 v1 受管区块存在内容漂移

（标题为历史命名，「当前版本」现为 v3。语义：两模式统一归档+替换。）

- **WHEN** 入口文件包含成对的当前版本标记，但完整受管区块内容与规范源当前版本不一致
- **THEN** 系统 MUST 将该区块视为本地修改
- **AND** 系统 MUST 将该入口纳入本次 L0 备份屏障，并 SHALL 仅在全部必要备份成功后以规范源当前版本原子替换原位
- **AND** 普通模式与 no-interrupt 模式 MUST 执行相同替换动作，不经用户决策
- **AND** 两种模式均 MUST 保持受管区块外内容原样

#### Scenario: 单侧或顺序错误标记确定性归并

- **WHEN** 入口文件的 L0 标记处于单侧、顺序错误等可安全归并的异常状态
- **THEN** 系统 MUST 在归档成功后将其安全归并为恰好一个当前版本受管区块
- **AND** 普通模式与 no-interrupt 模式 MUST 执行相同归并动作，不经用户决策
- **AND** 归并 MUST NOT 吞掉受管区块内外的用户正文，无法安全归并的内容 MUST 保留并报告

#### Scenario: L0 备份失败

- **WHEN** 任一入口的 L0 归档失败
- **THEN** 系统 MUST 立即终止本次 L0 更新
- **AND** 系统 SHALL NOT 写入 `CLAUDE.md` 或 `AGENTS.md` 中的任一 L0
- **AND** 两个入口的受管区块和区块外内容均 MUST 保持原样

#### Scenario: 双入口统一预检和备份屏障

- **WHEN** 一次 `rule-config` 需要同时处理 `CLAUDE.md` 与 `AGENTS.md`
- **THEN** 系统 MUST 在写入任一入口前识别两个入口各自的标记、版本、完整内容和备份需求
- **AND** 系统 MUST 在写入任一入口前成功创建本次所需的全部 L0 归档
- **AND** 仅在统一预检和全部必要归档成功后，系统 SHALL 按各入口对应分支执行写入
- **AND** 写入后两个入口 MUST 使用相同 L0 版本并保持语义等价

### Requirement: L1 框架规则升级必须保护无法识别的本地内容

系统 MUST 按完整正文识别当前及历史 L1。两种模式均先归档原文件，再将用户差异保留为覆盖并原子发布当前模板。标记用于定位候选版本，完整内容不匹配时按本地改写处理。

#### Scenario: L1 原子替换失败
- **WHEN** `atomic_write` 未能发布已经备份的规则
- **THEN** 原位文件保留运行前内容，原文可从 `cadence/legacy/<14 位时间戳>/<相对项目根路径>` 恢复。

#### Scenario: 识别到旧版框架规则

- **WHEN** 目标项目的协作规则具有受支持的旧版本标记，且完整文件内容与该受支持旧版规范逐字一致
- **THEN** `rule-config` MUST 先将原文件复制归档到 `cadence/legacy/`
- **AND** 仅在归档成功后 SHALL 以当前版本原子替换原位并报告

#### Scenario: 旧版本标记匹配但完整内容漂移

- **WHEN** 目标协作规则具有受支持的旧版本标记，但完整文件内容与该标记对应的已知旧版规范不一致
- **THEN** `rule-config` MUST 将其视为与任何已知框架版本不匹配的未知本地修改
- **AND** 普通模式与 no-interrupt 模式 MUST 执行相同动作：先将原文件复制归档到 `cadence/legacy/`，归档成功后 SHALL 以当前框架版本原子替换原位并报告
- **AND** 处理 MUST 不经用户决策

#### Scenario: 当前 v1 标记存在但完整内容漂移

- **WHEN** 项目从 v1 升级，目标含 v1 标记但与任何已知 v1 正文不同
- **THEN** `rule-config` MUST 将其视为与任何已知框架版本不匹配
- **AND** 普通模式与 no-interrupt 模式 MUST 执行相同动作：先将原文件复制归档到 `cadence/legacy/`，归档成功后 SHALL 以当前框架版本原子替换原位并报告
- **AND** 处理 MUST 不经用户决策

#### Scenario: 发现其他未知本地修改

- **WHEN** 目标协作规则无标记、版本未知或完整内容与任何已知框架版本均不匹配
- **THEN** 普通模式与 no-interrupt 模式 MUST 执行相同动作：先将原文件复制归档到 `cadence/legacy/`，归档成功后 SHALL 以当前框架版本原子替换原位并报告
- **AND** 处理 MUST 不经用户决策

#### Scenario: L1 备份失败

- **WHEN** 受支持旧版本升级或未知本地修改处理等任意 L1 分支要求创建归档，但归档失败
- **THEN** `rule-config` MUST 立即终止该次 L1 更新
- **AND** `rule-config` SHALL NOT 替换或改变原协作规则文件

#### Scenario: 无基线项目升级旧工作流
- **WHEN** 项目缺少本地基线，旧 v1 工作流混有项目自定义
- **THEN** 仅将无法归属历史框架的用户差异保留为覆盖，独立覆盖内容保留，旧门禁不会被提升为用户规则

#### Scenario: 经旧 CLI 连续升级
- **WHEN** 历史 L1 经旧 CLI 合并，自动抽取区含可从历史正文或原始归档重放的框架条款
- **THEN** apply 纠正可证明的自动提取，保留手写区和真正的项目差异，再次 apply 零写入

#### Scenario: 当前模板之外的同文项目条款
- **WHEN** 缺少本地基线且用户在完整旧模板后新增章节，正文与另一份历史模板中的条款逐字相同
- **THEN** 按本项目旧模板识别来源，将新增章节标题和正文都保留在实际生效的覆盖文件中

#### Scenario: 无基线项目升级已分发 v2 工作流

- **WHEN** 项目缺少本地基线，目标协作规则正文与已分发的 v2 正文逐字一致，且该正文已作为历史正文来源随 skill 分发
- **THEN** `rule-config` MUST 判定为受支持旧版升级而非本地改写，覆盖基线来源为该 v2 历史正文
- **AND** 用户覆盖文件 MUST 保持不变，升级后的正文 MUST NOT 含点名外部配置实体的旧框架行

#### Scenario: 已分发 v2 正文含用户追加行

- **WHEN** 目标协作规则正文为已分发的 v2 正文加用户追加行，且项目缺少本地基线
- **THEN** `rule-config` MUST 按既有语义判定为与任何已知框架版本不匹配的本地改写
- **AND** 用户追加行 MUST 完整保留在覆盖文件中，框架行 MUST NOT 混入该覆盖文件

#### Scenario: 有基线项目升级已分发 v2 工作流

- **WHEN** 项目的本地基线记录了已分发的 v2 正文，目标协作规则正文与该基线逐字一致
- **THEN** `rule-config` MUST 判定为受支持旧版升级，覆盖基线来源为本地基线
- **AND** 用户覆盖文件 MUST 保持不变
- **AND** 升级后的正文 MUST NOT 含点名外部配置实体的旧框架行

### Requirement: Claude Code、Kimi Code 与 Codex 入口必须语义等价

系统 SHALL 允许针对客户端入口语法进行适配,但 MUST 保持任务信号、Skill 顺序、阶段门禁、失败关闭和轻量豁免语义在 Claude Code、Kimi Code、Codex、pi 与 omp 五端等价。omp 端经 `.omp/AGENTS.md` 受管活引用获得与根 `AGENTS.md` 等价的路由语义;omp 调用 Skill 的形式为全文读取 `skill://<名>`(与 pi 的全文读取同类)。

#### Scenario: Kimi Code 使用 AGENTS 入口

- **WHEN** Kimi Code 读取项目 `AGENTS.md`
- **THEN** 它获得与 Claude Code 从 `CLAUDE.md` 获得的等价路由语义
- **AND** 新功能、直接 apply 和完工声明使用相同门禁

#### Scenario: omp 使用受管活引用入口

- **WHEN** omp 会话读取项目 `.omp/AGENTS.md`
- **THEN** 它获得与其他端从根入口获得的等价路由语义(CodeGraph 块经活引用无副本跟随)
- **AND** 新功能、直接 apply 和完工声明使用相同门禁

#### Scenario: 客户端语法不同

- **WHEN** 某客户端调用 Skill 的语法与其他客户端不同
- **THEN** 生成入口可以使用该客户端支持的语法
- **AND** 不得删除或改变规范 Skill 的触发顺序

### Requirement: 规则层集成不得依赖 legacy 或运行时状态机
系统 MUST NOT 依赖任何 legacy 工作流插件、Hook、守护进程或“规则是否已读”状态来实现本协作流程。

#### Scenario: 客户端没有 Hook 能力
- **WHEN** 目标客户端没有可用的 SessionStart 或编辑前 Hook
- **THEN** L0、L1 和 L2 仍独立表达完整的路由和门禁

#### Scenario: legacy 工作流插件被移除
- **WHEN** 业务项目不存在或移除任何 legacy 工作流插件
- **THEN** OpenSpec 与 Superpowers 协作规则仍可正常使用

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

### Requirement: 规则模板必须携带共享 frontmatter 分桶契约

框架受管规则模板 MUST 按客户端适用范围携带 YAML frontmatter，落地文件与所选模板逐字一致。

#### Scenario: 发布各分桶的模板
- **WHEN** `rule-config` 为八项落地规则选择对应的来源模板
- **THEN** 各端按下列字段加载相应规则

- **常驻桶**(`language.md`):`description` + `alwaysApply: true`,无 `paths` —— Claude 端无条件强载,omp 端常驻;
- **条件桶**(`code-usage.md`、`code-reading.md`、`document-storage.md`、`markdown-format.md`、`playwright.md`):`description` + 非空 `paths` glob —— Claude 端仅在触达匹配路径时注入,omp 端进索引按需 `rule://` 读取;`code-usage`/`code-reading` 双源按项目类型分化,coding 落地源给源码扩展名 glob(`SOURCE_EXTS` 口径 + `tsx`/`jsx` 增补),non-coding 落地源给永不匹配 glob(退化为行为路由桶);
- **行为路由桶**(`openspec-superpowers-workflow.md`):`description` + 永不匹配 glob —— Claude 端不自动注入,仅经 L0 路由必读;omp 端索引全 agent 可见(框架模板 MUST NOT 携带 `agents` 限定——子代理自行读取初始化的规则;`agents:` 为 omp 原生可选字段,由用户在项目规则中自行添加,框架与 eval 均不使用);
- **媒体触发桶**(`mcp-servers.md`):`description` + 图片/媒体 glob —— Claude 端触图自动载,其余场景经 L0 路由必读;omp 端索引;
- `README.md` 模板不变(目录页常驻,不参与 omp 桥接)。

frontmatter 契约 MUST 对各端互不干扰:Claude 仅消费 `paths`,omp 仅消费 `description`/`alwaysApply`/`agents`,未知字段各端静默忽略(2026-09-09 实测交叉容忍)。永不匹配 glob 的文件内 MUST 附注释标注意图。

#### Scenario: 老项目重跑获得分桶 frontmatter

- **WHEN** 已有无 frontmatter 落地规则的项目重新运行 `rule-config`
- **THEN** 权威覆盖后落地文件与含 frontmatter 的模板逐字一致
- **AND** Claude Code 新会话启动时不再强载条件桶/行为路由桶/媒体触发桶规则正文

#### Scenario: omp 索引行含描述

- **WHEN** omp 会话在完成桥接的项目中启动
- **THEN** 系统提示的规则索引仅含各规则名与 description,不含任何规则正文

### Requirement: 知识库入口独立升级

系统 MUST 在普通及 `--no-interrupt` 模式将知识库区块作为独立于 L0 的受管单元，维护同级结构。L0 外保留规则仅对下列精确匹配的知识库模板允许迁移。知识库与路由重叠时 M3、M4 优先于一般路由归并规则。

#### Scenario: M1 存量标准入口

- **WHEN** 输入为原概览、原指南或含详细规则链接的原概览标准块
- **THEN** MUST 预演真实变动，备份后更新任务边界并沿用链接有无，自检对待升级块报漂移，更新后再次运行无新增变动
- **AND** 不读取应用知识库来决定迁移，不改变项目详细规则

#### Scenario: M2 自定义或无知识库

- **WHEN** 入口不含知识库块，或正文不同于已知标准
- **THEN** MUST 不创建知识库块，自定义正文保持原样并告警，自定义本身不算漂移

#### Scenario: M3 路由分离

- **WHEN** 仅有知识库入口，或唯一的规范当前或历史 L0 嵌入知识库块
- **THEN** MUST 将路由及强制规则置于知识库之外，嵌套的当前版也须由自检报漂移并可修复

#### Scenario: M4 不安全输入及备份失败

- **WHEN** 知识库标记重复、残缺、交叉、处于围栏内或嵌套不明，含嵌套的 v0 或嵌套且被用户修改过的路由
- **THEN** MUST 自检报漂移，预演和应用在发布前报文件和行号并退出 1，项目零写入，非嵌套的 v0 仍按原规则处理
- **AND** 任一必要备份失败不得发布任一入口，不能通过全局白名单豁免旧知识库行
