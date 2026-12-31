---
name: rule-config
description: "配置 Claude Code 与 Codex 规则：创建 rules 规则文件、配置目录结构和项目级提交开关"
---

# Claude Code 与 Codex 规则配置

## 概述

配置 Claude Code 与 Codex 的规则：创建并维护 `.claude/rules/` 下 7 个框架受管规则文件（模板携带共享 frontmatter 分桶：`description`/`paths`/`agents`/`alwaysApply`，Claude 消费 `paths` 条件加载、omp 消费索引与 `rule://` 按需正文），内容 drift 时把用户差异抽取到 `.claude/rules/user-<name>.md` overlay，框架文件恢复为当前模板；`code-usage.md` 按最终项目类型从 `code-usage-coding.md` / `code-usage-noncoding.md` 单选来源并以固定名称落地。流程还会将 CLAUDE.md 与 AGENTS.md 的 L0 受管区块升级到当前 **v7**（受支持旧版 v0~v6，旧版规范源见 `references/rules/l0-history/`）、将 L1 协作规则升级到当前 **v4**（受支持旧版 v1～v3 的完整正文由 `references/rules/l1-history/` 识别），创建 `cadence/` 产物目录、迁移历史产物、按所属字段精确迁移退役条款后合并 `openspec/config.yaml`，并按需配置 CodeGraph 与 Playwright；**S11 omp 桥**维护 `.agents/rules/` 文件级软链集合与 `.omp/AGENTS.md` 受管活引用（语义见 references/merge-semantics.md §11.8）；入口项目配置仅维护产物自动提交开关，不检测或写入技术栈。入口中的 `## 强制规则` 不再以“缺失摘要行追加”为语义，而是执行**强制规则章节规范化**：创建、清理退役引用、按权威顺序重排并替换旧文案，同时保留无法识别的用户内容。所有需备份分支先将原文件复制归档到 `cadence/legacy/<14位时间戳[-N]>/<相对项目根路径>`，原位文件不动，再以 `atomic_write` 原子发布。

脚本报告始终提供不影响 `overall` 的顶层 `warnings` 数组；其实际 code 为 `USER_LINES_KEPT`、`DUPLICATE_H2`、`ORPHAN_RULE6`、`INVALID_TOGGLE`、`L0_DEDUP`、`s9-settings-unsafe`（settings.json 无法安全合并时保守跳过权限写入）、`s9-allow-conflict`（用户显式 allow 与受管 deny 冲突时保守跳过该 deny）、`OMP_BRIDGE_USER_FILE_KEPT`（`.agents/rules/` 内用户文件保留/同名归档替换）、`OMP_BRIDGE_MATERIALIZED`（symlink 不可用降级物化副本），详情见 `references/merge-semantics.md` §11.3 与 §11.8。入口首个 `## 项目配置` 章节还会确保唯一的“产物自动提交（design/plan/code）”开关：缺失时写入 `关闭`，合法用户值保留，非法值保留原文并报告 warning；既有技术栈等项目配置内容逐字保留，不由脚本检测或写入。Agent 读取时以 CLAUDE.md 为准、AGENTS.md 兜底；两者不一致按关闭处理并提示 `ENTRY_TOGGLE_MISMATCH`（这是读取层告警，不是脚本 `warnings` code）。

全部探测、非框架资产合并与受管文件写入由关联脚本 `scripts/rule-config.py` 以 dry-run / apply 两阶段完成；另有 `verify` 子命令执行只读自检，含 S7 对 OpenSpec 配置的迁移判定，支持 `--json` 并以退出码 0/1 表示通过或发现漂移，适合在变更后核验并以报告为准；需要整体撤销权限区块时使用 `--remove-permission-gate`，详情均指向报告输出。框架受管规则文件绝不执行章节合并，也不生成“项目补充”或“原项目补充”。Agent 只负责定位脚本、按本文件编排调用、解读报告；当前系统无活跃冲突类型，两模式全程不经用户决策（决策文件机制休眠兜底，见 references/merge-semantics.md §11.6）；不得由 Agent 自行读写目标项目的受管文件。合并与冲突处理的权威定义见 `references/merge-semantics.md`，本文件不重复其十张表。

