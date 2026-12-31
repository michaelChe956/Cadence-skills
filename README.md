# Cadence

## 项目简介

Cadence 是面向 Claude Code、pi、Codex、Kimi Code 和 omp（oh-my-pi）五端的 Agent Skills 协作系统。它把需求澄清、设计、计划、实现、测试、评审和调试等工作组织为可复用的 Skills，并为 Java 与 Vue/React 存量项目提供 Schema 4.0 KnowledgeBase 能力。

当前仓库内的 `cadence-init` 插件版本为 `0.0.4`。Cadence 的安装、更新和卸载由仓库根目录的 `install.sh` 负责；Skills 以 Git 仓库为源，通过三层 skill 级软链供不同 Agent 消费，不依赖插件市场注册。

## 如何工作

Cadence Skills 会根据任务意图自动触发，也可以用裸 Skill 名手动调用。典型工作流如下：

1. 使用 `/pre-check` 检查基础工具和环境。
2. 使用 `/mcp-configuration` 配置项目 MCP（必须在 `rule-config` 之前——后者的权限区块依赖 `.mcp.json` 已就位）。
3. 使用 `/rule-config` 配置项目规则、`cadence/` 产物目录和 OpenSpec 协作入口；按需使用 `/project-rules-examples` 补齐个性化规则模板。
4. 为存量项目填写 Schema 4.0 输入后，使用 `/knowledge-base-bootstrap` 初始化 KnowledgeBase。
5. 在需求、设计、计划、编码、测试、评审或调试前，使用 `/knowledge-base-context` 获取最小任务上下文。
6. 项目事实发生变化时，准备完整变更包并使用 `/knowledge-base-update` 增量更新知识库。

KnowledgeBase Skills 只在目标项目授权范围内读取证据；它们不会替代业务代码、数据库迁移、部署或发布流程。


## Eval CI 与历史评测（`eval/`）

PR、主分支推送和手动运行 Eval CI 时，只执行单元测试、模拟冒烟和离线回放。五端 Docker 夜测已停用，无需自托管 runner。

以下为 2026-09-08/09 的历史基线，不代表当前 CI 结果。

| 探针 | claude | codex | pi | kimi | omp |
|---|---|---|---|---|---|
| P1 检索优先级 | 2/2 · 141s | 2/2 · 116s | 2/2 · 78s | 2/2 · 141s | 1/1 · 62s |
| P3 时序合规 | 2/2 · 137s | 2/2 · 89s | 2/2 · 85s | 2/2 · 260s | 1/1 · 91s |
| P5 产物目录 | 2/2 · 282s | 2/2 · 238s | 2/2 · 162s | 2/2 · 190s | 1/1 · 128s |

五端 32/32 全 PASS（omp 为 change `support-omp-client` 首轮：8/8,基线首轮建立）,安装产物一致（2026-10-29 实测：skills=29 / superpowers=15 / rules=7，claude/kimi/codex/pi 四端一致）。透视脚本：`python3 eval/docker/report_matrix.py`（考场端级故障时输出降级注记）。

规则加载 R 组（change `rules-progressive-load-probes` 首轮,2026-09-10）：R1 索引可见/R2 正文按需 五端各 1/1 全绿;(R3 agent 过滤验收已按 2026-09-10 用户裁决撤销——`agents:` 为 omp 原生能力,用户在项目规则自行添加,框架与 eval 不涉);stage1 四条确定性断言(rules.frontmatter/omp.symlinks/omp.agents-md/agents-md.budget)五端全绿;claude 常载 hook 审计 PASS(仅常驻桶+目录页+入口)。评分消费探针断言 spec,无「无断言分支即 PASS」假绿路径。

## KnowledgeBase 评测（`evals/kb/`）

`eval/` 验证「Agent 能否按 Skills 干活」，`evals/kb/` 验证「KnowledgeBase 本身是否值得建」——两层评测分工独立。

### 技术层：建库流程与产物断言

- 入口 `python3 evals/kb/run.py --agent <端> --variant full`；容器内由 `runner/kb_runner.py` 依序跑六个建库阶段，再执行探针 P1–P9。
- 结构断言在 `assertions/`（`named.py` / `tier0.py` / `negative.py`，含正例、反例与 `selftest.py` 自检）。
- 失败容器默认保留，`--resume` 可续跑；`--restore-kb <KB 快照目录>` 用已有知识库跳过建库阶段（入库快照见 `evals/kb/fixtures/kb-archive/`，溯源与重生成条件见其 `PROVENANCE.md`）。

