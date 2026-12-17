## Purpose

为 pre-check 提供确定性、可审计且可复跑的五阶段脚本执行契约，统一模型入口、结构化报告、性能边界、冲突处理和验证失败语义，确保既有实施行为能够被自动化验收并长期维护。

## Requirements

### Requirement: 五阶段编排与结构化阶段报告

pre-check 的 `run` MUST 按 `base-tools` → [`upgrade`，仅 `--upgrade`] → `openspec` → `superpowers-git` → `superpowers-links` → `verify` 的顺序执行；未传 `--upgrade` 时 `phases[]` MUST NOT 出现 `upgrade` 条目。输出 JSON MUST 保留既有 `steps[]` 并提供 `phases[]`；每项 MUST 恰好包含九个基础字段 `phase`、`result`、`action`、`duration_ms`、`created`、`updated`、`skipped`、`conflicts`、`error`，`result` 取 `success`、`partial`、`failed`、`skipped` 或 `not-run`，`duration_ms` 为非负整数，`error` 为字符串或 `null`。阶段计数 MUST 反映实际创建、更新、跳过与冲突，不得用 `skipped` 隐藏写入。顶层 `schema` MUST 保持 `cadence.skill-receipt/v1`，未知 `result` 取值按非成功处理。

#### Scenario: 首次运行完成五阶段并报告 Git 与链接元数据

- **WHEN** 项目执行一次完整 `run`，且工具、OpenSpec 投影、Superpowers 来源/软链与复核均可处理
- **THEN** 报告按上述五阶段顺序包含 `phases[]`，写入阶段的 `created` 或 `updated` 计数反映实际结果，Git 阶段包含四个 Git 字段，软链阶段包含 `source_entries` 和 `layers[]` 字段；传入 `--upgrade` 时 `phases[]` 为六项且 `upgrade` 位于 `base-tools` 与 `openspec` 之间

#### Scenario: 阶段错误进入对应 error 字段

- **WHEN** Git 阶段发生来源或命令错误，或 verify 阶段发现产物不完整
- **THEN** 对应 phase 的 `result` 为 `failed` 或普通模式下的 `partial`，且 `error` 为非空错误说明；错误不会只存在于非结构化 stderr 中

#### Scenario: Codex 层为扁平布局

- **WHEN** `superpowers-links` 阶段在全新环境完成
- **THEN** 四层各存在同名软链，Codex 层条目直接位于 `~/.codex/skills/<name>`，且每条软链最终解析到 Superpowers 来源目录

#### Scenario: 旧嵌套层条目被迁移

- **WHEN** 环境中存在旧布局 `~/.codex/skills/skills/<name>` 的 Superpowers 受管链接
- **THEN** 新布局 `~/.codex/skills/<name>` 被建立为可解析软链，旧层中该条目被移除，旧层目录在迁空后被删除

#### Scenario: 未传 --upgrade 时不出现 upgrade 条目

- **WHEN** 以 `run` 或 `check` 执行且未传入 `--upgrade`
- **THEN** `phases[]` MUST NOT 出现 `upgrade` 条目，也 MUST NOT 出现 `upgrade` 的 `not-run` 条目

### Requirement: SKILL.md 三步调用契约

pre-check 的 SKILL.md MUST 将模型入口限定为三步：定位 pre-check 脚本并拼出绝对路径；在项目根目录以一次脚本调用执行 `run`（可传递镜像、`--no-interrupt` 或升级参数）；读取 JSON 报告并以中文呈现结果。模型 MUST NOT 临场重写安装、更新、Git 或软链编排命令，不得通过 heredoc 或等价临时脚本补全阶段动作；单次 pre-check 交互的工具调用总数 MUST 不超过 5 次。`unsupported`、冲突或失败状态 MUST 由报告显式呈现并交由人工处理，不得静默回退到模型自由编排。未执行阶段 MUST 以 `result=not-run` 条目显式呈现，MUST NOT 以缺席或 `skipped` 表示；呈现 `not-run` 条目时 MUST 说明该阶段未执行及其 `reason`，MUST NOT 呈现为「已跳过」或「无变更」。

