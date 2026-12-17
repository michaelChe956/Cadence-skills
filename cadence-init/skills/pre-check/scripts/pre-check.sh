#!/usr/bin/env bash
# Cadence pre-check 主脚本：基础工具探测/安装/复验与 OpenSpec 四端投影补齐。
# 职责边界：处理 npx/uvx/ast-grep/codegraph/openspec/pi-mcp-adapter，以及 OpenSpec 客户端投影。
# 不处理 Superpowers 软链、Superpowers Git、Playwright、API Key（由后续 phase/SKILL.md 处理）。
# 用法:
#   pre-check.sh run   [--mirror <name>] [--no-interrupt] [--upgrade]
#   pre-check.sh check [--mirror <name>] [--no-interrupt]
# 输出: stdout = 单份 JSON 报告；stderr = 彩色人类摘要。
# 兼容: mac bash 3.2 + BSD 工具 / Linux GNU 工具（POSIX 子集，无关联数组）。

set -u
# 不用 set -e：需逐项捕获失败并汇总进 JSON，而非中途退出。

# 脚本所在目录（用于定位 mirrors/）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIRRORS_DIR="$SCRIPT_DIR/mirrors"

# 默认值
MODE=""
MIRROR="default"
NO_INTERRUPT=0
UPGRADE=0

# JSON 步骤累积（每项一行紧凑 JSON，由报告汇总）。
STEPS_JSON=""
# 报告级警告累积（内容级关注项，不影响 overall/退出码）。
WARNINGS_JSON=""
# 报告级归档清单累积（凡写入项目既有文件前的归档都在此可见）。
BACKUPS_JSON=""
# 五阶段报告累积（使用字符串，不使用 Bash 4 关联数组）。
PHASES_JSON=""
FAILED_COUNT=0

# 中止收尾状态：EXIT trap 与收尾器在中止路径上读取，
# 必须在 EXIT trap 定义之前完成初始化（否则 set -u 会让中止时 stdout 无 JSON）。
ABORT_SIGNAL=""      # 中断信号名（SIGINT/SIGTERM/...）；空串表示非信号中止
ABORT_PHASE=""       # 触发中止的上游阶段名；空串表示无上游屏障
PHASE_PLAN=""        # 计划阶段顺序（空格分隔）；收尾器据此补写未执行阶段
PHASE_PLAN_READY=0   # 计划是否已建立（1=已建立）
PHASE_INFLIGHT=""    # 正在执行、尚未收尾的阶段名
PHASE_INFLIGHT_FN="" # in-flight 阶段的函数名（终态条目 action 的兜底）
ABORT_FINALIZED=0    # 收尾器幂等守卫（1=已收尾）

# 颜色（stderr 摘要）
if [ -t 2 ]; then
  C_RED='\033[0;31m'; C_GRN='\033[0;32m'; C_YEL='\033[1;33m'; C_BLU='\033[0;34m'; C_NC='\033[0m'
else
  C_RED=''; C_GRN=''; C_YEL=''; C_BLU=''; C_NC=''
fi

log()  { printf '%b\n' "$*" >&2; }
err()  { printf '%b\n' "${C_RED}$*${C_NC}" >&2; }

usage() {
  cat >&2 <<'USAGE'
用法:
  pre-check.sh run   [--mirror <name>] [--no-interrupt] [--upgrade]
  pre-check.sh check [--mirror <name>] [--no-interrupt]
  pre-check.sh --help
说明:
  run            探测并对缺失工具执行安装与复验
  check          仅探测就绪状态，不安装
  --mirror name  加载 scripts/mirrors/<name>.sh（默认 default）
  --no-interrupt 任一基础工具失败即非零退出（失败关闭）
  --upgrade      查询当前源 latest 并升级落后工具（npm 系 + pi-mcp-adapter + uv 本体）
USAGE
}

