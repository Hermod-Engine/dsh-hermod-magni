#!/usr/bin/env python3
"""Tessellate one STEP shape or a multi-part assembly into a render mesh.

Reads one JSON request on stdin and writes one JSON evidence object on stdout.
The canvas panel renders `details.vertices` / `details.indices` and uses
`details.parts` to colour each component separately. When the payload would
exceed the runner's stdout budget, tolerance is coarsened automatically.

Request: {stepPath | parts: [{id, stepPath}], tolerance?, maxTriangles?}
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


def box_dict(box):
    return {
        "min": [round(float(box.xmin), 4), round(float(box.ymin), 4), round(float(box.zmin), 4)],
        "max": [round(float(box.xmax), 4), round(float(box.ymax), 4), round(float(box.zmax), 4)],
    }


def union_bounds(shapes):
    bounds = None
    for shape in shapes:
        box = shape.BoundingBox()
        if bounds is None:
            bounds = [box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax]
        else:
            bounds = [
                min(bounds[0], box.xmin),
                min(bounds[1], box.ymin),
                min(bounds[2], box.zmin),
                max(bounds[3], box.xmax),
                max(bounds[4], box.ymax),
                max(bounds[5], box.zmax),
            ]
    return {
        "min": [round(bounds[0], 4), round(bounds[1], 4), round(bounds[2], 4)],
        "max": [round(bounds[3], 4), round(bounds[4], 4), round(bounds[5], 4)],
    }


def read_parts(request):
    raw_parts = request.get("parts")
    if raw_parts is not None:
        if not isinstance(raw_parts, list) or not raw_parts:
            raise ValueError("parts must be a non-empty array.")
        parts = []
        for index, raw in enumerate(raw_parts):
            if not isinstance(raw, dict):
                raise ValueError(f"parts[{index}] must be an object.")
            part_id = raw.get("id")
            step_path = raw.get("stepPath")
            if not isinstance(part_id, str) or not part_id.strip():
                part_id = f"part-{index + 1}"
            if not isinstance(step_path, str) or not step_path.strip():
                raise ValueError(f"parts[{index}].stepPath must be a non-empty string.")
            if not os.path.isfile(step_path):
                raise FileNotFoundError(f"STEP file does not exist: {step_path}")
            parts.append((part_id, step_path))
        return parts

    step_path = request.get("stepPath")
    if not isinstance(step_path, str) or not step_path.strip():
        raise ValueError("stepPath or parts must be provided.")
    if not os.path.isfile(step_path):
        raise FileNotFoundError(f"STEP file does not exist: {step_path}")
    return [(os.path.splitext(os.path.basename(step_path))[0], step_path)]


def build_mesh(shapes, tolerance, max_triangles):
    per_part_cap = max(100, max_triangles // max(1, len(shapes)))
    vertices_out = []
    indices_out = []
    part_meta = []
    truncated = 0

    for part_id, shape in shapes:
        vertices, triangles = shape.tessellate(tolerance, min(0.5, tolerance))
        if len(triangles) > per_part_cap:
            truncated += len(triangles) - per_part_cap
            triangles = triangles[:per_part_cap]
        vertex_offset = len(vertices_out) // 3
        index_offset = len(indices_out)
        for vertex in vertices:
            x, y, z = vertex.toTuple()
            vertices_out.extend((round(float(x), 4), round(float(y), 4), round(float(z), 4)))
        indices_out.extend(
            int(index) + vertex_offset for triangle in triangles for index in triangle
        )
        part_meta.append(
            {
                "id": part_id,
                "vertexOffset": vertex_offset,
                "indexOffset": index_offset,
                "indexCount": len(triangles) * 3,
                "triangleCount": len(triangles),
                "vertexCount": len(vertices),
                "bounds": box_dict(shape.BoundingBox()),
            }
        )

    return vertices_out, indices_out, part_meta, truncated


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

    try:
        parts = read_parts(request)
        tolerance = read_number(request, "tolerance", DEFAULT_TOLERANCE, 0.001)
        max_triangles = int(read_number(request, "maxTriangles", DEFAULT_MAX_TRIANGLES, 100))
    except FileNotFoundError as exc:
        fail("MESH_FILE_NOT_FOUND", str(exc))
        return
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

    shapes = []
    evidence = []
    for part_id, step_path in parts:
        try:
            shape = cq.importers.importStep(step_path).val()
        except Exception as exc:  # noqa: BLE001
            fail("STEP_IMPORT_FAILED", f"{part_id}: could not import STEP shape: {exc}")
            return
        shapes.append((part_id, shape))
        evidence.append({"kind": "source", "detail": f"{part_id}: {os.path.basename(step_path)}"})

    attempts = 0
    while True:
        attempts += 1
        vertices, indices, part_meta, truncated = build_mesh(
            shapes, tolerance, max_triangles
        )
        try:
            bounds = union_bounds([shape for _part_id, shape in shapes])
        except Exception as exc:  # noqa: BLE001
            fail("TESSELLATION_FAILED", f"bounding box failed: {exc}")
            return

        total_triangles = sum(part["triangleCount"] for part in part_meta)
        details = {
            "ruleset": "step-mesh-v1",
            "confidence": "high",
            "cadquery_version": getattr(cq, "__version__", "unknown"),
            "partCount": len(part_meta),
            "tolerance": round(tolerance, 4),
            "attempts": attempts,
            "vertexCount": len(vertices) // 3,
            "triangleCount": total_triangles,
            "truncatedTriangles": truncated,
            "bounds": bounds,
            "parts": part_meta,
            "vertices": vertices,
            "indices": indices,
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
            "detail": (
                f"{len(part_meta)} part(s), {total_triangles} triangles, "
                f"{details['vertexCount']} vertices at tolerance {round(tolerance, 4)} mm."
            ),
        }
    )
    emit(True, evidence, [], details)


if __name__ == "__main__":
    main()