#### Scenario: 模型用项目根的一次调用完成 pre-check
- **WHEN** 模型已定位 `<PRE_CHECK_SH>`，并从项目根执行 `bash "<PRE_CHECK_SH>" run` 及所需脚本参数
- **THEN** 脚本负责五阶段动作，模型不再执行逐项安装、OpenSpec 更新、Superpowers Git 或软链命令，并随后只读取报告呈现结果；传入 `--upgrade` 时报告多出条件阶段 `upgrade`，模型按同一呈现规则处理

#### Scenario: 调用上限与失败不得被临场编排绕过
- **WHEN** 报告显示 `unsupported`、冲突或阶段失败
- **THEN** SKILL 契约要求模型停止自动补写或自行改写命令，按模式报告/终止并交由人工处理，且整个入口保持不超过 5 次工具调用

### Requirement: 统一性能验收与网络熔断

pre-check 的可接受性能线 MUST 对冷热启动、增量运行和首次工具/Superpowers 获取一视同仁，端到端耗时统一不超过 120 秒。脚本 MAY 使用 240 秒作为网络异常的硬熔断上限；超过该上限 MUST 判为基础设施失败（`INFRA_FAIL`），不得将 240 秒视为合格性能线或为冷启动另设宽松预算。

#### Scenario: 冷启动也必须满足统一验收线
- **WHEN** 在隔离项目首次执行 pre-check，包含必要的工具安装、OpenSpec 投影补齐或 Superpowers 首次获取
- **THEN** 端到端耗时不超过 120 秒，且不得因冷启动而适用更宽的成功阈值

#### Scenario: 网络异常只触发 240 秒熔断
- **WHEN** 网络候选持续异常导致执行达到 240 秒熔断上限
- **THEN** 执行判定为 `INFRA_FAIL` 并停止相应网络动作；该结果不被报告为性能合格

#### Scenario: OpenSpec 重试不得使整体超出熔断上限
- **WHEN** OpenSpec CLI ≥ 2.1.0 的初始化或更新在多个加速代理候选上依次超时
- **THEN** 该阶段按其阶段级网络预算停止重试并以失败报告，整体运行耗时不超过 240 秒熔断上限

### Requirement: 冲突结果与 no-interrupt 恢复语义

普通模式发现同名非软链冲突时 MUST 保留原内容，记录 warning/skip 并增加 `conflicts` 计数，不得静默忽略；在没有其他阶段错误时，该阶段结果 MUST 为 `success`，并可以在冲突后继续下游与统一报告。`--no-interrupt` 模式处理冲突时 MUST 按备份→创建→验证顺序执行：三步均成功则 phase 结果为 `success`，仅当备份、创建或验证链任一步失败时才为 `failed`；成功恢复不得因曾经存在冲突而错误判定失败。

#### Scenario: 普通模式冲突可继续但必须可审计
- **WHEN** 目标路径已有同名非软链，且以普通模式运行
- **THEN** 原内容保持不变，阶段结果为 `success`，报告记录 warning/skip 和正的 `conflicts` 计数，并继续执行可继续的后续阶段，而不是静默跳过冲突

#### Scenario: no-interrupt 冲突恢复链成功
- **WHEN** `--no-interrupt` 遇到同名非软链，备份、创建目标软链和解析验证均成功
- **THEN** 该 phase 的 `result` 为 `success`，且报告保留冲突及动作计数供审计

#### Scenario: no-interrupt 恢复链失败即失败快返
- **WHEN** `--no-interrupt` 的备份、创建或验证任一步失败
- **THEN** 该 phase 的 `result` 为 `failed` 并记录错误，且不得把恢复不完整报告为 success

### Requirement: 幂等重跑与 precheck-v2 基线守卫

对已就绪项目重跑 pre-check MUST 不写入目标树；五个阶段 MUST 均报告 `skipped`，整体 MUST 报告 `all-skipped`（或等价的整体跳过动作），并且目标树前后 diff 为零。幂等重跑 MUST NOT 产生 `not-run` 条目；`skipped` 仍表示「已执行且零变更」。实现与验收 MUST 以 `precheck-v2` 作为旧实现、真实投影布局和隔离本地 Git 来源重采的 1:1 基线；基线对照 MUST 保护非目标文件不被改写，同时不得放宽真实 OpenSpec 投影的数量和命名判定来制造假绿。

