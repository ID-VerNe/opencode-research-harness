---
description: 用当前模型额外独立复查一次上一条科研回答，比较同版本草稿
agent: research
---
[research-review] 不联网，不提交。只调用一次 research_recall({"review_last_answer":true})，根据 last_answer_review 简述 C0 的复查意见、所选候选编号和原因。C0 是上一条实际回答，C1 是同版本草稿。不能改写或拼接候选。不可用或解析失败时如实说明。复查没有独立获取全文，不能证明结论正确。