# 加载镜像配置；未知 mirror 报错并非零退出
load_mirror() {
  _name="$1"
  # 安全：仅允许安全字符集（小写字母/数字/连字符/下划线），拒绝路径分隔符与 ../ 逃逸
  case "$_name" in
    *[!a-z0-9_-]*|"")
      err "❌ 非法 mirror 名称: ${_name}（仅允许 a-z、0-9、-、_）"
      exit 2 ;;
  esac
  _file="$MIRRORS_DIR/$_name.sh"
  if [ ! -f "$_file" ]; then
    err "❌ 未知 mirror: ${_name}（未找到 ${_file}）"
    exit 2
  fi
  # 目录边界校验：解析后的真实路径必须仍在 MIRRORS_DIR 内
  _resolved="$(cd "$(dirname "$_file")" 2>/dev/null && pwd -P)/$(basename "$_file")"
  _mirrors_resolved="$(cd "$MIRRORS_DIR" 2>/dev/null && pwd -P)"
  case "$_resolved" in
    "$_mirrors_resolved"/*) : ;;
    *)
      err "❌ mirror 路径越界: ${_resolved}（不在 $MIRRORS_DIR 内）"
      exit 2 ;;
  esac
  # shellcheck disable=SC1090
  . "$_file"
  : "${CADENCE_NPM_REGISTRY:?mirror 缺少 CADENCE_NPM_REGISTRY}"
  : "${CADENCE_PY_INDEX:?mirror 缺少 CADENCE_PY_INDEX}"
  : "${CADENCE_SUPERPOWERS_GIT:?mirror 缺少 CADENCE_SUPERPOWERS_GIT}"
}

# 命令级源注入助手
npm_registry_args() { printf '%s' "--registry=$CADENCE_NPM_REGISTRY"; }
# 同时输出 pip 与 uv 均识别的索引变量：脚本实际用 pip 装/查/升级 uv，pip 只认
# PIP_INDEX_URL；保留 UV_INDEX_URL 以备 uv/uvx 命令直接使用（如 uv pip / uvx 临时包）。
# 调用方形如 env $(uv_index_env) pip ...（刻意不加引号），依赖单词拆分拆成两个 KEY=VAL。
uv_index_env()      { printf '%s' "PIP_INDEX_URL=$CADENCE_PY_INDEX UV_INDEX_URL=$CADENCE_PY_INDEX"; }

# >>> precheck-test-region: json-escape
# 纯 Bash 转义，在探测 Python 等工具前也能写 JSON。C locale 仅匹配控制字节。
json_escape() {
  local LC_ALL=C s="$1" c escape
  s="${s//\\/\\\\}"      # 反斜杠（须最先处理）
  s="${s//\"/\\\"}"      # 双引号
  s="${s//$'\n'/\\n}"      # 真实换行符 -> 两字符 \n
  s="${s//$'\t'/\\t}"      # 真实 Tab 符 -> 两字符 \t
  s="${s//$'\r'/\\r}"      # 真实回车符 -> 两字符 \r
  while [[ $s =~ [[:cntrl:]] ]]; do
    c=${BASH_REMATCH[0]}
    printf -v escape '\\u%04x' "'$c"
    s=${s//"$c"/"$escape"}
  done
  printf '%s' "$s"
}
# <<< precheck-test-region: json-escape

# >>> precheck-test-region: finalize-abort
# 中止收尾：把计划内未执行的阶段显式补写为 not-run 条目（带 reason）。
# 只操作 PHASES_JSON，不向 stdout 写任何内容；由 EXIT trap 在回执输出之前调用。

# 判断某阶段是否已写入 PHASES_JSON（按条目前缀 {"phase":"<name>", 解析）。
phase_recorded() {
  case "$PHASES_JSON" in
    *"{\"phase\":\"$1\","*) return 0 ;;
  esac
  return 1
}

# 追加一条 not-run 条目：字段契约固定，不带任何阶段专属字段。
append_not_run_phase() {
  _nr_phase="$(json_escape "$1")"
  _nr_reason="$(json_escape "$2")"
  _nr_item="{\"phase\":\"$_nr_phase\",\"result\":\"not-run\",\"action\":\"not-run\",\"duration_ms\":0,\"created\":0,\"updated\":0,\"skipped\":0,\"conflicts\":0,\"error\":null,\"reason\":\"$_nr_reason\"}"
  if [ -z "$PHASES_JSON" ]; then
    PHASES_JSON="$_nr_item"
  else
    PHASES_JSON="$PHASES_JSON,$_nr_item"
  fi
}

# 追加一条信号中断终态条目：九字段，不带 reason，不带阶段专属字段。
append_interrupted_phase() {
  _ip_phase="$(json_escape "$1")"
  _ip_action="$(json_escape "$2")"
  _ip_signal="$(json_escape "$8")"
  _ip_item="{\"phase\":\"$_ip_phase\",\"result\":\"failed\",\"action\":\"$_ip_action\",\"duration_ms\":$3,\"created\":$4,\"updated\":$5,\"skipped\":$6,\"conflicts\":$7,\"error\":\"interrupted:$_ip_signal\"}"
  if [ -z "$PHASES_JSON" ]; then
    PHASES_JSON="$_ip_item"
  else
    PHASES_JSON="$PHASES_JSON,$_ip_item"
  fi
}

# 收尾器：幂等（ABORT_FINALIZED 守卫）；信号中断时先关闭 in-flight 阶段；
# 边界三档 + 原因三档；只补写「边界之后且尚未记录」的计划项。
finalize_abort() {
  # 进入收尾后，重复取消也不能截断或追加第二份 JSON。
  trap '' HUP INT TERM
  _fa_status="$1"
  [ "$ABORT_FINALIZED" = "1" ] && return 0
  ABORT_FINALIZED=1
  [ "$PHASE_PLAN_READY" = "1" ] || return 0
  # 信号中断：in-flight 阶段跑过但尚无条目，先关闭为九字段终态条目。
  # 不带阶段专属字段（尚未产出）、不带 reason；计数为截至中止的累计值，可能不完整，提示只走 stderr。
  if [ -n "$ABORT_SIGNAL" ] && [ -n "$PHASE_INFLIGHT" ] \
    && ! phase_recorded "$PHASE_INFLIGHT"; then
    _fa_elapsed=$(((($(date +%s) - PHASE_CURRENT_STARTED_S)) * 1000))
    append_interrupted_phase "$PHASE_INFLIGHT" "${PHASE_CURRENT_ACTION:-$PHASE_INFLIGHT_FN}" \
      "$_fa_elapsed" "$PHASE_CURRENT_CREATED" "$PHASE_CURRENT_UPDATED" \
      "$PHASE_CURRENT_SKIPPED" "$PHASE_CURRENT_CONFLICTS" "$ABORT_SIGNAL"
    printf '⚠️  pre-check 被 %s 中断：阶段 %s 可能存在部分写入\n' "$ABORT_SIGNAL" "$PHASE_INFLIGHT" >&2
  fi
  # 边界三档：in-flight > 上游失败阶段 > 计划中最后一个已记录阶段；都为空则视为计划起点之前。
  if [ -n "$PHASE_INFLIGHT" ]; then
    _fa_boundary="$PHASE_INFLIGHT"
  elif [ -n "$ABORT_PHASE" ]; then
    _fa_boundary="$ABORT_PHASE"
  else
    _fa_boundary=""
    for _fa_planned in $PHASE_PLAN; do
      if phase_recorded "$_fa_planned"; then
        _fa_boundary="$_fa_planned"
      fi
    done
  fi
  # 原因三档：信号 > 上游失败 > 非预期退出（rc 取 EXIT trap 捕获的退出码）。
  if [ -n "$ABORT_SIGNAL" ]; then
    _fa_reason="signal:$ABORT_SIGNAL"
  elif [ -n "$ABORT_PHASE" ]; then
    _fa_reason="upstream-failed:$ABORT_PHASE"
  else
    _fa_reason="unexpected-exit:rc=$_fa_status"
  fi
  # 候选：边界之后且尚未记录的计划项（边界项本身永不补写）。
  _fa_past=0
  if [ -z "$_fa_boundary" ]; then
    _fa_past=1
  fi
  for _fa_planned in $PHASE_PLAN; do
    if [ "$_fa_past" -eq 0 ]; then
      if [ "$_fa_planned" = "$_fa_boundary" ]; then
        _fa_past=1
      fi
      continue
    fi
    phase_recorded "$_fa_planned" && continue
    append_not_run_phase "$_fa_planned" "$_fa_reason"
  done
  return 0
}
# <<< precheck-test-region: finalize-abort

# 普通模式的部分失败仍以 0 退出，业务结果由已记录的失败数决定。
emit_report() {
  # 进入收尾后，重复取消也不能截断或追加第二份 JSON。
  trap '' HUP INT TERM
  local exit_code="$1" overall=success action=null run_id=null
  local _ts _git_candidates _git_first _candidate _mirror
  if [ "$exit_code" -ne 0 ]; then
    overall=failed
  elif [ "$FAILED_COUNT" -gt 0 ]; then
    overall=partial
  fi
  if [ -n "$MODE" ]; then action="\"$MODE\""; fi
  if [ "${CADENCE_SKILL_RUN_ID+x}" ]; then
    run_id="\"$(json_escape "$CADENCE_SKILL_RUN_ID")\""
  fi
  _ts="$(date -u +"%Y-%m-%dT%H:%M:%S.000Z")"
  # CADENCE_SUPERPOWERS_GIT 使用空格分隔候选；逐项转义后输出 JSON 数组。
  _git_candidates="["
  _git_first=1
  for _candidate in ${CADENCE_SUPERPOWERS_GIT:-}; do
    _candidate="$(json_escape "$_candidate")"
    if [ "$_git_first" -eq 1 ]; then
      _git_first=0
    else
      _git_candidates="$_git_candidates,"
    fi
    _git_candidates="$_git_candidates\"$_candidate\""
  done
  _git_candidates="$_git_candidates]"
  _mirror="$(json_escape "$MIRROR")"
  printf '{\n'
  printf '  "mirror": "%s",\n' "$_mirror"
  printf '  "mode": "%s",\n' "$MODE"
  printf '  "no_interrupt": %s,\n' "$NO_INTERRUPT"
  printf '  "upgrade": %s,\n' "$UPGRADE"
  printf '  "finished_at": "%s",\n' "$_ts"
  printf '  "schema": "cadence.skill-receipt/v1",\n'
  printf '  "skill": "pre-check",\n'
  printf '  "action": %s,\n' "$action"
  printf '  "exit_code": %s,\n' "$exit_code"
  printf '  "run_id": %s,\n' "$run_id"
  printf '  "overall": "%s",\n' "$overall"
  printf '  "steps": [%s],\n' "$STEPS_JSON"
  printf '  "phases": [%s],\n' "$PHASES_JSON"
  printf '  "warnings": [%s],\n' "$WARNINGS_JSON"
  printf '  "backups": [%s],\n' "$BACKUPS_JSON"
  printf '  "next_actions": ["superpowers-sync","openspec-clients","playwright-optional","apikey-placeholder"],\n'
  printf '  "hints": {"superpowers_git_candidates": %s}\n' "$_git_candidates"
  printf '}\n'
}

# 被信号终止时，Bash 的 EXIT 钩子可能看到上一条命令的状态。成功回执只从主流程末尾输出。
# 顺序硬要求：先捕获 report_status，再忽略信号；颠倒会把 $? 清零，导致失败时 stdout 无 JSON。
trap 'report_status=$?; trap "" HUP INT TERM; finalize_abort "$report_status"; [ "$report_status" -eq 0 ] || emit_report "$report_status"' EXIT
# 信号 trap 先写中止原因再退出：收尾器只在 ABORT_SIGNAL 非空时判为信号中断。
trap 'ABORT_SIGNAL=SIGHUP; exit 129' HUP
trap 'ABORT_SIGNAL=SIGINT; exit 130' INT
trap 'ABORT_SIGNAL=SIGTERM; exit 143' TERM

# 解析参数
while [ $# -gt 0 ]; do
  case "$1" in
    run|check)
      if [ -n "$MODE" ]; then
        err "❌ 子命令重复：$1"
        usage
        [ "$MODE" = "$1" ] || MODE=""
        exit 2
      fi
      MODE="$1"; shift ;;
    --mirror)
      [ $# -ge 2 ] || { err "❌ --mirror 缺少参数"; exit 2; }
      MIRROR="$2"; shift 2 ;;
    --mirror=*)
      MIRROR="${1#--mirror=}"; shift ;;
    --no-interrupt)
      NO_INTERRUPT=1; shift ;;
    --upgrade)
      UPGRADE=1; shift ;;
    --help|-h)
      usage; exit 0 ;;
    *)
      err "❌ 未知参数: $1"; usage; exit 2 ;;
  esac
done

if [ -z "$MODE" ]; then
  err "❌ 缺少子命令 run 或 check"
  usage
  exit 2
fi

# check 模式不支持 --upgrade（无安装动作，升级无意义）
if [ "$MODE" = "check" ] && [ "$UPGRADE" = "1" ]; then
  err "❌ check 模式不支持 --upgrade"
  exit 2
fi

# 读取镜像配置后，阶段与既有工具均消费同一组源设置。
load_mirror "$MIRROR"

# 项目根固定为调用 cwd 的物理路径；所有阶段动作消费此根目录。
PROJECT_ROOT="$(pwd -P)"

# 四层软链目标目录。Codex 用户技能层采用官方约定的扁平布局 ~/.codex/skills/<name>
# （与 Codex 自带的 ~/.codex/skills/.system/<name> 同构）；旧嵌套层 ~/.codex/skills/skills
# 仅作为迁移来源被读取，不再新建条目。
AGENTS_SKILLS_LAYER="$HOME/.agents/skills"
CODEX_SKILLS_LAYER="$HOME/.codex/skills"
CLAUDE_SKILLS_LAYER="$HOME/.claude/skills"
PI_SKILLS_LAYER="$HOME/.pi/agent/skills"
CODEX_LEGACY_SKILLS_LAYER="$HOME/.codex/skills/skills"

PHASE_CURRENT_STARTED_S=0
PHASE_CURRENT_CREATED=0
PHASE_CURRENT_UPDATED=0
PHASE_CURRENT_SKIPPED=0
PHASE_CURRENT_CONFLICTS=0
PHASE_CURRENT_RESULT=""
PHASE_CURRENT_ERROR=""
PHASE_CURRENT_SOURCE_ENTRIES=0
PHASE_CURRENT_LAYERS_JSON=""

# >>> precheck-test-region: phase-run
# 当前阶段开始计时（Bash 3.2/macOS 以秒为粒度，统一序列化为毫秒整数）。
now_s() { date +%s; }

phase_begin() {
  PHASE_CURRENT_STARTED_S="$(now_s)"
  # 阶段自身必须复位上一阶段的动作标记，否则中断条目会复用上一阶段的 action。
  PHASE_CURRENT_ACTION=""
  PHASE_CURRENT_CREATED=0
  PHASE_CURRENT_UPDATED=0
  PHASE_CURRENT_SKIPPED=0
  PHASE_CURRENT_CONFLICTS=0
  PHASE_CURRENT_RESULT=""
  PHASE_CURRENT_ERROR=""
  PHASE_CURRENT_SOURCE_ENTRIES=0
  PHASE_CURRENT_LAYERS_JSON=""
  PHASE_CURRENT_FAILURE_RECORDED=0
}

phase_finish() {
  _error_value="${9:-}"
  if [ -n "$_error_value" ]; then
    _error="\"$(json_escape "$_error_value")\""
  else
    _error=null
  fi
  _item="{\"phase\":\"$(json_escape "$1")\",\"result\":\"$(json_escape "$2")\",\"action\":\"$(json_escape "$3")\",\"duration_ms\":$4,\"created\":$5,\"updated\":$6,\"skipped\":$7,\"conflicts\":$8,\"error\":$_error"
  # Git phase 额外报告来源、分支和 revision；软链 phase 报告动态源条目及逐层状态。
  if [ "$1" = "superpowers-git" ]; then
    _item="${_item},\"origin\":\"$(json_escape "${GIT_ORIGIN:-}")\",\"branch\":\"$(json_escape "${GIT_BRANCH:-}")\",\"before_revision\":\"$(json_escape "${GIT_BEFORE_REVISION:-}")\",\"after_revision\":\"$(json_escape "${GIT_AFTER_REVISION:-}")\""
  elif [ "$1" = "superpowers-links" ]; then
    _item="${_item},\"source_entries\":${PHASE_CURRENT_SOURCE_ENTRIES:-0},\"layers\":[${PHASE_CURRENT_LAYERS_JSON:-}]"
  fi
  _item="${_item}}"
  if [ -z "$PHASES_JSON" ]; then
    _committed="$_item"
  else
    _committed="$PHASES_JSON,$_item"
  fi
  # 单条命令同时落盘并撤下 in-flight：bash 只在命令之间处理信号，因此不存在
  # 「条目已追加但 in-flight 未清」或「in-flight 已清但条目未追加」的命令边界——
  # 落盘前收到信号一律是 interrupted 终态，落盘后阶段终态已提交。不得拆成多条命令。
  PHASES_JSON="$_committed" PHASE_INFLIGHT="" PHASE_INFLIGHT_FN=""
}

run_phase() {
  _phase="$1"
  _function="$2"
  phase_begin
  # 阶段执行期间标记 in-flight：信号落在阶段内部时，收尾器据此确定边界，
  # 并以阶段函数名作为终态条目 action 的兜底。
  # 先记函数名、再发布 in-flight：「PHASE_INFLIGHT 非空」即保证 action 兜底已就位；
  # 反过来会在两条赋值之间留下「已发布但函数名为空」的信号窗口，终态条目 action 为空。
  PHASE_INFLIGHT_FN="$_function"
  PHASE_INFLIGHT="$_phase"
  _failed_before="$FAILED_COUNT"
  "$_function"
  _rc=$?
  _elapsed=$(((($(now_s) - PHASE_CURRENT_STARTED_S)) * 1000))
  if [ "$PHASE_CURRENT_CREATED" -eq 0 ] && [ "$PHASE_CURRENT_UPDATED" -eq 0 ] && [ "$PHASE_CURRENT_CONFLICTS" -eq 0 ]; then
    _default_result=skipped
  else
    _default_result=success
  fi
  if [ "$_rc" -eq 0 ]; then
    _result="${PHASE_CURRENT_RESULT:-$_default_result}"
  else
    _result=failed
    [ -n "${PHASE_CURRENT_ERROR:-}" ] || PHASE_CURRENT_ERROR="phase-failed:$_phase:rc=$_rc"
  fi
  if [ "$_rc" -ne 0 ] && [ "$FAILED_COUNT" -gt "$_failed_before" ]; then
    PHASE_CURRENT_FAILURE_RECORDED=1
  fi
  # 失败计数由失败 phase 的 handler 负责记录，避免普通模式重复计数。
  phase_finish "$_phase" "$_result" "${PHASE_CURRENT_ACTION:-$_function}" "$_elapsed" "$PHASE_CURRENT_CREATED" "$PHASE_CURRENT_UPDATED" "$PHASE_CURRENT_SKIPPED" "$PHASE_CURRENT_CONFLICTS" "${PHASE_CURRENT_ERROR:-}"
  return "$_rc"
}
# <<< precheck-test-region: phase-run

# Task 1 将六个既有工具调用封装为基础工具 phase；返回值聚合但不短路。
do_base_tools() {
  _base_failed_before="$FAILED_COUNT"
  _rc=0
  do_npx || _rc=1
  do_uvx || _rc=1
  do_ast_grep || _rc=1
  do_codegraph || _rc=1
  do_openspec || _rc=1
  do_pi_mcp_adapter || _rc=1
  [ "$FAILED_COUNT" -gt "$_base_failed_before" ] && _rc=1
  return "$_rc"
}

# Task 2：OpenSpec 四端投影检测、增量初始化与数量复核。
count_dirs_named() {
  _base="$1"; _prefix="$2"; _count=0
  if [ -d "$_base" ]; then
    for _entry in "$_base/${_prefix}"*; do
      [ -d "$_entry" ] || continue
      _count=$((_count + 1))
    done
  fi
  printf '%s' "$_count"
}

count_files_named() {
  _base="$1"; _prefix="$2"; _suffix="$3"; _count=0
  if [ -d "$_base" ]; then
    for _entry in "$_base/${_prefix}"*"${_suffix}"; do
      [ -f "$_entry" ] || continue
      _count=$((_count + 1))
    done
  fi
  printf '%s' "$_count"
}

# --- OpenSpec 2 shared 投影 ---
# 2.0 起各工具共用 `.agents/skills`，`.agents/skills/.openspec-target` 记录本次投影
# 覆盖的客户端：每行 trim 后首 token 是工具 ID（上游可追加 own-files 等附加列）。
# 判定语义（审查裁决）：
#   - marker 列出当前客户端 → 该客户端只认 shared 六核心 skill，不完整绝不回退旧布局；
#   - marker 未列出当前客户端（含空 marker、旧版单 codex marker）→ 允许完整的旧
#     6 skills（pi 另需 6 prompts）布局，不完整仍失败；
#   - 断链 symlink / marker 不可读视为投影无效：按 shared 校验且不回退。
openspec_shared_marker_present() {
  [ -e "$PROJECT_ROOT/.agents/skills/.openspec-target" ] \
    || [ -L "$PROJECT_ROOT/.agents/skills/.openspec-target" ]
}

openspec_shared_marker_readable() {
  [ -f "$PROJECT_ROOT/.agents/skills/.openspec-target" ] \
    && [ -r "$PROJECT_ROOT/.agents/skills/.openspec-target" ]
}

# marker 逐行 trim 后取首 token 与客户端 ID 精确比较。
openspec_shared_marker_lists() {
  _osml_client="$1"
  while IFS= read -r _osml_line || [ -n "$_osml_line" ]; do
    _osml_line="${_osml_line#"${_osml_line%%[![:space:]]*}"}"
    case "$_osml_line" in
      ''|'#'*) continue ;;
    esac
    _osml_token="${_osml_line%%[[:space:]]*}"
    [ "$_osml_token" = "$_osml_client" ] && return 0
  done < "$PROJECT_ROOT/.agents/skills/.openspec-target"
  return 1
}

# shared 六核心：SKILL.md 必须可读且非空；允许额外 skill，不锁定目录总数。
openspec_shared_core_ready() {
  openspec_shared_marker_present || return 1
  openspec_shared_marker_readable || return 1
  for _osc_name in apply-change archive-change explore propose sync-specs update-change; do
    _osc_skill="$PROJECT_ROOT/.agents/skills/openspec-$_osc_name/SKILL.md"
    [ -f "$_osc_skill" ] && [ -r "$_osc_skill" ] && [ -s "$_osc_skill" ] || return 1
  done
  return 0
}

# pi/kimi 布局判定：marker 列出的客户端只认 shared；未列出时才接受完整旧布局。
client_openspec_layout_ready() {
  case "$1" in
    pi|kimi)
      if openspec_shared_marker_present; then
        openspec_shared_marker_readable || return 1
        if openspec_shared_marker_lists "$1"; then
          openspec_shared_core_ready
          return $?
        fi
      fi
      if [ "$1" = "pi" ]; then
        [ "$(count_dirs_named "$PROJECT_ROOT/.pi/skills" openspec-)" -eq 6 ] \
          && [ "$(count_files_named "$PROJECT_ROOT/.pi/prompts" opsx- .md)" -eq 6 ]
      else
        [ "$(count_dirs_named "$PROJECT_ROOT/.kimi-code/skills" openspec-)" -eq 6 ]
      fi ;;
    *)
      return 2 ;;
  esac
}

client_openspec_ready() {
  case "$1" in
    claude)
      [ -d "$PROJECT_ROOT/.claude/commands/opsx" ] || [ "$(count_dirs_named "$PROJECT_ROOT/.claude/skills" openspec-)" -gt 0 ] ;;
    codex)
      [ "$(count_dirs_named "$PROJECT_ROOT/.agents/skills" openspec-)" -gt 0 ] ;;
    pi|kimi)
      client_openspec_layout_ready "$1" ;;
    *)
      return 2 ;;
  esac
}

detect_openspec_clients() {
  OPENSPEC_MISSING=""
  OPENSPEC_SKIPPED=0
  for _client in claude codex pi kimi; do
    if client_openspec_ready "$_client"; then
      OPENSPEC_SKIPPED=$((OPENSPEC_SKIPPED + 1))
    elif [ -z "$OPENSPEC_MISSING" ]; then
      OPENSPEC_MISSING="$_client"
    else
      OPENSPEC_MISSING="$OPENSPEC_MISSING,$_client"
    fi
  done
}

verify_openspec_clients() {
  client_openspec_ready claude && client_openspec_ready codex && client_openspec_ready pi && client_openspec_ready kimi
}

# --- OpenSpec 投影用户修改保护 ---
# `openspec init/update` 会重写客户端投影（.claude/commands/opsx、.agents|.pi|.kimi-code
# 的 openspec-* skill 等）。用户在投影上的手改会被静默覆盖。保护流程：
#   1. 执行前枚举投影文件、取只读哈希快照，并把每个既有文件的前像暂存到临时目录
#      （前像暂存可覆盖“外部命令删除文件”的情况）；
#   2. 执行后重新枚举并快照；
#   3. 对“执行前存在、执行后被改写或删除”的文件，把前像归档到
#      `cadence/legacy/<14位时间戳>/<相对路径>`，并报告
#      EXTERNAL_PROJECTION_USER_EDIT_OVERWRITTEN。
# 幂等命令（update 写回相同内容）不改哈希，因此不归档、不告警。
# 说明（裁决）：pre-check 自身从不生成投影内容，“本次 pre-check 生成的预期内容”
# 无法离线推导；这里以“执行后内容是否等于执行前内容”判定是否被外部命令改写，
# 即改写前的既有内容视为非本次生成（用户手改或旧 CLI 版本产物）。同时不写任何
# 基线清单，避免给幂等路径引入额外项目写入（既有 zero-write 契约依赖此性质）。
# guard 自身任何失败只记录 PROJECTION_GUARD_FAILED 警告，绝不阻断 pre-check。
PROJECTION_GUARD_ACTIVE=0
PROJECTION_GUARD_DIR=""
PROJECTION_GUARD_PRE=""
PROJECTION_GUARD_POST=""
PROJECTION_GUARD_STAGE=""
PROJECTION_GUARD_TAB="$(printf '\t')"

# 单文件哈希：sha256 优先，mac/BSD 回退 shasum，再退 md5sum/cksum。
projection_hash_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" 2>/dev/null | cut -d' ' -f1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" 2>/dev/null | cut -d' ' -f1
  elif command -v md5sum >/dev/null 2>&1; then
    md5sum "$1" 2>/dev/null | cut -d' ' -f1
  else
    cksum "$1" 2>/dev/null | cut -d' ' -f1
  fi
}

# 枚举投影文件，输出相对 PROJECT_ROOT 的路径（每行一个，排序去重）。
# 只读：仅 find/printf，不触碰文件内容。
projection_collect_files() {
  _pc_out="$1"
  : > "$_pc_out" || return 1
  if [ -d "$PROJECT_ROOT/.claude/commands/opsx" ]; then
    ( cd "$PROJECT_ROOT" && find .claude/commands/opsx -type f -print ) >> "$_pc_out" || return 1
  fi
  for _pc_base in .claude/skills .agents/skills .codex/skills .pi/skills .kimi-code/skills; do
    [ -d "$PROJECT_ROOT/$_pc_base" ] || continue
    for _pc_dir in "$PROJECT_ROOT/$_pc_base"/openspec-*; do
      [ -d "$_pc_dir" ] || continue
      _pc_rel="${_pc_dir#"$PROJECT_ROOT"/}"
      ( cd "$PROJECT_ROOT" && find "$_pc_rel" -type f -print ) >> "$_pc_out" || return 1
    done
  done
  if [ -d "$PROJECT_ROOT/.pi/prompts" ]; then
    for _pc_file in "$PROJECT_ROOT/.pi/prompts"/opsx-*.md; do
      [ -f "$_pc_file" ] || continue
      printf '%s\n' "${_pc_file#"$PROJECT_ROOT"/}" >> "$_pc_out" || return 1
    done
  fi
  LC_ALL=C sort -u "$_pc_out" > "$_pc_out.sorted" || return 1
  mv "$_pc_out.sorted" "$_pc_out" || return 1
  return 0
}

# 生成 `<hash>\t<相对路径>` 快照（确定性：文件清单已排序）。
projection_write_snapshot() {
  _pws_list="$1"; _pws_out="$2"
  : > "$_pws_out" || return 1
  while IFS= read -r _pws_rel; do
    [ -n "$_pws_rel" ] || continue
    _pws_hash="$(projection_hash_file "$PROJECT_ROOT/$_pws_rel")"
    [ -n "$_pws_hash" ] || return 1
    printf '%s\t%s\n' "$_pws_hash" "$_pws_rel" >> "$_pws_out" || return 1
  done < "$_pws_list"
  return 0
}

# 执行外部命令前的快照 + 前像暂存；失败只告警并放弃本次保护。
projection_guard_begin() {
  PROJECTION_GUARD_ACTIVE=0
  _pg_dir="$(mktemp -d "${TMPDIR:-/tmp}/cadence-projection-guard.XXXXXX" 2>/dev/null)"
  if [ -z "$_pg_dir" ] || [ ! -d "$_pg_dir" ]; then
    add_warning "PROJECTION_GUARD_FAILED" "投影保护临时目录创建失败，本次未保护投影" "" ""
    return 0
  fi
  PROJECTION_GUARD_DIR="$_pg_dir"
  _pg_list="$PROJECTION_GUARD_DIR/files.pre"
  PROJECTION_GUARD_PRE="$PROJECTION_GUARD_DIR/snapshot.pre"
  PROJECTION_GUARD_STAGE="$PROJECTION_GUARD_DIR/stage"
  if ! projection_collect_files "$_pg_list" \
    || ! projection_write_snapshot "$_pg_list" "$PROJECTION_GUARD_PRE" \
    || ! mkdir -p "$PROJECTION_GUARD_STAGE"; then
    add_warning "PROJECTION_GUARD_FAILED" "投影执行前快照失败，本次未保护投影" "" ""
    rm -rf "$PROJECTION_GUARD_DIR"
    PROJECTION_GUARD_DIR=""
    return 0
  fi
  while IFS= read -r _pg_rel; do
    [ -n "$_pg_rel" ] || continue
    if ! mkdir -p "$PROJECTION_GUARD_STAGE/$(dirname "$_pg_rel")" 2>/dev/null \
      || ! cp -p "$PROJECT_ROOT/$_pg_rel" "$PROJECTION_GUARD_STAGE/$_pg_rel" 2>/dev/null; then
      add_warning "PROJECTION_GUARD_FAILED" "投影前像暂存失败，本次未保护投影" "$_pg_rel" ""
      rm -rf "$PROJECTION_GUARD_DIR"
      PROJECTION_GUARD_DIR=""
      return 0
    fi
  done < "$_pg_list"
  PROJECTION_GUARD_ACTIVE=1
  return 0
}

# 执行外部命令后的比较与归档；失败只告警，返回值恒为 0（不阻断主流程）。
projection_guard_finish() {
  [ "$PROJECTION_GUARD_ACTIVE" -eq 1 ] || return 0
  PROJECTION_GUARD_ACTIVE=0
  _pg_post_list="$PROJECTION_GUARD_DIR/files.post"
  PROJECTION_GUARD_POST="$PROJECTION_GUARD_DIR/snapshot.post"
  if ! projection_collect_files "$_pg_post_list" \
    || ! projection_write_snapshot "$_pg_post_list" "$PROJECTION_GUARD_POST"; then
    add_warning "PROJECTION_GUARD_FAILED" "投影执行后快照失败，无法判定是否被覆盖" "" ""
    rm -rf "$PROJECTION_GUARD_DIR"
    PROJECTION_GUARD_DIR=""
    return 0
  fi
  _pg_ts="$(date +%Y%m%d%H%M%S)"
  # 与 rule-config 归档约定一致：同秒已有归档目录时追加 -2/-3，避免覆盖。
  _pg_ts_base="$_pg_ts"
  _pg_ts_seq=2
  while [ -d "$PROJECT_ROOT/cadence/legacy/$_pg_ts" ]; do
    _pg_ts="$_pg_ts_base-$_pg_ts_seq"
    _pg_ts_seq=$((_pg_ts_seq + 1))
  done
  _pg_gitignore_done=0
  while IFS="$PROJECTION_GUARD_TAB" read -r _pg_hash _pg_rel; do
    [ -n "$_pg_rel" ] || continue
    _pg_after="$(awk -F'\t' -v r="$_pg_rel" '$2==r { print $1; exit }' "$PROJECTION_GUARD_POST" 2>/dev/null)"
    # 内容未变（含幂等命令写回相同内容）或文件仍为同一内容 → 无覆盖，无需归档。
    [ "$_pg_after" = "$_pg_hash" ] && continue
    _pg_stage_file="$PROJECTION_GUARD_STAGE/$_pg_rel"
    if [ ! -f "$_pg_stage_file" ]; then
      add_warning "PROJECTION_GUARD_FAILED" "投影前像缺失，无法归档被覆盖内容" "$_pg_rel" ""
      continue
    fi
    _pg_archive_rel="cadence/legacy/$_pg_ts/$_pg_rel"
    if mkdir -p "$PROJECT_ROOT/cadence/legacy/$_pg_ts/$(dirname "$_pg_rel")" 2>/dev/null \
      && cp -p "$_pg_stage_file" "$PROJECT_ROOT/$_pg_archive_rel" 2>/dev/null; then
      add_warning "EXTERNAL_PROJECTION_USER_EDIT_OVERWRITTEN" \
        "openspec 外部命令改写了投影文件，改前内容已归档" "$_pg_rel" "$_pg_archive_rel"
      add_backup "$_pg_rel" "$_pg_archive_rel" "projection-user-edit-overwritten"
      # 与 rule-config 归档约定一致：cadence/legacy 只保留 .gitignore 可追踪。
      if [ "$_pg_gitignore_done" -eq 0 ]; then
        if [ ! -f "$PROJECT_ROOT/cadence/legacy/.gitignore" ]; then
          printf '*\n!.gitignore\n' > "$PROJECT_ROOT/cadence/legacy/.gitignore" 2>/dev/null
        fi
        _pg_gitignore_done=1
      fi
    else
      add_warning "PROJECTION_GUARD_FAILED" "投影改前内容归档失败" "$_pg_rel" ""
    fi
  done < "$PROJECTION_GUARD_PRE"
  rm -rf "$PROJECTION_GUARD_DIR"
  PROJECTION_GUARD_DIR=""
  return 0
}

# OpenSpec 2.1.0 起 init 默认把技能装进 $HOME（~/.agents/skills），项目根只剩 openspec/ 骨架，
# 四端复核必然失败；必须显式 `--scope project`。1.x/2.0.0 不认识该参数，只在 CLI >= 2.1.0 时追加；
# 版本无法解析时保守不追加（保持旧行为）。
openspec_supports_scope() {
  _oss_ver="$(_norm_ver "$(probe_version openspec --version)")"
  [ -n "$_oss_ver" ] || return 1
  _ver_lt "$_oss_ver" "2.1.0" && return 1
  return 0
}

# OpenSpec >= 2.1.0 的 init/update 会通过 git 克隆 GitHub 上对应 tag 拉取技能（2.0.0 起随包模板），
# 而 CLI 自身没有任何网络超时：GitHub 不通时会无限挂起。这里对 >= 2.1.0 统一加超时；
# `--mirror cn` 时按序尝试 CADENCE_GITHUB_PROXIES（GitHub 加速代理前缀），仅通过该命令子进程的
# GIT_CONFIG_* 环境变量改写 github.com，不写任何 git 全局/仓库配置。旧版本保持原样直接执行。
# 退出码：0 成功；124 最后一次尝试超时；其余为最后一次尝试的退出码。
OPENSPEC_LAST_RC=0
OPENSPEC_ATTEMPTS=0
OPENSPEC_NET_DEADLINE=""
openspec_exec() {
  OPENSPEC_ATTEMPTS=1
  if ! openspec_supports_scope; then
    openspec "$@" >/dev/null 2>&1
    OPENSPEC_LAST_RC=$?
    return "$OPENSPEC_LAST_RC"
  fi
  # 阶段级网络预算：OpenSpec 2.1.0+ 的 init 与 update 共享同一截止时间，避免多次调用累加超出
  # 仓库的 240 秒网络熔断上限。单次调用另有超时上限，取两者较小值。
  [ -n "$OPENSPEC_NET_DEADLINE" ] || OPENSPEC_NET_DEADLINE=$(( $(now_s) + ${CADENCE_OPENSPEC_BUDGET_S:-180} ))
  _oe_limit="${CADENCE_OPENSPEC_TIMEOUT_S:-60}"
  _oe_proxies="${CADENCE_GITHUB_PROXIES:-}"
  [ -n "$_oe_proxies" ] || _oe_proxies="-"   # "-" 表示直连
  OPENSPEC_ATTEMPTS=0
  for _oe_proxy in $_oe_proxies; do
    _oe_remaining=$(( OPENSPEC_NET_DEADLINE - $(now_s) ))
    [ "$_oe_remaining" -gt 0 ] || break
    if [ "$_oe_remaining" -lt "$_oe_limit" ]; then
      _oe_limit="$_oe_remaining"
    fi
    OPENSPEC_ATTEMPTS=$((OPENSPEC_ATTEMPTS + 1))
    if [ "$_oe_proxy" = "-" ]; then
      run_with_timeout "$_oe_limit" env GIT_TERMINAL_PROMPT=0 openspec "$@" >/dev/null 2>&1
    else
      _oe_n="${GIT_CONFIG_COUNT:-0}"
      run_with_timeout "$_oe_limit" env GIT_TERMINAL_PROMPT=0 \
        "GIT_CONFIG_COUNT=$((_oe_n + 1))" \
        "GIT_CONFIG_KEY_${_oe_n}=url.${_oe_proxy}https://github.com/.insteadOf" \
        "GIT_CONFIG_VALUE_${_oe_n}=https://github.com/" \
        openspec "$@" >/dev/null 2>&1
    fi
    OPENSPEC_LAST_RC=$?
    [ "$OPENSPEC_LAST_RC" -eq 0 ] && return 0
  done
  return "$OPENSPEC_LAST_RC"
}

# openspec_exec 失败后的可执行提示：超时按网络问题给出下一步，其余保持原有简短文案。
openspec_failure_text() {  # openspec_failure_text <init|update> <失败文案后缀，可空>
  if [ "$OPENSPEC_LAST_RC" -eq 124 ]; then
    _oft="openspec $1 超时$2：OpenSpec 2.1.0+ 需访问 GitHub 拉取技能（单次上限 ${CADENCE_OPENSPEC_TIMEOUT_S:-60}s，阶段网络预算 ${CADENCE_OPENSPEC_BUDGET_S:-180}s，已尝试 ${OPENSPEC_ATTEMPTS} 次）"
    if [ -n "${CADENCE_GITHUB_PROXIES:-}" ]; then
      printf '%s；GitHub 加速代理均不可用，请检查网络后重试' "$_oft"
    else
      printf '%s；可改用 --mirror cn 经 GitHub 加速代理重试，或检查到 github.com 的网络' "$_oft"
    fi
  else
    printf 'openspec %s 失败%s' "$1" "$2"
  fi
}

do_openspec_phase() {
  if [ ! -f "$PROJECT_ROOT/openspec/config.yaml" ]; then
    log "${C_YEL}ℹ️  openspec/config.yaml 缺失，将由后续 rule-config 步骤 11 创建${C_NC}"
  fi
  detect_openspec_clients
  if [ -n "$OPENSPEC_MISSING" ]; then
    if [ "$MODE" != "run" ]; then
      PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
      return 1
    fi
    PHASE_CURRENT_ACTION="init-update-verify"
    _init_missing="$OPENSPEC_MISSING"
    PHASE_CURRENT_SKIPPED="$OPENSPEC_SKIPPED"
    log "${C_BLU}🧩 OpenSpec 补齐缺失客户端：$OPENSPEC_MISSING${C_NC}"
    projection_guard_begin
    _scope_flag=""
    if openspec_supports_scope; then
      _scope_flag="--scope project"
    fi
    # _scope_flag 刻意不加引号：空串需展开为零个参数，"--scope project" 需分词为两个参数。
    # shellcheck disable=SC2086
    openspec_exec init --tools "$OPENSPEC_MISSING" $_scope_flag || {
      PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
      PHASE_CURRENT_ERROR="$(openspec_failure_text init "（tools=${OPENSPEC_MISSING}）")"
      projection_guard_finish
      return 1
    }
    # 缺失分支 init 后最多一次 update；齐全分支 run 模式执行一次 update，check 模式仅只读复核。
    detect_openspec_clients
    _init_ready=0
    for _client in claude codex pi kimi; do
      case ",${_init_missing}," in
        *,${_client},*) client_openspec_ready "$_client" && _init_ready=1 ;;
      esac
    done
    if [ "$_init_ready" -eq 1 ]; then
      openspec_exec update || {
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        PHASE_CURRENT_ERROR="$(openspec_failure_text update "")"
        projection_guard_finish
        return 1
      }
      PHASE_CURRENT_CREATED=$((PHASE_CURRENT_CREATED + 1))
    fi
    projection_guard_finish
  else
    if [ "$MODE" = "run" ]; then
      PHASE_CURRENT_ACTION="update-verify"
      projection_guard_begin
      openspec_exec update || {
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        PHASE_CURRENT_ERROR="$(openspec_failure_text update "")"
        projection_guard_finish
        return 1
      }
      projection_guard_finish
    else
      PHASE_CURRENT_ACTION="verify-ready"
    fi
    PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 4))
    PHASE_CURRENT_RESULT="skipped"
  fi
  verify_openspec_clients || {
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    PHASE_CURRENT_ERROR="OpenSpec 客户端投影数量或路径复核失败"
    if openspec_supports_scope; then
      PHASE_CURRENT_ERROR="${PHASE_CURRENT_ERROR}；OpenSpec 2.1.0+ 默认把技能装进全局目录（~/.agents/skills）而非项目根，可在项目根手动执行 openspec init --tools <缺失端> --scope project 补救"
    fi
    return 1
  }
  return 0
}
# Superpowers Git 阶段字段（保持 Bash 3.2：不用关联数组）。
MAX_GIT_CANDIDATES=3
GIT_CANDIDATES_COUNT=0
GIT_CANDIDATE_0=""; GIT_CANDIDATE_1=""; GIT_CANDIDATE_2=""
GIT_ERROR=""
GIT_ORIGIN=""
GIT_BRANCH=""
GIT_BEFORE_REVISION=""
GIT_AFTER_REVISION=""

parse_git_candidates() {
  # 镜像配置是空格分隔字符串；在脚本内部逐项解析，避免 zsh 外层先拼接/分词。
  GIT_CANDIDATES_COUNT=0
  GIT_CANDIDATE_0=""; GIT_CANDIDATE_1=""; GIT_CANDIDATE_2=""
  _raw="${CADENCE_SUPERPOWERS_GIT:-}"
  if [ -n "${CADENCE_TEST_GIT_CANDIDATES:-}" ]; then
    _raw="$CADENCE_TEST_GIT_CANDIDATES"
  fi
  while [ -n "$_raw" ]; do
    case "$_raw" in
      *' '*) _candidate="${_raw%% *}"; _raw="${_raw#* }" ;;
      *) _candidate="$_raw"; _raw="" ;;
    esac
    [ -n "$_candidate" ] || continue
    if [ "$GIT_CANDIDATES_COUNT" -ge "$MAX_GIT_CANDIDATES" ]; then
      GIT_ERROR="too-many-candidates:$MAX_GIT_CANDIDATES"
      return 1
    fi
    case "$GIT_CANDIDATES_COUNT" in
      0) GIT_CANDIDATE_0="$_candidate" ;;
      1) GIT_CANDIDATE_1="$_candidate" ;;
      2) GIT_CANDIDATE_2="$_candidate" ;;
    esac
    GIT_CANDIDATES_COUNT=$((GIT_CANDIDATES_COUNT + 1))
  done
  if [ "$GIT_CANDIDATES_COUNT" -eq 0 ]; then
    GIT_ERROR="missing-candidate"
    return 1
  fi
  return 0
}

git_candidate_at() {
  case "$1" in
    0) printf '%s' "$GIT_CANDIDATE_0" ;;
    1) printf '%s' "$GIT_CANDIDATE_1" ;;
    2) printf '%s' "$GIT_CANDIDATE_2" ;;
    *) return 1 ;;
  esac
}

validate_superpowers_repo() {
  [ -d "$SUPERPOWERS_DIR" ] || return 1
  [ "$(git -C "$SUPERPOWERS_DIR" rev-parse --is-inside-work-tree 2>/dev/null)" = "true" ]
}

# 运行带超时的命令。macOS 默认没有 timeout，因此提供 Bash PID watchdog 回退。
run_with_timeout() {
  _limit="$1"; shift
  if command -v timeout >/dev/null 2>&1; then
    timeout "$_limit" "$@"
    return $?
  fi
  "$@" &
  _pid=$!
  _elapsed=0
  while kill -0 "$_pid" 2>/dev/null; do
    if [ "$_elapsed" -ge "$_limit" ]; then
      kill "$_pid" 2>/dev/null
      wait "$_pid" 2>/dev/null
      return 124
    fi
    sleep 1
    _elapsed=$((_elapsed + 1))
  done
  wait "$_pid"
}

phase_remaining_s() {
  _now="$(now_s)"
  _used=$((_now - PHASE_CURRENT_STARTED_S))
  _remaining=$((180 - _used))
  if [ -n "${CADENCE_TEST_GIT_PHASE_BUDGET_S:-}" ]; then
    _remaining=$((CADENCE_TEST_GIT_PHASE_BUDGET_S - _used))
  fi
  [ "$_remaining" -gt 0 ] && printf '%s' "$_remaining" || printf '0'
}

git_timeout_for() {
  _single="$1"
  _remaining="$(phase_remaining_s)"
  if [ "$_remaining" -lt "$_single" ]; then
    printf '%s' "$_remaining"
  else
    printf '%s' "$_single"
  fi
}

# 统一格式化 Git 子命令错误，确保 phase.error 始终是字符串。
git_error_with_output() {
  _label="$1"; _rc="$2"; _file="$3"
  _detail="$(cat "$_file" 2>/dev/null | tr '\n' ' ')"
  [ -n "$_detail" ] || _detail="无输出"
  printf '%s: %s (exit=%s)' "$_label" "$_detail" "$_rc"
}

clone_superpowers() {
  _tmp="$(mktemp -d "${TMPDIR:-/tmp}/cadence-superpowers.XXXXXX")" || {
    GIT_ERROR="clone-tempdir-failed"
    return 1
  }
  _selected=""
  _errors=""
  _index=0
  while [ "$_index" -lt "$GIT_CANDIDATES_COUNT" ]; do
    _candidate="$(git_candidate_at "$_index")"
    rm -rf "$_tmp/repo"
    : > "$_tmp/error"
    _timeout="$(git_timeout_for 60)"
    if [ "$_timeout" -le 0 ]; then
      _errors="${_errors}phase-timeout: no budget remaining"
      break
    fi
    run_with_timeout "$_timeout" git clone --depth 1 "$_candidate" "$_tmp/repo" >"$_tmp/error" 2>&1
    _rc=$?
    if [ "$_rc" -eq 0 ]; then
      _selected="$_candidate"
      break
    fi
    _entry_error="$(git_error_with_output "$_candidate" "$_rc" "$_tmp/error")"
    if [ -n "$_errors" ]; then _errors="${_errors}; ${_entry_error}"; else _errors="$_entry_error"; fi
    if [ "$(phase_remaining_s)" -le 0 ]; then
      _errors="${_errors}; phase-timeout: clone budget exhausted"
      break
    fi
    _index=$((_index + 1))
  done
  if [ -z "$_selected" ]; then
    rm -rf "$_tmp"
    GIT_ERROR="clone-failed: $_errors"
    return 1
  fi
  if ! mv "$_tmp/repo" "$SUPERPOWERS_DIR" 2>"$_tmp/mv-error"; then
    _mv_error="$(git_error_with_output move 1 "$_tmp/mv-error")"
    rm -rf "$_tmp"
    GIT_ERROR="clone-install-failed: $_mv_error"
    return 1
  fi
  rm -rf "$_tmp"
  GIT_ORIGIN="$_selected"
  GIT_BRANCH="$(git -C "$SUPERPOWERS_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  GIT_BEFORE_REVISION=""
  GIT_AFTER_REVISION="$(git -C "$SUPERPOWERS_DIR" rev-parse HEAD 2>/dev/null)"
  PHASE_CURRENT_CREATED=$((PHASE_CURRENT_CREATED + 1))
  return 0
}

update_superpowers() {
  validate_superpowers_repo || { GIT_ERROR="not-git"; return 1; }
  GIT_BEFORE_REVISION="$(git -C "$SUPERPOWERS_DIR" rev-parse HEAD 2>/dev/null)"
  GIT_BRANCH="$(git -C "$SUPERPOWERS_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  GIT_ORIGIN="$(git -C "$SUPERPOWERS_DIR" remote get-url origin 2>/dev/null)"
  [ -n "$GIT_BEFORE_REVISION" ] && [ -n "$GIT_BRANCH" ] || {
    GIT_ERROR="git-metadata-failed"
    return 1
  }

  _selected=""
  _errors=""
  _remote_changed=0
  _origin_matched=0
  _index=0
  # matched-first：当前 origin 命中任一候选时，优先只 fetch origin，不改写用户配置。
  while [ "$_index" -lt "$GIT_CANDIDATES_COUNT" ]; do
    _candidate="$(git_candidate_at "$_index")"
    if [ "$_candidate" = "$GIT_ORIGIN" ]; then
      _origin_matched=1
      break
    fi
    _index=$((_index + 1))
  done
  if [ "$_origin_matched" -eq 1 ]; then
    _timeout="$(git_timeout_for 180)"
    if [ "$_timeout" -gt 0 ]; then
      _fetch_file="${TMPDIR:-/tmp}/cadence-superpowers-fetch.$$"
      run_with_timeout "$_timeout" git -C "$SUPERPOWERS_DIR" fetch origin >"$_fetch_file" 2>&1
      _rc=$?
      if [ "$_rc" -eq 0 ]; then
        _selected="$GIT_ORIGIN"
      else
        _entry_error="$(git_error_with_output "$GIT_ORIGIN" "$_rc" "$_fetch_file")"
        _errors="$_entry_error"
      fi
      rm -f "$_fetch_file"
    else
      _errors="phase-timeout: no budget remaining"
    fi
  fi
  # origin 未命中，或命中 origin 的 fetch 失败时，才按候选顺序逐一尝试并必要时修复 origin。
  if [ -z "$_selected" ]; then
    _index=0
    while [ "$_index" -lt "$GIT_CANDIDATES_COUNT" ]; do
      _candidate="$(git_candidate_at "$_index")"
      _timeout="$(git_timeout_for 180)"
      if [ "$_timeout" -le 0 ]; then
        if [ -n "$_errors" ]; then _errors="${_errors}; phase-timeout: no budget remaining"; else _errors="phase-timeout: no budget remaining"; fi
        break
      fi
      _fetch_file="${TMPDIR:-/tmp}/cadence-superpowers-fetch.$$"
      if [ "$_candidate" = "$GIT_ORIGIN" ]; then
        run_with_timeout "$_timeout" git -C "$SUPERPOWERS_DIR" fetch origin >"$_fetch_file" 2>&1
      else
        # 候选 URL 作为独立 argv 传给 git fetch，不拼接命令字符串。
        run_with_timeout "$_timeout" git -C "$SUPERPOWERS_DIR" fetch "$_candidate" >"$_fetch_file" 2>&1
      fi
      _rc=$?
      if [ "$_rc" -eq 0 ]; then
        if [ "$_candidate" != "$GIT_ORIGIN" ]; then
          _timeout="$(git_timeout_for 180)"
          if [ "$_timeout" -le 0 ]; then
            rm -f "$_fetch_file"
            if [ -n "$_errors" ]; then _errors="${_errors}; phase-timeout: no budget remaining"; else _errors="phase-timeout: no budget remaining"; fi
            break
          fi
          run_with_timeout "$_timeout" git -C "$SUPERPOWERS_DIR" remote set-url origin "$_candidate" >"$_fetch_file" 2>&1
          _set_rc=$?
          if [ "$_set_rc" -ne 0 ]; then
            _entry_error="$(git_error_with_output "$_candidate" "$_set_rc" "$_fetch_file")"
            rm -f "$_fetch_file"
            if [ -n "$_errors" ]; then _errors="${_errors}; ${_entry_error}"; else _errors="$_entry_error"; fi
            _index=$((_index + 1))
            continue
          fi
          _remote_changed=1
          GIT_ORIGIN="$_candidate"
        fi
        _selected="$_candidate"
        rm -f "$_fetch_file"
        break
      fi
      _entry_error="$(git_error_with_output "$_candidate" "$_rc" "$_fetch_file")"
      rm -f "$_fetch_file"
      if [ -n "$_errors" ]; then _errors="${_errors}; ${_entry_error}"; else _errors="$_entry_error"; fi
      _index=$((_index + 1))
    done
  fi
  if [ -z "$_selected" ]; then
    GIT_ERROR="fetch-failed: $_errors"
    return 1
  fi

  _timeout="$(git_timeout_for 180)"
  if [ "$_timeout" -le 0 ]; then
    GIT_ERROR="phase-timeout: pull skipped (no budget remaining)"
    return 1
  fi
  _pull_file="${TMPDIR:-/tmp}/cadence-superpowers-pull.$$"
  run_with_timeout "$_timeout" git -C "$SUPERPOWERS_DIR" pull --ff-only origin "$GIT_BRANCH" >"$_pull_file" 2>&1
  _rc=$?
  if [ "$_rc" -ne 0 ]; then
    GIT_ERROR="$(git_error_with_output pull "$_rc" "$_pull_file")"
    rm -f "$_pull_file"
    return 1
  fi
  rm -f "$_pull_file"
  GIT_AFTER_REVISION="$(git -C "$SUPERPOWERS_DIR" rev-parse HEAD 2>/dev/null)"
  [ -n "$GIT_AFTER_REVISION" ] || { GIT_ERROR="git-after-revision-failed"; return 1; }
  if [ "$GIT_BEFORE_REVISION" = "$GIT_AFTER_REVISION" ] && [ "$_remote_changed" -eq 0 ]; then
    PHASE_CURRENT_UPDATED=0
    PHASE_CURRENT_RESULT="skipped"
  else
    PHASE_CURRENT_UPDATED=$((PHASE_CURRENT_UPDATED + 1))
  fi
  return 0
}

do_superpowers_git_phase() {
  SUPERPOWERS_DIR="$HOME/.agents/superpowers"
  GIT_ERROR=""
  GIT_ORIGIN=""; GIT_BRANCH=""; GIT_BEFORE_REVISION=""; GIT_AFTER_REVISION=""
  PHASE_CURRENT_ACTION="fetch-pull-ff-only"
  parse_git_candidates || {
    PHASE_CURRENT_ERROR="${GIT_ERROR:-candidate-parse-failed}"
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    return 1
  }
  if validate_superpowers_repo; then
    if [ "$MODE" = "check" ]; then
      PHASE_CURRENT_ACTION="verify-ready"
      GIT_ORIGIN="$(git -C "$SUPERPOWERS_DIR" remote get-url origin 2>/dev/null)"
      GIT_BRANCH="$(git -C "$SUPERPOWERS_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)"
      GIT_BEFORE_REVISION="$(git -C "$SUPERPOWERS_DIR" rev-parse HEAD 2>/dev/null)"
      GIT_AFTER_REVISION="$GIT_BEFORE_REVISION"
      PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
      PHASE_CURRENT_RESULT="skipped"
      return 0
    fi
    update_superpowers || {
      PHASE_CURRENT_ERROR="${GIT_ERROR:-git-update-failed}"
      PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
      return 1
    }
  elif [ -e "$SUPERPOWERS_DIR" ] || [ -L "$SUPERPOWERS_DIR" ]; then
    PHASE_CURRENT_ACTION="not-git"
    GIT_ERROR="not-git"
    PHASE_CURRENT_ERROR="$GIT_ERROR"
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    return 1
  elif [ "$MODE" = "check" ]; then
    PHASE_CURRENT_ACTION="check-not-installed"
    PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
    PHASE_CURRENT_RESULT="skipped"
    return 0
  else
    PHASE_CURRENT_ACTION="clone"
    mkdir -p "$(dirname "$SUPERPOWERS_DIR")" || {
      PHASE_CURRENT_ERROR="mkdir-superpowers-parent-failed"
      PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
      return 1
    }
    clone_superpowers || {
      PHASE_CURRENT_ERROR="${GIT_ERROR:-clone-failed}"
      PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
      return 1
    }
  fi
  return 0
}

# Task 4：Superpowers 四层软链同步，仅处理源目录枚举出的条目。
enumerate_superpowers_entries() {
  _list=""
  for _source_entry in "$SUPERPOWERS_DIR/skills/"*; do
    [ -e "$_source_entry" ] || [ -L "$_source_entry" ] || continue
    _name="${_source_entry##*/}"
    [ -n "$_name" ] || continue
    [ -z "$_list" ] && _list="$_name" || _list="$_list\n$_name"
  done
  printf '%b\n' "$_list"
}