## v3 合并语义（2026-11-25）

- 本节为现行合并语义（v3，2026-11-25 更新）；2026-10-28 的 v2 条款除与本节冲突外继续有效。
- `.claude/rules/*.md`：7 个框架文件始终等于当前模板；用户编辑差异抽取到 `.claude/rules/user-<name>.md` overlay，overlay 优先级高于同名框架文件。
- 入口 `## 强制规则`：按 H3 标题归属，受管条目用最新正文、条目内用户追加逐字保留；用户 H3 整块保留；不再用路径 marker 子串删除或重排用户行。
- 备份：任何改变既有文件字节的写入都进入 `cadence/legacy` 归档；`skip-backfill` 同样备份。
- 状态：`cadence/framework-state/` 本地保存基线（manifest + base + pending），不提交 VCS。
- 冲突：用户内容优先；被用户挡住的框架新版写入报告 `pending[]`；无基线时报告 `BASE_MISSING`。
- loss guard：入口写入前检查被删除行是否属于已知框架文本/受管区/退役清单；无法归属即失败关闭，不静默删除。
- L0 当前为 v7，支持 v0 至 v6。v1 至 v6 的完整规范区块按 `references/rules/l0-history/` 识别。独立的 v0 成对标记可按历史例外升级。路由内用户行移到区块外保留，报 `L0_USER_LINES_RELOCATED`。
- 运行本技能属于工具维护，无需为取得应用上下文探测 Manifest、加载知识库技能或读取业务资料。脚本只在已有知识库入口时比对标准区块，备份后迁移旧版。自定义正文保留并报 `KB_CUSTOM_KEPT`，项目详细规则文件不变。没有知识库入口时不新增。
- 仅可将唯一且与当前或历史规范源一致的内嵌 L0 移出知识库区块。嵌套 v0、修改过的嵌套路由或不明确的标记会使预检失败。根据文件名和行号修正后重新预演。`verify` 将旧标准入口和嵌套路由报告为漂移。
- 入口冲突：规范条目内的用户行放入固定“用户覆盖（优先级高于上方框架条目）”块，并写 `pending`/`UNIT_CONFLICT_USER_WINS`；重复规范 H3 整块保留并报 `USER_HEADING_NUMBER_COLLISION`。
- L1（2026-12-31）：当前 v4，受支持旧版 v1～v3（历史完整正文在 `references/rules/l1-history/`，含 v1 长文、简版与带 frontmatter 版、v2 两份正文及 v3 原文）；优先使用 manifest 基线，无基线时按实装版本及正文位置识别框架内容。连续升级时按旧 CLI 的可重放自动抽取批次清理已退役的门槛，无法溯源的内容保留，用户改写进入 overlay；`openspec-superpowers-workflow.md` 与其他 `.claude/rules` 文件一样走 overlay，不再直接覆盖。
- OpenSpec（2026-11-25）：可解析配置先按所属字段精确移除已退役的框架条款（context 按完整行，proposal/design/specs/tasks 按该字段的完整规则项），再执行既有去重追加合并；用户 context、额外规则、扩展字段、独立覆盖规则与产物自动提交开关按现行策略保留。
- dry-run：输出 `planned_actions`、`planned_backups`、`pending`，预演 S3 overlay 与 S4 入口写入。
- 开关：`开启/打开/启用/on` 视为开启，`关闭/关掉/禁用/off` 视为关闭；原值不改写，别名报告 `TOGGLE_ALIAS_KEPT`。
- 安全单元（`.gitignore` 保护项、permission deny）框架优先并强警告；`.gitignore` 的反向规则由 `mcp-configuration --allow-security-override` 显式保留。

以上语义覆盖本文件旧表中与之冲突的历史条款；旧表仅用于历史对账。完整设计见 `cadence/archive/designs/2026-10-28_方案设计_no-interrupt四步幂等升级_v1.0.md` 与 `cadence/designs/2026-11-25_方案设计_初始化项目工作流联合送审_v1.0.md`。

