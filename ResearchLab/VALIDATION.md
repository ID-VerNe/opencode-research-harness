# ResearchLab 验证记录 · 2026-12-30

环境：Windows、OpenCode 2.7.0、Node.js 22、uv 离线缓存、Python 3.12。科研模型测试均在专用会话运行，核对 OpenCode 的 `providerID=magpie`、`id=group/local-origin-qwen4-35b-a3b`、`variant=xhigh`。这是 OpenCode 记录的路由与档位；没有检查服务端的权重文件。模型与全局配置保持原样。

## 本轮 P0–P4 开发与验收（2026-12-30）

**交付检查：插件语法通过，Python 27/27、Node 6/6、`benchmark_local.py` 通过。**（受当前沙盒对 Windows Junction 限制，本轮命令通过 `--python 3.12.12` 与 `UV_PYTHON=3.12.12` 运行，未修改默认 `3.12` 行为与全局配置。）

- **P0 离线单元测试通过**：新增 `test_dsers_scientific_notation_ranges_comparators_and_dimensionless` 与 `test_markdown_table_header_binding_and_prose_wrap`。验证科学计数法（`1.2 × 10⁻¹³ M`、`3.4 × 10^7`）、无量纲单位 `dimensionless`（拒剥离物理单位）、不等号 `comparator`、范围值 `range_low`/`range_high`（拒倒置）、Markdown `table_header` 表头列精确绑定（拒跨列）、非 layout 连续双行正文折行（仍拒短标签与跨栏宽空白）、`analyte`/`matrix`/`method`/`concentration`/`replicate_type`、`origin=inferred` 独立统计、`unbound_reason` 互斥校验与 DOI 余数剥离。
- **P1 离线单元测试通过**：新增 `test_multi_paper_synthesis_matrix_roles_and_revision`。4 篇合成 dSERS 论文验证 `study_role`（`primary_study`/`review_citation`）、`comparison.matrix`、`unit_mismatches`（`fM` vs `pg/mL`）、`non_comparable_matrices`、`primary_study_documents`、无反证宣称证伪提示，以及新增反对论文后在 v2 修订 `C1` 状态并保留原证据与 `investigated` 依据。
- **P2 离线与模拟通过**：新增 `test_topic_revisions_and_evidence_query_filter` 及 `test_plugin.mjs` 上下文重负载检查点测试。验证 `topic_revisions` 保留并去重后续用户约束、固定 `version` 的 `query` 与 `opposing_only` 检索（不返回 `base_version`）、以及总出站上下文 ≥ 120,000 字符且存在未提交来源时提前触发提交检查点。默认 256k 窗口自然长会话尚未实测。
- **P3 离线与模拟通过**：`test_plugin.mjs` 扩展覆盖 `last_checked_id`、`unchecked_candidates`（C3 显式标注）、`candidate_audits`（C0–C3 对称程序核对）、每轮 `reject_reason`，以及深度复查第 1 轮后遇瞬时异常中断、用相同 `request_id` 从 SQLite `review_journal` 断点续跑并完成选择（`resumed_from_round=1`）。
- **P4 离线与基准通过**：新增 `test_duplicate_paper_read_hint_and_wal_mode`，启用 SQLite WAL、`synchronous=NORMAL`、`busy_timeout=15000`；`benchmark_local.py`（1,000 来源、250 证据、21 版本）中位数：`commit` 30.22 ms、`resume` 6.18 ms、`latest` 7.29 ms、`evidence` 6.50 ms、`query` 6.93 ms、`unlinked` 5.59 ms。
- **真实本地模型测试（2026-12-30，本机 PowerShell 实测，严格使用 `magpie/group/local-origin-qwen4-35b-a3b#xhigh`）**：
  1. **`--dsers-synth`（通过，684.7 秒）**：29/29 主请求与 29/29 助手记录全部匹配指定路由；`context_ms=4.97 ms`（32 条消息）。产生 v1–v4，**4/4 数值引文全部完成结构化绑定（`bound=4`）**，证明真实模型可用新增的 Markdown `table_header`、无量纲 `dimensionless` 与科学计数法完成绑定；但过程出现 9 次提交拒绝（其中 8 次归类为 `other`）、1 次工具错误及末轮额外失败提交导致 `last idle` 报 `uncommitted`，暴露出提交拒绝原因分类不全与提示过重问题。
  2. **`--two-papers`（两轮完成，366.5 秒 + 320.6 秒）**：24/24 主请求与 24/24 助手记录全部匹配指定路由；`context_ms=2.69 ms`（15 条）与 `4.95 ms`（32 条）。第 1 轮 v1 `matched`（2 处引文、0 `issues`、0 `flags`），2 条数字证据未绑定但均正确填写 `unbound_reason`（`unbound_no_reason=0`）；拒绝轨迹明确暴露真实 PDF 首页绑定瓶颈：`['统计','单行']`（双栏摘要常跨 3 行以上，当前仅放行 2 行）、`['metric']`、`['数值']`（摘要同句常含其他上下文数字）。第 2 轮重启后从 v1 续至 v3，原证据 2/2 保留，新增配套 MD 证据至 3 条（`unbound_no_reason=0`）、1 条冲突、7 项待查；末轮 `last idle` 有 1 项 `issues`（非错页、非引文不匹配）。
  3. **`--deep`（严格验收通过，66.7 秒 + 172.1 秒）**：7/7 主请求、7/7 `generate` 辅助请求与 7/7 助手记录全部匹配指定路由；`context_ms=2.40 ms` / `3.31 ms`。研究轮 0 拒绝产生 v1（1/1 绑定、0 `issues`）。深度复查轮报告 `reviewed`、v1、7 次调用、`verdict=uncertain`、`last_checked_id=C2`、`unchecked_candidates=['C3']`、`candidates=['C0','C2','C3']`、`selection_attempts=1`、`resumed_from_round=0`、选 `C3`、`fallback=False`、`verification_passed=False`；第 1 轮 C1 因缺少右引号后 `[E编号]` 被程序拒绝并输出具体 `reject_reason`，未进入候选池。
  4. **路由观测补充**：本机实测期间发现 `ichnia.js` 动态增删 `event.tools`、改写 `event.system` 及原地折叠历史消息会导致 KV Cache 从 99.9% 跌至 0.00% / 66.17%（首字耗时由 0.68 秒飙升至 26 秒 / 11 秒），已建 GitHub Issue #1 跟踪。默认 256k 窗口自然长会话压缩与 4–6 篇多论文综合研究尚未实测。
