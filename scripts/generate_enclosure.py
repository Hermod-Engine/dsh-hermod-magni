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
import math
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
    "openingMarginMm": 1.0,
}
LIMITS = {
    "wallThicknessMm": (0.5, 10.0),
    "clearanceMm": (0.0, 50.0),
    "floorThicknessMm": (0.5, 10.0),
    "supportDiameterMm": (1.0, 20.0),
    "supportHeightMm": (0.0, 30.0),
    "supportInsetMm": (0.0, 50.0),
    "openingMarginMm": (0.0, 20.0),
}
EDGES = ("left", "right", "front", "back")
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


class OpeningError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_connectors(request):
    """Read optional connector descriptors for enclosure side-wall openings.

    Each connector names the board edge it sits on, the coordinate along that
    edge (board/STEP frame, mm), its width along the edge and its height above
    the board top. Missing connectors keep the plain shell behaviour.
    """
    raw = request.get("connectors")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("connectors must be an array.")
    connectors = []
    seen = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"connectors[{index}] must be an object.")
        ident = item.get("id")
        if not isinstance(ident, str) or not ident.strip():
            raise ValueError(f"connectors[{index}].id must be a non-empty string.")
        ident = ident.strip()
        if ident in seen:
            raise ValueError(f"duplicate connector id {ident!r}.")
        seen.add(ident)
        edge = item.get("edge")
        if edge not in EDGES:
            raise ValueError(
                f"connectors[{index}].edge must be one of left, right, front, back."
            )
        values = {}
        for field in ("positionMm", "widthMm", "heightMm"):
            value = item.get(field)
            if not is_number(value) or not math.isfinite(float(value)):
                raise ValueError(f"connectors[{index}].{field} must be a finite number.")
            values[field] = float(value)
        if values["widthMm"] <= 0.0 or values["heightMm"] <= 0.0:
            raise ValueError(
                f"connectors[{index}].widthMm and heightMm must be positive."
            )
        connector = {
            "id": ident,
            "edge": edge,
            "positionMm": values["positionMm"],
            "widthMm": values["widthMm"],
            "heightMm": values["heightMm"],
        }
        kind = item.get("kind")
        if isinstance(kind, str) and kind.strip():
            connector["kind"] = kind.strip()
        connectors.append(connector)
    return connectors


def read_ventilation(request):
    """Read optional side-wall ventilation slot settings.

    Missing ventilation keeps the plain shell. Slots are distributed evenly on
    the selected side walls at a deterministic height above the floor.
    """
    raw = request.get("ventilation")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("ventilation must be an object.")
    edges = raw.get("edges", ["left", "right", "back"])
    if not isinstance(edges, list) or not edges:
        raise ValueError("ventilation.edges must be a non-empty array.")
    normalized_edges = []
    for edge in edges:
        if edge not in EDGES:
            raise ValueError("ventilation.edges entries must be left, right, front or back.")
        if edge not in normalized_edges:
            normalized_edges.append(edge)
    per_edge = raw.get("perEdge", 5)
    if not isinstance(per_edge, int) or isinstance(per_edge, bool) or not 1 <= per_edge <= 20:
        raise ValueError("ventilation.perEdge must be an integer between 1 and 20.")
    slot_width = raw.get("slotWidthMm", 2.0)
    if not is_number(slot_width) or not 1.0 <= float(slot_width) <= 20.0:
        raise ValueError("ventilation.slotWidthMm must be between 1 and 20.")
    slot_height = raw.get("slotHeightMm", 8.0)
    if not is_number(slot_height) or not 1.0 <= float(slot_height) <= 40.0:
        raise ValueError("ventilation.slotHeightMm must be between 1 and 40.")
    return {
        "edges": normalized_edges,
        "perEdge": per_edge,
        "slotWidthMm": float(slot_width),
        "slotHeightMm": float(slot_height),
    }