## 参数模式

支持以下调用方式：

```text
/rule-config
/rule-config no-interrupt
/rule-config --no-interrupt
```

- **等价规范化（强制）**：命令参数中的裸 token `no-interrupt` 与 `--no-interrupt` 完全等价，均进入 no-interrupt 模式；Agent 必须把裸 token `no-interrupt` 规范化为脚本的 `--no-interrupt` 标志后再调用脚本，不得把裸 token 原样透传给脚本。
- 未携带上述 token：进入普通模式。
- 两种模式互斥；no-interrupt 的权威合并与禁迁移规则不得应用于普通模式。

### 意图参数（两模式均可携带）

用户明确表达以下意图时，Agent 将其透传为脚本标志：

| 用户意图 | 脚本标志 | 语义 |
|----------|----------|------|
| 指定项目类型 | `--project-type coding\|non-coding` | 普通模式下仅能把检测为 non-coding 的项目提升为 coding；no-interrupt 模式完全忽略（以检测结果为准） |
| 忽略产物目录 | `--ignore-cadence` | 将 `cadence/` 追加到 `.gitignore`（默认不追加） |
| 启用 Playwright | `--enable-playwright` | 创建 `.claude/rules/playwright.md` 并补摘要（默认跳过） |
| 强制启用 CodeGraph | `--enable-codegraph` | 非 Coding 项目也执行 CodeGraph 安装与初始化（默认仅 Coding 项目） |
| 延后 CodeGraph 索引 | `--defer-codegraph-index` | 只配置 CodeGraph MCP（`.mcp.json` 与 `.codex/config.toml`），不执行 `codegraph install/init/status`，索引构建由调用方后续阶段完成（默认关闭） |

> **延后索引的透传纪律（强制）**：`--defer-codegraph-index` **只在上游调用上下文明确要求"本阶段仅配置 MCP、索引推迟到后续阶段"时才透传**；默认不启用。Agent 不得自行推断启用（例如不得以"仓库较大、担心初始化超时"为由擅自加上该标志）。未携带该标志时，脚本按既有矩阵执行 `codegraph install` → `codegraph init`（既有 `.codegraph/` 时仅 `codegraph status`）。

## 调用方式

**第一步——定位脚本**：脚本是本 rule-config skill 的关联脚本，即本 SKILL 所在目录的 `scripts/rule-config.py`，记为 `<RULE_CONFIG_PY>`（各客户端按其 skill 安装位置定位该目录，如 `<skill 安装根>/cadence-init/skills/rule-config/`）。模板与脚本同包（skill 自包含），由脚本自动解析其 skill 目录下的 `references/`，Agent 不做模板定位。脚本只读，不要 `cd` 进 skill 目录，也不要把脚本复制到别处执行。若脚本报"skill 安装不完整"，重新安装 skill 后重试，不得从其他项目或安装位置复制模板补齐。

**第二步——确定报告与决策路径**：报告 `<REPORT>` 是临时中间产物，必须位于项目根之外。用 `mktemp` 在 `/tmp` 生成原子唯一路径（如 `mktemp -t rule-config-report.XXXXXX.json`），记住字面值，后续每条命令直接写出。决策文件 `<DECISIONS_JSON>` 为休眠兜底机制：当前无活跃冲突类型、计划不要求决策文件，仅在恢复逐条提问流程时才需生成（同样必须位于项目根之外）。脚本拒绝项目根内的 `--report` / `--decisions` 路径（退出码 2）。

**第三步——调用脚本**：

```bash
# 阶段一：dry-run（零写入，只产出计划、冲突清单与备份需求）
python3 "<RULE_CONFIG_PY>" dry-run --project-root "<PROJECT_ROOT>" --report "<REPORT>" [--no-interrupt] [意图参数]

# 阶段二：apply（执行发布；当前无活跃冲突类型，不要求决策文件；--decisions 为休眠兜底参数）
python3 "<RULE_CONFIG_PY>" apply --project-root "<PROJECT_ROOT>" --report "<REPORT>" [--decisions "<DECISIONS_JSON>"] [--no-interrupt] [意图参数]
```

