"""演化函数模块 —— 时间轴的核心引擎

每个演化函数描述一种连续物理过程，
给定初始条件，可精确计算任意时刻的状态。

与公式引擎(formula_engine)的关系：
- formula_engine：端点计算，给出"从A到B的结果"
- evolution：过程描述，给出"在A到B之间任意时刻的状态"

演化函数从公式计算结果自动构造，用户不直接调用。
"""

import math
from abc import ABC, abstractmethod

from diagnostics import record_diagnostic


class EvolutionFunction(ABC):
    """演化函数基类"""

    @abstractmethod
    def state_at(self, dt: float) -> dict:
        """计算经过dt时间后的状态（dt从阶段起点算起）"""
        ...

    @abstractmethod
    def duration(self) -> float:
        """本阶段的持续时间（float('inf')表示无限）"""
        ...

    @abstractmethod
    def evolution_type(self) -> str:
        """演化类型标识"""
        ...


class UniformAccel1D(EvolutionFunction):
    """一维匀变速运动: x(t) = x₀ + v₀t + ½at², v(t) = v₀ + at

    适用场景：自由落体、斜面滑行、水平摩擦减速、恒力减速
    """

    def __init__(self, x0: float, v0: float, a: float,
                 direction: str = "forward"):
        """
        x0: 初始位置(m)
        v0: 初速度(m/s)
        a: 加速度(m/s²) —— 减速时a<0
        direction: "forward"(正向) / "downward"(竖直向下)
        """
        self.x0, self.v0, self.a = x0, v0, a
        self.direction = direction

    def state_at(self, dt: float) -> dict:
        x = self.x0 + self.v0 * dt + 0.5 * self.a * dt**2
        v = self.v0 + self.a * dt
        return {
            "position": round(x, 4),
            "velocity": round(v, 4),
            "acceleration": round(self.a, 4),
        }

    def duration(self) -> float:
        """持续时间：减速到v=0所需时间，或无穷"""
        if abs(self.a) < 1e-9:
            return float('inf')
        t_stop = -self.v0 / self.a
        if t_stop > 1e-9:
            return t_stop
        return float('inf')

    def evolution_type(self) -> str:
        return "uniform_accel_1d"


class FreeFallVertical(EvolutionFunction):
    """自由落体：y 轴向上，velocity 保存向下速率，vy 保存有符号分量。"""

    def __init__(self, height: float, gravity: float):
        self.height = height
        self.gravity = gravity

    def state_at(self, dt: float) -> dict:
        downward_speed = self.gravity * dt
        y = self.height - 0.5 * self.gravity * dt ** 2
        if abs(y) < 1e-9:
            y = 0.0
        return {
            "position_y": round(max(0.0, y), 4),
            "velocity": round(downward_speed, 4),
            "vy": round(-downward_speed, 4),
            "acceleration": round(-self.gravity, 4),
        }

    def duration(self) -> float:
        if self.height < 0 or self.gravity <= 0:
            return 0.0
        return math.sqrt(2 * self.height / self.gravity)

    def evolution_type(self) -> str:
        return "free_fall_vertical"


class Projectile2D(EvolutionFunction):
    """二维抛体运动: x(t)=x₀+v₀ₓt, y(t)=y₀+v₀ᵧt-½gt²

    适用场景：平抛、斜抛
    """

    def __init__(self, x0: float, y0: float, v0x: float, v0y: float, g: float):
        self.x0, self.y0 = x0, y0
        self.v0x, self.v0y = v0x, v0y
        self.g = g

    def state_at(self, dt: float) -> dict:
        x = self.x0 + self.v0x * dt
        y = self.y0 + self.v0y * dt - 0.5 * self.g * dt**2
        vx = self.v0x
        vy = self.v0y - self.g * dt
        speed = math.sqrt(vx**2 + vy**2)
        return {
            "position_x": round(x, 4), "position_y": round(y, 4),
            "vx": round(vx, 4), "vy": round(vy, 4),
            "speed": round(speed, 4),
        }

    def duration(self) -> float:
        """从y₀落到y=0所需时间"""
        a = -0.5 * self.g
        b = self.v0y
        c = self.y0
        disc = b**2 - 4 * a * c
        if disc < 0:
            return float('inf')
        sqrt_disc = math.sqrt(disc)
        t1 = (-b + sqrt_disc) / (2 * a)
        t2 = (-b - sqrt_disc) / (2 * a)
        roots = [t for t in [t1, t2] if t > 1e-9]
        return min(roots) if roots else float('inf')

    def evolution_type(self) -> str:
        return "projectile_2d"


