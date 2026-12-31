# ResearchLab · OpenCode 科研模式（试用版）

双击本目录的 `启动科研模式.cmd`。也可以在 PowerShell 中运行：

```powershell
opencode "D:\projects\科研专用harness\ResearchLab"
```

在新会话里确认当前智能体为 `research`。先用随附的虚构材料试一次：

```text
/research 只读 demo.md，不联网。比较 A、B 的命中率和耗时。现有数据能否证明 B 在所有学科更好？请给出证据编号、原文和缺失的数据。
```

核对点：A 为 28/40（70%），B 为 32/40（80%）。B 高 10 个百分点，中位用时多 7 秒。缺少逐题配对结果和跨学科验证，不能据此证明普遍优越。

## 复核回答和续研

收到回答后，在原会话中立即选一条命令。三条复核命令都针对上一轮的实际回答和当时回读的状态版本，均不增加研究版本。复核报告本身也算一轮回答，连续执行两条命令会改变受检对象。

两种模型复查都会核对上一轮回答、当前会话和额外生成请求的服务商、模型与档位。复查前请保持模型选择不变。深度复查最后选择时也会发送原题、同版引文、研究条件和限制；候选与材料合计超出预算就停止，不截断引文。

- `/research-check`：程序核对引用。展开 `research_recall` 的 `last_answer_check` 查看原始报告。
- `/research-review`：先做文字核对，通过后用当前模型和档位额外调用一次。只发送原问题、回答 C0、同版本合格草稿 C1（若有）、证据和限制等复核材料，不带旧对话，关闭工具。输入包超过 16,000 字符则停下，输出上限 4,096 token。`last_answer_review` 的 `verdict` 针对 C0；`selected_text` 是被选候选的原文，只作参考。无法解析时不选。复查没有另找独立来源，`verification_passed` 保持 false。普通 `/research` 不执行此额外请求。
- `/research-review-deep`：耗时较高，仅手动选用。最多 3 轮审查和 3 次按反馈重答（C1–C3），再从合格候选里选择，选择格式错误可重试一次。每次隔离输入、关闭工具，最多 16,000 字符、4,096 输出 token。仅当命令 ID、版本、原问题摘要和原答都匹配时才恢复进度；旧断点缺少原问题摘要时保留记录并停止恢复。恢复时按当前规则复核各候选，已保存的候选文本不能替换或删除。`review_journal` 在每次生成前预留额度，丢失回复也占用额度。`calls` 为本次调用数，`cumulative_calls` 为该命令累计预留数，上限 8。重新输入一条命令会产生新 ID，受检对象也可能改变。

深度复查进程中断后，若原会话的上一轮只留下一个失败的复查工具调用，可立即输入 **`/research-review-deep 续跑`**。插件从历史中找回原命令 ID，在原预算内接续。没有匹配断点、已结束、跨过压缩或插入其他用户问题时停止。已在独立 OpenCode 服务异常退出后用本地 Qwen 验证：中断前预留 3 次，重启后补做 1 次，累计 4/8。恢复需要显式输入续跑命令。

续跑保留已记录的审查结论，包括否决。复查结束时保存最终候选编号、是否使用后备选择和入选文本摘要；没有合格答案时，编号为空。入选只表示通过本次候选检查，研究结论仍需人工核实。

深度复查中，漏掉已标反证的原答可作为重答起点，不能入选。重答的引文检查不通过或漏掉已标反证时，`rounds` 记录 `reject_reason`。`eligible_candidates` 是可选集合，`candidate_audits` 列出各自的引文、数字及反证检查结果。`verdict` 只针对 `last_checked_id`。首次选择若选中尚无有效自检的候选（常见于 C3），且还有额度，就用剩余的一次请求独立复核该答案，结果记在 `selection_check`。这次复核看不到选择理由和其他候选；若明确返回 `unsupported`，不推荐该答案，不再重答。两次选择已用满额度时不会额外复核。

`unsupported_candidates` 列出曾被明确判为 `unsupported` 的候选，后续选择和兜底均不能推荐。`unchecked_candidates` 列出缺少有效模型自检的候选。选择器可提名未审候选，但若选后仍无有效自检（格式不符、预算用尽或回复丢失），返回 `unavailable`，不推荐该候选。选择格式两次失败时，只能退回已复查的合格候选。`fallback: true` 表示采用兜底处理，可能没有合格答案。复查不会覆盖原答，`verification_passed` 始终为 false。