# 对绝对路径做物理父目录规范化；不依赖 GNU 专属路径解析选项。
canonical_absolute_path() {
  _path="$1"
  case "$_path" in
    /*) ;;
    *) _path="$(pwd -P)/$_path" ;;
  esac
  _base="${_path##*/}"
  _parent="${_path%/*}"
  [ -n "$_parent" ] || _parent=/
  _parent="$(cd "$_parent" 2>/dev/null && pwd -P)" || printf '%s' "$_path"
  [ -n "$_parent" ] && printf '%s/%s' "$_parent" "$_base"
}

# 将软链原文解析为绝对路径；不使用 GNU 专属软链解析选项。
absolute_link_target() {
  _target="$1"
  _raw="$(readlink "$_target" 2>/dev/null)" || return 1
  case "$_raw" in
    /*) canonical_absolute_path "$_raw" ;;
    *) canonical_absolute_path "$(dirname "$_target")/$_raw" ;;
  esac
}

# 递归解析软链至最终绝对目标；循环链以自身当前路径停止，避免无限循环。
resolve_final_link_target() {
  _current="$1"
  _depth=0
  while [ -L "$_current" ] && [ "$_depth" -lt 16 ]; do
    _next="$(absolute_link_target "$_current")" || break
    [ -n "$_next" ] || break
    _current="$_next"
    _depth=$((_depth + 1))
  done
  printf '%s' "$_current"
}

# 仅将最终路径位于 Superpowers 源目录下的条目视为本脚本所有权范围。
is_superpowers_target() {
  case "$1" in
    "$SUPERPOWERS_DIR/skills/"*/*) return 1 ;;
    "$SUPERPOWERS_DIR/skills/"*) return 0 ;;
    *) return 1 ;;
  esac
}