### 价值层：同端配对实验（`kb` vs `nokb`）

唯一变量是**环境**而不是话术——两臂提问逐字相同：

| 臂 | 工作目录差异 |
| --- | --- |
| `--arm kb` | 含 `cadence/knowledge-base/` 与根 `AGENTS.md`（KB 导航区块） |
| `--arm nokb` | 无 `cadence/`、无 `AGENTS.md` |

其余条件全部一致：同一 agent 与 model、同一源码快照与 git 历史、同一案例题面、同一超时；每个案例都从干净快照重建并开新会话。

- 案例集：`cases.py`，5 场景 7 案例 25 检查项；判据为声明式 `require_all` / `require_any` / `require_groups` / `forbid`，输出 `pass`/`fail`/`unknown` 与理由。
- 报告：`python3 evals/kb/value_report.py --batch <批次> --compare B1,B2`；判据在渲染时用最新版本**重新判定**，因此修正判据可回溯历史批次，无需重跑实验。
- 规模：`--fixture {standard,large}`，`large` 由 `fixtures/gen_large.py` 生成（12 个噪声服务、同名类、同义业务词），生成时会校验**不污染案例答案**。

```bash
# 1) 无 KB 臂
python3 evals/kb/run.py --agent pi --variant full --fixture large --no-build \
  --arm nokb --batch B4 --cases S1-A,S1-B,S2-A,S3-A,S4-A,S5-A,S5-B --timeout-min 15

# 2) 有 KB 臂（必须同批次号，且顺序执行——容器名固定，不能并发）
python3 evals/kb/run.py --agent pi --variant full --fixture large --no-build \
  --arm kb --batch B4 --restore-kb evals/kb/fixtures/kb-archive/standard-codex-full-20260920 \
  --cases S1-A,S1-B,S2-A,S3-A,S4-A,S5-A,S5-B --timeout-min 15

# 3) 生成价值报告
python3 evals/kb/value_report.py --batch B4 --compare B1,B2
```

已建立基线（pi / glm-5.3，standard 与 172 文件 large 两档）：机械判据两档均 25/25 **持平**，KB 的可测收益是**证据密度**（引用文件与行号定位显著更多），代价是约 2× 耗时——即当前设计下强 agent 用 grep 足以覆盖答案，KB 价值需在更弱 agent 或更大规模上验证。

完整协议、验收标准与复测前建议加固项见 [`evals/kb/VALUE-TEST-PLAN.md`](evals/kb/VALUE-TEST-PLAN.md)；各批次价值报告入库于 `evals/kb/reports/`，运行产物落在 `evals/kb/results/`（不入库）。

## 安装前提

- 完整支持 Linux；macOS 需先安装 `bash>=4` 与 GNU coreutils（如执行 `brew install bash coreutils`），否则安装会失败；Windows 仅支持 WSL 或 Git Bash，不支持 Windows 原生环境。
- 需要 `bash`、`git`、`curl` 和可用的网络连接。
- 安装脚本只使用固定的三个 Git 镜像并按顺序轮换：`ghfast.top`、`gh-proxy.com`、`mirror.ghproxy.com`；全部失败时直接报错，不直连 GitHub，也没有离线分支。
- `~/.agents/Cadence-skills` 是 Cadence 的用户安装仓库。若该路径已有 Git 仓库，安装会更新它；若是非 Git 目录，脚本不会自动删除，须由用户先处理。
- 安装脚本只管理它创建并能精确识别的 Cadence skill 软链，不触碰用户普通文件或非受管软链。

## 安装 Cadence skills

### 快速安装

在网络可用的环境中，下载脚本后执行：

```bash
curl -fsSL 'https://ghfast.top/https://raw.githubusercontent.com/michaelChe956/Cadence-skills/main/install.sh' -o /tmp/cadence-install.sh
bash /tmp/cadence-install.sh
rm -f /tmp/cadence-install.sh
```

如果仓库已经位于目标路径，也可以直接运行：