- **Issue #1 / #3 / #5 / #2 离线修复与回归（已实现，离线/模拟测试通过，待本机真实 Qwen 复测）**：
  - Issue #1（KV Cache 保活）：`ichnia.js` 取消轮内动态增删 `event.tools`、动态 `event.system.push` 与原地折叠历史 `event.messages`；检查点与预算门控移至工具 `execute` 拦截返回，保持前缀字节级静态不变。
  - Issue #3（Skill 与全局 System Prompt 隔离）：`research.md` 新增 `skill: "*" -> deny` 与 `skill: "research-*" -> allow`；`ichnia.js` 的 `sanitizeSystem` 确定性剥离 `system.txt` 编程引导、`<mcp_instructions>` 及非 `ResearchLab/` 的 `Instructions from:` 指令块。
  - Issue #5（双栏 PDF 摘要绑定与诊断）：`measurements.py` 非 `layout` 正文折行放宽至连续 2–4 行，支持 `metric`/`condition` 多次出现，余数校验前剥离 `Fig.`/`Table`/`[12]`/`(2025)` 等非测量引用数字；`validate_local.py` 扩充拒绝原因分类标签。
  - Issue #2（跨学科通用化）：`measurements.py` 新增通用 `subject`/`context`/`setting` 分层字段、`non_comparable_strata`、扩展 `statistic` 枚举（`IQR`/`p_value`/`HR`/`OR`/`RR`/`AUC`/`R2`/`r`）与物理/工程/生医/计算 `UNIT_TOKENS`；`research.md` 改为跨学科通用表述。
  - 回归结果：插件语法通过，Python **28/28** 通过，Node **5/5** 通过，`benchmark_local.py` 中位数 `commit` 23.72 ms、`resume` 3.70 ms、`latest` 4.63 ms、`evidence` 4.16 ms、`query` 4.21 ms、`unlinked` 3.25 ms。