`interpretation` 将统计转述提示与引文匹配分开。深度复查排除 `error_type_conflicts` 非空的候选：例如，同一行只引 [E1]，E1 已绑定作者报告的 SD，转述却明确写成误差为标准误。该规则仅识别部分肯定句，跳过引号中的原文、部分否定句和疑问句。`condition_not_named` 表示没有逐字找到条件，`strong_claim_lines` 标出可能的因果或外推论断，均须人工阅读上下文。即使这些列表为空，仍需核对统计解释及实验设计。

深度复查识别到“直接引文”“整行原文”等明确要求时，重答要保留原答中已核对的完整引文和对应编号。可换用中英文双引号或折叠空白。截短、删去或改配编号的重答会被拒绝，`missing_required_quotes` 标出缺失项。原答没有引文时至少补一条。程序只识别部分措辞，仍需人工核对引文是否切题。普通回答被要求直接引用却只给了编号时，也会触发已有的一次纠正机会。

### 怎样读检查结果

- `[E1]` 表示已提交的证据；`O1` 是工具保存的一段来源。多条证据分开写，如 `[E1][E2]`。检查会核对编号、证据绑定的来源位置、URL 和保存的原文。
- 直接引文用 `“连续原文”[E1]` 或 `"连续原文"[E1]`。引文必须是该条证据 `quote` 的连续片段，匹配时合并空白。最新完整回读的 `citation_examples` 最多展示最近 4 条本地短引文的写法；`quoted_ids` 是回答中实际匹配的直接引文编号，重复引用同一编号只列一次。普通转述不加双引号。检索片段的编号会单列在 `snippet_ids`。
- PDF 引文推荐一行 `p.3 “连续原文”[E1]`。一行只有一个证据编号和一个 `p.N` 或 `第N页` 时检查物理页。数字引文检查常见截断，例如不能从 `13%` 截取 `3%`。多来源同一行、印刷页码、图表布局、文中另写的 URL 和推论仍需人工复核。
- `matched` 限于程序识别的标注，`matched_quotes: 0` 表示未匹配到直接引文。`unlinked_quotes` 统计未绑定编号的双引号文字。`issues` 列出明确问题。`review_flags` 提示额外数字、强因果措辞、未引用的反证或草稿编号变化，可能误报或漏报。
- `positions` 最多列 20 条本地证据，按提交时的完整 quote 定位。`first_span` 是 PDF 本页指定提取视图或文本文件中的首个字符区间，从 1 开始，含两端；`matches` 在当前 O 片段中统计非重叠出现次数。重复出现或 `wide_gap:true` 时人工看原页。版面视图中跨过连续 4 个以上空白的记录可能跨栏，保留普通引文即可。
- `no_citations` 表示没有可识别编号。`uncommitted` 表示提交后又读取了新材料或有失败提交。若上轮被压缩、缺少完整回答或无法确定唯一版本，返回 `unavailable`。请先回读原文和最新状态，要求补充必要的增量并重新回答。

在原会话追问“回读上次提交的状态和 O1，列出还有哪些问题没解决”。也可说“回看第 1 版的证据和待查项”，此时 `research_recall` 用 `version: 1` 读取快照，返回 `snapshot_version` 和 `current_version`。查看历史不会回滚，继续提交仍须用最新 `base_version`。

## 用自己的论文

把 PDF、UTF-8 Markdown 或 TXT 放在 `papers/` 或其子目录，使用相对路径和 `/`。每个课题开一个新会话，续研时回到原会话。已知路径时直接指定文件名。

```text
/research 不联网。只读 课题一/pdf/trial.pdf 的物理第 2、3 页和同名目录内的 Markdown。按页分别核对主结局、纳入人数和实际分析人数。列出原文、编号、反例和待查数字。提交后回读。
```

