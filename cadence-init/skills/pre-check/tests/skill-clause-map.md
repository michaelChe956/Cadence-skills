# pre-check 条款对账表

| 条款 ID | 约束 | 测试/证据 | 状态 |
|---|---|---|---|
| PC-REPORT-01 | 五阶段固定顺序为 `base-tools,openspec,superpowers-git,superpowers-links,verify`；`--upgrade` 时在 `base-tools` 与 `openspec` 之间插入条件阶段 `upgrade` | `TestPhaseReport.test_check_has_five_timed_phases_and_legacy_steps`、`TestUpgradePhaseContract.test_all_targets_current_gives_skipped_upgrade_checked` | Task 5 Step 3（中止语义） |
| PC-REPORT-02 | phase 含非负整数 `duration_ms` 与计数项 | 同上 | Task 1 Step 1 |
| PC-REPORT-03 | `steps[]` 保留五个旧字段，顶层保留 `hints` | 同上 | Task 1 Step 1 |
| PC-REPORT-04 | stdout 只输出一份 JSON | `test_pre_check.py` 报告解析 | Task 1 Step 1 |

| PC-OS-01 | 检测四端 OpenSpec 投影，并按 `claude→codex→pi→kimi` 顺序形成缺失列表 | `TestOpenSpecPhase.test_only_missing_pi_kimi_are_initialized` | Task 2 Step 2 |
| PC-OS-02 | OpenSpec 仅初始化缺失客户端，`init --tools` 参数精确为缺失列表 | `TestOpenSpecPhase.test_only_missing_pi_kimi_are_initialized` | Task 2 Step 1/3 |
| PC-OS-03 | 部分缺失时最多执行一次 `openspec update`，并复核四端投影数量/路径 | `TestOpenSpecPhase.test_only_missing_pi_kimi_are_initialized` | Task 2 Step 3 |
| PC-OS-04 | 四端齐全时 run 模式仅执行一次 update、不执行 init；check 模式仅只读复核；无变化时 phase 记 skipped、updated=0、skipped=4 | `TestOpenSpecPhase.test_ready_projection_updates_without_init`, `TestOpenSpecPhase.test_ready_projection_check_mode_stays_readonly` | Task 2 Step 3/4 |
| PC-OS-05 | Claude/Codex 就绪投影内容保持不变 | `TestOpenSpecPhase.test_ready_projection_content_unchanged` | Task 2 Step 4 |
| PC-OS-06 | Pi/Kimi 投影数量不满足 sentinel 时 phase failed 且 conflicts 非零 | `TestOpenSpecPhase.test_wrong_pi_count_fails` | Task 2 Step 2/4 |
| PC-PROJ-01 | 执行 OpenSpec 外部命令前对投影集合（`.claude/commands/opsx/`、各端 `openspec-*` skill、`.pi/prompts/opsx-*.md`）取只读哈希快照，命令结束后重新比较 | `test_projection_guard.py::test_overwritten_user_edit_is_archived_and_reported` | Task 6 |
| PC-PROJ-02 | 被外部命令改写或删除的既有投影文件，改前内容归档到 `cadence/legacy/<14位时间戳>/<相对路径>`，并在 `warnings[]` 报 `EXTERNAL_PROJECTION_USER_EDIT_OVERWRITTEN`（含 `path`/`archive`），同时在 `backups[]` 记录归档 | `test_overwritten_user_edit_is_archived_and_reported`, `test_overwritten_nested_skill_projection_is_archived` | Task 6 |
| PC-PROJ-03 | 投影内容未变化时零归档、零警告；`check` 模式不触发保护逻辑 | `test_unchanged_projection_creates_no_archive`, `test_no_overwrite_creates_no_archive`, `test_check_mode_does_not_run_guard` | Task 6 |
| PC-PROJ-04 | 保护逻辑自身失败只记录 `PROJECTION_GUARD_FAILED`，不阻断 phase 与退出码 | `test_guard_failure_does_not_block_precheck` | Task 6 |
| PC-GIT-01 | Superpowers 来源目录必须是 Git work tree；非 Git 立即失败，不做本地兜底 | `TestSuperpowersGitPhase.test_non_git_source_fails_without_local_fallback` | Task 3 |
| PC-GIT-02 | 候选在脚本内逐项解析，最多 3 项；clone 失败逐候选报告并清理临时目录 | `test_all_clone_candidates_fail_cleans_temp` | Task 3 |
| PC-GIT-03 | zsh 外层执行时每个候选保持独立 argv，不发生字符串拼接 | `test_candidates_are_each_argv_element_under_zsh` | Task 3 |
| PC-GIT-04 | Git 单候选超时返回结构化 124，失败不产生写入 | `test_single_candidate_timeout_is_structured` | Task 3 |
| PC-GIT-05 | 已有仓库使用 fetch + pull --ff-only；revision 不变记 skipped，并报告 Git 元数据 | `test_fetch_pull_revision_idempotence_and_metadata` | Task 3 |
| PC-GIT-06 | 当前 origin 命中第二候选时不重写 origin | `test_origin_matching_second_candidate_is_not_rewritten` | Task 3 |
| PC-GIT-07 | 连续延迟候选消耗 phase 预算，耗尽后停止并报告 phase-timeout | `test_delayed_candidates_consume_budget_and_stop_after_exhaustion` | Task 3 |
| PC-LINK-01 | Superpowers 源条目动态枚举，四层按源条目同步且报告逐层计数 | `TestSuperpowersLinks.test_correct_links_all_skipped_and_report_is_dynamic` | Task 4 |
| PC-LINK-02 | 直连源和经 `.agents/skills` 中转链均按解析后最终绝对目标判定 correct/skipped | `TestSuperpowersLinks.test_direct_and_layered_topologies_are_both_skipped` | Task 4 |
| PC-LINK-03 | 正确链幂等重跑零写入，非 Superpowers 条目不触碰 | `test_correct_links_are_skipped_and_non_superpowers_survives` | Task 4 |
| PC-LINK-04 | 非软链冲突普通模式 warning/skip 保留原内容；no-interrupt 备份后创建并验证 | `test_non_symlink_conflict_normal_warns_and_preserves`, `test_non_symlink_conflict_no_interrupt_backups_then_verifies` | Task 4 |
| PC-LINK-05 | no-interrupt 软链恢复链失败返回 failed 且保留备份；pi 层非目标缺失不影响 Superpowers phase | `test_no_interrupt_link_failure_fails_phase`, `test_pi_missing_cadence_entry_does_not_fail_superpowers` | Task 4 |
| PC-VERIFY-01 | verify 只读复核 OpenSpec、Git 字段及四层 Superpowers 链接，错误同时落入 `VERIFY_ERROR`/phase.error | `TestFailureFastReturn.test_verify_error_is_reported` | Task 5 |
| PC-FAIL-01 | no-interrupt phase 失败立即 emit failed，阻止下游写入；普通模式将失败 phase 记为 partial 并继续 | `test_base_tool_failure_does_not_write_downstream`, `test_normal_mode_records_partial_and_continues` | Task 5 |
| PC-FAIL-02 | 未请求 Playwright 时不安装、不写入规则或 skill 目录 | `test_playwright_not_requested_writes_nothing` | Task 5 |
| PC-FAIL-03 | 中止可审计：abort cause 三档（`upstream-failed:<phase>` / `signal:<SIG>` / `unexpected-exit:rc=<n>`）；信号中断时 in-flight 阶段以 `result=failed` + `error=interrupted:<SIG>` 的九字段条目收尾（不带 `reason` 与阶段专属字段）；模型侧呈现须提示可能存在部分写入 | `TestFinalizeAbort.test_upstream_failed_reason_uses_abort_phase`、`TestFinalizeAbort.test_signal_closes_inflight_phase_with_terminal_entry`、`TestFinalizeAbort.test_fallback_boundary_writes_not_run_with_unexpected_exit_reason`、`TestSkillContract.test_presents_interrupted_inflight_entry` | Task 5 Step 3（中止语义） |
| PC-UPG-01 | 升级 phase 计数与 `steps[]` 逐工具项一致：`updated` + `skipped` + （`steps[]` 中 `action=upgrade-failed` 的条目数）= 实际尝试的目标数；失败摘要落在 phase `error`；未被调用的目标不得计入任何计数 | `TestUpgradePhaseContract.test_normal_mode_upgrade_success_counts_sum_to_five`、`TestUpgradePhaseContract.test_normal_mode_upgrade_failure_is_partial_and_continues`、`TestUpgradePhaseContract.test_first_upgrade_target_failure_aborts_without_fake_skips` | Task 5 Step 3（中止语义） |
| PC-REPORT-05 | 独占 report 在 success/failure/timeout 路径捕获后由 trap 清理 | `helpers/report-cleanup.sh`；三路径生命周期测试 | Task 5 |
| PC-REPORT-06 | 中止时计划内未执行阶段显式写入 `result=not-run` 条目（`action=not-run`、`duration_ms=0`、四项计数为 0、`error=null`、带 `reason`、不带阶段专属字段） | `TestFinalizeAbort.test_not_run_entry_field_contract`、`TestFailureFastReturn.test_base_tool_failure_does_not_write_downstream` | Task 5 Step 3（中止语义） |
| PC-REPORT-07 | 条件阶段 `upgrade` 仅在 `--upgrade` 时出现且位于 `base-tools` 与 `openspec` 之间；`action` 为 `upgrade-tools`（有升级成功）或 `upgrade-checked`（无需升级），`updated`/`skipped` 分别为成功升级与无需升级的目标数 | `TestUpgradePhaseContract.test_all_targets_current_gives_skipped_upgrade_checked`、`TestUpgradePhaseContract.test_normal_mode_upgrade_success_counts_sum_to_five` | Task 5 Step 3（中止语义） |

