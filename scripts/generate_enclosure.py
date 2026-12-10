#!/usr/bin/env python3
"""Generate a deterministic open-top enclosure STEP from a board STEP.

Reads one JSON request on stdin and writes one JSON evidence object on stdout.
The enclosure is a rectangular shell around the real board BRep:

- outer width/depth = board bounds + 2 * clearance + 2 * wall thickness
- outer height = support height + floor thickness + board height + top clearance
- the top stays open; the cavity is cut through the top face
- four cylindrical supports raise the board by `supportHeightMm` above the floor

The shell must fit inside the requirement's mechanical envelope; if it does
not, the tool returns ENCLOSURE_ENVELOPE_TOO_SMALL and writes no STEP file.

Missing CadQuery or a missing board STEP is structured evidence, never a crash.
"""

import json
import os
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_generate_enclosure"
LIBRARY_VERSION = "hermod-magni-generate-enclosure@0.1.0"
RULESET = "enclosure-shell-v1"
MAX_STEP_BYTES = 64 * 1024 * 1024

DEFAULTS = {
    "wallThicknessMm": 2.0,
    "clearanceMm": 4.0,
    "floorThicknessMm": 2.0,
    "supportDiameterMm": 4.0,
    "supportHeightMm": 3.0,
    "supportInsetMm": 4.0,
}
LIMITS = {
    "wallThicknessMm": (0.5, 10.0),
    "clearanceMm": (0.0, 50.0),
    "floorThicknessMm": (0.5, 10.0),
    "supportDiameterMm": (1.0, 20.0),
    "supportHeightMm": (0.0, 30.0),
    "supportInsetMm": (0.0, 50.0),
}
OPTION_COUNT_LIMIT = 4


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
    emit(False, [], [{"code": code, "message": message}], details or {"ruleset": RULESET})


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_vec3(value):
    return isinstance(value, list) and len(value) == 3 and all(is_number(item) for item in value)


def parse_box(raw, label):
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object.")
    minimum = raw.get("min")
    maximum = raw.get("max")
    if not is_vec3(minimum) or not is_vec3(maximum):
        raise ValueError(f"{label}.min and {label}.max must be [x, y, z] number arrays.")
    low = [float(value) for value in minimum]
    high = [float(value) for value in maximum]
    if any(low[index] > high[index] for index in range(3)):
        raise ValueError(f"{label}.min must not exceed {label}.max on any axis.")
    return low, high


def box_dict(low, high, digits=3):
    return {
        "min": [round(float(value), digits) for value in low],
        "max": [round(float(value), digits) for value in high],
    }


def read_options(request):
    options = {}
    for key, default in DEFAULTS.items():
        raw = request.get(key)
        if raw is None:
            options[key] = default
            continue
        if not is_number(raw):
            raise ValueError(f"{key} must be a number.")
        minimum, maximum = LIMITS[key]
        value = float(raw)
        if value < minimum or value > maximum:
            raise ValueError(f"{key} must be between {minimum} and {maximum}.")
        options[key] = value
    return options


