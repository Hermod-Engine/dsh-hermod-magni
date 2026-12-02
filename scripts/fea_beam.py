#!/usr/bin/env python3
"""Linear-static Euler-Bernoulli beam FEM as a soft mechanical constraint.

Pure Python (no third-party solver): 2 DOF per node (deflection, rotation),
consistent nodal loads, Gaussian elimination. Results are advisory evidence
with medium confidence, never a hard gate.
"""

import json
import math
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_fea_check"
LIBRARY_VERSION = "hermod-magni-fea-beam@0.1.0"
GPA_TO_MPA = 1000.0
DEFAULT_MATERIAL = {
    "name": "Al6061-T6",
    "youngsModulusGPa": 69.0,
    "yieldStrengthMPa": 276.0,
}
BOUNDARIES = ("cantilever", "simply-supported")
LOAD_KINDS = ("point", "distributed")


def emit(passed, evidence, errors, details, library_version=LIBRARY_VERSION):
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


def number(value, name, errors, minimum=0.0, allow_equal=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append({"code": "FEA_INVALID_INPUT", "message": f"{name} must be a number."})
        return None
    if allow_equal:
        if value < minimum:
            errors.append(
                {"code": "FEA_INVALID_INPUT", "message": f"{name} must be >= {minimum}."}
            )
            return None
    elif value <= minimum:
        errors.append(
            {"code": "FEA_INVALID_INPUT", "message": f"{name} must be > {minimum}."}
        )
        return None
    return float(value)


def solve(matrix, vector):
    size = len(vector)
    a = [row[:] + [vector[index]] for index, row in enumerate(matrix)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(a[row][column]))
        if abs(a[pivot][column]) < 1e-15:
            raise ValueError("singular stiffness matrix")
        a[column], a[pivot] = a[pivot], a[column]
        divisor = a[column][column]
        for index in range(column, size + 1):
            a[column][index] /= divisor
        for row in range(size):
            if row == column:
                continue
            factor = a[row][column]
            if factor == 0.0:
                continue
            for index in range(column, size + 1):
                a[row][index] -= factor * a[column][index]
    return [a[row][size] for row in range(size)]


def element_stiffness(ei, length):
    factor = ei / (length ** 3)
    return [
        [12 * factor, 6 * length * factor, -12 * factor, 6 * length * factor],
        [6 * length * factor, 4 * length * length * factor, -6 * length * factor, 2 * length * length * factor],
        [-12 * factor, -6 * length * factor, 12 * factor, -6 * length * factor],
        [6 * length * factor, 2 * length * length * factor, -6 * length * factor, 4 * length * length * factor],
    ]


def analyze(request):
    errors = []
    details = {
        "analysis": "linear-static-beam",
        "constraint": "soft",
        "confidence": "medium",
        "assumptions": [
            "Euler-Bernoulli beam, small deflection, linear elastic material.",
            "Cantilever point load acts at the free end; simply supported point load at midspan.",
            "Distributed load is uniform over the full span.",
        ],
    }

    if not isinstance(request, dict):
        errors.append({"code": "FEA_INVALID_INPUT", "message": "request must be a JSON object."})
        return errors, details, "low"

    length = number(request.get("lengthMm"), "lengthMm", errors)
    width = number(request.get("widthMm"), "widthMm", errors)
    thickness = number(request.get("thicknessMm"), "thicknessMm", errors)
    boundary = request.get("boundary", "cantilever")
    if boundary not in BOUNDARIES:
        errors.append(
            {
                "code": "FEA_INVALID_INPUT",
                "message": f"boundary must be one of {', '.join(BOUNDARIES)}.",
            }
        )
    load = request.get("load")
    if not isinstance(load, dict):
        errors.append({"code": "FEA_INVALID_INPUT", "message": "load must be an object."})
        load = {}
    load_kind = load.get("kind", "point")
    if load_kind not in LOAD_KINDS:
        errors.append(
            {
                "code": "FEA_INVALID_INPUT",
                "message": f"load.kind must be one of {', '.join(LOAD_KINDS)}.",
            }
        )
    load_newtons = number(load.get("newtons"), "load.newtons", errors)
    elements = request.get("elements", 20)
    if isinstance(elements, bool) or not isinstance(elements, int) or elements < 2 or elements > 200:
        errors.append(
            {"code": "FEA_INVALID_INPUT", "message": "elements must be an integer in [2, 200]."}
        )
    safety_required = request.get("safetyFactorRequired", 2.0)
    if (
        isinstance(safety_required, bool)
        or not isinstance(safety_required, (int, float))
        or safety_required <= 0
    ):
        errors.append(
            {"code": "FEA_INVALID_INPUT", "message": "safetyFactorRequired must be > 0."}
        )
    deflection_limit = request.get("deflectionLimitMm")
    if deflection_limit is not None:
        deflection_limit = number(deflection_limit, "deflectionLimitMm", errors)

    material = request.get("material", DEFAULT_MATERIAL)
    if not isinstance(material, dict):
        errors.append({"code": "FEA_INVALID_INPUT", "message": "material must be an object."})
        material = DEFAULT_MATERIAL
    youngs_gpa = number(
        material.get("youngsModulusGPa", DEFAULT_MATERIAL["youngsModulusGPa"]),
        "material.youngsModulusGPa",
        errors,
    )
    yield_mpa = number(
        material.get("yieldStrengthMPa", DEFAULT_MATERIAL["yieldStrengthMPa"]),
        "material.yieldStrengthMPa",
        errors,
    )

    details["material"] = material.get("name", "custom")
    if errors:
        return errors, details, "low"

    e_mpa = youngs_gpa * GPA_TO_MPA
    inertia = width * thickness ** 3 / 12.0
    section_modulus = inertia / (thickness / 2.0)
    node_count = elements + 1
    dof = node_count * 2

    stiffness = [[0.0] * dof for _ in range(dof)]
    length_element = length / elements
    ke = element_stiffness(e_mpa * inertia, length_element)
    for element in range(elements):
        offset = element * 2
        for row in range(4):
            for column in range(4):
                stiffness[offset + row][offset + column] += ke[row][column]

    force = [0.0] * dof
    if load_kind == "point":
        node = elements if boundary == "cantilever" else elements // 2
        force[node * 2] -= load_newtons
        details["loadNode"] = node
    else:
        w = load_newtons / length  # N/mm
        for element in range(elements):
            offset = element * 2
            force[offset] -= w * length_element / 2.0
            force[offset + 1] -= w * length_element * length_element / 12.0
            force[offset + 2] -= w * length_element / 2.0
            force[offset + 3] += w * length_element * length_element / 12.0

    fixed = [0, 1] if boundary == "cantilever" else [0, (node_count - 1) * 2]
    free = [index for index in range(dof) if index not in fixed]
    reduced = [[stiffness[row][column] for column in free] for row in free]
    reduced_force = [force[index] for index in free]

    try:
        solution = solve(reduced, reduced_force)
    except Exception as exc:  # noqa: BLE001 - singular systems are evidence
        errors.append({"code": "FEA_SOLVE_FAILED", "message": str(exc)})
        return errors, details, "low"

    displacement = [0.0] * dof
    for index, value in zip(free, solution):
        displacement[index] = value

    max_deflection = max(abs(displacement[node * 2]) for node in range(node_count))
    max_moment = 0.0
    for element in range(elements):
        ue = displacement[element * 2 : element * 2 + 4]
        moments = [sum(ke[row][column] * ue[column] for column in range(4)) for row in (1, 3)]
        max_moment = max(max_moment, abs(moments[0]), abs(moments[1]))

    max_stress = max_moment / section_modulus if section_modulus > 0 else 0.0
    safety_factor = yield_mpa / max_stress if max_stress > 0 else float("inf")

    details.update(
        {
            "boundary": boundary,
            "load": {"kind": load_kind, "newtons": load_newtons},
            "elements": elements,
            "inertiaMm4": round(inertia, 6),
            "maxDeflectionMm": round(max_deflection, 6),
            "maxBendingStressMPa": round(max_stress, 6),
            "safetyFactor": None if math.isinf(safety_factor) else round(safety_factor, 3),
            "safetyFactorRequired": float(safety_required),
            "yieldStrengthMPa": yield_mpa,
        }
    )

    if safety_factor < safety_required:
        errors.append(
            {
                "code": "STRESS_LIMIT_EXCEEDED",
                "message": (
                    f"Safety factor {safety_factor:.2f} is below the required "
                    f"{safety_required:.2f} (max stress {max_stress:.2f} MPa)."
                ),
            }
        )
    if deflection_limit is not None:
        details["deflectionLimitMm"] = deflection_limit
        if max_deflection > deflection_limit:
            errors.append(
                {
                    "code": "DEFLECTION_LIMIT_EXCEEDED",
                    "message": (
                        f"Max deflection {max_deflection:.3f} mm exceeds the "
                        f"{deflection_limit:.3f} mm limit."
                    ),
                }
            )

    return errors, details, "medium"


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

    errors, details, confidence = analyze(request)
    evidence = [
        {
            "kind": "ruleset",
            "detail": "Euler-Bernoulli beam FEM with consistent nodal loads and linear-elastic stress recovery.",
        },
        {
            "kind": "confidence",
            "detail": f"{confidence}; linear static soft constraint, not a certified simulation.",
        },
        {
            "kind": "verdict",
            "detail": (
                f"max deflection {details.get('maxDeflectionMm', 'n/a')} mm, "
                f"max stress {details.get('maxBendingStressMPa', 'n/a')} MPa, "
                f"{len(errors)} violation(s)."
            ),
        },
    ]
    library_version = f"{LIBRARY_VERSION}+{confidence}"
    emit(not errors, evidence, errors, details, library_version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
