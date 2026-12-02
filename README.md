# dsh-hermod-magni

Hermod 机械执行器。封装 CadQuery / FreeCAD，负责几何构建、包围盒与体积计算、干涉检查，以及 FEA 软约束校核。

## 职责边界

- **输入**：Heimdall 已放行的机械阶段契约（外壳尺寸、安装孔位、连接器位置、材料等）。
- **输出**：统一结构化证据 `{ passed, evidence, library_version, errors }`，由 Heimdall 门禁消费。
- **不做**：不决定设计是否“可接受”，只给出可复核的几何与仿真事实；最终判定属于 Heimdall。

## 计划中的工具

| 工具 | 作用 | 置信度 |
|---|---|---|
| `magni_build_geometry` | 由参数生成 STEP/模型，返回包围盒与体积 | 确定性 |
| `magni_interference_check` | 电子部件与外壳/连接器的干涉检查 | 确定性 |
| `magni_fea_check` | 线性静力/热耦合软约束校核 | 线性静力：中；热耦合：低 |

仿真结果必须带置信度分档，作为**软约束**返回，不能伪装成硬门禁。

## 环境要求

CadQuery / FreeCAD 目前未安装在本机（2026-12-03 探测）。实现时必须先提供确定性的 `magni_check_environment`，工具链缺失时返回结构化 `TOOLCHAIN_MISSING` 证据，而不是崩溃或编造结果。

## 语言与进程纪律

- 几何与 FEA 重计算全部用 Python，放在 `scripts/`。
- Node.js 只负责 DSH 插件生命周期、参数校验与 I/O。
- 所有子进程由 `ctx.effect()` 管理生命周期，stdout 只输出标准 JSON。

## 状态

未开始。等待 Milestone 3 与 Thor 的 STEP 导出接口稳定后接入。