def plan_vents(
    ventilation,
    outer_low,
    outer_high,
    inner_low,
    inner_high,
    wall,
    opening_boxes,
):
    """Validate ventilation slots and compute wall aperture boxes and cutters."""
    if ventilation is None:
        return [], []
    floor_top = inner_low[2]
    usable_z_low = floor_top + 1.0
    usable_z_high = outer_high[2] - 1.0
    if usable_z_high - usable_z_low < 1.0:
        raise OpeningError(
            "ENCLOSURE_VENT_OUT_OF_BOUNDS",
            "enclosure wall is too short for ventilation slots.",
        )
    height = min(ventilation["slotHeightMm"], usable_z_high - usable_z_low)
    center_z = (usable_z_low + usable_z_high) / 2.0
    z_low = center_z - height / 2.0
    z_high = center_z + height / 2.0
    width = ventilation["slotWidthMm"]
    vents = []
    cutters = []
    report_boxes = list(opening_boxes)
    for edge in ventilation["edges"]:
        axis = 1 if edge in ("left", "right") else 0
        low = outer_low[axis] + 2.0
        high = outer_high[axis] - 2.0
        count = ventilation["perEdge"]
        pitch = (high - low) / count
        if high <= low or width > pitch - 0.5:
            raise OpeningError(
                "ENCLOSURE_VENT_OUT_OF_BOUNDS",
                f"ventilation slots on the {edge} wall do not fit the wall length.",
            )
        for index in range(count):
            position = low + pitch * (index + 0.5)
            half = width / 2.0
            if edge == "left":
                report_low = [outer_low[0], position - half, z_low]
                report_high = [inner_low[0], position + half, z_high]
                cut_low = [outer_low[0] - 1.0, position - half, z_low]
                cut_high = [inner_low[0] + 1.0, position + half, z_high]
            elif edge == "right":
                report_low = [inner_high[0], position - half, z_low]
                report_high = [outer_high[0], position + half, z_high]
                cut_low = [inner_high[0] - 1.0, position - half, z_low]
                cut_high = [outer_high[0] + 1.0, position + half, z_high]
            elif edge == "front":
                report_low = [position - half, outer_low[1], z_low]
                report_high = [position + half, inner_low[1], z_high]
                cut_low = [position - half, outer_low[1] - 1.0, z_low]
                cut_high = [position + half, inner_low[1] + 1.0, z_high]
            else:  # back
                report_low = [position - half, inner_high[1], z_low]
                report_high = [position + half, outer_high[1], z_high]
                cut_low = [position - half, inner_high[1] - 1.0, z_low]
                cut_high = [position + half, outer_high[1] + 1.0, z_high]
            for existing_box in report_boxes:
                if boxes_intersect(existing_box, (report_low, report_high)):
                    raise OpeningError(
                        "ENCLOSURE_VENT_OVERLAP",
                        f"ventilation slot {edge}-{index + 1} overlaps an opening or another slot.",
                    )
            entry = {
                "id": f"vent-{edge}-{index + 1}",
                "edge": edge,
                "positionMm": round(position, 3),
                "widthMm": round(width, 3),
                "heightMm": round(z_high - z_low, 3),
                "zMinMm": round(z_low, 3),
                "zMaxMm": round(z_high, 3),
                "min": [round(value, 3) for value in report_low],
                "max": [round(value, 3) for value in report_high],
            }
            vents.append(entry)
            report_boxes.append((report_low, report_high))
            cutters.append((cut_low, cut_high))
    return vents, cutters


def read_lid(request):
    """Read optional enclosure lid settings.

    Missing lid keeps the open-top shell unchanged. A lid adds a flat cover
    plate resting on the shell top; its thickness counts toward the envelope.
    """
    raw = request.get("lid")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("lid must be an object.")
    thickness = raw.get("thicknessMm", 2.0)
    if not is_number(thickness) or not 0.5 <= float(thickness) <= 10.0:
        raise ValueError("lid.thicknessMm must be between 0.5 and 10.")
    vents = raw.get("vents", False)
    if not isinstance(vents, bool):
        raise ValueError("lid.vents must be a boolean.")
    return {"thicknessMm": float(thickness), "vents": vents}