- `research_paper`：`folder` 列一层目录，默认 20 项，用 `limit` 和 `offset` 分页。`file` 读取材料，每次最多 6,000 字符。PDF 物理页码从 1 开始，先按 `next_offset` 续读同页；有 `next_page` 后换页并把偏移归零。跨页引文按来源拆开保存。`markdown` 列出 PDF 同名目录中最多 5 个 MD 路径，需另读，不能当作 PDF 页码依据。拒绝链接和目录联接。扫描件需先 OCR，表格和双栏需比对原版。
- `research_know`：本地离线检索，无模型调用。双击启动脚本时自动增量同步 `papers/` 到 `.know/index.sqlite`（可用 `KNOW_DB` 指定路径），优先索引配套 OCR Markdown。旧索引提示 `needs_sync` 时先运行 `sync`；首次升级会重新提取，保留上标、空白与 PDF 版面。`doi_map.json` 按文章目录匹配。`search` 用 FTS5 和中文 LIKE 查找段落及预提取的 claim；`read_anchor` 按 `cite://<paper_id>/<p8位锚点>` 回读，核对文件摘要，只把目标段 `content` 存为 O 来源。邻段 `context_only` 和 claim 仅供定位。锚点重复时按路径和页码重读。`verify_quote` 的 `matched` 仅表示索引段落有连续匹配（合并空白）；相似文句最多为 `partial`，均不产生 O 来源。另有 `paper`、`validate` 和 `flag`（只标不删）。
- `research_prep`：默认可用 `status` 查看预处理就绪情况、`sync` 离线同步整个 `papers/`。`prep` 可调用外部服务、上传内容或重命名文件，需用户当轮单独一行写 `允许联网预处理 目录 步骤`，步骤为 `ocr`、`match`、`verify`、`report`、`bibtex`、`rename` 或 `all`。目录用相对于 `papers/` 的子目录名，根目录写 `papers/`。如需 `--llm-verify` 或 `--dry-run`，按此顺序把所选参数附在同一行。`--dry-run` 只适用于重命名预览，不能确保其他步骤离线。含离线要求时阻止 `prep`。私有论文请只用 `status`、`sync`。
- `websearch`：沿用 OpenCode 已配置的搜索服务。最多保留前 12 条结果，每条最多 1,500 字符。搜索摘要仅供定位；把原论文放到 `papers/` 再核实全文。
- `commit_research_state`：调用 [Ichnia 的增量合并](../Ichnia/harness/recipe/web_search/agent/state_delta.py) 和 [校验器](../Ichnia/harness/recipe/web_search/agent/research_state.py)。检查版本、引用关系、连续引文、URL 与来源位置。草稿含 `[E编号]` 时也检查其引用。校验失败保留旧版。以 `committed: true` 和后续回读为准，模型仍可能跳过提交。
- `research_recall`：默认回读最新状态和最多 30 条近期来源索引。`observation_id`、`version`、`check_last_answer`、`review_last_answer` 单独使用。提交要求本轮有与 `base_version` 一致的最新回读。历史快照、单条来源、压缩索引或复核报告都不能授权提交。

### 分批核对 dSERS 文献

先确认当前使用获准的本地模型和档位。下面是示例路径，换成 `papers/` 下的真实相对路径。一次只指定少量论文和页码，在同一课题会话中逐批追加。

```text
/research 不联网。先回读本课题状态，只读 A.pdf 第 2 页和 B.pdf 第 4 页。分别记录分析物、样品基质、检测限（LOD）、单位、LOD 的计算定义和重复次数。每项给原文、物理页和编号，区分独立样本与重复测量。无法确认的表头或误差定义记为待查，不跨栏拼接。列出哪些数据能直接比较、哪些不能，并保留不支持原假设的证据。提交后单独回读。
```

紧接着用 `/research-check`。若 `numeric_unbound` 非空，按编号回到原页核对；保留普通引文，能明确对应同一行单个结果时再补 `measurement`。同一 PDF 的配套 Markdown 只作交叉核对。下一批可这样继续：

```text
/research 不联网。回读上次提交的版本、反证和待查项，只追加 C.pdf 第 3 页。沿用上一批的比较条件，逐条说明新增证据改变了哪些判断。保留原始数值、差异和未决问题，提交后单独回读。
```

## 统计核对的范围

`research_paper` 对部分有明确标签的均值、中位数、EF 和 Markdown 表格提供最多 3 条 `field_hints`。每条提示先通过本地字段校验，仍须对照本条 `content` 和研究问题决定是否引用。提示不创建 E 编号，也不会推断研究角色。

普通 PDF 读取有时会把上标压成 `10-13 M`。`superscripts` 仅记录同次读取的普通文本及版面唯一匹配、字号缩小且基线抬高、后接摩尔浓度单位的连续字形。分开绘制的正负号与指数数字还要核对基线、字号和间距。`offset` 从本条 O 的开头按字符计数，从 0 开始。保留 `quote` 中的原样文字，用提示中的上标形式填写 `measurement.value`。缺少字形依据时不推断。此功能使用固定版本 pypdf 的版面接口，字体、旋转、分散绘制的字符等可能无法识别。

Markdown 的 `inline_powers` 最多提示 3 处行内公式及其紧邻的摩尔浓度单位。例如 `\( 10 ^ { - 17 } \) M`、`$2.60 \times 10^{-9}$ M`，`value` 保留开闭定界符、空格、符号与数字，`unit` 填 `M`。不能截短上标、去掉公式定界符或省略单位。指标和实验条件仍须来自同条引文。两种文件分别存证。