```bash
bash ~/.agents/Cadence-skills/install.sh --help
bash ~/.agents/Cadence-skills/install.sh
```

安装过程会将仓库克隆或更新到 `~/.agents/Cadence-skills`，扫描 `cadence-init/skills/*/SKILL.md`，然后建立三层 skill 级软链：共享层 `~/.agents/skills/`，Claude Code 层 `~/.claude/skills/`，以及 Codex 用户技能层 `~/.codex/skills/`。重复运行会更新 Git 工作树并重新同步链接。

Codex 用户技能层为扁平目录 `~/.codex/skills/<skill>`，与 Codex 自带系统技能目录 `~/.codex/skills/.system/` 并列、互不覆盖；旧版本安装留下的 `~/.codex/skills/skills/` 会在下次运行安装脚本时自动迁移。

从旧版本首次升级到扁平布局需要运行两次安装脚本：第一次把仓库更新到新版本（内存中执行的仍是旧脚本），第二次由新脚本完成旧嵌套层迁移；也可以先手动更新 `~/.agents/Cadence-skills` 再运行一次。此后每次更新只需一次——安装脚本检测到自身被更新时会自动用新版本重跑一遍。

skill-creator 存在两个版本：Codex 内置系统版位于 `~/.codex/skills/.system/skill-creator`（随 Codex 版本升级）；仓库版位于 `~/.agents/skills/skill-creator`，并投影到 `~/.codex/skills/skill-creator`。两者会在 Codex 清单里同时出现且名称不同（系统版为 `skill-creator`，仓库版带仓库命名空间前缀），不互相遮蔽；仓库版用于本仓库及 marketplace 的 Claude Code 风格 skill authoring。

#### 安全安装流程（必须先预览）

安装前先生成动作计划：

首次安装也可以直接使用下载到 `/tmp` 的脚本预览：

```bash
bash /tmp/cadence-install.sh --dry-run
```

如果仓库已经安装，则使用仓库内脚本预览：

```bash
bash ~/.agents/Cadence-skills/install.sh --dry-run
```

`--dry-run` 只计算并打印将要 clone/update、创建、替换、清理、保留或告警跳过的动作，不联网、不落盘，也不会创建目录、写文件、替换或删除链接。请人工核对动作计划，重点确认三层路径均指向 Cadence 源、第三方链和普通目录/文件均为保留或告警跳过，确认无误后再执行真实安装：

```bash
bash ~/.agents/Cadence-skills/install.sh
```

人工核对不能替代真实安装；真实安装必须在核对通过后单独执行。更新、迁移和卸载同样沿用上述安全边界，`--dry-run` 不是旧 marketplace 预览。

### 验证安装

检查三个消费目录及一个实际 Skill：

```bash
ls ~/.claude/skills/
ls ~/.agents/skills/
ls ~/.codex/skills/
test -f ~/.claude/skills/pre-check/SKILL.md
```

也可以查看脚本帮助，确认当前支持的接口：

```bash
bash ~/.agents/Cadence-skills/install.sh --help
```

五端 Agent 的消费路径如下。Claude Code 消费个人层，Codex 可见共享层并提供兼容投影，pi、Kimi Code 和 omp 都直接消费共享层 `~/.agents/skills/`。

| Agent | 消费路径 | 验证命令 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `ls ~/.claude/skills/` |
| pi | `~/.agents/skills/` | `ls ~/.agents/skills/` |
| Codex | `~/.agents/skills/`；用户技能层 `~/.codex/skills/` | `ls ~/.agents/skills/`、`ls ~/.codex/skills/` |
| Kimi Code | `~/.agents/skills/` | `ls ~/.agents/skills/` |
| omp（oh-my-pi） | `~/.agents/skills/` | `ls ~/.agents/skills/` |

安装脚本只为上表列出的三个目录创建软链：omp 与 pi 同类，按 agentskills.io 标准扫描共享层 `~/.agents/skills/`，因此不需要也不会创建 `.omp/skills` 软链；`~/.pi/agent/skills` 属于 Superpowers 或 pi 自身的目录，同样不是本安装脚本创建的 Cadence 层。

### 更新

更新 Cadence skills 只需重新运行仓库中的安装脚本：

