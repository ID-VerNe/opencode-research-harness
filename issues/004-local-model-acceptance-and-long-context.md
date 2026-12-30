# Issue 004: 真实本地 Qwen 验收（P0–P4）与默认 256k 窗口长会话恢复

## 待验收项
本轮 P0–P4 已通过全部离线与模拟测试（Python 27/27、Node 6/6、`benchmark_local.py`），尚待本机非沙盒终端使用指定模型 `magpie/group/local-origin-qwen4-35b-a3b#xhigh` 完成真实模型验收：
1. `validate_local.py --dsers-synth`：核对科学计数法、Markdown `table_header` 绑定、无量纲 `EF`、基质分层与路由一致性。
2. `validate_local.py --two-papers`：核对两篇真实私有论文的绑定率改善情况（对比上一轮 0/3）、`unbound_reason` 记录、v1->v2 续研与 `session.context` 真实耗时。
3. `validate_local.py --deep`：核对深度复查脱敏分轮统计（`last_checked_id`、`unchecked_candidates`、`candidate_audits`、`reject_reason`、`review_journal`）。
4. 默认 256k 窗口下的真实长会话多次自动压缩、工具结果裁剪及提前排队消息跳过 `idle` 后 `researchCarry` 的真实表现。
5. 小规模（4–6 篇）多论文综合研究验收。

## 约束
- 仅使用 `magpie/group/local-origin-qwen4-35b-a3b#xhigh`，核对全部主/辅助请求与助手记录。
- 私有论文禁止联网，禁止将正文写入日志、测试样例或交接文档。
