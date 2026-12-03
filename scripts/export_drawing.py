#!/usr/bin/env python3
"""Export a STEP shape or assembly to a hidden-line SVG mechanical drawing.

Reads one JSON request on stdin and writes one JSON evidence object on stdout.
The drawing is produced by CadQuery's HLR-based SVG exporter; a 2D projection
view is chosen deterministically from `view` (`iso` by default).

Request: {stepPath | parts: [{id, stepPath}], view?, outputPath?, width?, height?}
"""

import json
import os
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_export_drawing"
LIBRARY_VERSION = "hermod-magni-export-drawing@0.1.0"
MAX_SVG_BYTES = 16 * 1024 * 1024
DEFAULT_VIEW = "iso"
VIEW_DIRECTIONS = {
    "iso": (-1.75, 1.1, 5),
    "front": (0, -1, 0),
    "top": (0, 0, 1),
    "side": (-1, 0, 0),
}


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


def fail(code, message, details=None):
    emit(False, [], [{"code": code, "message": message}], details or {"ruleset": "export-drawing-v1"})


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
            parts.append((part_id, step_path))
        return parts

    step_path = request.get("stepPath")
    if not isinstance(step_path, str) or not step_path.strip():
        raise ValueError("stepPath or parts must be provided.")
    return [(os.path.splitext(os.path.basename(step_path))[0], step_path)]


def read_number(raw, key, default, minimum, maximum):
    value = raw.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a number.")
    value = float(value)
    if value < minimum or value > maximum:
        raise ValueError(f"{key} must be between {minimum} and {maximum}.")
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


def main() -> int:
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError as exc:
        fail("INVALID_DRAWING", f"request is not valid JSON: {exc}")
        return 2
    if not isinstance(request, dict):
        fail("INVALID_DRAWING", "request must be a JSON object.")
        return 2

    details = {"ruleset": "export-drawing-v1", "view": DEFAULT_VIEW}
    try:
        parts = read_parts(request)
        view = request.get("view", DEFAULT_VIEW)
        if not isinstance(view, str) or view not in VIEW_DIRECTIONS:
            raise ValueError(f"view must be one of {sorted(VIEW_DIRECTIONS)}.")
        width = read_number(request, "width", 1000, 200, 4000)
        height = read_number(request, "height", 800, 200, 4000)
    except ValueError as exc:
        fail("INVALID_DRAWING", str(exc), details)
        return 2

    missing = [path for _part_id, path in parts if not os.path.isfile(path)]
    if missing:
        details["missingSources"] = missing
        fail("DRAWING_SOURCE_MISSING", f"STEP file does not exist: {missing[0]}", details)
        return 0

    output_path = request.get("outputPath")
    if not isinstance(output_path, str) or not output_path.strip():
        output_path = os.path.splitext(parts[0][1])[0] + "-drawing.svg"
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    details["outputPath"] = output_path
    details["view"] = view
    details["partCount"] = len(parts)

    try:
        import cadquery as cq
    except Exception as exc:  # noqa: BLE001
        fail(
            "CADQUERY_MISSING",
            "CadQuery is required to export STEP drawings; install cadquery or "
            f"configure a Python interpreter that provides it ({exc}).",
            details,
        )
        return 0

    shapes = []
    evidence = []
    for part_id, step_path in parts:
        try:
            shape = cq.importers.importStep(step_path).val()
        except Exception as exc:  # noqa: BLE001
            fail(
                "DRAWING_SOURCE_MISSING",
                f"{part_id}: could not import STEP shape: {exc}",
                details,
            )
            return 0
        shapes.append(shape)
        evidence.append({"kind": "source", "detail": f"{part_id}: {os.path.basename(step_path)}"})

    options = {
        "width": width,
        "height": height,
        "marginLeft": 20,
        "marginTop": 20,
        "projectionDir": VIEW_DIRECTIONS[view],
        "showAxes": False,
        "showHidden": False,
        # -1 lets CadQuery derive a ~1 px stroke from the view scale; a raw
        # 0.5 would be multiplied by the zoom and render as thick bars.
        "strokeWidth": -1,
    }
    try:
        compound = cq.Compound.makeCompound(shapes)
        cq.exporters.export(compound, output_path, opt=options)
    except Exception as exc:  # noqa: BLE001
        fail("DRAWING_EXPORT_FAILED", f"SVG projection failed: {exc}", details)
        return 0

    if not os.path.isfile(output_path):
        fail("DRAWING_EXPORT_FAILED", "CadQuery did not produce the SVG file.", details)
        return 0

    size = os.path.getsize(output_path)
    details["bytes"] = size
    details["svgPath"] = output_path
    details["format"] = "svg"
    details["cadquery_version"] = getattr(cq, "__version__", "unknown")
    details["bounds"] = union_bounds(shapes)
    if size > MAX_SVG_BYTES:
        fail(
            "DRAWING_EXPORT_FAILED",
            f"drawing SVG is too large ({size} bytes, limit {MAX_SVG_BYTES}).",
            details,
        )
        return 0

    evidence.append(
        {
            "kind": "drawing",
            "detail": f"{os.path.basename(output_path)} ({size} bytes, view={view})",
        }
    )
    emit(True, evidence, [], details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