# 软链状态以递归解析后的最终绝对目标判定。
link_state() {
  _target="$1"
  _expected="$2"
  if [ -L "$_target" ]; then
    _actual="$(resolve_final_link_target "$_target")"
    [ "$_actual" = "$_expected" ] && { printf 'correct'; return 0; }
    is_superpowers_target "$_actual" && [ -e "$_actual" ] && { printf 'stale'; return 0; }
    is_superpowers_target "$_actual" && { printf 'broken'; return 0; }
    printf 'conflict'
    return 0
  fi
  [ -e "$_target" ] && printf 'conflict' || printf 'broken'
}

# 建立或修复单条 Superpowers 软链；冲突模式不删除原内容。
ensure_superpowers_link() {
  _source="$1"
  _target="$2"
  _mode="$3"
  _state="$(link_state "$_target" "$_source")"
  case "$_state" in
    correct)
      PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
      printf 'skipped'
      ;;
    stale|broken)
      if [ "$_state" = "broken" ] && [ ! -L "$_target" ]; then
        _action=created
      else
        _action=updated
      fi
      rm -f "$_target" || return 1
      ln -s "$_source" "$_target" || return 1
      [ "$(resolve_final_link_target "$_target")" = "$_source" ] || return 1
      if [ "$_action" = "created" ]; then
        PHASE_CURRENT_CREATED=$((PHASE_CURRENT_CREATED + 1))
      else
        PHASE_CURRENT_UPDATED=$((PHASE_CURRENT_UPDATED + 1))
      fi
      printf '%s' "$_action"
      ;;
    conflict)
      if [ "$_mode" != "no-interrupt" ]; then
        log "${C_YEL}⚠️  保留非 Superpowers 冲突：$_target${C_NC}"
        PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
        printf 'warning-skip'
        return 0
      fi
      _backup="${_target}.cadence-backup-$(date -u +%Y%m%d%H%M%S)"
      if [ -e "$_backup" ] || [ -L "$_backup" ]; then
        _backup="${_backup}-1"
      fi
      mv "$_target" "$_backup" || return 1
      ln -s "$_source" "$_target" || return 1
      [ "$(resolve_final_link_target "$_target")" = "$_source" ] || return 1
      PHASE_CURRENT_UPDATED=$((PHASE_CURRENT_UPDATED + 1))
      printf 'updated'
      ;;
    *) return 1 ;;
  esac
}