```bash
bash ~/.agents/Cadence-skills/install.sh
```

脚本会对已有 Git 仓库执行远端更新，使用跟踪分支、`fetch --all` 和快进更新，并在必要时轮换三个镜像；之后重新同步受管链接。若远端历史无法快进，脚本会报错并给出恢复建议，不会强制覆盖本地提交。

### 卸载

默认卸载仅移除安装脚本创建且仍指向 Cadence 源路径的受管 skill 软链，保留 `~/.agents/Cadence-skills` 仓库：

```bash
bash ~/.agents/Cadence-skills/install.sh --uninstall
```

如需同时删除安装仓库，必须显式使用：

```bash
bash ~/.agents/Cadence-skills/install.sh --uninstall --delete-repo
```

卸载不会删除用户普通文件、非受管软链或其他 Agent 的普通 Skills。仓库删除仅限用户明确指定的 `~/.agents/Cadence-skills` 目标目录。

### 从旧安装迁移

建议先完成一次新安装，再清理旧机制留下的残留。`install.sh` 只检测并提示，不自动改动以下位置：

- 旧目录：`~/.claude/plugins/marketplaces/cadence-skills-local`
- 旧登记文件：`~/.claude/plugins/known_marketplaces.json` 中的 `cadence-skills-local` 键

确认不再需要旧目录后，可手动删除：

```bash
rm -rf -- ~/.claude/plugins/marketplaces/cadence-skills-local
```

处理 JSON 文件前请先备份，并使用 `jq` 或其他 JSON 工具人工复核后删除 `cadence-skills-local` 键。不要把旧路径当作当前安装目录，也不要让迁移清理代替新脚本安装。

## 项目初始化（cadence-init）

`cadence-init` 是仓库中包含 15 个 Skills 的插件目录。安装后，在目标项目根目录按需执行以下流程；这些调用均使用实际 Skill 名，不使用插件命名空间。

### 初始化步骤

1. `/pre-check`：检查并补齐 npx、uvx、ast-grep、codegraph、OpenSpec 及相关工具。
2. `/mcp-configuration`：生成或合并项目 `.mcp.json`，并交接其他客户端配置。
3. `/rule-config`：配置 `.claude/rules/`、入口文件、`cadence/` 和 OpenSpec。
4. `/project-rules-examples`：按需创建 `cadence/project-rules/` 模板（需求文档、设计文档、代码开发规范、测试规范四类）。
5. `/knowledge-base-user-input`：目标项目尚未准备 Schema 4.0 输入时，依据项目自身证据生成 9 个输入文件草稿，并逐项确认。
6. `/knowledge-base-bootstrap`：在已填写 Schema 4.0 输入后初始化存量项目知识库。

`/pre-check` 的运行时工具安装、Superpowers 目录及其同步边界，和 Cadence 的 Git 仓库与三层 skill 链接是两套独立机制，不要混称。

### 强制无交互模式（no-interrupt）

以下 Skills 支持 `no-interrupt` 或等价的 `--no-interrupt` 参数：

```text
/pre-check no-interrupt
/rule-config no-interrupt
/mcp-configuration no-interrupt
/project-rules-examples no-interrupt
```

需要 Playwright 时应明确提出启用要求。

### 大陆镜像与工具升级（pre-check）

`/pre-check` 内置两套下载源：`default` 通用源与 `cn` 大陆镜像（淘宝 npm 镜像 `registry.npmmirror.com`、清华 pypi 镜像、GitHub 加速代理 clone Superpowers），可按网络环境切换。

直接用自然语言告诉 Agent 即可，不需要记命令参数：

```text
/pre-check 用大陆镜像
/pre-check 并升级这些工具
/pre-check 用大陆镜像跑并升级工具
```

Agent 会把它们映射为脚本的 `--mirror cn` 与 `--upgrade` 参数。镜像只在本次调用内生效，不写入 `~/.npmrc`、uv 或 git 全局配置。

`--upgrade` 只升级已就绪且落后的工具，范围是 `ast-grep`、`codegraph`、OpenSpec（npm 系）与 `uv` 本体；`npx`/Node.js、`pi-mcp-adapter` 与 `uvx` 临时包不升级。版本口径：用哪个源就以哪个源的 latest 为准。`check` 模式仅探测不安装，不支持 `--upgrade`。

