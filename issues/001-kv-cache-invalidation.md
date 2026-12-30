# Issue 001: 科研模式中途断 KV Cache（0% / 66% 命中率）根因与修复

## 现象
本地 `qwen4-35b-a3b-gsq-rco-iq3_xxs:xhigh` 路由记录观测到：
- 普通读取步骤：`68.6k -> 71.2k -> 74.2k token`，缓存命中率 `99.85%–99.90%`，首字耗时 `676–956 ms`。
- 某步突降为 `70.6k token`，缓存命中率 **`0.00%`**，首字耗时 **`26 秒`**。
- 下一步 `76.8k token`，缓存命中率 **`66.17%`**，首字耗时 **`11 秒`**。

## 根因定位（`ResearchLab/.opencode/plugins/ichnia.js`）
`researchContext` 与 `checkpoint` 在同一轮内反复改写 Prompt Prefix（前缀）：
1. **动态增删 `event.tools`**（最致命）：`commit_research_state` 成功后调用 `only('research_recall')` 删除其他工具，下一步回读后又恢复全部工具。工具定义序列化在 Prompt 最前端，增删工具直接导致整段 KV Cache 失效（`0.00%`）。
2. **动态改写 `event.system`**：首步注入 `请先单独调用 research_recall({})`，下一步移除；`open.length >= 4` 时注入检查点提醒；切换工具列表时动态改动 `本轮可用工具：...` 文本。任何 `event.system` 改动都会从 token 0 打断缓存。
3. **原地改写历史 `event.messages`**：提交并回读后把早期 `research_paper`/`websearch` 结果原地替换为 `folded_at`，把重复回读替换为 `duplicate_read`。改写历史中间位置会导致该位置之后的 KV Cache 全部失效（对应 `74.2k -> 70.6k` 后下一步仅 `66.17%` 命中）。

## 拟定修复方案
1. **固定 `event.tools` 与 `event.system`**：整轮内保持工具列表和系统提示词完全不变（仅在跨用户轮次且显式离线时隐藏 `websearch`）；检查点门控改为在**工具执行期（`execute`）**返回结构化拒绝提示，而不是删掉 `event.tools` 或改写 `event.system`。
2. **状态提示改为末尾追加而非修改前缀**：不要动态 `event.system.push(...)`；需要提醒检查点或回读时，放在当前最新工具返回的 JSON 字段（如 `next` / `checkpoint_notice`）中，保持历史消息严格只增不改（append-only）。
3. **取消原地折叠历史消息，或仅在真正逼近上下文窗口时触发**：默认研究轮内不再原地改写早期 `event.messages` 的 `tool-result`，把 KV Cache 命中率稳定在 95%+；若需释放极长上下文，交由 OpenCode 压缩或仅在明确阈值（如 >160k 字符）一次性折叠。

## 验收标准
- 离线 Node 模拟测试验证：同一研究轮内经历 `recall -> paper -> commit -> recall -> answer` 全流程，`event.tools` 键集合、`event.system` 文本、以及早期 `event.messages` 字节级完全不变。
- 真实本地 Qwen 实测路由记录：提交与回读步骤不再出现 `0.00%` 断缓存。