部分带上标依据或行内公式的 LOD、LOQ 短句也有 `field_hints`。例如 `LOD $10^{-9}$ M in serum.` 的 `condition` 可填 `serum`。提示只摘录紧随单位的条件，分析物、基质或方法须按上下文另行确认。`companion_notation_differences` 提示配套文件的数值写法不同、精度和其他已记录字段一致；单位、有效末位或其他字段不同仍需回查。

`research_paper` 的 `layout:true` 使用 PDF 版面提取，页码相同，字符偏移和普通视图互不通用。请从 offset 0 开始，对照普通视图和原页逐项看表头、单位、图注、脚注。双栏、扫描件、旋转文字和断表仍可能错序。PDF 与配套 MD 的差异请分别留证，记入 conflicts。

含数值的数据可在 evidence 中附加 `measurement`。程序接受单行或同栏连续 2–4 行正文，要求折行前一行有足够文字且无句末标点，不跨宽空白、空行或明显的图注脚注边界。普通 PDF 提取还要与同次读取保存的版面核对。Markdown 表格须由 `research_paper` 取得同一条 O 来源中的完整表头、分隔行及唯一数据行，`quote` 复制整行数据，`table_header` 复制整行表头，`condition` 用该行的条件原文。表头与单元格单位冲突时保留为待查项。例如正文 `Group A signal mean 3.20 ± 0.12 mM (SD) n=24 95% CI [3.1, 3.3]`：

```json
{"origin":"reported","condition":"Group A","metric":"signal","statistic":"mean","value":"3.20","unit":"mM","error":"0.12","error_type":"SD","n":"24","level":"95","low":"3.1","high":"3.3"}
```

上例中 `signal` 是指标，`mean` 是统计量。若提交回执的 `label_issues` 含 `label_in_metric`，把 `metric` 中的统计词移到 `statistic`，保留原始 `quote` 和已核对的 `error`、`error_type`。`label_in_condition`、`label_in_context` 分别指组别和其他分层字段占用了标签。`missing_*`、`wrong_*`、`unsupported_*`、`ambiguous_*` 分别提示漏填、错填、原文缺少依据或有多种解读。若同一编号的测量连续两次被拒，改存普通引文、`unbound_reason` 和带编号的待查项。

各字段照录字符串，保留科学计数法（如 `1.2 × 10⁻¹³`、`3.4 × 10^7`）。无量纲指标（如 EF、R²）`unit` 填 `dimensionless`；范围值填 `range_low`/`range_high`；不等号填 `comparator`；按原文可附加 `analyte`、`matrix`、`method`、`concentration`、`control`、`replicate_type`（未明写填 `unspecified`）。作者报告填 `observed`，SD 与 SE 分开，未定义 ± 填 `unknown`。`2/3` 自算百分比用 `inference`、`origin=calculated_percent`；模型推断值标 `origin=inferred` 与 `inference`（不计入已绑定报告数）。无法可靠绑定的数字引文保留普通引文并填 `unbound_reason`（与 `measurement` 互斥）及待查项。可用 `study_role` 区分 `primary_study`、`review_citation`、`duplicate_report`、`unspecified`。`comparison` 提供有出处的跨论文比较矩阵 `matrix`、同源/DOI 提示、PDF 与配套 MD 分歧 `companion_disagreements`、不同基质 `non_comparable_matrices` 与单位差异 `unit_mismatches`。`missing_opposing` 是未引的已标反证；ready 草稿须引用全部已标反证。条件是否等价、分析物和基质是否可比、研究是否独立、因果关系及证伪均需人核实。程序只能查已收录的反证。

裸写 `10-13` 或 `10−15` 可能是范围、减法或上标丢失，不能直接按指数绑定。保留有乘号的 `1.2 × 10-13`、明确上标、LaTeX 与 HTML 上标；原文明示范围时 `value` 照录两个端点及连接符。近似符号也要写入 `comparator`，`ng / mL` 不得截成 `ng`。新增或修改含 `unbound_reason` 的证据时，在 `next_checks` 中写明编号和动作，如 `[E3] 核对表头单位`。其他证据的任务不能替代。历史缺项不会自动补写。

检测限和定量限的判据填 `limit_definition`，与 `statistic` 分开。虚构例句 `The dSERS assay for RNA-X in serum at 5 nM achieved an LOD of 2.0 fM (S/N = 3).` 中，`concentration` 为 `5 nM`，`value` 为 `2.0`，`unit` 为 `fM`，`limit_definition` 为 `S/N = 3`。只接受结果后紧邻的括号判据或同一 Markdown 行的唯一判据列，支持 `S/N`、`SNR` 等号阈值与 `3σ/slope` 这类公式。实验浓度须另有明示，保留完整数值和单位。未覆盖的句式或公式保留原文待查，勿改写以适配提示。