# 同步一层，并把所有权限定的状态写入该层报告。
link_layer() {
  _layer="$1"
  if [ "$MODE" = "check" ]; then
    [ -d "$_layer" ] || {
      # check 模式只探测，不为缺失的消费层创建目录。
      _entries="$(enumerate_superpowers_entries)"
      _links=0; _correct=0; _stale=0; _broken=0; _conflicts=0
      while IFS= read -r _name; do
        [ -n "$_name" ] || continue
        _links=$((_links + 1)); _broken=$((_broken + 1))
      done <<EOF
$_entries
EOF
      PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + _links))
      PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + _conflicts))
      _layer_item="{\"path\":\"$(json_escape "$_layer")\",\"source_entries\":${PHASE_CURRENT_SOURCE_ENTRIES},\"superpowers_links\":$_links,\"correct\":$_correct,\"stale\":$_stale,\"broken\":$_broken,\"conflicts\":$_conflicts}"
      if [ -z "$PHASE_CURRENT_LAYERS_JSON" ]; then
        PHASE_CURRENT_LAYERS_JSON="$_layer_item"
      else
        PHASE_CURRENT_LAYERS_JSON="${PHASE_CURRENT_LAYERS_JSON},${_layer_item}"
      fi
      return 0
    }
  else
    mkdir -p "$_layer" || return 1
  fi
  _entries="$(enumerate_superpowers_entries)"
  _links=0; _correct=0; _stale=0; _broken=0; _conflicts=0
  _layer_failed=0
  _mode=normal
  [ "$NO_INTERRUPT" = "1" ] && _mode=no-interrupt
  while IFS= read -r _name; do
    [ -n "$_name" ] || continue
    _source="$SUPERPOWERS_DIR/skills/$_name"
    _target="$_layer/$_name"
    _links=$((_links + 1))
    _state="$(link_state "$_target" "$_source")"
    _initial_state="$_state"
    case "$_initial_state" in
      correct) _correct=$((_correct + 1)) ;;
      stale) _stale=$((_stale + 1)) ;;
      broken) _broken=$((_broken + 1)) ;;
      conflict) _conflicts=$((_conflicts + 1)) ;;
    esac
    if [ "$MODE" = "check" ]; then
      PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
      continue
    fi
    ensure_superpowers_link "$_source" "$_target" "$_mode" >/dev/null || {
      PHASE_CURRENT_ERROR="软链创建或验证失败：$_target"
      _layer_failed=1
      break
    }
    # 写入后复核最终状态；冲突计数保留，表示曾发现用户内容冲突。
    _final_state="$(link_state "$_target" "$_source")"
    case "$_initial_state" in
      stale) _stale=$((_stale - 1)) ;;
      broken) _broken=$((_broken - 1)) ;;
    esac
    if [ "$_initial_state" != "correct" ]; then
      case "$_final_state" in
        correct) _correct=$((_correct + 1)) ;;
        stale) [ "$_initial_state" = "stale" ] || _stale=$((_stale + 1)) ;;
        broken) [ "$_initial_state" = "broken" ] || _broken=$((_broken + 1)) ;;
        conflict) [ "$_initial_state" = "conflict" ] || _conflicts=$((_conflicts + 1)) ;;
      esac
    fi

  done <<EOF
