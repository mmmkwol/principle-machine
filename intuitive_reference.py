"""程序化生成生活化参照；LLM 只能复述本模块给出的数值。"""

from __future__ import annotations

from typing import Any

_FORCE_FIELDS = {"force", "friction_force", "normal_force", "net_force", "spring_force", "buoyancy", "centripetal_force"}
_HEIGHT_FIELDS = {"height", "max_height", "equivalent_height", "position_y"}
_VELOCITY_FIELDS = {"velocity", "final_velocity", "speed", "v_final"}
_ENERGY_FIELDS = {"energy", "kinetic_energy", "potential_energy", "elastic_potential_energy", "heat", "work", "KE_before", "KE_after"}


def _round(value: float) -> float:
    return round(value, 4)


def build_intuitive_references(all_results: dict[str, dict]) -> list[dict[str, Any]]:
    """从公式结构化结果生成确定性的辅助换算，不解析自然语言。"""
    references = []
    for formula, result in all_results.items():
        if not isinstance(result, dict):
            continue
        for field, value in result.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            magnitude = abs(float(value))
            if field in _FORCE_FIELDS or field.endswith("_force"):
                kgf = magnitude / 9.8
                item = {"formula": formula, "field": field, "kind": "force_equivalent", "newtons": value, "kilogram_force": _round(kgf)}
                if kgf >= 1000:
                    item["tonne_force"] = _round(kgf / 1000)
                references.append(item)
            elif field in _HEIGHT_FIELDS and magnitude > 0:
                references.append({"formula": formula, "field": field, "kind": "floor_equivalent", "metres": value, "floors_at_3m": _round(magnitude / 3)})
            elif field in _VELOCITY_FIELDS and magnitude > 0:
                references.append({"formula": formula, "field": field, "kind": "speed_conversion", "metres_per_second": value, "kilometres_per_hour": _round(magnitude * 3.6)})
            elif field in _ENERGY_FIELDS or field.endswith("_energy"):
                if magnitude >= 1000:
                    references.append({"formula": formula, "field": field, "kind": "energy_conversion", "joules": value, "kilojoules": _round(magnitude / 1000)})
    return references