class SHM1D(EvolutionFunction):
    """简谐运动: x(t) = A·sin(ωt+φ), v(t) = Aω·cos(ωt+φ)

    适用场景：弹簧振子、单摆小角度
    """

    def __init__(self, A: float, omega: float, phi: float = 0,
                 k: float = None, m: float = None):
        self.A, self.omega, self.phi = A, omega, phi
        self.k, self.m = k, m

    def state_at(self, dt: float) -> dict:
        phase = self.omega * dt + self.phi
        x = self.A * math.sin(phase)
        v = self.A * self.omega * math.cos(phase)
        a = -self.A * self.omega**2 * math.sin(phase)
        result = {
            "displacement": round(x, 4),
            "velocity": round(v, 4),
            "acceleration": round(a, 4),
        }
        if self.k is not None and self.m is not None:
            KE = 0.5 * self.m * v**2
            PE = 0.5 * self.k * x**2
            result["kinetic_energy"] = round(KE, 4)
            result["potential_energy"] = round(PE, 4)
            result["total_energy"] = round(KE + PE, 4)
        return result

    def duration(self) -> float:
        return float('inf')  # SHM无限持续

    def evolution_type(self) -> str:
        return "shm_1d"


class UniformMotion1D(EvolutionFunction):
    """匀速直线运动: x(t) = x₀ + vt

    适用场景：碰撞后匀速滑行、无外力匀速运动
    """

    def __init__(self, x0: float, v: float):
        self.x0, self.v = x0, v

    def state_at(self, dt: float) -> dict:
        x = self.x0 + self.v * dt
        return {"position": round(x, 4), "velocity": round(self.v, 4)}

    def duration(self) -> float:
        return float('inf')

    def evolution_type(self) -> str:
        return "uniform_motion_1d"


class ConstantPowerEvolution(EvolutionFunction):
    """恒定电功率阶段：E(t)=P·t。"""

    def __init__(self, power: float, duration_seconds: float,
                 constants: dict | None = None):
        self.power = power
        self.duration_seconds = duration_seconds
        self.constants = {
            key: value for key, value in (constants or {}).items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }

    def state_at(self, dt: float) -> dict:
        bounded = max(0.0, min(float(dt), self.duration_seconds))
        state = dict(self.constants)
        state["power"] = round(self.power, 4)
        state["energy"] = round(self.power * bounded, 4)
        return state

    def duration(self) -> float:
        return self.duration_seconds

    def evolution_type(self) -> str:
        return "constant_power"


class InstantState(EvolutionFunction):
    """瞬时状态：无演化，保持固定状态

    适用场景：无法确定演化类型的公式、辅助公式(shm_period)
    """

    def __init__(self, state: dict):
        self._state = state

    def state_at(self, dt: float) -> dict:
        return self._state

    def duration(self) -> float:
        return 0.0

    def evolution_type(self) -> str:
        return "instant_state"


# ======================== 公式→演化函数 映射 ========================


def map_formula_to_evolution(formula_name: str, params: dict,
                             result: dict) -> EvolutionFunction:
    """从公式计算结果构造演化函数

    这是链式计算→时间轴的桥梁。
    无法映射的公式退化为 InstantState。
    """
    MAPPING = {
        "free_fall":             _map_free_fall,
        "electric_power":        _map_electric_power,
        "projectile_horizontal": _map_projectile_h,
        "projectile_angled":     _map_projectile_a,
        "inclined_plane":        _map_inclined,
        "work_energy":           _map_work_energy,
        "collision":             _map_collision,
        "momentum_conservation": _map_momentum_conservation,
        "spring_launch":         _map_spring_launch,
        "shm_displacement":      _map_shm_displacement,
        "shm_period":            _map_shm_period,
        "uniform_acceleration":  _map_uniform_accel,
    }

    mapper = MAPPING.get(formula_name)
    if mapper is None:
        return InstantState(_numeric_state(result))

    try:
        return mapper(params, result)
    except (ValueError, TypeError, ArithmeticError) as error:
        record_diagnostic(
            "evolution.map", error,
            context={"formula": formula_name, "params": params, "result": result},
            fallback="退化为瞬时状态",
        )
        return InstantState(_numeric_state(result))
    except Exception as error:
        # 未预期错误仍允许退化，但必须留下结构化证据，不能静默吞掉。
        record_diagnostic(
            "evolution.unexpected", error,
            context={"formula": formula_name, "params": params, "result": result},
            fallback="退化为瞬时状态",
        )
        return InstantState(_numeric_state(result))