- **Issue #1 / #3 / #5 / #2 修复后真实本地 Qwen 复测（2026-12-30，本机 PowerShell）**：
  1. **`--dsers-synth`（390.7 秒，对比修复前 684.7 秒降 43%）**：19/19 主请求与 19/19 助手记录匹配指定路由（请求数由 29 降至 19），`tool_errors=0`，`context_ms=10.37 ms`；v2 **4/4 数值引文全部绑定（`bound=4`、`unbound=0`）**。
  2. **`--two-papers`（356.6 秒 + 189.6 秒，第 2 轮对比修复前 320.6 秒降 41%）**：23/23 主请求与 23/23 助手记录匹配指定路由；**首次在真实私有双栏 PDF 上完成结构化统计绑定（`bound=1/2`）**，第 2 轮重启续研 `status=matched`（3 处直接引文、0 `issues`、0 `flags`、`unbound_no_reason=0`、原证据 2/2 保留）。两轮中均暴露一条 `['科学计数法']` 拒绝，随后已补齐 `pypdf` 纯文本 `10-13`/`10−15`、LaTeX `$a \times 10^{-b}$` 与 HTML `10<sup>-b</sup>` 解析并扩充英文 Pydantic/Ichnia 拒绝标签（离线 Python **29/29** 通过）。
  3. **Issue #6 `paper-tools/know` 接入与零手动入库流水线（已实现，离线 Python 30/30、Node 5/5 通过，尚未真实模型实测）**：新增 [know_layer.py](know_layer.py) 与 [prep_papers.py](prep_papers.py)，在 `bridge.py` 与 `ichnia.js` 注册静态工具 `research_know`（`validate`/`sync`/`search`/`read_anchor`/`paper`/`flag`/`verify_quote`，读检索走基础 Python 短路径，不破坏 KV Cache）；`启动科研模式.cmd` 启动前自动执行零 LLM 增量索引；同步补充连续 `measurement` 失败 2 次自动退让为普通引文 + `unbound_reason` 的引导。

## 上一轮续研开发与验收

