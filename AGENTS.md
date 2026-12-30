# 科研专用 Harness · 工作区交接

目标：让用户在 OpenCode 中单独打开科研模式，阅读论文、核对引文、保留反证和待查项，并能在原会话中继续研究。

**当前状态（2026-12-30 本轮续研）：** `ResearchLab/` 接入 OpenCode 2.7.0，提供 `research` 主智能体与四条命令。本轮完成 P0–P4 增量开发：支持 dSERS 科学计数法、无量纲指标、范围/不等号、Markdown 表格表头单元格绑定、双行正文折行、`analyte`/`matrix`/`method`/`replicate_type`、`unbound_reason`、`study_role`、有出处的 `comparison.matrix`、`topic_revisions`、证据关键词/反证检索、上下文字符量早检查点、深度复查每候选程序审计与 `review_journal` 分轮持久化恢复、SQLite WAL 及重复读取提示。离线检查全部通过（插件语法、Python 27/27、Node 6/6、`benchmark_local.py`）。当前执行沙盒内 `opencode --standalone` 无法连出 `magpie` 路由，本轮未完成新增能力的真实本地 Qwen 实测，需在本机终端运行 `validate_local.py --dsers-synth` 与 `--two-papers`。详见 [验证记录](ResearchLab/VALIDATION.md)。

## 从哪里接手

- 继续开发时，先读 [HANDOFF.md](HANDOFF.md) 的验证记录与第 4 节，再读 [ResearchLab/README.md](ResearchLab/README.md)。用户在科研模式中提文献问题时，直接按研究流程回答，无需执行开发测试。
- **启动科研模式**：双击 `ResearchLab/启动科研模式.cmd`，或从本根目录运行 `opencode .\ResearchLab`。从本根目录打开 OpenCode 仍是普通开发环境。每个课题开新会话，续研时回到原会话。
- **首次试用**：`/research 只读 demo.md，不联网。比较 A、B 的命中率和耗时，列出原文、证据编号和不能外推的原因。` 演示材料为虚构数据。
- **复核**：回答后立即在原会话三选一，均只看上一轮。`/research-check` 核对当时版本的编号、直接引文、定位、统计缺口和反证。`/research-review` 额外做一次隔离复查；`/research-review-deep` 最多 8 次额外模型请求，按需选用。缺回读、混用版本、记录被压缩或有未归档读取时不能声称已通过复核。
- **模型测试**：按用户指定，仅使用本地 `qwen4-35b-a3b-gsq-rco-iq3_xxs:xhigh`。OpenCode CLI 写法为 `--model 'magpie/group/local-origin-qwen4-35b-a3b#xhigh'`。核对模型和档位，路由不可用时报告阻塞，保留项目及全局模型设置。

## 维护范围

| 路径 | 职责 |
| --- | --- |
| `ResearchLab/.opencode/agents/research.md`、`.opencode/commands/` | 研究流程、权限与四条命令。`ResearchLab/opencode.jsonc` 只在该项目设置默认智能体。 |
| `ResearchLab/.opencode/plugins/ichnia.js` | 限定研究工具，提取回读记录与上一轮实际回答，通过标准输入调用 Python。 |
| `ResearchLab/bridge.py` | 读 PDF、MD、TXT，保存来源和状态版本，调用 Ichnia 原版校验，复核引文与历史快照，桥接 `research_know`。 |
| `ResearchLab/know_layer.py`、`prep_papers.py` | 接入 `paper-tools/know` 的零 LLM 增量段落索引、FTS5/CJK 检索、`cite://` 锚点回读、草稿引文核对与可选离线预处理编排。 |
| `ResearchLab/measurements.py` | 校验可选 measurement，区分报告与计算，按同名条件指标提示差异。 |
| `ResearchLab/validate_local.py` | 显式运行的本地 Qwen 验收脚本。先看 VALIDATION，私有材料不得进入联网实验。 |
| `ResearchLab/benchmark_local.py` | 临时库性能基准，使用虚构数据，无需模型。 |
| `Ichnia/harness/recipe/web_search/agent/` | 直接复用 `research_state.py` 和 `state_delta.py`。保留 `Ichnia/` 与 `ResearchLab/` 同级目录结构。 |
| `opencode/` | 上游源码参考。当前插件使用已安装的 OpenCode V2，无需编译此仓库。 |

优先在 `ResearchLab/` 内修改。没有明确需求时保留两份上游源码、全局配置和现有模型选择。本根目录已初始化 Git 仓库并关联公开远端 `https://github.com/ID-VerNe/opencode-research-harness`（`.gitignore` 排除 `Ichnia/`、`opencode/`、`ResearchLab/.research/` 及除 `demo.md` 外的 `ResearchLab/papers/`）；后续发现的缺陷、缺口或待办事项直接通过 `gh issue create` 在该仓库开脱敏 Issue 跟踪（禁止在 Issue 或提交中包含私有论文正文、数据库或凭据）。进入子仓库开发前先读相应的 `AGENTS.md`。

## 交付前检查

在 `ResearchLab/` 内运行：

```powershell
node --check .opencode/plugins/ichnia.js
uv run --no-config --offline --no-project --python 3.12 --with-requirements requirements.txt python -B -X utf8 test_bridge.py -v
node --test test_plugin.mjs
```

保持以下约束：只能引用已保存的工具结果；引文、URL、位置与同一来源对应；无效增量不得覆盖旧版本；不同会话的证据相互隔离。搜索片段和论文全文要分开标注。引文匹配仅证明文字出现过，结论是否成立仍需复核。

`ResearchLab/papers/` 可能有私有论文，`.research/` 含明文证据和历史版本。不要将这些内容、会话数据库或凭据写入日志、测试样例或交接文档。使用远程模型时，模型会收到读出的材料；禁用搜索无法使模型推理离线。