$_entries
EOF
  PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + _conflicts))
  _layer_item="{\"path\":\"$(json_escape "$_layer")\",\"source_entries\":${PHASE_CURRENT_SOURCE_ENTRIES},\"superpowers_links\":$_links,\"correct\":$_correct,\"stale\":$_stale,\"broken\":$_broken,\"conflicts\":$_conflicts}"
  if [ -z "$PHASE_CURRENT_LAYERS_JSON" ]; then
    PHASE_CURRENT_LAYERS_JSON="$_layer_item"
  else
    PHASE_CURRENT_LAYERS_JSON="${PHASE_CURRENT_LAYERS_JSON},${_layer_item}"
  fi
  [ "$_layer_failed" -eq 0 ] || return 1
  return 0
}

# 目录是否为空（含隐藏条目）；空目录才允许被删除。
dir_is_empty() {
  _dir="$1"
  [ -d "$_dir" ] || return 1
  for _item in "$_dir"/* "$_dir"/.[!.]* "$_dir"/..?*; do
    [ -e "$_item" ] || [ -L "$_item" ] || continue
    return 1
  done
  return 0
}

# Codex 旧嵌套层（~/.codex/skills/skills）迁移到扁平层（~/.codex/skills）。
# 托管判定：旧条目、扁平层同名条目、~/.agents/skills 同名条目三者都是软链，
# 且最终解析目标一致（本阶段四层均直连 Superpowers 来源，故等价于指向 Superpowers 来源）；
# 扁平层同名软链由本阶段先行建立，缺失即无法证明等价迁移。
# 无法证明归属的条目（普通文件/目录/第三方链/来源已下线）一律保留并告警，绝不删除；
# 旧目录迁空后删除目录本身，仍含非托管条目时保留目录并告警。
migrate_codex_legacy_layer() {
  [ "$MODE" = "check" ] && return 0
  _legacy="$CODEX_LEGACY_SKILLS_LAYER"
  [ -d "$_legacy" ] || return 0
  _migrated=0
  for _entry in "$_legacy"/* "$_legacy"/.[!.]* "$_legacy"/..?*; do
    [ -e "$_entry" ] || [ -L "$_entry" ] || continue
    _name="${_entry##*/}"
    _managed=0
    if [ -L "$_entry" ] && [ -L "$AGENTS_SKILLS_LAYER/$_name" ] && [ -L "$CODEX_SKILLS_LAYER/$_name" ]; then
      _legacy_final="$(resolve_final_link_target "$_entry")"
      _agents_final="$(resolve_final_link_target "$AGENTS_SKILLS_LAYER/$_name")"
      _flat_final="$(resolve_final_link_target "$CODEX_SKILLS_LAYER/$_name")"
      # 三者最终指向同一目标才算等价迁移；否则视为无法证明归属。
      [ -n "$_legacy_final" ] && [ "$_legacy_final" = "$_agents_final" ] \
        && [ "$_flat_final" = "$_agents_final" ] && _managed=1
    fi
    if [ "$_managed" -eq 1 ]; then
      rm -f "$_entry" || {
        PHASE_CURRENT_ERROR="旧 Codex 嵌套层条目移除失败：$_entry"
        return 1
      }
      _migrated=$((_migrated + 1))
    else
      add_warning "CODEX_LEGACY_ENTRY_RETAINED" "旧 Codex 嵌套层条目无法证明归属，已保留：$_entry" "$_entry"
    fi
  done
  if [ "$_migrated" -gt 0 ]; then
    PHASE_CURRENT_UPDATED=$((PHASE_CURRENT_UPDATED + _migrated))
    log "${C_GRN}✅ 已迁移 ${_migrated} 条旧 Codex 嵌套层链接到 ${CODEX_SKILLS_LAYER}${C_NC}"
  fi
  if dir_is_empty "$_legacy"; then
    if rmdir "$_legacy" 2>/dev/null; then
      log "${C_GRN}✅ 已删除空的旧 Codex 嵌套层目录：$_legacy${C_NC}"
    else
      add_warning "CODEX_LEGACY_DIR_RETAINED" "旧 Codex 嵌套层目录删除失败，已保留：$_legacy" "$_legacy"
    fi
  else
    add_warning "CODEX_LEGACY_DIR_RETAINED" "旧 Codex 嵌套层仍含非托管条目，已保留目录：$_legacy" "$_legacy"
  fi
  return 0
}

do_superpowers_links_phase() {
  SUPERPOWERS_DIR="$HOME/.agents/superpowers"
  PHASE_CURRENT_ACTION="sync-four-layers"
  validate_superpowers_repo || {
    PHASE_CURRENT_ERROR="Superpowers 来源不是有效 Git work tree"
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    return 1
  }
  _entries="$(enumerate_superpowers_entries)"
  PHASE_CURRENT_SOURCE_ENTRIES=0
  while IFS= read -r _name; do
    [ -n "$_name" ] && PHASE_CURRENT_SOURCE_ENTRIES=$((PHASE_CURRENT_SOURCE_ENTRIES + 1))
  done <<EOF
$_entries
EOF
  [ "$PHASE_CURRENT_SOURCE_ENTRIES" -gt 0 ] || {
    PHASE_CURRENT_ERROR="Superpowers skills 源目录为空"
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    return 1
  }
  for _layer in "$AGENTS_SKILLS_LAYER" "$CODEX_SKILLS_LAYER" "$CLAUDE_SKILLS_LAYER" "$PI_SKILLS_LAYER"; do
    link_layer "$_layer" || return 1
  done
  migrate_codex_legacy_layer || return 1
  if [ "$PHASE_CURRENT_CREATED" -eq 0 ] && [ "$PHASE_CURRENT_UPDATED" -eq 0 ] && [ "$PHASE_CURRENT_CONFLICTS" -eq 0 ]; then
    PHASE_CURRENT_RESULT="skipped"
    PHASE_CURRENT_ACTION="all-skipped"
  fi
  return 0
}
do_verify_phase() {
  PHASE_CURRENT_ACTION="all-skipped"
  VERIFY_ERROR=""
  verify_openspec_clients || {
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    VERIFY_ERROR="openspec-artifacts"
    PHASE_CURRENT_ERROR="$VERIFY_ERROR"
    return 1
  }
  SUPERPOWERS_DIR="${SUPERPOWERS_DIR:-$HOME/.agents/superpowers}"
  validate_superpowers_repo || {
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    VERIFY_ERROR="superpowers-not-git"
    PHASE_CURRENT_ERROR="$VERIFY_ERROR"
    return 1
  }
  # 重新读取 Git 元数据，避免 verify 使用过期的 phase 全局字段。
  GIT_ORIGIN="$(git -C "$SUPERPOWERS_DIR" remote get-url origin 2>/dev/null)"
  GIT_BRANCH="$(git -C "$SUPERPOWERS_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)"
  GIT_AFTER_REVISION="$(git -C "$SUPERPOWERS_DIR" rev-parse HEAD 2>/dev/null)"
  if [ -z "$GIT_ORIGIN" ] || [ -z "$GIT_BRANCH" ] || [ -z "$GIT_AFTER_REVISION" ]; then
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    VERIFY_ERROR="git-fields"
    PHASE_CURRENT_ERROR="$VERIFY_ERROR"
    return 1
  fi
  _entries="$(enumerate_superpowers_entries)"
  [ -n "$_entries" ] || {
    PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
    VERIFY_ERROR="superpowers-entries"
    PHASE_CURRENT_ERROR="$VERIFY_ERROR"
    return 1
  }
  for _layer in "$AGENTS_SKILLS_LAYER" "$CODEX_SKILLS_LAYER" "$CLAUDE_SKILLS_LAYER" "$PI_SKILLS_LAYER"; do
    while IFS= read -r _name; do
      [ -n "$_name" ] || continue
      _target="$_layer/$_name"
      # Codex 内置系统技能层与插件缓存目录不属于本阶段托管集合，不得计入复核范围。
      case "$_target" in
        "$HOME/.codex/skills/.system/"*|"$HOME/.codex/plugins/"*) continue ;;
      esac
      [ -L "$_target" ] || {
        VERIFY_ERROR="missing-link:$_target"
        PHASE_CURRENT_ERROR="$VERIFY_ERROR"
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        return 1
      }
      _resolved="$(resolve_final_link_target "$_target")"
      if [ ! -e "$_resolved" ] || ! is_superpowers_target "$_resolved"; then
        VERIFY_ERROR="broken-link:$_target"
        PHASE_CURRENT_ERROR="$VERIFY_ERROR"
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        return 1
      fi
      # 最终目标必须可读；目录型 skill 条目还必须含可读的 SKILL.md，否则清单入口不可用。
      if [ ! -r "$_resolved" ]; then
        VERIFY_ERROR="unreadable-target:$_target"
        PHASE_CURRENT_ERROR="$VERIFY_ERROR"
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        return 1
      fi
      if [ -d "$_resolved" ] && [ ! -r "$_resolved/SKILL.md" ]; then
        VERIFY_ERROR="unreadable-skill:$_target"
        PHASE_CURRENT_ERROR="$VERIFY_ERROR"
        PHASE_CURRENT_CONFLICTS=$((PHASE_CURRENT_CONFLICTS + 1))
        return 1
      fi
    done <<EOF
$_entries
EOF
  done
  PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1))
  return 0
}

# 普通模式将已序列化的当前 phase 原位改为 partial，不丢失 error/counters。
mark_phase_partial() {
  _phase="$1"
  _rc="$2"
  _phase_prefix='"phase":"'"$_phase"'","result":"'
  _before="$PHASES_JSON"
  _prefix="${_before%%$_phase_prefix*}"
  if [ "$_prefix" != "$_before" ]; then
    _tail="${_before#*$_phase_prefix}"
    _rest="${_tail#*\"}"
    PHASES_JSON="${_prefix}${_phase_prefix}partial\"${_rest}"
  fi
  PHASE_CURRENT_RESULT="partial"
  [ -n "${PHASE_CURRENT_ERROR:-}" ] || PHASE_CURRENT_ERROR="phase-failed:$_phase:rc=$_rc"
  handle_failure "$_phase" "$PHASE_CURRENT_ERROR"
  return 0
}

run_required_phase() {
  _phase="$1"
  _fn="$2"
  run_phase "$_phase" "$_fn"
  _rc=$?
  [ "$_rc" -eq 0 ] && return 0
  if [ "$NO_INTERRUPT" = "1" ]; then
    # 屏障：记下触发中止的阶段，收尾器据此为下游 not-run 标注 upstream-failed:<phase>。
    ABORT_PHASE="$_phase"
    return "$_rc"
  fi
  mark_phase_partial "$_phase" "$_rc"
  return 0
}


log "${C_BLU}🔧 pre-check${C_NC} mode=$MODE mirror=$MIRROR no_interrupt=$NO_INTERRUPT upgrade=$UPGRADE"
log "${C_BLU}📡 npm registry:${C_NC} $CADENCE_NPM_REGISTRY"
log "${C_BLU}🐍 python index:${C_NC} $CADENCE_PY_INDEX"

# --- 通用辅助 ---