## PC-SKILL 三步契约对账

| 条款 ID | 约束 | 测试/证据 | 状态 |
|---|---|---|---|
| PC-SKILL-01 | 步骤 1：定位 skill 目录与绝对脚本路径，不复制脚本或切换到 skill 目录 | `TestSkillContract.test_has_three_step_contract`、SKILL.md 执行契约 | Task 6 |
| PC-SKILL-02 | 步骤 2：在项目根一次调用 `run`/`check`，读取脚本 stdout JSON | `TestSkillContract.test_has_three_step_contract`、脚本 smoke | Task 6 |
| PC-SKILL-03 | 步骤 3：读取 `overall`、`steps[]`、五项 `phases[]`（`--upgrade` 时多一项 `upgrade`）并按报告呈现；`not-run` 呈现为「该阶段未执行」并给出 `reason`，不得呈现为已跳过或无变更；失败按模式停止 | `TestSkillContract.test_has_three_step_contract`、`TestSkillContract.test_presents_not_run_and_conditional_upgrade`、phase 测试 | Task 5 Step 3（中止语义） |
| PC-SKILL-04 | `unsupported` 明确转人工处理，不回退模型自由编排 | `TestSkillContract.test_keeps_boundaries`、SKILL.md 失败处理 | Task 6 |
| PC-SKILL-05 | Playwright 仅用户明确要求时 opt-in，未要求不安装、不写入 | `TestSkillContract.test_keeps_boundaries`、`test_playwright_not_requested_writes_nothing` | Task 6 |
| PC-SKILL-06 | API Key 仅保留 `your_zhipu_api_key`/`your_minimax_api_key` 占位符，不收集真实密钥 | `TestSkillContract.test_keeps_boundaries`、SKILL.md 安全提醒 | Task 6 |
| PC-SKILL-07 | 软链拓扑解析后最终等价：现网直连源路径、兼容中转链均可视为有效拓扑 | `TestSuperpowersLinks.test_direct_and_layered_topologies_are_both_skipped`、SKILL.md 边界说明 | Task 6 |

### 旧文案残留处置

完成策略表（旧 41-47 行）及模型临场编程描述已删除，改以 `phases[]`/`overall` 口径说明。

### 旧章节残留处置

旧增量运行说明（旧 110-128 行）、dot 图（旧 86-101 行及 130-158 行）和快速参考表（旧 160-170 行）均删除；当前正文只保留三步契约与五个固定 phase + `--upgrade` 条件 phase 的报告边界。

### 边界与静态检查

禁用旧命令、heredoc、流程图和现场编排提示；保留 `no-interrupt`、普通模式失败语义、Playwright opt-in、API Key 占位符和 `unsupported` 人工 fallback。


当前实现已落地五项 `phases[]`（`--upgrade` 时多一项条件阶段 `upgrade`），pre-check 目录 Python 测试全绿；Task 8 注册 10 条固定编号负向 fixture 矩阵。

> 偏差裁决：brief 的失败快返模板将 #7 列入失败编号，但设计 §4.2/§7.1 与 T4 专属测试规定 no-interrupt 非软链冲突应备份→创建→验证并成功；因此矩阵失败快返编号按 (1,3,4,5)，#7 仍保留注册及专属测试。
