# ResearchLab 交接记录 · 2026-12-31

## 1. 任务目标与验收口径

在 OpenCode 的独立 `ResearchLab/` 项目接入 Ichnia，为约 60 篇 dSERS PDF 及配套 Markdown 提供按原文追溯、统计绑定、分批综合和长期复查；验收要求错引和无效增量被拒、旧版及反证可回读、复查预算可恢复、普通开发目录不受影响。模型验收仅用本地 `qwen4-35b-a3b-gsq-rco-iq3_xxs:xhigh`，OpenCode 引用为 `magpie/group/local-origin-qwen4-35b-a3b#xhigh`。

## 2. 已完成改动

以下路径均相对工作区根目录。`Ichnia/`、`opencode/` 源码及 OpenCode 全局配置均未修改。

### 最新增量（2026-12-31，接手基线 `0acada9`）

接手时 `master` 与 `origin/master` 一致。本次提交包含原有修改以及新增的 `ResearchLab/validation_review.py`。以下路径相对 `ResearchLab/`。各次真实模型结果、失败与重放分别见 [VALIDATION.md](ResearchLab/VALIDATION.md)。历史段的 Git 状态和待办仅适用于当时。

- `measurements.py`、`bridge.py` 区分统计标签错填、缺失和被其他字段占用，返回固定分类；明确的 SD/SE 判定不再受后文列举缺失实验条件的“或”影响。`validation_fixtures.py` 改正“不等式”标题引起的换算误判，核对紧凑页逐字段还原。`.opencode/agents/research.md` 补充用户明确限制终答时的引文格式。
- `validation_history.py` 核对三版变化、单行引文和六行终答，拆分跨日现场保存与校验，新增默认窗口两批长输入和压缩后回读顺序验收。`validate_local.py` 记录跨压缩用量、固定分类及辅助生成用量，新增场景见 README。`validation_review.py` 验证受控统计错误修复、候选选择及专用 OpenCode 服务中断后原命令恢复。故障注入限隔离副本。
- `test_bridge.py`、`test_plugin.mjs` 增加虚构回归，`README.md`、`VALIDATION.md` 和本文件同步。本轮相关问题 #38–#46。跨日虚构现场 `local-acceptance-overnight/` 已由 Git 忽略；不得清理、覆盖、移动或加入版本控制。

### 历史增量（2026-12-31，接手基线 `f756a2f`，已包含在 `0acada9`）

接手时 HEAD、`origin/master` 和 GitHub `master` 均为 `f756a2fd7869e6ac58da53ee409e47042513d8c0`，工作区干净，已包含 `ResearchLab/validation_history.py` 及上一轮全部改动。下方各历史段的 Git 状态只适用于当时。本轮修改如下：

- `ResearchLab/measurements.py` 的 `opposing_links`、`opposing_ids` 及 `ResearchLab/bridge.py` 的 `version_changes`、`process`：逐个条件或候选核对反证关联。部分撤回也须记录编号和理由，在变化页显示 `opposing_link`（#35）。
- `ResearchLab/.opencode/plugins/ichnia.js` 的 `readVersion` 保留被裁剪前接触过的版本，已裁剪的回执不能授权；同版完整重读仍可恢复（#36）。`deepReview` 结束时保存最终决策。`ResearchLab/bridge.py` 的 `validate_review_progress` 校验已保存的审查结论、轮次、选择次数和入选资格，记录选中编号、后备标记和文本摘要。`ResearchLab/validate_local.py` 的 `check_review_journal` 复核完成态与回执（#37）。
- `ResearchLab/test_bridge.py`、`ResearchLab/test_plugin.mjs` 先复现再验证上述修复。`ResearchLab/README.md`、`ResearchLab/VALIDATION.md` 和根目录 `HANDOFF.md` 同步。新增脱敏 Issue #35–#38。#38 是本次无提示真实对照失败，待定位。没有改上游、全局设置、模型、`.agents/` 或已有研究数据库。

### 历史增量（2026-12-31，基线 `7787308`，现已包含在 `f756a2f`）

接手时 HEAD、`origin/master` 和 GitHub `master` 一致，保留全部 12 个原有修改与 `.agents/`。本轮另修改 `ResearchLab/validate_local.py`，新增未跟踪 **`ResearchLab/validation_history.py`**，勿漏掉。当前模型验收已结束，无本轮残留进程。以下路径相对 `ResearchLab/`。

- `validate_local.py`：`toggle_assay_hints`、`project_digest`、`assay_series`、`assay_pair` 固定两份隔离项目，只隐藏对照组的字段提示；`failure_signals` 输出脱敏的请求失败分类；加 `--assay-pair`、`--history-synth`。`validation_fixtures.py`：`revision_signals` 识别紧跟等式的编号，排除更多否定，`check_assays` 严格核对状态行和来源标签，输出逐项角色与字段诊断。新建脱敏 Issue #33、#34，换算仍归 #29。
- `validation_history.py`：`seed` 导入两版虚构记录，`check_turn`、`check_revision`、`check_history`、`exercise` 验三次启动、撤回错误反证、历史证据及用户约束。`bridge.py` 的 `comparison_page`、`process` 和 `.opencode/plugins/ichnia.js` 的 `research_recall` 增加可选 `comparison_compact`，只合并本页共同字段，默认行为保持不变。`benchmark_local.py` 核对六页逐字段还原和回执大小。
- `test_bridge.py`、`test_plugin.mjs` 增补上述回归。`README.md`、`VALIDATION.md`、根目录 `HANDOFF.md` 同步说明。其余继承的测量校验、智能体说明与复查续跑命令保留。上游目录、用户研究数据库和全局设置未改。

### 历史增量（2026-12-30，接手基线 `7787308`，本轮未提交、未推送）

接手时 `master` 与远端 `master` 一致，工作区干净。以下路径相对 `ResearchLab/`。保留本轮修改，旧交接中的 Git 状态只适用于各自当时。验收材料均为虚构数据，临时副本已移除，模型任务已结束。

- `validation_fixtures.py`：`revision_signals` 分开核对等式、阈值和修订理由，排除复合单位、负数、否定、问句和孤立标签；`assay_prompt` 规定两个批次的引文及标签格式，`check_assays` 增补无正文诊断。`measurements.py`：`TABLE_LABEL` 供提示、`validate` 共用，已识别的指标列不允许将括号单位重复写入指标名。
- `bridge.py`：`version_changes`、`process` 提供相邻快照的有界只读变化页，单列反证身份；`review_packet` 在 `resume_only` 时禁止新建请求。`.opencode/plugins/ichnia.js`：`readVersion` 隔离混版变更页；`repairProblem` 明确一次纠正时双引号边界；`interruptedReview`、`installReview` 仅在紧邻的中断复查中续用原命令 ID 和累计预算。`.opencode/commands/research-review-deep.md`、`.opencode/agents/research.md`：显式 `/research-review-deep 续跑` 和变更页用法。
- `test_bridge.py`、`test_plugin.mjs`：补充正反例和中断恢复。`benchmark_local.py`：重组并核对两版快照，实测单页变化与全量读回开销。`README.md`、`VALIDATION.md` 及根目录 `HANDOFF.md` 同步边界、指纹和结果。新建脱敏 Issue #29、#30、#31、#32；双引号已有 #14。

### 历史增量（接手基线 `a65ab2f`，已包含在 `7787308`）

接手时 `master`、`origin/master` 和 GitHub 的 `master` 一致，工作区干净。以下相对 `ResearchLab/`；保留全部修改和未跟踪文件。最新结果优先看第 3 节开头与 [VALIDATION.md](ResearchLab/VALIDATION.md)，接续看第 4 节。

