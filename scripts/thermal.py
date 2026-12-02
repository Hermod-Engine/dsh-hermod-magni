#!/usr/bin/env python3
"""1D steady-state thermal resistance check as a low-confidence soft constraint.

Not a coupled thermal FEA: a series resistance network through a layer stack.
Confidence is explicitly low so Heimdall can treat it as advisory only.
"""

import json
import sys

SCHEMA_VERSION = "magni.evidence.v1"
TOOL = "magni_thermal_check"
LIBRARY_VERSION = "hermod-magni-thermal@0.1.0"


def emit(passed, evidence, errors, details, confidence="low"):
    print(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "passed": passed,
                "tool": TOOL,
                "library_version": f"{LIBRARY_VERSION}+{confidence}",
                "evidence": evidence,
                "errors": errors,
                "details": details,
            },
            ensure_ascii=False,
        )
    )


def number(value, name, errors, minimum=0.0, allow_equal=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append({"code": "THERMAL_INVALID_INPUT", "message": f"{name} must be a number."})
        return None
    if allow_equal:
        if value < minimum:
            errors.append(
                {
                    "code": "THERMAL_INVALID_INPUT",
                    "message": f"{name} must be >= {minimum}.",
                }
            )
            return None
    elif value <= minimum:
        errors.append(
            {"code": "THERMAL_INVALID_INPUT", "message": f"{name} must be > {minimum}."}
        )
        return None
    return float(value)


def analyze(request):
    errors = []
    details = {
        "analysis": "1d-thermal-resistance",
        "constraint": "soft",
        "confidence": "low",
        "assumptions": [
            "Steady state, one-dimensional heat flow, no spreading resistance.",
            "Interface contact resistance is ignored unless modeled as a layer.",
        ],
    }

    if not isinstance(request, dict):
        errors.append(
            {"code": "THERMAL_INVALID_INPUT", "message": "request must be a JSON object."}
        )
        return errors, details

    heat = number(request.get("heatW"), "heatW", errors)
    area = number(request.get("areaMm2"), "areaMm2", errors)
    ambient = request.get("ambientC", 25.0)
    if isinstance(ambient, bool) or not isinstance(ambient, (int, float)):
        errors.append(
            {"code": "THERMAL_INVALID_INPUT", "message": "ambientC must be a number."}
        )
    limit = request.get("maxTemperatureC")
    if limit is not None:
        limit = number(limit, "maxTemperatureC", errors, allow_equal=True)

    layers = request.get("layers")
    if not isinstance(layers, list) or not layers:
        errors.append(
            {
                "code": "THERMAL_INVALID_INPUT",
                "message": "layers must be a non-empty array.",
            }
        )
        layers = []

    parsed_layers = []
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict):
            errors.append(
                {
                    "code": "THERMAL_INVALID_INPUT",
                    "message": f"layers[{index}] must be an object.",
                }
            )
            continue
        name = str(layer.get("name", f"layer[{index}]"))
        thickness = number(layer.get("thicknessMm"), f"{name}.thicknessMm", errors)
        conductivity = number(
            layer.get("conductivityWmK"), f"{name}.conductivityWmK", errors
        )
        if thickness is not None and conductivity is not None:
            parsed_layers.append((name, thickness, conductivity))

    if errors:
        return errors, details

    area_m2 = area / 1_000_000.0
    resistances = []
    total_resistance = 0.0
    for name, thickness_mm, conductivity in parsed_layers:
        resistance = (thickness_mm / 1000.0) / (conductivity * area_m2)
        resistances.append(
            {
                "name": name,
                "thicknessMm": thickness_mm,
                "conductivityWmK": conductivity,
                "resistanceKW": round(resistance, 6),
            }
        )
        total_resistance += resistance

    delta_t = heat * total_resistance
    temperature = float(ambient) + delta_t
    details.update(
        {
            "heatW": heat,
            "areaMm2": area,
            "ambientC": float(ambient),
            "layers": resistances,
            "totalResistanceKW": round(total_resistance, 6),
            "temperatureRiseC": round(delta_t, 3),
            "temperatureC": round(temperature, 3),
        }
    )
    if limit is not None:
        details["maxTemperatureC"] = limit
        if temperature > limit:
            errors.append(
                {
                    "code": "THERMAL_LIMIT_EXCEEDED",
                    "message": (
                        f"Estimated temperature {temperature:.1f} C exceeds the "
                        f"{limit:.1f} C limit (delta {delta_t:.1f} C)."
                    ),
                }
            )

    return errors, details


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

    errors, details = analyze(request)
    evidence = [
        {
            "kind": "ruleset",
            "detail": "1D steady-state series thermal resistance network.",
        },
        {
            "kind": "confidence",
            "detail": "low; advisory soft constraint, no spreading or contact resistance.",
        },
        {
            "kind": "verdict",
            "detail": (
                f"temperature {details.get('temperatureC', 'n/a')} C, "
                f"rise {details.get('temperatureRiseC', 'n/a')} C, "
                f"{len(errors)} violation(s)."
            ),
        },
    ]
    emit(not errors, evidence, errors, details)
    return 0


if __name__ == "__main__":
    sys.exit(main())