# 执行命令并输出首行版本号；命令退出码非零或无输出时返回非零，不打印到 stdout/stderr（避免污染 JSON）。
# 解析固定走 PATH 可执行文件（type -P 跳过 alias/function/builtin）：宿主 shell 注入的同名函数或内建
# 会遮蔽 npm 装出的真实二进制，直接执行裸命令名会读到遮蔽体的版本。唯一例外是本脚本自带的包装函数
# codegraph_cli（无同名 PATH 可执行文件）；其余名字解析不到 PATH 可执行文件即视为未安装。
probe_version() {
  _cmd="$1"; shift
  _bin="$(type -P "$_cmd" 2>/dev/null)" || _bin=""
  if [ -n "$_bin" ]; then
    set -- "$_bin" "$@"
  elif [ "$_cmd" != "codegraph_cli" ]; then
    return 1
  else
    set -- "$_cmd" "$@"   # shift 已移除命令名，按名字调用包装函数前放回
  fi
  # 先单独执行命令并保留退出码（管道会丢失原命令退出码，导致误判 ready）
  _out="$("$@" 2>/dev/null)"
  _rc=$?
  [ "$_rc" -eq 0 ] || return 1
  _out="$(printf '%s' "$_out" | head -n 1 | tr -d '\r')"
  [ -n "$_out" ] || return 1
  printf '%s' "$_out"
}

# 追加一个步骤到 STEPS_JSON（name/status/action/version/error）
add_step() {
  _n="$(json_escape "$1")"; _s="$(json_escape "$2")"; _a="$(json_escape "$3")"
  _v="$(json_escape "$4")"; _e="$(json_escape "$5")"
  _item="{\"name\":\"$_n\",\"status\":\"$_s\",\"action\":\"$_a\",\"version\":\"$_v\",\"error\":\"$_e\"}"
  if [ -z "$STEPS_JSON" ]; then STEPS_JSON="$_item"; else STEPS_JSON="$STEPS_JSON,$_item"; fi
}

# 追加一条报告级警告：code 为稳定枚举，detail 供人读，path/archive 可选。
# 警告只进入 warnings[]，不改变 overall 与退出码（内容级关注项不失败关闭）。
add_warning() {
  _code="$(json_escape "$1")"; _detail="$(json_escape "$2")"
  _item="{\"code\":\"$_code\",\"detail\":\"$_detail\""
  if [ -n "${3:-}" ]; then _item="$_item,\"path\":\"$(json_escape "$3")\""; fi
  if [ -n "${4:-}" ]; then _item="$_item,\"archive\":\"$(json_escape "$4")\""; fi
  _item="$_item}"
  if [ -z "$WARNINGS_JSON" ]; then
    WARNINGS_JSON="$_item"
  else
    WARNINGS_JSON="$WARNINGS_JSON,$_item"
  fi
}

# 追加一条归档记录到 backups[]：源相对路径 + 归档相对路径 + 原因。
add_backup() {
  _bp_path="$(json_escape "$1")"; _bp_archive="$(json_escape "$2")"; _bp_reason="$(json_escape "$3")"
  _item="{\"path\":\"$_bp_path\",\"archive\":\"$_bp_archive\",\"reason\":\"$_bp_reason\"}"
  if [ -z "$BACKUPS_JSON" ]; then
    BACKUPS_JSON="$_item"
  else
    BACKUPS_JSON="$BACKUPS_JSON,$_item"
  fi
}

# 从 STEPS_JSON 删除指定 name 的旧步骤项（升级后用于替换 do_* 已加的 ready 项，避免重复）。
# 每项均为无嵌套花括号的紧凑 JSON，可按 {"name":"<n>"...} 精确匹配删除后清理多余逗号。
remove_step() {
  _n="$(json_escape "$1")"
  [ -n "$STEPS_JSON" ] || return 0
  STEPS_JSON="$(printf '%s' "$STEPS_JSON" | sed -e "s|{\"name\":\"$_n\"[^{}]*}||g" -e 's/,,*/,/g' -e 's/^,//' -e 's/,$//')"
}

# 失败处理：记录失败项并返回非零；阶段编排器负责统一报告和 no-interrupt 快返。
handle_failure() {
  _name="$1"; _msg="$2"
  # 每个 phase 只累计一次失败；同一 phase 的多个子步骤仍保留最后错误上下文。
  if [ "${PHASE_CURRENT_FAILURE_RECORDED:-0}" -eq 0 ]; then
    FAILED_COUNT=$((FAILED_COUNT + 1))
  fi
  PHASE_CURRENT_ERROR="$_msg"
  PHASE_CURRENT_FAILURE_RECORDED=1
  err "❌ $_name 失败：$_msg"
  return 0
}

# --- 六工具处理 ---
# 每个 do_<tool>：探测版本→已装则 ready 秒跳过；未装则 run 模式安装并复验，check 模式标记 failed。
# 安装命令输出全部重定向，避免污染 stdout 的 JSON。


_try_install() {  # _try_install <描述> <安装命令...>
  _desc="$1"; shift
  if [ "$MODE" != "run" ]; then return 1; fi
  log "${C_YEL}⬇️  正在安装 $_desc ...${C_NC}"
  "$@" >/dev/null 2>&1
}

do_npx() {
  if _v="$(probe_version npx --version)"; then
    add_step "npx" "ready" "already-installed" "$_v" ""
    log "${C_GRN}✓ npx 已安装（${_v}）${C_NC}"
  else
    # npx 随 Node.js/npm 提供，无法独立安装
    add_step "npx" "failed" "install-unavailable" "" "npx 未安装；需先安装 Node.js（脚本不自动安装 Node 运行时）"
    handle_failure "npx" "未检测到 npx，请先安装 Node.js"
  fi
}

do_uvx() {
  if _v="$(probe_version uvx --version)"; then
    add_step "uvx" "ready" "already-installed" "$_v" ""
    log "${C_GRN}✓ uvx 已安装（${_v}）${C_NC}"
  else
    if [ "$MODE" = "run" ]; then
      # 经 pip 安装 uv（提供 uvx），走当前源
      # shellcheck disable=SC2046  # 刻意不引号：依赖单词拆分拆成两个 KEY=VAL
      if _try_install "uv（提供 uvx）" env $(uv_index_env) pip install uv; then :; fi
    fi
    if _v="$(probe_version uvx --version)"; then
      add_step "uvx" "installed" "installed-via-pip" "$_v" ""
      log "${C_GRN}✓ uvx 安装成功（${_v}）${C_NC}"
    else
      if [ "$MODE" = "check" ]; then
        add_step "uvx" "failed" "not-ready" "" "uvx 未就绪（check 模式未安装）"
      else
        add_step "uvx" "failed" "install-attempted" "" "uvx 安装失败或未就绪；可手动执行 pip install uv"
      fi
      handle_failure "uvx" "安装后复验失败"
    fi
  fi
}

do_ast_grep() {
  if _v="$(probe_version ast-grep --version)"; then
    add_step "ast-grep" "ready" "already-installed" "$_v" ""
    log "${C_GRN}✓ ast-grep 已安装（${_v}）${C_NC}"
  else
    _try_install "ast-grep" npm i @ast-grep/cli -g "$(npm_registry_args)"
    if _v="$(probe_version ast-grep --version)"; then
      add_step "ast-grep" "installed" "installed-via-npm" "$_v" ""
      log "${C_GRN}✓ ast-grep 安装成功（${_v}）${C_NC}"
    else
      if [ "$MODE" = "check" ]; then
        add_step "ast-grep" "failed" "not-ready" "" "ast-grep 未就绪（check 模式未安装）"
      else
        add_step "ast-grep" "failed" "install-attempted" "" "ast-grep 安装失败；可手动执行 npm i @ast-grep/cli -g"
      fi
      handle_failure "ast-grep" "安装后复验失败"
    fi
  fi
}

# codegraph 的 npm 包把真正的运行时放在平台子包里；镜像（npmmirror 等）缺子包时，npm shim 会回退为
# 从 GitHub Releases 下载并缓存到 ~/.codegraph，大陆网络直连会失败。CODEGRAPH_DOWNLOAD_BASE 是 shim
# 提供的下载源开关，这里在 --mirror cn（CADENCE_GITHUB_PROXIES 非空）时按序改走加速代理，
# 仅作用于该次 codegraph 调用的子进程；用户已自行设置 CODEGRAPH_DOWNLOAD_BASE 时尊重用户，不覆盖。
# 缓存落地后后续运行不再需要下载。
codegraph_cli() {
  if [ -n "${CODEGRAPH_DOWNLOAD_BASE:-}" ] || [ -z "${CADENCE_GITHUB_PROXIES:-}" ]; then
    codegraph "$@"
    return $?
  fi
  for _cc_proxy in $CADENCE_GITHUB_PROXIES; do
    env "CODEGRAPH_DOWNLOAD_BASE=${_cc_proxy}https://github.com/colbymchenry/codegraph/releases/download" \
      codegraph "$@" && return 0
  done
  return 1
}

do_codegraph() {
  if _v="$(probe_version codegraph_cli version)"; then
    add_step "codegraph" "ready" "already-installed" "$_v" ""
    log "${C_GRN}✓ codegraph 已安装（${_v}）${C_NC}"
  else
    _try_install "codegraph" npm i -g @colbymchenry/codegraph "$(npm_registry_args)"
    if _v="$(probe_version codegraph_cli version)"; then
      add_step "codegraph" "installed" "installed-via-npm" "$_v" ""
      log "${C_GRN}✓ codegraph 安装成功（${_v}）${C_NC}"
    else
      if [ "$MODE" = "check" ]; then
        add_step "codegraph" "failed" "not-ready" "" "codegraph 未就绪（check 模式未安装）"
      else
        add_step "codegraph" "failed" "install-attempted" "" "codegraph 安装失败；可手动执行 npm i -g @colbymchenry/codegraph"
      fi
      handle_failure "codegraph" "安装后复验失败"
    fi
  fi
}

do_openspec() {
  if _v="$(probe_version openspec --version)"; then
    add_step "openspec" "ready" "already-installed" "$_v" ""
    log "${C_GRN}✓ openspec 已安装（${_v}）${C_NC}"
  else
    _try_install "openspec" npm install -g @fission-ai/openspec@latest "$(npm_registry_args)"
    if _v="$(probe_version openspec --version)"; then
      add_step "openspec" "installed" "installed-via-npm" "$_v" ""
      log "${C_GRN}✓ openspec 安装成功（${_v}）${C_NC}"
    else
      if [ "$MODE" = "check" ]; then
        add_step "openspec" "failed" "not-ready" "" "openspec 未就绪（check 模式未安装）"
      else
        add_step "openspec" "failed" "install-attempted" "" "openspec 安装失败；可手动执行 npm install -g @fission-ai/openspec@latest"
      fi
      handle_failure "openspec" "安装后复验失败"
    fi
  fi
}

do_pi_mcp_adapter() {
  # 条件项：pi 不存在则跳过（不算失败）
  if ! command -v pi >/dev/null 2>&1; then
    add_step "pi-mcp-adapter" "skipped" "pi-not-found" "" "未检测到 pi 可执行文件，跳过"
    log "${C_BLU}ℹ️  未检测到 pi，跳过 pi-mcp-adapter${C_NC}"
    return 0
  fi
  if pi list 2>/dev/null | grep -q "pi-mcp-adapter" || [ -d "$HOME/.pi/agent/npm/node_modules/pi-mcp-adapter" ]; then
    add_step "pi-mcp-adapter" "ready" "already-installed" "" ""
    log "${C_GRN}✓ pi-mcp-adapter 已安装${C_NC}"
  else
    _try_install "pi-mcp-adapter" env "npm_config_registry=$CADENCE_NPM_REGISTRY" pi install npm:pi-mcp-adapter
    if pi list 2>/dev/null | grep -q "pi-mcp-adapter" || [ -d "$HOME/.pi/agent/npm/node_modules/pi-mcp-adapter" ]; then
      add_step "pi-mcp-adapter" "installed" "installed-via-pi" "" ""
      log "${C_GRN}✓ pi-mcp-adapter 安装成功${C_NC}"
    else
      if [ "$MODE" = "check" ]; then
        add_step "pi-mcp-adapter" "failed" "not-ready" "" "pi-mcp-adapter 未就绪（check 模式未安装）"
      else
        add_step "pi-mcp-adapter" "failed" "install-attempted" "" "pi-mcp-adapter 安装失败；可手动执行 pi install npm:pi-mcp-adapter"
      fi
      handle_failure "pi-mcp-adapter" "安装后复验失败"
    fi
  fi
}

# --- 升级（opt-in）---
# 仅在 UPGRADE=1 时调用。范围：ast-grep/codegraph/openspec（npm 系）+ pi-mcp-adapter（经 pi update）+ uv 本体。
# 不含 uvx 临时包、playwright-cli。以当前源 latest 为准，不跨源比对。

