<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> 预发布：Hermod 0.1.0 已发布到 npm（`dsh-hermod@0.1.0` 及七个插件包）；内测仍可通过本地 tarball 安装。

Hermod 机械执行器。Node.js 负责 DSH 插件生命周期、参数校验与子进程 I/O；几何计算全部在 `scripts/*.py`。

## 架构

[![Magni 机械证据流水线](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.zh.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.zh.svg)

*BRep 几何、网格与工程图，以及带显式置信度的公差/FEA/热分析。*

## 当前状态（M25-F：外壳生成）

| 工具 | 作用 | 依赖 |
|---|---|---|
| `magni_check_environment` | 探测 CadQuery / OCP / FreeCAD / `freecadcmd` | 无 |
| `magni_interference_check` | AABB 容纳、障碍物干涉、组件重叠、间隙校核 | 仅 Python 标准库 |
| `magni_geometry_check` | 导入 STEP，BRep 体积级容纳/干涉检查与 AABB 间隙检查 | CadQuery / OCP |
| `magni_generate_enclosure` | 在需求包络内为板 STEP 生成确定性开放顶外壳：壁、底板与四个板支撑 | CadQuery / OCP |
| `magni_export_mesh` | 把单个 STEP 或 `parts` 装配体细分为渲染网格（顶点/索引/逐部件偏移/包围盒），自动降精度以满足输出上限 | CadQuery / OCP |
| `magni_fea_check` | 线性静力 Euler-Bernoulli 梁 FEM：挠度、弯曲应力、安全系数（软约束，medium） | 仅 Python 标准库 |
| `magni_tolerance_check` | 确定性公差堆叠：最坏情况区间 + RSS 参考、需求区间与余量 | 仅 Python 标准库 |
| `magni_thermal_check` | 一维稳态热阻网络：温升与温度上限（软约束，low） | 仅 Python 标准库 |

`magni_geometry_check` 在 `details.interferenceRegions` 中返回每个重叠对的精确 BRep 交集包围盒（`{kind,a,b,volume,min,max}`），供画布定位干涉区域。

本机已安装 CadQuery 2.8（Python 3.14 venv），`magni_check_environment` 会报告真实版本；未安装时 `magni_geometry_check` 返回结构化 `CADQUERY_MISSING`。`magni_interference_check` 始终可用，作为无 CAD 内核时的保守退化路径。

## 外壳生成（M25-F）

`magni_generate_enclosure`（`scripts/generate_enclosure.py`）导入真实板 STEP，读取 BRep 包围盒，并在其周围构建矩形开放顶外壳：

- 外壳宽/深 = 板宽/深 + 2 × `clearanceMm` + 2 × `wallThicknessMm`；
- 外壳高 = `supportHeightMm` + `floorThicknessMm` + 板高 + `clearanceMm`；
- 腔体穿透顶面切出，因此结果是开放顶底座而非封闭盒；
- 四个圆柱支撑（默认直径 4 mm、高 3 mm、内缩 4 mm）把板抬离底板；
- 可选 `connectors[]`（`{id, kind?, edge, positionMm, widthMm, heightMm}`）从板顶向上切出矩形侧壁开孔，高度为连接器高度 + `openingMarginMm`（高于壁顶时贯穿开放顶），并返回开口盒子。

默认值：`wallThicknessMm=2`、`clearanceMm=4`、`floorThicknessMm=2`、`supportDiameterMm=4`、`supportHeightMm=3`、`supportInsetMm=4`、`openingMarginMm=1`，全部做范围校验。外壳必须落在 `envelope{min,max}` 内，否则返回 `ENCLOSURE_ENVELOPE_TOO_SMALL` 并附所需宽/深/高，且不写文件。开孔错误：`ENCLOSURE_OPENING_OVERLAP`（开孔相交）、`ENCLOSURE_CONNECTOR_OUTSIDE_BOARD`（连接器超出板框）、`ENCLOSURE_OPENING_OUT_OF_BOUNDS`（开孔超出壁面）；其他错误码：`ENCLOSURE_SOURCE_MISSING`、`ENCLOSURE_EXPORT_FAILED`、`INVALID_ENCLOSURE_INPUT`、`CADQUERY_MISSING`。不传连接器时外壳保持不变。

成功时 `details` 返回 `enclosurePath`（绝对路径）、`bytes`、`outer`、`interior`、`interiorSizeMm`、`outerSizeMm`、`boardBounds`、`fitsEnvelope`、`wallThicknessMm`、`clearanceMm`、`floorThicknessMm`、`supports[]`、`supportCount`、`connectors`、`openings[]`、`openingCount`、`volumeMm3` 与 `cadqueryVersion`。Heimdall 把 `interior` 写入 `contract.enclosure`，现有 `magni_geometry_check` 容纳检查直接消费生成的腔体。

## 干涉检查规则（`aabb-keepout-v1`）

输入：

```json
{
  "components": [
    { "id": "J1", "kind": "connector", "min": [10, 10, 0], "max": [20, 15, 8], "clearance": 1 }
  ],
  "enclosure": {
    "interior": { "min": [0, 0, 0], "max": [100, 60, 30] },
    "obstacles": [{ "id": "rib-1", "min": [15, 0, 0], "max": [17, 30, 30] }]
  }
}
```

输出错误码：

| 错误码 | 含义 |
|---|---|
| `OUT_OF_ENCLOSURE` | 组件未完全位于外壳内腔 |
| `ENCLOSURE_OVERLAP` | 组件与加强筋/支柱等障碍物重叠 |
| `COMPONENT_OVERLAP` | 两个组件重叠 |
| `CLEARANCE_VIOLATION` | 组件与障碍物/其他组件的间隙不足 |
| `INVALID_GEOMETRY` | min/max 不是合法 `[x,y,z]`，或 min > max |

坐标单位为毫米；接触面不算重叠（使用 epsilon 判定）。结果包含 `details.violations`，便于 Heimdall 展示和 Kvasir 留痕。

## STEP 几何检查（`brep-step-v1`）

输入：

```json
{
  "parts": [
    { "id": "J1", "stepPath": "/tmp/j1.step", "clearance": 0.5 }
  ],
  "enclosure": {
    "interior": { "min": [0, 0, 0], "max": [100, 60, 30] },
    "obstacles": [{ "id": "rib-1", "min": [15, 0, 0], "max": [17, 30, 30] }]
  }
}
```

规则：

| 检查 | 方法 | 置信度 |
|---|---|---|
| 部件体积与包围盒 | BRep `Volume()` / `BoundingBox()` | high |
| 外壳容纳 | `part.cut(interior)` 剩余体积 > 1e-6 mm³ | high |
| 部件互斥 | 布尔交集体积 > 1e-6 mm³ | high |
| 障碍物干涉 | 布尔交集体积 > 1e-6 mm³ | high |
| 间隙 | 包围盒最短距离 < 声明间隙 | medium |

错误码：`OUT_OF_ENCLOSURE`、`COMPONENT_OVERLAP`、`ENCLOSURE_OVERLAP`、`CLEARANCE_VIOLATION`、`STEP_IMPORT_FAILED`、`GEOMETRY_CHECK_FAILED`、`CADQUERY_MISSING`、`INVALID_GEOMETRY`。`details.confidence` 明确标注 `high`，AABB 间隙单独说明为 medium，符合“仿真结果分档”的纪律。

真实 DSH 验证（CadQuery 2.8.0 / OCP 7.9.3.1）：Thor 导出的 KiCad 板 STEP（体积 612 mm³）与独立零件可正常通过；两个重叠零件报 `COMPONENT_OVERLAP`（300 mm³），越界零件报 `OUT_OF_ENCLOSURE`（488 mm³ 在外壳外）。

## FEA 与热软约束

`magni_tolerance_check`（`worst-case`）：

- 线性尺寸链最坏情况：`Σ(nominal±tol)`，同时给出 RSS 参考区间（`√Σtol²`，正负公差分别计算）；
- 需求区间 `requirement{min?,max?}` 为验收条件，最坏情况越界即失败（`TOLERANCE_STACK_EXCEEDS_REQUIREMENT`）；RSS 只作参考，不放宽验收；
- 输出 `worstCase`、`rss`、`margin` 与逐尺寸公差占比，`confidence="high"`（闭式计算）；
- Heimdall 在 `mechanical` 阶段按契约 `mechanicalTolerance` 调用；提供该字段时失败即阻断并生成 `Critical` 热点。

`magni_fea_check`（`linear-static-beam`）：

- 2 DOF/节点的 Euler-Bernoulli 梁单元，一致节点载荷，纯 Python 高斯消元；
- 支持 `cantilever`（端部集中力/均布载荷）与 `simply-supported`（跨中集中力/均布载荷）；
- 输出 `maxDeflectionMm`、`maxBendingStressMPa`、`safetyFactor`，与 `safetyFactorRequired`、可选 `deflectionLimitMm` 比较；
- 材料默认 Al6061-T6（E=69 GPa，屈服 276 MPa），可覆盖；
- **软约束**：`details.constraint="soft"`、`details.confidence="medium"`；失败码 `STRESS_LIMIT_EXCEEDED` / `DEFLECTION_LIMIT_EXCEEDED` 供下游参考，不单独构成硬门禁。

`magni_thermal_check`（`1d-thermal-resistance`）：

- 串联热阻 `R = t / (k·A)`，`ΔT = Q·ΣR`；
- 支持多层（TIM、外壳、散热器）与 `maxTemperatureC` 上限；
- **低置信度软约束**：`confidence="low"`，忽略扩散热阻与接触热阻；失败码 `THERMAL_LIMIT_EXCEEDED`。

两者不依赖 CadQuery，系统 `python3` 即可运行。真实 DSH 验证：80×20×2 mm 铝悬臂梁端部 10 N → 挠度 1.855 mm、应力 60 MPa、安全系数 4.6；热阻样例（0.5 mm / 3 W·m⁻¹·K⁻¹，900 mm²，20 W）→ 28.7 °C。

## 机械图纸导出（`magni_export_drawing`）

`export_drawing.py` 用 CadQuery 的 HLR SVG 导出器把 STEP 实体（或 `parts` 装配）投影为隐藏线图纸：`view` 支持 `iso` / `front` / `top` / `side`，默认 `iso`；`strokeWidth=-1` 让 CadQuery 按视图比例自动取线宽，避免大比例缩放下出现粗黑条。返回 `details.svgPath` / `bytes` / `format` / `view` / `bounds` / `partCount` / `cadquery_version`，SVG 上限 16 MB。错误码：`CADQUERY_MISSING`、`DRAWING_SOURCE_MISSING`（STEP 不存在或无法导入）、`DRAWING_EXPORT_FAILED`、`INVALID_DRAWING`。

## 服务契约

插件通过 `ctx.provide('hermodMechanical', new MagniService(runner, onResult))` 暴露执行器能力：

```ts
interface MagniService {
  checkEnvironment(signal): Promise<MagniResult>
  geometryCheck({ parts, enclosure? }, signal): Promise<MagniResult>
  interferenceCheck({ components, enclosure }, signal): Promise<MagniResult>
  feaCheck(input, signal): Promise<MagniResult>
  thermalCheck(input, signal): Promise<MagniResult>
  exportMesh({ stepPath?, parts?, tolerance?, maxTriangles? }, signal): Promise<MagniResult>
  exportDrawing({ stepPath?, parts?, view?, outputPath? }, signal): Promise<MagniResult>
  generateEnclosure({ envelope, boardStepPath, outputPath?, ... }, signal): Promise<MagniResult>
}
```

Heimdall 的 `mechanical` 阶段用 `stepPath` 构造 `parts: [{ id: 'assembly', stepPath }]` 并传入契约中的 `enclosure`，required 失败会阻断阶段推进。工具与门禁共用同一服务，事件回流一致。

## 统一证据契约

```json
{
  "schema_version": "magni.evidence.v1",
  "passed": false,
  "tool": "magni_interference_check",
  "library_version": "hermod-magni-interference@0.1.0",
  "evidence": [{ "kind": "verdict", "detail": "1 violation(s)." }],
  "errors": [{ "code": "OUT_OF_ENCLOSURE", "message": "J1 is not fully inside the enclosure interior.", "refDes": "J1" }],
  "details": { "component_count": 1, "violations": [] }
}
```

Node 侧 `parseMagniResult` 校验契约；不合规输出直接失败。

## 事件回流

每次工具执行后发布 `hermod/executor-result`，Kvasir 监听失败并写入 B 级留痕。

## 子进程管理

与 Thor 相同的 `PythonRunner` 约束：`ctx.effect` 卸载清理、`exec.signal` 取消、超时强杀、输出上限、`python`（Windows）/`python3`（macOS/Linux）加 `-I`、脚本名/路径校验。该 runner 目前与 Thor 各自维护，后续可抽取为共享包。

## 配置

| 字段 | 默认值 | 说明 |
|---|---|---|
| `pythonPath` | Windows `python`；macOS/Linux `python3` | Python 解释器；`HERMOD_PYTHON` 可覆盖默认值。CadQuery 建议装在仓库 venv：POSIX `.venv/bin/python`、Windows `.venv\Scripts\python.exe`（已 gitignore） |
| `scriptsDir` | 包内 `scripts/` | Python 脚本目录 |
| `timeoutMs` | `30000` | 单次脚本硬超时 |
| `maxOutputBytes` | `1048576` | stdout 捕获上限 |

## 开发

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

测试覆盖：工具注册、环境探测（POSIX/Windows venv 自动探测）、AABB 内部通过/出界/障碍物干涉/组件重叠/间隙不足/非法几何、STEP 空请求拒绝、真实 CadQuery 几何与单/多部件 STEP 网格细分（存在 `.venv` 或设置 `MAGNI_TEST_PYTHON` 时）、FEA 通过/超限（挠度与应力）、热阻通过/超温、公差堆叠通过/超差/非法输入、外壳生成 + STEP 容纳 + 过小包络、事件发布。macOS + CadQuery 2.8 下 18/18 通过；此前 16 个用例已在 Linux（Ubuntu 24.04 + CadQuery 2.8 / OCP 7.9.3.1）回归。

本地用仓库 venv 跑真实 CAD 测试：

```sh
cd dsh-hermod-magni
python3 -m venv .venv
.venv/bin/python -m pip install cadquery
MAGNI_TEST_PYTHON="$PWD/.venv/bin/python" pnpm test
```

## 后续

- 将壳体/安装点几何自动映射为梁或壳单元，减少手工参数；
- 支持从 KiCad STEP 直接读取板级装配并做跨域（电子 ↔ 机械）检查；
- 引入外部求解器（CalculiX 等）时仍保持当前低置信度标注与软约束语义。