**交付检查：插件语法通过，Python 22/22、Node 6/6 通过。** 在本目录按 [README](README.md#本机验证) 的三条命令运行。接手基线 Python 11、Node 5 组通过。续研 P0 阶段 Python 14、Node 5 组通过。以下记录区分合成数据、模拟模型与真实本地模型。

### 续研 P0 · 统计核验（离线）

构造均值 3.20 ± 0.12 mM、SD、n=24、95% CI [3.1, 3.3]，逐项调换组别、指标、精度、单位、样本量、统计类型、误差及区间，拒绝并保持 v0。2/3 按一位小数计算为 66.7%，错误比例、错分母、把计算冒充报告、组间混用和跨行拼接被拒。故意将单位和 SD 写错、因果外推和未决当作证伪，复核返回人工提示。构造 PDF 与同名目录 MD 分别报告 4、5 nM，保留两条证据、同源提示和字段分歧；漏引一条已标反证的 ready 草稿被拒。新测试没有对真实表格、图像或统计推论作正确性验收。

补测：两列文字分设在 PDF 不同坐标上，版面视图把宽空白拼成一条 measurement 时拒绝；普通引文仍可留证，定位结果映射回原始字符区间。另测单位截断、不等式、相同数字调换角色、比例来源、跨组引用、重复 DOI 和撤回反证的留痕。只在已标记录上做有限校验，不自动识别真实表格结构、未知反例或研究独立性。

收尾离线回归：`vs`、不等号和样本量即使写进 condition 或 metric 也不能跳过检查。构造中位数、显式 SEM 和无标签 ±，分别验收 SE、unknown，错误互换和误报 SD 均拒绝。标签匹配只检查原报告如何标注，无法判断该统计方法是否合适。

### 续研 P1–P2 · 跨文献及恢复（离线与模拟）

- P1：三篇合成 PDF、三版快照，水样与血清分开，相同条件记录差异；错绑到第一篇来源被拒。已有支持证据和后来相反证据同时保留。Python 15 组通过。
- P2：Python 17、Node 5 组通过。反复关闭并重开临时 SQLite，33 条来源分四页取齐，原文件删除后从 O1 分七次还原 6000 字符。失败提交仍有 33 条未曾入证，成功绑定一条剩 32 条。旧库不猜测初始来源边界。固定版本按 E 编号、50 字符分段重组、连续三次模拟压缩、截断来源回执和恢复后尚未提交均已测。未实测默认窗口自然压缩、操作系统崩溃或隔日恢复。

### 续研 P1 · 两篇私有论文（本地 Qwen，未联网检索）

在交付检查的 uv 命令中把 `test_bridge.py -v` 换成 `validate_local.py --two-papers` 可显式重跑，另有 `--pilot` 空库和 `--stats` 虚构统计材料。Windows 同卷临时目录硬链接至按路径排序索引 0、2 的 PDF 及配套 MD，文件集合变化会改变抽样。用 `--standalone`、固定标题、归档测试会话，每轮重启独立服务。测试副本只向研究智能体展示研究工具；仅统计模型请求、实际助手模型、工具轨迹、引用和版本，不输出正文。临时研究库随目录清理，OpenCode 会话仍按本机策略保留。先导空库测试 2 次主请求，路由正确。

- 两轮 263.2 秒、149.2 秒。`model.request` 14/14 次主请求和最终历史中 14/14 条 research 助手消息均为 magpie / group/local-origin-qwen4-35b-a3b / xhigh，未见其他请求。仅 research_paper、research_recall、commit_research_state；3 条 paper 来源。测试使用 P0 后的项目副本，未覆盖随后改动的恢复、限流和启动优化。
- 第一轮两篇首页，5 次提交调用产生 v1；2 条证据、2 个文件来源，2 条支持条件、1 条未决、3 项待查。第二轮原会话追加一篇的配套 MD，一次提交产生 v2；原证据 2/2 逐字段保留，现有 3 条，3 条支持条件、1 条未决、5 项待查。两版引文、位置、URL 均匹配保存记录。按文件路径归为两组，不能由此证明研究独立。
- 两轮 idle 取实际回答调用程序核验，均 `matched`、各 2 处直接引文、0 issues；人工提示分别为 2、0。首轮两条、次轮三条数字证据均**未绑定**。次轮回答命中局限、研究缺口和重复/独立性提示词，未人工阅读判断分析质量。无已记录冲突，未验证真实反证识别、可比性或表格准确性。工具完成状态不能说明提交通过；未保存首轮失败原因。

### 续研 P0、P3 · 虚构统计材料和分级复查

- 本地真实模型 `--stats`：79.2 秒，6 条主请求和 6 条助手消息符合指定路由。两次提交调用产生 v1，一条结构化证据、一处直接引文，未绑定数 0。材料为一行明确标记均值、SD、样本量的虚构数据。
- 独立 `--deep`：虚构材料轮 78.3 秒，复查轮 54.5 秒。10/10 主请求、10/10 助手消息以及 1/1 `generate` 请求均为指定 Qwen xhigh。用 CLI 发送专用命令标记，复查工具返回 `reviewed`、v1、首轮 `supported`、C0、`fallback=false`、`verification_passed=false`。此处检查的是工具报告；复查轮本身没有普通回读凭证，额外对复查说明做 idle 审计时为 `unavailable`。未通过 TUI 手动输入命令，未触发真实多轮重答。
- 增加模型一致性检查后重跑 `--deep`（81.9 秒、41.8 秒）：10/10 主请求、10/10 助手消息符合路由。v1 一条绑定，实际回答 1 处引文匹配但有 1 项 `issues`，复查在文字核对处停止，0 次 `generate`。未保存具体问题文本，不能确定成因。旧脚本把 CLI 正常退出视作运行完成，此次不计为深度复查通过。
- 修正后 `--stats` 和 `--deep` 明确要求 v1、1 条绑定、1 处引文、0 个未绑定和 0 项问题。`--deep` 还要求复查报告为 `reviewed`，有候选编号，记录的调用数与本轮 1–8 次真实 `generate` 一致，且未宣称验证结论。模拟测试覆盖检查被拦截、请求数不符和误报通过。`--two-papers` 仍是探索性抽测，需看实际计数和缺口，退出码不评定科研质量。
- **严格验收重跑 `--deep` 通过，真实触发三轮复查。** 输入仍是同一行虚构数据，这次明确指定直接引文与转述的格式。材料轮 93.2 秒，2 次提交调用产生 v1，1 条证据与原文匹配，1 条结构化绑定，1 个条件标为 `contradicted`。回答有 1 处引文匹配、0 项 `issues`、0 条未绑定、2 项人工复核提示。复查轮 155.9 秒，工具报告 `reviewed`、v1、3 轮、7 次额外调用（3 次审查、3 次重答、1 次选择），选 C3，`fallback=false`、`verification_passed=false`。11/11 主请求、7/7 `generate`、11/11 助手记录均符合指定 Qwen xhigh 路由，未调用搜索。
- 最后一次 `uncertain` 评价的是第三次重答前的候选。C3 经程序核对后参与选择，没有接受第四轮模型审查。脱敏输出未记录 C1、C2 是否都入选候选池；四份同时入池、选择重试至第 8 次和兜底仍只在模拟中确认。复查说明本身没有普通回读凭据，附加 idle 审计为 `unavailable`，与 v1 的复查工具报告分开记录。此测试只验证调用与选择流程，不判断科学结论或答案改进幅度。收尾新增的显式比较与字段混用检查由离线回归覆盖。

Node 使用实际桥接器和虚构模型输出。检查点缺回读只留回读、已回读只留提交、并行回读不触发折叠。模拟覆盖 3 轮、4 份候选、8 次调用上限，选择越界后重试、错误引文淘汰、格式兜底、提前停止和模型中断。重复命令 ID 不重复请求。最终两次选择均带同版证据及研究条件；合并候选会超 16,000 字符时，在第 6 次请求后停止，不截断引文。另测上一轮实际回答与当前会话模型不符、生成时 providerID/id/variant 任一变化，都不采信。Python 模拟验收脚本缺本轮主请求、只有旧回调、助手记录为空、早期回调不匹配或辅助请求用错档位，均拒绝。

### 续研 P4 · 工程测量和隔离

- 本机启动采样：uv 临时环境启动桥接并走无效会话短路径 4 次约 553–562 ms；直接 Python 启动 5 次约 112–132 ms。uv 临时解释器在退出时消失，改用初始化时解析的基础 Python，只跑无第三方依赖的操作。PDF、提交和初始化仍使用离线 uv。启动前找不到解释器才回退，已可能执行的事务不重放。相同 6 组 Node 测试一次由 34.32 秒变为 11.02 秒，后续并行检查约 16 秒。不能据此推算模型速度。
- 临时库合成 1,000 条各 6,000 字符来源、250 条证据、21 版。进程内每类 20 次、每次重开 SQLite，增量提交中位 16.62 ms，恢复索引 1.40 ms，最新状态 1.66 ms，按 E 编号 1.66 ms，首批未入证索引 1.29 ms。单条证据回读约 198 字符，最新索引约 3,912 字符。未改用常驻数据库进程。
- 同一负载已保存为 `benchmark_local.py`，用上面的 uv 命令替换 `test_bridge.py -v` 即可重跑。与交付测试和本地模型并行时，五项中位数依次为 25.32、3.10、3.49、2.73、2.25 ms；末尾断言版本、来源、未入证和证据数量。此基准不含模型、PDF 提取和启动开销。
- Node 复制 30、300、1,000 段合成历史平均约 0.31、3.41、8.57 ms（每段 6,000 字符，20 次）。这只测了内存复制，尚无实际 `session.context` 分项数据，因此保留逐步读取以核对真实压缩记录。相同大回读的早期副本只在出站上下文折叠。模拟连续步骤在上一轮终答后注入 `researchCarry` 警示，显式检查仍读到原回答。真实排队时序需再验。
- 实际 OpenCode `agent`/`command` API 按目录查询，父目录没有 research 智能体及命令，ResearchLab 有 research 和四条命令。本轮未运行新联网检索，下面的公开论文数据为上一轮记录。临时本地模型试跑均在相应开发阶段进行，后续精确区间、DOI、反证更改及排队逻辑由离线测试覆盖。

### 原有离线覆盖

- Python 使用临时目录、构造的 PDF 和独立 SQLite 数据库。覆盖目录联接拦截、续读、引文与数值边界、标签页码、增量回滚、会话隔离、跨版本复核、大状态分段重组、反证索引、复查预算和候选解析。
- Node 调用实际插件和 uv 桥接器，模拟 OpenCode 消息、搜索结果与额外模型输出。确认采集达到阈值时隐藏读新材料的工具；错误提交和缺回读时不折叠，提交并回读后才把长结果替换为可重取的来源编号。验证无效回答只请求一次纠正，普通开发智能体不加载恢复索引。

## 上一轮本地模型实测

| 阶段 | 操作与结果 | 范围限制 |
| --- | --- | --- |
| P0 多页论文 | 在 60 组材料中抽测 1 组。Qwen 只使用科研工具读取 PDF 第 10、11 页和 Markdown 首段。第 11 页按偏移分段，脚本重新提取并比对，两页文本一致。v1 两处引文、v2 一处反证引文分别通过紧随其后的 `/research-check`，均无未绑定引文。 | v1 去掉页码和编号后，主张的 5 个数字在对应引文中。v2 反驳的是页内是否出现 ±；两次草稿被拒后提交成功，保留原证据。未确认误差项解释、实质性科学反例或版式。没有把私有材料送去搜索。 |
| P1 自动压缩 | 在一次性测试位置把压缩预留设为 92%，保留 0 token，关闭后台摘要。用 `demo.md` 预置 v1，加入约十万字符合成历史。核对压缩记录为 `auto/completed`，出现一次 `researchResume=1`，工具回读最新版本、v1 快照和 O1，答复有原引文、证据编号、待查代号。 | 确实由 OpenCode 触发压缩，尚未在默认 256k 窗口长期运行。上一轮用户边界丢失后，检查明确返回 `unavailable`。测试配置已移除。 |
| P2 漏交纠正 | `demo.md` 首答暂缓归档，出现一次 `researchRepair`。Qwen 随后回读 v0、提交、回读 v1，给出含 E1 和直接引文的更正。 | 保留首答，补正次数受限。不能保证每次都纠正成功。 |
| P3 隔离复查 | 在 P2 原会话紧接着执行 `/research-review`。额外请求使用同模型同档位，实际输出 `uncertain`，选择 C1。程序返回的候选与已存草稿逐字相同，`verification_passed=false`。 | 只做一次复查，未实现或测试三轮自动重答。检查点限流和长结果折叠由模拟消息验证。 |

## 上一轮 P4 · 公开论文与线上检索

单独新会话从 v0 起步，Qwen 调用 1 次 `websearch`，返回 4 个分别编号的检索片段。测试文件 `papers/public-arxiv-1706.03762.pdf` 来自 [Attention Is All You Need](https://arxiv.org/pdf/1706.03762)，共 15 页，SHA-256 为 `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`。这是公开论文的本地副本，位于忽略目录。线上摘要后续可能改变。

- 读取物理第 1、8 页，提交前一次草稿被拒，修正后 v1 有 1 条检索证据、3 条 PDF 证据。核对已存引文、URL 和位置全都匹配。检索片段的 URL 为跳转地址，只能按片段引用。
- WMT 2014 英德翻译为 28.4 BLEU。英法得分在摘要、第 8 页表 2 为 41.8，同页第 6.1 节正文为 41.0。重新提取 PDF 后确认差异，v1 保留 `contradicted` 条件、冲突和待查项。未证实差异原因。
- 首轮 `/research-check` 识别 1 处直接引文，另有 3 处编号被写在左引号之前，报告 `issues`。预先排队的下一条命令可使 OpenCode 在两轮之间跳过 idle 钩子；因此仍需查看显式报告。
- 原会话仅回读 v1 重新作答，未新增搜索或版本。第二次 `/research-check` 实际报告 `matched`，4 处直接引文、0 未绑定、`snippet_ids=[E1]`，`issues` 和 `review_flags` 为空。保留内部不一致，未据此认定论文结论正确。
- 此次公开论文任务的单个助手步骤最长约 146 秒，单步最多报告 17,119 个推理 token。仅是这次运行的观察值，不代表稳定吞吐量。额外复查默认关闭。

## 复核方法

1. 将每个课题放在独立会话。核对 `research`、模型及档位，再看每次 `research_paper` 的 `page`、`next_offset`、`next_page` 和 `observation_id`。同一 PDF 的不同片段应有独立编号，Markdown 不能借用页码。
2. 检查 `committed: true` 后有独立的最新状态回读。检查问答是否与该状态中的条件、证据和限制一致。在下一轮立即选择 `/research-check`、`/research-review` 或 `/research-review-deep`。以工具的结构化报告为准。
3. 对压缩恢复，区分 `researchResume` 索引和有 `base_version` 的真实回读。对纠错，检查用户轮次内的 `researchRepair` 数和最终版本。压缩摘要、模型转述或草稿不能替代待检的实际回答。
4. 对研究结论，回到原始页面人工核对单位、分母、条件、表格列对齐、反证和外推范围。重复出现的同一论文不构成独立证据。
