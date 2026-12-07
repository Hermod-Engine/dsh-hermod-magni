#!/usr/bin/env python3
"""Deterministic tolerance stack-up (worst case + RSS) for mechanical chains.

No CAD kernel is required: the calculation is closed-form arithmetic, so the
check runs everywhere the executor runs. Worst-case bounds are the acceptance
criterion; the root-sum-square (RSS) interval is reported as advisory evidence.

Input (stdin JSON):
{
  "dimensions": [
    {"id": "pcb", "label": "PCB", "nominal": 1.6, "tolPlus": 0.1, "tolMinus": 0.1}
  ],
  "requirement": {"min": 20.0, "max": 22.0}
}

All lengths are millimetres. tolPlus/tolMinus default to 0.
"""

import json
import math
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_tolerance_check"
LIBRARY_VERSION = "hermod-magni-tolerance@0.1.0"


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


def number(value):
    """Return a finite float or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def normalize_dimensions(raw):
    if not isinstance(raw, list) or not raw:
        return None, "dimensions must be a non-empty array"
    dimensions = []
    seen = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            return None, f"dimensions[{index}] must be an object"
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            return None, f"dimensions[{index}].id must be a non-empty string"
        if identifier in seen:
            return None, f"dimensions[{index}].id {identifier} is duplicated"
        seen.add(identifier)
        nominal = number(entry.get("nominal"))
        if nominal is None:
            return None, f"dimensions[{index}].nominal must be a finite number"
        if nominal < 0:
            return None, f"dimensions[{index}].nominal must not be negative"
        tol_plus = number(entry.get("tolPlus", 0))
        tol_minus = number(entry.get("tolMinus", 0))
        if tol_plus is None or tol_plus < 0:
            return None, f"dimensions[{index}].tolPlus must be a non-negative number"
        if tol_minus is None or tol_minus < 0:
            return None, f"dimensions[{index}].tolMinus must be a non-negative number"
        dimensions.append(
            {
                "id": identifier,
                "label": entry.get("label") if isinstance(entry.get("label"), str) else identifier,
                "nominal": nominal,
                "tolPlus": tol_plus,
                "tolMinus": tol_minus,
            }
        )
    return dimensions, None


def normalize_requirement(raw):
    if raw is None:
        return None, "requirement must define min and/or max"
    if not isinstance(raw, dict):
        return None, "requirement must be an object"
    minimum = None if raw.get("min") is None else number(raw.get("min"))
    maximum = None if raw.get("max") is None else number(raw.get("max"))
    if raw.get("min") is not None and minimum is None:
        return None, "requirement.min must be a finite number"
    if raw.get("max") is not None and maximum is None:
        return None, "requirement.max must be a finite number"
    if minimum is None and maximum is None:
        return None, "requirement must define min and/or max"
    if minimum is not None and maximum is not None and minimum > maximum:
        return None, "requirement.min must not exceed requirement.max"
    return {"min": minimum, "max": maximum}, None


def main() -> int:
    raw = sys.stdin.read().strip() or "{}"
    try:
        request = json.loads(raw)
    except json.JSONDecodeError as exc:
        emit(
            False,
            [{"kind": "input", "detail": "stdin was not valid JSON."}],
            [{"code": "INVALID_TOLERANCE", "message": str(exc)}],
            {},
        )
        return 2

    if not isinstance(request, dict):
        emit(
            False,
            [{"kind": "input", "detail": "request must be a JSON object."}],
            [{"code": "INVALID_TOLERANCE", "message": "request must be a JSON object."}],
            {},
        )
        return 2

    dimensions, error = normalize_dimensions(request.get("dimensions"))
    if error is not None:
        emit(
            False,
            [{"kind": "input", "detail": error}],
            [{"code": "INVALID_TOLERANCE", "message": error}],
            {},
        )
        return 0

    requirement, error = normalize_requirement(request.get("requirement"))
    if error is not None:
        emit(
            False,
            [{"kind": "input", "detail": error}],
            [{"code": "INVALID_TOLERANCE", "message": error}],
            {},
        )
        return 0

    nominal = sum(entry["nominal"] for entry in dimensions)
    worst_min = sum(entry["nominal"] - entry["tolMinus"] for entry in dimensions)
    worst_max = sum(entry["nominal"] + entry["tolPlus"] for entry in dimensions)
    rss_plus = math.sqrt(sum(entry["tolPlus"] ** 2 for entry in dimensions))
    rss_minus = math.sqrt(sum(entry["tolMinus"] ** 2 for entry in dimensions))
    rss_min = nominal - rss_minus
    rss_max = nominal + rss_plus

    errors = []
    margin = {}
    if requirement["min"] is not None:
        margin["min"] = round(worst_min - requirement["min"], 6)
    if requirement["max"] is not None:
        margin["max"] = round(requirement["max"] - worst_max, 6)
    below = requirement["min"] is not None and worst_min < requirement["min"] - 1e-9
    above = requirement["max"] is not None and worst_max > requirement["max"] + 1e-9
    if below or above:
        low = "-inf" if requirement["min"] is None else f"{requirement['min']:g}"
        high = "+inf" if requirement["max"] is None else f"{requirement['max']:g}"
        errors.append(
            {
                "code": "TOLERANCE_STACK_EXCEEDS_REQUIREMENT",
                "message": (
                    f"Worst-case stack [{worst_min:.6g}, {worst_max:.6g}] mm is outside "
                    f"requirement [{low}, {high}] mm."
                ),
            }
        )

    total_tolerance = sum(
        entry["tolPlus"] + entry["tolMinus"] for entry in dimensions
    )
    contributions = [
        {
            "id": entry["id"],
            "label": entry["label"],
            "nominal": entry["nominal"],
            "tolPlus": entry["tolPlus"],
            "tolMinus": entry["tolMinus"],
            "share": round(
                (entry["tolPlus"] + entry["tolMinus"]) / total_tolerance, 6
            )
            if total_tolerance > 0
            else 0.0,
        }
        for entry in dimensions
    ]

    details = {
        "method": "worst-case",
        "confidence": "high",
        "dimensionCount": len(dimensions),
        "dimensions": contributions,
        "nominal": round(nominal, 6),
        "worstCase": {"min": round(worst_min, 6), "max": round(worst_max, 6)},
        "rss": {"min": round(rss_min, 6), "max": round(rss_max, 6)},
        "requirement": requirement,
        "margin": margin,
        "unit": "mm",
    }

    passed = not errors
    evidence = [
        {
            "kind": "ruleset",
            "detail": "Worst-case linear stack-up; RSS interval reported as advisory.",
        },
        {
            "kind": "count",
            "detail": f"Stacked {len(dimensions)} dimension(s); {len(errors)} violation(s).",
        },
        {
            "kind": "interval",
            "detail": (
                f"Worst case [{worst_min:.6g}, {worst_max:.6g}] mm; "
                f"RSS [{rss_min:.6g}, {rss_max:.6g}] mm; "
                f"requirement [{requirement['min']}, {requirement['max']}] mm."
            ),
        },
        {
            "kind": "confidence",
            "detail": "high: closed-form arithmetic, no simulation.",
        },
    ]
    emit(passed, evidence, errors, details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