- `validation_fixtures.py`（新增未跟踪，勿漏掉）：`write_assays`、`assay_key`、`check_assays`、`revision_signals` 实现两批虚构 PDF、表格、统计句及反例的独立答案核验；`seed_pages`、`check_pages` 预置 60 条，核对六页、E47、整版分段和唯一完整引文。验收模块不复制进模型项目。
- `validate_local.py`：`prepare`、`run`、`report`、`main` 增加 `--assay-synth`、`--assay-control`、`--comparison-synth`，记录启动时原文件及插桩后项目指纹，对照 CLI 终答和 idle 摘要、实际原问题，拒绝 Windows 批处理多行参数。`stats_labels`、`stats_gaps` 区分虚构统计题的肯定、倒装、否定、问句和错答。
- `bridge.py`：`interpretation_signals` 扩展明确的 SD/SE 颠倒检查；`review_packet`、`process` 的 `review_checkpoint` 绑定原问题摘要，防止覆盖或删除候选。`.opencode/plugins/ichnia.js` 的 `deepReview` 对恢复的候选重新审计，预算不变。
- `test_bridge.py` 增补正反例，`README.md`、`VALIDATION.md` 和根目录 `HANDOFF.md` 同步说明。已开脱敏 [#27](https://github.com/ID-VerNe/opencode-research-harness/issues/27)、[#28](https://github.com/ID-VerNe/opencode-research-harness/issues/28)。

### 历史增量（接手基线 `451a92c`，已包含在 `a65ab2f`）

接手时 `master`、`origin/master` 和 GitHub `master` 一致，工作区干净。`.agents/AGENTS.md` 和 `.agents/skills/session-handoff/SKILL.md` 已由本地 `.git/info/exclude` 忽略，保持原样。以本节、第 3 节开头、第 4 节和 [最新验证记录](ResearchLab/VALIDATION.md) 为准，旧记录中的待办与 Git 状态只适用于当时。

- `ResearchLab/measurements.py`：`assay_fields`、`replicate_label`、`table_conditions`、`field_hints`、`validate` 与 schema。两种已识别的英语检测限短句按位置核对角色，表格分项核对唯一对应列和完整单元格，数量与重复类型独立取证。出现否定、混合重复类型或无明确重复短语时不能按形容词填类型。
- `ResearchLab/test_bridge.py`：先复现错绑，再增加 `test_assay_roles_and_explicit_replicates`、`test_table_roles_and_replicates_need_unique_matching_columns`。已开脱敏 [#25](https://github.com/ID-VerNe/opencode-research-harness/issues/25)、[#26](https://github.com/ID-VerNe/opencode-research-harness/issues/26)。
- `ResearchLab/README.md`、`AGENTS.md` 更新填写及验收边界；`ResearchLab/VALIDATION.md`、根目录 `HANDOFF.md` 记录启动副本、恢复成本、深度复查诊断和后续任务。

### 历史增量（接手基线 `4c237dc`，已包含在 `451a92c`）

接手时本地 `master`、`origin/master` 与 GitHub `master` 均为 `4c237dc`。以下路径相对 `ResearchLab/`。以本节、第 3 节开头和第 4 节为准，旧记录中的待办和 Git 状态仅适用于当时。

- `measurements.py`：`field_hints`、`table_conditions`、`validate` 核对部分检测限短句、表格、实验浓度、重复类型和独立的 `limit_definition`。`missing_comparison_fields`、`compare` 增补缺项、字段覆盖和 `pending_comparisons`。`ranking_contrasts` 和 `validate_local.py` 的 `ranking_basis` 保留原文写法，不凭未换算的浓度或判据写法认定有反证。见 [#22](https://github.com/ID-VerNe/opencode-research-harness/issues/22)、[#24](https://github.com/ID-VerNe/opencode-research-harness/issues/24)。
- `bridge.py`：`comparison_page`、`comparison_view`、`process` 支持 `version` + `comparison_offset` 按证据顺序只读分页；`citation_check` 提示待复核差异。`.opencode/plugins/ichnia.js` 增加分页参数，`.opencode/agents/research.md` 提示判据与分页边界。见 [#23](https://github.com/ID-VerNe/opencode-research-harness/issues/23)。
- `test_bridge.py`、`test_plugin.mjs` 覆盖浓度和判据、排名、历史排除及比较页不能授权提交。`benchmark_local.py` 增加 `--comparison`。`README.md`、`VALIDATION.md`、根目录 `HANDOFF.md` 同步使用说明、启动副本、结果与后续任务。

### 历史增量（当时 HEAD `9514e91`，现已包含在 `4c237dc`）

下列路径相对 `ResearchLab/`。保留原有修改和 `.agents/` 两份未跟踪文件。

- `bridge.py` 的 `check_comparison_updates`：已有至少两组本地文档的条件更新证据列表、增加新组时，逐组检查新 `investigated.outcome` 含该组编号和说明。配套 PDF 与 Markdown 归组，排除综述转引和重复报告。撤回反证也拒绝纯标点解释。`measurements.py` 的 `condition_differences`、`compare` 列出同一条件下不同文档的字段文字差异；`.opencode/agents/research.md` 提示原条件、编号、理由及换算要求。
- `validate_local.py` 的 `ranking_basis`、`check_synthesis` 拒绝仅单位写法不同就认定存在反例，另验配套角色和反证原研究组数。`run`、`check_large_recovery`、`seed_large_snapshot` 区分注入裁剪和新 `--platform-clip`；`--resume` 复核约束偏移、版本不变、来源数。新增启动指纹、分轮输入和复查脱敏统计。`.opencode/plugins/ichnia.js` 的 `toolResult` 拒绝平台元数据标记的裁剪回执。
- `test_bridge.py`、`test_plugin.mjs` 增加虚构回归，`README.md`、`VALIDATION.md` 和本交接单已更新。新增问题 [#20](https://github.com/ID-VerNe/opencode-research-harness/issues/20)、[#21](https://github.com/ID-VerNe/opencode-research-harness/issues/21)。

### 上次交接（2026-12-30，HEAD `9514e91`）

接手时为 `d96f6da`；收尾核对时 HEAD 已变为 `9514e91`，原先未跟踪的 `ResearchLab/pdf_typography.py` 和 `ResearchLab/test_review_process.mjs` 已纳入版本控制。本轮没有执行提交、推送或重置。`.agents/` 的两份未跟踪文件仍保留。以下路径相对 `ResearchLab/`：

- `measurements.py` 的 `recorded_value`、`missing_comparison_fields`、`opposing_ids`、`compare`：忽略未定义占位值，按作者报告列缺项编号，逐条反证按路径或配套关系归组，保留全部引用要求。`bridge.py` 的 `citation_check` 列出缺项与分组，`state_view` 在大快照索引提供 `state_sha256`。`.opencode/agents/research.md` 区分缺项、反证和同源副本。
- `.opencode/plugins/ichnia.js` 的 `toolResult`、`readVersion`、`turnState`、`read_budget`：识别裁剪，拼接按序分段并核对摘要，回执不可读后重取索引建议 6,000 字符。`test_plugin.mjs` 覆盖裁剪、等长错段及局部检索。`test_bridge.py` 覆盖同源补录、拒绝回滚、分组、分项修订诊断和大快照验收器。
- `validate_local.py` 的 `ranking_basis`、`check_synthesis`、`run`、`check_large_recovery`、`seed_large_snapshot`：增强三论文、按序重启、注入裁剪的 `--large-recovery` 和上下文峰值统计。`README.md`、`VALIDATION.md` 与根目录 `HANDOFF.md` 同步。未改上游或全局配置。

### 上轮增量（当时基线 `d96f6da`）

- `ResearchLab/bridge.py`：`citation_check` 处理空引号、`interpretation_signals` 标识转述误差类型冲突；提交时核对未绑定数字的待查编号；`remember_revision`、`revision_prompts` 关联原问题；`review_packet` 原子保存初始候选；`paper_locator` 加速定位后核对全文，`paper` 拒绝缺文件的页码请求。
- `ResearchLab/measurements.py`：近似号与复合单位边界；`compare` 的 `observation_id`、`not_recorded`、`reported_field_counts`、`opposing_records` 和 `opposing_documents`。`ResearchLab/.opencode/agents/research.md` 补充同源补录、待查编号、分段限制、条件不足和真实反例的区分。
- `ResearchLab/.opencode/plugins/ichnia.js`：`lastPromptTokens`、`researchPromptId`、`read_budget`；`deepReview` 排除明确 SD/SE 冲突、选后无有效自检者及已否决者，处理取消和原命令重入。普通轮未增加独立复查。
- `ResearchLab/validate_local.py`：`check_file_answer`、`check_pair`、`check_synthesis`、`check_synthesis_answer`、`recovery_signals`、`compare_stats`；新增 `--three-papers`、`--resume`。`ResearchLab/benchmark_local.py` 增加 `--duplicates`。
- `ResearchLab/test_bridge.py`、`ResearchLab/test_plugin.mjs`、`ResearchLab/test_review_process.mjs`（新增未跟踪）：虚构回归和插件进程中断测试。`ResearchLab/README.md`、`ResearchLab/VALIDATION.md`、`AGENTS.md`、`HANDOFF.md` 同步使用和验证边界。此前未提交文件继续保留，见下方累计清单。

### 累计文件清单

- `AGENTS.md`：工作区入口。`ResearchLab/README.md`、`ResearchLab/启动科研模式.cmd` 和 `ResearchLab/papers/demo.md`：使用说明、Windows 入口与虚构示例。
- `ResearchLab/opencode.jsonc`、`ResearchLab/.opencode/agents/research.md`、`ResearchLab/.opencode/commands/research.md`：默认 `research`，保留当前模型。研究模式只向模型展示研究工具、`websearch` 和 `question`（按可用性）。
- `ResearchLab/.opencode/plugins/ichnia.js`：`research_paper` 读材料，`websearch` 每条结果单独编号。`research_recall` 回读状态、来源或历史版本。`commit_research_state` 先核对本轮回读记录，要求 `base_version` 相符，不能用旧快照或单条来源代替。普通研究轮保持工具列表稳定，识别到“不联网”等指令时隐藏搜索。
- `ResearchLab/.opencode/commands/research-check.md`：回答后立即执行 `/research-check`，调用 `research_recall({"check_last_answer":true})`。插件从 `ctx.session.context` 取上一轮实际回答与提交后单独回读的版本，避免模型自行重写待检文本。上下文缺失、版本不明或有多个不同的回读版本时返回 `unavailable`。
- `ResearchLab/bridge.py`：按会话打开 SQLite；使用 Ichnia 的 `research_state.validate` 和 `state_delta.merge`，额外要求非空引文及精确匹配的 URL、位置。`citation_check` 检查 `[E1]` 和中英文双引号紧跟编号的引文，区分检索片段。草稿含带括号编号时一并检查，失败整次回滚。复核已发回答只读当时版本，不增加新版本。
- `ResearchLab/requirements.txt`、`ResearchLab/test_bridge.py`、`ResearchLab/test_plugin.mjs`、`ResearchLab/.gitignore`：固定直接依赖、桥接和插件离线测试、排除私有材料与研究记录。插件测试在临时目录调用真实 uv 桥接器，OpenCode 上下文用虚构记录。
- `ResearchLab/pdf_typography.py`、`ResearchLab/measurements.py`：同页字形与版面核对、公式及单位边界、`field_hints`、配套写法差异和 `matching_reports`。`ResearchLab/know_layer.py`、`ResearchLab/prep_papers.py`：目标段落与索引、离线边界。`ResearchLab/benchmark_local.py`：合成大库与 `--startup`。
- `ResearchLab/.opencode/commands/research-review-deep.md`、插件 `deepReview`、桥接 `review_checkpoint`：候选逐条审计、明确否决、必需引文、选后复核与跨重试预算。`ResearchLab/validate_local.py`：路由、`check_pair`、`check_series`、`check_review_journal`、`paper_receipt` 及隔离压缩与丢回复验收。

## 3. 已验证状态

**当前交接点（2026-12-31，基线 `0acada9`）**：以下模型验收仅用指定本地 Qwen 和虚构材料。明细见 [最新验收](ResearchLab/VALIDATION.md)。

- P1 `--assay-pair` 两组均为 35/35、累计 71/71。原进程因评分误判退出 1；修正后离线重放原增量和四份原答全部通过，未重新生成。
- P2 `--history-synth` 同日三进程通过，3 页 25 项变化、历史反证、两条长问题、六行终答均正确。`--overnight-start` 复测通过，第三轮须到后续日期执行，详见第 4 节。
- P2 `--window-synth` 首测因用量观察器缺 `type` 首批停止。修正后项目 `6df242ec577a` 通过：默认 256k 同一会话两次真实自动压缩，单步峰值 220,659 / 221,811，主请求与助手各 11/11、压缩 2/2 匹配。两次均恢复只读、索引、未提交来源和原约束，三次提问完整且无新增版本。后续加严工具批次检查，三次归档恢复均离线重放通过（#45、#46）。
- P3 `--deep-repair` 首次实际选优耗用 7/8，评分器改动后重放了原答和入选答案。完整复测 `5e9b9efc2bf2` 用 7/8，C1 修复两处错误，后两次重答因双引号缺编号被拒，仅一个合格候选，多候选选优未通过。`--deep-restart` 真实独立服务中断与恢复通过：预留 3 次，丢失一次，重启后再用一次，最终 4/8。候选、审计、原命令、问题和快照均核对通过，`verification_passed=false`。
- P4 `--comparison-compact` 通过，60/60 条逐字段还原，E47 引文精确匹配，读取轮累计输入 231,993，峰值 29,590。与不同启动副本的历史普通页比较仅作参考。
- `ResearchLab/` 内 `node --check .opencode/plugins/ichnia.js`、`uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v`（107/107）、`node --test test_plugin.mjs`（模拟平台，真实桥接，10/10）和根目录 `git -c core.safecrlf=false diff --check` 通过。

**历史交接点（2026-12-31，接手基线 `f756a2f`）：用户已确认指定路由能用，实际推理成功；当时 P1 无提示组首批未通过。** [验证记录](ResearchLab/VALIDATION.md) 有逐批字段、来源、终答、成本和启动指纹。

- `ResearchLab/` 运行 `uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 validate_local.py --assay-pair`。启动时固定副本 `00d0aa12784a` / `71108e6cd585`，17 次主请求、17 条实际助手记录路由和档位匹配。带提示两批 35/35、新增 36/36、累计 71/71，角色、直接引文、假设保留、单位换算、阈值和唯一独立反例均通过。无提示首批 25/35，角色与比较行联验 2/3，直接引文覆盖 3 个文件，统计句两次被拒后未绑定。退出码 1：`Local validation stopped: --assay-control: incomplete or incorrect assay measurements, source or role`。第二批未执行。没有放宽任何断言。
- 修复前：#35、#37 均出现 `AssertionError: ValueError not raised`；#36 返回 `no_citations`，预期 `unavailable`。修复后 `node --check .opencode/plugins/ichnia.js`、`uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v` 94/94 通过。#35–#37 仅离线和模拟验证，真实成对验收使用的是改动前副本。

- `node --test test_plugin.mjs` 在模拟平台调用真实桥接，9/9 通过（882.2 秒，含 #36、插件子进程中断、原命令恢复及终答复核）。根目录 `git -c core.safecrlf=false diff --check` 通过。本轮测试均已结束。

**历史交接点（2026-12-31，基线 `7787308`）：当时 P1 被本机推理服务阻塞，现已恢复。**

- 真实 `validate_local.py --assay-synth`，项目 `ada575977f84`。1,132.1 秒、首步重试 10 次，11 条主请求和 1 条错误助手记录的路由、智能体与档位匹配。辅助生成、压缩请求和完成压缩均为 0。`diagnostics []`、`Local validation stopped: request or model record failed`。归档错误含 502 和本机连接被主动拒绝，Magpie 目录正常，Windows 确认 `127.0.0.1:8090` 无监听。无工具调用、无有效终答，未进入第二批或无提示组。两组最新副本只演练了构建，没有模型分数。
- `node --check .opencode/plugins/ichnia.js`、`uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v` 92/92、`node --test test_plugin.mjs` 9/9（模拟平台、真实桥接）、根目录 `git -c core.safecrlf=false diff --check` 通过。`benchmark_local.py --comparison`：60 条虚构记录 6 页逐字段一致，29,692 → 18,808 字节，减少 36.66%，未换算成 token。三版相邻回读只通过离线正反例。

**上一交接点（2026-12-30，基线 `7787308`）：** 全部仅用指定本地 Qwen、虚构材料串行验收，主请求与实际助手匹配，辅助生成和压缩均为 0。每次启动时的程序、插桩项目指纹和脱敏成本见 [验证记录](ResearchLab/VALIDATION.md)。

- 单行 `validate_local.py --assay-synth`，题库 `ebbc09de60a0`，12/12：v1 35/35、v2 71/71，两个批次各三条整行引文命中，原条件、旧证据、独立反例与来源角色正确。v2 一次纠正后仍有未关联引号，修订记录与终答均未识别浓度等式，`failed assay checks: final_audit, outcome, conversion`。
- 严格题库 `a091c6f538fe`、同一程序副本先 `--assay-synth` 后 `--assay-control`。有提示 7/7、35/35，`failed assay checks: final_audit, 异基质`；无提示 5/5、34/35，表格 `metric` 偏差，`incomplete or incorrect assay measurements, source or role`。均停于 v1。**最后修订了两批终答要求和表格指标校验，仅完成离线回归，待按第 4 节实跑。**
- `node --check .opencode/plugins/ichnia.js`、`uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v`（88/88）、`node --test test_plugin.mjs`（9/9）和根目录 `git -c core.safecrlf=false diff --check` 通过。`benchmark_local.py` 核对两版一条待查项：两索引八段共 65,473 字符，变更页 244 字符，进程内复测 33.56/4.14 ms。子进程测试第 3 次预留后中断，显式续跑恢复同 ID、C1，再调用一次，累计 4 次；平台与生成模拟，完整服务尚未验。

**上一交接点（基线 `a65ab2f`）：** 仅用指定本地 Qwen 和虚构材料串行验收。下列主请求、实际助手均匹配；辅助生成、压缩请求和完成压缩均为 0。

- `validate_local.py --assay-synth` 首测 9/9，v1 三条逐字段 35/35、整行引文 3/3；`failed assay checks: condition`，R1 未逐字保留。另有一次无效读取、一次提交拒绝和一次自动纠正。多行问题复测 2/2，只回读，`missing or inconsistent evidence`。临时 `.cmd` 重现 582 字符只传 42。当前版已改为单行条件，批处理转发两批问题和分页问题逐字一致。**尚未实跑修正后的字段场景和无提示对照**，不能声称第二批反证修订已经模型验证。
- `validate_local.py --comparison-synth` 首测 15/15，六页、60 条、E47 原文和完整快照回读均通过，唯一直接引文编号 E47，`matched`。整份终答精确比对失败：`answer did not quote only the late serum result`。已明确终答格式并加脱敏诊断，断言未改。
- **分页复测通过，无改动无需再跑。** `--comparison-synth` 插桩后项目 `7f468027f862`，15/15。模型按序单独回读 12 次，6 页核对 60/60、单取 E47、整版 26,315 字符共 3 段，唯一终答与 E47 整行引文和编号完全一致，v1 `matched`。版本、来源及两条问题核对通过。读取轮累计输入 255,638，单步峰值 32,575，缓存读取 234,989；没有自然压缩。60 条由脚本预置，不能推断 60 篇真实材料提取率。全部后台任务已结束。
- 交付命令见本节下方：`node --check .opencode/plugins/ichnia.js` 通过，`test_bridge.py -v` 86/86（11.126 秒），`node --test test_plugin.mjs` 9/9（146.937 秒）。Node 使用模拟平台、真实桥接和隔离的插件子进程。根目录 `git -c core.safecrlf=false diff --check` 通过；另查未跟踪验收模块无行末空白。

### 历史验证：`a65ab2f` 已包含的重启、裁剪与复查

只用了指定本地 Qwen 和虚构材料。启动 SHA-256 前 12 位依次对应 `ichnia.js`、`bridge.py`、`measurements.py`、`validate_local.py`、`research.md`：`bd7074ef353d` / `3a7fb6fec12f` / `8544396eb212` / `b25a7bb1eee4` / `1bccee489a4f`。第三场与离线回归的 `measurements.py` 为 `e64cde80f2a3`，其余相同。完整分轮统计见 [验证记录](ResearchLab/VALIDATION.md)。

- `validate_local.py --resume` 通过：三次独立启动，主请求与助手各 15/15，第三轮按四次单独调用依次取修订、历史、反证、长约束，三标记齐全，版本和来源均保持 2。混合历史版本的只读终答审计 `unavailable`。
- `validate_local.py --platform-clip` 通过：主请求与助手各 14/14，真实首段裁剪标记 1 次，重取索引，按 6,000 字符读 v1 / v2 各三段，摘要和长度均通过，提交 1 次，v2 `matched`。恢复轮输入总计 392,646、单步峰值 51,710，无压缩。
- `validate_local.py --deep` 流程通过：主请求与助手各 7/7，辅助生成 1/1。C0 首次自检 `supported`，仅消耗 1/8 次，日志一致，`verification_passed=false`。`compare_stats` 仅提示 `missing_sd_explanation`；未检出 SD/SE 颠倒或因果过度外推，没有重答或选择，不能声称统计解释有改善。三场均无压缩请求或完成压缩。

**本轮收尾**：全部后台任务已结束。`ResearchLab/` 内插件语法通过，`test_bridge.py -v` 81/81（14.455 秒），`node --test test_plugin.mjs` 9/9（213.060 秒）。根目录 `git -c core.safecrlf=false diff --check` 通过。Node 为模拟平台、真实桥接及测试子进程。没有未解决的测试报错；尚未验证的新场景见第 4 节。

### 上轮历史：`451a92c` 已包含的三论文与注入裁剪验证

- `validate_local.py --three-papers`：`4c237dc` 副本修订复测通过，主请求及助手各 10/10，两个终答均 `matched`。`condition_preserved`、`new_study_linked`、`outcome_linked`、`companion_paired`、`companion_role` 全通过。v2 原文 4/4、报告数值 3/3、旧证据 2/2。分析物 2/3、方法 1/3、基质或场景及实验浓度均 0/3。两版 R1 均未决，反证 0；没有实测本轮新增字段的真实提取率。
- `validate_local.py --large-recovery`：虚构材料、真实本地 Qwen，主请求及助手各 12/12。首轮按要求只读，第二轮注入首段不可读，重取索引后按 6,000 字符取 v1 两段、提交一次、确认 v2 两段。两版长度和 SHA-256 通过，终答 v2 `matched`。平台裁剪标记为 0。本次在 #24 和智能体提示更新前启动。
- `benchmark_local.py --comparison`：60 份虚构 Markdown，6 页，30 条已标反证均可找回，页耗时中位 24.76 ms。快照 26,640 字符，三种宽度重组摘要一致。现场目录核对：根目录无科研智能体及命令，`ResearchLab/` 有 1 个科研智能体与 4 条科研命令。未用 60 篇私有论文实测。

收尾结果：插件语法通过，Python 79/79（10.454 秒），Node 9/9（124.880 秒），根目录 `git -c core.safecrlf=false diff --check` 通过。无未解决的测试报错。第 4 节列出尚未实跑的场景。

在 `ResearchLab/` 执行以下命令，真实场景或基准用对应脚本和单个参数替换 `test_bridge.py -v`：

```powershell
node --check .opencode/plugins/ichnia.js
uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v
node --test test_plugin.mjs
```

### 上轮历史：修订失败已在本轮复测通过

- **修复前真实本地 `validate_local.py --three-papers` 失败**：主请求及实际助手各 11/11，无辅助生成或压缩。两轮终答均 `matched`，逐文件引文各 2；v2 精确原文 4/4、作者报告值 3/3、旧证据 2/2。分析物 2/3、方法 1/3、基质或场景 0/3，R1 两版未决，反证 0 条。有效阅读 4 次，首轮提交拒绝 1 次，自动纠正 0。插件观测输入峰值 36,644 / 66,772。报 `Local validation stopped: failed revision checks: outcome_linked`。原条件、第三篇编号关联、配套分组均通过。新增调查记录未同时满足第三篇编号和解释要求；具体文本未读取。
- **修复后离线与模拟**：下列三条命令通过，Python 74/74（7.004 秒），Node 9/9（89.917 秒）。新增回归先复现漏检，再验证缺编号或解释时拒绝且旧版不变。临时注入插件语法通过。尚未实跑修复后的三论文、新 `--large-recovery`、`--platform-clip`、强化 `--resume` 和本轮 `--deep`。默认窗口、隔日恢复、真实服务中断后的原命令 ID 重放均待验证。

在 `ResearchLab/` 已执行：

```powershell
node --check .opencode/plugins/ichnia.js
uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v
node --test test_plugin.mjs
```

### 上轮结果（早于本轮三论文失败）

插件语法通过、Python 68/68（9.599 秒）、Node 9/9（139.403 秒）。根目录 `git -c core.safecrlf=false diff --check` 通过。下列验收及基准复用上方 uv 命令，将 `test_bridge.py -v` 替换为对应脚本及单个参数：

- **P0 真实本地 `validate_local.py --two-papers` 通过当时检查**：主请求、助手各 16/16，两轮均 `matched`，v2 原文 3/3、作者报告值 3/3、保留 2/2、配套写法差异 1 组、未关联引号 0。一次文件调用 `unreadable` 原因未知。逐文件终答断言是该次之后增加的。
- **P1 真实本地 `validate_local.py --three-papers` 工程检查通过**：主请求、助手各 14/14，分两批暴露三篇 PDF 和一份配套 Markdown，两轮直接引文分别核到两个指定文件，均 `matched`。v2 精确原文 4/4，3 条数字全部绑定为作者报告值，旧证据保留 2/2。R1 保持 `contradicted`，已记录新依据。4 条标为反证，含配套副本；3 条测量均未分项填对象、基质、方法和统计量。不能据此确认可比性、独立反例数或判断成立。后加的覆盖率和分组计数仅离线通过。
- **P2 虚构材料、真实本地 `validate_local.py --resume`**：首次 7/7 主请求及助手，另有双引号缺编号，一次纠正后 `answer failed citation or unbound-reason checks`。提示只复制一条 `citation_examples` 后复测通过恢复检查。三次独立启动共 14/14 主请求及助手，无压缩，前两轮引文均 `matched`，v1 到 v2 保留 1/1，3 个问题全文相同。第三轮四种回执齐全，取回 3 个代号，跨版本只读终答审计 `unavailable`，未验证逐步串行顺序。真实大快照、默认窗口自然压缩和隔日恢复仍待验。
- **P3 模拟平台和模型，真实子进程及 SQLite**：在第 3 次预留后终止测试子进程，同一命令 ID 重启取回 C1、再用 1 次，累计 4 次，完成后重入 0 次。取消不推荐；SD 明确误述为 SE 被剔除。完整 OpenCode 进程终止恢复和新选择逻辑下的 Qwen 质量变化未验收。
- **P4 虚构基准**：`benchmark_local.py --duplicates` 的 5,000 来源查重 SQL 中位 10.85 ms（扫描）、0.0439 ms（索引）；`--startup` 基础 Python / uv 中位 194.22 / 768.67 ms。无参数基准 1,000 来源、250 证据、21 版本，提交 / 恢复中位 17.44 / 2.97 ms。保留工具执行前最新上下文检查。

### 以下为历史结果，早期失败与待办以本节开头及第 4 节为准

**前次接棒：** 真实 `--two-papers` 共 287.6 + 620.8 秒，指定主请求及助手各 15/15。v1 两条均绑定、终答 `matched`。v2 绑定从最初的 0/3 提升到本次 3/3，精确原文 3/3、旧记录 2/2、配套写法差异 1、待查 4。Markdown 直接引文匹配；另有 1 处双引号缺号，一次纠正后仍 `issues`，报 `answer failed citation or unbound-reason checks`。没有按 origin 细分该次 3 条绑定；`origins=2` 是来源文档数。请勿计为端到端通过。

**后续补丁**：针对 [#14](https://github.com/ID-VerNe/opencode-research-harness/issues/14)，`bridge.citation_check` 提示缺号右引号的行号与全文序号，`repairProblem` 提醒保留已匹配引文。补充真实验收对首轮最后快照、每文件一条、报告值和待查项的要求，按 `bound_by_origin` 和阅读回执固定类别输出。虚构混合引号草稿实测 6/6，首次提交因引号被拒，修正后直接引文 1、未关联 0，未触发 idle。真实双论文暂未重跑这批补丁。`--deep-loss` 已通过同一进程、同一命令 ID 丢弃一次实际生成结果后重入：主请求及助手各 8/8、额外生成 4/4（丢 1 + 重入 3），选 C1，未见统计解释改善。终止进程后恢复仍待验。

**最终回归**：在 `ResearchLab/` 运行 `node --check .opencode/plugins/ichnia.js`、`uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v`、`node --test test_plugin.mjs`：语法通过，Python 58/58、Node 7/7。`git -c core.safecrlf=false diff --check` 通过。`benchmark_local.py` 模拟 1,000 来源和 250 证据，提交中位 26.22 ms，恢复 6.59 ms；`--startup` 基础 Python / uv 读虚构 MD 中位 237.98 / 928.74 ms。工作区原有未跟踪 `.agents/` 未动。保留全部未提交修改。

**较早的抽测**：上个会话启动的双论文首轮实测绑定 2/2，含 1 处同页上标；第二轮引号未关联且脚本拒绝同路由压缩请求，v2 完整统计缺失。后续修复截短指数与行内公式单位，新增 LOD/LOQ 条件提示和跨文档 `matching_reports`。OpenCode 在交付提问后、工具前可能压缩，`compaction` 钩子补存当轮问题，`experimental.step` 恢复只读限制；不移植 Ichnia 主动清空历史的逻辑。

**指定路由实测，虚构材料：** `--four-synth` 已通过两轮，4/4 绑定、3/3 旧记录保留、R1 从未决改为有反证。`--compact` 已在隔离低阈值下完成两次真实自动压缩，三条问题完整，未提交来源和长约束均恢复。`--deep` 首次发现 C1 丢失引文；修复后第二次重答因缺引文被拒，8 次额外请求，选 C0，选后复查 `uncertain`，C3 未审。`validate_local.py` 新增 `--deep-loss`，只在临时虚构材料项目丢弃第一次生成结果并用同一命令重入；不影响日常研究。各场景结果按启动时的隔离副本记录。

**本次接续：** 先看 [接续验收](ResearchLab/VALIDATION.md)。已收回中断前的双论文与深度复查结果。新跑 `--queued` 和 `--dsers-synth` 均通过，后者 4/4 绑定、5 处直接引文、9 项人工提示。新增 `pdf_typography.py`、`field_hints`、四篇分批验收和大快照完整分段要求。普通引文始终取自原始 O，不用字段提示替代引文。深度复查可用首次选择后剩余的一次额度复核未审候选；`selection_check` 单列，累计上限仍为 8。

**接续回归（基线 `d96f6da`，未提交）：** 插件语法、Python 45/45、Node 6/6 和 `benchmark_local.py` 通过。[最新验证记录](ResearchLab/VALIDATION.md) 优先于下方历史数据。各次试跑使用单独的项目副本，只代表启动时的代码。新增分开绘制的负号与指数数字核对、Markdown `inline_powers`、短引文 `citation_examples`。改动前双论文两轮均 `matched`，仅 1/2、1/3 条数字绑定，保留 2/2 旧证据。四篇虚构验收前两次均因终答未直接引用而停止。`benchmark_local.py --startup` 可重测 MD/TXT 读取使用基础解释器的开销。

- P0–P1：`know_layer.py` 保留上标和版面，按目录同步 DOI，锚点校验文件和唯一性，仅目标段存为来源。`measurements.py` 与 `bridge.py` 核对同次 PDF 版面、表头和数字边界；历史绑定不满足当前要求时保存原快照，标为 `needs_recheck` 并排除出比较。增加分层缺口与配套文本差异提示。
- P2–P3：`user_prompts` 支持首次提交前保存及分段回读，`match_offset` 翻查反证。`review_journal` 在生成前原子预留预算；选择池排除漏引反证者，返回逐候选审计和 `selected_checked`，同命令 ID 可恢复。中断和无合格候选由模拟覆盖。
- P4：`research_prep` 对联网及改名要求显式授权；`read_anchor` 纳入采集检查点。`validate_local.py` 加强主/辅助请求、助手、增量保留和回答检查。`--pilot` 通过；`--dsers-synth` 首次严格验收失败（引号缺编号、2 条未绑定）；`--queued` 首次失败（跳过 idle 且无提醒），已按同一会话的 step/idle 边界修正。

### 以下是早期记录（保留当时的实现和测试口径）

**此前交付检查：** 插件语法通过，Python 27/27、Node 6/6 通过，`ResearchLab/benchmark_local.py` 通过。本机 PowerShell 已用指定模型 `magpie/group/local-origin-qwen4-35b-a3b#xhigh` 完成三项真实模型验收：
- `--dsers-synth`（684.7s，29/29 路由匹配，`context_ms=4.97ms`）：4/4 数值引文全部完成结构化绑定（含 Markdown `table_header`、科学计数法、无量纲 `EF`），但出现 9 次提交拒绝与末轮 `uncommitted`。
- `--two-papers`（366.5s + 320.6s，24/24 路由匹配，`context_ms=2.69/4.95ms`）：v1 `matched`、v2/v3 保留全部旧证据且 `unbound_no_reason=0`（全部规范记录未绑定原因）；暴露真实双栏 PDF 摘要跨 ≥3 行折行与同句多上下文数字导致 `bound=0`。
- `--deep`（66.7s + 172.1s，7/7 主请求 + 7/7 `generate` 路由匹配，`context_ms=2.40/3.31ms`）：严格通过，真实触发 3 轮审查与 C1 引文拒绝留痕（`reject_reason`）、`last_checked_id=C2`、`unchecked_candidates=['C3']`、1 次选择选出 `C3`（`verification_passed=False`）。
- 实测期间定位到 `ichnia.js` 动态改写前缀导致 KV Cache 跌至 0%（Issue #1）。随后已完成 Issue #1（前缀静态化与执行期门控）、#3（`research-*` Skill 隔离与 `sanitizeSystem` 净化）、#5（3–4 行正文折行、引用数字剥离与拒绝分类扩充）与 #2（`subject`/`context`/`setting` 跨学科通用化）的代码修复，离线检查全部通过（插件语法、Python 28/28、Node 5/5、`benchmark_local.py`），待本机重跑真实 Qwen 验证缓存命中率与真实双栏 PDF 绑定率。详见 [验证记录](ResearchLab/VALIDATION.md) 与 GitHub Issues（#1–#5）。

### 本轮续研开发（2026-12-30 P0–P4）

- **P0 统计证据绑定增强（离线单元测试通过，尚未真实模型实测）**：针对真实双论文 0/3 绑定问题，扩展 `measurements.py` 与 `bridge.py`（向后兼容旧快照）：支持科学计数法与 Unicode 上标（`1.2 × 10⁻¹³`、`3.4 × 10^7`、`10^-15`）、无量纲单位 `dimensionless`（同时防剥离物理单位）、显式 `comparator`（`<`/`<=`/`>`/`>=`/`~`/`≈`）、范围值 `range_low`/`range_high`、带表头的 Markdown 表格单元格精确列绑定 `table_header`、非 layout 模式下连续双行正文折行（仍拒短标签与跨栏宽空白）、dSERS 上下文与重复类型字段（`analyte`/`matrix`/`method`/`concentration`/`control`/`replicate_type`）、`origin=inferred` 独立统计与人工提示、DOI 剥离后余数校验，以及互斥的 `unbound_reason` 字段与 `unbound_without_reason` 输出。
- **P1 多论文综合研究能力（离线单元测试通过，尚未真实模型实测）**：新增可选 `study_role`（`primary_study`/`review_citation`/`duplicate_report`/`unspecified`）；`measurements.compare` 输出有出处的跨论文比较矩阵 `matrix`、PDF 与配套 MD 分歧 `companion_disagreements`、不同基质分层 `non_comparable_matrices`、不同量纲单位提示 `unit_mismatches` 以及排除综述/重复报告后的 `primary_study_documents`；`citation_check` 补充综述转引、疑似重复报告、无反证宣称证伪的提示。
- **P2 长期研究与恢复（离线与模拟通过，默认 256k 窗口尚未实测）**：新增 `topic_revisions` 表，长期保留初始研究问题（扩至 1500 字符）及后续用户约束修订（去重保留最近 5 条）；`research_recall` 新增固定 `version` 的 `query` 关键词检索与 `opposing_only` 反证筛选（不返回 `base_version`，不授权提交）；`ichnia.js` 检查点增加总出站上下文字符估算（≥90k 提示，≥120k 且有未提交来源时触发提交检查点）。
- **P3 深度复查与分轮持久化（离线与模拟通过，尚未真实模型实测）**：`bridge.py` 新增 `review_journal` 表与 `review_checkpoint` 操作；`deepReview` 每轮和每次选择后持久化进度，中断后用同 `request_id` 可从断点恢复；新增 `last_checked_id`、`unchecked_candidates`（显式提示 C3 等未经模型自检的候选）、`candidate_audits`（给选择器提供 C0–C3 对称的程序核对提示）与每轮 `reject_reason`。`validate_local.py` 同步输出脱敏分轮统计。
- **P4 工程性能与稳定性（离线与基准通过，真实 `session.context` 耗时待本机实测）**：`bridge.py` 启用 SQLite `WAL`、`synchronous=NORMAL`、`busy_timeout=15000`；`paper()` 对同会话重复读取完全相同 `locator`+`content` 返回 `duplicate_of` 与提示（不破坏旧观测编号）；`ichnia.js` 支持 `UV_PYTHON` 环境变量回退默认 `3.12`；`validate_local.py` 新增 `OPENCODE_BIN` 支持、`--dsers-synth` 模式与 `session.context` 耗时采集。`benchmark_local.py` 新增 250 条证据 `query` 基准（中位 6.93 ms，264 字符）。

### 上一轮续研开发 P0 · 统计证据

- 已复跑原 11+5 组。新增 `ResearchLab/measurements.py` 和可选的 `evidence.measurement`，在 Ichnia `state_delta.merge` 后剥离扩展并调用 `validate_full`，再按同一来源校验、一起存版。兼容旧快照。普通引文不会被自动标为已核统计。见 VALIDATION 续研记录。
- Python 14、Node 5 和语法检查通过。双栏仍需核对原页，当前测试为构造 PDF；`layout:true` 用另一种提取和独立位置。未实测默认窗口长期压缩。

### 续研开发 P1–P2 · 证据与恢复

- P1 离线三篇构造 PDF、三次提交保留全部证据，区分条件和支持/反对关系，错绑来源被拒。`validate_local.py` 是需明确参数的 Windows 本地验收脚本；临时位置只暴露选中的硬链接，研究库随测试副本清理。OpenCode 归档会话仍在本机。
- P2 Python 17、Node 5 通过。新增 source_links、research_topic，仅跟踪升级后读取的来源。`since_commit` 和 `unlinked_count` 含义不同。可从 unlinked_after=0 找首批未曾入证来源；version+evidence_id 查单条，分段截断可减小 part_size 重取。压缩模拟连续 3 次，未在默认长窗口下实测。见 VALIDATION。
- P1 真实本地 Qwen 两篇首页和配套 MD 抽测，14/14 请求、14/14 助手记录符合指定路由，重启后 v2 旧证据 2/2 保留，共 3 条，均未结构化绑定；两轮各 2 处引文匹配。首轮 5 次提交调用才产生一版，后续将单轮拒绝上限设为 6。没有联网检索或人工阅读全文。详见 VALIDATION。

### 续研开发 P3 · 分级复查

- `/research-review-deep` 是额外的显式选项，最多 3 次隔离审查、3 次反馈重答、2 次选择。调用失败保留原答，格式失败有明确 fallback；不写研究版、不自动替换首答。Node 模拟覆盖 4 候选、格式错误和调用失败。原版支持选择过程持久化恢复及 3 次选择，本地未完全复刻。检查点强化工具门控，无法保证模型不输出终答。
- 虚构统计材料的 `--stats`、首次 `--deep` 各产生 1 条绑定。深度复查 1 次 generate 后选 C0 提前结束，verification_passed=false。又一次 `--deep` 已绑定但实际回答有 1 项 issues，插件阻止额外模型请求，旧验收脚本未标失败。已加严格的引文与生成请求计数断言。
- 严格重跑 `--deep` 通过。11/11 主请求、7/7 generate 和 11/11 助手记录均符合指定路由。虚构统计回答 1 条绑定、1 处匹配、0 issues、2 项人工提示。复查工具报告 v1、3 轮、选 C3、fallback=false、verification_passed=false。最后一次 uncertain 只评价第三次重答前的候选。四份同时入池、选择重试和兜底仅模拟确认。详见 VALIDATION。

### 续研开发 P4 · 性能和隔离

- uv 临时环境退出会清除临时解释器。初始化时取基础 Python 路径，仅标准库调用走短路径，其余仍用 uv。6 组 Node 测试一次由 34.32 秒降至 11.02 秒。另测 1,000 来源、250 证据和 21 版本。真实 `session.context` 分项耗时未测，仍逐步核对原历史。重复大回读只在出站请求折叠。`researchCarry` 排队补充提醒仅模拟通过。父目录与项目分别查过 OpenCode 命令、智能体清单，隔离正常。
- 后续 P0 补测覆盖宽栏误合并、字符区间定位、主张与绑定口径差异、同 DOI 疑似重复及撤回反证留痕。保留旧库和两份上游源码，未改全局配置。

### 与 Ichnia 原版的当前差距

| 机制 | 上游依据 | ResearchLab 做法及缺口 |
| --- | --- | --- |
| 增量状态 | `state_delta.merge`、`research_state.validate_full` | 直接复用。扩展随版本存储，在原版全量校验外额外检查；不能直接把扩展快照送给未扩展的上游 State。 |
| 自主与强制检查点 | `VARIANTS.md`、`research_state.prepare/commit` | 上游校准 token 计量、196608 安全阈值及 300 轮预算。本地按来源、字符和工具结果限流，仅限制下一次可用工具，预算会随新输入或压缩重置。 |
| 折叠与失败 | `research_state.apply_state/commit` | 上游生成新 marker 并替换可见历史；本地不重写已发送历史。OpenCode 负责压缩，插件追加恢复索引并要求实际回读。 |
| 自检和选择 | `orchestrator._maybe_apply_self_verification`、`candidate_selection.parse_choice`、`README_SELFVERIFY.md` | 普通模式不触发独立复查。深度模式最多 3 次审查、3 次重答、2 次选择，按命令 ID 记录进度与额度；仅允许合格候选，选择失败可退回最近合格重答。未原样移植上游选择日志重放。 |

### 上一轮 P0 · 本地多页 PDF

- 核对原有 6 组 Python、3 组插件测试均通过。新增子目录、同名目录 Markdown、同页续读与换页指针，屏蔽链接、Windows 目录联接与越界路径。新增 2 组 Python 测试通过。
- 使用已有 `magpie/group/local-origin-qwen4-35b-a3b#xhigh`，核对 OpenCode 2.7.0 会话及实际 assistant 消息中的 provider、id 和 variant。离线抽测一组 16 页 PDF 与 Markdown；仅使用科研工具，物理第 10、11 页（第 11 页分两段）逐页重新提取后与保存的文本完全一致。v1 提交两条引文、3 项阻碍和 1 项待查，回答页码与来源相符。紧接的 `/research-check` 原始结果：`matched`，2 处直接引文，0 未绑定、0 问题、0 检索片段，仍为 v1。
- 另用脚本排除物理页码和证据编号后，v1 两条主张的 1 和 4 个数值均在对应引文中。v1 没有独立反证记录。匹配不判定统计解释或结论正确，未人工阅读全文或比对版面。开发会话只看脱敏统计；私有资料不用于联网试验。
- 续研用格式性假设检验反证保留。两次草稿校验拒绝后，v2 增补来自第 11 页、含 ± 的 E3 和 `contradicted` 条件，保留 v1 的两条原证据，冲突 1 项、阻碍 3 项、待查 1 项。紧接的复核 v2 匹配 1 处、0 问题。± 两侧未识别出紧邻的标准数值对，因此不会认定误差项含义或表格对应关系已核清。未检验实质性反例的科研意义。

### 上一轮 P1 · 自动压缩

- 插件在 OpenCode `experimental.step` 读到已完成的压缩记录后，按会话从 SQLite 加载有界索引。真实回读凭据仍须另取。大快照按 version 和 part 回读，旧库首次启用时来源计数边界未知，不推断为 0。离线 9 组 Python、4 组 Node 通过。
- 实测使用隔离的子目录配置（预留 92%、保留 0、关闭后台摘要），通过桥接预置虚构 v1、注入约 10 万字符无关文本。OpenCode 实际记录 `reason=auto, status=completed`，压缩与所有回答均为指定 Qwen xhigh。压缩后有一次 `researchResume=1`，随后工具确实回读最新状态、v1、O1，答复包含 E1 原文和待查代号。此为降低阈值的自动压缩测试，尚未跑满 256k 默认窗口。
- 压缩丢失原用户轮次边界，下一轮复核如期 `unavailable`。隔离的临时配置已删除。

### 上一轮 P2 · 提交和回答一致性

- 增加数字截断、单证据行物理页码、`ready` 草稿检查，另返回人工复核提示。`experimental.idle` 在漏交、漏回读、缺编号或明确误引时，最多请求一次补正；首答可能已经可见。`/research-check` 对未归档的新读取或失败提交报告 `uncommitted`，不把检查本身当成回读凭证。离线 Python 10 组、Node 4 组通过。
- 指定 Qwen xhigh 在虚构材料上刻意延后归档，实测第一次回答后产生一次 `researchRepair`，再回读 v0、提交 v1、回读 v1 并第二次回答。未更换模型或配置。

### 上一轮 P3 · Ichnia 机制取舍

- 对照 `research_state.prepare/commit`、`orchestrator._maybe_apply_self_verification`、`candidate_selection.parse_choice`。本地按来源调用次数和字符量暂停新读取；成功提交并回读后，仅折叠发往模型的大段来源，保留可重新读取的编号和原始历史。离线模拟确认未提交/失败不折叠。没有移植上游 196608 token 计量、清空全部历史或 300 步上限。
- `/research-review` 为可选的单次独立复查。通过 `generate` 钩子隔离历史、工具和主对话，核对同一会话模型和档位，限制一次、4096 输出 token；只允许实际回答 C0 与通过文字核验的同版本草稿 C1。采用上游 `parse_choice` 拒绝越界编号和新答案。未跑上游三轮重答或强制覆盖用户看到的首答。
- Python 11 组、插件 5 组离线测试通过。P2 虚构样例原会话实跑 `/research-review`：实际模型与复查请求均为本地 Qwen xhigh；返回 `uncertain`、选择 `C1`。这是复核意见，不能称为科学验证。

### 上一轮 P4 · 公开论文线上交叉核验

- 新会话只用公开 arXiv 1706.03762。指定 Qwen xhigh 调用 1 次真实 websearch，4 条片段，读取本地公开 PDF 物理第 1 和第 8 页；v1 提交 1 条检索证据、3 条全文证据。脚本逐项复核来源与引文通过。摘要和表 2 的 41.8 与同页正文 41.0 冲突，实际回读中有 `contradicted` 条件、冲突和待查项。文件来源和指纹见 `ResearchLab/VALIDATION.md`。
- 第一次检查 `issues`：3 个引文标号在左引号之前。保持严格的右侧绑定规则，补充格式提示和跨行误绑定回归测试。预先 queue 下一条命令时 OpenCode 可能跳过 idle 钩子；不要依赖自动纠正作为验收凭据。
- 同一会话回读原 v1 后重答，再次复核 `matched`、4 处直接引文、0 未绑定、1 条检索片段，问题与人工提示为空。检索片段来自跳转地址，未将其当作原文或独立重复实验。各阶段测试会话已归档，研究库按原策略留在本机。
- 该线上试验单个助手步骤最长约 146 秒，单步最高报告 17,119 个推理 token。优先控制打开的材料范围和额外推理轮数。最终增加单独回读及历史版本不能替代提交确认的离线回归断言。

### 前一轮基线

- 本机 Windows，OpenCode 2.7.0、Node.js 22.23.4、Python 3.12、uv 0.12.6。根目录 `AGENTS.md` 中三条交付检查已通过。插件语法检查通过；Python 6 组测试覆盖 PDF 页码、中文文本分段、版本回读、跨会话隔离、误引、错链、过期版本和无效增量回滚；Node 3 组测试覆盖工具范围、检索片段、提交回执、失败后修正重试和回答复核。
- OpenCode 在 `ResearchLab` 返回插件 `ichnia-research: active`、主智能体 `research`、命令 `research` 与 `research-check`，父目录没有这些智能体和命令。API 查询须明确指定 `location[directory]` 或 URL 编码的 `x-opencode-directory`，刚加载时列表可能暂为空。
- 早期模拟模型和搜索服务的临时副本跑通了拒绝误引、修正后提交和搜索回读。指定本地模型前的其他模型试跑不计入本地验收。
- 本地 Qwen `xhigh` 用虚构 `demo.md` 完成比较，检查到版本 1、7 条证据、3 条待查项，结果为 70% 与 80%、差 10 个百分点、B 中位用时多 7 秒，提及配对数据和跨学科限制。原会话通过 OpenCode 命令接口执行 `/research`，确实回读了版本和 `O1`；新会话从版本 0、零来源开始。试跑暴露了英文双引号漏计，已补充解析与测试。
- 纠错验收：本地 Qwen `xhigh` 修正错误转述，位置和草稿格式错误的提交被拒绝，最终版本 1 保留 5 条证据、2 条待查项。首次 `/research-check` 发现标题中的待核说法也加了双引号。随后 `/research` 依次回读当前状态、第 1 版快照和 `O1`，按三条原文重答；紧接着 `/research-check` 返回 `matched`，3 处匹配、0 处未绑定、问题列表为空，版本仍为 1。全程使用虚构材料，未调用搜索。测试会话已归档。
- 上述基线当时未测试双击启动、交互终端中手动输入命令、真实长会话自动压缩和线上搜索。最新结果见本轮记录和 `ResearchLab/VALIDATION.md`。

## 4. 未完成事项与下一步第一条指令

1. **跨日验收已安排一次，勿重复启动。** 北京时间 2027-01-01 00:10 由当前开发会话接续。原开发会话已达调用上限，已将现有自动任务转至本会话。需保留原研究会话与 `local-acceptance-overnight/ResearchLab/`。先核对日期晚于 2026-12-31、目录摘要前缀 `8d23dfa675fd`、`overnight.json` 存在且无完成标记，确认没有其他模型验收或已完成结果。若现场变更、任务已执行或用户取消，保留现场并停止。
2. 在 `ResearchLab/` 仅运行一次 `uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 validate_local.py --overnight-resume`。只用 `magpie/group/local-origin-qwen4-35b-a3b#xhigh`。核对当次路由、实际助手、三页变化、历史证据、两条问题约束、六行终答及快照不变。成功时脚本将标记改为 `overnight-completed.json`。失败时不重建、不改日期、不替换会话；按实际结果更新 `ResearchLab/VALIDATION.md` 和本文件。
3. 后续开发先读最新验收和 README，在根目录执行 `git status --short --untracked-files=all -- ResearchLab AGENTS.md HANDOFF.md .agents`。用户已明确可直接用指定路由，不用再探测端口或配置。按启动指纹区分真实模型、离线重放和模拟。不要重跑已通过的场景。新问题先查现有 Issue，确属新增则用 `gh issue create` 脱敏建单。未授权全局安装、批量付费或大规模模型测试，约 60 篇真实论文的完整分析仍待验。

4. 跨日自动任务仅处理第 1–2 项。另行开发时可继续 #14：核对深度复查重答提示中的双引号和证据编号要求；保留直接引文、至少两份合格重答和 8 次预算，再用 `--deep-repair` 验证。

**下一轮交接提示词：** 阅读 HANDOFF.md 和最新验收，核对第 4 节跨日任务状态。保留未提交修改、未跟踪文件、数据库、跨日现场、上游及全局设置。仅用指定本地 Qwen 串行验收，私有材料只向指定本地 research 智能体离线开放。未经用户再次明确授权不要提交或推送。

## 5. 关键约束与已排雷事项

- 本机 OpenCode 入口为 `.CMD`；验收问题用单行，不再试多行参数。旧深度复查断点缺原问题摘要时保留并拒绝续跑。旧结果只有 `missing_sd_explanation` 统计，不能推断当时一定答错或肯定属于误判。

- 每个场景核对 `providerID=magpie`、`id=group/local-origin-qwen4-35b-a3b`、`variant=xhigh`，涵盖主请求、辅助生成、压缩请求、实际助手及完成压缩记录。路由不符就停止。一次只跑一个模型场景。公开联网验证必须另开专用会话；私有正文、数据库、凭据和模型思维链不得进入开发日志、Issue 或交接。
- 保存全部原有未提交修改和未跟踪文件，尤其 `.agents/`。不改上游、全局设置或模型档位，不主动压缩开发会话。自动纠正最多一次，不能放宽引号、精度、单位、版面与同源校验。无法绑定的数字保留 `unbound_reason` 及相应编号待查项。不要把低阈值压缩、重启、模拟丢回复、插件子进程重启混作同一种验收。
- Windows 上直接导入 `agentic.tools.web_search.documents` 会在 `_scrape_utils.py:19` 报 `ModuleNotFoundError: No module named 'fcntl'`。增量校验模块可独立导入。当前让 OpenCode 负责模型和搜索，无需下载 35B 权重或部署 vLLM。
- 研究状态按会话以明文保存在 `ResearchLab/.research/<会话 ID>.sqlite3`。删除 OpenCode 会话不会自动删除这些文件。可读 `papers/` 子目录内的 PDF、UTF-8 MD/TXT；扫描件需要 OCR。原文每次最多 6,000 字符，搜索最多取前 12 条、每条 1,500 字符。
- 曾只显示回读工具，本地 Qwen 回读后仍认为无法读文件。常规轮列明可用工具，达到检查点或等待确认提交时才暂停采集。明确拒绝的提交不消耗旧回读记录，修正后可重试；SQLite 仍会拒绝过期版本。OpenCode 负责压缩。`experimental.step/idle` 升级后须复测。上游参考 `Ichnia/docs/VARIANTS.md` 和 `Ichnia/variants/incremental_state_self_verify/README_SELFVERIFY.md`。
- 插件通过 `uv --offline` 运行，依赖已放入本机 uv 缓存。清理缓存后须按 `ResearchLab/README.md` 补齐。配置更新可用 `/reload`。不要把失败的提交、搜索摘要或自查报告描述成已验证的研究结论。