#### Scenario: 已初始化项目二次运行零写入
- **WHEN** 首次运行已经建立所有必需投影、Git 来源和四层正确软链，随后以相同参数再次运行
- **THEN** 五个 phase 的 `created`、`updated`、`conflicts` 均为 0，五 phase 均 `skipped` 且 `superpowers-links`/`verify` 的 `action` 为 `all-skipped`，目标树 diff 为空

#### Scenario: 基线对照拒绝非目标变更
- **WHEN** 将新实现首跑结果与 `precheck-v2` 基线在同一隔离 fixture 中逐项比较
- **THEN** 目标行为与产物保持 1:1，任何非目标文件变化或通过虚构旧命名布局放宽检查的行为均使验收失败

#### Scenario: 幂等重跑不产生 not-run 条目

- **WHEN** 对已就绪项目重跑 pre-check 且全部阶段均已执行
- **THEN** 报告 MUST NOT 含任何 `result=not-run` 条目，也 MUST NOT 含 `reason` 字段

### Requirement: 只读 verify 与失败快返

`verify` 阶段 MUST 只读复核五阶段产物路径、数量、软链最终可解析性及报告所需状态，零写入且无冲突时结果为 `skipped`。软链可解析性复核 MUST 覆盖四层每个受管软链：`SKILL.md` MUST 可读，不可读时 MUST 写入 `VERIFY_ERROR` 并使总体失败；`~/.codex/skills/.system` 与插件缓存下的条目 MUST NOT 计入受管集合。在 `--no-interrupt` 模式下，任一前置阶段失败 MUST 立即返回 `failed` 并阻断下游写入，同时 MUST 为计划内未执行阶段写入 `not-run` 条目并附 `reason`；普通模式的前置阶段失败 MUST 记录 `partial`、错误与返回码，继续可执行的下游阶段，并由主流程统一 emit 最终报告。verify 发现错误时 MUST 将 `VERIFY_ERROR` 写入自身 `error` 字段并使总体结果可判定失败。

#### Scenario: verify 成功时只读且可跳过

- **WHEN** 五阶段产物均完整、软链可解析且没有冲突，执行 verify
- **THEN** verify 不创建或更新文件，报告其 `result` 为 `skipped`，`action` 为 `all-skipped` 或等价的整体只读跳过动作

#### Scenario: 受管软链不可解析即失败

- **WHEN** 任一层的受管软链最终解析不到可读的 `SKILL.md`
- **THEN** `verify` 阶段 `result` 为 `failed`，`error` 字段记录具体路径，整体运行结果为失败

#### Scenario: 系统技能目录不计入受管集合

- **WHEN** `~/.codex/skills/.system` 下存在 Codex 内置技能
- **THEN** verify 不把这些条目计入受管集合，也不因它们产生 `VERIFY_ERROR`

#### Scenario: no-interrupt 前置失败阻断下游

- **WHEN** `--no-interrupt` 下 base-tools、openspec、superpowers-git 或 superpowers-links 任一阶段失败
- **THEN** 脚本立即报告失败并阻断所有下游写入，不执行后续会产生写入的阶段，同时为计划内未执行的阶段各写入一条 `result=not-run` 条目，其 `reason` 为 `upstream-failed:<失败阶段名>`

#### Scenario: 普通模式 partial 续跑并统一输出

- **WHEN** 普通模式下任一前置阶段失败但流程仍可继续
- **THEN** 失败阶段记录 `partial`、错误和返回码，后续阶段按规则继续，最终只由主流程统一 emit 一份完整报告，不回退模型临场编排；普通模式 MUST NOT 产生 `not-run` 条目（信号中断与非信号异常退出除外）

### Requirement: OpenSpec 作用域与初始化参数

pre-check MUST 在为缺失客户端执行 OpenSpec 初始化前探测 CLI 版本。CLI 版本 ≥ 2.1.0 时，MUST 为初始化调用显式指定项目作用域，使技能写入项目根的共享技能目录；CLI 版本低于 2.1.0 时，MUST NOT 传入该参数，保持既有调用形态。CLI 版本无法解析时 MUST 按低于 2.1.0 处理。四端投影复核失败时，对应 phase 的 `error` MUST 保留既有失败前缀，并在 CLI ≥ 2.1.0 时追加说明该版本默认把技能装入用户家目录的全局作用域，以及在项目根重跑初始化的补救方向。

