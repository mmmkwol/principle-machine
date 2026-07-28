"""T4 可执行规律到 T5 持续模拟程序的确定性适配层。"""

from __future__ import annotations

import math

from ir_model import migrate_ir, to_execution_data, validate_ir
from law_registry import execute_law, get_law
from simulation import (
    SimulationEngine, make_free_fall, make_projectile, make_shm,
    make_uniform_acceleration,
)


SUPPORTED_SIMULATION_FORMULAS = {
    "free_fall", "projectile_horizontal", "projectile_angled",
    "uniform_acceleration", "shm_displacement",
}


def _items(data: dict) -> list[dict]:
    if isinstance(data.get("formulas"), list) and data["formulas"]:
        return data["formulas"]
    if data.get("formula"):
        return [{
            "formula": data["formula"], "params": data.get("params", {}),
            "object_name": data.get("object_name", "default"),
        }]
    return []


def simulation_from_execution(data: dict, *, formula_index: int = 0,
                              dt: float = 0.01,
                              duration: float | None = None) -> SimulationEngine:
    """把已经解析过的执行数据转换为模拟器，不调用 LLM、不猜缺失参数。"""
    items = _items(data)
    if not items:
        raise ValueError("执行数据不含公式")
    if formula_index < 0 or formula_index >= len(items):
        raise IndexError(f"formula_index 超出范围: {formula_index}")
    item = items[formula_index]
    formula = item.get("formula")
    params = item.get("params", {})
    object_id = item.get("object_name", data.get("object_name", "default"))
    if formula not in SUPPORTED_SIMULATION_FORMULAS:
        raise ValueError(f"规律 {formula} 尚无 T5 持续模拟适配器")
    law = get_law(formula)
    if law is None or law.migration_status != "native":
        raise ValueError(f"规律 {formula} 尚未完成 T4 原生迁移，拒绝进入 T5")
    object_type = data.get("object_types", {}).get(object_id, "generic")
    if object_type not in law.applicability.object_types:
        raise ValueError(f"规律 {formula} 不适用于对象 {object_id}:{object_type}")
    validation_execution = execute_law(formula, dict(params), object_id=object_id)
    if not validation_execution.success:
        details = "; ".join(f"[{issue['code']}] {issue['message']}" for issue in validation_execution.issues)
        raise ValueError(f"规律 {formula} 未通过 T4 契约: {details}")

    if formula == "free_fall":
        engine = make_free_fall(
            params["height"], gravity=params.get("gravity", 9.8),
            dt=dt, object_id=object_id,
        )
    elif formula == "projectile_horizontal":
        engine = make_projectile(
            y0=params["height"], vx0=params["initial_velocity"], vy0=0.0,
            gravity=params.get("gravity", 9.8), dt=dt, object_id=object_id,
        )
    elif formula == "projectile_angled":
        speed = params["initial_velocity"]
        angle = math.radians(params["angle"])
        engine = make_projectile(
            y0=0.0, vx0=speed * math.cos(angle), vy0=speed * math.sin(angle),
            gravity=params.get("gravity", 9.8), dt=dt, object_id=object_id,
        )
    elif formula == "uniform_acceleration":
        run_duration = duration if duration is not None else params.get("time")
        if run_duration is None:
            raise ValueError("uniform_acceleration 持续模拟需要 time 或显式 duration")
        engine = make_uniform_acceleration(
            position=params.get("initial_position", 0.0),
            velocity=params.get("initial_velocity", 0.0),
            acceleration=params["acceleration"], duration=run_duration,
            dt=dt, object_id=object_id,
        )
    else:  # shm_displacement
        run_duration = duration
        if run_duration is None:
            raise ValueError("shm_displacement 持续模拟必须显式提供 duration，程序不猜测时长")
        omega = params.get("angular_frequency")
        if omega is None:
            k, mass = params.get("spring_constant"), params.get("mass")
            if k is None or mass is None:
                raise ValueError("简谐模拟需要 angular_frequency 或 spring_constant+mass")
            omega = math.sqrt(k / mass)
        amplitude, phase = params["amplitude"], params.get("phase", 0.0)
        engine = make_shm(
            displacement=amplitude * math.sin(phase),
            velocity=amplitude * omega * math.cos(phase),
            angular_frequency=omega,
            spring_constant=params.get("spring_constant"), mass=params.get("mass"),
            duration=run_duration, dt=dt, object_id=object_id,
        )
    engine.program.metadata.update({
        "source_formula": formula, "formula_index": formula_index,
        "source_law": law.reference(),
        "law_validation": {"valid": True, "contract_hash": law.contract_hash()},
        "adapter": "simulation_adapter/v2",
    })
    engine.bind_definition_reference(law.reference())
    return engine


def simulation_from_ir(ir: dict, *, formula_index: int = 0,
                       dt: float = 0.01,
                       duration: float | None = None) -> SimulationEngine:
    canonical = migrate_ir(ir)
    validation = validate_ir(canonical)
    if not validation["valid"]:
        messages = "; ".join(issue["message"] for issue in validation["issues"])
        raise ValueError(f"IR 未通过验证: {messages}")
    return simulation_from_execution(
        to_execution_data(canonical), formula_index=formula_index,
        dt=dt, duration=duration,
    )
