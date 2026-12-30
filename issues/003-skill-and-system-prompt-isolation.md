# Issue 003: 科研模式彻底隔离全局编程 Skill、全局 AGENTS.md 与无关 MCP 说明

## 问题（已按 OpenCode 2.7.0 上游源码核实）
OpenCode 在构建 `research` 会话上下文时（`opencode/packages/core/src/session/context.ts`），会向系统提示词注入四类非科研内容，既浪费 token（并拖慢本地模型首字耗时），又干扰 35B 模型遵守科研约束：
1. **全局编程 Skill 与内置 Skill**：`ResearchLab/.opencode/agents/research.md` 未配置 `action: skill` 拒绝规则，所有日常编程 Skill 被注入提示词，同时 `ichnia.js` 又屏蔽了 `skill` 工具。
2. **内置编程 `system.txt`**：包含 `coding agent harness`、`# Working in codebases` 和 `Run independent tool calls in parallel`（与“提交必须单独调用”冲突）。
3. **全局与父目录 `AGENTS.md`**：自动加载 `~/.config/opencode/AGENTS.md` 与父目录的 `AGENTS.md`（开发交接文档）。
4. **无关 MCP 说明**：`McpInstructions` 在插件裁剪 `event.tools` 之前生成，全局已连接的 MCP（如 `wincontrol`）说明可能进入提示词。

## 拟定方案
1. 在 `ResearchLab/.opencode/agents/research.md` 的 `permissions` 中增加：
   - `{ action: skill, resource: "*", effect: deny }`
   - `{ action: skill, resource: "research-*", effect: allow }`
   同时在 `ichnia.js` 允许 `skill` 工具，后续科研专用 Skill 统一放在 `ResearchLab/.opencode/skills/research-*/SKILL.md`。
2. 在 `ichnia.js` 的 `researchContext` 中仅针对 `event.agent === 'research'` 清洗 `event.system`：固定并保留科研智能体指令、当前日期与科研专用规则，剔除 `system.txt` 编程引导、全局/父目录开发用 `AGENTS.md` 和无关 MCP 说明（且保持 `event.system` 跨步骤静态不变，避免配合 Issue 001 引发断缓存）。

## 验收标准
- 父目录普通开发模式不受任何影响。
- `research` 模式发送给模型的首轮 `system` 不再包含全局编程 Skill、开发用 `AGENTS.md` 与 `# Working in codebases`，且跨步骤保持静态以维护 KV Cache。