#### Scenario: 2.1.0 在无既有投影的项目上产出项目根投影
- **WHEN** 项目内没有任何既有 OpenSpec 技能投影，且 CLI 版本为 2.1.0
- **THEN** 初始化调用带项目作用域参数，共享技能写入项目根的共享技能目录并登记已配置客户端，用户家目录下不出现任何 OpenSpec 技能目录，四端复核通过且 phase 结果为 `success`

#### Scenario: 旧版本 CLI 不接受作用域参数
- **WHEN** CLI 版本为 2.0.0 或更早
- **THEN** 初始化调用不携带作用域参数，既有调用形态与既有判定口径不变

#### Scenario: 复核失败文案点名作用域原因
- **WHEN** CLI 版本 ≥ 2.1.0 且四端投影复核失败
- **THEN** phase 的 `error` 以既有失败前缀开头，并写明该版本默认装入家目录全局作用域的原因与补救方向

### Requirement: OpenSpec 网络调用超时与镜像回退

OpenSpec CLI ≥ 2.1.0 的初始化与更新需要访问 GitHub 获取技能，而 CLI 自身不提供网络超时。pre-check MUST 对该版本的初始化与更新施加单次调用超时与阶段级网络预算，MUST 使二者在同一阶段内共享同一截止时间，MUST NOT 通过重复重试使整体运行突破仓库规定的网络熔断上限。单次调用超时 MUST 不超过 60 秒，阶段级网络预算 MUST 不超过 180 秒，两者 MUST 可由环境变量调整。超时 MUST 按失败报告，对应 phase 的 `error` MUST 写明已尝试次数与下一步。CLI 低于 2.1.0 时，MUST NOT 施加该超时，保持既有调用形态。

`--mirror cn` 时，pre-check MUST 按镜像配置给出的 GitHub 加速代理候选顺序访问 GitHub，前一个候选失败时方可尝试下一个。MUST 通过仅作用于该次命令子进程的 git url 重写实现，MUST NOT 写入任何 git 全局或仓库配置，MUST NOT 改写用户已有的同类环境配置。默认镜像 MUST 直连，不启用代理。

#### Scenario: GitHub 不可达时有界失败
- **WHEN** CLI 版本 ≥ 2.1.0 且 GitHub 在超时窗口内始终不可达
- **THEN** 阶段以失败结束并写明超时、已尝试次数与下一步，整个运行不会因该调用无限挂起

#### Scenario: 加速代理逐个回退
- **WHEN** `--mirror cn` 下第一个加速代理候选访问失败而第二个可用
- **THEN** 脚本依次尝试候选并在可用候选上成功完成调用，报告不出现失败

#### Scenario: 代理改写只作用于本次调用
- **WHEN** 脚本经加速代理完成 OpenSpec 调用
- **THEN** 重写仅出现在该次命令的子进程环境中，git 配置与用户既有环境配置保持不变

### Requirement: 升级范围与镜像透传

`--upgrade` 的升级范围 MUST 包含 ast-grep、codegraph、openspec、pi-mcp-adapter 与 uv 本体，MUST NOT 包含 uvx 临时包与 playwright-cli。pi-mcp-adapter MUST 经其自身的更新机制升级，MUST 沿用当前镜像的 npm 源，MUST NOT 直接改写其安装目录；版本低于当前源 latest 时 MUST 升级并记录版本变化，已是最新时 MUST NOT 触发更新动作，版本固定写法 MUST 视为用户的有意选择并保持不变，升级后版本未追到 latest MUST 记为升级失败。

安装 pi-mcp-adapter 与获取 codegraph 外网回退下载时 MUST 跟随当前镜像；codegraph 在大陆镜像下 MUST 经 GitHub 加速代理获取回退下载，用户已自行设置下载源时 MUST NOT 覆盖。pre-check MUST NOT 执行 codegraph 的初始化、索引或同步。

