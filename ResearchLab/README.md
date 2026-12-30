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
- `/research-review-deep`：耗时较高，仅手动选用。最多 3 轮审查和 3 次按反馈重答（C1–C3），再从 C0 和合格重答里选择，选择格式错误可重试一次。每次同一模型和档位、隔离输入、无工具，最多 8 次额外调用，每次最多 16,000 字符、4,096 输出 token。文字核验不通过或漏掉已标反证的重答不入选并记录 `reject_reason`。`rounds` 记录每轮受检对象，`last_checked_id` 标明最后受检候选，`unchecked_candidates` 显式列出未经模型自检的候选（如 C3），`candidate_audits` 为选择器提供全部候选的程序核对提示；每轮进度写入 `review_journal`，中断后同命令 ID 可断点续跑。`fallback:true` 表示保留原回答或最近可用重答。模型或隔离失败时不选。复查结果仅供参考，不覆盖原答。

### 怎样读检查结果

- `[E1]` 表示已提交的证据；`O1` 是工具保存的一段来源。多条证据分开写，如 `[E1][E2]`。检查会核对编号、证据绑定的来源位置、URL 和保存的原文。
- 直接引文用 `“连续原文”[E1]` 或 `"连续原文"[E1]`。引文必须是该条证据 `quote` 的连续片段，匹配时合并空白。普通转述不加双引号。检索片段的编号会单列在 `snippet_ids`。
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
- `research_know`：接入 `paper-tools/know` 的零 LLM、离线本地知识库检索与段落锚点回读工具（数据存 `ResearchLab/.know/index.sqlite`，也可用 `KNOW_DB` 指定已有知识库）。双击 `启动科研模式.cmd` 时会自动增量同步 `papers/` 中的 PDF/MD/TXT 与 `doi_map.json`（优先索引配套 OCR Markdown）。支持 `search`（FTS5 + 2 字中文 LIKE 检索全库 claims 与段落）、`read_anchor`（按 `cite://<paper_id>/<p8位锚点>` 精确回读段落并自动记录为可引用的 `O` 编号来源）、`verify_quote`（针对本地全文自动核对草稿主张或引文）、`paper`、`validate`、`sync` 与 `flag`（只标不删）。
- `research_prep`：给 `research` 智能体直接调用的受控预处理与建库工具（不开放通用 `shell`）。支持 `status`（检查 `paper-tools`/OCR/LLM 就绪状态与未配 MD 的 PDF 数，不输出密钥）、`sync`（零 LLM 离线增量同步至 `.know/index.sqlite`）以及 `prep`（对 `papers/` 内指定子目录运行 `paper-tools/paper-prep` 的 `ocr → match → verify → report → bibtex → rename` 流水线并自动同步索引；用户要求“不联网/离线”时程序自动拦截 `action="prep"`，仅允许 `status` 与 `sync`）。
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

`research_paper` 的 `layout:true` 使用 PDF 版面提取，页码相同，字符偏移和普通视图互不通用。请从 offset 0 开始，对照普通视图和原页逐项看表头、单位、图注、脚注。双栏、扫描件、旋转文字和断表仍可能错序。PDF 与配套 MD 的差异请分别留证，记入 conflicts。

含数值的数据可在 evidence 中附加 `measurement`（支持单行、非 layout 连续双行正文，或配合 `table_header` 绑定 Markdown 表格单元格），如原文 `Group A signal mean 3.20 ± 0.12 mM (SD) n=24 95% CI [3.1, 3.3]`：

```json
{"origin":"reported","condition":"Group A","metric":"signal","statistic":"mean","value":"3.20","unit":"mM","error":"0.12","error_type":"SD","n":"24","level":"95","low":"3.1","high":"3.3"}
```

