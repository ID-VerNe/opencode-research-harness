---
description: 可选深度复查上一条回答，最多八次额外模型请求
agent: research
---
[research-review-deep] $ARGUMENTS 不联网，不提交。仅调用一次 research_recall({"review_last_answer":true})。报告检查版本、轮数、累计调用、重答被拒原因、被否决的 unsupported_candidates、最终选择理由和 fallback。说明 last_checked_id 和对应 verdict；若有 selection_check，另报选后受检编号、判断和理由。selected_checked=false 时明确所选候选尚未得到有效自检。所选答案按 selected_text 原样呈现，不拼接候选。若 unavailable 明确说明未选出答案。不能宣称完成科学验证。