#### Scenario: 落后版本被升级并记录版本变化
- **WHEN** `--upgrade` 下 pi-mcp-adapter 的已装版本低于当前源 latest
- **THEN** 脚本通过 pi 的更新机制完成升级，报告该工具的版本由旧值变为新值，且升级调用使用当前镜像的 npm 源

#### Scenario: 已是最新与固定版本不触发更新
- **WHEN** pi-mcp-adapter 已是当前源 latest，或其包名带固定版本写法
- **THEN** 脚本不发起更新动作，对应步骤保持既有状态

#### Scenario: 升级未达 latest 记为失败
- **WHEN** 更新动作执行后已装版本仍未追到 latest
- **THEN** 对应步骤记为升级失败并带上目标版本与当前版本，整体结果按既有失败语义判定；`upgrade` phase 的 `error` 为 `<tool>: <latest> → <current>` 摘要，`--no-interrupt` 下 MUST 中止并把下游计划内 phase 记为 `not-run`（`reason=upstream-failed:upgrade`）

#### Scenario: 脚本不重建 codegraph 索引
- **WHEN** pre-check 完成工具检查与升级
- **THEN** 脚本不执行 codegraph 的初始化、索引或同步，索引由后续阶段决定

### Requirement: 阶段专属字段与 not-run 字段约束

**已完成**的 `superpowers-git` 条目 MUST 额外提供 `origin`、`branch`、`before_revision`、`after_revision` 四个 Git 字段；**已完成**的 `superpowers-links` 条目 MUST 额外提供 `source_entries` 与 `layers[]` 字段，以支持来源条目和链路层级的审计。`result` 为 `not-run` 的条目 MUST 额外提供 `reason`。`not-run` 条目与 `error` 以 `interrupted:` 开头的 in-flight 条目 MUST NOT 携带上述阶段专属字段。

#### Scenario: 已完成阶段携带阶段专属字段

- **WHEN** `superpowers-git` 与 `superpowers-links` 阶段均已执行完成
- **THEN** 两个条目分别携带四个 Git 字段与 `source_entries`、`layers[]` 字段

#### Scenario: not-run 条目不携带阶段专属字段

- **WHEN** 报告中出现 `result=not-run` 的 `superpowers-git` 或 `superpowers-links` 条目
- **THEN** 该条目不含 `origin`、`branch`、`before_revision`、`after_revision`、`source_entries`、`layers` 任一字段，且额外提供 `reason`

#### Scenario: 被信号打断的 in-flight 条目只带九个基础字段

- **WHEN** `superpowers-git` 或 `superpowers-links` 阶段被信号打断，回执写入其 in-flight 终态条目
- **THEN** 该条目只含九个基础字段，`error` 以 `interrupted:` 开头，MUST NOT 携带 Git 四字段或 `source_entries`、`layers[]`

### Requirement: Superpowers 四层软链与 Codex 扁平布局

`superpowers-links` 阶段 MUST 把 Superpowers 条目软链到四层：`~/.agents/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.pi/agent/skills`；Codex 层 MUST 为扁平目录 `~/.codex/skills/<name>`，MUST NOT 使用 `~/.codex/skills/skills/<name>` 嵌套布局，并 MUST 迁移旧嵌套层中本阶段托管的链接、迁空后删除旧目录。

#### Scenario: 四层软链与 Codex 扁平目录

- **WHEN** `superpowers-links` 阶段在全新环境完成
- **THEN** 四层各存在同名软链，Codex 层条目直接位于 `~/.codex/skills/<name>`，不使用嵌套布局

#### Scenario: 旧嵌套层迁空后删除

- **WHEN** 旧嵌套层中存在本阶段托管的链接
- **THEN** 链接被迁移到扁平层，旧层条目被移除，旧层目录在迁空后被删除

### Requirement: 升级阶段条目、计数与失败摘要

升级动作 MUST 归属独立的 `upgrade` phase 条目：该条目 MUST 以 `updated` 反映成功升级的工具数、以 `skipped` 反映无需升级的工具数，升级失败的工具 MUST NOT 计入任一计数，`created` 与 `conflicts` MUST 为 0；`--no-interrupt` 首错快返时未被调用的升级目标 MUST NOT 计入 `skipped` 或任何计数。`action` MUST 取 `upgrade-tools`（`updated>0`）或 `upgrade-checked`（`updated==0`），失败一律由 `result` 与 `error` 承载。升级阶段在两种模式下只要有工具失败 MUST 以非零返回码结束该阶段。失败时 phase `error` MUST 为固定格式 `<tool>: <latest> → <current>` 的阶段级摘要（多工具以 `; ` 连接），其中的 latest 与 current MUST 与 `steps[]` 同名 `failed` 项逐字一致。

