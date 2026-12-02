#!/usr/bin/env python3
"""Report the local mechanical toolchain as one JSON evidence object."""

import contextlib
import importlib.util
import io
import json
import platform
import shutil
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_check_environment"


def module_version(name):
    try:
        spec = importlib.util.find_spec(name)
    except Exception as exc:  # noqa: BLE001
        return {"present": False, "version": None, "error": str(exc)}
    if spec is None:
        return {"present": False, "version": None}
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            module = importlib.import_module(name)
        version = getattr(module, "__version__", None) or getattr(module, "Version", lambda: None)()
        return {"present": True, "version": None if version is None else str(version)}
    except Exception as exc:  # noqa: BLE001
        return {"present": True, "version": None, "error": str(exc)}


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "passed": False,
                    "tool": TOOL,
                    "library_version": "unknown",
                    "evidence": [{"kind": "input", "detail": "stdin was not valid JSON."}],
                    "errors": [{"code": "INVALID_INPUT", "message": str(exc)}],
                    "details": {},
                },
                ensure_ascii=False,
            )
        )
        return 2

    cadquery = module_version("cadquery")
    ocp = module_version("OCP")
    freecad = module_version("FreeCAD")
    freecadcmd = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")

    capabilities = {
        "cadquery": bool(cadquery["present"]),
        "ocp": bool(ocp["present"]),
        "freecad": bool(freecad["present"]),
        "freecadcmd": bool(freecadcmd),
    }
    passed = any(capabilities.values())

    errors = []
    if not passed:
        errors.append(
            {
                "code": "CADQUERY_MISSING",
                "message": "No CadQuery, OCP, FreeCAD module, or freecadcmd executable is available; CAD-backed tools cannot run. The AABB interference checker remains available.",
            }
        )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "passed": passed,
        "tool": TOOL,
        "library_version": (
            f"python={platform.python_version()}; "
            f"cadquery={cadquery['version'] or 'missing'}; "
            f"freecad={freecad['version'] or 'missing'}"
        ),
        "evidence": [
            {"kind": "python", "detail": f"Python {platform.python_version()} at {sys.executable}"},
            {
                "kind": "cadquery",
                "detail": f"CadQuery {cadquery['version']}" if cadquery["present"] else "cadquery not importable",
            },
            {
                "kind": "ocp",
                "detail": f"OCP {ocp['version']}" if ocp["present"] else "OCP not importable",
            },
            {
                "kind": "freecad",
                "detail": f"FreeCAD {freecad['version']}" if freecad["present"] else "FreeCAD module not importable",
            },
            {
                "kind": "freecadcmd",
                "detail": freecadcmd if freecadcmd else "freecadcmd not found on PATH",
            },
            {"kind": "platform", "detail": platform.platform()},
        ],
        "errors": errors,
        "details": {
            "capabilities": capabilities,
            "python": {"version": platform.python_version(), "executable": sys.executable},
            "cadquery": cadquery,
            "ocp": ocp,
            "freecad": freecad,
            "freecadcmd": freecadcmd,
            "aabb_checker": True,
        },
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
