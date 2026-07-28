"""原理机正式中间表示（IR）v1。

LLM 输出或旧版 JSON 必须先迁移为本模块定义的规范 IR，再由适配器转换为
公式引擎的执行数据。验证和迁移均为确定性程序，不调用 LLM。
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from formula_engine import FORMULAS

IR_VERSION = "yuanli.ir/v1"
IR_DOCUMENT_VERSION = "yuanli.ir-document/v1"
SUPPORTED_INTENTS = {"solve", "hypothetical", "event", "setup", "query", "simulate"}
SUPPORTED_SOURCES = {
    "explicit", "converted", "estimated", "missing", "state_machine",
    "calc_log", "auto_fill", "user_corrected", "program", "unknown",
}
OBJECT_TYPES = {
    "generic", "rigid_body", "person", "surface", "spring", "celestial_body",
    "fluid", "gas", "circuit", "thermal_body", "system", "container",
}
RELATION_TYPES = {
    "on", "inside", "contains", "connected_to", "attached_to", "touching",
    "supported_by", "part_of", "near", "above", "below",
}

UNIT_DIMENSIONS = {
    "": "dimensionless", "kg": "mass", "m": "length", "s": "time",
    "m/s": "velocity", "m/s²": "acceleration", "N": "force",
    "J": "energy", "W": "power", "Pa": "pressure", "m²": "area",
    "m³": "volume", "kg/m³": "density", "kg·m/s": "momentum",
    "N/m": "spring_constant", "A": "electric_current", "C": "charge",
    "F": "capacitance", "V": "voltage", "Ω": "resistance",
    "Hz": "frequency", "rad": "angle", "rad/s": "angular_velocity",
    "度": "angle", "K": "temperature", "°C": "temperature",
    "J/(kg·°C)": "specific_heat", "mol": "amount_of_substance",
}

PROPERTY_UNITS = {
    "mass": "kg", "object_mass": "kg", "position": "m", "position_x": "m",
    "position_y": "m", "position_z": "m", "height": "m", "length": "m", "distance": "m",
    "radius": "m", "velocity": "m/s", "speed": "m/s", "vx": "m/s",
    "vy": "m/s", "vz": "m/s", "acceleration": "m/s²", "ax": "m/s²",
    "ay": "m/s²", "az": "m/s²", "gravity": "m/s²",
    "force": "N", "friction_force": "N", "spring_constant": "N/m",
    "compression": "m", "friction_coeff": "", "temperature": "K",
    "pressure": "Pa", "volume": "m³", "density": "kg/m³",
    "voltage": "V", "current": "A", "resistance": "Ω",
}

_OBJECT_TYPE_HINTS = {
    "ball": "rigid_body", "car": "rigid_body", "box": "rigid_body",
    "cart": "rigid_body", "person": "person", "human": "person",
    "ground": "surface", "wall": "surface", "slope": "surface",
    "table": "surface", "spring": "spring", "pendulum": "system",
    "earth": "celestial_body",
    "moon": "celestial_body", "fluid": "fluid", "water": "fluid",
    "gas": "gas", "circuit": "circuit", "system": "system",
    "container": "container",
}

_SCENE_VECTOR_COMPONENTS = {
    "position": {
        "x": "position_x", "y": "position_y", "z": "position_z",
        "position_x": "position_x", "position_y": "position_y",
        "position_z": "position_z",
    },
    "velocity": {
        "x": "vx", "y": "vy", "z": "vz",
        "vx": "vx", "vy": "vy", "vz": "vz",
    },
    "acceleration": {
        "x": "ax", "y": "ay", "z": "az",
        "ax": "ax", "ay": "ay", "az": "az",
    },
}

_SCENE_PARAM_ALIASES = {
    "position_y": ("height", "height1", "height2"),
    "vx": ("initial_velocity", "velocity", "velocity1", "velocity1_before"),
    "vy": ("vertical_velocity",),
    "mass": ("mass", "object_mass"),
}


def _same_scene_value(left: Any, right: Any) -> bool:
    if (
        isinstance(left, (int, float)) and not isinstance(left, bool)
        and isinstance(right, (int, float)) and not isinstance(right, bool)
    ):
        return abs(float(left) - float(right)) <= 1e-9 * max(
            abs(float(left)), abs(float(right)), 1.0,
        )
    return left == right


def _scene_property_source(raw: dict, object_id: str, original_name: str,
                           property_name: str, value: Any,
                           expansion_source: dict) -> dict:
    """Resolve scene provenance without treating every LLM field as a user fact."""
    formula_items = _formula_items(raw)
    matching_items = [
        item for item in formula_items
        if item.get("object_name", raw.get("object_name", "default")) == object_id
    ]

    # 程序定义的执行坐标约定优先于 LLM 对场景字段的来源标注。
    if any(item.get("formula") == "projectile_horizontal"
           for item in matching_items):
        if property_name == "position_x" and _same_scene_value(value, 0):
            return {
                "source": "program", "confidence": 1.0,
                "note": "平抛执行坐标系将抛出点定义为 x=0",
            }
        if property_name == "vy" and _same_scene_value(value, 0):
            return {
                "source": "program", "confidence": 1.0,
                "note": "由平抛水平方向约束确定初始竖直速度为0",
            }

    formula_names = {item.get("formula") for item in formula_items}
    if (
        object_id == "ground" and property_name == "position_y"
        and _same_scene_value(value, 0)
        and formula_names & {"free_fall", "projectile_horizontal", "projectile_angled"}
    ):
        return {
            "source": "program", "confidence": 1.0,
            "note": "落地类公式的参考地面定义为 y=0",
        }

    declared = raw.get("scene_object_sources", {})
    if isinstance(declared, dict):
        object_sources = declared.get(object_id, {})
        if isinstance(object_sources, dict):
            source_info = object_sources.get(
                property_name, object_sources.get(original_name),
            )
            if isinstance(source_info, dict):
                return deepcopy(source_info)

    for item in formula_items:
        step_object = item.get("object_name", raw.get("object_name", "default"))
        if step_object != object_id:
            continue
        params = item.get("params", {}) if isinstance(item.get("params"), dict) else {}
        sources = item.get(
            "param_sources", raw.get("param_sources", {}),
        )
        candidate_params = (property_name,) + _SCENE_PARAM_ALIASES.get(
            property_name, (),
        )
        for param_name in candidate_params:
            if (
                param_name in params
                and _same_scene_value(value, params[param_name])
                and isinstance(sources, dict)
                and isinstance(sources.get(param_name), dict)
            ):
                matched = deepcopy(sources[param_name])
                matched["note"] = (
                    f"场景属性与参数 {param_name} 同源；"
                    + matched.get("note", "")
                ).rstrip("；")
                return matched

    if expansion_source.get("source") == "converted":
        return deepcopy(expansion_source)
    return {
        "source": "unknown", "confidence": 0.0,
        "note": "LLM场景结构化属性，未与参数来源或程序约定绑定",
    }


def expand_scene_property(name: str, value: Any) -> list[tuple[str, Any, dict]]:
    """Expand supported numeric vectors into scalar, unit-bearing world properties."""
    mapping = _SCENE_VECTOR_COMPONENTS.get(name)
    if not isinstance(value, dict) or mapping is None:
        return [(
            name, value,
            {"source": "explicit", "confidence": 1.0, "note": "场景对象属性"},
        )]
    if not value or any(
        key not in mapping
        or not isinstance(component, (int, float))
        or isinstance(component, bool)
        for key, component in value.items()
    ):
        return [(
            name, value,
            {"source": "explicit", "confidence": 1.0, "note": "场景对象属性"},
        )]
    return [
        (
            mapping[key], component,
            {
                "source": "converted",
                "confidence": 1.0,
                "note": f"由场景向量 {name}.{key} 确定性展开",
            },
        )
        for key, component in value.items()
    ]


def dimension_for_unit(unit: str) -> str | None:
    return UNIT_DIMENSIONS.get(unit)


def dimension_for_value(value: Any, unit: str) -> str | None:
    """Return the binding dimension implied by both its value kind and unit."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return dimension_for_unit(unit)
    if value is None:
        return dimension_for_unit(unit)
    return "label" if isinstance(value, dict) else "enum"