上例与 `For RNA-X in serum at 5 nM, dSERS yielded an LOD of 2.0 fM.` 这两类短句能按位置核对 `analyte=RNA-X`、`matrix=serum` 和 `method=dSERS`。其他句式仍需人工核对角色。Markdown 表格中的分项字段须照录对应列的完整单元格；缺方法列时请留空，不能借用基质列。正文的 `n=4` 或表格唯一的 `n`、`Sample size`、`样本量` 列只能确定数量。填写 `replicate_type` 还需明确短语（如 `technical replicates`）或唯一的 `Replicate type`、`重复类型` 等列。否定、混合类型和含义不明的描述保留原文待查，类型可省略或填 `unspecified`。

`comparison.needs_recheck` 列出按当前规则无法复核的历史绑定，旧快照仍保留，比较时排除。`comparison_gaps` 提醒检查方法、单位、对照或误差类型等缺失或不同的字段。跨文件矩阵逐行列 `observation_id` 和 `not_recorded`，后者只说明本条记录未填写或未定义，须核实字段是否适用及原文是否另有说明。`reported_field_counts` 按作者报告值统计字段覆盖；`reported_gaps` 按对象、基质或场景、方法、适用的实验浓度和判据列出缺项编号。只能从同一引文补录，缺项本身不构成反例。

`opposing_records` 统计已标反证的不同证据编号数。`opposing_groups` 按路径、配套文件或 URL 归组并保留每个编号；`opposing_documents` 是组数，`opposing_primary_documents` 只计其中含本地 `primary_study` 反证的组。仍须逐条核对和引用，角色与分组都不能证明独立实验数。矩阵最多显示 40 行，注意 `matrix_total` 和 `matrix_truncated`，上述计数覆盖全部记录。

查看超过 40 行的矩阵或大快照时，按 `comparison_start` 给出的参数调用，例如 `research_recall({"version":2,"comparison_offset":0})`。保持版本不变，每次把 `next_comparison_offset` 作为下一页偏移，直到返回 `null`。`comparison_rows` 每页最多 10 条，按全部证据的原顺序排列；`binding` 另标 `unbound`（无测量绑定）和 `needs_recheck`（旧绑定待核）。计数覆盖整版。原文用 `version` 和 `evidence_id` 另取。分页只读，提交前须重新从最新索引开始连续回读完整快照。

多篇论文的字段重复较多时，每页可加 `"comparison_compact":true`。把**当前页**的 `comparison_common` 与本页每一行合并，换页后重新取。只有每行都存在且完全相同的条件、指标、单位等字段才会共用。数值、来源、编号、绑定状态和反证标记保留在各行。默认仍逐行列出全部字段。

只想知道两次提交之间改了什么，可用 `research_recall({"version":3,"change_offset":0})` 看 v2 → v3 的变化。按 `next_change_offset` 继续，直到 `null`，每页最多 15 项。跨多版时依次读每一对相邻版本。例如要查 v1 → v3，先看 v2，再看 v3，这样能看到中途增加又撤回的反证。`opposing` 单列反证身份变化，`before` 和 `after` 标明方向。证据仅列编号及来源索引，另按版本和证据编号取原文；`omitted` 表示超长内容需回读完整快照。变更页忽略排序，涉及两版，不能据此通过单版复核或提交。提交前重新完整回读最新版。

`condition_differences` 按研究条件列出关联文档间的字段文字差异及证据编号。只用本地作者报告值，排除标为综述转引或重复报告的条目。`pending_comparisons` 提示仅存在需核对的单位、浓度或判据差异。例如 `1 nM` 和 `1000 pM` 不自动换算，也不能单凭写法认定有反证。不同判据体系需要另查定义。`shared_doi_groups` 提示已提交的 quote 或 URL 中重复出现的 DOI，可能只是共同引用了背景论文。未匹配到 DOI 也不能证明独立。

原条件已关联至少两组本地文档时，更新其证据列表并加入新文档组，须在 `investigated.add` 的 `outcome` 中逐组注明新编号和维持或改变判断的理由，如 `[E4] 样本基质待核，直接排名仍未决`。配套文本与对应 PDF 同组，综述转引和重复报告不计入。撤回反证标记、更换反证原文或来源也须在新 `outcome` 中写明对应编号和理由。只在 `path` 写编号或仅填编号与标点会被拒绝。程序检查记录结构，理由是否充分须人工判断。