# 规范化版本号为可比较的三段数字（取首个形如 x.y.z 的子串）
_norm_ver() { printf '%s' "$1" | sed -n 's/.*\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -n1; }

# 版本比较：返回 0 表示 $1 < $2（落后需升级），否则非 0。
# 纯 bash 三段数字比较：不依赖 GNU 专属版本排序选项（BSD/mac sort 无此选项，曾致 mac 上静默判为不落后）。
_ver_lt() {
  _a="$(_norm_ver "$1")"; _b="$(_norm_ver "$2")"
  [ -n "$_a" ] && [ -n "$_b" ] || return 1
  [ "$_a" = "$_b" ] && return 1
  _a1="${_a%%.*}"; _ar="${_a#*.}"; _a2="${_ar%%.*}"; _a3="${_ar#*.}"
  _b1="${_b%%.*}"; _br="${_b#*.}"; _b2="${_br%%.*}"; _b3="${_br#*.}"
  # 空段兜底为 0；10# 强制十进制，避免前导零被当八进制
  [ -n "$_a1" ] || _a1=0; [ -n "$_a2" ] || _a2=0; [ -n "$_a3" ] || _a3=0
  [ -n "$_b1" ] || _b1=0; [ -n "$_b2" ] || _b2=0; [ -n "$_b3" ] || _b3=0
  _a1=$((10#$_a1)); _a2=$((10#$_a2)); _a3=$((10#$_a3))
  _b1=$((10#$_b1)); _b2=$((10#$_b2)); _b3=$((10#$_b3))
  [ "$_a1" -lt "$_b1" ] && return 0; [ "$_a1" -gt "$_b1" ] && return 1
  [ "$_a2" -lt "$_b2" ] && return 0; [ "$_a2" -gt "$_b2" ] && return 1
  [ "$_a3" -lt "$_b3" ] && return 0
  return 1
}

# 查询 npm 包当前源 latest 版本
npm_latest() {
  npm view "$1" version "$(npm_registry_args)" 2>/dev/null | head -n1 | tr -d '\r'
}

# 升级某个 npm 工具：<显示名> <包名> <探测命令...>
upgrade_npm_tool() {
  _name="$1"; _pkg="$2"; shift 2
  _pkgver=""; _npm_root=""   # npm 全局包版本与全局根：仅作升级失败时的诊断佐证
  _cur="$(probe_version "$@")" || return 0   # 未安装则跳过升级（安装归 do_*）
  _lat="$(npm_latest "$_pkg")"
  [ -n "$_lat" ] || { log "${C_YEL}⚠️  $_name 无法查询 latest，跳过升级${C_NC}"; return 0; }
  if _ver_lt "$_cur" "$_lat"; then
    log "${C_YEL}⬆️  升级 ${_name}：$_cur → ${_lat}（来源 ${CADENCE_NPM_REGISTRY}）${C_NC}"
    if npm install -g "$_pkg@latest" "$(npm_registry_args)" >/dev/null 2>&1; then
      _new="$(probe_version "$@")"
      # 校验升级结果：版本非空且已追到 latest 才记 upgraded
      if [ -n "$_new" ] && ! _ver_lt "$_new" "$_lat"; then
        remove_step "$_name"   # 替换 do_* 已加的 ready 项，保证 steps[] 中同名仅一项
        add_step "$_name" "upgraded" "upgraded" "$_new" "from=$_cur to=$_new source=$CADENCE_NPM_REGISTRY"
        return 2   # 返回 2 表示已升级
      fi
      # npm 安装成功但探针仍落后 latest：只记录 npm 全局包版本作为诊断佐证。
      # 探针已按 PATH 可执行文件解析（见 probe_version），它落后即用户实际调用的 CLI 仍落后，
      # 因此不得据此判升级成功——失败判定保持不变，仅在失败时给出前缀/PATH 不一致的线索。
      _npm_root="$(npm root -g 2>/dev/null)" || _npm_root=""
      [ -z "$_npm_root" ] || _pkgver="$(_pkg_json_version "$_npm_root/$_pkg/package.json")"
    fi
    # 升级失败：记录 failed，不谎报 upgraded；失败计数与阶段摘要由升级阶段统一归口。
    _new="$(probe_version "$@")"
    remove_step "$_name"
    add_step "$_name" "failed" "upgrade-failed" "$_new" "升级 $_lat 失败，当前 ${_new:-未知}"
    if [ -n "$_pkgver" ] && ! _ver_lt "$_pkgver" "$_lat"; then
      add_warning "UPGRADE_PATH_MISMATCH" "$_name 的 npm 全局包已是 $_pkgver（latest $_lat），但探针仍报 ${_new:-未知}；可能存在 npm 全局前缀与 PATH 不一致，或探针链路被 shell 函数/内建遮蔽" "$_npm_root/$_pkg/package.json"
    fi
    handle_failure "$_name" "$_name: $_lat → ${_new:-未知}"
    return 1
  fi
  return 0
}

# 升级 uv 本体
upgrade_uv() {
  _cur="$(probe_version uv --version)" || return 0
  # uv_index_env 刻意分词（见其定义处注释）
# shellcheck disable=SC2046
  _lat="$(env $(uv_index_env) pip index versions uv 2>/dev/null | sed -n 's/.*(\([0-9][^)]*\)).*/\1/p' | head -n1)"
  [ -n "$_lat" ] || { log "${C_YEL}⚠️  uv 无法查询 latest，跳过升级${C_NC}"; return 0; }
  if _ver_lt "$_cur" "$_lat"; then
    log "${C_YEL}⬆️  升级 uv：$_cur → ${_lat}（来源 ${CADENCE_PY_INDEX}）${C_NC}"
    # uv_index_env 刻意分词（见其定义处注释）
# shellcheck disable=SC2046
    if env $(uv_index_env) pip install -U uv >/dev/null 2>&1; then
      _new="$(probe_version uv --version)"
      # 校验升级结果：版本非空且已追到 latest 才记 upgraded
      if [ -n "$_new" ] && ! _ver_lt "$_new" "$_lat"; then
        remove_step "uv"
        add_step "uv" "upgraded" "upgraded" "$_new" "from=$_cur to=$_new source=$CADENCE_PY_INDEX"
        return 2
      fi
    fi
    # 升级失败：记录 failed，不谎报 upgraded；失败计数与阶段摘要由升级阶段统一归口。
    _new="$(probe_version uv --version)"
    remove_step "uv"
    add_step "uv" "failed" "upgrade-failed" "$_new" "升级 $_lat 失败，当前 ${_new:-未知}"
    handle_failure "uv" "uv: $_lat → ${_new:-未知}"
    return 1
  fi
  return 0
}

# 读取 package.json 的 "version"（不依赖 jq）。
_pkg_json_version() {
  sed -n 's/^[[:space:]]*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$1" 2>/dev/null | head -n1
}

# 升级 pi-mcp-adapter：交给 pi 自己的更新机制（pi update <源>），不绕过 pi 直接改它的 npm 目录。
# 未安装则跳过（安装归 do_pi_mcp_adapter）；固定版本写法（npm:pi-mcp-adapter@x.y.z）是用户的有意选择，
# pi update 本身也会跳过，这里同样不动。npm_config_registry 让 pi 内部的 npm 走当前 mirror。
upgrade_pi_mcp_adapter() {
  command -v pi >/dev/null 2>&1 || return 0
  _pa_list="$(pi list 2>/dev/null)"
  _pa_dir="$HOME/.pi/agent/npm/node_modules/pi-mcp-adapter"
  case "$_pa_list" in
    *pi-mcp-adapter*) ;;
    *) [ -d "$_pa_dir" ] || return 0 ;;
  esac
  # 优先用 `pi list` 给出的真实安装目录（紧跟包名的缩进路径行）。
  _pa_listed="$(printf '%s\n' "$_pa_list" | awk '/pi-mcp-adapter/ {f=1; next} f && /^[[:space:]]+\// {sub(/^[[:space:]]+/, ""); print; exit} f {exit}')"
  [ -z "$_pa_listed" ] || _pa_dir="$_pa_listed"
  case "$_pa_list" in
    *pi-mcp-adapter@*)
      log "${C_BLU}ℹ️  pi-mcp-adapter 已固定版本，跳过升级${C_NC}"
      return 0 ;;
  esac
  _cur="$(_pkg_json_version "$_pa_dir/package.json")"
  [ -n "$_cur" ] || { log "${C_YEL}⚠️  pi-mcp-adapter 无法读取已装版本，跳过升级${C_NC}"; return 0; }
  _lat="$(npm_latest "pi-mcp-adapter")"
  [ -n "$_lat" ] || { log "${C_YEL}⚠️  pi-mcp-adapter 无法查询 latest，跳过升级${C_NC}"; return 0; }
  _ver_lt "$_cur" "$_lat" || return 0
  log "${C_YEL}⬆️  升级 pi-mcp-adapter：$_cur → ${_lat}（来源 ${CADENCE_NPM_REGISTRY}）${C_NC}"
  run_with_timeout 180 env "npm_config_registry=$CADENCE_NPM_REGISTRY" \
    pi update npm:pi-mcp-adapter --no-approve </dev/null >/dev/null 2>&1
  _new="$(_pkg_json_version "$_pa_dir/package.json")"
  # 校验升级结果：版本非空且已追到 latest 才记 upgraded
  if [ -n "$_new" ] && ! _ver_lt "$_new" "$_lat"; then
    remove_step "pi-mcp-adapter"
    add_step "pi-mcp-adapter" "upgraded" "upgraded" "$_new" "from=$_cur to=$_new source=$CADENCE_NPM_REGISTRY"
    return 2
  fi
  remove_step "pi-mcp-adapter"
  add_step "pi-mcp-adapter" "failed" "upgrade-failed" "$_new" "升级 $_lat 失败，当前 ${_new:-未知}"
  handle_failure "pi-mcp-adapter" "pi-mcp-adapter: $_lat → ${_new:-未知}"
  return 1
}

# 升级阶段：按序调用五个升级目标，按 helper 返回码维护阶段计数与失败摘要。
# helper 返回码：2=成功升级、0=无需升级、其它非零=升级失败。
# 计数口径：updated=成功升级的目标数、skipped=无需升级的目标数、failures=失败的目标数；
# failures 由本函数自维护（不复用 FAILED_COUNT），阶段摘要为各失败工具摘要的连接。
do_upgrade_phase() {
  local _up_attempted=0
  local _up_failures=0
  local _up_summary=""
  local _up_rc=0
  local _up_target=""
  for _up_target in ast-grep codegraph openspec pi-mcp-adapter uv; do
    _upgrade_target "$_up_target"
    _up_rc=$?
    _up_attempted=$((_up_attempted + 1))
    case "$_up_rc" in
      2) PHASE_CURRENT_UPDATED=$((PHASE_CURRENT_UPDATED + 1)) ;;
      0) PHASE_CURRENT_SKIPPED=$((PHASE_CURRENT_SKIPPED + 1)) ;;
      *)
        _up_failures=$((_up_failures + 1))
        # helper 失败时已把本工具摘要写入 PHASE_CURRENT_ERROR；此处收集成阶段摘要。
        if [ -n "$_up_summary" ]; then _up_summary="${_up_summary}; "; fi
        _up_summary="${_up_summary}${PHASE_CURRENT_ERROR}"
        # no-interrupt 模式首个失败即返回：剩余目标不再调用，也不计入任何计数。
        [ "$NO_INTERRUPT" = "1" ] && break
        ;;
    esac
  done
  log "${C_BLU}⬆️  升级目标 ${_up_attempted} 个：已升级 ${PHASE_CURRENT_UPDATED}、无需升级 ${PHASE_CURRENT_SKIPPED}、失败 ${_up_failures}${C_NC}"
  if [ "$_up_failures" -gt 0 ]; then
    PHASE_CURRENT_ERROR="$_up_summary"
  fi
  if [ "$PHASE_CURRENT_UPDATED" -gt 0 ]; then
    PHASE_CURRENT_ACTION="upgrade-tools"
  else
    PHASE_CURRENT_ACTION="upgrade-checked"
  fi
  [ "$_up_failures" -eq 0 ]
}

# 调用单个升级目标：把目标名映射到对应 helper，返回 helper 的返回码。
_upgrade_target() {
  case "$1" in
    ast-grep) upgrade_npm_tool "ast-grep" "@ast-grep/cli" ast-grep --version ;;
    codegraph) upgrade_npm_tool "codegraph" "@colbymchenry/codegraph" codegraph_cli version ;;
    openspec) upgrade_npm_tool "openspec" "@fission-ai/openspec" openspec --version ;;
    pi-mcp-adapter) upgrade_pi_mcp_adapter ;;
    uv) upgrade_uv ;;
  esac
}

# --- 主流程：固定五阶段顺序；required phase 统一实施 no-interrupt 屏障 ---
# 中止收尾的计划表：收尾器按此顺序补写未执行阶段；升级模式的 upgrade 阶段插在 base-tools 之后。
if [ "$UPGRADE" = "1" ]; then
  PHASE_PLAN="base-tools upgrade openspec superpowers-git superpowers-links verify"
else
  PHASE_PLAN="base-tools openspec superpowers-git superpowers-links verify"
fi
PHASE_PLAN_READY=1
run_required_phase "base-tools" do_base_tools || exit $?
# 升级钩子：仅 UPGRADE=1 时执行；仅升级已 ready 的工具。
# 前置于 openspec phase：投影布局随 CLI 版本变化（如 openspec 1.7.0 写 .codex/skills，
# 1.13.0 写 .agents/skills），必须先升级到新版 CLI 再执行 init/update 与四端校验；
# 否则 --no-interrupt 下 phase 失败先于升级发生，--upgrade 永不可达（自愈死锁）。
if [ "$UPGRADE" = "1" ]; then
  log "${C_BLU}⬆️  升级模式（来源：当前 mirror）${C_NC}"
  run_required_phase "upgrade" do_upgrade_phase || exit $?
fi
run_required_phase "openspec" do_openspec_phase || exit $?
run_required_phase "superpowers-git" do_superpowers_git_phase || exit $?
run_required_phase "superpowers-links" do_superpowers_links_phase || exit $?
run_required_phase "verify" do_verify_phase || exit $?

if [ "$NO_INTERRUPT" = "1" ] && [ "$FAILED_COUNT" -gt 0 ]; then
  exit 1
fi
emit_report 0
exit 0