**PyYAML 缺失（退出码 77）**：脚本依赖 PyYAML，缺失时以退出码 77 退出并照常写出报告。此时改用 `uvx --with pyyaml python "<RULE_CONFIG_PY>" ...` 以相同参数重跑（报告路径可复用或重新 `mktemp`）。

**意图参数保留（强制）**：dry-run 与 apply 两次调用必须携带**完全一致**的意图参数（`--project-type` / `--ignore-cadence` / `--enable-playwright` / `--enable-codegraph` / `--defer-codegraph-index`）。PyYAML 缺失改用 `uvx --with pyyaml python "<RULE_CONFIG_PY>" ...` 重跑时同样保留原参数，不得在重跑时丢弃或新增任何意图标志。

## 两阶段流程

### 普通模式

1. **dry-run**：脚本只读探测目标项目，报告给出计划动作（含 drift 资产的 `replace`/归档需求），对项目零写入。
2. **读 plan**：Agent 读取报告中的计划，向用户汇报将以模板权威覆盖/处理的资产清单与归档位置。
3. **apply**：执行阶段二命令。当前系统无活跃冲突类型，计划不要求决策文件；`--decisions`/`validate_decisions`/`default_keep` 机制保留休眠兜底（未来引入需用户决策的冲突类型时恢复"逐条提问、每次一问、附带推荐默认项"流程，语义见 references/merge-semantics.md §11.3/§11.6）。

> 对无 `.mcp.json` 的全新 coding 项目，首轮 dry-run 的 S9 预览显示 skip，而首轮 apply 因同 run 内 S8 先写入 `.mcp.json` 实际会创建权限区块；自第二轮起 dry-run 预览与实际一致。S9 的 `context7_configured` 条件依赖先行的 `mcp-configuration` 已配置 context7 到 `.mcp.json`。

### no-interrupt 模式

单次 apply：直接执行 `apply --no-interrupt` 一次完成（可选先跑 dry-run 摸底）。脚本不读取也不要求决策文件，全部冲突按 `references/merge-semantics.md` 的权威规则内部决策并记入报告。此模式禁止 Agent 调用 `AskUserQuestion`、`request_user_input` 或等价提问工具，禁止等待用户输入。

**汇报冲突实际动作（强制）**：两模式汇报 drift 处理结果时，Agent MUST 依据报告 `steps[].actions[]` 条目的 `action`/`branch`（如 `overwritten`/`authoritative-overwrite`/`l1-authoritative-replace`/`rules-apply-removed`/`template-replace`）描述**实际执行动作**。冲突清单已不再承载 drift 条目。

## CodeGraph 索引延后（`--defer-codegraph-index`）

携带该标志时，脚本在 S8 只做一件事：**补齐双 MCP 配置**（`.mcp.json` 的 `mcpServers.codegraph` 与 `.codex/config.toml` 的 `[mcp_servers.codegraph]` 区块），其余一律不做。

- **不执行任何 codegraph 子命令**：`install` / `init` / `status` 都不运行，无论 `.codegraph/` 是否已存在。
- **不触碰索引产物**：不创建、不读取、不改写 `.codegraph/` 下的任何索引文件；报告里也不产生"索引就绪"结论。
- **报告标记**：apply 报告的 `s8_codegraph` 步骤动作出现 `branch = codegraph-index-deferred`（`action = deferred`）；dry-run 计划中同一步骤的 `assets` 出现 `action = deferred`，步骤 `reason` 含 `codegraph-index-deferred`。
- **降级与失败语义不变**：`.mcp.json` 畸形仍**原样保留**并把 `overall` 置为 `degraded`（`warnings` 含 `UNIT_UNPARSEABLE`）；配置补写前的备份失败或原子发布失败仍按 `PublishError` 终止（退出码 1），**不得**因处于延后模式而吞掉或降级。
- **非 Coding 项目**：未携带 `--enable-codegraph` 时 S8 整体跳过（该标志不改变项目类型前提）；非 Coding 项目若需要"只配置、不建索引"，须同时携带 `--enable-codegraph --defer-codegraph-index`。
- **Agent 纪律**：延后模式下 Agent **不得**自行执行 `codegraph init` / `codegraph index` / `codegraph sync`，**不得**用 `nohup` 或后台任务拉起索引后再等待其完成，**不得**声称索引已就绪、已可查询。汇报口径只说"CodeGraph MCP 配置已写入，索引构建已延后到后续阶段"。
- **只读自检**（可选）：需要确认配置落地时，用只读自检核对项目现状，它不构建索引、不写项目文件：