同一证据反驳多个条件或候选时，只撤回其中一处也要写明理由。若它仍是其他条件或候选的反证，变化页用 `opposing_link` 标出变动的关联及其 `owner_id`，终答仍需引用这条证据。跨版回读遇到裁剪后，即使完整重读最新版，混版回答也不能按单版复核。

`matching_reports` 列出不同文档中已填测量字段相同、数值和精度一致的作者报告编号。优先核对是否为综述转引或同一批样本。相同结果也可能来自独立实验，字段缺失、条件措辞不同可能漏报。`primary_study_documents` 只统计标记为原始研究的文档数。

## 长会话与检查点

普通研究轮保持工具说明和历史消息稳定，在执行时检查。已有 4 次来源采集、28 条工具结果或估算上下文达到 90,000 字符时，后续采集会提醒。达到 6 次来源采集、24,000 字符来源回执、回读发现至少 6 条新增来源，或上下文达到 120,000 字符且有未提交来源时，暂停 `research_paper` 和 `read_anchor`，先提交再单独回读。每轮按 36 条完成的工具结果、连续提交期间 6 次明确拒绝限制后续研究工具。同批调用可能超出，压缩或新输入可重置计数。明确要求不提交时可只读。字符估算与模型 token 窗口不同。

OpenCode 完成压缩后，插件从本会话的数据库加载进度、关键证据、反证、冲突和待查索引。`since_commit` 表示上次提交后新增的来源数，旧版本无法确定时为 null。索引会省略长内容；模型仍需调用 `research_recall({})`。快照超过 10,000 字符时返回 `partial: true`。要继续提交，先取最新索引，再用 `{"version":2,"part":1}` 等逐次单独读完同一版的所有分段，按序连接 `state_json`。调整 `part_size` 时从第 1 段重新开始。若压缩或回执被裁剪，先重取最新索引。超大快照可能用尽当轮 36 次工具额度。

最新索引的 `read_budget` 显示剩余工具次数、建议的 `part_size`（默认 10,000 字符，最多 16,000）和估算次数。回执标为裁剪或无法解析时，重取索引后如见 `retry_smaller=true`，按建议的 6,000 字符从第 1 段重读。插件按 `state_sha256` 核对拼接内容，等长但内容不符时也不能提交。提交前按当前快照大小估算读完、提交、取新索引及读完新版本的成本；提交后 `confirming=true` 只算剩余分段。`fits=false` 时建议先只读检索；新材料、版本增长和重试仍会占用额度。若上一条研究助手记录含完整用量，插件另按输入加缓存读写计数，160,000 token 提醒，达到 196,608 且有待提交来源时暂停采集。压缩后重新计数；窗口大小和自动压缩仍由 OpenCode 管理。

模型停止时，若发现未提交的新读取、缺回读、缺编号或明确误引，插件最多再请求一次纠正。首答可能已经显示，请看完更正和检查结果。纠正会增加本轮模型调用，无法保证模型一定修正或提交。提前排队下一条消息可能跳过空闲回调；连续步骤发现前一条终答仍有问题时会尝试补充提示，不自动重答。建议等待本轮结束后再复核。

检查结果中的 `unlinked_quotes` 是没有紧跟证据编号的双引号文字总数。提示最多列出前 4 处右引号所在的行号和全文引文序号，按回答原始文本计算，屏幕自动换行不算新行。遇到这类问题时，保留已匹配的原文和编号；真正的直接引文从 `citation_examples` 复制并核对来源，转述和术语去掉双引号，仍标明依据。即使全部数字已绑定，终答也可能因这一项返回 `issues`。

`recovery.original_question` 预览最多 1,500 字符；`user_revisions` 预览最近 5 条已提交的修订，每条最多 600 字符。能关联完整问题时会给出 `prompt_id`，去重使用全文。首次提交前也能用 `research_recall({"prompt_id":1,"offset":0,"length":1500})` 读取已记录的用户提问，从 `first_prompt_id` 到 `latest_prompt_id` 按序核对，长问题按 `next_offset` 继续。研究工具执行时和压缩前，记录当时可见、有消息 ID 的最新用户提问。旧库、两次记录间未触发工具的提问及已裁剪内容可能缺失。压缩后若原指令要求不提交或没有提问记录，等待新的用户指示；联网预处理须重新授权。

