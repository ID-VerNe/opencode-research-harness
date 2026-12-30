---
description: 可选深度复查上一条回答，最多八次额外模型请求
agent: research
---
[research-review-deep] 不联网，不提交。仅调用一次 research_recall({"review_last_answer":true})。报告检查版本、轮数、重答被拒原因、最终选择和 fallback。所选答案按 selected_text 原样呈现，不拼接候选。若 unavailable 明确说明未选出答案。最后一次 verdict 只适用于相应受检候选，不能宣称完成科学验证。
