# dsh-hermod-magni

Hermod 机械执行器。Node.js 负责 DSH 插件生命周期、参数校验与子进程 I/O；几何计算全部在 `scripts/*.py`。

## 当前状态（Milestone 3）

| 工具 | 作用 | 依赖 |
|---|---|---|
| `magni_check_environment` | 探测 CadQuery / OCP / FreeCAD / `freecadcmd` | 无 |
| `magni_interference_check` | AABB 容纳、障碍物干涉、组件重叠、间隙校核 | 仅 Python 标准库 |

本机未安装 CadQuery/FreeCAD（2026-12-03 探测），`magni_check_environment` 返回结构化 `CADQUERY_MISSING`；`magni_interference_check` 不依赖 CAD 内核，已用于 Milestone 3 的跨域闭环。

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

与 Thor 相同的 `PythonRunner` 约束：`ctx.effect` 卸载清理、`exec.signal` 取消、超时强杀、输出上限、`python3 -I`、脚本名/路径校验。该 runner 目前与 Thor 各自维护，后续可抽取为共享包。

## 配置

| 字段 | 默认值 | 说明 |
|---|---|---|
| `pythonPath` | `python3` | Python 解释器 |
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

测试覆盖：工具注册、环境探测、内部通过、出界、障碍物干涉、组件重叠、间隙不足、非法几何、事件发布。

## 后续

- CadQuery/FreeCAD 安装后接入真实 STEP 几何与 FEA 软约束；
- 为 FEA 结果增加置信度分档（线性静力：中；热耦合：低）。