def unit_for_property(name: str) -> str:
    """优先使用世界属性表；否则从全部公式中选择唯一一致的参数单位。"""
    if name in PROPERTY_UNITS:
        return PROPERTY_UNITS[name]
    candidates = {
        spec[1]
        for formula in FORMULAS.values()
        for param_name, spec in formula["param_specs"].items()
        if param_name == name
    }
    return next(iter(candidates)) if len(candidates) == 1 else ""


def infer_object_type(object_id: str) -> str:
    lowered = object_id.lower()
    # 复合对象名中的 system 表示聚合系统，优先级必须高于 ball/car 等子串。
    if "system" in lowered:
        return "system"
    for hint, object_type in _OBJECT_TYPE_HINTS.items():
        if hint in lowered:
            return object_type
    return "generic"


def make_provenance(source_info: dict | None, *, note: str = "") -> dict:
    source_info = source_info if isinstance(source_info, dict) else {}
    source = source_info.get("source", "unknown")
    if source not in SUPPORTED_SOURCES:
        source = "unknown"
    default_confidence = (
        1.0 if source in {
            "explicit", "converted", "state_machine", "calc_log",
            "auto_fill", "user_corrected", "program",
        }
        else 0.5 if source == "estimated" else 0.0
    )
    # LLM JSON commonly represents an unknown confidence as an explicit null.
    # dict.get(key, default) does not use the default when the key exists, so
    # normalize null before numeric conversion.  Other malformed values still
    # fail explicitly instead of being silently accepted.
    confidence = source_info.get("confidence")
    if confidence is None:
        confidence = default_confidence
    default_actor = (
        "user" if source in {"explicit", "user_corrected"}
        else "program" if source in {"converted", "state_machine", "calc_log", "auto_fill", "program"}
        else "llm"
    )
    provenance = {
        "source": source,
        "actor": source_info.get("actor", default_actor),
        "note": source_info.get("note", note),
        # 未提供观察时刻时使用稳定哨兵，不能在迁移中注入“当前时间”，否则同一 IR 不可重放。
        "observed_at": source_info.get("observed_at", "unspecified"),
        "confidence": float(confidence),
    }
    return provenance


