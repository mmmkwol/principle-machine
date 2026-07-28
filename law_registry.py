"""原始 T4 规律注册表：声明、适用性、状态映射与执行后检查。"""

from __future__ import annotations

import math
from typing import Any

from formula_engine import FORMULAS
from ir_model import dimension_for_unit
from law_executors import DeterministicFormulaExecutor
from law_model import ApplicabilityDefinition, CheckDefinition, ConditionDefinition, DomainConstraint, LawDefinition, ParameterDefinition, StateMapping

KINEMATIC_TYPES = frozenset({"generic", "rigid_body", "person", "system"})
MECHANICAL_TYPES = frozenset({"generic", "rigid_body", "person", "spring", "system"})
FLUID_TYPES = frozenset({"generic", "rigid_body", "fluid", "container", "system"})
CELESTIAL_TYPES = frozenset({"generic", "celestial_body", "system"})
THERMAL_TYPES = frozenset({"generic", "thermal_body", "container", "system"})
GAS_TYPES = frozenset({"generic", "gas", "container", "system"})
CIRCUIT_TYPES = frozenset({"generic", "circuit", "system"})


def _params(formula_name: str) -> dict[str, ParameterDefinition]:
    return {name: ParameterDefinition(name, spec[0], spec[1], dimension_for_unit(spec[1]), spec[2] is None)
            for name, spec in FORMULAS[formula_name]["param_specs"].items()}


def _outputs(specs: dict[str, str]) -> dict[str, ParameterDefinition]:
    return {name: ParameterDefinition(name, name, unit, dimension_for_unit(unit)) for name, unit in specs.items()}


def _law(name: str, *, output_units: dict[str, str], groups: tuple[tuple[str, ...], ...],
         state_inputs=(), state_outputs=(), preconditions=(), postconditions=(),
         domain_constraints=(), object_types=KINEMATIC_TYPES,
         domain: str, approximations: tuple[str, ...], examples: tuple[dict[str, Any], ...]) -> LawDefinition:
    return LawDefinition(
        law_id=name, law_version="1.0.0", description=FORMULAS[name]["description"], inputs=_params(name),
        outputs=_outputs(output_units), input_groups=groups, executor=DeterministicFormulaExecutor(name),
        applicability=ApplicabilityDefinition(object_types=frozenset(object_types), domain=domain,
                                               approximations=approximations),
        preconditions=tuple(preconditions), state_inputs=tuple(state_inputs), state_outputs=tuple(state_outputs),
        invariants=(CheckDefinition("finite_outputs", "finite_outputs", "输出必须为有限数"),),
        postconditions=tuple(postconditions),
        domain_constraints=tuple(domain_constraints),
        examples=examples,
    )


def _formula_law(
        name: str,
        *,
        groups: tuple[tuple[str, ...], ...],
        derived_outputs: dict[str, str] | None = None,
        aliases: dict[str, tuple[str, ...]] | None = None,
        domain_constraints: tuple[DomainConstraint, ...] = (),
        object_types=KINEMATIC_TYPES,
        domain: str,
        approximations: tuple[str, ...],
        example: dict[str, Any],
) -> LawDefinition:
    """为既有双向公式建立完整原生契约，数值实现仍复用确定性公式执行器。"""
    aliases = aliases or {}
    output_units = {
        parameter: spec[1]
        for parameter, spec in FORMULAS[name]["param_specs"].items()
    }
    output_units.update(derived_outputs or {})
    state_inputs = tuple(
        StateMapping(parameter, aliases.get(parameter, (parameter,)))
        for parameter in FORMULAS[name]["param_specs"]
    )
    state_outputs = tuple(
        StateMapping(output, aliases.get(output, (output,)))
        for output in FORMULAS[name].get("state_outputs", ())
    )
    return _law(
        name,
        output_units=output_units,
        groups=groups,
        state_inputs=state_inputs,
        state_outputs=state_outputs,
        postconditions=(
            CheckDefinition(
                f"{name}_identity",
                "native_formula_identity",
                f"{name} 输出必须满足声明的物理恒等式",
            ),
        ),
        domain_constraints=domain_constraints,
        object_types=object_types,
        domain=domain,
        approximations=approximations,
        examples=(example,),
    )