各字段照录字符串，保留科学计数法（如 `1.2 × 10⁻¹³`、`3.4 × 10^7`）。无量纲指标（如 EF、R²）`unit` 填 `dimensionless`；范围值填 `range_low`/`range_high`；不等号填 `comparator`；按原文可附加 `analyte`、`matrix`、`method`、`concentration`、`control`、`replicate_type`（未明写填 `unspecified`）。作者报告填 `observed`，SD 与 SE 分开，未定义 ± 填 `unknown`。`2/3` 自算百分比用 `inference`、`origin=calculated_percent`；模型推断值标 `origin=inferred` 与 `inference`（不计入已绑定报告数）。无法可靠绑定的数字引文保留普通引文并填 `unbound_reason`（与 `measurement` 互斥）及待查项。可用 `study_role` 区分 `primary_study`、`review_citation`、`duplicate_report`、`unspecified`。`comparison` 提供有出处的跨论文比较矩阵 `matrix`、同源/DOI 提示、PDF 与配套 MD 分歧 `companion_disagreements`、不同基质 `non_comparable_matrices` 与单位差异 `unit_mismatches`。`missing_opposing` 是未引的已标反证；ready 草稿须引用全部已标反证。条件是否等价、分析物和基质是否可比、研究是否独立、因果关系及证伪均需人核实。程序只能查已收录的反证。

`shared_doi_groups` 提示已提交的 quote 或 URL 中重复出现的 DOI，可能只是共同引用了背景论文。未匹配到 DOI 也不能证明独立。撤回反证标记、更换反证原文或来源须同步在 `investigated.add` 的 `outcome` 中注明 `[E编号]` 和理由；程序仅检查记录存在，理由是否充分须人工判断。要区分“未找到符合条件的数据”“已有不支持假设的结果”和“预先定义的假设在给定条件下被证伪”。

## 长会话与检查点

模型可自行提交。累计 4 次有效来源调用后提醒，6 次或来源 JSON 达 24,000 字符时暂停采集，缺回读时只留回读，已回读时只留提交。恢复时如有 6 条以上新增来源也可回读原片段。成功提交后只留回读，单独回读后才折叠发送给模型的长来源，原记录仍在。每个可见研究轮最多按 36 条工具结果、6 次明确拒绝控制后续工具；同批调用可能超出，压缩或新输入可重置计数。插件不能强制作答模型一定发出提交。明确要求不提交时可只读。

OpenCode 完成压缩后，插件从本会话的数据库加载进度、关键证据、反证、冲突和待查索引。`since_commit` 表示上次提交后新增的来源数，旧版本无法确定时为 null。索引会省略长内容；模型仍需调用 `research_recall({})`。快照超过 10,000 字符时返回 `partial: true`，用 `{"version":2,"part":1}` 等按 `parts` 取齐同一版本并顺序连接 `state_json`。不要把摘要当成论文原文。

模型停止时，若发现未提交的新读取、缺回读、缺编号或明确误引，插件最多再请求一次纠正。首答可能已经显示，请看完更正和检查结果。纠正会增加本轮模型调用，无法保证模型一定修正或提交。提前排队下一条消息可能跳过空闲回调；连续步骤发现前一条终答仍有问题时会尝试补充提示，不自动重答。建议等待本轮结束后再复核。

回读中的 `recovery.original_question` 在首次成功提交时从可见首个研究提问中保留最多 1,500 字符，`recovery.user_revisions` 保留最近 5 条后续用户约束修订；已压缩或旧库可能为空。`tracked_from` 是开始跟踪的来源号；`unlinked_count` 统计从该编号起从未进入证据表的来源，包括不相关的阅读，提交其他材料不会清零。`research_recall({"unlinked_after":0})` 每次列 10 条，按 `next_after` 继续。用 `{"observation_id":"O1","offset":0,"length":1000}` 分段重取被裁剪的来源，偏移相对 O1。`{"version":2,"evidence_id":"E3"}` 只取单条证据，`{"version":2,"query":"miRNA-21"}` 或 `{"version":2,"opposing_only":true}` 按关键词或反证筛选。完整快照截断可固定 `part_size:1000`，从 part=1 重取。以上局部回读与检索均不能授权提交。

## 数据与使用范围

`.research/<会话 ID>.sqlite3` 以明文保存材料片段、首个研究提问摘要（最多 800 字符）和各版状态，独立于 OpenCode 会话记录。请勿在提问中包含凭据。删会话不会删除这些库；需要清理时先关闭相关会话，再删除相应数据库。分享项目时请排除 `.research/` 和私有论文。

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

测试大状态回读和提交性能时，把 Python 命令末尾的 `test_bridge.py -v` 换为 `benchmark_local.py`。它只在临时库生成虚构数据，不读私有论文或原有研究库。真实模型验收另用 `validate_local.py`，参数和本机归档说明见 [验证记录](VALIDATION.md)。如需强制重新加载插件，在 OpenCode 中执行 `/reload`。