def make_binding(value: Any, unit: str, provenance: dict, *, object_id: str | None = None,
                 property_path: str | None = None) -> dict:
    binding = {"value": deepcopy(value), "provenance": make_provenance(provenance)}
    if (isinstance(value, (int, float)) and not isinstance(value, bool)) or value is None:
        binding["unit"] = unit
    else:
        binding["unit"] = ""
    binding["dimension"] = dimension_for_value(value, binding["unit"])
    if object_id is not None:
        binding["object_id"] = object_id
    if property_path is not None:
        binding["property_path"] = property_path
    return binding


def _formula_items(raw: dict) -> list[dict]:
    if isinstance(raw.get("formulas"), list) and raw["formulas"]:
        return [item for item in raw["formulas"] if isinstance(item, dict)]
    if raw.get("formula"):
        return [{
            "formula": raw.get("formula"), "params": raw.get("params", {}),
            "param_sources": raw.get("param_sources", {}),
            "object_name": raw.get("object_name", "default"),
        }]
    return []


def _strip_null_world_properties(canonical: dict) -> None:
    """Unknown scene attributes are omissions, not user-asserted facts."""
    removed_paths = set()
    objects = canonical.get("world", {}).get("objects", {})
    if isinstance(objects, dict):
        for object_id, obj in objects.items():
            properties = obj.get("properties", {}) if isinstance(obj, dict) else {}
            if not isinstance(properties, dict):
                continue
            for name, binding in list(properties.items()):
                value = binding.get("value") if isinstance(binding, dict) else None
                if value is None:
                    properties.pop(name, None)
                    removed_paths.add(f"world.objects.{object_id}.properties.{name}")
    knowledge = canonical.get("knowledge", {})
    if isinstance(knowledge, dict):
        for bucket in ("facts", "estimates"):
            claims = knowledge.get(bucket)
            if isinstance(claims, list):
                knowledge[bucket] = [
                    claim for claim in claims
                    if not (
                        isinstance(claim, dict)
                        and (
                            claim.get("path") in removed_paths
                            or (
                                str(claim.get("path", "")).startswith("world.objects.")
                                and claim.get("value") is None
                            )
                        )
                    )
                ]


def _strip_null_simulation_options(canonical: dict) -> None:
    simulation = canonical.get("simulation")
    if isinstance(simulation, dict):
        for name in list(simulation):
            if simulation[name] is None:
                simulation.pop(name)


