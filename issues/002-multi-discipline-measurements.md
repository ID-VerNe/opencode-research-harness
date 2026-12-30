# Issue 002: 统计证据绑定与提示词跨学科通用化（不限于 dSERS）

## 背景
当前测试论文集中在 dSERS 领域，但实际科研使用覆盖多个学科。核心溯源、增量状态、引文审计、Markdown 表格列绑定与深度复查本身已通用，但 `ResearchLab/measurements.py` 和 `ResearchLab/.opencode/agents/research.md` 存在三处偏化学/检测实验的耦合：

1. **分层字段偏化学**：`analyte`、`matrix`、`concentration` 适合分析化学，但临床医学（队列/人群、干预、随访）、材料物理（温度/压强/基底）、计算机（数据集/基准/模型）难以直接映射到自动分层逻辑，`compare()` 目前仅按 `matrix` 生成 `non_comparable_matrices`。
2. **无量纲防剥离单位表偏窄**：`UNIT_TOKENS` 尚未覆盖物理/工程/生医常见单位（如 `eV`、`K`、`Pa`/`MPa`/`GPa`、`V`/`mV`、`A`/`mA`、`dB`、`ms`、`tok/s` 等）。
3. **统计量标签与提示词范围**：`statistic` 仅枚举 `mean`、`median`；`research.md` 中混入 dSERS 专用示例，可能误导模型在其他学科硬套化学字段。

## 拟定方案
- 保留 `analyte`/`matrix`/`concentration` 向后兼容旧快照，同时新增通用分层字段（如 `subject` / `context` 或 `strata`）并在 `compare()` 中做通用可比性分层提示。
- 扩充 `UNIT_TOKENS` 覆盖物理、工程、生物医学与计算科学常见单位。
- 将 `research.md` 改为跨学科通用表述，dSERS 仅作为 `README.md` 中的领域示例保留。

## 验收标准
- 旧有 27 组 Python 测试全部通过，向后兼容旧快照。
- 新增覆盖临床医学、材料物理或计算机基准的离线绑定与分层测试用例。