`tracked_from` 是开始跟踪的来源号；`unlinked_count` 统计从该编号起从未进入证据表的来源，包括不相关的阅读，提交其他材料不会清零。`research_recall({"unlinked_after":0})` 每次列 10 条，按 `next_after` 继续。用 `{"observation_id":"O1","offset":0,"length":1000}` 分段重取被裁剪的来源。`{"version":2,"evidence_id":"E3"}` 只取单条证据，`{"version":2,"query":"miRNA-21"}` 或 `{"version":2,"opposing_only":true}` 每次取 15 条，保持版本和检索条件不变，将 `next_match_offset` 传给 `match_offset` 续查。以上局部回读不授权提交。

## 数据与使用范围

`.research/<会话 ID>.sqlite3` 以明文保存材料片段、普通 PDF 对应页的版面文本、采集到的完整用户问题、各版状态和深度复查进度；`.know/` 存放跨会话共用的全文索引。请勿在提问中包含凭据。删 OpenCode 会话不会删除这些库。分享项目时请排除 `.research/`、`.know/`、SQLite 附属文件和私有论文。

模型沿用当前 OpenCode 的选择。插件在当前可见用户消息含“不联网”“禁止联网”“不要联网”“离线”或“仅看附件”时隐藏 `websearch`。这只影响本轮工具列表，不提供网络隔离。远程模型会收到工具读出的文本。使用私有材料前请确认模型和数据策略，每轮写明不联网。公开联网验证请另开会话，查询词会交给现有检索服务。

## 本机验证

本机已配置的 Qwen 路由可用以下命令单独试跑。`#xhigh` 是 OpenCode CLI 的档位写法。此命令会调用本地模型并创建会话，项目未固定模型。

```powershell
opencode run --model 'magpie/group/local-origin-qwen4-35b-a3b#xhigh' '只读 demo.md，不联网。比较命中率和用时，列出原文、证据编号和局限。'
```

插件和命令仅在该目录及其子目录生效，其他工作目录的默认智能体不变。项目需要保留同级 `../Ichnia/harness/`。使用 OpenCode 2.7.0、`uv` 和 Python 3.12；不需要下载 Ichnia 权重。以下命令都在 `ResearchLab` 下运行。测试用 Node.js 22、临时目录和虚构数据，不调用模型。初始化及需要依赖的操作通过 `uv --offline` 使用本机缓存；回读、引用检查等仅需标准库的操作直接启动 uv 选定的基础 Python。若清过缓存，首次运行 Python 测试时去掉 `--offline` 补齐依赖。

```powershell
node --check .opencode/plugins/ichnia.js
uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v
node --test test_plugin.mjs
```

测试大状态回读和提交性能时，把 Python 命令末尾的 `test_bridge.py -v` 换为 `benchmark_local.py`；加 `--startup` 单测两种进程启动路径的 Markdown 读取耗时。列目录和读 MD/TXT 与回读一样使用基础解释器，PDF 和提交仍需离线 uv。基准只在临时库生成虚构数据，不读私有论文或原有研究库。真实模型验收另用 `validate_local.py`，参数和本机归档说明见 [验证记录](VALIDATION.md)。如需强制重新加载插件，在 OpenCode 中执行 `/reload`。

`benchmark_local.py --comparison` 用 60 份虚构 Markdown 校验矩阵分页、反证和三种分段宽度的整版摘要，并报告进程内耗时。`benchmark_local.py --duplicates` 在临时库中对比 5,000 个来源的查重耗时。Node 测试会终止并重启专用插件测试进程，模拟 OpenCode 的历史记录与模型输出，不会终止正在使用的 OpenCode。

本地模型验收一次选一个场景：`--four-synth` 分两轮读四篇虚构材料；`--compact` 在临时项目降低压缩阈值并重启两次；`--resume` 保留项目默认阈值，三次独立启动，第三轮依次单独取最新修订指针、第一版查询、第二版反证和用户约束；`--large-recovery` 在虚构项目预置大快照，故意截断一次首段回执，检查重取索引、逐段读完、单次提交和新版确认；`--deep` 复查虚构统计回答；`--deep-loss` 丢弃首个真实复查回复，在同一进程按原命令 ID 续跑并核对预算。以上均会调用本地模型。故障注入和重启均不能证明实际发生了自动压缩或平台裁剪。

两项深度复查实验使用独立的虚构题。验收脚本预置一条证据，引导模型在首答照抄两处错误：把标准差说成标准误、宣称普遍因果。首答须与平台实录一致。复查仅拿到原题、实际回答和保存的研究材料。验收要求入选的重答保留整行引文、明确解释标准差且限制因果外推。判断使用这道题专用的文字规则。