def migrate_ir(raw: dict) -> dict:
    """把旧翻译 JSON 或已有 v1 IR 确定性迁移为 v1。"""
    if not isinstance(raw, dict):
        raise TypeError("IR 必须是 JSON object")
    if raw.get("ir_version") == IR_VERSION and "program" in raw:
        canonical = deepcopy(raw)
        # 同版本契约补全：兼容 T2 初版，同时让所有数值具有完整来源和对象属性路径。
        for step in canonical.get("program", []):
            if not isinstance(step, dict):
                continue
            object_id = step.get("object_id", "default")
            for name, binding in step.get("bindings", {}).items():
                if isinstance(binding, dict):
                    binding["provenance"] = make_provenance(binding.get("provenance"))
                    binding.setdefault("object_id", object_id)
                    binding.setdefault("property_path", f"world.objects.{object_id}.properties.{name}")
        for object_id, obj in canonical.get("world", {}).get("objects", {}).items():
            for binding in obj.get("properties", {}).values() if isinstance(obj, dict) else ():
                if isinstance(binding, dict):
                    binding["provenance"] = make_provenance(binding.get("provenance"))
        for bucket in ("facts", "estimates"):
            for claim in canonical.get("knowledge", {}).get(bucket, []):
                if isinstance(claim, dict):
                    claim["provenance"] = make_provenance(claim.get("provenance"))
        _strip_null_world_properties(canonical)
        _strip_null_simulation_options(canonical)
        return canonical
    version = raw.get("ir_version", "yuanli.ir/v0")
    if version not in (None, "yuanli.ir/v0"):
        raise ValueError(f"不支持的 IR 版本: {version}")

    program = []
    facts, estimates = [], []
    top_sources = raw.get("param_sources", {})
    for index, item in enumerate(_formula_items(raw)):
        formula_name = item.get("formula")
        specs = FORMULAS.get(formula_name, {}).get("param_specs", {})
        params = item.get("params", {}) if isinstance(item.get("params", {}), dict) else {}
        sources = item.get("param_sources", top_sources)
        bindings = {}
        for name, value in params.items():
            unit = specs.get(name, ("", "", None))[1]
            provenance = make_provenance(sources.get(name, {}))
            object_id = item.get("object_name", raw.get("object_name", "default"))
            bindings[name] = make_binding(
                value, unit, provenance, object_id=object_id,
                property_path=f"world.objects.{object_id}.properties.{name}",
            )
            claim = {
                "kind": "parameter", "path": f"program[{index}].bindings.{name}",
                "value": deepcopy(value), "provenance": deepcopy(provenance),
            }
            if provenance["source"] == "estimated":
                estimates.append(claim)
            elif provenance["source"] != "missing":
                facts.append(claim)
        program.append({
            "step_id": f"step_{index + 1}", "formula": formula_name,
            "object_id": item.get("object_name", raw.get("object_name", "default")),
            "bindings": bindings,
        })

    objects = {}
    scene_objects = raw.get("scene_objects", {})
    object_types = raw.get("object_types", {}) if isinstance(raw.get("object_types", {}), dict) else {}
    if isinstance(scene_objects, dict):
        for object_id, attrs in scene_objects.items():
            properties = {}
            if isinstance(attrs, dict):
                for name, value in attrs.items():
                    if value is None:
                        continue
                    for property_name, property_value, expansion_source in expand_scene_property(name, value):
                        source_info = _scene_property_source(
                            raw, object_id, name, property_name,
                            property_value, expansion_source,
                        )
                        unit = unit_for_property(property_name)
                        property_binding = make_binding(
                            property_value, unit, source_info,
                        )
                        properties[property_name] = property_binding
                        claim = {
                            "kind": "object_property",
                            "path": f"world.objects.{object_id}.properties.{property_name}",
                            "value": deepcopy(property_value),
                            "provenance": deepcopy(property_binding["provenance"]),
                        }
                        if property_binding["provenance"]["source"] == "estimated":
                            estimates.append(claim)
                        elif property_binding["provenance"]["source"] not in {
                            "missing", "unknown",
                        }:
                            facts.append(claim)
            declared_type = object_types.get(object_id, infer_object_type(object_id))
            objects[object_id] = {
                "type": declared_type, "properties": properties,
            }
    for step in program:
        objects.setdefault(step["object_id"], {
            "type": object_types.get(step["object_id"], infer_object_type(step["object_id"])),
            "properties": {},
        })

    assumptions = []
    for index, assumption in enumerate(raw.get("assumptions", [])):
        if isinstance(assumption, str):
            assumptions.append({"id": f"assumption_{index + 1}", "statement": assumption})
        elif isinstance(assumption, dict):
            assumptions.append(deepcopy(assumption))

    canonical = {
        "ir_version": IR_VERSION,
        "intent": raw.get("intent", "solve"),
        "persistent": raw.get("persistent", True),
        "program": program,
        "world": {
            "objects": objects,
            "relations": deepcopy(raw.get("relations", [])) if isinstance(raw.get("relations", []), list) else [],
        },
        "knowledge": {"facts": facts, "estimates": estimates, "assumptions": assumptions},
        "missing_params": deepcopy(raw.get("missing_params", [])),
        "simulation": deepcopy(raw.get("simulation")) if isinstance(raw.get("simulation"), dict) else None,
        "metadata": {
            "migrated_from": version, "analysis": raw.get("analysis", ""),
        },
    }
    _strip_null_simulation_options(canonical)
    return canonical


def attach_initial_state(ir: dict, state_before: dict | None) -> dict:
    """将运行前状态并入世界模型，使保存的 IR 不依赖外部会话。"""
    canonical = migrate_ir(ir)
    if not isinstance(state_before, dict):
        return canonical
    objects = canonical.setdefault("world", {}).setdefault("objects", {})
    facts = canonical.setdefault("knowledge", {}).setdefault("facts", [])
    existing_paths = {item.get("path") for item in facts if isinstance(item, dict)}
    for object_id, attrs in state_before.items():
        if not isinstance(attrs, dict):
            continue
        obj = objects.setdefault(object_id, {
            "type": infer_object_type(object_id), "properties": {},
        })
        properties = obj.setdefault("properties", {})
        for name, value in attrs.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            unit = unit_for_property(name)
            binding = make_binding(value, unit, {
                "source": "state_machine", "confidence": 1.0,
                "note": "运行记录中的初始世界状态",
            })
            # IR 中明确场景事实优先；状态快照只补缺。
            properties.setdefault(name, binding)
            path = f"world.objects.{object_id}.properties.{name}"
            if path not in existing_paths:
                facts.append({
                    "kind": "object_property", "path": path,
                    "value": deepcopy(properties[name]["value"]),
                    "provenance": deepcopy(properties[name]["provenance"]),
                })
                existing_paths.add(path)
    return canonical