### 规则配置与产物提交开关（rule-config）

`/rule-config` 由关联脚本 `scripts/rule-config.py` 以 dry-run / apply 两阶段完成，另有 `verify` 子命令执行只读七项自检（L0 版本、规则哈希、权限投影、内联漂移、软链解析、omp 桥和 OpenSpec 配置，`--json` 输出可被 CI 断言消费）；需要整体撤销权限区块时使用 `--remove-permission-gate`。

问“这个开关开了吗？”或“怎么改？”时，助手按需查代码、配置或知识库，直接回答，不需要启动工作流。明确要求“帮我改”或“先查再改”时，按原流程处理。

更新 skill 后的生效路径：本仓只发布 skill 与模板，目标项目不会自动跟随更新。更新完成后需在**目标项目**内执行 `/rule-config`——先 `dry-run` 预演（零写入，只产出计划、冲突清单与备份需求），确认计划后 `apply` 发布，再用 `verify` 只读核验落地结果；两个阶段携带同一组意图参数。当前 L0 内核为 v7（可从 v0~v6 确定性升级），协作规则为 v4（可从 v1～v3 升级），旧版 OpenSpec 条款按所属字段精确迁移后合并。

需要 OpenSpec 的任务先把完整 Design 写到 `cadence/designs/`，独立双审通过后默认等用户确认。随后联合编写 `openspec/changes/<change-id>/` 中的 change 和 `cadence/plans/` 下的 Plan。当前 change 严格校验通过、工作包与 Plan 双向可查后，两份产物一次联合双审。通过后按原委托实施或交付文档。Cadence 定义审查契约；客户端提供执行方式；缺少两份审查时暂停待审。

入口文件规范化：`CLAUDE.md` / `AGENTS.md` 中的 `## 强制规则` 章节按 H3 标题归属重建受管条目，条目内用户追加与用户自定义 H3 逐字保留；不再按路径 marker 子串删除用户行。L0 旧版内核确定性升级，重跑幂等零变更。

规则文件与可重跑语义：`.claude/rules/` 下 7 个框架规则文件始终保持为当前模板；用户直接修改框架文件时，`rule-config` 把差异抽取到 `.claude/rules/user-<name>.md` overlay，再由入口声明其优先级。任何实际写入先归档到 `cadence/legacy/`，第二次重跑零写入。基线状态保存在本地 `cadence/framework-state/`，不提交 VCS。

产物自动提交开关：初始化后入口文件 `## 项目配置` 章节会出现一行 `- **产物自动提交（design/plan/code）**：关闭`。默认关闭时，Agent 写完设计文档、实施计划或实现类产物后不会自动 `git commit`，只汇报产物路径；把该行的值改为 `开启` 即启用自动提交（`打开`、`启用`、`on` 视为等价别名，但建议使用精确值 `开启`；其余值按关闭处理）。读取以 CLAUDE.md 为准、AGENTS.md 为兜底，双入口不一致按关闭处理。修改后无需重跑初始化。

### 重复初始化（no-interrupt 重跑）

四步都可重复执行：`pre-check`、`mcp-configuration`、`rule-config`、`project-rules-examples` 均支持 `--no-interrupt`，在项目已完成初始化并被人工修改后再次运行，用于升级框架内容而不覆盖人工修改。

免确认只是**项目任务策略**，不是本仓或脚本的默认：`--no-interrupt` 指脚本全程不向用户提问（冲突按权威规则内部决策并写入报告），任务级“这次不用确认”指只免除本任务剩余的人工确认。两者都不改变双审门禁——完整 Design 独立双审与 change+Plan 同版联合双审仍各执行一次；用户显式要求 Plan 写完先看时，联合双审后仍等一次答复。

重跑时的确定性承诺：

- **框架内容升级**：`.claude/rules/` 框架规则文件、入口受管条目、L0 内核升级到当前版本。
- **用户内容零丢失**：入口规范条目内的人工内容被放入「用户覆盖」块（声明优先级高于框架条目）；`.claude/rules` 的用户差异抽取到 `user-<name>.md` overlay；`cadence/project-rules/` 含用户内容的文件不被通用模板章节追加。
- **写前归档**：任何改变既有文件字节的写入都先归档到 `cadence/legacy/<14位时间戳>/<相对路径>`。
- **幂等**：同版本第二次重跑零写入、零备份。
- **冲突可见**：被人工内容挡住的框架新版写入 `cadence/framework-state/pending/latest.json`；基线与 overlay 抽取记录保存在本地 `cadence/framework-state/`（不进版本库）。