#### Scenario: 全部工具已最新时 upgrade 条目为已执行无变更

- **WHEN** `run --upgrade` 下五个升级目标均无需升级且全部被调用
- **THEN** `upgrade` 条目 `result=skipped`、`action=upgrade-checked`、`updated=0`、`skipped=5`，下游阶段继续执行

#### Scenario: 至少一个工具成功升级时计数为正

- **WHEN** 普通模式 `run --upgrade` 跑完五个升级目标且至少一个成功升级、无失败
- **THEN** `upgrade` 条目 `result=success`、`action=upgrade-tools`、`updated≥1`，且 `updated` + `skipped` + 失败工具数等于 5

#### Scenario: 升级失败时 phase 摘要与 steps 一致

- **WHEN** 升级后已装版本未追到 latest
- **THEN** `upgrade` 条目的 `error` 为 `<tool>: <latest> → <current>` 摘要，其中 latest 与 current 与 `steps[]` 同名 `failed` 项逐字一致；普通模式记 `result=partial`，`--no-interrupt` 记 `result=failed`

#### Scenario: no-interrupt 首错快返不伪计 skipped

- **WHEN** `--no-interrupt` 下第一个升级目标即失败，脚本中止且剩余目标未被调用
- **THEN** `upgrade` 条目的 `skipped` 与 `updated` 均为 0，剩余目标不出现在任何计数中，下游计划内 phase 记为 `not-run`

### Requirement: 中止时未执行阶段写入 not-run 条目

计划建立后发生中止时，回执 MUST 为本次计划内尚未执行的每个 phase 写入一条 `result=not-run` 条目，顺序与计划一致，每个 phase 名在 `phases[]` 中至多出现一次（`--no-interrupt` 前置失败、升级钩子失败、信号中断、阶段自身返回 129/130/143 与无 pending 的中止路径下恰好出现一次；非信号异常退出路径允许缺 in-flight 一项）。导致中止的完整错误文案 MUST 留在失败 phase 的 `error` 与 `steps[]` 中，`reason` MUST 只承载指向、MUST NOT 复制错误文案。计划未建立的中止（参数或镜像错误）MUST NOT 写入 `not-run` 条目，`phases[]` 保持为空数组。

#### Scenario: no-interrupt 前置失败时下游显式 not-run

- **WHEN** `--no-interrupt` 下 `base-tools` 阶段失败导致中止
- **THEN** `phases[]` 依次为 `base-tools`（`result=failed` 且 `error` 非空）与 `openspec`、`superpowers-git`、`superpowers-links`、`verify` 四条 `not-run` 条目，四条的 `reason` 均为 `upstream-failed:base-tools`，下游目标树零写入

#### Scenario: 升级钩子失败时下游显式 not-run

- **WHEN** `run --upgrade --no-interrupt` 下升级钩子失败导致中止
- **THEN** `phases[]` 依次为 `base-tools`、`upgrade`（`result=failed` 且 `error` 非空）与 `openspec`、`superpowers-git`、`superpowers-links`、`verify` 四条 `not-run` 条目，四条的 `reason` 均为 `upstream-failed:upgrade`

#### Scenario: 计划未建立时不写 not-run

- **WHEN** 因缺少子命令、未知参数、重复子命令或未知镜像而以用法错误退出
- **THEN** `phases[]` 为空数组，报告不含任何 `not-run` 条目，`action`、`exit_code` 与 `overall` 与既有语义一致

### Requirement: not-run 条目字段契约

`result=not-run` 条目 MUST 取 `action` 为 `not-run`、`duration_ms` 为 `0`、`created`/`updated`/`skipped`/`conflicts` 均为 `0`、`error` 为 `null`。`reason` MUST 取闭集 `upstream-failed:<phase>`、`signal:<SIGHUP|SIGINT|SIGTERM>`、`unexpected-exit:rc=<n>` 之一；扩展该闭集 MUST 走规格 delta。