def _issue(severity: str, code: str, path: str, message: str) -> dict:
    return {"severity": severity, "code": code, "path": path, "message": message}


def _check_keys(value: Any, allowed: set[str], required: set[str], path: str,
                issues: list[dict]) -> None:
    """运行时执行与 JSON Schema 相同的封闭对象规则。"""
    if not isinstance(value, dict):
        return
    for name in sorted(set(value) - allowed):
        issues.append(_issue("error", "unknown_field", f"{path}.{name}" if path != "$" else name,
                             f"不允许字段: {name}"))
    for name in sorted(required - set(value)):
        issues.append(_issue("error", "required_field", f"{path}.{name}" if path != "$" else name,
                             f"缺少字段: {name}"))


def _validate_closed_structure(ir: dict, issues: list[dict]) -> None:
    _check_keys(ir, {"ir_version", "intent", "persistent", "program", "world", "knowledge",
                     "missing_params", "simulation", "metadata"},
                {"ir_version", "intent", "persistent", "program", "world", "knowledge"}, "$", issues)
    if isinstance(ir.get("simulation"), dict):
        _check_keys(ir["simulation"], {"dt", "duration", "formula_index", "auto_run"}, set(), "simulation", issues)
    for index, step in enumerate(ir.get("program", []) if isinstance(ir.get("program"), list) else []):
        path = f"program[{index}]"
        _check_keys(step, {"step_id", "formula", "object_id", "bindings"},
                    {"step_id", "formula", "object_id", "bindings"}, path, issues)
        if not isinstance(step, dict):
            continue
        for name, binding in step.get("bindings", {}).items() if isinstance(step.get("bindings"), dict) else ():
            binding_path = f"{path}.bindings.{name}"
            _check_keys(binding, {"value", "unit", "dimension", "provenance", "object_id", "property_path"},
                        {"value", "unit", "dimension", "provenance", "object_id", "property_path"}, binding_path, issues)
            if isinstance(binding, dict):
                _check_keys(binding.get("provenance"), {"source", "actor", "note", "confidence", "observed_at"},
                            {"source", "actor", "note", "confidence", "observed_at"}, f"{binding_path}.provenance", issues)
    world = ir.get("world")
    _check_keys(world, {"objects", "relations"}, {"objects", "relations"}, "world", issues)
    if isinstance(world, dict):
        for object_id, obj in world.get("objects", {}).items() if isinstance(world.get("objects"), dict) else ():
            obj_path = f"world.objects.{object_id}"
            _check_keys(obj, {"type", "properties"}, {"type", "properties"}, obj_path, issues)
            if not isinstance(obj, dict):
                continue
            for name, binding in obj.get("properties", {}).items() if isinstance(obj.get("properties"), dict) else ():
                binding_path = f"{obj_path}.properties.{name}"
                _check_keys(binding, {"value", "unit", "dimension", "provenance"},
                            {"value", "unit", "dimension", "provenance"}, binding_path, issues)
                if isinstance(binding, dict):
                    _check_keys(binding.get("provenance"), {"source", "actor", "note", "confidence", "observed_at"},
                                {"source", "actor", "note", "confidence", "observed_at"}, f"{binding_path}.provenance", issues)
        for index, relation in enumerate(world.get("relations", []) if isinstance(world.get("relations"), list) else []):
            _check_keys(relation, {"type", "subject", "object", "provenance"},
                        {"type", "subject", "object"}, f"world.relations[{index}]", issues)
    knowledge = ir.get("knowledge")
    _check_keys(knowledge, {"facts", "estimates", "assumptions"},
                {"facts", "estimates", "assumptions"}, "knowledge", issues)
    if isinstance(knowledge, dict):
        for bucket in ("facts", "estimates"):
            for index, claim in enumerate(knowledge.get(bucket, []) if isinstance(knowledge.get(bucket), list) else []):
                path = f"knowledge.{bucket}[{index}]"
                _check_keys(claim, {"kind", "path", "value", "provenance"},
                            {"kind", "path", "value", "provenance"}, path, issues)
                if isinstance(claim, dict):
                    _check_keys(claim.get("provenance"), {"source", "actor", "note", "confidence", "observed_at"},
                                {"source", "actor", "note", "confidence", "observed_at"}, f"{path}.provenance", issues)
        for index, assumption in enumerate(knowledge.get("assumptions", []) if isinstance(knowledge.get("assumptions"), list) else []):
            _check_keys(assumption, {"id", "statement"}, {"id", "statement"},
                        f"knowledge.assumptions[{index}]", issues)