def plan_lid_vents(width, depth, center_x, center_y):
    """Compute deterministic top-lid ventilation slots for the lid plate."""
    slot_width = 2.0
    slot_length = 8.0
    pitch = 10.0
    cols = max(2, min(9, int((width - 10.0) // pitch)))
    rows = 2 if depth >= 20.0 else 1
    if rows == 2:
        y_offsets = [-depth / 6.0, depth / 6.0]
    else:
        y_offsets = [0.0]
    slots = []
    for row, y_offset in enumerate(y_offsets):
        for col in range(cols):
            x = center_x + (col - (cols - 1) / 2.0) * pitch
            y = center_y + y_offset
            if x - slot_width / 2.0 < center_x - width / 2.0 + 3.0:
                continue
            if x + slot_width / 2.0 > center_x + width / 2.0 - 3.0:
                continue
            slots.append(
                {
                    "id": f"lid-vent-{row + 1}-{col + 1}",
                    "centerMm": [round(x, 3), round(y, 3)],
                    "widthMm": slot_width,
                    "lengthMm": slot_length,
                }
            )
    return slots


def boxes_intersect(first, second):
    return all(
        first[0][axis] < second[1][axis] - 1e-6
        and second[0][axis] < first[1][axis] - 1e-6
        for axis in range(3)
    )


def plan_openings(
    connectors,
    board_low,
    board_high,
    outer_low,
    outer_high,
    inner_low,
    inner_high,
    margin,
):
    """Validate connectors and compute wall aperture boxes and cutters."""
    openings = []
    cutters = []
    report_boxes = []
    for connector in connectors:
        edge = connector["edge"]
        half_width = connector["widthMm"] / 2.0
        position = connector["positionMm"]
        opening_width = connector["widthMm"] + 2.0 * margin
        available_height = outer_high[2] - board_high[2]
        opening_height = min(connector["heightMm"] + margin, available_height)
        if opening_height <= 0.0:
            raise OpeningError(
                "ENCLOSURE_OPENING_OUT_OF_BOUNDS",
                f"connector {connector['id']} has no wall height for an opening.",
            )
        if edge in ("left", "right"):
            axis_low, axis_high = board_low[1], board_high[1]
            wall_low, wall_high = outer_low[1], outer_high[1]
        else:
            axis_low, axis_high = board_low[0], board_high[0]
            wall_low, wall_high = outer_low[0], outer_high[0]
        if (
            position - half_width < axis_low - 1e-6
            or position + half_width > axis_high + 1e-6
        ):
            raise OpeningError(
                "ENCLOSURE_CONNECTOR_OUTSIDE_BOARD",
                f"connector {connector['id']} extends outside the board outline "
                "along its edge.",
            )
        edge_min = position - opening_width / 2.0
        edge_max = position + opening_width / 2.0
        if edge_min < wall_low - 1e-6 or edge_max > wall_high + 1e-6:
            raise OpeningError(
                "ENCLOSURE_OPENING_OUT_OF_BOUNDS",
                f"opening for connector {connector['id']} exceeds the {edge} wall bounds.",
            )
        z_low = board_high[2]
        z_high = min(z_low + opening_height, outer_high[2])
        if edge == "left":
            report_low = [outer_low[0], edge_min, z_low]
            report_high = [inner_low[0], edge_max, z_high]
            cut_low = [outer_low[0] - 1.0, edge_min, z_low]
            cut_high = [inner_low[0] + 1.0, edge_max, z_high]
        elif edge == "right":
            report_low = [inner_high[0], edge_min, z_low]
            report_high = [outer_high[0], edge_max, z_high]
            cut_low = [inner_high[0] - 1.0, edge_min, z_low]
            cut_high = [outer_high[0] + 1.0, edge_max, z_high]
        elif edge == "front":
            report_low = [edge_min, outer_low[1], z_low]
            report_high = [edge_max, inner_low[1], z_high]
            cut_low = [edge_min, outer_low[1] - 1.0, z_low]
            cut_high = [edge_max, inner_low[1] + 1.0, z_high]
        else:  # back
            report_low = [edge_min, inner_high[1], z_low]
            report_high = [edge_max, outer_high[1], z_high]
            cut_low = [edge_min, inner_high[1] - 1.0, z_low]
            cut_high = [edge_max, outer_high[1] + 1.0, z_high]
        # Openings reaching the top of the open-top shell cut through the top
        # face; extend the cutter 1 mm above it so the boolean cut is clean.
        if z_high >= outer_high[2] - 1e-6:
            cut_high[2] = outer_high[2] + 1.0
        report_box = (report_low, report_high)
        for existing, existing_box in zip(openings, report_boxes):
            if boxes_intersect(existing_box, report_box):
                raise OpeningError(
                    "ENCLOSURE_OPENING_OVERLAP",
                    f"openings for connectors {existing['id']} and {connector['id']} "
                    "overlap.",
                )
        entry = {
            "id": connector["id"],
            "edge": edge,
            "positionMm": round(position, 3),
            "widthMm": round(opening_width, 3),
            "heightMm": round(z_high - z_low, 3),
            "zMinMm": round(z_low, 3),
            "zMaxMm": round(z_high, 3),
            "min": [round(value, 3) for value in report_low],
            "max": [round(value, 3) for value in report_high],
        }
        if "kind" in connector:
            entry["kind"] = connector["kind"]
        openings.append(entry)
        report_boxes.append(report_box)
        cutters.append((cut_low, cut_high))
    return openings, cutters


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
        connectors = read_connectors(request)
        ventilation = read_ventilation(request)
        lid = read_lid(request)
    except ValueError as exc:
        fail("INVALID_ENCLOSURE_INPUT", str(exc), details)
        return 2
    details.update(options)
    details["connectors"] = connectors
    details["ventilation"] = ventilation
    details["lidRequest"] = lid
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

    lid_thickness = lid["thicknessMm"] if lid is not None else 0.0
    total_height = height + lid_thickness
    top_limit = outer_high[2] + lid_thickness
    fits = all(
        outer_low[index] >= envelope_low[index] - 1e-6
        and (top_limit if index == 2 else outer_high[index]) <= envelope_high[index] + 1e-6
        for index in range(3)
    )
    details["outer"] = box_dict(outer_low, outer_high)
    details["outerSizeMm"] = [round(width, 3), round(depth, 3), round(height, 3)]
    details["totalHeightMm"] = round(total_height, 3)
    details["fitsEnvelope"] = fits
    if not fits:
        envelope_size = [envelope_high[i] - envelope_low[i] for i in range(3)]
        details["requiredSizeMm"] = [round(width, 3), round(depth, 3), round(total_height, 3)]
        details["envelopeSizeMm"] = [round(value, 3) for value in envelope_size]
        fail(
            "ENCLOSURE_ENVELOPE_TOO_SMALL",
            "enclosure needs at least "
            f"{width:.2f} x {depth:.2f} x {total_height:.2f} mm around the board"
            + (" with lid" if lid is not None else "")
            + f", but the envelope is {envelope_size[0]:.2f} x {envelope_size[1]:.2f} x "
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
        openings, cutters = plan_openings(
            connectors,
            board_low,
            board_high,
            outer_low,
            outer_high,
            inner_low,
            inner_high,
            options["openingMarginMm"],
        )
    except OpeningError as exc:
        details["openings"] = []
        details["openingCount"] = 0
        fail(exc.code, str(exc), details)
        return 0
    details["openings"] = openings
    details["openingCount"] = len(openings)

    try:
        vents, vent_cutters = plan_vents(
            ventilation,
            outer_low,
            outer_high,
            inner_low,
            inner_high,
            wall,
            [(entry["min"], entry["max"]) for entry in openings],
        )
    except OpeningError as exc:
        details["vents"] = []
        details["ventCount"] = 0
        fail(exc.code, str(exc), details)
        return 0
    details["vents"] = vents
    details["ventCount"] = len(vents)
    cutters.extend(vent_cutters)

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

        for cutter_low, cutter_high in cutters:
            cutter_size = [cutter_high[axis] - cutter_low[axis] for axis in range(3)]
            cutter = (
                cq.Workplane("XY")
                .box(cutter_size[0], cutter_size[1], cutter_size[2])
                .translate(
                    (
                        (cutter_low[0] + cutter_high[0]) / 2.0,
                        (cutter_low[1] + cutter_high[1]) / 2.0,
                        (cutter_low[2] + cutter_high[2]) / 2.0,
                    )
                )
            )
            shell = shell.cut(cutter)

        output_dir = os.path.dirname(output_path)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)
        cq.exporters.export(shell.val(), output_path)
        lid_path = None
        lid_solid = None
        if lid is not None:
            lid_path = os.path.splitext(output_path)[0] + "-lid.step"
            lid_center_z = outer_high[2] + lid_thickness / 2.0
            lid_solid = (
                cq.Workplane("XY")
                .box(width, depth, lid_thickness)
                .translate((center_x, center_y, lid_center_z))
            )
            lid_slots = []
            if lid["vents"]:
                lid_slots = plan_lid_vents(width, depth, center_x, center_y)
                for slot in lid_slots:
                    center = slot["centerMm"]
                    cutter = (
                        cq.Workplane("XY")
                        .box(slot["widthMm"], slot["lengthMm"], lid_thickness + 2.0)
                        .translate((center[0], center[1], lid_center_z))
                    )
                    lid_solid = lid_solid.cut(cutter)
            try:
                cq.exporters.export(lid_solid.val(), lid_path)
            except Exception as exc:  # noqa: BLE001
                fail("ENCLOSURE_LID_EXPORT_FAILED", f"enclosure lid export failed: {exc}", details)
                return 0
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
    if lid is not None and lid_path is not None:
        if not os.path.isfile(lid_path):
            fail("ENCLOSURE_LID_EXPORT_FAILED", "CadQuery did not produce the lid STEP file.", details)
            return 0
        lid_size = os.path.getsize(lid_path)
        if lid_size > MAX_STEP_BYTES:
            fail(
                "ENCLOSURE_LID_EXPORT_FAILED",
                f"lid STEP is too large ({lid_size} bytes, limit {MAX_STEP_BYTES}).",
                details,
            )
            return 0
        try:
            lid_volume = abs(float(lid_solid.val().Volume()))
        except Exception:  # noqa: BLE001
            lid_volume = None
        details["lid"] = {
            "path": lid_path,
            "thicknessMm": round(lid_thickness, 3),
            "outer": box_dict(
                [outer_low[0], outer_low[1], outer_high[2]],
                [outer_high[0], outer_high[1], outer_high[2] + lid_thickness],
            ),
            "fitsEnvelope": True,
            "bytes": lid_size,
            "volumeMm3": None if lid_volume is None else round(lid_volume, 3),
            "vents": bool(lid["vents"]),
            "ventCount": len(lid_slots) if lid["vents"] else 0,
            "ventSlots": (
                [
                    {
                        "id": slot["id"],
                        "centerMm": slot["centerMm"],
                        "widthMm": slot["widthMm"],
                        "lengthMm": slot["lengthMm"],
                    }
                    for slot in lid_slots
                ]
                if lid["vents"]
                else []
            ),
        }
        details["lidPath"] = lid_path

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
    if openings:
        evidence.append(
            {
                "kind": "openings",
                "detail": ", ".join(
                    f"{entry['id']} ({entry['edge']} {entry['widthMm']:.2f} x "
                    f"{entry['heightMm']:.2f} mm)"
                    for entry in openings
                ),
            }
        )
    if vents:
        edges = sorted({entry["edge"] for entry in vents})
        evidence.append(
            {
                "kind": "ventilation",
                "detail": (
                    f"{len(vents)} slot(s) on {', '.join(edges)} "
                    f"({vents[0]['widthMm']:.2f} x {vents[0]['heightMm']:.2f} mm)"
                ),
            }
        )
    if lid is not None and details.get("lid") is not None:
        evidence.append(
            {
                "kind": "lid",
                "detail": (
                    f"enclosure lid {width:.2f} x {depth:.2f} x {lid_thickness:.2f} mm, "
                    f"{details['lid']['bytes']} bytes"
                    + (
                        f", {details['lid']['ventCount']} vent(s)"
                        if details["lid"]["ventCount"] > 0
                        else ""
                    )
                ),
            }
        )
    emit(True, evidence, [], details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