# ── 各公式的映射函数 ──


def _map_free_fall(params, result):
    """自由落体 → 竖直坐标下降到地面。"""
    h = params.get("height", 0)
    g = params.get("gravity", 9.8)
    return FreeFallVertical(height=h, gravity=g)


def _map_electric_power(params, result):
    """有明确通电时长时，电能是连续累积过程；否则为瞬时功率计算。"""
    duration = params.get("time")
    power = result.get("power")
    if (
        isinstance(duration, (int, float)) and not isinstance(duration, bool)
        and duration > 0
        and isinstance(power, (int, float)) and not isinstance(power, bool)
    ):
        constants = {
            key: params.get(key)
            for key in ("voltage", "current", "resistance")
            if params.get(key) is not None
        }
        return ConstantPowerEvolution(power, duration, constants)
    return InstantState(_numeric_state(result))


def _map_projectile_h(params, result):
    """平抛运动 → Projectile2D"""
    v0 = params.get("initial_velocity", 0)
    h = params.get("height", 0)
    g = params.get("gravity", 9.8)
    return Projectile2D(x0=0, y0=h, v0x=v0, v0y=0, g=g)


def _map_projectile_a(params, result):
    """斜抛运动 → Projectile2D"""
    v0 = params.get("initial_velocity", 0)
    angle = math.radians(params.get("angle", 0))
    g = params.get("gravity", 9.8)
    v0x = v0 * math.cos(angle)
    v0y = v0 * math.sin(angle)
    return Projectile2D(x0=0, y0=0, v0x=v0x, v0y=v0y, g=g)


def _map_inclined(params, result):
    """斜面滑行 → UniformAccel1D"""
    g = params.get("gravity", 9.8)
    angle = math.radians(params.get("slope_angle", 0))
    mu = params.get("friction_coeff", 0)
    v1 = params.get("velocity1", 0)
    # 沿斜面加速度 a = g(sinθ - μcosθ)
    a = g * (math.sin(angle) - mu * math.cos(angle))
    return UniformAccel1D(x0=0, v0=v1, a=a)


def _map_work_energy(params, result):
    """动能定理 → 根据参数识别具体场景

    work_energy 一式多用，需根据参数判断：
    - slope_angle > 0 → 斜面
    - resistance_force > 0 → 恒力减速
    - friction_coeff > 0 且水平 → 摩擦减速
    - 纯高度变化 → 自由下落
    - 否则 → 匀速运动
    """
    g = params.get("gravity", 9.8)
    m = params.get("mass", 1)
    v1 = params.get("velocity1", 0)
    h1 = params.get("height1", 0)
    h2 = params.get("height2", 0)
    slope_angle = params.get("slope_angle", 0)
    friction_coeff = params.get("friction_coeff", 0)
    resistance_force = params.get("resistance_force", 0)

    if slope_angle and slope_angle > 0:
        # 斜面场景：a = g(sinθ - μcosθ)
        angle = math.radians(slope_angle)
        a = g * (math.sin(angle) - friction_coeff * math.cos(angle))
        return UniformAccel1D(x0=0, v0=v1, a=a)

    if resistance_force and resistance_force > 0:
        # 恒定阻力：a = -F/m
        a = -resistance_force / m
        return UniformAccel1D(x0=0, v0=v1, a=a)

    if friction_coeff and friction_coeff > 0 and abs(h1 - h2) < 1e-6:
        # 水平摩擦减速：a = -μg
        a = -friction_coeff * g
        return UniformAccel1D(x0=0, v0=v1, a=a)

    if abs(h1 - h2) > 1e-6:
        # 纯高度变化（自由下落/竖直运动）：a = g（向下为正）
        return UniformAccel1D(x0=h1, v0=v1, a=g, direction="downward")

    # 退化：匀速运动
    v2 = result.get("velocity2", v1)
    v_avg = (v1 + v2) / 2 if v2 else v1
    return UniformMotion1D(x0=0, v=v_avg)