def validate_ir(ir: dict) -> dict:
    """验证结构、公式绑定、量纲、对象和关系，返回全部问题而非首错即停。"""
    issues = []
    if not isinstance(ir, dict):
        return {"valid": False, "issues": [_issue("error", "type", "$", "IR 必须是 object")]}
    _validate_closed_structure(ir, issues)
    if ir.get("ir_version") != IR_VERSION:
        issues.append(_issue("error", "version", "ir_version", f"需要 {IR_VERSION}"))
    intent = ir.get("intent")
    if intent not in SUPPORTED_INTENTS:
        issues.append(_issue("error", "intent", "intent", f"未知意图: {intent}"))
    if not isinstance(ir.get("persistent"), bool):
        issues.append(_issue("error", "persistent_type", "persistent", "persistent 必须是 boolean"))
    if intent in {"hypothetical", "query", "simulate"} and ir.get("persistent"):
        issues.append(_issue("error", "persistence", "persistent", f"{intent} 不得写入真实状态"))

    simulation = ir.get("simulation")
    if simulation is not None:
        if not isinstance(simulation, dict):
            issues.append(_issue("error", "simulation_type", "simulation", "simulation 必须是 object 或 null"))
        else:
            for name in ("dt", "duration"):
                value = simulation.get(name)
                if value is not None and (not isinstance(value, (int, float))
                                          or isinstance(value, bool) or value <= 0):
                    issues.append(_issue("error", "simulation_value", f"simulation.{name}", f"{name} 必须是正数"))
            formula_index = simulation.get("formula_index", 0)
            if not isinstance(formula_index, int) or isinstance(formula_index, bool) or formula_index < 0:
                issues.append(_issue("error", "simulation_value", "simulation.formula_index", "formula_index 必须是非负整数"))
            if simulation.get("auto_run", False) is not False:
                issues.append(_issue("error", "simulation_authority", "simulation.auto_run", "LLM不得请求自动推进模拟"))

    program = ir.get("program")
    if not isinstance(program, list):
        issues.append(_issue("error", "program_type", "program", "program 必须是数组"))
        program = []
    for index, step in enumerate(program):
        path = f"program[{index}]"
        if not isinstance(step, dict):
            issues.append(_issue("error", "step_type", path, "步骤必须是 object"))
            continue
        formula_name = step.get("formula")
        if formula_name not in FORMULAS:
            issues.append(_issue("error", "unknown_formula", f"{path}.formula", f"未知公式: {formula_name}"))
            continue
        specs = FORMULAS[formula_name]["param_specs"]
        object_id = step.get("object_id")
        if object_id not in ir.get("world", {}).get("objects", {}):
            issues.append(_issue("error", "step_object", f"{path}.object_id", f"对象不存在: {object_id}"))
        bindings = step.get("bindings", {})
        if not isinstance(bindings, dict):
            issues.append(_issue("error", "bindings_type", f"{path}.bindings", "bindings 必须是 object"))
            continue
        for name, binding in bindings.items():
            binding_path = f"{path}.bindings.{name}"
            if name not in specs:
                issues.append(_issue("error", "unknown_param", binding_path, f"{formula_name} 不接受参数 {name}"))
                continue
            if not isinstance(binding, dict) or "value" not in binding:
                issues.append(_issue("error", "binding_type", binding_path, "绑定必须包含 value"))
                continue
            expected_unit = specs[name][1]
            expected_dimension = dimension_for_unit(expected_unit)
            value = binding.get("value")
            if binding.get("object_id") != object_id:
                issues.append(_issue("error", "binding_object", f"{binding_path}.object_id",
                                     f"参数必须绑定步骤对象 {object_id}"))
            expected_path = f"world.objects.{object_id}.properties.{name}"
            if binding.get("property_path") != expected_path:
                issues.append(_issue("error", "binding_path", f"{binding_path}.property_path",
                                     f"参数属性路径必须为 {expected_path}"))
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if binding.get("unit") != expected_unit:
                    issues.append(_issue("error", "unit_mismatch", f"{binding_path}.unit", f"需要 {expected_unit!r}，实际 {binding.get('unit')!r}"))
                if binding.get("dimension") != expected_dimension:
                    issues.append(_issue("error", "dimension_mismatch", f"{binding_path}.dimension", f"需要 {expected_dimension}"))
            provenance = binding.get("provenance", {})
            source = provenance.get("source") if isinstance(provenance, dict) else None
            if source not in SUPPORTED_SOURCES:
                issues.append(_issue("error", "source", f"{binding_path}.provenance.source", f"未知来源: {source}"))
            actor = provenance.get("actor") if isinstance(provenance, dict) else None
            if actor not in {"user", "llm", "program", "external"}:
                issues.append(_issue("error", "actor", f"{binding_path}.provenance.actor", f"未知责任主体: {actor}"))
            observed_at = provenance.get("observed_at") if isinstance(provenance, dict) else None
            if observed_at is not None and not isinstance(observed_at, str):
                issues.append(_issue("error", "observed_at", f"{binding_path}.provenance.observed_at", "观察时间必须是字符串"))
            confidence = provenance.get("confidence") if isinstance(provenance, dict) else None
            if confidence is not None and (not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1):
                issues.append(_issue("error", "confidence", f"{binding_path}.provenance.confidence", "置信度必须在 0..1"))
            if source == "estimated" and confidence is None:
                issues.append(_issue("error", "estimate_confidence", f"{binding_path}.provenance", "估计值必须有置信度"))

    world = ir.get("world", {})
    objects = world.get("objects", {}) if isinstance(world, dict) else {}
    if not isinstance(objects, dict):
        issues.append(_issue("error", "objects_type", "world.objects", "objects 必须是 object"))
        objects = {}
    for object_id, obj in objects.items():
        if not isinstance(obj, dict) or obj.get("type") not in OBJECT_TYPES:
            issues.append(_issue("error", "object_type", f"world.objects.{object_id}.type", "对象类型无效"))
            continue
        properties = obj.get("properties", {})
        if not isinstance(properties, dict):
            issues.append(_issue("error", "properties_type", f"world.objects.{object_id}.properties", "properties 必须是 object"))
            continue
        for name, binding in properties.items():
            path = f"world.objects.{object_id}.properties.{name}"
            if not isinstance(binding, dict) or "value" not in binding:
                issues.append(_issue("error", "binding_type", path, "属性必须是数值绑定"))
                continue
            unit = binding.get("unit", "")
            value = binding.get("value")
            if unit not in UNIT_DIMENSIONS:
                issues.append(_issue("error", "unknown_unit", f"{path}.unit", f"未知单位: {unit}"))
                continue
            is_numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
            if value is not None and not is_numeric and unit != "":
                issues.append(_issue(
                    "error", "unit_mismatch", f"{path}.unit",
                    "非数值场景属性必须使用空单位",
                ))
            expected_dimension = dimension_for_value(value, unit)
            if binding.get("dimension") != expected_dimension:
                issues.append(_issue(
                    "error", "dimension_mismatch", f"{path}.dimension",
                    f"属性值类型与量纲不一致，需要 {expected_dimension}",
                ))
    relations = world.get("relations", []) if isinstance(world, dict) else []
    if not isinstance(relations, list):
        issues.append(_issue("error", "relations_type", "world.relations", "relations 必须是数组"))
        relations = []
    for index, relation in enumerate(relations):
        path = f"world.relations[{index}]"
        if not isinstance(relation, dict):
            issues.append(_issue("error", "relation_type", path, "关系必须是 object"))
            continue
        if relation.get("type") not in RELATION_TYPES:
            issues.append(_issue("error", "relation_name", f"{path}.type", f"未知关系: {relation.get('type')}"))
        for endpoint in ("subject", "object"):
            if relation.get(endpoint) not in objects:
                issues.append(_issue("error", "relation_endpoint", f"{path}.{endpoint}", f"对象不存在: {relation.get(endpoint)}"))

    knowledge = ir.get("knowledge", {})
    for bucket in ("facts", "estimates"):
        claims = knowledge.get(bucket, []) if isinstance(knowledge, dict) else []
        if not isinstance(claims, list):
            issues.append(_issue("error", "knowledge_type", f"knowledge.{bucket}", "必须是数组"))
            continue
        for index, claim in enumerate(claims):
            source = claim.get("provenance", {}).get("source") if isinstance(claim, dict) else None
            if bucket == "estimates" and source != "estimated":
                issues.append(_issue("error", "estimate_bucket", f"knowledge.estimates[{index}]", "估计区只能包含 estimated 来源"))
            if bucket == "facts" and source in {"estimated", "missing"}:
                issues.append(_issue("error", "fact_bucket", f"knowledge.facts[{index}]", "事实区不能包含 estimated/missing"))

    return {"valid": not any(item["severity"] == "error" for item in issues), "issues": issues}


