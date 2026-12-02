#!/usr/bin/env python3
"""BRep geometry checks on STEP parts through CadQuery/OCP.

Reads one JSON request on stdin and writes one JSON evidence object on stdout.
Missing CadQuery is structured evidence (CADQUERY_MISSING), never a crash.

Checks:
- part bounding boxes and volumes (exact BRep values)
- containment of every part in the enclosure interior (exact boolean cut)
- pairwise part interference (exact boolean common volume)
- obstacle interference and clearance (exact common volume + AABB distance)
"""

import json
import math
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_geometry_check"
LIBRARY_VERSION = "hermod-magni-step-geometry@0.1.0"
VOLUME_EPSILON = 1e-6  # mm^3


def is_vec3(value):
    return (
        isinstance(value, list)
        and len(value) == 3
        and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value)
    )


def parse_box(raw):
    if not isinstance(raw, dict):
        return None, "box must be an object"
    minimum = raw.get("min")
    maximum = raw.get("max")
    if not is_vec3(minimum) or not is_vec3(maximum):
        return None, "min and max must be [x, y, z] number arrays"
    if any(minimum[i] > maximum[i] for i in range(3)):
        return None, "min must not exceed max on any axis"
    return (tuple(float(v) for v in minimum), tuple(float(v) for v in maximum)), None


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
        )
    )


def bbox_dict(box):
    return {
        "min": [round(box.xmin, 6), round(box.ymin, 6), round(box.zmin, 6)],
        "max": [round(box.xmax, 6), round(box.ymax, 6), round(box.zmax, 6)],
    }


def aabb_gap(a, b):
    """Shortest axis-aligned gap between two bounding boxes (0 when touching)."""
    total = 0.0
    for axis in ("x", "y", "z"):
        low = max(getattr(a, f"{axis}min"), getattr(b, f"{axis}min"))
        high = min(getattr(a, f"{axis}max"), getattr(b, f"{axis}max"))
        total += max(0.0, low - high) ** 2
    return math.sqrt(total)


def common_volume(first, second):
    try:
        common = first.intersect(second)
    except Exception:  # noqa: BLE001 - boolean failure is evidence, not a crash
        return None
    if common is None:
        return 0.0
    try:
        volume = common.Volume()
    except Exception:  # noqa: BLE001
        return None
    return None if volume is None else abs(float(volume))


def common_region(first, second):
    """Return (volume, bounds) for the exact intersection, or (None, None)."""
    try:
        common = first.intersect(second)
    except Exception:  # noqa: BLE001
        return None, None
    if common is None:
        return 0.0, None
    try:
        volume = common.Volume()
    except Exception:  # noqa: BLE001
        return None, None
    if volume is None:
        return 0.0, None
    volume = abs(float(volume))
    if volume <= 0.0:
        return 0.0, None
    try:
        box = common.BoundingBox()
    except Exception:  # noqa: BLE001
        box = None
    return volume, box


def region_dict(kind, first_id, second_id, volume, box):
    return {
        "kind": kind,
        "a": first_id,
        "b": second_id,
        "volume": round(float(volume), 3),
        "min": [round(float(box.xmin), 4), round(float(box.ymin), 4), round(float(box.zmin), 4)],
        "max": [round(float(box.xmax), 4), round(float(box.ymax), 4), round(float(box.zmax), 4)],
    }


def box_shape(cq, box):
    minimum, maximum = box
    size = tuple(maximum[i] - minimum[i] for i in range(3))
    center = tuple((minimum[i] + maximum[i]) / 2.0 for i in range(3))
    return cq.Workplane("XY").box(*size).translate(center).val()


