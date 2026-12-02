#!/usr/bin/env python3
"""Tessellate one STEP shape into a compact render mesh through CadQuery/OCP.

Reads one JSON request on stdin and writes one JSON evidence object on stdout.
The canvas panel renders `details.vertices` / `details.indices` directly; the
tolerance is coarsened automatically so the payload stays under the runner's
stdout budget.

Request: {stepPath, tolerance?, maxTriangles?}
"""

import json
import os
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_export_mesh"
LIBRARY_VERSION = "hermod-magni-step-mesh@0.1.0"
DEFAULT_TOLERANCE = 0.2
DEFAULT_MAX_TRIANGLES = 30_000
JSON_BUDGET = 900_000


def emit(passed, evidence, errors, details):
    print(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "passed": passed,
                "tool": TOOL,
                "library_version": LIBRARY_VERSION,
                "evidence": evidence,
                "errors": errors,
                "details": details,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )


def fail(code, message):
    emit(False, [], [{"code": code, "message": message}], {"ruleset": "step-mesh-v1"})


def read_number(raw, key, default, minimum):
    value = raw.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number.")
    value = float(value)
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}.")
    return value


def bounds_of(shape):
    box = shape.BoundingBox()
    return {
        "min": [round(float(box.xmin), 4), round(float(box.ymin), 4), round(float(box.zmin), 4)],
        "max": [round(float(box.xmax), 4), round(float(box.ymax), 4), round(float(box.zmax), 4)],
    }


def payload_size(details):
    return len(json.dumps(details, separators=(",", ":")).encode("utf-8"))


def main():
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError as exc:
        fail("INVALID_GEOMETRY", f"request is not valid JSON: {exc}")
        return
    if not isinstance(request, dict):
        fail("INVALID_GEOMETRY", "request must be a JSON object.")
        return

    step_path = request.get("stepPath")
    if not isinstance(step_path, str) or not step_path.strip():
        fail("INVALID_GEOMETRY", "stepPath must be a non-empty string.")
        return
    if not os.path.isfile(step_path):
        fail("MESH_FILE_NOT_FOUND", f"STEP file does not exist: {step_path}")
        return

    try:
        tolerance = read_number(request, "tolerance", DEFAULT_TOLERANCE, 0.001)
        max_triangles = int(read_number(request, "maxTriangles", DEFAULT_MAX_TRIANGLES, 100))
    except ValueError as exc:
        fail("INVALID_GEOMETRY", str(exc))
        return

    try:
        import cadquery as cq
    except Exception as exc:  # noqa: BLE001
        fail(
            "CADQUERY_MISSING",
            "CadQuery is required to tessellate STEP geometry; install cadquery "
            f"or configure a Python interpreter that provides it ({exc}).",
        )
        return

    try:
        shape = cq.importers.importStep(step_path).val()
    except Exception as exc:  # noqa: BLE001
        fail("STEP_IMPORT_FAILED", f"could not import STEP shape: {exc}")
        return

    evidence = [{"kind": "source", "detail": os.path.basename(step_path)}]
    attempts = 0
    truncated = 0
    while True:
        attempts += 1
        try:
            vertices, triangles = shape.tessellate(tolerance, min(0.5, tolerance))
        except Exception as exc:  # noqa: BLE001
            fail("TESSELLATION_FAILED", f"tessellation failed: {exc}")
            return

        if len(triangles) > max_triangles:
            truncated = len(triangles) - max_triangles
            triangles = triangles[:max_triangles]

        flat_vertices = []
        for vertex in vertices:
            x, y, z = vertex.toTuple()
            flat_vertices.extend((round(float(x), 4), round(float(y), 4), round(float(z), 4)))
        flat_indices = [int(index) for triangle in triangles for index in triangle]

        details = {
            "ruleset": "step-mesh-v1",
            "confidence": "high",
            "cadquery_version": getattr(cq, "__version__", "unknown"),
            "stepPath": step_path,
            "tolerance": round(tolerance, 4),
            "attempts": attempts,
            "vertexCount": len(vertices),
            "triangleCount": len(triangles),
            "truncatedTriangles": truncated,
            "bounds": bounds_of(shape),
            "vertices": flat_vertices,
            "indices": flat_indices,
        }

        if payload_size(details) <= JSON_BUDGET or attempts >= 8:
            break
        tolerance *= 1.6
        max_triangles = max(100, int(max_triangles * 0.7))

    if truncated > 0:
        evidence.append(
            {
                "kind": "truncation",
                "detail": f"{truncated} triangle(s) dropped to keep the mesh payload bounded.",
            }
        )
    evidence.append(
        {
            "kind": "mesh",
            "detail": f"{len(triangles)} triangles, {len(vertices)} vertices at tolerance {round(tolerance, 4)} mm.",
        }
    )
    emit(True, evidence, [], details)


if __name__ == "__main__":
    main()