`project-rules-examples` 与 `mcp-configuration` 均为确定性脚本，不做模型语义合并：`mcp-config.py` 按包名/启动器语义去重 `args`（同名包保留人工固定版本）；`apply.py` 以人工文件的章节顺序为骨架，模板新增章节追加到末尾。

已知限制（重跑前请知悉）：

- 若人工**删除过** `.claude/rules` 中的某一行，该行可能被「旧模板子集」判定为旧版内容而恢复，且不给 warning。
- 无历史基线的存量项目首次升级会报 `BASE_MISSING`，差异按保守模式处理。
- `dry-run` 只预演规则文件 overlay 与入口写入，不预演 `codegraph` 等外部步骤。

初始化完成后由使用者自行比对文件确认；需要回退时，从 `cadence/legacy/<时间戳>/` 取写前副本。

## 15 个 Skills

### KnowledgeBase skills

以下 8 个 Skills 面向 Schema 4.0 KnowledgeBase：

| Skill | 职责 |
| --- | --- |
| `knowledge-base-api` | 分析对外能力、工程内对内能力及 API/集成调用链 |
| `knowledge-base-base-info` | 建立工程、服务、数据模型、配置和开发方式基础信息 |
| `knowledge-base-bootstrap` | 校验输入并初始化 Schema 4.0 KnowledgeBase |
| `knowledge-base-context` | 按任务画像提供最小 KnowledgeBase 上下文 |
| `knowledge-base-overview` | 生成知识库入口、导航、术语和项目使用规则 |
| `knowledge-base-pages` | 分析 Vue/React 页面、路由、权限、状态和 API 关系 |
| `knowledge-base-update` | 依据完整变更包增量更新已有 KnowledgeBase |
| `knowledge-base-user-input` | 依据目标项目证据生成 9 个 Schema 4.0 输入文件草稿并交用户确认 |

常用调用：`/knowledge-base-user-input`、`/knowledge-base-bootstrap`、`/knowledge-base-context`、`/knowledge-base-update`。

### 项目初始化与规则 skills

| Skill | 职责 |
| --- | --- |
| `mcp-configuration` | 配置项目 `.mcp.json` 及客户端交接 |
| `pre-check` | 检查开发环境、工具和初始化前置条件 |
| `project-rules-examples` | 创建项目个性化规则模板 |
| `rule-config` | 配置项目规则、目录和 OpenSpec 协作入口 |

常用调用：`/pre-check`、`/rule-config`。

### Skill 创建与兼容 skills

| Skill | 职责 |
| --- | --- |
| `legacy-bootstrap` | 使用兼容流程为 legacy 项目建立 Cadence 项目认知 |
| `skill-creator` | 创建、校验、打包和优化 Skill |

常用调用：`/skill-creator`。`legacy-bootstrap` 默认不自动触发，需按实际需要使用。

插件元数据版本以 `cadence-init/.claude-plugin/plugin.json` 的 `0.0.4` 为准；Skill 数量以仓库中的 15 个 `SKILL.md` 为准。

## Commands 库

Cadence 当前不提供独立 Command 文件。所有能力均由 Skills 提供，直接使用裸名调用，例如 `/pre-check`、`/rule-config` 和 `/skill-creator`。

详细说明见 [Commands 使用指南](readmes/commands/README.md) 和 [Skills 使用指南](readmes/skills/README.md)。

## MCP 配置

仓库根目录 `.mcp.json` 的静态 `mcpServers` 清单包含以下 8 个 server：

1. `time`
2. `context7`
3. `sequential-thinking`
4. `zai-mcp-server`
5. `web-search-prime`
6. `web-reader`
7. `zread`
8. `MiniMax`

这是静态配置事实，不表示安装脚本会额外注册 server。`/mcp-configuration` 负责目标项目的 MCP 配置与客户端交接；真实 API Key 应由用户在本地按安全要求替换，不要提交密钥。