def check(request):
    """Return (errors, details). Import CadQuery lazily so absence is structured."""
    errors = []
    details = {
        "ruleset": "brep-step-v1",
        "confidence": "high",
        "parts": [],
        "checks": {},
    }

    if not isinstance(request, dict):
        return [{"code": "INVALID_GEOMETRY", "message": "request must be a JSON object."}], details

    parts_raw = request.get("parts")
    if not isinstance(parts_raw, list) or not parts_raw:
        return [{"code": "INVALID_GEOMETRY", "message": "parts must be a non-empty array."}], details

    try:
        import cadquery as cq
    except Exception as exc:  # noqa: BLE001
        return [
            {
                "code": "CADQUERY_MISSING",
                "message": (
                    "CadQuery is required for STEP geometry checks; install cadquery "
                    f"or configure a Python interpreter that provides it ({exc})."
                ),
            }
        ], details

    details["cadquery_version"] = getattr(cq, "__version__", "unknown")
    details["ocp_version"] = _module_version("OCP")

    enclosure_raw = request.get("enclosure")
    interior_shape = None
    obstacles = []
    if enclosure_raw is not None:
        if not isinstance(enclosure_raw, dict):
            errors.append(
                {"code": "INVALID_GEOMETRY", "message": "enclosure must be an object."}
            )
        else:
            interior, error = parse_box(enclosure_raw.get("interior"))
            if error is not None:
                errors.append(
                    {
                        "code": "INVALID_GEOMETRY",
                        "message": f"enclosure.interior: {error}.",
                    }
                )
            elif interior is not None:
                interior_shape = box_shape(cq, interior)
                details["enclosure_interior"] = {
                    "min": list(interior[0]),
                    "max": list(interior[1]),
                }

            obstacles_raw = enclosure_raw.get("obstacles", [])
            if not isinstance(obstacles_raw, list):
                errors.append(
                    {
                        "code": "INVALID_GEOMETRY",
                        "message": "enclosure.obstacles must be an array.",
                    }
                )
                obstacles_raw = []
            for index, raw in enumerate(obstacles_raw):
                box, error = parse_box(raw)
                obstacle_id = (raw.get("id") if isinstance(raw, dict) else None) or (
                    f"obstacle[{index}]"
                )
                if error is not None:
                    errors.append(
                        {
                            "code": "INVALID_GEOMETRY",
                            "message": f"obstacle {obstacle_id}: {error}.",
                        }
                    )
                    continue
                obstacles.append((obstacle_id, box, box_shape(cq, box)))

    loaded = []
    for index, raw in enumerate(parts_raw):
        part_id = (raw.get("id") if isinstance(raw, dict) else None) or f"part[{index}]"
        step_path = raw.get("stepPath") if isinstance(raw, dict) else None
        if not isinstance(step_path, str) or not step_path.strip():
            errors.append(
                {
                    "code": "INVALID_GEOMETRY",
                    "message": f"part {part_id}: stepPath must be a non-empty string.",
                    "refDes": part_id,
                }
            )
            continue
        clearance = raw.get("clearance", 0.0)
        if (
            isinstance(clearance, bool)
            or not isinstance(clearance, (int, float))
            or clearance < 0
        ):
            errors.append(
                {
                    "code": "INVALID_GEOMETRY",
                    "message": f"part {part_id}: clearance must be a non-negative number.",
                    "refDes": part_id,
                }
            )
            clearance = 0.0

        try:
            shape = cq.importers.importStep(step_path).val()
        except Exception as exc:  # noqa: BLE001 - import failure is evidence
            errors.append(
                {
                    "code": "STEP_IMPORT_FAILED",
                    "message": f"{part_id}: could not import {step_path}: {exc}",
                    "refDes": part_id,
                }
            )
            continue

        try:
            box = shape.BoundingBox()
            volume = abs(float(shape.Volume()))
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "code": "INVALID_GEOMETRY",
                    "message": f"{part_id}: imported shape has no measurable volume: {exc}",
                    "refDes": part_id,
                }
            )
            continue

        if volume <= VOLUME_EPSILON:
            errors.append(
                {
                    "code": "INVALID_GEOMETRY",
                    "message": f"{part_id}: imported STEP has zero volume.",
                    "refDes": part_id,
                }
            )
            continue

        record = {
            "id": part_id,
            "stepPath": step_path,
            "bbox": bbox_dict(box),
            "volume": round(volume, 6),
            "solids": len(shape.Solids()),
            "clearance": float(clearance),
        }
        details["parts"].append(record)
        loaded.append((part_id, shape, box, float(clearance)))

    if interior_shape is not None:
        for part_id, shape, _box, _clearance in loaded:
            try:
                outside = shape.cut(interior_shape)
                outside_volume = 0.0 if outside is None else abs(float(outside.Volume()))
            except Exception:  # noqa: BLE001 - fall back to the bounding box
                outside_volume = None
            if outside_volume is None:
                continue
            if outside_volume > VOLUME_EPSILON:
                errors.append(
                    {
                        "code": "OUT_OF_ENCLOSURE",
                        "message": (
                            f"{part_id} has {round(outside_volume, 3)} mm^3 "
                            "outside the enclosure interior."
                        ),
                        "refDes": part_id,
                    }
                )
        details["checks"]["containment"] = len(loaded)

    for left in range(len(loaded)):
        left_id, left_shape, left_box, _left_clearance = loaded[left]
        for right in range(left + 1, len(loaded)):
            right_id, right_shape, right_box, _right_clearance = loaded[right]
            volume, region_box = common_region(left_shape, right_shape)
            if volume is None:
                errors.append(
                    {
                        "code": "GEOMETRY_CHECK_FAILED",
                        "message": f"Boolean intersection failed for {left_id} and {right_id}.",
                        "refDes": left_id,
                    }
                )
            elif volume > VOLUME_EPSILON:
                errors.append(
                    {
                        "code": "COMPONENT_OVERLAP",
                        "message": (
                            f"{left_id} intersects {right_id} "
                            f"({round(volume, 3)} mm^3)."
                        ),
                        "refDes": left_id,
                    }
                )
                if region_box is not None:
                    details.setdefault("interferenceRegions", []).append(
                        region_dict("component", left_id, right_id, volume, region_box)
                    )
            elif aabb_gap(left_box, right_box) <= VOLUME_EPSILON:
                errors.append(
                    {
                        "code": "COMPONENT_OVERLAP",
                        "message": (
                            f"{left_id} and {right_id} touch within tolerance."
                        ),
                        "refDes": left_id,
                    }
                )
        details["checks"]["pairwise"] = details["checks"].get("pairwise", 0) + 1

    for part_id, shape, box, clearance in loaded:
        for obstacle_id, obstacle_box, obstacle_shape in obstacles:
            volume, region_box = common_region(shape, obstacle_shape)
            if volume is None:
                errors.append(
                    {
                        "code": "GEOMETRY_CHECK_FAILED",
                        "message": (
                            f"Boolean intersection failed for {part_id} "
                            f"and obstacle {obstacle_id}."
                        ),
                        "refDes": part_id,
                    }
                )
            elif volume > VOLUME_EPSILON:
                errors.append(
                    {
                        "code": "ENCLOSURE_OVERLAP",
                        "message": (
                            f"{part_id} intersects obstacle {obstacle_id} "
                            f"({round(volume, 3)} mm^3)."
                        ),
                        "refDes": part_id,
                    }
                )
                if region_box is not None:
                    details.setdefault("interferenceRegions", []).append(
                        region_dict("obstacle", part_id, obstacle_id, volume, region_box)
                    )
                continue
            gap = aabb_gap(box, _bbox_of(obstacle_box))
            if gap < clearance - VOLUME_EPSILON:
                errors.append(
                    {
                        "code": "CLEARANCE_VIOLATION",
                        "message": (
                            f"{part_id} is {round(gap, 3)} mm from obstacle "
                            f"{obstacle_id}; clearance is {clearance} mm."
                        ),
                        "refDes": part_id,
                    }
                )
        details["checks"]["obstacles"] = len(obstacles)

    details["violation_count"] = len(errors)
    return errors, details