#### Scenario: not-run 条目字段取值固定

- **WHEN** 报告中出现任意一条 `result=not-run` 条目
- **THEN** 该条目的 `action` 为 `not-run`、`duration_ms` 为 0、四项计数均为 0、`error` 为 `null`，且 `reason` 取上述闭集之一

#### Scenario: not-run 不得被读成自身失败或已执行无变更

- **WHEN** 消费方只读 `result` 字段判断阶段状态
- **THEN** `not-run` 与 `skipped`（已执行且零变更）和 `failed`（该阶段自身失败）三者互不混淆，`not-run` 条目的 `error` 恒为 `null`

### Requirement: 中止原因显式写入与信号判定边界

中止原因 MUST 由信号 trap 与阶段屏障显式写入，MUST NOT 由回执内容反推。阶段函数自身返回 129、130 或 143 MUST 按普通返回码处理：对应 phase 记 `result=failed` 且 `error` 形如 `phase-failed:<phase>:rc=<rc>`，MUST NOT 出现 `interrupted:` 前缀，其后未记录的计划内 phase 在 `--no-interrupt` 下的 `reason` 取 `upstream-failed:<phase>`。

#### Scenario: phase 自身返回 129/130/143 不被当作信号

- **WHEN** 外部命令透传退出码使阶段函数返回 129、130 或 143，且未收到真实信号
- **THEN** 该 phase 记 `result=failed` 且 `error` 形如 `phase-failed:<phase>:rc=<rc>`，报告中不出现 `interrupted:` 前缀，其后未记录的计划内 phase 的 `reason` 为 `upstream-failed:<phase>`

### Requirement: 信号中断的 in-flight 终态

收到 `SIGHUP`、`SIGINT` 或 `SIGTERM` 时，回执 MUST 为被信号打断的正在执行阶段写入恰好一条终态条目：`result=failed`、`error` 以 `interrupted:` 前缀开头并给出信号名、`duration_ms` 为已耗时、计数为截至中止的累计值；该条目 MUST NOT 携带阶段专属字段。该条目的计数 MUST NOT 作为完成态证据，脚本 MUST 在 stderr 提示可能存在部分写入（不得为此新增 JSON 字段）。其后计划内未执行的 phase MUST 各有一条 `not-run`（`reason=signal:<SIG>`）。stdout MUST 仍为一份完整 JSON，退出码保持 129、130、143。

#### Scenario: 信号中断时 in-flight 收尾且下游 not-run

- **WHEN** 计划建立后阶段执行期间收到 `SIGHUP`、`SIGINT` 或 `SIGTERM`
- **THEN** `phases[]` 中存在恰好一条 in-flight 条目，其 `result=failed`、`error` 形如 `interrupted:<SIG>`、`duration_ms` 为非负整数；其后的计划内未执行 phase 各有一条 `not-run` 且 `reason=signal:<SIG>`；已完成 phase 条目保持原样，每个 phase 名恰好出现一次；`overall=failed`，退出码分别为 129、130、143，stdout 仍为一份完整 JSON

#### Scenario: 信号发生在计划建立之前

- **WHEN** 信号在参数解析或镜像加载阶段到达，计划尚未建立
- **THEN** `phases[]` 为空数组，报告不写 `not-run` 条目

### Requirement: 非信号异常退出的 in-flight 缺席

非信号异常退出（如未绑定变量触发 `set -u`）时，回执 MUST NOT 为正在执行的阶段追加终态条目，该阶段在 `phases[]` 中缺席；其后计划内未记录的 phase MUST 各有一条 `not-run`，`reason` 取 `unexpected-exit:rc=<n>`，`<n>` 为进程退出码。该情形下 `phases[]` 的名字序列允许缺当前 in-flight 一项，其余计划项 MUST 顺序完整、无重复。

#### Scenario: 非信号异常退出时 in-flight 缺席且下游 not-run

- **WHEN** 计划建立后脚本因未绑定变量等非信号原因异常退出，且中止时无已记录的中止原因
- **THEN** 正在执行的阶段在 `phases[]` 中缺席，其后计划内未记录的 phase 各有一条 `not-run` 且 `reason` 为 `unexpected-exit:rc=<n>`，其余计划项顺序完整、无重复