def to_execution_data(ir: dict) -> dict:
    """把已迁移的 v1 IR 转回当前公式执行层数据。"""
    validation = validate_ir(ir)
    if not validation["valid"]:
        raise ValueError("IR 验证失败: " + "; ".join(item["message"] for item in validation["issues"]))
    formula_items = []
    for step in ir.get("program", []):
        params, sources = {}, {}
        for name, binding in step.get("bindings", {}).items():
            params[name] = deepcopy(binding.get("value"))
            sources[name] = deepcopy(binding.get("provenance", {}))
        formula_items.append({
            "formula": step["formula"], "params": params,
            "param_sources": sources, "object_name": step.get("object_id", "default"),
        })

    scene_objects = {}
    scene_object_sources = {}
    object_types = {}
    for object_id, obj in ir.get("world", {}).get("objects", {}).items():
        object_types[object_id] = obj.get("type", "generic")
        attrs = {}
        attr_sources = {}
        for name, binding in obj.get("properties", {}).items():
            value = binding.get("value") if isinstance(binding, dict) else None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                attrs[name] = value
                attr_sources[name] = deepcopy(binding.get("provenance", {}))
        scene_objects[object_id] = attrs
        scene_object_sources[object_id] = attr_sources

    assumptions = [item.get("statement", "") for item in ir.get("knowledge", {}).get("assumptions", [])]
    data = {
        "formulas": formula_items,
        "intent": ir.get("intent", "solve"), "persistent": ir.get("persistent", True),
        "scene_objects": scene_objects,
        "scene_object_sources": scene_object_sources,
        "relations": deepcopy(ir.get("world", {}).get("relations", [])),
        "object_types": object_types,
        "missing_params": deepcopy(ir.get("missing_params", [])),
        "analysis": ir.get("metadata", {}).get("analysis", ""),
        "assumptions": assumptions, "_canonical_ir": deepcopy(ir),
    }
    if isinstance(ir.get("simulation"), dict):
        data["simulation"] = deepcopy(ir["simulation"])
    if len(formula_items) == 1:
        item = formula_items[0]
        data.update({"formula": item["formula"], "params": item["params"], "param_sources": item["param_sources"], "object_name": item["object_name"]})
        data.pop("formulas")
    return data