LAW_REGISTRY: dict[str, LawDefinition] = {
    "free_fall": _law(
        "free_fall", output_units={"time": "s", "velocity": "m/s", "position_y": "m"},
        groups=(("height",),),
        state_inputs=(StateMapping("height", ("height", "position_y")), StateMapping("gravity", ("gravity",))),
        state_outputs=(StateMapping("time", ("time",)), StateMapping("velocity", ("velocity",)), StateMapping("position_y", ("position_y",))),
        preconditions=(ConditionDefinition("zero_initial_velocity", "no_nonzero_velocity", "free_fall 要求无初速度"),),
        postconditions=(CheckDefinition("ground_endpoint", "free_fall_ground", "自由落体终点必须在地面且时间非负"),),
        domain_constraints=(DomainConstraint("height_nonnegative", "height", "ge", (0,), "高度不得为负"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        domain="近地、恒定重力场中的竖直无初速下落", approximations=("忽略空气阻力", "重力加速度恒定", "地面高度为零"), examples=({"height": 20, "gravity": 9.8},)),
    "projectile_horizontal": _law(
        "projectile_horizontal",
        output_units={"time": "s", "range": "m", "final_velocity": "m/s", "landing_angle": "度", "vx": "m/s", "vy": "m/s", "position_x": "m", "position_y": "m"},
        groups=(("initial_velocity", "height"),),
        state_inputs=(StateMapping("initial_velocity", ("velocity", "vx"), "absolute"), StateMapping("height", ("height", "position_y")), StateMapping("gravity", ("gravity",))),
        state_outputs=(StateMapping("vx", ("vx",)), StateMapping("vy", ("vy",)), StateMapping("position_x", ("position_x",)), StateMapping("position_y", ("position_y",)), StateMapping("time", ("time",))),
        postconditions=(CheckDefinition("ground_endpoint", "projectile_ground", "平抛终点必须落地且飞行时间非负"),),
        domain_constraints=(DomainConstraint("speed_nonnegative", "initial_velocity", "ge", (0,), "初速度大小不得为负"), DomainConstraint("height_nonnegative", "height", "ge", (0,), "高度不得为负"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        domain="近地、恒定重力场中的水平抛射", approximations=("忽略空气阻力", "发射点与落地点采用同一惯性系"), examples=({"initial_velocity": 10, "height": 5, "gravity": 9.8},)),
    "projectile_angled": _law(
        "projectile_angled",
        output_units={"max_height": "m", "range": "m", "flight_time": "s", "vx": "m/s", "vy": "m/s", "position_x": "m"},
        groups=(("initial_velocity", "angle"),),
        state_inputs=(StateMapping("initial_velocity", ("velocity",), "absolute"), StateMapping("gravity", ("gravity",))),
        state_outputs=(StateMapping("vx", ("vx",)), StateMapping("vy", ("vy",)), StateMapping("position_x", ("position_x",)), StateMapping("flight_time", ("time",))),
        postconditions=(CheckDefinition("nonnegative_flight", "nonnegative_time", "飞行时间不得为负"),),
        domain_constraints=(DomainConstraint("speed_nonnegative", "initial_velocity", "ge", (0,), "初速度大小不得为负"), DomainConstraint("launch_angle", "angle", "between_inclusive", (0, 90), "标准斜抛角度必须在 0..90 度"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        domain="同高度起落、恒定重力场中的二维抛射", approximations=("忽略空气阻力", "起点和终点等高"), examples=({"initial_velocity": 10, "angle": 45, "gravity": 9.8},)),
    "uniform_acceleration": _law(
        "uniform_acceleration", output_units={"final_velocity": "m/s", "displacement": "m"},
        groups=(("initial_velocity", "acceleration", "time"), ("initial_velocity", "final_velocity", "time"), ("initial_velocity", "final_velocity", "acceleration")),
        state_inputs=(StateMapping("initial_velocity", ("velocity",)), StateMapping("acceleration", ("acceleration",)), StateMapping("time", ("time",))),
        state_outputs=(StateMapping("final_velocity", ("velocity",)), StateMapping("displacement", ("position",))),
        postconditions=(CheckDefinition("kinematic_identity", "uniform_acceleration_identity", "输出必须满足匀加速运动恒等式"),),
        domain_constraints=(DomainConstraint("time_nonnegative", "time", "ge", (0,), "时间不得为负"),),
        domain="一维恒加速度运动", approximations=("选定时间段内加速度恒定",), examples=({"initial_velocity": 2, "acceleration": 3, "time": 4},)),
    "can_push": _law(
        "can_push", output_units={"can_push": "", "acceleration": "m/s²", "max_friction": "N", "kinetic_friction": "N", "deficit": "N"},
        groups=(("object_mass", "friction_coeff", "applied_force"),),
        state_inputs=(StateMapping("object_mass", ("mass", "object_mass")), StateMapping("friction_coeff", ("friction_coeff",)), StateMapping("applied_force", ("applied_force",)), StateMapping("gravity", ("gravity",))),
        preconditions=(ConditionDefinition("horizontal_surface_only", "no_slope", "can_push 仅适用于水平面"),),
        postconditions=(CheckDefinition("push_force_balance", "can_push_balance", "推动判断必须满足摩擦力和合力约束"),),
        domain_constraints=(DomainConstraint("mass_positive", "object_mass", "gt", (0,), "物体质量必须为正"), DomainConstraint("friction_nonnegative", "friction_coeff", "ge", (0,), "摩擦系数不得为负"), DomainConstraint("force_nonnegative", "applied_force", "ge", (0,), "施加力大小不得为负"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        object_types={"generic", "rigid_body", "person"}, domain="水平刚性表面上的静摩擦推动判定", approximations=("接触面水平", "摩擦系数恒定", "物体视为质点"), examples=({"object_mass": 10, "friction_coeff": 0.3, "applied_force": 100, "gravity": 9.8},)),
    "inclined_plane": _law(
        "inclined_plane", output_units={"state": "", "acceleration": "m/s²", "direction": "", "net_force": "N", "friction_force": "N", "normal_force": "N"},
        groups=(("mass", "angle"),),
        state_inputs=(StateMapping("mass", ("mass",)), StateMapping("angle", ("angle", "slope_angle")), StateMapping("friction_coeff", ("friction_coeff",)), StateMapping("applied_force", ("applied_force",)), StateMapping("gravity", ("gravity",))),
        state_outputs=(StateMapping("acceleration", ("acceleration",)), StateMapping("net_force", ("net_force",))),
        preconditions=(ConditionDefinition("slope_required", "has_slope", "inclined_plane 要求非零斜面角度"),),
        postconditions=(CheckDefinition("incline_newton", "inclined_plane_identity", "斜面输出必须满足 F=ma"),),
        domain_constraints=(DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"), DomainConstraint("slope_angle", "angle", "between_exclusive", (0, 90), "斜面角度必须在 0..90 度之间"), DomainConstraint("friction_nonnegative", "friction_coeff", "ge", (0,), "摩擦系数不得为负"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        object_types={"generic", "rigid_body", "person"}, domain="固定直斜面上的一维受力与运动", approximations=("斜面刚性且角度恒定", "忽略滚动和空气阻力"), examples=({"mass": 1, "angle": 30, "friction_coeff": 0, "gravity": 9.8},)),
    "kinetic_energy": _law(
        "kinetic_energy", output_units={"kinetic_energy": "J", "mass": "kg", "velocity": "m/s"},
        groups=(("mass", "velocity"), ("velocity", "kinetic_energy"), ("mass", "kinetic_energy")),
        state_inputs=(
            StateMapping("mass", ("mass",)),
            StateMapping("velocity", ("velocity", "speed"), "absolute"),
            StateMapping("velocity", ("vx", "vy"), "magnitude_2d"),
            StateMapping("kinetic_energy", ("kinetic_energy",)),
        ),
        postconditions=(CheckDefinition("kinetic_identity", "kinetic_energy_identity", "输出必须满足 KE=½mv²"),),
        domain_constraints=(DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"), DomainConstraint("energy_nonnegative", "kinetic_energy", "ge", (0,), "动能不得为负")),
        object_types={"generic", "rigid_body", "person", "system"}, domain="非相对论经典力学中的平动动能", approximations=("速度远低于光速", "质量恒定"), examples=({"mass": 2, "velocity": 3},)),
    "potential_energy": _law(
        "potential_energy", output_units={"potential_energy": "J", "mass": "kg", "height": "m"},
        groups=(("mass", "height"), ("height", "potential_energy"), ("mass", "potential_energy")),
        state_inputs=(StateMapping("mass", ("mass",)), StateMapping("height", ("height", "position_y")), StateMapping("gravity", ("gravity",)), StateMapping("potential_energy", ("potential_energy",))),
        postconditions=(CheckDefinition("potential_identity", "potential_energy_identity", "输出必须满足 PE=mgh"),),
        domain_constraints=(DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        object_types={"generic", "rigid_body", "person", "system"}, domain="近地恒定重力场、选定零势能面的重力势能", approximations=("重力加速度恒定", "高度相对地球半径很小"), examples=({"mass": 2, "height": 3, "gravity": 9.8},)),
    "collision": _law(
        "collision", output_units={"p_before": "kg·m/s", "p_after": "kg·m/s", "KE_before": "J", "KE_after": "J", "delta_KE": "J", "v1f": "m/s", "v2f": "m/s", "v_final": "m/s", "energy_loss_percent": ""},
        groups=(("mass1", "velocity1_before", "mass2", "velocity2_before"),),
        state_inputs=(StateMapping("mass1", ("mass1",)), StateMapping("velocity1_before", ("velocity1_before",)), StateMapping("mass2", ("mass2",)), StateMapping("velocity2_before", ("velocity2_before",))),
        state_outputs=(StateMapping("v1f", ("v1f",)), StateMapping("v2f", ("v2f",)), StateMapping("v_final", ("velocity",))),
        postconditions=(CheckDefinition("momentum_conservation", "collision_momentum", "孤立系统碰撞必须满足动量守恒"), CheckDefinition("collision_energy_class", "collision_energy", "碰撞后的动能变化必须符合碰撞类型")),
        domain_constraints=(DomainConstraint("mass1_positive", "mass1", "gt", (0,), "物体1质量必须为正"), DomainConstraint("mass2_positive", "mass2", "gt", (0,), "物体2质量必须为正"), DomainConstraint("collision_type", "collision_type", "in", ("elastic", "inelastic", "explosion"), "碰撞类型必须是 elastic/inelastic/explosion")),
        object_types={"generic", "system"}, domain="一维孤立双物体碰撞或爆炸", approximations=("外力冲量可忽略", "物体内部结构不显式模拟"), examples=({"mass1": 1, "velocity1_before": 10, "mass2": 1, "velocity2_before": 0, "collision_type": "elastic"},)),
    "shm_displacement": _law(
        "shm_displacement", output_units={"displacement": "m", "velocity": "m/s", "acceleration": "m/s²", "period": "s", "angular_frequency": "rad/s"},
        groups=(("amplitude", "angular_frequency", "time"),),
        state_inputs=(StateMapping("amplitude", ("amplitude",)), StateMapping("angular_frequency", ("angular_frequency",)), StateMapping("time", ("time",)), StateMapping("phase", ("phase",)), StateMapping("spring_constant", ("spring_constant",)), StateMapping("mass", ("mass",))),
        state_outputs=(StateMapping("displacement", ("displacement",)), StateMapping("velocity", ("velocity",)), StateMapping("acceleration", ("acceleration",)), StateMapping("period", ("period",)), StateMapping("angular_frequency", ("angular_frequency",))),
        postconditions=(CheckDefinition("shm_identity", "shm_identity", "简谐运动输出必须满足解析恒等式"),),
        domain_constraints=(DomainConstraint("amplitude_nonnegative", "amplitude", "ge", (0,), "振幅不得为负"), DomainConstraint("frequency_positive", "angular_frequency", "gt", (0,), "角频率必须为正"), DomainConstraint("time_nonnegative", "time", "ge", (0,), "时间不得为负"), DomainConstraint("spring_positive", "spring_constant", "gt", (0,), "劲度系数必须为正"), DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正")),
        object_types={"generic", "rigid_body", "spring", "system"}, domain="线性回复力、无阻尼的一维简谐运动", approximations=("回复力与位移成正比", "无阻尼", "参数恒定"), examples=({"amplitude": 1, "angular_frequency": 2, "time": 0.5, "phase": 0},)),
    "newton_second_law": _law(
        "newton_second_law", output_units={"force": "N", "mass": "kg", "acceleration": "m/s²"},
        groups=(("force", "mass"), ("mass", "acceleration"), ("force", "acceleration")),
        state_inputs=(StateMapping("force", ("force", "net_force")), StateMapping("mass", ("mass",)), StateMapping("acceleration", ("acceleration",))),
        state_outputs=(StateMapping("force", ("force",)), StateMapping("acceleration", ("acceleration",))),
        postconditions=(CheckDefinition("newton_identity", "newton_second_identity", "输出必须满足 F=ma"),),
        domain_constraints=(DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),),
        object_types={"generic", "rigid_body", "person", "system"}, domain="惯性参考系中的恒质量物体平动", approximations=("质量恒定", "采用经典力学惯性系"), examples=({"force": 10, "mass": 2},)),
    "friction_force": _law(
        "friction_force", output_units={"friction_force": "N", "normal_force": "N"},
        groups=(("friction_coeff", "normal_force"), ("friction_coeff", "mass")),
        state_inputs=(StateMapping("friction_coeff", ("friction_coeff",)), StateMapping("normal_force", ("normal_force",)), StateMapping("mass", ("mass",)), StateMapping("gravity", ("gravity",))),
        state_outputs=(StateMapping("friction_force", ("friction_force",)), StateMapping("normal_force", ("normal_force",))),
        postconditions=(CheckDefinition("friction_identity", "friction_identity", "输出必须满足 f=μN"),),
        domain_constraints=(DomainConstraint("friction_nonnegative", "friction_coeff", "ge", (0,), "摩擦系数不得为负"), DomainConstraint("normal_nonnegative", "normal_force", "ge", (0,), "法向力不得为负"), DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正")),
        object_types={"generic", "rigid_body", "person", "surface", "system"}, domain="库仑干摩擦近似下的摩擦力大小", approximations=("摩擦系数恒定", "不区分速度相关效应"), examples=({"friction_coeff": 0.3, "mass": 10, "gravity": 9.8},)),
    "hooke_law": _law(
        "hooke_law", output_units={"force": "N", "displacement": "m", "displacement_cm": "", "spring_constant": "N/m", "elastic_potential_energy": "J"},
        groups=(("spring_constant", "displacement"), ("spring_constant", "force"), ("force", "displacement"), ("mass", "displacement"), ("mass", "spring_constant"), ("original_length", "stretched_length", "spring_constant"), ("original_length", "stretched_length", "force"), ("original_length", "stretched_length", "mass")),
        state_inputs=(StateMapping("spring_constant", ("spring_constant",)), StateMapping("displacement", ("displacement",)), StateMapping("force", ("force",)), StateMapping("mass", ("mass",)), StateMapping("gravity", ("gravity",)), StateMapping("original_length", ("original_length",)), StateMapping("stretched_length", ("stretched_length",))),
        state_outputs=(StateMapping("displacement", ("displacement",)),),
        postconditions=(CheckDefinition("hooke_identity", "hooke_identity", "输出必须满足 F=kx"),),
        domain_constraints=(DomainConstraint("spring_positive", "spring_constant", "gt", (0,), "劲度系数必须为正"), DomainConstraint("displacement_nonnegative", "displacement", "ge", (0,), "形变量大小不得为负"), DomainConstraint("force_nonnegative", "force", "ge", (0,), "弹力大小不得为负"), DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"), DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"), DomainConstraint("original_length_nonnegative", "original_length", "ge", (0,), "原长不得为负"), DomainConstraint("stretched_length_nonnegative", "stretched_length", "ge", (0,), "长度不得为负")),
        object_types={"generic", "rigid_body", "spring", "system"}, domain="线性弹性限度内的一维弹簧", approximations=("弹簧质量忽略", "形变处于线性弹性区"), examples=({"spring_constant": 100, "displacement": 0.1},)),
}


LAW_REGISTRY.update({
    "work_done": _formula_law(
        "work_done",
        groups=(("force", "displacement"), ("work", "displacement"), ("work", "force")),
        domain_constraints=(
            DomainConstraint("force_nonnegative", "force", "ge", (0,), "力的大小不得为负"),
            DomainConstraint("displacement_nonnegative", "displacement", "ge", (0,), "位移大小不得为负"),
            DomainConstraint("angle_range", "angle", "between_inclusive", (0, 180), "夹角必须在 0..180 度"),
        ),
        domain="恒力作用下沿直线路径的机械功",
        approximations=("力的大小和方向在位移期间恒定", "位移用路径方向上的标量大小表示"),
        example={"force": 10, "displacement": 2, "angle": 0},
    ),
    "momentum_impulse": _formula_law(
        "momentum_impulse",
        groups=(
            ("mass", "velocity"),
            ("mass", "initial_velocity", "final_velocity"),
            ("force", "time"),
        ),
        derived_outputs={
            "momentum": "kg·m/s",
            "momentum_change": "kg·m/s",
            "impulse": "kg·m/s",
        },
        aliases={
            "velocity": ("velocity",),
            "initial_velocity": ("initial_velocity", "velocity"),
            "final_velocity": ("final_velocity", "velocity"),
        },
        domain_constraints=(
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
            DomainConstraint("time_positive", "time", "gt", (0,), "作用时间必须为正"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="经典力学质点的动量与恒定平均力冲量",
        approximations=("质量恒定", "作用时间内使用平均合力"),
        example={"mass": 1, "initial_velocity": 0, "final_velocity": 10, "time": 2},
    ),
    "buoyancy": _formula_law(
        "buoyancy",
        groups=(
            ("fluid_density", "displaced_volume"),
            ("fluid_density", "object_mass", "object_density"),
        ),
        derived_outputs={"buoyancy": "N", "state": "", "gravity_force": "N"},
        aliases={"object_mass": ("object_mass", "mass"), "buoyancy": ("buoyancy",)},
        domain_constraints=(
            DomainConstraint("fluid_density_positive", "fluid_density", "gt", (0,), "流体密度必须为正"),
            DomainConstraint("volume_nonnegative", "displaced_volume", "ge", (0,), "排开体积不得为负"),
            DomainConstraint("mass_positive", "object_mass", "gt", (0,), "物体质量必须为正"),
            DomainConstraint("object_density_positive", "object_density", "gt", (0,), "物体密度必须为正"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
        ),
        object_types=FLUID_TYPES,
        domain="静止、均匀密度流体中的阿基米德浮力",
        approximations=("流体密度均匀", "忽略表面张力和流体动力效应"),
        example={"fluid_density": 1000, "displaced_volume": 0.001, "object_mass": 0.5},
    ),
    "circular_motion": _formula_law(
        "circular_motion",
        groups=(
            ("mass", "radius", "velocity"),
            ("mass", "radius", "angular_velocity"),
            ("mass", "radius", "period"),
            ("centripetal_force", "mass", "radius"),
            ("centripetal_force", "mass", "velocity"),
        ),
        derived_outputs={"centripetal_acceleration": "m/s²", "rpm": ""},
        domain_constraints=(
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
            DomainConstraint("radius_positive", "radius", "gt", (0,), "圆周半径必须为正"),
            DomainConstraint("speed_nonnegative", "velocity", "ge", (0,), "线速度大小不得为负"),
            DomainConstraint("angular_speed_positive", "angular_velocity", "gt", (0,), "角速度必须为正"),
            DomainConstraint("period_positive", "period", "gt", (0,), "周期必须为正"),
            DomainConstraint("force_nonnegative", "centripetal_force", "ge", (0,), "向心力大小不得为负"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="固定半径、匀速率的经典圆周运动",
        approximations=("半径恒定", "物体视为质点", "向心力取径向合力大小"),
        example={"mass": 1, "radius": 2, "velocity": 3},
    ),
    "spring_launch": _formula_law(
        "spring_launch",
        groups=(
            ("spring_constant", "compression", "mass"),
            ("elastic_potential_energy", "mass"),
        ),
        derived_outputs={
            "velocity": "m/s",
            "equivalent_height": "m",
            "spring_force": "N",
        },
        aliases={"compression": ("compression", "displacement"), "velocity": ("velocity",)},
        domain_constraints=(
            DomainConstraint("spring_positive", "spring_constant", "gt", (0,), "劲度系数必须为正"),
            DomainConstraint("compression_nonnegative", "compression", "ge", (0,), "压缩量不得为负"),
            DomainConstraint("mass_positive", "mass", "gt", (0,), "弹丸质量必须为正"),
            DomainConstraint("energy_nonnegative", "elastic_potential_energy", "ge", (0,), "弹性势能不得为负"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="线性弹簧完全释放并把弹性势能转为弹丸平动动能",
        approximations=("忽略弹簧质量", "忽略摩擦与空气阻力", "能量完全转化"),
        example={"spring_constant": 200, "compression": 0.5, "mass": 0.5},
    ),
    "universal_gravitation": _formula_law(
        "universal_gravitation",
        groups=(
            ("mass1", "mass2", "distance"),
            ("mass1", "distance", "orbital_velocity"),
            ("mass1", "distance", "orbital_period"),
            ("force", "mass1", "mass2"),
        ),
        derived_outputs={"gravitational_force": "N", "centripetal_force": "N"},
        domain_constraints=(
            DomainConstraint("mass1_positive", "mass1", "gt", (0,), "天体1质量必须为正"),
            DomainConstraint("mass2_positive", "mass2", "gt", (0,), "天体2质量必须为正"),
            DomainConstraint("distance_positive", "distance", "gt", (0,), "质心距离必须为正"),
            DomainConstraint("force_positive", "force", "gt", (0,), "万有引力大小必须为正"),
            DomainConstraint("orbital_speed_positive", "orbital_velocity", "gt", (0,), "轨道速度必须为正"),
            DomainConstraint("orbital_period_positive", "orbital_period", "gt", (0,), "轨道周期必须为正"),
        ),
        object_types=CELESTIAL_TYPES,
        domain="经典牛顿引力和二体圆轨道近似",
        approximations=("天体视为质点或球对称体", "圆轨道分支忽略其他天体摄动", "采用经典非相对论引力"),
        example={"mass1": 5.97e24, "mass2": 1, "distance": 6.37e6},
    ),
    "simple_pendulum": _formula_law(
        "simple_pendulum",
        groups=(("length",), ("period",)),
        derived_outputs={
            "frequency": "Hz",
            "theoretical_period": "s",
            "given_period": "s",
            "deviation_percent": "",
            "length_cm": "",
            "max_height": "m",
            "max_velocity": "m/s",
            "max_kinetic_energy": "J",
            "max_potential_energy": "J",
        },
        aliases={"length": ("length",), "period": ("period",)},
        domain_constraints=(
            DomainConstraint("length_positive", "length", "gt", (0,), "摆长必须为正"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
            DomainConstraint("period_positive", "period", "gt", (0,), "周期必须为正"),
            DomainConstraint("mass_positive", "mass", "gt", (0,), "摆锤质量必须为正"),
            DomainConstraint("small_angle", "amplitude_angle", "between_inclusive", (0, 15), "小角度近似要求摆角在 0..15 度"),
        ),
        object_types=frozenset({"generic", "rigid_body", "person", "system"}),
        domain="均匀重力场中的小角度理想单摆",
        approximations=("摆角不超过 15 度", "摆线无质量且不可伸长", "忽略阻尼"),
        example={"length": 1, "gravity": 9.8},
    ),
    "work_energy": _formula_law(
        "work_energy",
        groups=(
            ("mass", "velocity1", "height1", "height2"),
            ("mass", "velocity1", "height1", "velocity2"),
            ("mass", "velocity1", "velocity2", "resistance_force"),
            ("mass", "height1", "height2", "resistance_force"),
            ("mass", "velocity1", "height1", "velocity2", "height2"),
        ),
        derived_outputs={
            "velocity": "m/s",
            "average_resistance_force": "N",
            "KE1": "J", "KE2": "J", "PE1": "J", "PE2": "J",
            "E1": "J", "E2": "J", "delta_E": "J", "delta_PE": "J",
            "h2": "m", "reachable": "",
        },
        aliases={
            "velocity1": ("velocity1", "initial_velocity", "velocity"),
            "velocity2": ("velocity2", "final_velocity"),
            "height1": ("height1", "position_y"),
            "height2": ("height2",),
            "velocity": ("velocity",),
        },
        domain_constraints=(
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
            DomainConstraint("friction_nonnegative", "friction_coeff", "ge", (0,), "摩擦系数不得为负"),
            DomainConstraint("slope_angle", "slope_angle", "between_inclusive", (0, 90), "斜面角度必须在 0..90 度"),
            DomainConstraint("distance_nonnegative", "distance", "ge", (0,), "位移大小不得为负"),
            DomainConstraint("resistance_nonnegative", "resistance_force", "ge", (0,), "阻力大小不得为负"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="经典力学中重力、外力与摩擦参与的功能关系",
        approximations=("质量恒定", "重力加速度恒定", "摩擦与阻力使用路径平均值"),
        example={"mass": 1, "velocity1": 0, "height1": 10, "height2": 0},
    ),
    "pressure": _formula_law(
        "pressure",
        groups=(
            ("force", "area"), ("pressure", "area"), ("pressure", "force"),
            ("mass", "area"), ("force", "length", "width"), ("mass", "length", "width"),
        ),
        derived_outputs={"area_cm2": "m²", "atm_ratio": ""},
        domain_constraints=(
            DomainConstraint("force_nonnegative", "force", "ge", (0,), "压力大小不得为负"),
            DomainConstraint("area_positive", "area", "gt", (0,), "受力面积必须为正"),
            DomainConstraint("pressure_nonnegative", "pressure", "ge", (0,), "压强不得为负"),
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
            DomainConstraint("length_positive", "length", "gt", (0,), "接触面长度必须为正"),
            DomainConstraint("width_positive", "width", "gt", (0,), "接触面宽度必须为正"),
        ),
        object_types=frozenset({"generic", "rigid_body", "person", "surface", "container", "system"}),
        domain="静态法向压力均匀分布在给定接触面积上的平均压强",
        approximations=("压力在接触面上取平均值", "力垂直于接触面"),
        example={"force": 100, "area": 0.1},
    ),
    "power": _formula_law(
        "power",
        groups=(
            ("work", "time"), ("power", "time"), ("power", "work"),
            ("force", "velocity"), ("power", "velocity"), ("power", "force"),
        ),
        domain_constraints=(
            DomainConstraint("time_positive", "time", "gt", (0,), "时间必须为正"),
            DomainConstraint("efficiency_range", "efficiency", "between_inclusive", (0, 1), "效率必须在 0..1"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="恒定平均机械功率或力与同方向速度的瞬时功率",
        approximations=("时间区间内使用平均功率", "P=Fv 分支取力与速度同方向"),
        example={"work": 100, "time": 10},
    ),
})


LAW_REGISTRY.update({
    "lever_torque": _formula_law(
        "lever_torque",
        groups=(
            ("force1", "arm1", "force2"),
            ("force1", "arm1", "arm2"),
            ("force1", "force2", "arm2"),
            ("arm1", "force2", "arm2"),
            ("mass1", "arm1", "force2"),
            ("force1", "arm1", "mass2"),
            ("mass1", "arm1", "mass2", "arm2"),
        ),
        derived_outputs={"torque1": "N·m", "torque2": "N·m"},
        domain_constraints=(
            DomainConstraint("force1_nonnegative", "force1", "ge", (0,), "动力大小不得为负"),
            DomainConstraint("force2_nonnegative", "force2", "ge", (0,), "阻力大小不得为负"),
            DomainConstraint("arm1_positive", "arm1", "gt", (0,), "动力臂必须为正"),
            DomainConstraint("arm2_positive", "arm2", "gt", (0,), "阻力臂必须为正"),
            DomainConstraint("mass1_positive", "mass1", "gt", (0,), "质量1必须为正"),
            DomainConstraint("mass2_positive", "mass2", "gt", (0,), "质量2必须为正"),
            DomainConstraint("gravity_positive", "gravity", "gt", (0,), "重力加速度必须为正"),
            DomainConstraint("advantage_positive", "mechanical_advantage", "gt", (0,), "机械优势必须为正"),
        ),
        object_types=MECHANICAL_TYPES,
        domain="静力平衡下的理想刚性杠杆",
        approximations=("杠杆刚性且质量忽略", "支点无摩擦", "力垂直作用于力臂"),
        example={"force1": 10, "arm1": 2, "force2": 20, "arm2": 1},
    ),
    "density": _formula_law(
        "density",
        groups=(("mass", "volume"), ("density", "volume"), ("density", "mass")),
        domain_constraints=(
            DomainConstraint("density_positive", "density", "gt", (0,), "密度必须为正"),
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
            DomainConstraint("volume_positive", "volume", "gt", (0,), "体积必须为正"),
        ),
        object_types=frozenset({"generic", "rigid_body", "fluid", "gas", "thermal_body", "container", "system"}),
        domain="均匀物质或采用平均值的质量体积密度",
        approximations=("密度在所取样本内均匀或使用平均密度",),
        example={"mass": 2, "volume": 0.001},
    ),
    "heat_capacity": _formula_law(
        "heat_capacity",
        groups=(
            ("specific_heat", "mass", "temp_change"),
            ("heat", "mass", "temp_change"),
            ("heat", "specific_heat", "temp_change"),
            ("heat", "specific_heat", "mass"),
            ("specific_heat", "mass", "temp_initial", "temp_final"),
            ("heat", "mass", "temp_initial", "temp_final"),
            ("heat", "specific_heat", "temp_initial", "temp_final"),
        ),
        aliases={
            "mass": ("mass",),
            "temp_initial": ("temp_initial", "temperature"),
            "temp_final": ("temp_final", "temperature"),
        },
        domain_constraints=(
            DomainConstraint("specific_heat_positive", "specific_heat", "gt", (0,), "比热容必须为正"),
            DomainConstraint("mass_positive", "mass", "gt", (0,), "质量必须为正"),
        ),
        object_types=THERMAL_TYPES,
        domain="无相变、比热容恒定物体的显热交换",
        approximations=("温度区间内比热容恒定", "忽略相变与化学反应", "物体内部温度均匀"),
        example={"specific_heat": 4200, "mass": 2, "temp_change": 5},
    ),
    "ideal_gas": _formula_law(
        "ideal_gas",
        groups=(
            ("pressure", "volume", "moles"),
            ("pressure", "volume", "temperature"),
            ("pressure", "moles", "temperature"),
            ("volume", "moles", "temperature"),
            ("pressure", "volume", "temperature", "pressure2", "volume2"),
            ("pressure", "volume", "temperature", "pressure2", "temperature2"),
            ("pressure", "volume", "temperature", "volume2", "temperature2"),
        ),
        domain_constraints=(
            DomainConstraint("pressure_positive", "pressure", "gt", (0,), "压强必须为正"),
            DomainConstraint("volume_positive", "volume", "gt", (0,), "体积必须为正"),
            DomainConstraint("moles_positive", "moles", "gt", (0,), "物质的量必须为正"),
            DomainConstraint("temperature_positive", "temperature", "gt", (0,), "热力学温度必须为正"),
            DomainConstraint("pressure2_positive", "pressure2", "gt", (0,), "状态2压强必须为正"),
            DomainConstraint("volume2_positive", "volume2", "gt", (0,), "状态2体积必须为正"),
            DomainConstraint("temperature2_positive", "temperature2", "gt", (0,), "状态2热力学温度必须为正"),
        ),
        object_types=GAS_TYPES,
        domain="低密度、远离凝结和强相互作用区的理想气体",
        approximations=("分子体积忽略", "分子间作用力忽略", "采用平衡态热力学量"),
        example={"pressure": 101325, "volume": 0.024, "moles": 1},
    ),
    "coulomb_law": _formula_law(
        "coulomb_law",
        groups=(("charge1", "charge2", "distance"), ("force", "charge1", "charge2")),
        domain_constraints=(
            DomainConstraint("distance_positive", "distance", "gt", (0,), "电荷间距必须为正"),
            DomainConstraint("force_nonnegative", "force", "ge", (0,), "库仑力大小不得为负"),
        ),
        object_types=frozenset({"generic", "rigid_body", "circuit", "system"}),
        domain="真空中静止点电荷之间的库仑力",
        approximations=("电荷视为点电荷", "介质取真空", "忽略辐射和相对论效应"),
        example={"charge1": 1e-6, "charge2": 2e-6, "distance": 0.1},
    ),
    "ohm_law": _formula_law(
        "ohm_law",
        groups=(("voltage", "current"), ("voltage", "resistance"), ("current", "resistance")),
        domain_constraints=(
            DomainConstraint("resistance_positive", "resistance", "gt", (0,), "电阻必须为正"),
        ),
        object_types=CIRCUIT_TYPES,
        domain="温度与材料状态稳定的线性欧姆元件",
        approximations=("元件电阻恒定", "采用集总参数直流模型"),
        example={"voltage": 12, "resistance": 4},
    ),
    "electric_power": _formula_law(
        "electric_power",
        groups=(("voltage", "current"), ("current", "resistance"), ("voltage", "resistance")),
        derived_outputs={"energy": "J"},
        domain_constraints=(
            DomainConstraint("resistance_positive", "resistance", "gt", (0,), "电阻必须为正"),
            DomainConstraint("time_nonnegative", "time", "ge", (0,), "通电时间不得为负"),
        ),
        object_types=CIRCUIT_TYPES,
        domain="直流稳态线性电路元件的功率与电能",
        approximations=("电压和电流在计算时间内恒定", "元件满足欧姆定律"),
        example={"voltage": 12, "current": 2},
    ),
    "capacitor_energy": _formula_law(
        "capacitor_energy",
        groups=(("capacitance", "voltage"), ("capacitance", "charge"), ("voltage", "charge")),
        derived_outputs={"energy": "J"},
        domain_constraints=(
            DomainConstraint("capacitance_positive", "capacitance", "gt", (0,), "电容必须为正"),
        ),
        object_types=CIRCUIT_TYPES,
        domain="线性理想电容器的静电储能",
        approximations=("电容值恒定", "忽略漏电、等效串联电阻和边缘场"),
        example={"capacitance": 1e-6, "voltage": 10},
    ),
    "circuit_resistance": _formula_law(
        "circuit_resistance",
        groups=(("R1", "R2"),),
        derived_outputs={"equivalent_resistance": "Ω", "resistor_count": ""},
        aliases={"equivalent_resistance": ("equivalent_resistance", "resistance")},
        domain_constraints=(
            DomainConstraint("circuit_type", "circuit_type", "in", ("series", "parallel"), "连接方式必须是 series 或 parallel"),
            DomainConstraint("R1_positive", "R1", "gt", (0,), "R1 必须为正"),
            DomainConstraint("R2_positive", "R2", "gt", (0,), "R2 必须为正"),
            DomainConstraint("R3_positive", "R3", "gt", (0,), "R3 必须为正"),
            DomainConstraint("R4_positive", "R4", "gt", (0,), "R4 必须为正"),
            DomainConstraint("R5_positive", "R5", "gt", (0,), "R5 必须为正"),
        ),
        object_types=CIRCUIT_TYPES,
        domain="纯串联或纯并联的理想电阻网络",
        approximations=("导线电阻忽略", "电阻值恒定", "网络必须能整体归类为纯串联或纯并联"),
        example={"circuit_type": "series", "R1": 10, "R2": 20},
    ),
    "shm_period": _formula_law(
        "shm_period",
        groups=(
            ("mass", "spring_constant"),
            ("period", "mass"),
            ("period", "spring_constant"),
            ("frequency", "mass"),
            ("frequency", "spring_constant"),
        ),
        aliases={"spring_constant": ("spring_constant",), "period": ("period",)},
        domain_constraints=(
            DomainConstraint("mass_positive", "mass", "gt", (0,), "振子质量必须为正"),
            DomainConstraint("spring_positive", "spring_constant", "gt", (0,), "劲度系数必须为正"),
            DomainConstraint("period_positive", "period", "gt", (0,), "周期必须为正"),
            DomainConstraint("frequency_positive", "frequency", "gt", (0,), "频率必须为正"),
        ),
        object_types=frozenset({"generic", "rigid_body", "spring", "system"}),
        domain="无阻尼线性弹簧振子的固有周期",
        approximations=("弹簧质量忽略", "形变在线性弹性区", "无阻尼"),
        example={"mass": 1, "spring_constant": 100},
    ),
    "momentum_conservation": _formula_law(
        "momentum_conservation",
        groups=(
            ("mass1", "velocity1_before"),
            ("system_momentum",),
            ("mass1", "velocity1_before", "mass2", "velocity2_before", "velocity1_after"),
            ("mass1", "velocity1_before", "mass2", "velocity2_before", "velocity2_after"),
        ),
        derived_outputs={
            "p_before": "kg·m/s",
            "p_after": "kg·m/s",
            "delta_KE": "J",
            "momentum_conserved": "",
        },
        domain_constraints=(
            DomainConstraint("mass1_positive", "mass1", "gt", (0,), "物体1质量必须为正"),
            DomainConstraint("mass2_positive", "mass2", "gt", (0,), "物体2质量必须为正"),
        ),
        object_types=frozenset({"generic", "rigid_body", "person", "system"}),
        domain="外力冲量可忽略的经典多物体系统动量守恒",
        approximations=("系统在所选时间区间内近似孤立", "质量恒定", "采用一维有符号速度"),
        example={
            "mass1": 1, "velocity1_before": 10,
            "mass2": 1, "velocity2_before": 0,
            "velocity1_after": 0,
        },
    ),
})


def get_law(name: str) -> LawDefinition | None:
    return LAW_REGISTRY.get(name)


def resolve_state_inputs(law: LawDefinition, params: dict[str, Any], state, object_id: str) -> list[dict[str, Any]]:
    """只从明确目标对象取值；绝不扫描无绑定的其他对象。"""
    fills = []
    for mapping in law.state_inputs:
        if params.get(mapping.parameter) is not None:
            continue
        if mapping.transform == "magnitude_2d":
            if len(mapping.properties) != 2 or state is None:
                continue
            components = [state.get(object_id, prop) for prop in mapping.properties]
            if not all(
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                for value in components
            ):
                continue
            value = math.hypot(*components)
            params[mapping.parameter] = value
            paths = [
                f"world.objects.{object_id}.properties.{prop}"
                for prop in mapping.properties
            ]
            fills.append({
                "parameter": mapping.parameter,
                "object_id": object_id,
                "property_path": " + ".join(paths),
                "property_paths": paths,
                "transform": "magnitude_2d",
                "value": value,
            })
            continue
        for prop in mapping.properties:
            value = state.get(object_id, prop) if state is not None else None
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                value = abs(value) if mapping.transform == "absolute" else value
                params[mapping.parameter] = value
                fills.append({"parameter": mapping.parameter, "object_id": object_id,
                              "property_path": f"world.objects.{object_id}.properties.{prop}", "value": value})
                break
    return fills


def apply_state_outputs(law: LawDefinition, result: dict[str, Any], state, object_id: str) -> list[dict[str, Any]]:
    """按规律声明把公式局部输出写入世界属性，不依赖公式名硬编码。"""
    writes = []
    for mapping in law.state_outputs:
        value = result.get(mapping.parameter)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            continue
        target = mapping.properties[0]
        state.update_from_result(law.law_id, {target: value}, state_outputs=[target],
                                 obj_name=object_id, persistent=True)
        writes.append({"output": mapping.parameter, "object_id": object_id,
                       "property_path": f"world.objects.{object_id}.properties.{target}", "value": value})
    return writes


def evaluate_conditions(law: LawDefinition, params: dict[str, Any], state, object_id: str) -> list[dict[str, Any]]:
    velocity_values = [params.get("initial_velocity")]
    if state is not None:
        velocity_values += [state.get(object_id, "velocity"), state.get(object_id, "vx"), state.get(object_id, "vy")]
    angle_values = [params.get("angle"), params.get("slope_angle")]
    if state is not None:
        angle_values += [state.get(object_id, "angle"), state.get(object_id, "slope_angle")]
    named_slope = state is not None and any(
        any(token in name.lower() for token in ("slope", "incline", "ramp"))
        for name in state.get_object_names()
    )
    has_slope = named_slope or any(isinstance(v, (int, float)) and abs(v) > 1e-12 for v in angle_values)
    predicates = {
        "no_nonzero_velocity": lambda: not any(isinstance(v, (int, float)) and abs(v) > 1e-12 for v in velocity_values),
        "no_slope": lambda: not has_slope,
        "has_slope": lambda: has_slope,
    }
    issues = []
    for condition in (*law.preconditions, *law.exclusions):
        predicate = predicates.get(condition.predicate)
        if predicate is None or not predicate():
            issues.append({"stage": "preconditions", "code": condition.id, "message": condition.message})
    return issues


def evaluate_domain_constraints(law: LawDefinition, params: dict[str, Any]) -> list[dict[str, Any]]:
    operators = {
        "gt": lambda value, limits: value > limits[0],
        "ge": lambda value, limits: value >= limits[0],
        "lt": lambda value, limits: value < limits[0],
        "le": lambda value, limits: value <= limits[0],
        "between_inclusive": lambda value, limits: limits[0] <= value <= limits[1],
        "between_exclusive": lambda value, limits: limits[0] < value < limits[1],
        "in": lambda value, limits: value in limits,
    }
    issues = []
    for constraint in law.domain_constraints:
        value = params.get(constraint.parameter)
        if value is None:
            continue
        predicate = operators.get(constraint.operator)
        numeric_operator = constraint.operator != "in"
        valid_type = (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)) if numeric_operator else True
        if predicate is None or not valid_type or not predicate(value, constraint.values):
            message = f"{constraint.message}（实际值: {value}）"
            issues.append({"stage": "applicability", "code": constraint.id,
                           "parameter": constraint.parameter, "value": value,
                           "message": message})
    return issues


def _uniform_identity(params: dict[str, Any], result: dict[str, Any]) -> bool:
    if not all(name in params for name in ("initial_velocity", "acceleration", "time")):
        return True
    expected_v = params["initial_velocity"] + params["acceleration"] * params["time"]
    expected_s = params["initial_velocity"] * params["time"] + 0.5 * params["acceleration"] * params["time"] ** 2
    return math.isclose(result.get("final_velocity", math.nan), expected_v, rel_tol=1e-9, abs_tol=1e-9) and math.isclose(result.get("displacement", math.nan), expected_s, rel_tol=1e-9, abs_tol=1e-9)


def _energy_identity(params: dict[str, Any], result: dict[str, Any], potential: bool = False) -> bool:
    values = dict(params)
    values.update(result)
    mass = values.get("mass")
    if potential:
        height, gravity, energy = values.get("height"), values.get("gravity", 9.8), values.get("potential_energy")
        if None in (mass, height, energy):
            return False
        expected = mass * gravity * height
    else:
        velocity, energy = values.get("velocity"), values.get("kinetic_energy")
        if None in (mass, velocity, energy):
            return False
        expected = 0.5 * mass * velocity ** 2
    return math.isclose(energy, expected, rel_tol=1e-4, abs_tol=1e-4)


def _collision_energy(params: dict[str, Any], result: dict[str, Any]) -> bool:
    before, after = result.get("KE_before"), result.get("KE_after")
    if before is None or after is None or params.get("collision_type") is None:
        return True
    tolerance = 1e-4 * max(abs(before), 1.0)
    kind = params.get("collision_type")
    if kind == "elastic":
        return abs(after - before) <= tolerance
    if kind == "inelastic":
        return after <= before + tolerance
    if kind == "explosion":
        return after >= before - tolerance
    return False


def _shm_identity(params: dict[str, Any], result: dict[str, Any]) -> bool:
    amplitude, omega, time = params.get("amplitude"), params.get("angular_frequency"), params.get("time")
    if None in (amplitude, omega, time):
        return False
    phase = params.get("phase", 0)
    x = amplitude * math.sin(omega * time + phase)
    v = amplitude * omega * math.cos(omega * time + phase)
    return (math.isclose(result.get("displacement", math.nan), x, rel_tol=1e-4, abs_tol=1e-4)
            and math.isclose(result.get("velocity", math.nan), v, rel_tol=1e-4, abs_tol=1e-4)
            and math.isclose(result.get("acceleration", math.nan), -(omega ** 2) * x, rel_tol=1e-4, abs_tol=1e-4)
            and math.isclose(result.get("period", math.nan), 2 * math.pi / omega, rel_tol=1e-4, abs_tol=1e-4))


def _three_value_identity(params: dict[str, Any], result: dict[str, Any], names: tuple[str, str, str],
                          equation) -> bool:
    values = dict(params)
    values.update(result)
    if any(values.get(name) is None for name in names):
        return False
    return math.isclose(values[names[0]], equation(values), rel_tol=1e-4, abs_tol=1e-4)


def _native_formula_identity(law_id: str, params: dict[str, Any], result: dict[str, Any]) -> bool:
    """复验迁移规律的核心恒等式；允许公式展示层的四位小数舍入。"""
    def value(name: str, default=None):
        candidate = params.get(name)
        return result.get(name, default) if candidate is None else candidate

    def close(actual, expected, *, rel_tol=2e-3, abs_tol=1e-4):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and isinstance(expected, (int, float))
            and math.isfinite(actual)
            and math.isfinite(expected)
            and math.isclose(actual, expected, rel_tol=rel_tol, abs_tol=abs_tol)
        )

    try:
        if law_id == "work_done":
            expected = value("force") * value("displacement") * math.cos(math.radians(value("angle", 0)))
            return close(value("work"), expected)

        if law_id == "momentum_impulse":
            checks = []
            if "momentum" in result:
                checks.append(close(result["momentum"], value("mass") * value("velocity")))
            if "momentum_change" in result:
                checks.append(close(result["momentum_change"], value("mass") * (value("final_velocity") - value("initial_velocity"))))
            if "impulse" in result:
                checks.append(close(result["impulse"], value("force") * value("time")))
            if "final_velocity" in result and value("force") is not None and value("time") is not None:
                expected = value("initial_velocity") + value("force") * value("time") / value("mass")
                checks.append(close(result["final_velocity"], expected))
            return bool(checks) and all(checks)

        if law_id == "buoyancy":
            displaced = value("displaced_volume")
            if displaced is None:
                displaced = value("object_mass") / value("object_density")
            expected = value("fluid_density") * params.get("gravity", 9.8) * displaced
            return close(result.get("buoyancy"), expected)

        if law_id == "circular_motion":
            velocity, radius, mass = value("velocity"), value("radius"), value("mass")
            checks = []
            if "centripetal_acceleration" in result:
                checks.append(close(result["centripetal_acceleration"], velocity ** 2 / radius))
            if "centripetal_force" in result:
                checks.append(close(result["centripetal_force"], mass * velocity ** 2 / radius))
            if "angular_velocity" in result:
                checks.append(close(result["angular_velocity"], velocity / radius))
            if "period" in result:
                checks.append(close(result["period"], 2 * math.pi * radius / velocity))
            return bool(checks) and all(checks)

        if law_id == "spring_launch":
            energy = value("elastic_potential_energy")
            if params.get("spring_constant") is not None and params.get("compression") is not None:
                if not close(energy, 0.5 * value("spring_constant") * value("compression") ** 2):
                    return False
            return close(result.get("velocity"), math.sqrt(2 * energy / value("mass")))

        if law_id == "universal_gravitation":
            gravitational_constant = 6.674e-11
            if "distance" in result:
                expected = math.sqrt(gravitational_constant * value("mass1") * value("mass2") / value("force"))
                return close(result["distance"], expected)
            if "gravitational_force" in result and value("mass2") is not None:
                expected = gravitational_constant * value("mass1") * value("mass2") / value("distance") ** 2
                return close(result["gravitational_force"], expected)
            if "orbital_velocity" in result and value("orbital_period") is not None:
                return close(result["orbital_velocity"], 2 * math.pi * value("distance") / value("orbital_period"))
            return "gravitational_force" in result or "orbital_velocity" in result

        if law_id == "simple_pendulum":
            gravity = value("gravity", 9.8)
            if "length" in result:
                return close(result["length"], gravity * (value("period") / (2 * math.pi)) ** 2)
            expected = 2 * math.pi * math.sqrt(value("length") / gravity)
            period = result.get("period", result.get("theoretical_period"))
            return close(period, expected)

        if law_id == "work_energy":
            mass, gravity = value("mass"), value("gravity", 9.8)
            checks = []
            energy_inputs = {
                "KE1": 0.5 * mass * value("velocity1") ** 2 if value("velocity1") is not None else None,
                "KE2": 0.5 * mass * value("velocity2") ** 2 if value("velocity2") is not None else None,
                "PE1": mass * gravity * value("height1") if value("height1") is not None else None,
                "PE2": mass * gravity * value("height2") if value("height2") is not None else None,
            }
            for name, expected in energy_inputs.items():
                if name in result and expected is not None:
                    checks.append(close(result[name], expected))
            if "E1" in result:
                checks.append(close(result["E1"], result["KE1"] + result["PE1"]))
            if "E2" in result:
                checks.append(close(result["E2"], result["KE2"] + result["PE2"]))
            return bool(checks) and all(checks)

        if law_id == "pressure":
            return close(value("pressure"), value("force") / value("area"))

        if law_id == "power":
            if value("work") is not None and value("time") is not None:
                return close(value("power"), value("work") / value("time"))
            return close(value("power"), value("force") * value("velocity"))

        if law_id == "lever_torque":
            checks = []
            if "torque1" in result:
                checks.append(close(result["torque1"], value("force1") * value("arm1")))
            if "torque2" in result:
                checks.append(close(result["torque2"], value("force2") * value("arm2")))
            return bool(checks) and all(checks)

        if law_id == "density":
            return close(value("density"), value("mass") / value("volume"))

        if law_id == "heat_capacity":
            return close(value("heat"), value("specific_heat") * value("mass") * value("temp_change"))

        if law_id == "ideal_gas":
            gas_constant = 8.314
            state_one = close(value("pressure") * value("volume"), value("moles") * gas_constant * value("temperature"))
            if all(value(name) is not None for name in ("pressure2", "volume2", "temperature2")):
                state_two = close(
                    value("pressure") * value("volume") / value("temperature"),
                    value("pressure2") * value("volume2") / value("temperature2"),
                )
                return state_one and state_two
            return state_one

        if law_id == "coulomb_law":
            coulomb_constant = 8.988e9
            expected_force = coulomb_constant * abs(value("charge1") * value("charge2")) / value("distance") ** 2
            return close(value("force"), expected_force)

        if law_id == "ohm_law":
            return close(value("voltage"), value("current") * value("resistance"))

        if law_id == "electric_power":
            if value("voltage") is not None and value("current") is not None:
                expected = value("voltage") * value("current")
            elif value("current") is not None:
                expected = value("current") ** 2 * value("resistance")
            else:
                expected = value("voltage") ** 2 / value("resistance")
            return close(value("power"), expected)

        if law_id == "capacitor_energy":
            if not close(value("charge"), value("capacitance") * value("voltage")):
                return False
            return close(result.get("energy"), 0.5 * value("capacitance") * value("voltage") ** 2, abs_tol=1e-6)

        if law_id == "circuit_resistance":
            resistors = [value(f"R{index}") for index in range(1, 6) if value(f"R{index}") is not None]
            if value("circuit_type", "series") == "series":
                expected = sum(resistors)
            else:
                expected = 1 / sum(1 / resistance for resistance in resistors)
            return close(result.get("equivalent_resistance"), expected)

        if law_id == "shm_period":
            expected = 2 * math.pi * math.sqrt(value("mass") / value("spring_constant"))
            return close(value("period"), expected)

        if law_id == "momentum_conservation":
            expected_before = value("system_momentum")
            if expected_before is None:
                expected_before = value("mass1") * value("velocity1_before")
                if value("mass2") is not None and value("velocity2_before") is not None:
                    expected_before += value("mass2") * value("velocity2_before")
            if not close(result.get("p_before"), expected_before):
                return False
            if "p_after" in result:
                expected_after = value("mass1") * value("velocity1_after")
                if value("mass2") is not None:
                    expected_after += value("mass2") * value("velocity2_after")
                return close(result["p_after"], expected_after)
            if "velocity2_after" in result and params.get("velocity2_after") is None:
                expected = (expected_before - value("mass1") * value("velocity1_after")) / value("mass2")
                return close(result["velocity2_after"], expected)
            if "velocity1_after" in result and params.get("velocity1_after") is None:
                expected = (expected_before - value("mass2") * value("velocity2_after")) / value("mass1")
                return close(result["velocity1_after"], expected)
            return True
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return False
    return False


def check_output(law: LawDefinition, params: dict[str, Any], output: dict[str, Any]) -> list[dict[str, Any]]:
    result = output.get("result", output)
    checks = {
        "finite_outputs": lambda: all(not isinstance(v, (int, float)) or math.isfinite(v) for v in result.values()),
        "free_fall_ground": lambda: result.get("time", -1) >= 0 and abs(result.get("position_y", 0)) <= 1e-9,
        "projectile_ground": lambda: result.get("time", -1) >= 0 and abs(result.get("position_y", 0)) <= 1e-9,
        "nonnegative_time": lambda: result.get("flight_time", -1) >= 0,
        "uniform_acceleration_identity": lambda: _uniform_identity(params, result),
        "can_push_balance": lambda: result.get("max_friction", -1) >= 0 and (not result.get("can_push") or result.get("acceleration", -1) >= 0),
        "inclined_plane_identity": lambda: math.isclose(result.get("net_force", math.nan), params.get("mass", math.nan) * result.get("acceleration", math.nan), rel_tol=1e-3, abs_tol=1e-3),
        "kinetic_energy_identity": lambda: _energy_identity(params, result),
        "potential_energy_identity": lambda: _energy_identity(params, result, potential=True),
        "collision_momentum": lambda: result.get("p_after") is not None and math.isclose(result.get("p_before", math.nan), result.get("p_after", math.nan), rel_tol=1e-4, abs_tol=1e-4),
        "collision_energy": lambda: _collision_energy(params, result),
        "shm_identity": lambda: _shm_identity(params, result),
        "newton_second_identity": lambda: _three_value_identity(params, result, ("force", "mass", "acceleration"), lambda values: values["mass"] * values["acceleration"]),
        "friction_identity": lambda: _three_value_identity(params, result, ("friction_force", "friction_coeff", "normal_force"), lambda values: values["friction_coeff"] * values["normal_force"]),
        "hooke_identity": lambda: _three_value_identity(params, result, ("force", "spring_constant", "displacement"), lambda values: values["spring_constant"] * values["displacement"]),
        "native_formula_identity": lambda: _native_formula_identity(law.law_id, params, result),
    }
    return [{"stage": "postconditions", "code": check.id, "message": check.message}
            for check in (*law.invariants, *law.postconditions) if not checks.get(check.checker, lambda: False)()]


def execute_law(name: str, params: dict[str, Any], *, state=None, object_id: str = "default",
                object_type: str = "generic"):
    law = get_law(name)
    if law is None:
        raise KeyError(name)
    if law.migration_status == "native" and object_type not in law.applicability.object_types:
        from law_model import LawExecutionResult
        issue = {"stage": "applicability", "code": "object_type",
                 "message": f"规律 {name} 不适用于对象 {object_id}:{object_type}"}
        return LawExecutionResult(success=False, issues=[issue],
                                  evidence={"law": law.metadata(), "law_reference": law.reference()})
    missing = law.executor.missing_inputs(law, params)
    if missing:
        from law_model import LawExecutionResult
        return LawExecutionResult(
            success=False, missing_inputs=missing,
            issues=[{"stage": "inputs", "code": "missing_inputs", "parameters": missing,
                     "message": "缺少必要参数: " + ", ".join(missing)}],
            evidence={"law": law.metadata(), "law_reference": law.reference()},
        )
    pre_issues = evaluate_conditions(law, params, state, object_id) + evaluate_domain_constraints(law, params)
    if pre_issues:
        from law_model import LawExecutionResult
        return LawExecutionResult(success=False, issues=pre_issues,
                                  evidence={"law": law.metadata(), "law_reference": law.reference()})
    executed = law.executor.execute(law, params)
    if executed.success:
        executed.issues.extend(check_output(law, params, executed.output or {}))
        executed.success = not executed.issues
        executed.evidence["law"] = law.metadata()
        executed.evidence["law_reference"] = law.reference()
    return executed