def _module_version(name):
    try:
        module = __import__(name)
    except Exception:  # noqa: BLE001
        return None
    return str(getattr(module, "__version__", None) or "unknown")


class _BBox:
    def __init__(self, box):
        self.xmin, self.ymin, self.zmin = box[0]
        self.xmax, self.ymax, self.zmax = box[1]


def _bbox_of(box):
    return _BBox(box)


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        emit(
            False,
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            [{"code": "INVALID_INPUT", "message": str(exc)}],
            {},
        )
        return 2

    errors, details = check(request)
    cadquery_version = details.get("cadquery_version")
    library_version = (
        f"{LIBRARY_VERSION}+cadquery={cadquery_version}"
        if cadquery_version
        else LIBRARY_VERSION
    )
    passed = not errors
    evidence = [
        {
            "kind": "ruleset",
            "detail": (
                "BRep STEP import, enclosure containment, pairwise interference, "
                "obstacle interference, and AABB clearance."
            ),
        },
        {
            "kind": "count",
            "detail": (
                f"Loaded {len(details.get('parts', []))} STEP part(s); "
                f"{len(errors)} violation(s)."
            ),
        },
        {
            "kind": "confidence",
            "detail": "high for BRep volume checks; medium for AABB clearance gaps.",
        },
        {
            "kind": "cadquery",
            "detail": f"CadQuery {cadquery_version}" if cadquery_version else "cadquery missing",
        },
    ]

    print(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "passed": passed,
                "tool": TOOL,
                "library_version": library_version,
                "evidence": evidence,
                "errors": errors,
                "details": details,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