- `--deep-repair`：仅在测试副本取消 `supported` 时提前结束的分支，跑满三轮，要求至少两份合格重答参与选择。常规复查仍可提前结束。
- `--deep-restart`：保留常规提前结束逻辑，用独立的 OpenCode 数据目录和会话库。仅在本次 `--standalone` 专用服务内，第三次额外生成返回后、记录回复前让该服务退出。重启后按原命令续跑，核对原问题、首答、候选、审计及丢失回复的预算。测试目录随实验清理。两项实验的每条复查命令仍最多 8 次额外请求。

其他虚构验收也会调用本地模型，每次只运行一个参数：

- `--assay-synth`：分两批提供 PDF、Markdown、TXT。对照独立答案逐一检查实际保存的字段、来源角色、浓度换算、反例、判断修订及终答原文。修订记录与终答分别要求完整等式、不等式和明确理由，状态标签、疑问或否定反例不能单独充当理由。该检查只适用于本虚构题的指定格式。`--assay-control` 使用相同问题和校验规则，仅在临时副本隐藏 `field_hints`。须分别报告两组实际结果。
- `--assay-pair`：一次备好上述两份隔离项目，核对代码只有隐藏提示这一处差异，依次运行带提示组和无提示组。任一组答案失败则整个对照失败；若发生路由、助手记录或版本副本异常，立即停止。单组首批失败时不会进入该组第二批。
- `--history-synth`：三次独立启动。首轮回读后脚本导入两版虚构记录，第二轮由模型按补充约束核对样本、撤回误列的反证并更换待查项。第三轮回读两对相邻版本、当时的证据和两条长问题，核对变更顺序和约束。反证编号须保留英文方括号。该场景不改变压缩阈值。
- `--overnight-start`：完成上述前两轮，在工作区根目录下的 `local-acceptance-overnight/` 保留虚构项目、会话关联和校验摘要。已有目录时拒绝覆盖。请保留原目录、OpenCode 归档会话及同级 `Ichnia/`。本机日期晚于保存日期后，运行一次 `--overnight-resume`，由原会话完成第三轮。日期、目录、会话及摘要不符时会停止；成功后 `overnight.json` 改名为 `overnight-completed.json`。若中途失败，保留现场供核对。
- `--window-synth`：保留默认压缩设置，在同一会话分两次通过标准输入发送虚构的长序列。按 256,000 窗口、默认预留 15% 验收，每次都须有至少 217,600 的实测单步输入、平台完成的自动压缩和只读恢复标记。压缩后必须先单独回读最新索引，再取未提交来源和原问题约束；后两项可并行。`cycle_tokens` 按消息 ID 去重，计入本轮压缩前后实际助手的输入和缓存，压缩请求另计。仅用累计输入、重启或 `--compact` 的低阈值结果不能通过该项。
- `--comparison-synth`：通过读取和提交流程预置 60 条虚构记录，由模型只读固定版本的 6 页比较、单条命中证据及完整快照。验收要求只输出命中记录的整行原文及紧随其后的编号，并检查版本和来源数量不变。
- `--comparison-compact`：同一题每页指定 `comparison_compact=true`，将当页 `comparison_common` 与每行合并后按全量字段核对。`page_bytes` 是六页回执的 UTF-8 紧凑 JSON 字节数；实际输入和缓存用量见 `turn_prompt_tokens`。

分批字段、比较分页和历史回读的评分轮会核对提交的问题和会话实际收到的文本，以及 CLI 终答和最后一次 idle 记录。使用 Windows `.cmd` 或 `.bat` 启动器时，验收脚本会在运行前拒绝含换行符的参数。测试数据及评分规则见 `validation_fixtures.py`、`validation_history.py` 和 `validation_review.py`。深度复查实验会重新审计每份已保存候选的引文与统计冲突；`review generation tokens` 单列辅助生成输入，含缓存和中断前已返回的回复，记录缺失时显示 `None`。

`--platform-clip` 另用虚构的多字节文本让首段超过 50 KiB，不注入故障、不改平台上限。必须实际观察到该段的裁剪标记、重取索引和完整恢复才通过。`turn_prompt_tokens` 仅统计最后一条用户消息后的可见助手输入（含缓存），缺少记录或跨过已完成的压缩时为 `null`，不代表零成本。

`--two-papers` 和 `--three-papers` 使用真实私有材料，须先核对指定本地路由、使用范围及存档说明。后者首批仅暴露两篇 PDF，第二批追加第三篇 PDF 和第一篇的配套 Markdown。各轮分别查看快照的 `bound_by_origin`、旧证据保留数和终答的 `status`、`issues`、`flags`。另看 `revision checks` 中的原问题保留、新论文关联、修订依据、配套分组和重复报告角色。`ranking basis` 只列已记录字段的文字差异，单位写法不同仍需核实能否换算。