def main() -> int:
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError as exc:
        fail("INVALID_ENCLOSURE_INPUT", f"request is not valid JSON: {exc}")
        return 2
    if not isinstance(request, dict):
        fail("INVALID_ENCLOSURE_INPUT", "request must be a JSON object.")
        return 2

    details = {"ruleset": RULESET, "confidence": "high"}
    try:
        envelope_low, envelope_high = parse_box(request.get("envelope"), "envelope")
    except ValueError as exc:
        fail("INVALID_ENCLOSURE_INPUT", str(exc), details)
        return 2
    details["envelope"] = box_dict(envelope_low, envelope_high)

    board_step_path = request.get("boardStepPath")
    if not isinstance(board_step_path, str) or not board_step_path.strip():
        fail("INVALID_ENCLOSURE_INPUT", "boardStepPath must be a non-empty string.", details)
        return 2
    board_step_path = os.path.abspath(board_step_path)

    output_path = request.get("outputPath")
    if output_path is None or (isinstance(output_path, str) and not output_path.strip()):
        output_path = os.path.splitext(board_step_path)[0] + "-enclosure.step"
    elif not isinstance(output_path, str):
        fail("INVALID_ENCLOSURE_INPUT", "outputPath must be a string.", details)
        return 2
    output_path = os.path.abspath(output_path)

    try:
        options = read_options(request)
    except ValueError as exc:
        fail("INVALID_ENCLOSURE_INPUT", str(exc), details)
        return 2
    details.update(options)
    details["boardStepPath"] = board_step_path
    details["outputPath"] = output_path

    if not os.path.isfile(board_step_path):
        fail("ENCLOSURE_SOURCE_MISSING", f"board STEP not found: {board_step_path}", details)
        return 0

    try:
        import cadquery as cq
    except Exception as exc:  # noqa: BLE001
        fail(
            "CADQUERY_MISSING",
            "CadQuery is required to generate an enclosure; install cadquery or "
            f"configure a Python interpreter that provides it ({exc}).",
            details,
        )
        return 0

    try:
        board_shape = cq.importers.importStep(board_step_path).val()
        board_box = board_shape.BoundingBox()
    except Exception as exc:  # noqa: BLE001
        fail("ENCLOSURE_SOURCE_MISSING", f"could not import board STEP: {exc}", details)
        return 0

    board_low = [board_box.xmin, board_box.ymin, board_box.zmin]
    board_high = [board_box.xmax, board_box.ymax, board_box.zmax]
    board_size = [board_high[index] - board_low[index] for index in range(3)]
    if min(board_size) <= 0.0:
        fail("INVALID_ENCLOSURE_INPUT", "board STEP has a degenerate bounding box.", details)
        return 0
    details["boardBounds"] = box_dict(board_low, board_high)
    details["boardSizeMm"] = [round(value, 3) for value in board_size]

    wall = options["wallThicknessMm"]
    clearance = options["clearanceMm"]
    floor = options["floorThicknessMm"]
    support_diameter = options["supportDiameterMm"]
    support_height = options["supportHeightMm"]
    support_inset = options["supportInsetMm"]

    width = board_size[0] + 2 * clearance + 2 * wall
    depth = board_size[1] + 2 * clearance + 2 * wall
    height = support_height + floor + board_size[2] + clearance
    center_x = (board_low[0] + board_high[0]) / 2.0
    center_y = (board_low[1] + board_high[1]) / 2.0
    outer_low = [
        center_x - width / 2.0,
        center_y - depth / 2.0,
        board_low[2] - support_height - floor,
    ]
    outer_high = [center_x + width / 2.0, center_y + depth / 2.0, board_high[2] + clearance]

    fits = all(
        outer_low[index] >= envelope_low[index] - 1e-6
        and outer_high[index] <= envelope_high[index] + 1e-6
        for index in range(3)
    )
    details["outer"] = box_dict(outer_low, outer_high)
    details["outerSizeMm"] = [round(width, 3), round(depth, 3), round(height, 3)]
    details["fitsEnvelope"] = fits
    if not fits:
        envelope_size = [envelope_high[i] - envelope_low[i] for i in range(3)]
        details["requiredSizeMm"] = details["outerSizeMm"]
        details["envelopeSizeMm"] = [round(value, 3) for value in envelope_size]
        fail(
            "ENCLOSURE_ENVELOPE_TOO_SMALL",
            "enclosure needs at least "
            f"{width:.2f} x {depth:.2f} x {height:.2f} mm around the board, but the "
            f"envelope is {envelope_size[0]:.2f} x {envelope_size[1]:.2f} x "
            f"{envelope_size[2]:.2f} mm.",
            details,
        )
        return 0

    floor_top = outer_low[2] + floor
    inner_low = [outer_low[0] + wall, outer_low[1] + wall, floor_top]
    inner_high = [outer_high[0] - wall, outer_high[1] - wall, outer_high[2]]
    details["interior"] = box_dict(inner_low, inner_high)
    details["interiorSizeMm"] = [
        round(inner_high[index] - inner_low[index], 3) for index in range(3)
    ]

    try:
        outer = (
            cq.Workplane("XY")
            .box(width, depth, height)
            .translate(
                (
                    (outer_low[0] + outer_high[0]) / 2.0,
                    (outer_low[1] + outer_high[1]) / 2.0,
                    (outer_low[2] + outer_high[2]) / 2.0,
                )
            )
        )
        # Cut through the top face so the shell is open; extend 1 mm above.
        cavity_height = inner_high[2] - inner_low[2] + 1.0
        cavity = (
            cq.Workplane("XY")
            .box(inner_high[0] - inner_low[0], inner_high[1] - inner_low[1], cavity_height)
            .translate(
                (
                    (inner_low[0] + inner_high[0]) / 2.0,
                    (inner_low[1] + inner_high[1]) / 2.0,
                    (inner_low[2] + inner_high[2] + 1.0) / 2.0,
                )
            )
        )
        shell = outer.cut(cavity)

        supports = []
        if support_height > 0.0 and board_size[0] > support_diameter and board_size[1] > support_diameter:
            half = support_diameter / 2.0
            inset_x = min(support_inset, board_size[0] / 2.0 - half)
            inset_y = min(support_inset, board_size[1] / 2.0 - half)
            positions = [
                (board_low[0] + inset_x, board_low[1] + inset_y),
                (board_high[0] - inset_x, board_low[1] + inset_y),
                (board_high[0] - inset_x, board_high[1] - inset_y),
                (board_low[0] + inset_x, board_high[1] - inset_y),
            ]
            # Start 1 mm below the floor top so the support fuses with the floor.
            support_base = floor_top - 1.0
            support_solid_height = support_height + 1.0
            for index, (x, y) in enumerate(positions):
                support = cq.Solid.makeCylinder(
                    half,
                    support_solid_height,
                    cq.Vector(x, y, support_base),
                    cq.Vector(0, 0, 1),
                )
                shell = shell.union(support)
                supports.append(
                    {
                        "id": f"support-{index + 1}",
                        "x": round(x, 3),
                        "y": round(y, 3),
                        "diameterMm": round(support_diameter, 3),
                        "heightMm": round(support_height, 3),
                    }
                )
        details["supports"] = supports
        details["supportCount"] = len(supports)

        output_dir = os.path.dirname(output_path)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
        cq.exporters.export(shell.val(), output_path)
    except Exception as exc:  # noqa: BLE001
        fail("ENCLOSURE_EXPORT_FAILED", f"enclosure build/export failed: {exc}", details)
        return 0

    if not os.path.isfile(output_path):
        fail("ENCLOSURE_EXPORT_FAILED", "CadQuery did not produce the STEP file.", details)
        return 0
    size = os.path.getsize(output_path)
    if size > MAX_STEP_BYTES:
        fail(
            "ENCLOSURE_EXPORT_FAILED",
            f"enclosure STEP is too large ({size} bytes, limit {MAX_STEP_BYTES}).",
            details,
        )
        return 0

    try:
        volume = abs(float(shell.val().Volume()))
    except Exception:  # noqa: BLE001
        volume = None
    details["bytes"] = size
    details["enclosurePath"] = output_path
    details["volumeMm3"] = None if volume is None else round(volume, 3)
    details["cadqueryVersion"] = getattr(cq, "__version__", "unknown")

    evidence = [
        {"kind": "source", "detail": f"board STEP: {os.path.basename(board_step_path)}"},
        {
            "kind": "enclosure",
            "detail": (
                f"{width:.2f} x {depth:.2f} x {height:.2f} mm shell, "
                f"{wall:.2f} mm walls, {len(supports)} supports"
            ),
        },
        {
            "kind": "artifact",
            "detail": f"{os.path.basename(output_path)} ({size} bytes)",
        },
    ]
    emit(True, evidence, [], details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
