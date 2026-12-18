<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-magni —— Hermod 机械执行器

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [文档门户](https://hermod-engine.github.io/.github/)

> 预发布：`dsh-hermod@0.1.0` 已作为 Hermod Bundle 的一部分发布到 npm。

Magni 把电子板变成机械实体：围绕真实 STEP 模型生成外壳、为连接器开孔，执行 B-rep 容纳与干涉检查，为画布导出 3D 网格，计算公差堆叠、顾问级 FEA 与热阻检查，并输出机械图纸。

## 它能为你做什么

- **生成真实外壳。** 读取板 STEP 包围盒，构建可配置壁厚、底板、间隙与支撑柱的开放顶外壳，按连接器或通风设置在侧壁切出矩形开孔或通风槽阵列，并可按需生成平顶盖；超出需求包络时返回所需尺寸并失败。
- **验证板真的放得进去。** B-rep 几何检查验证板在外壳内腔中的容纳、部件互斥与障碍物干涉，并给出精确干涉区域；AABB 间隙检查明确标注为中等置信度。
- **看得见、定位得到。** 导出三角网格（支持多部件装配）并在输出预算内自动降精度，返回逐部件偏移与精确干涉盒，供 3D 与 PCB 顶视高亮。
- **公差与物理软约束。** `magni_tolerance_check` 计算相对需求的最坏情况线性堆叠并以 RSS 为参考（高置信度，无需 CAD）。`magni_fea_check`（线性静力梁 FEM，中等置信度）与 `magni_thermal_check`（一维热阻，低置信度）是顾问性质软约束，始终返回置信度。
- **输出机械图纸**：通过 CadQuery HLR 导出 SVG 投影（`iso`、`front`、`top`、`side`），并提供环境诊断。

## 架构一览

[![Magni 机械流水线](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.zh.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-magni/main/docs/diagrams/mechanical-pipeline.zh.svg)

*从 STEP 输入到外壳生成、B-rep 检查、网格、公差/FEA/热阻证据与图纸，经由 CadQuery 与 OCP。*

## 通过画布使用

在 Hermod 画布中：

- 产品「设计生成」标签围绕生成的板构建外壳，并报告内腔、支撑、连接器开孔、通风槽与可选顶盖。
- 机械检查点针对契约中的外壳内腔与 STEP 运行真实 B-rep 容纳检查。
- 证据「定位」会高亮干涉盒并打开真实网格的 3D / PCB 顶视。
- 契约中的可选公差、FEA 与热阻数据生成顾问性证据，不单独充当硬门禁。

## 工具

| 工具 | 返回内容 |
| --- | --- |
| `magni_check_environment` | CadQuery/OCP 可用性与版本 |
| `magni_generate_enclosure` | 外壳 STEP、内/外边界、支撑、开孔、通风槽、体积与字节数 |
| `magni_geometry_check` | B-rep 容纳/互斥/障碍物结果与干涉区域 |
| `magni_interference_check` | 成对 AABB 间隙与干涉（中等置信度） |
| `magni_export_mesh` | 三角网格及逐部件偏移与包围盒 |
| `magni_export_drawing` | SVG 机械图纸（`iso`、`front`、`top`、`side`） |
| `magni_tolerance_check` | 最坏情况线性堆叠、RSS 参考、逐尺寸余量 |
| `magni_fea_check` | 线性静力梁 FEM 软约束（中等置信度） |
| `magni_thermal_check` | 一维热阻软约束（低置信度） |

## 配置

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `pythonPath` | Windows `python`；macOS/Linux `python3` | Python 解释器；`HERMOD_PYTHON` 优先。建议在仓库 venv 中安装 CadQuery（POSIX `.venv/bin/python`，Windows `.venv\Scripts\python.exe`） |
| `scriptsDir` | 包内 `scripts/` | Python 脚本目录 |
| `timeoutMs` | `30000` | 每个脚本的硬超时 |
| `maxOutputBytes` | `1048576` | stdout 捕获上限 |

## 边界

- 需要 CadQuery 2.8；缺失时返回 `CADQUERY_MISSING`，不会伪造通过。
- FEA 与热阻检查是带明确置信度的简化顾问模型，不替代完整多物理场仿真。
- 连接器包络为标称尺寸；请一起生成板与外壳以获得一致的开孔。
- 生成的外壳是矩形开放顶壳体，不是完整造型或可直接量产的消费品外壳。

## 开发

```sh
cd dsh-hermod-magni
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

另见[状态与边界](https://github.com/Hermod-Engine/.github/blob/main/docs/status.zh.md)与[文档门户](https://hermod-engine.github.io/.github/)。