def _map_collision(params, result):
    """碰撞 → InstantState（瞬时事件，不产生连续Phase）"""
    return InstantState(_numeric_state(result))


def _map_momentum_conservation(params, result):
    """动量守恒 → InstantState"""
    return InstantState(_numeric_state(result))


def _map_spring_launch(params, result):
    """弹簧发射 → InstantState（释放瞬间，后续由下一Phase接管）"""
    return InstantState(_numeric_state(result))


def _map_shm_displacement(params, result):
    """简谐运动位移 → SHM1D"""
    A = params.get("amplitude", 0)
    omega = params.get("angular_frequency", None)
    phi = params.get("phase", 0)
    k = params.get("spring_constant", None)
    m = params.get("mass", None)

    # omega 未给则从 k/m 推导
    if omega is None and k is not None and m is not None and m > 0:
        omega = math.sqrt(k / m)

    if omega is None:
        omega = 1.0  # 兜底

    return SHM1D(A=A, omega=omega, phi=phi, k=k, m=m)


def _map_shm_period(params, result):
    """简谐运动周期 → InstantState（辅助公式，不产生Phase）"""
    return InstantState(_numeric_state(result))


def _map_uniform_accel(params, result):
    """匀变速运动 → UniformAccel1D"""
    a = params.get("acceleration", 0)
    v0 = params.get("initial_velocity", 0)
    x0 = params.get("initial_position", 0)
    return UniformAccel1D(x0=x0, v0=v0, a=a)


# ── 工具函数 ──


def _numeric_state(result: dict) -> dict:
    """提取result中的数值字段"""
    return {k: v for k, v in result.items() if isinstance(v, (int, float))}


def compute_phase_duration(formula_name: str, result: dict,
                           evo: EvolutionFunction, params: dict = None) -> float:
    """计算公式对应阶段的持续时间

    优先级：
    1. result中直接包含 "time" / "flight_time" 字段
    2. 从已知端点推导（v₁, v₂, a → t = |v₂-v₁|/|a|）
    3. 演化函数自行推导的 duration()
    4. 兜底：0（退化为瞬时）
    """
    # Projectile endpoints must use the analytic root.  The displayed formula
    # time is rounded, and feeding it back into y(t) can put the endpoint a
    # fraction below ground.
    if isinstance(evo, (Projectile2D, FreeFallVertical)):
        exact_duration = evo.duration()
        if exact_duration != float("inf") and exact_duration > 1e-9:
            return exact_duration

    # 1. result中有时间
    t = result.get("time") or result.get("flight_time")
    if t is not None and t > 1e-9:
        return t

    # 2. 匀变速运动：从已知端点推导 t = |v₂-v₁|/|a|
    if isinstance(evo, UniformAccel1D) and params is not None:
        v1 = params.get("velocity1")
        v2 = result.get("velocity2")
        a = evo.a
        if (v1 is not None and v2 is not None
                and isinstance(v1, (int, float)) and isinstance(v2, (int, float))
                and abs(a) > 1e-9):
            dt = abs(v2 - v1) / abs(a)
            if dt > 1e-9:
                return dt
        # 备选：distance / v_avg
        d = result.get("distance") or params.get("distance")
        if d is not None and v1 is not None and v2 is not None:
            v_avg = (abs(v1) + abs(v2)) / 2
            if v_avg > 1e-9:
                dt = abs(d) / v_avg
                if dt > 1e-9:
                    return dt

    # 3. 演化函数推导（仅对非匀变速，或有自然终止的情况）
    dt = evo.duration()
    if dt == float('inf') or (dt is not None and dt > 1e-9 and dt != float('inf')):
        if dt == float('inf'):
            # 无限时长（如SHM）→ 截断为3个周期用于可视化
            if isinstance(evo, SHM1D) and evo.omega > 0:
                T = 2 * math.pi / evo.omega
                return 3 * T
            # 其他无限时长 → 兜底10秒
            return 10.0
        return dt

    # 4. 兜底
    return 0.0