### Requirement: 中止收尾的边界与补写规则

中止收尾 MUST 按计划顺序只补写「位于中止边界之后且尚未记录」的计划项，MUST NOT 补写已记录的 phase，MUST NOT 补写边界之前（含边界本身）的 phase。边界按序取：正在执行的阶段名 → 屏障记录的失败阶段名 → 计划中最后一个已记录阶段；无任何已记录项时边界视为计划起点之前（全部计划项为候选）。补写条目的 `reason` 按中止原因三档取：收到信号取 `signal:<SIG>`；否则屏障记录了失败阶段取 `upstream-failed:<phase>`；两者皆空取 `unexpected-exit:rc=<n>`。收尾 MUST 幂等且 MUST NOT 向 stdout 写非 JSON 内容。

#### Scenario: 只补写边界之后且未记录的计划项

- **WHEN** 收尾器在中止边界确定后补写 `not-run` 条目
- **THEN** 仅位于边界之后且尚未记录的计划项各获得一条 `not-run`，已记录的 phase 与边界之前（含边界本身）的 phase 不被补写也不被改写，每个 phase 名在 `phases[]` 中至多出现一次

#### Scenario: 信号在首个阶段开始前到达时 reason 取 signal

- **WHEN** 计划已建立但首个阶段尚未开始（无 in-flight、无屏障记录、无已记录项）时收到信号
- **THEN** 全部计划项各获得一条 `not-run`，其 `reason` 为 `signal:<SIG>`，MUST NOT 取 `unexpected-exit:rc=<n>`

#### Scenario: 尾部非零退出且全部已记录时不补写

- **WHEN** 计划内全部 phase 均已记录、收尾器被调用且进程以非零状态退出
- **THEN** 收尾器 MUST NOT 新增或改写任何条目，`phases[]` 与收尾前逐字相同

#### Scenario: 正常完成路径收尾为空操作

- **WHEN** 主流程走完所有计划内阶段并以成功状态输出报告
- **THEN** 收尾器不追加任何条目，stdout 恒为一份 JSON

### Requirement: 中止失败必须绑定 phase 条目

在 `--no-interrupt` 前置阶段失败、升级钩子失败、信号中断、阶段自身返回 129/130/143 与无 pending 的中止路径下，计划建立后阶段执行期间任何导致非零退出的失败 MUST 绑定到一个 phase 条目（该条目的 `result` 为 `failed` 或 `partial` 且 `error` 非空），MUST NOT 仅靠顶层失败计数触发收尾补写。首个阶段开始前收到信号（此时没有可绑定的 in-flight 条目）与非信号异常退出路径不适用本要求。收尾器 MUST NOT 因顶层失败计数改写或追加已记录的 phase 条目。

#### Scenario: 尾部非零退出必须有 phase 归属

- **WHEN** `--no-interrupt` 下主流程在所有阶段跑完后因顶层失败计数非零而以非零退出
- **THEN** 该失败 MUST 已绑定到一个 phase 条目（`result` 为 `failed` 或 `partial` 且 `error` 非空）；若计划内 phase 均已记录，收尾器不追加任何条目

#### Scenario: 信号中断时失败绑定到 in-flight 条目

- **WHEN** 计划建立后阶段执行期间收到信号导致非零退出
- **THEN** 该失败绑定到 in-flight 终态条目（`result=failed` 且 `error` 以 `interrupted:` 开头），其后计划内未执行 phase 记为 `not-run`

#### Scenario: 非信号异常退出路径不适用绑定要求

- **WHEN** 中止由非信号异常退出触发（无信号、无屏障记录的失败阶段）
- **THEN** 允许正在执行的阶段缺席，`phases[]` 可较计划少一项，本要求不对其生效；信号中断不属于本例

#### Scenario: 首个阶段开始前收到信号时不适用绑定要求

- **WHEN** 计划已建立但首个阶段尚未开始（无 in-flight、无屏障记录的失败阶段）时收到信号
- **THEN** 全部计划项记为 `not-run`（`reason=signal:<SIG>`），该情形下不存在可绑定的 `failed` 条目，本要求不对其生效