```bash
python3 "<RULE_CONFIG_PY>" verify --project-root "<PROJECT_ROOT>" --report "<REPORT>"
```

## 有界扫描说明

项目类型检测使用一次有界首命中扫描。以下命令**仅用于项目类型判定**，其剪枝目录清单与脚本 `PRUNE_DIRS` 常量逐项一致，不得增删：

```bash
find . \
  \( -type d \( -name .git -o -name .claude -o -name .claude-plugin -o -name .codex -o -name .pi -o -name .kimi-code -o -name .omp -o -name .codegraph -o -name cadence-init -o -name Cadence-skills \
    -o -name node_modules -o -name vendor -o -name venv -o -name .venv -o -name env -o -name .env \
    -o -name dist -o -name build -o -name coverage -o -name .next -o -name target -o -name __pycache__ \) -prune \) \
  -o \( -type f \( -name '*.java' -o -name '*.js' -o -name '*.ts' -o -name '*.py' -o -name '*.go' \
    -o -name '*.php' -o -name '*.rs' -o -name '*.rb' -o -name '*.swift' -o -name '*.kt' -o -name '*.c' \
    -o -name '*.cpp' -o -name '*.cs' \) -print -quit \)
```

扫描有输出，或存在 `package.json`、`pyproject.toml`、`Cargo.toml`、`go.mod`、`pom.xml`、`build.gradle` 等主工程配置 → **Coding 项目**；两者全无 → **非 Coding 项目**。项目类型按两模式唯⼀规则确定最终 `project_type`：no-interrupt 模式以检测结果为准（`--project-type` 完全忽略）；普通模式下 `--project-type coding` 仅能把检测为 non-coding 的项目提升为 coding（检测为 coding 时无论 CLI 取何值均为 coding）。

## 报告解读

报告为 JSON。`overall` 取值：`ok`（全部成功）/ `degraded`（可降级项失败但已兜底，如 CodeGraph install/init/status 失败）/ `fail`（失败关闭）。提取示例：

```bash
# 总体结果与项目类型
python3 -c "import json;d=json.load(open('<REPORT>'));print(d['overall'], d['project_type'])"
# 冲突清单（决策文件机制的休眠兜底字段；当前系统无活跃冲突类型，两模式不依赖此清单）
python3 -c "import json;d=json.load(open('<REPORT>'));print(json.dumps(d.get('conflicts',[]),ensure_ascii=False,indent=2))"
# 各步骤状态
python3 -c "import json;d=json.load(open('<REPORT>'));print([(s['name'],s['status']) for s in d['steps']])"
# 各资产实际动作明细（两模式汇报 drift 实际动作的权威依据）
python3 -c "import json;d=json.load(open('<REPORT>'));print([(a.get('path'),a.get('action'),a.get('branch')) for s in d['steps'] for a in s.get('actions',[])])"
# 规范化诊断（始终存在；不改变 overall）
python3 -c "import json;d=json.load(open('<REPORT>'));print(d['warnings'])"
# 失败详情与恢复建议
python3 -c "import json;d=json.load(open('<REPORT>'));print(d.get('failure'))"
# CodeGraph 索引延后标记（deferred = 只配置 MCP、索引未构建）
python3 -c "import json;d=json.load(open('<REPORT>'));print([(s['name'],a.get('action'),a.get('branch')) for s in d['steps'] for a in s.get('actions',[]) if a.get('branch')=='codegraph-index-deferred'])"
```