def preserve_world_evidence(runtime_ir: dict, source_ir: dict) -> dict:
    """Restore non-executable world facts removed by the numeric execution adapter.

    Runtime parameters and numeric scene properties remain authoritative in
    ``runtime_ir``.  Properties absent there (for example direction or other
    categorical labels) are evidence, not state-machine inputs, and are copied
    from the already validated source IR together with their fact claims.
    """
    merged = deepcopy(runtime_ir)
    source_objects = source_ir.get("world", {}).get("objects", {})
    target_objects = merged.get("world", {}).get("objects", {})
    if isinstance(source_objects, dict) and isinstance(target_objects, dict):
        for object_id, source_object in source_objects.items():
            if not isinstance(source_object, dict):
                continue
            target_object = target_objects.get(object_id)
            if not isinstance(target_object, dict):
                continue
            source_properties = source_object.get("properties", {})
            target_properties = target_object.get("properties", {})
            if not isinstance(source_properties, dict) or not isinstance(target_properties, dict):
                continue
            for name, binding in source_properties.items():
                target_properties.setdefault(name, deepcopy(binding))

    source_facts = source_ir.get("knowledge", {}).get("facts", [])
    target_facts = merged.get("knowledge", {}).get("facts", [])
    if isinstance(source_facts, list) and isinstance(target_facts, list):
        existing_paths = {
            claim.get("path") for claim in target_facts if isinstance(claim, dict)
        }
        for claim in source_facts:
            path = claim.get("path") if isinstance(claim, dict) else None
            if (isinstance(path, str) and path.startswith("world.objects.")
                    and path not in existing_paths):
                target_facts.append(deepcopy(claim))
                existing_paths.add(path)
    return merged


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def ir_hash(ir: dict) -> str:
    return hashlib.sha256(canonical_json(ir).encode("utf-8")).hexdigest()


def save_ir(ir: dict, path: str | Path) -> Path:
    canonical = migrate_ir(ir)
    validation = validate_ir(canonical)
    if not validation["valid"]:
        raise ValueError("拒绝保存无效 IR")
    document = {"document_version": IR_DOCUMENT_VERSION, "ir": canonical, "ir_hash": ir_hash(canonical)}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return target


def load_ir(path: str | Path) -> dict:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if document.get("document_version") != IR_DOCUMENT_VERSION:
        raise ValueError(f"不支持的 IR 文档版本: {document.get('document_version')}")
    ir = migrate_ir(document.get("ir", {}))
    if document.get("ir_hash") != ir_hash(ir):
        raise ValueError("IR 哈希不一致，文件可能已修改")
    validation = validate_ir(ir)
    if not validation["valid"]:
        raise ValueError("IR 文件验证失败")
    return ir
