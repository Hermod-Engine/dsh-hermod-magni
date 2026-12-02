#!/usr/bin/env python3
"""Deterministic AABB / keep-out interference check.

No CAD kernel is required: components, enclosure interior, and obstacles are
axis-aligned boxes in millimetres. This is deliberately conservative and
returns structured violations rather than a boolean.
"""

import json
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_interference_check"
LIBRARY_VERSION = "hermod-magni-interference@0.1.0"
EPSILON = 1e-9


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


def overlaps(a, b):
    return all(
        a[0][i] < b[1][i] - EPSILON and b[0][i] < a[1][i] - EPSILON for i in range(3)
    )


def expanded(box, clearance):
    return (
        tuple(box[0][i] - clearance for i in range(3)),
        tuple(box[1][i] + clearance for i in range(3)),
    )


def inside(inner, outer):
    return all(
        inner[0][i] >= outer[0][i] - EPSILON and inner[1][i] <= outer[1][i] + EPSILON
        for i in range(3)
    )


def add_violation(violations, code, message, component_ids=None, obstacle_id=None):
    entry = {"code": code, "message": message}
    if component_ids is not None:
        entry["componentIds"] = component_ids
    if obstacle_id is not None:
        entry["obstacleId"] = obstacle_id
    violations.append(entry)


def check(request):
    violations = []
    if not isinstance(request, dict):
        add_violation(violations, "INVALID_GEOMETRY", "request must be a JSON object.")
        return violations, 0, 0

    components_raw = request.get("components")
    enclosure_raw = request.get("enclosure")
    if not isinstance(components_raw, list):
        add_violation(violations, "INVALID_GEOMETRY", "components must be an array.")
        return violations, 0, 0
    if not isinstance(enclosure_raw, dict):
        add_violation(violations, "INVALID_GEOMETRY", "enclosure must be an object.")
        return violations, len(components_raw), 0

    interior, error = parse_box(enclosure_raw.get("interior"))
    if error is not None:
        add_violation(violations, "INVALID_GEOMETRY", f"enclosure.interior: {error}.")

    obstacles_raw = enclosure_raw.get("obstacles", [])
    if not isinstance(obstacles_raw, list):
        add_violation(violations, "INVALID_GEOMETRY", "enclosure.obstacles must be an array.")
        obstacles_raw = []

    obstacles = []
    for index, raw in enumerate(obstacles_raw):
        box, error = parse_box(raw)
        obstacle_id = (raw.get("id") if isinstance(raw, dict) else None) or f"obstacle[{index}]"
        if error is not None:
            add_violation(
                violations,
                "INVALID_GEOMETRY",
                f"obstacle {obstacle_id}: {error}.",
                obstacle_id=obstacle_id,
            )
            continue
        obstacles.append((obstacle_id, box))

    components = []
    for index, raw in enumerate(components_raw):
        component_id = (raw.get("id") if isinstance(raw, dict) else None) or f"component[{index}]"
        box, error = parse_box(raw)
        if error is not None:
            add_violation(
                violations,
                "INVALID_GEOMETRY",
                f"component {component_id}: {error}.",
                component_ids=[component_id],
            )
            continue
        clearance = raw.get("clearance", 0.0)
        if (
            isinstance(clearance, bool)
            or not isinstance(clearance, (int, float))
            or clearance < 0
        ):
            add_violation(
                violations,
                "INVALID_GEOMETRY",
                f"component {component_id}: clearance must be a non-negative number.",
                component_ids=[component_id],
            )
            clearance = 0.0
        components.append((component_id, box, float(clearance)))

        if interior is not None and not inside(box, interior):
            add_violation(
                violations,
                "OUT_OF_ENCLOSURE",
                f"{component_id} is not fully inside the enclosure interior.",
                component_ids=[component_id],
            )

    for component_id, box, clearance in components:
        grown = expanded(box, clearance)
        for obstacle_id, obstacle in obstacles:
            if overlaps(box, obstacle):
                add_violation(
                    violations,
                    "ENCLOSURE_OVERLAP",
                    f"{component_id} intersects obstacle {obstacle_id}.",
                    component_ids=[component_id],
                    obstacle_id=obstacle_id,
                )
            elif overlaps(grown, obstacle):
                add_violation(
                    violations,
                    "CLEARANCE_VIOLATION",
                    f"{component_id} is within its {clearance} mm clearance of obstacle {obstacle_id}.",
                    component_ids=[component_id],
                    obstacle_id=obstacle_id,
                )

    for left in range(len(components)):
        for right in range(left + 1, len(components)):
            left_id, left_box, left_clearance = components[left]
            right_id, right_box, right_clearance = components[right]
            if overlaps(left_box, right_box):
                add_violation(
                    violations,
                    "COMPONENT_OVERLAP",
                    f"{left_id} intersects {right_id}.",
                    component_ids=[left_id, right_id],
                )
            elif overlaps(
                expanded(left_box, left_clearance), expanded(right_box, right_clearance)
            ):
                add_violation(
                    violations,
                    "CLEARANCE_VIOLATION",
                    f"{left_id} and {right_id} violate their combined clearance.",
                    component_ids=[left_id, right_id],
                )

    return violations, len(components), len(obstacles)


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "passed": False,
                    "tool": TOOL,
                    "library_version": LIBRARY_VERSION,
                    "evidence": [{"kind": "input", "detail": "stdin was not valid JSON."}],
                    "errors": [{"code": "INVALID_INPUT", "message": str(exc)}],
                    "details": {},
                },
                ensure_ascii=False,
            )
        )
        return 2

    violations, component_count, obstacle_count = check(request)

    payload = {
        "schema_version": SCHEMA_VERSION,
        "passed": not violations,
        "tool": TOOL,
        "library_version": LIBRARY_VERSION,
        "evidence": [
            {
                "kind": "ruleset",
                "detail": "AABB containment, obstacle overlap, component overlap, and per-component clearance.",
            },
            {
                "kind": "count",
                "detail": f"Checked {component_count} component(s) against {obstacle_count} obstacle(s).",
            },
            {
                "kind": "verdict",
                "detail": f"{len(violations)} violation(s).",
            },
        ],
        "errors": [
            {
                "code": violation["code"],
                "message": violation["message"],
                "refDes": violation["componentIds"][0],
            }
            for violation in violations
            if violation.get("componentIds")
        ]
        + [
            {"code": violation["code"], "message": violation["message"]}
            for violation in violations
            if not violation.get("componentIds")
        ],
        "details": {
            "component_count": component_count,
            "obstacle_count": obstacle_count,
            "violations": violations,
            "ruleset": "aabb-keepout-v1",
        },
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