`codegraph-index-deferred` 只表示"双 MCP 配置已写入、索引构建已延后"，**不表示索引已就绪**；报告中没有该标记时，按 `s8_codegraph` 的实际动作分支判断脚本做了什么。

### stdout 收尾报告（机器可读）

脚本在 stdout **最后一行**输出单行 JSON 回执。读取 `action` 可区分预演、应用和自检，`overall` 表示该动作的业务结果，`exit_code` 是本次进程的整数退出码。`verify` 的逐行 `[ok]` / `[drift]` 位于回执之前。`--help` 只显示帮助，`verify --json` 的 stdout 是单份原生自检报告。

| 字段 | 含义 |
|------|------|
| `schema` | 固定为 `cadence.skill-receipt/v1` |
| `skill` | 固定为 `rule-config` |
| `action` | CLI 确认的 `dry-run`、`apply`、`verify`（含 `--verify`）或 `remove-permission-gate`。无法确定动作时为 `null` |
| `run_id` | 环境变量 `CADENCE_SKILL_RUN_ID` 的原值，空字符串原样保留，未设置为 `null` |
| `overall` | 总是该行最后一个键。`success` 对应退出码 0（含 `degraded`、`healthy`），`failed` 对应非零退出码（含 `fail`、`drift`、用法错误 2、缺 PyYAML 77） |
| `native` | 报告文件里的原生 `overall`：`ok` / `degraded` / `fail`（`verify` 为 `healthy` / `drift`）；未生成报告时为 `null` |
| `exit_code` | 进程退出码 |
| `report` | 本次 `--report` 路径。路径校验失败时仍回传该路径，失败原因见 `failure.reason` |
| `failure` | 失败信息（`file` / `reason` / `recovery`），成功时为 `null` |

先 `dry-run` 再 `apply` 可以得到两个 `success`，分别匹配各自的 `action`。对已配置项目再 `apply`，即使零文件变更，回执仍是 `apply / success / 0`。`degraded` 同样计为 `success`，降级详情见 `native` 和报告里的 `warnings`。

## 失败关闭

| 退出码 | 含义 | 恢复建议 |
|--------|------|----------|
| 0 | 成功（含 `degraded`，降级详情见报告） | 查看报告确认降级项，必要时按报告提示人工补齐 |
| 1 | 执行失败（决策缺失或不符、备份屏障失败、候选验证失败、发布失败等） | 读报告 `failure.file` / `failure.reason` / `failure.recovery`，修复后以相同参数重跑 |
| 2 | 用法错误（参数非法，或 `--report` / `--decisions` 路径位于项目根内） | 按本文件"调用方式"修正参数与路径后重跑 |
| 77 | 缺少 PyYAML 依赖 | 改用 `uvx --with pyyaml python "<RULE_CONFIG_PY>" ...` 重跑，或先安装 PyYAML |

有效报告路径上的执行失败会写出报告。若 `--report` 位于项目根内，脚本退出 2，stdout 回执保留已识别的 `action`、请求的路径和失败原因。已创建的恢复归档位于 `cadence/legacy/<14位时间戳[-N]>/<相对项目根路径>`。请按失败报告恢复，避免由 Agent 手工写入受管文件。延后索引模式（`--defer-codegraph-index`）的备份或发布失败为退出码 1 的 `fail`，畸形 `.mcp.json` 为退出码 0 的 `degraded`。

## 下一步

成功报告的 `hints.next` 固定为 `project-rules-examples`：rule-config 完成后，将配置结果交接给 `project-rules-examples` skill 创建个性化规则示例。

## 合并语义

合并与冲突处理的权威定义（NC/OS/L1/L0/RF/SM/OP/CS/CG/HM 十张表共 64 行，含 RF-05 框架权威全覆盖、SM-01~05 章节规范化与 L0 v2 迁移）见 `references/merge-semantics.md`；条款到测试的逐条对账见 `tests/skill-clause-map.md`。需要了解具体分支语义时按需加载上述文件，不要在本文件中重复维护。
