"""候选解释的确定性裁决器（T3）。

LLM 只负责提出一个或多个候选；本模块在不修改真实状态的沙盒中依次完成
IR、前置条件、对象一致性和公式可执行性检查。
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from formula_engine import FORMULAS, calculate
from ir_model import infer_object_type, migrate_ir, to_execution_data, validate_ir
from law_registry import LAW_REGISTRY, apply_state_outputs, evaluate_conditions, execute_law, get_law, resolve_state_inputs
from param_resolver import resolve_params


SHARED_FIELDS = {
    "ir_version", "intent", "persistent", "scene_objects", "object_types",
    "scene_object_sources", "relations", "assumptions", "analysis",
    "missing_params", "object_name", "simulation",
}

STATE_PARAM_ALIASES = {
    "initial_velocity": ("velocity", "vx"),
    "velocity1": ("velocity",),
    "velocity1_before": ("velocity", "vx"),
    "velocity2_before": ("velocity", "vx"),
    "height": ("height", "position_y"),
    "height1": ("height", "position_y"),
    "displacement": ("displacement", "position_x"),
}

CIRCUIT_FORMULAS = {"ohm_law", "electric_power", "capacitor_energy", "circuit_resistance"}
SPRING_FORMULAS = {"hooke_law", "spring_launch", "shm_period", "shm_displacement"}

# 可机器读取、可测试、可逐步扩充的公式前置条件。predicate 由程序解释，
# message 是淘汰时稳定输出的原因；公式实现本身不再承担语义分类职责。
FORMULA_PRECONDITIONS = {
    "can_push": [{
        "id": "horizontal_surface_only", "predicate": "no_slope",
        "message": "can_push 仅适用于水平面，但场景含斜面/角度证据",
    }],
    "free_fall": [{
        "id": "zero_initial_velocity", "predicate": "no_nonzero_velocity",
        "message": "free_fall 要求无初速度，但场景含非零初速度证据",
    }],
    "inclined_plane": [{
        "id": "slope_required", "predicate": "has_slope",
        "message": "inclined_plane 要求斜面或角度证据",
    }],
}

# 兼容旧调用方；原生迁移规律的条件来源已经是 LawDefinition。
for _law_name, _law in LAW_REGISTRY.items():
    if _law.preconditions:
        FORMULA_PRECONDITIONS[_law_name] = [
            {"id": item.id, "predicate": item.predicate, "message": item.message}
            for item in _law.preconditions
        ]


def _formula_items(data: dict) -> list[dict]:
    if isinstance(data.get("formulas"), list) and data["formulas"]:
        return [item for item in data["formulas"] if isinstance(item, dict)]
    if data.get("formula"):
        return [{
            "formula": data.get("formula"),
            "params": data.get("params", {}),
            "param_sources": data.get("param_sources", {}),
            "object_name": data.get("object_name", "default"),
        }]
    return []


def expand_candidates(raw: dict) -> list[dict]:
    """把候选包展开为可独立迁移的旧版 IR；单候选输出保持兼容。"""
    if not isinstance(raw, dict):
        return []
    entries = raw.get("candidates")
    if not isinstance(entries, list) or not entries:
        single = copy.deepcopy(raw)
        single.setdefault("candidate_id", "c1")
        single.setdefault("label", single.get("formula") or "单一解释")
        return [single]

    shared = {key: copy.deepcopy(value) for key, value in raw.items()
              if key in SHARED_FIELDS}
    result = []
    for index, entry in enumerate(entries[:3]):
        if not isinstance(entry, dict):
            continue
        merged = copy.deepcopy(shared)
        merged.update(copy.deepcopy(entry))
        # Structural declarations are shared context.  A translator may emit
        # an empty map inside a candidate; that must not erase bundle-level
        # object declarations.
        for field in ("object_types", "scene_objects", "scene_object_sources"):
            shared_map = shared.get(field)
            entry_map = entry.get(field)
            if isinstance(shared_map, dict):
                combined = copy.deepcopy(shared_map)
                if isinstance(entry_map, dict):
                    combined.update(copy.deepcopy(entry_map))
                merged[field] = combined
        merged.pop("candidates", None)
        merged.setdefault("ir_version", raw.get("ir_version", "yuanli.ir/v0"))
        merged.setdefault("candidate_id", f"c{index + 1}")
        merged.setdefault("label", merged.get("formula") or f"候选 {index + 1}")
        result.append(merged)
    return result


def select_candidate(raw: dict, selector: str | int) -> dict | None:
    """按序号或 candidate_id 从候选包中确定性取出候选。"""
    candidates = expand_candidates(raw)
    text = str(selector).strip()
    if text.isdigit():
        index = int(text) - 1
        return copy.deepcopy(candidates[index]) if 0 <= index < len(candidates) else None
    for candidate in candidates:
        if str(candidate.get("candidate_id")) == text:
            return copy.deepcopy(candidate)
    return None


def _stage(name: str, passed: bool, detail: str) -> dict:
    return {"stage": name, "passed": bool(passed), "detail": detail}


def _numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _state_value(state, object_name: str, param: str):
    if state is None:
        return None
    names = (param,) + STATE_PARAM_ALIASES.get(param, ())
    objects = [object_name] + [name for name in state.get_object_names() if name != object_name]
    for obj_name in objects:
        for attr in names:
            value = state.get(obj_name, attr)
            if _numeric(value):
                return abs(value) if param in {"initial_velocity", "velocity1"} else value
    return None


def _bind_from_state(params: dict, sources: dict, state, object_name: str) -> list[str]:
    log = []
    for name, value in list(params.items()):
        is_state_marker = isinstance(value, str) and any(
            value.lower().startswith(prefix)
            for prefix in ("state_machine", "from_state", "sm:", "auto_fill")
        )
        if value is not None and not is_state_marker:
            continue
        found = _state_value(state, object_name, name)
        if found is None:
            if is_state_marker:
                params[name] = None
            continue
        params[name] = found
        sources[name] = {
            "source": "auto_fill", "note": f"候选沙盒从状态 {object_name} 补全",
            "confidence": 1.0,
        }
        log.append(f"{name}={found}")
    return log


def _evidence(candidate: dict, state_machine=None) -> dict:
    scene = candidate.get("scene_objects", {})
    params = {}
    for item in _formula_items(candidate):
        params.update(item.get("params", {}) if isinstance(item.get("params"), dict) else {})
    object_names = set(scene) if isinstance(scene, dict) else set()
    angles = [params.get("angle"), params.get("slope_angle")]
    velocities = [params.get("initial_velocity")]
    if isinstance(scene, dict):
        for attrs in scene.values():
            if isinstance(attrs, dict):
                angles.extend([attrs.get("angle"), attrs.get("slope_angle")])
                velocities.extend([attrs.get("velocity"), attrs.get("vx")])
    if state_machine is not None:
        object_names_to_check = {
            item.get("object_name", candidate.get("object_name", "default"))
            for item in _formula_items(candidate)
        }
        for object_name in object_names_to_check:
            velocities.extend([
                state_machine.get(object_name, "velocity"),
                state_machine.get(object_name, "vx"),
            ])
    return {
        "has_slope": any(_numeric(v) for v in angles) or bool(object_names & {"slope", "incline", "ramp"}),
        "nonzero_velocity": any(_numeric(v) and abs(v) > 1e-12 for v in velocities),
    }


def _check_preconditions(candidate: dict, state_machine=None) -> tuple[bool, list[str]]:
    local_state = state_machine.clone() if state_machine is not None else None
    if local_state is not None:
        local_state.update_from_scene_objects(
            candidate.get("scene_objects", {}),
            persistent=True,
            scene_object_sources=candidate.get("scene_object_sources"),
        )
    evidence = _evidence(candidate, state_machine)
    errors = []
    predicates = {
        "no_slope": lambda: not evidence["has_slope"],
        "no_nonzero_velocity": lambda: not evidence["nonzero_velocity"],
        "has_slope": lambda: evidence["has_slope"],
    }
    for item in _formula_items(candidate):
        formula = item.get("formula")
        law = LAW_REGISTRY.get(formula)
        if law is not None:
            object_name = item.get("object_name", candidate.get("object_name", "default"))
            law_issues = evaluate_conditions(law, item.get("params", {}), local_state, object_name)
            errors.extend(f"[{issue['code']}] {issue['message']}" for issue in law_issues)
            continue
        for rule in FORMULA_PRECONDITIONS.get(formula, []):
            predicate = predicates.get(rule["predicate"])
            if predicate is None or not predicate():
                errors.append(f"[{rule['id']}] {rule['message']}")
    return not errors, errors


def _check_objects(candidate: dict) -> tuple[bool, list[str], list[str]]:
    object_types = candidate.get("object_types", {})
    errors, warnings = [], []
    reported_errors, reported_warnings = set(), set()
    if not isinstance(object_types, dict):
        return False, ["object_types 必须是 object"], warnings
    for item in _formula_items(candidate):
        formula = item.get("formula")
        object_name = item.get("object_name", candidate.get("object_name", "default"))
        # Keep adjudication consistent with canonical IR migration: a missing
        # declaration may be deterministically inferred from a stable object
        # identifier such as ball, circuit, ground or spring.
        object_type = object_types.get(object_name) or infer_object_type(str(object_name))
        law = get_law(formula)
        if law is not None and law.migration_status == "native" and object_type not in law.applicability.object_types:
            message = f"{formula} 与对象 {object_name}:{object_type} 不兼容"
            if message not in reported_errors:
                reported_errors.add(message)
                errors.append(message)
        elif formula in CIRCUIT_FORMULAS and object_type not in {"generic", "circuit", "system"}:
            message = f"{formula} 与对象 {object_name}:{object_type} 不兼容"
            if message not in reported_errors:
                reported_errors.add(message)
                errors.append(message)
        elif formula in SPRING_FORMULAS and object_type == "circuit":
            message = f"{formula} 不能作用于 circuit 对象 {object_name}"
            if message not in reported_errors:
                reported_errors.add(message)
                errors.append(message)
        elif object_type == "generic":
            message = f"对象 {object_name} 未声明具体类型，按 generic 保守处理"
            if message not in reported_warnings:
                reported_warnings.add(message)
                warnings.append(message)
    return not errors, errors, warnings


def _sandbox(candidate: dict, state_machine) -> tuple[bool, dict, list[str], list[str], list[dict]]:
    state = state_machine.clone() if state_machine is not None else None
    if state is not None:
        state.update_from_scene_objects(
            candidate.get("scene_objects", {}),
            persistent=True,
            scene_object_sources=candidate.get("scene_object_sources"),
        )
    outputs, logs, errors, missing_inputs = {}, [], [], []
    for index, item in enumerate(_formula_items(candidate)):
        formula = item.get("formula")
        if formula not in FORMULAS:
            errors.append(f"未知公式: {formula}")
            continue
        params = copy.deepcopy(item.get("params", {}))
        sources = copy.deepcopy(item.get("param_sources", candidate.get("param_sources", {})))
        object_name = item.get("object_name", candidate.get("object_name", "default"))
        law = get_law(formula)
        if law is not None and law.migration_status == "native":
            fills = resolve_state_inputs(law, params, state, object_name)
            for fill in fills:
                sources[fill["parameter"]] = {
                    "source": "auto_fill", "note": f"从 {fill['property_path']} 补全", "confidence": 1.0,
                }
        else:
            fills = _bind_from_state(params, sources, state, object_name)
        resolved, resolution_log = resolve_params(params, sources)
        object_type = (
            candidate.get("object_types", {}).get(object_name)
            or infer_object_type(str(object_name))
        )
        execution = execute_law(formula, resolved, state=state, object_id=object_name,
                                object_type=object_type)
        result = execution.output or {"error": "; ".join(issue["message"] for issue in execution.issues)}
        logs.extend(f"step_{index + 1}: {line}" for line in resolution_log)
        if fills:
            descriptions = [f"{fill['parameter']}={fill['value']} <- {fill['property_path']}" if isinstance(fill, dict) else fill for fill in fills]
            logs.append(f"step_{index + 1}: 状态补全 " + ", ".join(descriptions))
        if not execution.success:
            errors.extend(f"{formula}: {issue['message']}" for issue in execution.issues)
            missing_inputs.extend({"step": index, "formula": formula, "parameter": name,
                                   "object_id": object_name} for name in execution.missing_inputs)
            continue
        outputs[f"step_{index + 1}:{formula}"] = result.get("result", {})
        if state is not None:
            if law is not None and law.migration_status == "native":
                apply_state_outputs(law, result.get("result", {}), state, object_name)
            else:
                state.update_from_result(
                    formula, result.get("result", {}),
                    state_outputs=FORMULAS[formula].get("state_outputs", []),
                    obj_name=object_name, persistent=True,
                )
    return not errors and bool(outputs), outputs, logs, errors, missing_inputs


def _score(candidate: dict, warnings: list[str]) -> int:
    explicit = estimated = 0
    for item in _formula_items(candidate):
        sources = item.get("param_sources", candidate.get("param_sources", {}))
        if isinstance(sources, dict):
            explicit += sum(1 for source in sources.values()
                            if isinstance(source, dict) and source.get("source") in {"explicit", "converted", "state_machine"})
            estimated += sum(1 for source in sources.values()
                             if isinstance(source, dict) and source.get("source") == "estimated")
    return 100 + explicit * 2 - estimated * 5 - len(_formula_items(candidate)) - len(warnings) * 2


def _prediction_signature(outputs: dict) -> str:
    return json.dumps(outputs, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def evaluate_candidates(raw: dict, state_machine=None) -> dict:
    """逐候选裁决。不会修改 raw 或真实 state_machine。"""
    evaluations = []
    for candidate in expand_candidates(raw):
        stages, warnings, issues = [], [], []
        try:
            canonical = migrate_ir(candidate)
            validation = validate_ir(canonical)
        except (TypeError, ValueError) as error:
            canonical, validation = None, {"valid": False, "issues": [{"message": str(error)}]}
        stages.append(_stage("ir", validation["valid"],
                             "通过" if validation["valid"] else "; ".join(i.get("message", "") for i in validation["issues"])))
        if not validation["valid"]:
            issues.extend(stage["detail"] for stage in stages if not stage["passed"])
        if validation["valid"]:
            pre_ok, pre_errors = _check_preconditions(candidate, state_machine)
            stages.append(_stage("preconditions", pre_ok, "通过" if pre_ok else "; ".join(pre_errors)))
            issues.extend(pre_errors)
        else:
            pre_ok = False
        if pre_ok:
            obj_ok, obj_errors, obj_warnings = _check_objects(candidate)
            warnings.extend(obj_warnings)
            stages.append(_stage("objects", obj_ok, "通过" if obj_ok else "; ".join(obj_errors)))
            issues.extend(obj_errors)
        else:
            obj_ok = False
        if obj_ok:
            sandbox_ok, outputs, sandbox_log, sandbox_errors, missing_inputs = _sandbox(candidate, state_machine)
            input_errors = [error for error in sandbox_errors
                            if "缺少" in error or "需要提供" in error or "需要更多参数" in error]
            inputs_ok = not input_errors
            stages.append(_stage("inputs", inputs_ok,
                                 "通过" if inputs_ok else "; ".join(input_errors)))
            stages.append(_stage(
                "sandbox", sandbox_ok,
                "通过" if sandbox_ok else (
                    "输入不可满足，沙盒未完成" if input_errors else "; ".join(sandbox_errors)
                ),
            ))
            issues.extend(sandbox_errors)
        else:
            sandbox_ok, outputs, sandbox_log, missing_inputs = False, {}, [], []
        valid = bool(validation["valid"] and pre_ok and obj_ok and sandbox_ok)
        evaluations.append({
            "candidate_id": candidate.get("candidate_id"),
            "label": candidate.get("label"),
            "reason": candidate.get("reason", ""),
            "valid": valid,
            "score": _score(candidate, warnings) if valid else 0,
            "stages": stages,
            "issues": issues,
            "missing_inputs": missing_inputs,
            "warnings": warnings,
            "sandbox_log": sandbox_log,
            "outputs": outputs,
            "prediction_signature": _prediction_signature(outputs) if valid else "",
            "candidate": candidate,
            "canonical_ir": canonical if validation["valid"] else None,
        })

    valid = [item for item in evaluations if item["valid"]]
    if not valid:
        status, selected = "rejected", None
    elif len(valid) == 1:
        status, selected = "selected", valid[0]
    elif len({item["prediction_signature"] for item in valid}) == 1:
        status = "selected_equivalent"
        selected = sorted(valid, key=lambda item: (-item["score"], str(item["candidate_id"])))[0]
    else:
        status, selected = "needs_user", None
    return {
        "status": status,
        "selected_id": selected["candidate_id"] if selected else None,
        "selected": copy.deepcopy(selected["candidate"]) if selected else None,
        "evaluations": evaluations,
    }


def format_adjudication(result: dict) -> str:
    """生成白箱候选排除日志。"""
    lines = ["【候选裁决】"]
    status = result.get("status")
    for index, item in enumerate(result.get("evaluations", []), 1):
        marker = "✅" if item.get("valid") else "❌"
        lines.append(f"  {index}. {marker} {item.get('candidate_id')} · {item.get('label')}")
        if item.get("reason"):
            lines.append(f"     LLM候选理由：{item['reason']}")
        for stage in item.get("stages", []):
            stage_mark = "通过" if stage["passed"] else "淘汰"
            lines.append(f"     [{stage['stage']}] {stage_mark}：{stage['detail']}")
        for warning in item.get("warnings", []):
            lines.append(f"     [warning] {warning}")
    if status == "selected":
        lines.append(f"  程序结论：唯一合法候选 {result.get('selected_id')}，允许执行。")
    elif status == "selected_equivalent":
        lines.append(f"  程序结论：多个候选预测等价，按确定性评分选择 {result.get('selected_id')}。")
    elif status == "needs_user":
        lines.append("  程序结论：多个合法候选产生不同预测，停止执行并请求用户确认。")
    else:
        lines.append("  程序结论：没有合法候选，停止执行。")
    return "\n".join(lines)