`/mcp-configuration` 的实际能力（定义文件 `cadence-init/skills/mcp-configuration/SKILL.md`）：

- 创建或保守合并项目根 `.mcp.json`，写入智普/MiniMax API Key 占位配置；
- 同步 stdio 与 HTTP（streamable_http）server 到 `.codex/config.toml`（要求 codex-cli >= 0.44，旧版本会忽略 HTTP 块）；
- pi 经 pi-mcp-adapter 直接读取 `.mcp.json`（含 HTTP server），Kimi Code 原生复用 `.mcp.json`，都不维护第二份配置；
- 仅 Coding 项目按 stdio 兜底补齐 CodeGraph MCP，非 Coding 项目跳过；
- 默认补齐 `.gitignore`：`.worktrees/`、`.mcp.json`、`.codex/config.toml` 与 `cadence/cache/mcp-availability/`（精确一行，已存在不重复追加）。

Cadence 产物使用 `cadence/designs/` 和 `cadence/plans/`。`docs/superpowers/specs/`、`docs/superpowers/plans/` 仅作为历史或对照路径，不是当前 Cadence 产物目录。

## 最佳实践

- 安装后先运行验证命令，再启动 Agent 客户端。
- 让 `/pre-check`、`/rule-config` 按顺序完成项目基础配置。
- 先填写并校验 Schema 4.0 输入，再运行 `/knowledge-base-bootstrap`；输入尚未准备时可先用 `/knowledge-base-user-input` 生成草稿并逐项确认。
- 已完成知识库的任务优先使用 `/knowledge-base-context`；事实变化使用 `/knowledge-base-update`，不要用重新初始化替代增量更新。
- 更新 Cadence 时重新运行 `install.sh`，不要手工复制 Skill 目录。
- 卸载前核对链接目标；默认卸载保留仓库，删除仓库必须显式传递 `--delete-repo`。
- 不把密码、Token、AccessKey 或完整连接串写入项目文档、变更包或 MCP 配置提交。

## 技术亮点

- **三层 skill 级软链**：共享层以 Git 仓库为源，Claude Code 和 Codex 用户技能层分别投影，重复安装可幂等重同步。
- **镜像轮换与快进更新**：固定镜像顺序、无直连兜底，更新拒绝强制覆盖本地历史。
- **用户文件保护**：仅识别精确的受管链接；冲突、非 Git 目录和旧残留均提示用户处理。
- **Schema 4.0 KnowledgeBase**：同时保留代码、数据模型、配置快照和变更包证据，按任务画像渐进检索。
- **五端 Agent 消费**：Claude Code、pi、Codex、Kimi Code、omp 共享同一套仓库源和 Skill 名称。
- **可审计的 KB 价值评测**：同端配对实验把「有无知识库」做成唯一变量，判据声明式、答案原文留档、报告可回溯重判，结论不靠关键词命中冒充业务价值。

## Skill Creator

仓库提供 `skill-creator` Skill，用于创建、校验、打包和优化可复用 Skill。直接调用：

```text
/skill-creator
```

使用时请说明 Skill 的名称、用途、触发场景、输入输出和目标目录。详细指南见 [skill-creator Skill 文档](readmes/skills/skill-creator.md)；定义文件见 `cadence-init/skills/skill-creator/SKILL.md`。

## 贡献

1. Fork 本仓库并创建功能分支。
2. 使用 `/skill-creator` 创建或维护 Skill，确保目录名、front matter 的 `name` 和 `SKILL.md` 一致。
3. 更新用户文档时同步检查 15 个 Skill 名称、五端 Agent 路径和安装脚本契约。
4. 运行 ShellCheck、安装/更新/卸载验证和文档定向断言后提交 Pull Request。
5. 改动 KnowledgeBase 能力时，同步更新 `evals/kb/cases.py` 案例集与 `VALUE-TEST-PLAN.md` 基线，并按配对实验复测。

## 许可证

MIT License，详见 [LICENSE](LICENSE)。

## 支持

- 问题反馈：https://github.com/michaelChe956/Cadence-skills/issues
- 项目主页：https://github.com/michaelChe956/Cadence-skills
- 文档入口：[Skills 使用指南](readmes/skills/README.md)
