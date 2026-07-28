"""物理公式引擎 —— 确定性计算层

每个公式返回白箱结果：formula, steps, result, conclusion
不确定性被隔离在LLM翻译层，此处全部是确定性计算。
"""

import math

from diagnostics import record_diagnostic

G = 9.8  # m/s²

FORMULAS = {}


def formula(name, description, param_specs, scenarios="", conflicts="", state_outputs=None):
    """注册公式装饰器

    param_specs: {param_name: (描述, 单位, 默认值或None)}
    scenarios: 适用场景关键词，帮助LLM选公式
    conflicts: 与哪些公式互斥，防止误选
    state_outputs: 计算结果中属于"对象状态快照"的字段列表
        - 状态快照：位置、速度、加速度、时间等对象属性
        - 非状态快照：KE、PE、friction_work等计算中间量
        - persistent=True 时，只有 state_outputs 中的字段才写入状态机
    """
    def decorator(func):
        FORMULAS[name] = {
            "description": description,
            "param_specs": param_specs,
            "scenarios": scenarios,
            "conflicts": conflicts,
            "state_outputs": state_outputs or [],
            "func": func,
        }
        return func
    return decorator


def get_formula_catalog():
    """生成公式目录文本，供LLM翻译层prompt使用"""
    catalog = []
    for i, (name, info) in enumerate(FORMULAS.items(), 1):
        catalog.append(f"{i}. {name} - {info['description']}")
        if info.get("scenarios"):
            catalog.append(f"   适用：{info['scenarios']}")
        if info.get("conflicts"):
            catalog.append(f"   ⚠ 注意：{info['conflicts']}")
        catalog.append("   参数：")
        for pname, (pdesc, punit, pdefault) in info["param_specs"].items():
            default_str = f"，默认{pdefault}" if pdefault is not None else ""
            unit_str = f" ({punit})" if punit else ""
            catalog.append(f"   - {pname}: {pdesc}{unit_str}{default_str}")
        catalog.append("")
    return "\n".join(catalog)


def calculate(formula_name, params):
    """执行公式计算"""
    if formula_name not in FORMULAS:
        return {
            "error": f"未知公式: {formula_name}",
            "available": list(FORMULAS.keys()),
        }

    info = FORMULAS[formula_name]

    # 填充默认值
    filled = {}
    for pname, (_, _, pdefault) in info["param_specs"].items():
        if pname in params and params[pname] is not None:
            filled[pname] = params[pname]
        elif pdefault is not None:
            filled[pname] = pdefault

    try:
        return info["func"](filled)
    except KeyError as error:
        return {"error": f"缺少必要参数: {error}"}
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        diagnostic = record_diagnostic(
            "formula.calculate", error,
            context={"formula": formula_name, "params": filled},
            fallback="拒绝本次公式结果",
        )
        return {"error": f"计算出错: {error}", "diagnostic": diagnostic}
    except Exception as error:
        diagnostic = record_diagnostic(
            "formula.unexpected", error,
            context={"formula": formula_name, "params": filled},
            fallback="拒绝本次公式结果",
        )
        return {"error": f"未预期计算错误: {error}", "diagnostic": diagnostic}


def _fmt(v, decimals=2):
    """格式化数值：自动调整小数位数以保留有效数字"""
    if isinstance(v, float):
        if abs(v) >= 1e10:
            return f"{v:.3e}"
        if v == 0:
            return "0"
        if abs(v) < 0.001:
            return f"{v:.4e}"
        # 对小数，确保至少显示2位有效数字
        if abs(v) < 0.01:
            return f"{v:.4f}"
        if abs(v) < 0.1:
            return f"{v:.3f}"
        return f"{v:.{decimals}f}"
    if isinstance(v, int):
        if abs(v) >= 100000:
            return f"{v:.3e}"
        return str(v)
    return str(v)


# ======================== 公式定义 ========================


@formula("can_push", "判断能否推动物体：比较施加力与最大静摩擦力", {
    "object_mass": ("物体质量", "kg", None),
    "friction_coeff": ("摩擦系数", "", None),
    "applied_force": ("施加力", "N", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="水平面上推物体、能不能推动、推力vs摩擦力", conflicts="仅适用于水平面！涉及斜面/坡/倾斜时请用inclined_plane", state_outputs=[])
def can_push(params):
    m = params["object_mass"]
    mu = params["friction_coeff"]
    F = params["applied_force"]
    g = params.get("gravity", G)

    N = m * g
    f_max = mu * N

    steps = [
        "【已知条件】",
        f"  物体质量 m = {_fmt(m)} kg",
        f"  摩擦系数 μ = {mu}",
        f"  施加力 F = {_fmt(F)} N",
        f"  重力加速度 g = {_fmt(g)} m/s²",
        "",
        "【计算过程】",
        f"  1. 法向力（水平面上等于重力）N = m × g = {_fmt(m)} × {_fmt(g)} = {_fmt(N)} N",
        f"  2. 最大静摩擦力 f_max = μ × N = {mu} × {_fmt(N)} = {_fmt(f_max)} N",
        f"  3. 比较：F = {_fmt(F)} N {'>' if F > f_max else '≤'} f_max = {_fmt(f_max)} N",
    ]

    if F > f_max:
        f_k = mu * N
        a = (F - f_k) / m
        steps.append(f"  4. F > f_max → 可以推动！")
        steps.append(f"  5. 滑动摩擦力 f_k = μ × N = {mu} × {_fmt(N)} = {_fmt(f_k)} N")
        steps.append(f"  6. 加速度 a = (F - f_k) / m = ({_fmt(F)} - {_fmt(f_k)}) / {_fmt(m)} = {_fmt(a, 4)} m/s²")
        conclusion = f"可以推动！施加力({_fmt(F)} N) > 最大静摩擦力({_fmt(f_max)} N)，加速度 = {_fmt(a, 4)} m/s²"
        result = {"can_push": True, "acceleration": round(a, 4), "max_friction": round(f_max, 2), "kinetic_friction": round(f_k, 2)}
    else:
        deficit = f_max - F
        steps.append(f"  4. F ≤ f_max → 无法推动！")
        steps.append(f"  5. 力量不足，还差 {_fmt(deficit)} N")
        conclusion = f"无法推动！施加力({_fmt(F)} N) < 最大静摩擦力({_fmt(f_max)} N)，还差 {_fmt(deficit)} N"
        result = {"can_push": False, "max_friction": round(f_max, 2), "deficit": round(deficit, 2)}

    return {"formula": "can_push", "steps": steps, "result": result, "conclusion": conclusion}


@formula("newton_second_law", "牛顿第二定律 F=ma，已知两个量求第三个", {
    "force": ("力", "N", None),
    "mass": ("质量", "kg", None),
    "acceleration": ("加速度", "m/s²", None),
}, scenarios="已知力和质量求加速度、已知加速度和质量力求力、F=ma相关", state_outputs=["force", "acceleration"])
def newton_second_law(params):
    F = params.get("force")
    m = params.get("mass")
    a = params.get("acceleration")

    provided = sum(1 for v in [F, m, a] if v is not None)
    if provided < 2:
        return {"error": "牛顿第二定律 F=ma 需要提供至少两个参数"}

    steps = ["【已知条件】"]
    if F is not None:
        steps.append(f"  力 F = {_fmt(F)} N")
    if m is not None:
        steps.append(f"  质量 m = {_fmt(m)} kg")
    if a is not None:
        steps.append(f"  加速度 a = {_fmt(a)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    if F is None:
        F = m * a
        steps.append(f"  F = m × a = {_fmt(m)} × {_fmt(a)} = {_fmt(F)} N")
        conclusion = f"力 F = {_fmt(F)} N"
        result = {"force": round(F, 4)}
    elif m is None:
        m = F / a
        steps.append(f"  m = F / a = {_fmt(F)} / {_fmt(a)} = {_fmt(m)} kg")
        conclusion = f"质量 m = {_fmt(m)} kg"
        result = {"mass": round(m, 4)}
    else:
        a = F / m
        steps.append(f"  a = F / m = {_fmt(F)} / {_fmt(m)} = {_fmt(a, 4)} m/s²")
        conclusion = f"加速度 a = {_fmt(a, 4)} m/s²"
        result = {"acceleration": round(a, 4)}

    return {"formula": "newton_second_law", "steps": steps, "result": result, "conclusion": conclusion}


@formula("friction_force", "摩擦力计算 f=μN", {
    "friction_coeff": ("摩擦系数", "", None),
    "normal_force": ("法向力", "N", None),
    "mass": ("物体质量", "kg", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="计算摩擦力大小、已知μ和N求f、已知质量和μ求摩擦力", state_outputs=["friction_force", "normal_force"])
def friction_force(params):
    mu = params["friction_coeff"]
    N = params.get("normal_force")
    m = params.get("mass")
    g = params.get("gravity", G)

    steps = ["【已知条件】"]
    steps.append(f"  摩擦系数 μ = {mu}")
    if N is not None:
        steps.append(f"  法向力 N = {_fmt(N)} N")
    if m is not None:
        steps.append(f"  物体质量 m = {_fmt(m)} kg")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    if N is None:
        if m is None:
            return {"error": "需要提供法向力或物体质量"}
        N = m * g
        steps.append(f"  1. 法向力 N = m × g = {_fmt(m)} × {_fmt(g)} = {_fmt(N)} N")

    f = mu * N
    steps.append(f"  {'2' if N is None or m is not None else '1'}. 摩擦力 f = μ × N = {mu} × {_fmt(N)} = {_fmt(f)} N")

    conclusion = f"摩擦力 f = {_fmt(f)} N"
    result = {"friction_force": round(f, 4), "normal_force": round(N, 2)}

    return {"formula": "friction_force", "steps": steps, "result": result, "conclusion": conclusion}


@formula("free_fall", "自由落体：从高度h自由下落", {
    "height": ("下落高度", "m", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="自由下落、从高处掉下、扔下物体、无初速度下落", conflicts="有水平初速度的用projectile_horizontal，有角度的用projectile_angled", state_outputs=["velocity", "position_y", "time"])
def free_fall(params):
    h = params["height"]
    g = params.get("gravity", G)

    t = math.sqrt(2 * h / g)
    v = g * t

    steps = [
        "【已知条件】",
        f"  下落高度 h = {_fmt(h)} m",
        f"  重力加速度 g = {_fmt(g)} m/s²",
        "",
        "【计算过程】",
        f"  1. 下落时间 t = √(2h/g) = √(2 × {_fmt(h)} / {_fmt(g)}) = {_fmt(t, 4)} s",
        f"  2. 落地速度 v = g × t = {_fmt(g)} × {_fmt(t, 4)} = {_fmt(v)} m/s",
        f"  3. 验证：v² = 2gh = 2 × {_fmt(g)} × {_fmt(h)} = {_fmt(v**2)} → v = {_fmt(v)} m/s ✓",
    ]

    conclusion = f"下落时间 {_fmt(t, 4)} s，落地速度 {_fmt(v)} m/s"
    result = {"time": round(t, 4), "velocity": round(v, 2), "position_y": 0}

    return {"formula": "free_fall", "steps": steps, "result": result, "conclusion": conclusion}


@formula("projectile_horizontal", "平抛运动：水平初速度+高度", {
    "initial_velocity": ("水平初速度", "m/s", None),
    "height": ("抛出高度", "m", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="平抛、水平扔出、有水平速度的下落", state_outputs=["vx", "vy", "position_x", "position_y", "time"])
def projectile_horizontal(params):
    v0 = params["initial_velocity"]
    h = params["height"]
    g = params.get("gravity", G)

    t = math.sqrt(2 * h / g)
    vy_down = g * t
    v_final = math.sqrt(v0**2 + vy_down**2)
    range_x = v0 * t
    angle = math.degrees(math.atan2(vy_down, v0))

    steps = [
        "【已知条件】",
        f"  水平初速度 v₀ = {_fmt(v0)} m/s",
        f"  抛出高度 h = {_fmt(h)} m",
        f"  重力加速度 g = {_fmt(g)} m/s²",
        "",
        "【计算过程】",
        f"  1. 下落时间 t = √(2h/g) = √(2 × {_fmt(h)} / {_fmt(g)}) = {_fmt(t, 4)} s",
        f"  2. 落地时竖直速度大小 |v_y| = g × t = {_fmt(g)} × {_fmt(t, 4)} = {_fmt(vy_down)} m/s（取竖直向上为正，v_y 为负）",
        f"  3. 落地合速度 v = √(v₀² + v_y²) = √({_fmt(v0)}² + {_fmt(vy_down)}²) = {_fmt(v_final)} m/s",
        f"  4. 水平射程 R = v₀ × t = {_fmt(v0)} × {_fmt(t, 4)} = {_fmt(range_x)} m",
        f"  5. 落地角度 θ = arctan(|v_y|/v₀) = arctan({_fmt(vy_down)}/{_fmt(v0)}) = {_fmt(angle)}°（水平线下方）",
    ]

    conclusion = f"下落时间 {_fmt(t, 4)} s，水平射程 {_fmt(range_x)} m，落地速度 {_fmt(v_final)} m/s，落地角度 {_fmt(angle)}°"
    result = {
        "time": round(t, 4), "range": round(range_x, 2),
        "final_velocity": round(v_final, 2), "landing_angle": round(angle, 2),
        "vx": round(v0, 2), "vy": -round(vy_down, 2),
        "position_x": round(range_x, 2), "position_y": 0,
    }

    return {"formula": "projectile_horizontal", "steps": steps, "result": result, "conclusion": conclusion}


@formula("projectile_angled", "斜抛运动：给定初速度和角度", {
    "initial_velocity": ("初速度", "m/s", None),
    "angle": ("抛射角", "度", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="斜抛、斜向上扔、抛射、给定角度和速度的抛体", state_outputs=["vx", "vy", "position_x", "max_height", "flight_time"])
def projectile_angled(params):
    v0 = params["initial_velocity"]
    theta = math.radians(params["angle"])
    g = params.get("gravity", G)

    v0x = v0 * math.cos(theta)
    v0y = v0 * math.sin(theta)
    t_up = v0y / g
    t_total = 2 * t_up
    h_max = v0y**2 / (2 * g)
    range_x = v0x * t_total

    steps = [
        "【已知条件】",
        f"  初速度 v₀ = {_fmt(v0)} m/s",
        f"  抛射角 θ = {_fmt(math.degrees(theta))}°",
        f"  重力加速度 g = {_fmt(g)} m/s²",
        "",
        "【计算过程】",
        f"  1. 水平分速度 v₀ₓ = v₀ × cosθ = {_fmt(v0)} × cos({_fmt(math.degrees(theta))}°) = {_fmt(v0x)} m/s",
        f"  2. 竖直分速度 v₀ᵧ = v₀ × sinθ = {_fmt(v0)} × sin({_fmt(math.degrees(theta))}°) = {_fmt(v0y)} m/s",
        f"  3. 上升时间 t_up = v₀ᵧ / g = {_fmt(v0y)} / {_fmt(g)} = {_fmt(t_up, 4)} s",
        f"  4. 总飞行时间 T = 2 × t_up = {_fmt(t_total, 4)} s",
        f"  5. 最大高度 H = v₀ᵧ² / (2g) = {_fmt(v0y)}² / (2 × {_fmt(g)}) = {_fmt(h_max)} m",
        f"  6. 水平射程 R = v₀ₓ × T = {_fmt(v0x)} × {_fmt(t_total, 4)} = {_fmt(range_x)} m",
    ]

    conclusion = f"最大高度 {_fmt(h_max)} m，射程 {_fmt(range_x)} m，飞行时间 {_fmt(t_total, 4)} s"
    result = {
        "max_height": round(h_max, 2), "range": round(range_x, 2), "flight_time": round(t_total, 4),
        "vx": round(v0x, 2), "vy": round(v0y, 2),
        "position_x": round(range_x, 2),
    }

    return {"formula": "projectile_angled", "steps": steps, "result": result, "conclusion": conclusion}


@formula("kinetic_energy", "动能计算 KE=½mv²", {
    "mass": ("物体质量", "kg", None),
    "velocity": ("物体速度", "m/s", None),
    "kinetic_energy": ("动能", "J", None),
}, scenarios="动能计算、速度和质量求动能、已知动能求速度或质量", state_outputs=[])
def kinetic_energy(params):
    m = params.get("mass")
    v = params.get("velocity")
    KE = params.get("kinetic_energy")

    steps = ["【已知条件】"]
    if m is not None:
        steps.append(f"  质量 m = {_fmt(m)} kg")
    if v is not None:
        steps.append(f"  速度 v = {_fmt(v)} m/s")
    if KE is not None:
        steps.append(f"  动能 KE = {_fmt(KE)} J")

    steps.append("")
    steps.append("【计算过程】")

    provided = sum(1 for val in [m, v, KE] if val is not None)
    if provided < 2:
        return {"error": "动能公式 KE=½mv² 需要提供至少两个参数"}

    if KE is None:
        KE = 0.5 * m * v**2
        steps.append(f"  KE = ½mv² = 0.5 × {_fmt(m)} × {_fmt(v)}² = {_fmt(KE)} J")
        conclusion = f"动能 KE = {_fmt(KE)} J"
        result = {"kinetic_energy": round(KE, 4)}
    elif m is None:
        m = 2 * KE / v**2
        steps.append(f"  m = 2KE / v² = 2 × {_fmt(KE)} / {_fmt(v)}² = {_fmt(m)} kg")
        conclusion = f"质量 m = {_fmt(m)} kg"
        result = {"mass": round(m, 4)}
    else:
        v = math.sqrt(2 * KE / m)
        steps.append(f"  v = √(2KE/m) = √(2 × {_fmt(KE)} / {_fmt(m)}) = {_fmt(v)} m/s")
        conclusion = f"速度 v = {_fmt(v)} m/s"
        result = {"velocity": round(v, 4)}

    return {"formula": "kinetic_energy", "steps": steps, "result": result, "conclusion": conclusion}


@formula("potential_energy", "重力势能计算 PE=mgh", {
    "mass": ("物体质量", "kg", None),
    "height": ("物体高度", "m", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "potential_energy": ("重力势能", "J", None),
}, scenarios="势能计算、高度和质量求势能、已知势能求高度或质量", state_outputs=[])
def potential_energy(params):
    m = params.get("mass")
    h = params.get("height")
    g = params.get("gravity", G)
    PE = params.get("potential_energy")

    steps = ["【已知条件】"]
    if m is not None:
        steps.append(f"  质量 m = {_fmt(m)} kg")
    if h is not None:
        steps.append(f"  高度 h = {_fmt(h)} m")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")
    if PE is not None:
        steps.append(f"  重力势能 PE = {_fmt(PE)} J")

    steps.append("")
    steps.append("【计算过程】")

    if PE is None:
        if m is None or h is None:
            return {"error": "需要提供质量和高度来计算势能"}
        PE = m * g * h
        steps.append(f"  PE = mgh = {_fmt(m)} × {_fmt(g)} × {_fmt(h)} = {_fmt(PE)} J")
        conclusion = f"重力势能 PE = {_fmt(PE)} J"
        result = {"potential_energy": round(PE, 4)}
    elif m is None:
        if h is None:
            return {"error": "需要提供高度来反算质量"}
        m = PE / (g * h)
        steps.append(f"  m = PE / (gh) = {_fmt(PE)} / ({_fmt(g)} × {_fmt(h)}) = {_fmt(m)} kg")
        conclusion = f"质量 m = {_fmt(m)} kg"
        result = {"mass": round(m, 4)}
    else:
        h = PE / (m * g)
        steps.append(f"  h = PE / (mg) = {_fmt(PE)} / ({_fmt(m)} × {_fmt(g)}) = {_fmt(h)} m")
        conclusion = f"高度 h = {_fmt(h)} m"
        result = {"height": round(h, 4)}

    return {"formula": "potential_energy", "steps": steps, "result": result, "conclusion": conclusion}


@formula("work_done", "做功计算 W=Fscosθ", {
    "force": ("力", "N", None),
    "displacement": ("位移", "m", None),
    "angle": ("力与位移的夹角", "度", 0),
    "work": ("功", "J", None),
}, scenarios="做功计算、力和位移求功、已知功求力或位移", state_outputs=[])
def work_done(params):
    F = params.get("force")
    s = params.get("displacement")
    theta_deg = params.get("angle", 0)
    W = params.get("work")

    theta = math.radians(theta_deg)

    steps = ["【已知条件】"]
    if F is not None:
        steps.append(f"  力 F = {_fmt(F)} N")
    if s is not None:
        steps.append(f"  位移 s = {_fmt(s)} m")
    steps.append(f"  夹角 θ = {_fmt(theta_deg)}°")
    if W is not None:
        steps.append(f"  功 W = {_fmt(W)} J")

    steps.append("")
    steps.append("【计算过程】")

    if W is None:
        if F is None or s is None:
            return {"error": "需要提供力和位移来计算功"}
        W = F * s * math.cos(theta)
        steps.append(f"  W = Fs×cosθ = {_fmt(F)} × {_fmt(s)} × cos({_fmt(theta_deg)}°) = {_fmt(W)} J")
        conclusion = f"做功 W = {_fmt(W)} J"
        result = {"work": round(W, 4)}
    elif F is None:
        if s is None:
            return {"error": "需要提供位移来反算力"}
        cos_t = math.cos(theta)
        if abs(cos_t) < 1e-10:
            return {"error": "夹角为90°时力不做功，无法反算力"}
        F = W / (s * cos_t)
        steps.append(f"  F = W / (s×cosθ) = {_fmt(W)} / ({_fmt(s)} × cos({_fmt(theta_deg)}°)) = {_fmt(F)} N")
        conclusion = f"力 F = {_fmt(F)} N"
        result = {"force": round(F, 4)}
    else:
        cos_t = math.cos(theta)
        if abs(cos_t) < 1e-10:
            return {"error": "夹角为90°时力不做功，无法反算位移"}
        s = W / (F * cos_t)
        steps.append(f"  s = W / (F×cosθ) = {_fmt(W)} / ({_fmt(F)} × cos({_fmt(theta_deg)}°)) = {_fmt(s)} m")
        conclusion = f"位移 s = {_fmt(s)} m"
        result = {"displacement": round(s, 4)}

    return {"formula": "work_done", "steps": steps, "result": result, "conclusion": conclusion}


@formula("uniform_acceleration", "匀变速直线运动 v=v₀+at, s=v₀t+½at²", {
    "initial_velocity": ("初速度", "m/s", None),
    "acceleration": ("加速度", "m/s²", None),
    "time": ("时间", "s", None),
    "final_velocity": ("末速度", "m/s", None),
    "displacement": ("位移", "m", None),
}, scenarios="匀加速/匀减速运动、刹车、加速、已知初速度和加速度求末速度和位移", state_outputs=["time", "displacement", "final_velocity", "acceleration"])
def uniform_acceleration(params):
    v0 = params.get("initial_velocity")
    a = params.get("acceleration")
    t = params.get("time")
    vf = params.get("final_velocity")
    s = params.get("displacement")

    steps = ["【已知条件】"]
    for name, val, unit in [("初速度 v₀", v0, "m/s"), ("加速度 a", a, "m/s²"),
                             ("时间 t", t, "s"), ("末速度 v", vf, "m/s"), ("位移 s", s, "m")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")

    steps.append("")
    steps.append("【计算过程】")

    # 根据已知量推导未知量
    known = {k: v for k, v in [("v0", v0), ("a", a), ("t", t), ("vf", vf), ("s", s)] if v is not None}

    calc_steps = []

    # 如果有v0和a和t，可以算全部
    if v0 is not None and a is not None and t is not None:
        vf = v0 + a * t
        s = v0 * t + 0.5 * a * t**2
        calc_steps.append(f"  1. 末速度 v = v₀ + at = {_fmt(v0)} + {_fmt(a)} × {_fmt(t)} = {_fmt(vf)} m/s")
        calc_steps.append(f"  2. 位移 s = v₀t + ½at² = {_fmt(v0)}×{_fmt(t)} + 0.5×{_fmt(a)}×{_fmt(t)}² = {_fmt(s)} m")
        conclusion = f"末速度 {_fmt(vf)} m/s，位移 {_fmt(s)} m"
        result = {"final_velocity": round(vf, 4), "displacement": round(s, 4)}
    elif v0 is not None and vf is not None and t is not None:
        a = (vf - v0) / t
        s = v0 * t + 0.5 * a * t**2
        calc_steps.append(f"  1. 加速度 a = (v - v₀) / t = ({_fmt(vf)} - {_fmt(v0)}) / {_fmt(t)} = {_fmt(a, 4)} m/s²")
        calc_steps.append(f"  2. 位移 s = v₀t + ½at² = {_fmt(v0)}×{_fmt(t)} + 0.5×{_fmt(a, 4)}×{_fmt(t)}² = {_fmt(s)} m")
        conclusion = f"加速度 {_fmt(a, 4)} m/s²，位移 {_fmt(s)} m"
        result = {"acceleration": round(a, 4), "displacement": round(s, 4)}
    elif v0 is not None and a is not None and vf is not None:
        t = (vf - v0) / a
        s = v0 * t + 0.5 * a * t**2
        calc_steps.append(f"  1. 时间 t = (v - v₀) / a = ({_fmt(vf)} - {_fmt(v0)}) / {_fmt(a)} = {_fmt(t, 4)} s")
        calc_steps.append(f"  2. 位移 s = v₀t + ½at² = {_fmt(v0)}×{_fmt(t, 4)} + 0.5×{_fmt(a)}×{_fmt(t, 4)}² = {_fmt(s)} m")
        conclusion = f"时间 {_fmt(t, 4)} s，位移 {_fmt(s)} m"
        result = {"time": round(t, 4), "displacement": round(s, 4)}
    elif vf is not None and a is not None and t is not None:
        v0 = vf - a * t
        s = v0 * t + 0.5 * a * t**2
        calc_steps.append(f"  1. 初速度 v₀ = v - at = {_fmt(vf)} - {_fmt(a)}×{_fmt(t)} = {_fmt(v0)} m/s")
        calc_steps.append(f"  2. 位移 s = v₀t + ½at² = {_fmt(v0)}×{_fmt(t)} + 0.5×{_fmt(a)}×{_fmt(t)}² = {_fmt(s)} m")
        conclusion = f"初速度 {_fmt(v0)} m/s，位移 {_fmt(s)} m"
        result = {"initial_velocity": round(v0, 4), "displacement": round(s, 4)}
    else:
        return {"error": "匀变速直线运动需要至少3个已知量（从v₀, a, t, v, s中选3个）"}

    steps.extend(calc_steps)
    return {"formula": "uniform_acceleration", "steps": steps, "result": result, "conclusion": conclusion}


@formula("momentum_impulse", "动量与冲量 p=mv, FΔt=Δp", {
    "mass": ("物体质量", "kg", None),
    "velocity": ("速度", "m/s", None),
    "initial_velocity": ("初速度", "m/s", None),
    "final_velocity": ("末速度", "m/s", None),
    "force": ("力", "N", None),
    "time": ("作用时间", "s", None),
}, scenarios="动量计算、冲量、碰撞力、动量变化、FΔt=Δp", state_outputs=["force"])
def momentum_impulse(params):
    m = params.get("mass")
    v = params.get("velocity")
    v0 = params.get("initial_velocity")
    vf = params.get("final_velocity")
    F = params.get("force")
    t = params.get("time")

    steps = ["【已知条件】"]
    for name, val, unit in [("质量 m", m, "kg"), ("速度 v", v, "m/s"),
                             ("初速度 v₀", v0, "m/s"), ("末速度 v", vf, "m/s"),
                             ("力 F", F, "N"), ("时间 Δt", t, "s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")

    steps.append("")
    steps.append("【计算过程】")

    # 模式1：简单动量计算 p=mv
    if m is not None and v is not None and v0 is None and vf is None and F is None and t is None:
        p = m * v
        steps.append(f"  动量 p = mv = {_fmt(m)} × {_fmt(v)} = {_fmt(p)} kg·m/s")
        conclusion = f"动量 p = {_fmt(p)} kg·m/s"
        result = {"momentum": round(p, 4)}

    # 模式2：冲量定理 FΔt = Δp = m(vf - v0)
    elif m is not None and v0 is not None and vf is not None:
        dp = m * (vf - v0)
        steps.append(f"  1. 动量变化 Δp = m(v - v₀) = {_fmt(m)} × ({_fmt(vf)} - {_fmt(v0)}) = {_fmt(dp)} kg·m/s")
        if F is not None and t is None:
            t = abs(dp / F) if F != 0 else None
            if t is not None:
                steps.append(f"  2. 作用时间 Δt = Δp / F = {_fmt(dp)} / {_fmt(F)} = {_fmt(t, 4)} s")
                conclusion = f"动量变化 {_fmt(dp)} kg·m/s，作用时间 {_fmt(t, 4)} s"
                result = {"momentum_change": round(dp, 4), "time": round(t, 4)}
            else:
                conclusion = f"动量变化 {_fmt(dp)} kg·m/s，力为0无法计算时间"
                result = {"momentum_change": round(dp, 4)}
        elif t is not None and F is None:
            F = dp / t
            steps.append(f"  2. 平均力 F = Δp / Δt = {_fmt(dp)} / {_fmt(t)} = {_fmt(F)} N")
            conclusion = f"动量变化 {_fmt(dp)} kg·m/s，平均力 {_fmt(F)} N"
            result = {"momentum_change": round(dp, 4), "force": round(F, 4)}
        else:
            conclusion = f"动量变化 Δp = {_fmt(dp)} kg·m/s"
            result = {"momentum_change": round(dp, 4)}

    # 模式3：已知力和时间求冲量
    elif F is not None and t is not None:
        impulse = F * t
        steps.append(f"  冲量 I = F × Δt = {_fmt(F)} × {_fmt(t)} = {_fmt(impulse)} N·s")
        if m is not None and v0 is not None:
            vf = v0 + impulse / m
            steps.append(f"  末速度 v = v₀ + I/m = {_fmt(v0)} + {_fmt(impulse)}/{_fmt(m)} = {_fmt(vf)} m/s")
            conclusion = f"冲量 {_fmt(impulse)} N·s，末速度 {_fmt(vf)} m/s"
            result = {"impulse": round(impulse, 4), "final_velocity": round(vf, 4)}
        else:
            conclusion = f"冲量 I = {_fmt(impulse)} N·s"
            result = {"impulse": round(impulse, 4)}
    else:
        return {"error": "动量冲量计算需要更多参数，请提供：(m,v) 或 (m,v₀,vf) 或 (F,Δt)"}

    return {"formula": "momentum_impulse", "steps": steps, "result": result, "conclusion": conclusion}


@formula("inclined_plane", "斜面问题：沿斜面受力与运动分析", {
    "mass": ("物体质量", "kg", None),
    "angle": ("斜面角度", "度", None),
    "friction_coeff": ("摩擦系数", "", 0),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "applied_force": ("沿斜面方向的额外推力", "N", 0),
}, scenarios="斜面/坡/上坡/下坡/倾斜面上的受力与运动", conflicts="水平面推物体用can_push，不要用这个", state_outputs=["acceleration", "net_force"])
def inclined_plane(params):
    m = params["mass"]
    theta_deg = params["angle"]
    mu = params.get("friction_coeff", 0)
    g = params.get("gravity", G)
    F_ext = params.get("applied_force", 0)

    theta = math.radians(theta_deg)

    mg = m * g
    mg_parallel = mg * math.sin(theta)
    mg_perpendicular = mg * math.cos(theta)
    N = mg_perpendicular
    f = mu * N

    steps = [
        "【已知条件】",
        f"  物体质量 m = {_fmt(m)} kg",
        f"  斜面角度 θ = {_fmt(theta_deg)}°",
        f"  摩擦系数 μ = {mu}",
        f"  重力加速度 g = {_fmt(g)} m/s²",
        f"  沿斜面推力 F_ext = {_fmt(F_ext)} N",
        "",
        "【计算过程】",
        f"  1. 重力 mg = {_fmt(m)} × {_fmt(g)} = {_fmt(mg)} N",
        f"  2. 沿斜面分力 mg·sinθ = {_fmt(mg)} × sin({_fmt(theta_deg)}°) = {_fmt(mg_parallel)} N（沿斜面向下）",
        f"  3. 垂直斜面分力 mg·cosθ = {_fmt(mg)} × cos({_fmt(theta_deg)}°) = {_fmt(mg_perpendicular)} N",
        f"  4. 法向力 N = mg·cosθ = {_fmt(N)} N",
        f"  5. 摩擦力 f = μN = {mu} × {_fmt(N)} = {_fmt(f)} N",
    ]

    # 合力：推力向上为正，重力分力向下为负，摩擦力方向取决于运动趋势
    net_down = mg_parallel - F_ext
    if net_down > 0:
        # 有下滑趋势，摩擦力向上
        F_net = net_down - f
        direction = "沿斜面向下"
        steps.append(f"  6. 有下滑趋势，摩擦力方向沿斜面向上")
        steps.append(f"  7. 合力 F_net = mg·sinθ - F_ext - f = {_fmt(mg_parallel)} - {_fmt(F_ext)} - {_fmt(f)} = {_fmt(F_net)} N")
    else:
        # 有上滑趋势或静止，摩擦力向下
        F_net = F_ext - mg_parallel - f
        direction = "沿斜面向上"
        steps.append(f"  6. 有上滑趋势/推力更大，摩擦力方向沿斜面向下")
        steps.append(f"  7. 合力 F_net = F_ext - mg·sinθ - f = {_fmt(F_ext)} - {_fmt(mg_parallel)} - {_fmt(f)} = {_fmt(F_net)} N")

    if abs(F_net) < 1e-10:
        steps.append(f"  8. 合力为0，物体静止在斜面上")
        conclusion = f"物体静止在斜面上，合力为0"
        result = {"state": "静止", "net_force": 0}
    else:
        a = abs(F_net) / m
        steps.append(f"  8. 加速度 a = |F_net| / m = {_fmt(abs(F_net))} / {_fmt(m)} = {_fmt(a, 4)} m/s²（{direction}）")
        conclusion = f"物体{direction}加速运动，加速度 = {_fmt(a, 4)} m/s²"
        result = {"state": "加速运动", "acceleration": round(a, 4), "direction": direction, "net_force": round(abs(F_net), 4)}

    return {"formula": "inclined_plane", "steps": steps, "result": result, "conclusion": conclusion}


@formula("buoyancy", "浮力计算 F_浮=ρ液gV排", {
    "fluid_density": ("液体密度", "kg/m³", None),
    "displaced_volume": ("排开液体体积", "m³", None),
    "object_mass": ("物体质量", "kg", None),
    "object_density": ("物体密度", "kg/m³", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="浮力、浮沉判断、物体在液体中、排水量", state_outputs=["buoyancy"])
def buoyancy(params):
    rho_fluid = params.get("fluid_density")
    V_disp = params.get("displaced_volume")
    m_obj = params.get("object_mass")
    rho_obj = params.get("object_density")
    g = params.get("gravity", G)

    steps = ["【已知条件】"]
    if rho_fluid is not None:
        steps.append(f"  液体密度 ρ液 = {_fmt(rho_fluid)} kg/m³")
    if V_disp is not None:
        steps.append(f"  排开体积 V排 = {_fmt(V_disp)} m³")
    if m_obj is not None:
        steps.append(f"  物体质量 m = {_fmt(m_obj)} kg")
    if rho_obj is not None:
        steps.append(f"  物体密度 ρ物 = {_fmt(rho_obj)} kg/m³")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    # 如果没有V_disp但有m_obj和rho_obj
    if V_disp is None and m_obj is not None and rho_obj is not None:
        V_disp = m_obj / rho_obj
        steps.append(f"  1. 物体体积 V = m / ρ物 = {_fmt(m_obj)} / {_fmt(rho_obj)} = {_fmt(V_disp)} m³")

    if rho_fluid is None or V_disp is None:
        return {"error": "浮力计算需要液体密度和排开体积（或物体质量+物体密度）"}

    F_buoy = rho_fluid * g * V_disp
    step_num = 2 if V_disp is None and m_obj is not None and rho_obj is not None else 1
    steps.append(f"  {step_num}. 浮力 F浮 = ρ液gV排 = {_fmt(rho_fluid)} × {_fmt(g)} × {_fmt(V_disp)} = {_fmt(F_buoy)} N")

    # 判断浮沉
    if m_obj is not None:
        G_obj = m_obj * g
        steps.append(f"  {step_num + 1}. 重力 G = mg = {_fmt(m_obj)} × {_fmt(g)} = {_fmt(G_obj)} N")
        if F_buoy > G_obj:
            steps.append(f"  {step_num + 2}. F浮({_fmt(F_buoy)} N) > G({_fmt(G_obj)} N) → 物体上浮")
            conclusion = f"浮力 {_fmt(F_buoy)} N > 重力 {_fmt(G_obj)} N，物体上浮"
            result = {"buoyancy": round(F_buoy, 4), "gravity": round(G_obj, 4), "state": "上浮"}
        elif abs(F_buoy - G_obj) < 1e-10:
            steps.append(f"  {step_num + 2}. F浮({_fmt(F_buoy)} N) = G({_fmt(G_obj)} N) → 物体悬浮")
            conclusion = f"浮力 {_fmt(F_buoy)} N = 重力 {_fmt(G_obj)} N，物体悬浮"
            result = {"buoyancy": round(F_buoy, 4), "gravity": round(G_obj, 4), "state": "悬浮"}
        else:
            steps.append(f"  {step_num + 2}. F浮({_fmt(F_buoy)} N) < G({_fmt(G_obj)} N) → 物体下沉")
            conclusion = f"浮力 {_fmt(F_buoy)} N < 重力 {_fmt(G_obj)} N，物体下沉"
            result = {"buoyancy": round(F_buoy, 4), "gravity": round(G_obj, 4), "state": "下沉"}
    else:
        conclusion = f"浮力 F浮 = {_fmt(F_buoy)} N"
        result = {"buoyancy": round(F_buoy, 4)}

    return {"formula": "buoyancy", "steps": steps, "result": result, "conclusion": conclusion}


@formula("circular_motion", "圆周运动：向心力、线速度、角速度、周期", {
    "mass": ("物体质量", "kg", None),
    "radius": ("圆周半径", "m", None),
    "velocity": ("线速度", "m/s", None),
    "angular_velocity": ("角速度", "rad/s", None),
    "period": ("周期", "s", None),
    "centripetal_force": ("向心力", "N", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="圆周运动、旋转、转弯、向心力、离心力、钟摆/旋转木马/转弯半径", conflicts="斜面上的圆周运动需结合inclined_plane", state_outputs=["centripetal_acceleration", "centripetal_force", "angular_velocity", "period"])
def circular_motion(params):
    m = params.get("mass")
    r = params.get("radius")
    v = params.get("velocity")
    omega = params.get("angular_velocity")
    T = params.get("period")
    Fc = params.get("centripetal_force")
    g = params.get("gravity", G)

    steps = ["【已知条件】"]
    for name, val, unit in [("物体质量 m", m, "kg"), ("半径 r", r, "m"),
                             ("线速度 v", v, "m/s"), ("角速度 ω", omega, "rad/s"),
                             ("周期 T", T, "s"), ("向心力 Fc", Fc, "N")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    # 从已有参数推导缺失量
    # v, omega, T, r 之间的关系：v = ωr = 2πr/T
    step_n = 1

    # 先尝试从已知量补全 v, omega, T, r 中的缺失量
    if r is not None and omega is not None and v is None:
        v = omega * r
        steps.append(f"  {step_n}. 线速度 v = ωr = {_fmt(omega)} × {_fmt(r)} = {_fmt(v)} m/s")
        step_n += 1
    elif r is not None and T is not None and v is None:
        v = 2 * math.pi * r / T
        steps.append(f"  {step_n}. 线速度 v = 2πr/T = 2π × {_fmt(r)} / {_fmt(T)} = {_fmt(v, 4)} m/s")
        step_n += 1
    elif v is not None and r is not None and omega is None:
        omega = v / r
        steps.append(f"  {step_n}. 角速度 ω = v/r = {_fmt(v)} / {_fmt(r)} = {_fmt(omega, 4)} rad/s")
        step_n += 1
    elif v is not None and r is not None and T is None:
        T = 2 * math.pi * r / v
        steps.append(f"  {step_n}. 周期 T = 2πr/v = 2π × {_fmt(r)} / {_fmt(v)} = {_fmt(T, 4)} s")
        step_n += 1
    elif v is not None and omega is not None and r is None:
        r = v / omega
        steps.append(f"  {step_n}. 半径 r = v/ω = {_fmt(v)} / {_fmt(omega)} = {_fmt(r)} m")
        step_n += 1
    elif omega is not None and T is None:
        T = 2 * math.pi / omega
        steps.append(f"  {step_n}. 周期 T = 2π/ω = 2π / {_fmt(omega)} = {_fmt(T, 4)} s")
        step_n += 1
    elif T is not None and omega is None:
        omega = 2 * math.pi / T
        steps.append(f"  {step_n}. 角速度 ω = 2π/T = 2π / {_fmt(T)} = {_fmt(omega, 4)} rad/s")
        step_n += 1

    # 计算向心力
    # 需要 m, v, r 或 m, omega, r 或 m, v, r 给出 Fc
    if m is not None and v is not None and r is not None:
        Fc_calc = m * v**2 / r
        steps.append(f"  {step_n}. 向心力 Fc = mv²/r = {_fmt(m)} × {_fmt(v)}² / {_fmt(r)} = {_fmt(Fc_calc)} N")
        step_n += 1

        # 向心加速度
        ac = v**2 / r
        steps.append(f"  {step_n}. 向心加速度 ac = v²/r = {_fmt(v)}² / {_fmt(r)} = {_fmt(ac, 4)} m/s²")
        step_n += 1

        # 与重力比较（常见问题：转多快才会飞出去？）
        G_obj = m * g
        ratio = Fc_calc / G_obj if G_obj > 0 else 0
        steps.append(f"  {step_n}. 向心力与重力比 Fc/mg = {_fmt(Fc_calc)} / {_fmt(G_obj)} = {_fmt(ratio, 4)}")
        step_n += 1

        # 转速 RPM
        if T is not None:
            rpm = 60 / T
            steps.append(f"  {step_n}. 转速 = 60/T = 60 / {_fmt(T, 4)} = {_fmt(rpm, 2)} 转/分")

        conclusion = f"向心力 {_fmt(Fc_calc)} N，向心加速度 {_fmt(ac, 4)} m/s²"
        result = {"centripetal_force": round(Fc_calc, 4), "centripetal_acceleration": round(ac, 4),
                  "velocity": round(v, 4), "radius": round(r, 4)}
        if T is not None:
            result["period"] = round(T, 4)
            result["rpm"] = round(60/T, 2)

    elif Fc is not None and m is not None and r is not None:
        # 已知向心力求速度
        v = math.sqrt(Fc * r / m)
        steps.append(f"  {step_n}. 线速度 v = √(Fc·r/m) = √({_fmt(Fc)} × {_fmt(r)} / {_fmt(m)}) = {_fmt(v)} m/s")
        step_n += 1
        omega = v / r
        steps.append(f"  {step_n}. 角速度 ω = v/r = {_fmt(v)} / {_fmt(r)} = {_fmt(omega, 4)} rad/s")
        step_n += 1
        T = 2 * math.pi * r / v
        steps.append(f"  {step_n}. 周期 T = 2πr/v = {_fmt(T, 4)} s")

        conclusion = f"需要线速度 {_fmt(v)} m/s（角速度 {_fmt(omega, 4)} rad/s，周期 {_fmt(T, 4)} s）"
        result = {"velocity": round(v, 4), "angular_velocity": round(omega, 4),
                  "period": round(T, 4), "rpm": round(60/T, 2)}

    elif Fc is not None and m is not None and v is not None:
        # 已知向心力和速度求半径
        r = m * v**2 / Fc
        steps.append(f"  {step_n}. 半径 r = mv²/Fc = {_fmt(m)} × {_fmt(v)}² / {_fmt(Fc)} = {_fmt(r)} m")
        step_n += 1
        omega = v / r
        steps.append(f"  {step_n}. 角速度 ω = v/r = {_fmt(v)} / {_fmt(r)} = {_fmt(omega, 4)} rad/s")

        conclusion = f"需要半径 {_fmt(r)} m"
        result = {"radius": round(r, 4), "angular_velocity": round(omega, 4)}

    else:
        return {"error": "圆周运动需要更多参数。请提供：(m, v, r) 或 (m, ω, r) 或 (m, T, r) 等组合"}

    return {"formula": "circular_motion", "steps": steps, "result": result, "conclusion": conclusion}


@formula("hooke_law", "胡克定律 F=kx（弹簧弹力与形变量）", {
    "spring_constant": ("弹簧劲度系数k", "N/m", None),
    "displacement": ("形变量x", "m", None),
    "force": ("弹力F", "N", None),
    "mass": ("悬挂物质量", "kg", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "original_length": ("弹簧原长", "m", None),
    "stretched_length": ("弹簧拉伸后长度", "m", None),
}, scenarios="弹簧、弹力、形变、伸长、压缩、蹦床、弹性、弹簧秤", state_outputs=["displacement"])
def hooke_law(params):
    k = params.get("spring_constant")
    x = params.get("displacement")
    F = params.get("force")
    m = params.get("mass")
    g = params.get("gravity", G)
    L0 = params.get("original_length")
    L1 = params.get("stretched_length")

    steps = ["【已知条件】"]
    for name, val, unit in [("劲度系数 k", k, "N/m"), ("形变量 x", x, "m"),
                             ("弹力 F", F, "N"), ("悬挂物质量 m", m, "kg"),
                             ("弹簧原长 L₀", L0, "m"), ("拉伸后长度 L₁", L1, "m")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    step_n = 1

    # 从原长和拉伸后长度计算形变量
    if x is None and L0 is not None and L1 is not None:
        x = abs(L1 - L0)
        stretch_type = "伸长" if L1 > L0 else "压缩"
        steps.append(f"  {step_n}. 形变量 x = |L₁ - L₀| = |{_fmt(L1)} - {_fmt(L0)}| = {_fmt(x)} m（{stretch_type}）")
        step_n += 1

    # 如果没给力但给了悬挂物质量，弹力=重力
    if F is None and x is not None and m is not None and k is None:
        F = m * g
        steps.append(f"  {step_n}. 弹力 = 重力 F = mg = {_fmt(m)} × {_fmt(g)} = {_fmt(F)} N（竖直悬挂平衡）")
        step_n += 1

    # F = kx 核心计算
    if k is not None and x is not None and F is None:
        F = k * x
        steps.append(f"  {step_n}. 弹力 F = kx = {_fmt(k)} × {_fmt(x)} = {_fmt(F)} N")
        step_n += 1
        conclusion = f"弹力 F = {_fmt(F)} N"
        result = {"force": round(F, 4), "displacement": round(x, 4), "spring_constant": round(k, 4)}

    elif k is not None and F is not None and x is None:
        x = F / k
        steps.append(f"  {step_n}. 形变量 x = F/k = {_fmt(F)} / {_fmt(k)} = {_fmt(x)} m")
        step_n += 1
        # 换算为厘米
        steps.append(f"  {step_n}. 换算：{_fmt(x)} m = {_fmt(x * 100)} cm")
        step_n += 1
        conclusion = f"形变量 x = {_fmt(x)} m（{_fmt(x * 100)} cm）"
        result = {"displacement": round(x, 4), "displacement_cm": round(x * 100, 2), "spring_constant": round(k, 4)}

    elif F is not None and x is not None and k is None:
        k = F / x
        steps.append(f"  {step_n}. 劲度系数 k = F/x = {_fmt(F)} / {_fmt(x)} = {_fmt(k)} N/m")
        step_n += 1
        conclusion = f"劲度系数 k = {_fmt(k)} N/m"
        result = {"spring_constant": round(k, 4), "displacement": round(x, 4)}

    elif m is not None and x is not None and k is None and F is None:
        # 竖直悬挂：F = mg = kx
        F = m * g
        k = F / x
        steps.append(f"  {step_n}. 弹力 = 重力 F = mg = {_fmt(m)} × {_fmt(g)} = {_fmt(F)} N")
        step_n += 1
        steps.append(f"  {step_n}. 劲度系数 k = F/x = {_fmt(F)} / {_fmt(x)} = {_fmt(k)} N/m")
        step_n += 1
        conclusion = f"劲度系数 k = {_fmt(k)} N/m（竖直悬挂平衡时弹力=重力）"
        result = {"spring_constant": round(k, 4), "force": round(F, 4)}

    elif m is not None and k is not None and x is None and F is None:
        # 竖直悬挂：mg = kx
        F = m * g
        x = F / k
        steps.append(f"  {step_n}. 弹力 = 重力 F = mg = {_fmt(m)} × {_fmt(g)} = {_fmt(F)} N")
        step_n += 1
        steps.append(f"  {step_n}. 形变量 x = F/k = {_fmt(F)} / {_fmt(k)} = {_fmt(x)} m")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(x)} m = {_fmt(x * 100)} cm")
        step_n += 1
        conclusion = f"形变量 x = {_fmt(x)} m（{_fmt(x * 100)} cm）"
        result = {"displacement": round(x, 4), "displacement_cm": round(x * 100, 2), "force": round(F, 4)}

    else:
        return {"error": "胡克定律 F=kx 需要提供至少两个已知量（k, x, F），或悬挂物质量m配合其中之一"}

    # 弹性势能 Ep = ½kx²
    if x is not None and k is not None:
        Ep = 0.5 * k * x**2
        steps.append(f"  {step_n}. 弹性势能 Ep = ½kx² = 0.5 × {_fmt(k)} × {_fmt(x)}² = {_fmt(Ep)} J")
        result["elastic_potential_energy"] = round(Ep, 4)

    return {"formula": "hooke_law", "steps": steps, "result": result, "conclusion": conclusion}


@formula("spring_launch", "弹簧发射：压缩弹簧释放弹丸，求发射速度（弹性势能→动能）", {
    "spring_constant": ("劲度系数k", "N/m", None),
    "compression": ("压缩量x", "m", None),
    "mass": ("弹丸质量m", "kg", None),
    "elastic_potential_energy": ("弹性势能Ep", "J", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="弹簧发射、弹簧枪、弹射、弹簧弹丸、压缩弹簧释放、蹦床弹射、弹簧弹出速度", conflicts="只求弹力/形变用hooke_law；弹簧发射求速度用本公式", state_outputs=["velocity"])
def spring_launch(params):
    k = params.get("spring_constant")
    x = params.get("compression")
    m = params.get("mass")
    Ep = params.get("elastic_potential_energy")
    g = params.get("gravity", G)

    steps = ["【已知条件】"]
    if k is not None:
        steps.append(f"  劲度系数 k = {_fmt(k)} N/m")
    if x is not None:
        steps.append(f"  压缩量 x = {_fmt(x)} m")
        steps.append(f"  （换算：{_fmt(x)} m = {_fmt(x * 100)} cm）")
    if m is not None:
        steps.append(f"  弹丸质量 m = {_fmt(m)} kg")
    if Ep is not None:
        steps.append(f"  弹性势能 Ep = {_fmt(Ep)} J")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")

    step_n = 1

    # ---- 计算弹性势能 Ep ----
    if Ep is None:
        if k is not None and x is not None:
            Ep = 0.5 * k * x**2
            steps.append(f"  {step_n}. 弹性势能 Ep = ½kx² = 0.5 × {_fmt(k)} × {_fmt(x)}² = {_fmt(Ep)} J")
            step_n += 1
        else:
            return {"error": "弹簧发射需要提供劲度系数k和压缩量x（或直接给出弹性势能Ep）"}

    # ---- 能量守恒：Ep = ½mv² → v = √(2Ep/m) ----
    if m is None:
        return {"error": "弹簧发射需要提供弹丸质量m才能计算发射速度"}

    v = math.sqrt(2 * Ep / m)
    steps.append(f"  {step_n}. 弹性势能→动能：Ep = ½mv²")
    step_n += 1
    steps.append(f"  {step_n}. 发射速度 v = √(2Ep/m) = √(2 × {_fmt(Ep)} / {_fmt(m)}) = {_fmt(v, 4)} m/s")
    step_n += 1

    # ---- 附加：等效高度 ----
    h_equiv = v**2 / (2 * g)
    steps.append(f"  {step_n}. 等效竖直上抛高度 h = v²/(2g) = {_fmt(v, 4)}² / (2 × {_fmt(g)}) = {_fmt(h_equiv)} m")
    step_n += 1

    floors = h_equiv / 3
    if floors >= 1:
        steps.append(f"  {step_n}. 直观对比：{_fmt(h_equiv)} m ≈ {_fmt(floors, 1)} 层楼高度")
        step_n += 1

    # ---- 附加：如果给了k和x，也输出弹力 ----
    result = {
        "velocity": round(v, 4),
        "elastic_potential_energy": round(Ep, 4),
        "equivalent_height": round(h_equiv, 4),
    }
    if k is not None and x is not None:
        F = k * x
        steps.append(f"  {step_n}. 弹力 F = kx = {_fmt(k)} × {_fmt(x)} = {_fmt(F)} N")
        result["spring_force"] = round(F, 4)

    conclusion = f"发射速度 v = {_fmt(v, 4)} m/s，弹性势能 Ep = {_fmt(Ep)} J，等效高度 {_fmt(h_equiv)} m"

    return {"formula": "spring_launch", "steps": steps, "result": result, "conclusion": conclusion}


@formula("universal_gravitation", "万有引力 F=GMm/r²", {
    "mass1": ("天体1质量", "kg", None),
    "mass2": ("天体2质量", "kg", None),
    "distance": ("两天体间距", "m", None),
    "force": ("万有引力", "N", None),
    "orbital_velocity": ("轨道速度", "m/s", None),
    "orbital_period": ("轨道周期", "s", None),
}, scenarios="万有引力、行星运动、卫星轨道、引力计算、天体、轨道速度、同步卫星、宇宙速度", conflicts="地面附近的重力用newton_second_law，不要用这个", state_outputs=[])
def universal_gravitation(params):
    # 万有引力常数
    G_const = 6.674e-11  # N·m²/kg²

    m1 = params.get("mass1")
    m2 = params.get("mass2")
    r = params.get("distance")
    F = params.get("force")
    v_orb = params.get("orbital_velocity")
    T_orb = params.get("orbital_period")

    steps = ["【已知条件】"]
    for name, val, unit in [("天体1质量 M", m1, "kg"), ("天体2质量 m", m2, "kg"),
                             ("间距 r", r, "m"), ("万有引力 F", F, "N"),
                             ("轨道速度 v", v_orb, "m/s"), ("轨道周期 T", T_orb, "s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  万有引力常数 G = 6.674×10⁻¹¹ N·m²/kg²")

    steps.append("")
    steps.append("【计算过程】")

    step_n = 1

    # ---- 模式1：已知M, m, r 求引力 ----
    if m1 is not None and m2 is not None and r is not None and F is None:
        F = G_const * m1 * m2 / r**2
        steps.append(f"  {step_n}. 万有引力 F = GMm/r² = 6.674×10⁻¹¹ × {_fmt(m1)} × {_fmt(m2)} / {_fmt(r)}² = {_fmt(F)} N")
        step_n += 1

        # 如果m1远大于m2（如行星-卫星），计算轨道速度和周期
        if m1 > m2 * 100:
            v_orb_calc = math.sqrt(G_const * m1 / r)
            steps.append(f"  {step_n}. 轨道速度 v = √(GM/r) = √(6.674×10⁻¹¹ × {_fmt(m1)} / {_fmt(r)}) = {_fmt(v_orb_calc)} m/s")
            step_n += 1
            T_orb_calc = 2 * math.pi * r / v_orb_calc
            steps.append(f"  {step_n}. 轨道周期 T = 2πr/v = 2π × {_fmt(r)} / {_fmt(v_orb_calc, 4)} = {_fmt(T_orb_calc, 4)} s")
            step_n += 1
            if T_orb_calc > 3600:
                hours = T_orb_calc / 3600
                steps.append(f"  {step_n}. 换算：{_fmt(T_orb_calc, 4)} s = {_fmt(hours, 2)} 小时")

            conclusion = f"万有引力 {_fmt(F)} N，轨道速度 {_fmt(v_orb_calc)} m/s，轨道周期 {_fmt(T_orb_calc, 4)} s"
            result = {"gravitational_force": F, "orbital_velocity": round(v_orb_calc, 4), "orbital_period": round(T_orb_calc, 4)}
        else:
            conclusion = f"万有引力 F = {_fmt(F)} N"
            result = {"gravitational_force": F}

    # ---- 模式2：已知M, r 求轨道速度（卫星绕行星） ----
    elif m1 is not None and r is not None and v_orb is not None and m2 is None:
        m2 = v_orb**2 * r / G_const
        F = G_const * m1 * m2 / r**2
        steps.append(f"  {step_n}. 由 v = √(GM/r) 推导：M = v²r/G")
        step_n += 1
        steps.append(f"  {step_n}. M = {_fmt(v_orb)}² × {_fmt(r)} / 6.674×10⁻¹¹ = {_fmt(m1)} kg（验证）")
        step_n += 1
        steps.append(f"  {step_n}. 万有引力 F = GMm/r² = {_fmt(F)} N")

        conclusion = f"万有引力 F = {_fmt(F)} N"
        result = {"gravitational_force": F, "orbital_velocity": round(v_orb, 4)}

    # ---- 模式3：已知M, r 求轨道周期 ----
    elif m1 is not None and r is not None and T_orb is not None and v_orb is None and m2 is None:
        v_orb = 2 * math.pi * r / T_orb
        steps.append(f"  {step_n}. 轨道速度 v = 2πr/T = 2π × {_fmt(r)} / {_fmt(T_orb)} = {_fmt(v_orb)} m/s")
        step_n += 1
        F_calc = m1 * v_orb**2 / r  # 向心力 = 引力
        steps.append(f"  {step_n}. 万有引力 = 向心力 F = Mv²/r = {_fmt(F_calc)} N")

        conclusion = f"轨道速度 {_fmt(v_orb)} m/s，所需向心力 {_fmt(F_calc)} N"
        result = {"orbital_velocity": round(v_orb, 4), "centripetal_force": round(F_calc, 4)}

    # ---- 模式4：已知F, m, M求距离 ----
    elif F is not None and m1 is not None and m2 is not None and r is None:
        r = math.sqrt(G_const * m1 * m2 / F)
        steps.append(f"  {step_n}. 间距 r = √(GMm/F) = √(6.674×10⁻¹¹ × {_fmt(m1)} × {_fmt(m2)} / {_fmt(F)}) = {_fmt(r)} m")

        conclusion = f"间距 r = {_fmt(r)} m"
        result = {"distance": round(r, 4)}

    else:
        return {"error": "万有引力计算需要更多参数。常见组合：(M, m, r)求引力、(M, r)求轨道速度/周期、(F, M, m)求距离"}

    return {"formula": "universal_gravitation", "steps": steps, "result": result, "conclusion": conclusion}


@formula("simple_pendulum", "单摆周期 T=2π√(L/g)", {
    "length": ("摆长", "m", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "period": ("周期", "s", None),
    "mass": ("摆锤质量", "kg", None),
    "amplitude_angle": ("最大摆角", "度", None),
}, scenarios="单摆、钟摆、秋千、摆动、摆长和周期关系", conflicts="弹簧振动用hooke_law，不要用这个", state_outputs=["period"])
def simple_pendulum(params):
    L = params.get("length")
    g = params.get("gravity", G)
    T = params.get("period")
    m = params.get("mass")
    theta_max = params.get("amplitude_angle")

    steps = ["【已知条件】"]
    if L is not None:
        steps.append(f"  摆长 L = {_fmt(L)} m")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")
    if T is not None:
        steps.append(f"  周期 T = {_fmt(T)} s")
    if m is not None:
        steps.append(f"  摆锤质量 m = {_fmt(m)} kg")
    if theta_max is not None:
        steps.append(f"  最大摆角 θ = {_fmt(theta_max)}°")

    steps.append("")
    steps.append("【计算过程】")

    step_n = 1

    # 大角度提示
    if theta_max is not None and theta_max > 15:
        steps.append(f"  ⚠ 最大摆角 {_fmt(theta_max)}° > 15°，单摆近似公式误差较大，结果仅供参考")
        step_n += 1

    # ---- 模式1：已知摆长求周期 ----
    if L is not None and T is None:
        T = 2 * math.pi * math.sqrt(L / g)
        steps.append(f"  {step_n}. 周期 T = 2π√(L/g) = 2π × √({_fmt(L)} / {_fmt(g)}) = {_fmt(T, 4)} s")
        step_n += 1

        # 频率
        f = 1 / T
        steps.append(f"  {step_n}. 频率 f = 1/T = 1 / {_fmt(T, 4)} = {_fmt(f, 4)} Hz")
        step_n += 1

        # 最大速度（如果有角度信息）
        if theta_max is not None:
            theta_rad = math.radians(theta_max)
            v_max = math.sqrt(2 * g * L * (1 - math.cos(theta_rad)))
            h_max = L * (1 - math.cos(theta_rad))
            steps.append(f"  {step_n}. 最大摆高 h = L(1-cosθ) = {_fmt(L)} × (1 - cos({_fmt(theta_max)}°)) = {_fmt(h_max, 4)} m")
            step_n += 1
            steps.append(f"  {step_n}. 最低点速度 v_max = √(2gh) = √(2 × {_fmt(g)} × {_fmt(h_max, 4)}) = {_fmt(v_max, 4)} m/s")
            step_n += 1

            # 动能（如果有质量）
            if m is not None:
                KE_max = 0.5 * m * v_max**2
                PE_max = m * g * h_max
                steps.append(f"  {step_n}. 最低点动能 KE = ½mv² = {_fmt(KE_max, 4)} J")
                step_n += 1
                steps.append(f"  {step_n}. 最高点势能 PE = mgh = {_fmt(PE_max, 4)} J")
                result = {"period": round(T, 4), "frequency": round(f, 4),
                          "max_height": round(h_max, 4), "max_velocity": round(v_max, 4),
                          "max_kinetic_energy": round(KE_max, 4), "max_potential_energy": round(PE_max, 4)}
            else:
                result = {"period": round(T, 4), "frequency": round(f, 4),
                          "max_height": round(h_max, 4), "max_velocity": round(v_max, 4)}
        else:
            result = {"period": round(T, 4), "frequency": round(f, 4)}

        conclusion = f"周期 T = {_fmt(T, 4)} s（频率 {_fmt(f, 4)} Hz）"

    # ---- 模式2：已知周期求摆长 ----
    elif T is not None and L is None:
        L = g * (T / (2 * math.pi))**2
        steps.append(f"  {step_n}. 摆长 L = g(T/2π)² = {_fmt(g)} × ({_fmt(T)} / 2π)² = {_fmt(L)} m")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(L)} m = {_fmt(L * 100)} cm")

        conclusion = f"摆长 L = {_fmt(L)} m（{_fmt(L * 100)} cm）"
        result = {"length": round(L, 4), "length_cm": round(L * 100, 2)}

    elif L is not None and T is not None:
        # 验证：计算理论周期与给定周期是否一致
        T_calc = 2 * math.pi * math.sqrt(L / g)
        steps.append(f"  {step_n}. 理论周期 T = 2π√(L/g) = {_fmt(T_calc, 4)} s")
        step_n += 1
        diff_pct = abs(T_calc - T) / T * 100 if T != 0 else 0
        steps.append(f"  {step_n}. 给定周期 {_fmt(T)} s vs 理论周期 {_fmt(T_calc, 4)} s，偏差 {_fmt(diff_pct, 2)}%")

        conclusion = f"理论周期 {_fmt(T_calc, 4)} s，给定周期 {_fmt(T)} s，偏差 {_fmt(diff_pct, 2)}%"
        result = {"theoretical_period": round(T_calc, 4), "given_period": T, "deviation_percent": round(diff_pct, 2)}

    else:
        return {"error": "单摆计算需要提供摆长或周期（至少其一）。常见：给摆长求周期，或给周期求摆长"}

    # 质量说明
    if m is not None:
        steps.append(f"  注：单摆周期与摆锤质量无关（T=2π√(L/g)），质量仅影响能量计算")

    return {"formula": "simple_pendulum", "steps": steps, "result": result, "conclusion": conclusion}


@formula("work_energy", "功能定理/机械能守恒：动能+势能的转化", {
    "mass": ("物体质量", "kg", None),
    "velocity1": ("初速度（必传，静止释放时为0）", "m/s", None),
    "velocity2": ("末速度", "m/s", None),
    "height1": ("初高度", "m", None),
    "height2": ("末高度", "m", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "work_external": ("外力做功（非重力）", "J", None),
    "friction_work": ("摩擦力做功（已知值）", "J", None),
    "friction_coeff": ("动摩擦因数μ（用于计算摩擦做功）", "", None),
    "slope_angle": ("斜面倾角（度，用于计算法向力）", "度", None),
    "distance": ("位移/滑动距离（m，沿斜面/水平面/坑深/嵌入深度等，已知位移求阻力时必传）", "m", None),
    "resistance_force": ("已知的平均阻力大小（N，用于反推位移）", "N", None),
}, scenarios="功能定理、机械能守恒、能量转化、动能变势能、势能变动能、有摩擦的能量问题、高度和速度转换。有摩擦时传friction_coeff+slope_angle+distance，由公式内部计算摩擦做功。已知位移（坑深/嵌入深度/滑动距离）求阻力时传distance，公式用ΔE/d反推。已知阻力求位移时传resistance_force", state_outputs=["velocity", "distance", "average_resistance_force"])
def work_energy(params):
    m = params.get("mass")
    v1 = params.get("velocity1")
    v2 = params.get("velocity2")
    h1 = params.get("height1")
    h2 = params.get("height2")
    g = params.get("gravity", G)
    W_ext = params.get("work_external")
    W_fric = params.get("friction_work")
    F_resist = params.get("resistance_force")

    # 摩擦做功内部计算：当 friction_work 未给出，但有 μ + angle + distance 时
    friction_calc_steps = []
    if W_fric is None:
        mu = params.get("friction_coeff")
        angle = params.get("slope_angle")
        dist = params.get("distance")
        if mu is not None and dist is not None and m is not None:
            if angle is not None:
                # 斜面：法向力 N = mg·cos(θ)
                N = m * g * math.cos(math.radians(angle))
                f = mu * N
                W_fric = -f * dist
                friction_calc_steps.append(f"  摩擦力计算：μ={mu}, θ={angle}°, N=mg·cosθ={_fmt(m)}×{_fmt(g)}×cos({angle}°)={_fmt(N)} N")
                friction_calc_steps.append(f"  摩擦力 f = μN = {mu}×{_fmt(N)} = {_fmt(f)} N")
                friction_calc_steps.append(f"  摩擦做功 W_f = -f×s = -{_fmt(f)}×{_fmt(dist)} = {_fmt(W_fric)} J")
            else:
                # 水平面：法向力 N = mg
                N = m * g
                f = mu * N
                W_fric = -f * dist
                friction_calc_steps.append(f"  摩擦力计算：μ={mu}, N=mg={_fmt(m)}×{_fmt(g)}={_fmt(N)} N")
                friction_calc_steps.append(f"  摩擦力 f = μN = {mu}×{_fmt(N)} = {_fmt(f)} N")
                friction_calc_steps.append(f"  摩擦做功 W_f = -f×s = -{_fmt(f)}×{_fmt(dist)} = {_fmt(W_fric)} J")

    steps = ["【已知条件】"]
    for name, val, unit in [("物体质量 m", m, "kg"), ("初速度 v₁", v1, "m/s"),
                             ("末速度 v₂", v2, "m/s"), ("初高度 h₁", h1, "m"),
                             ("末高度 h₂", h2, "m"), ("外力做功 W_ext", W_ext, "J"),
                             ("摩擦力做功 W_fric", W_fric, "J")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    if F_resist is not None:
        steps.append(f"  已知平均阻力 F = {_fmt(F_resist)} N")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    # 插入摩擦做功的内部计算步骤
    if friction_calc_steps:
        steps.append("")
        steps.extend(friction_calc_steps)

    if m is None:
        return {"error": "功能定理计算需要物体质量m"}

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 计算初始和末态的动能
    KE1 = 0.5 * m * v1**2 if v1 is not None else None
    KE2 = 0.5 * m * v2**2 if v2 is not None else None

    # 计算初始和末态的势能
    PE1 = m * g * h1 if h1 is not None else None
    PE2 = m * g * h2 if h2 is not None else None

    if KE1 is not None:
        steps.append(f"  {step_n}. 初动能 KE₁ = ½mv₁² = 0.5 × {_fmt(m)} × {_fmt(v1)}² = {_fmt(KE1)} J")
        step_n += 1
    if PE1 is not None:
        steps.append(f"  {step_n}. 初势能 PE₁ = mgh₁ = {_fmt(m)} × {_fmt(g)} × {_fmt(h1)} = {_fmt(PE1)} J")
        step_n += 1
    if KE2 is not None:
        steps.append(f"  {step_n}. 末动能 KE₂ = ½mv₂² = 0.5 × {_fmt(m)} × {_fmt(v2)}² = {_fmt(KE2)} J")
        step_n += 1
    if PE2 is not None:
        steps.append(f"  {step_n}. 末势能 PE₂ = mgh₂ = {_fmt(m)} × {_fmt(g)} × {_fmt(h2)} = {_fmt(PE2)} J")
        step_n += 1

    # 机械能
    E1 = None
    E2 = None
    if KE1 is not None and PE1 is not None:
        E1 = KE1 + PE1
        steps.append(f"  {step_n}. 初机械能 E₁ = KE₁ + PE₁ = {_fmt(KE1)} + {_fmt(PE1)} = {_fmt(E1)} J")
        step_n += 1
    if KE2 is not None and PE2 is not None:
        E2 = KE2 + PE2
        steps.append(f"  {step_n}. 末机械能 E₂ = KE₂ + PE₂ = {_fmt(KE2)} + {_fmt(PE2)} = {_fmt(E2)} J")
        step_n += 1

    result = {}
    if KE1 is not None: result["KE1"] = round(KE1, 4)
    if KE2 is not None: result["KE2"] = round(KE2, 4)
    if PE1 is not None: result["PE1"] = round(PE1, 4)
    if PE2 is not None: result["PE2"] = round(PE2, 4)
    if E1 is not None: result["E1"] = round(E1, 4)
    if E2 is not None: result["E2"] = round(E2, 4)

    # ---- 模式1：两个状态都已知 → 求能量变化/摩擦力做功 ----
    if E1 is not None and E2 is not None:
        delta_E = E2 - E1
        steps.append(f"  {step_n}. 机械能变化 ΔE = E₂ - E₁ = {_fmt(E2)} - {_fmt(E1)} = {_fmt(delta_E)} J")
        step_n += 1

        if W_fric is not None:
            # 已知摩擦力做功
            W_other = delta_E - W_fric  # 功能定理：ΔE = W_ext + W_fric
            steps.append(f"  {step_n}. 由功能定理 ΔE = W_ext + W_fric")
            step_n += 1
            steps.append(f"  {step_n}. 外力做功 W_ext = ΔE - W_fric = {_fmt(delta_E)} - ({_fmt(W_fric)}) = {_fmt(W_other)} J")
            result["delta_E"] = round(delta_E, 4)
            result["work_external"] = round(W_other, 4)
            conclusion = f"机械能变化 {_fmt(delta_E)} J，摩擦力做功 {_fmt(W_fric)} J，外力做功 {_fmt(W_other)} J"
        elif W_ext is not None:
            W_fric_calc = delta_E - W_ext
            steps.append(f"  {step_n}. 由功能定理 ΔE = W_ext + W_fric")
            step_n += 1
            steps.append(f"  {step_n}. 摩擦力做功 W_fric = ΔE - W_ext = {_fmt(delta_E)} - {_fmt(W_ext)} = {_fmt(W_fric_calc)} J")
            result["delta_E"] = round(delta_E, 4)
            result["friction_work"] = round(W_fric_calc, 4)
            if W_fric_calc < 0:
                steps.append(f"  {step_n}. 摩擦力做负功（|W_fric| = {_fmt(abs(W_fric_calc))} J），机械能减少")
            conclusion = f"机械能变化 {_fmt(delta_E)} J，外力做功 {_fmt(W_ext)} J，摩擦力做功 {_fmt(W_fric_calc)} J"
        else:
            # 无外力无摩擦 → 机械能守恒
            if abs(delta_E) < 0.01:
                steps.append(f"  {step_n}. 机械能守恒：E₁ ≈ E₂（差值 {_fmt(delta_E)} J ≈ 0）")
                conclusion = f"机械能守恒，E₁ = E₂ = {_fmt(E1)} J"
            else:
                steps.append(f"  {step_n}. 机械能不守恒：ΔE = {_fmt(delta_E)} J")
                step_n += 1
                # 如果有 distance，计算平均阻力
                dist = params.get("distance")
                if dist is not None and dist != 0:
                    avg_force = abs(delta_E) / dist
                    steps.append(f"  {step_n}. 能量差由阻力做功消耗：|ΔE| = {_fmt(abs(delta_E))} J")
                    step_n += 1
                    steps.append(f"  {step_n}. 平均阻力 F = |ΔE| / s = {_fmt(abs(delta_E))} / {_fmt(dist)} = {_fmt(avg_force)} N")
                    result["delta_E"] = round(delta_E, 4)
                    result["average_resistance_force"] = round(avg_force, 2)
                    conclusion = f"平均阻力 F = {_fmt(avg_force)} N（能量变化 {_fmt(delta_E)} J，作用距离 {_fmt(dist)} m）"
                elif F_resist is not None and F_resist != 0:
                    # 已知阻力，反推位移：s = |ΔE| / F
                    dist_calc = abs(delta_E) / F_resist
                    steps.append(f"  {step_n}. 能量差由阻力做功消耗：|ΔE| = {_fmt(abs(delta_E))} J")
                    step_n += 1
                    steps.append(f"  {step_n}. 位移 s = |ΔE| / F = {_fmt(abs(delta_E))} / {_fmt(F_resist)} = {_fmt(dist_calc)} m")
                    result["delta_E"] = round(delta_E, 4)
                    result["distance"] = round(dist_calc, 4)
                    conclusion = f"位移 s = {_fmt(dist_calc)} m（平均阻力 {_fmt(F_resist)} N，能量变化 {_fmt(delta_E)} J）"
                else:
                    steps.append(f"  {step_n}. 如果忽略摩擦，则 ΔE 应为0。实际有 {_fmt(abs(delta_E))} J 的能量差")
                    conclusion = f"机械能变化 {_fmt(delta_E)} J（非守恒，可能有摩擦或外力未计入）"

    # ---- 模式2：已知初态和高度变化 → 求末速度（自由滑行） ----
    elif KE1 is not None and PE1 is not None and h2 is not None and v2 is None:
        # 机械能守恒（无摩擦无外力）：E1 = E2
        PE2 = m * g * h2
        E2_KE = E1 - PE2  # 末动能 = 初机械能 - 末势能

        if W_fric is not None:
            E2_KE = E1 + W_fric - PE2  # 有摩擦

        if E2_KE < 0:
            steps.append(f"  {step_n}. 末动能 = {_fmt(E2_KE)} J < 0，物体无法到达该高度")
            conclusion = f"物体无法到达高度 {_fmt(h2)} m（能量不足）"
            result["reachable"] = False
        else:
            v2_calc = math.sqrt(2 * E2_KE / m)
            KE2 = E2_KE
            steps.append(f"  {step_n}. 末势能 PE₂ = mgh₂ = {_fmt(PE2)} J")
            step_n += 1
            steps.append(f"  {step_n}. 末动能 KE₂ = E₁ - PE₂ = {_fmt(E1)} - {_fmt(PE2)} = {_fmt(KE2)} J")
            step_n += 1
            steps.append(f"  {step_n}. 末速度 v₂ = √(2KE₂/m) = √(2 × {_fmt(KE2)} / {_fmt(m)}) = {_fmt(v2_calc)} m/s")
            result["velocity"] = round(v2_calc, 4)
            result["KE2"] = round(KE2, 4)
            conclusion = f"末速度 v₂ = {_fmt(v2_calc)} m/s"

    # ---- 模式3：h2未知 + 已知阻力 → 假设竖直向下运动，反推distance ----
    # 优先于模式4（求高度），因为当 F_resist 存在时意图是反推 distance
    # 动能定理：KE1 - KE2 = d×(F - mg)
    #   其中 d 为位移（正值），F 为阻力，mg 为重力
    #   重力做正功 mgd，阻力做负功 Fd
    elif (h2 is None and F_resist is not None and F_resist != 0
          and v1 is not None and v2 is not None and m is not None):
        KE1 = 0.5 * m * v1**2
        KE2 = 0.5 * m * v2**2
        delta_KE = KE1 - KE2  # 动能减少（正值）

        steps.append(f"  {step_n}. 初动能 KE₁ = ½mv₁² = 0.5 × {_fmt(m)} × {_fmt(v1)}² = {_fmt(KE1)} J")
        step_n += 1
        steps.append(f"  {step_n}. 末动能 KE₂ = ½mv₂² = 0.5 × {_fmt(m)} × {_fmt(v2)}² = {_fmt(KE2)} J")
        step_n += 1
        steps.append(f"  {step_n}. 动能减少 ΔKE = KE₁ - KE₂ = {_fmt(KE1)} - {_fmt(KE2)} = {_fmt(delta_KE)} J")
        step_n += 1

        # h2 = h1 - distance（竖直向下），重力做正功 mgd
        # 动能定理：ΔKE = mg×d + (-F×d) = d×(mg - F)
        # → d = ΔKE / (F - mg)
        mg = m * g
        denom = F_resist - mg
        if denom <= 0:
            steps.append(f"  {step_n}. 阻力 F = {_fmt(F_resist)} N ≤ 重力 mg = {_fmt(mg)} N，物体无法停下")
            result["KE1"] = round(KE1, 4)
            result["KE2"] = round(KE2, 4)
            conclusion = f"阻力不足以致停（F={_fmt(F_resist)} N ≤ mg={_fmt(mg)} N），无法停下"
        else:
            dist_calc = delta_KE / denom
            if h1 is not None:
                h2_calc = h1 - dist_calc
            else:
                h2_calc = -dist_calc
            steps.append(f"  {step_n}. 竖直向下运动：重力做正功 mgd，阻力做负功 Fd")
            step_n += 1
            steps.append(f"  {step_n}. 动能定理：ΔKE = d×(F - mg)")
            step_n += 1
            steps.append(f"  {step_n}. 位移 d = ΔKE / (F - mg) = {_fmt(delta_KE)} / ({_fmt(F_resist)} - {_fmt(mg)}) = {_fmt(dist_calc)} m")
            result["KE1"] = round(KE1, 4)
            result["KE2"] = round(KE2, 4)
            result["distance"] = round(dist_calc, 4)
            result["h2"] = round(h2_calc, 4)
            conclusion = f"位移 d = {_fmt(dist_calc)} m（平均阻力 {_fmt(F_resist)} N，末高度 {_fmt(h2_calc)} m）"

    # ---- 模式4：已知初态和末速度 → 求高度（能到达多高） ----
    elif KE1 is not None and PE1 is not None and v2 is not None and h2 is None:
        KE2 = 0.5 * m * v2**2
        if W_fric is not None:
            E2_total = E1 + W_fric
        else:
            E2_total = E1
        PE2 = E2_total - KE2
        if PE2 < 0:
            steps.append(f"  {step_n}. 末势能 < 0，能量不足，请检查输入")
            conclusion = "计算结果异常，请检查参数"
        else:
            h2_calc = PE2 / (m * g)
            steps.append(f"  {step_n}. 末动能 KE₂ = ½mv₂² = {_fmt(KE2)} J")
            step_n += 1
            steps.append(f"  {step_n}. 末势能 PE₂ = E₁ - KE₂ = {_fmt(E2_total)} - {_fmt(KE2)} = {_fmt(PE2)} J")
            step_n += 1
            steps.append(f"  {step_n}. 末高度 h₂ = PE₂/(mg) = {_fmt(PE2)} / ({_fmt(m)} × {_fmt(g)}) = {_fmt(h2_calc)} m")
            result["h2"] = round(h2_calc, 4)
            result["PE2"] = round(PE2, 4)
            conclusion = f"末高度 h₂ = {_fmt(h2_calc)} m"

    # ---- 模式5：全过程+阻力反推（从静止高度释放，已知阻力求位移） ----
    # 兜底模式：当无速度但有 h1+h2+resistance_force+mass 时
    # 假设物体从 h1 静止释放，到达 h2 时所有势能转为动能，被阻力消耗
    # 位移 d = mg(h1-h2) / (F_resist - mg)（竖直向下，重力做正功）
    elif (v1 is None and v2 is None and m is not None
          and h1 is not None and h2 is not None and F_resist is not None and F_resist != 0):
        PE1 = m * g * h1
        PE2 = m * g * h2
        delta_PE = PE1 - PE2  # 势能减少 = 可转化的能量

        steps.append(f"  {step_n}. 假设从 h₁={_fmt(h1)} m 静止释放，到达 h₂={_fmt(h2)} m")
        step_n += 1
        steps.append(f"  {step_n}. 可转化能量 = 势能差 = mg(h₁-h₂) = {_fmt(m)} × {_fmt(g)} × ({_fmt(h1)}-{_fmt(h2)}) = {_fmt(delta_PE)} J")
        step_n += 1

        mg = m * g
        denom = F_resist - mg
        if denom <= 0:
            steps.append(f"  {step_n}. 阻力 F = {_fmt(F_resist)} N ≤ 重力 mg = {_fmt(mg)} N，物体无法停下")
            conclusion = f"阻力不足以致停（F={_fmt(F_resist)} N ≤ mg={_fmt(mg)} N）"
            result["delta_PE"] = round(delta_PE, 4)
        else:
            dist_calc = delta_PE / denom
            steps.append(f"  {step_n}. 竖直向下：重力做正功，阻力做负功")
            step_n += 1
            steps.append(f"  {step_n}. 动能定理：ΔPE = d × (F - mg)")
            step_n += 1
            steps.append(f"  {step_n}. 位移 d = ΔPE / (F - mg) = {_fmt(delta_PE)} / ({_fmt(F_resist)} - {_fmt(mg)}) = {_fmt(dist_calc)} m")
            result["delta_PE"] = round(delta_PE, 4)
            result["distance"] = round(dist_calc, 4)
            conclusion = f"位移 d = {_fmt(dist_calc)} m（全过程从 {_fmt(h1)} m 静止释放，平均阻力 {_fmt(F_resist)} N）"
            steps.append(f"  ⚠ 注意：此计算假设物体仅从 {_fmt(h1)} m 高度静止释放，不包含中间阶段的额外动能（如斜面加速、平抛等）。如有速度数据，使用速度+阻力模式更精确。")

    # ---- 模式6：只有部分信息 → 展示已有能量 + 缺参提示 ----
    elif KE1 is not None or PE1 is not None or KE2 is not None or PE2 is not None:
        parts = []
        if KE1 is not None: parts.append(f"初动能={_fmt(KE1)}J")
        if PE1 is not None: parts.append(f"初势能={_fmt(PE1)}J")
        if KE2 is not None: parts.append(f"末动能={_fmt(KE2)}J")
        if PE2 is not None: parts.append(f"末势能={_fmt(PE2)}J")
        # 缺参提示
        missing = []
        if v1 is None and h1 is None: missing.append("初速度(v₁)或初高度(h₁)")
        if v2 is None and h2 is None: missing.append("末速度(v₂)或末高度(h₂)")
        if v1 is None and h1 is not None: missing.append("初速度(v₁)")
        if v2 is None and h2 is not None: missing.append("末速度(v₂)")
        if v1 is not None and h1 is None: missing.append("初高度(h₁)")
        if v2 is not None and h2 is None: missing.append("末高度(h₂)")
        missing_str = "，缺少：" + "、".join(missing) if missing else ""
        conclusion = "、".join(parts) + f"（信息不足{missing_str}）"
    else:
        return {"error": "功能定理需要至少提供：质量和(初速度+初高度)或(末速度+末高度)"}

    return {"formula": "work_energy", "steps": steps, "result": result, "conclusion": conclusion}


@formula("collision", "碰撞/爆炸：动量守恒+能量分析（弹性/非弹性/爆炸）", {
    "mass1": ("物体1质量", "kg", None),
    "velocity1_before": ("物体1碰前速度", "m/s", None),
    "mass2": ("物体2质量", "kg", None),
    "velocity2_before": ("物体2碰前速度", "m/s", None),
    "velocity1_after": ("物体1碰后速度", "m/s", None),
    "velocity2_after": ("物体2碰后速度", "m/s", None),
    "collision_type": ("碰撞类型", "", None),  # elastic / inelastic / explosion
    "gravity": ("重力加速度", "m/s²", 9.8),
}, scenarios="碰撞、撞击、弹性碰撞、非弹性碰撞、动量守恒、台球、追尾、两物体相撞、爆炸、炸裂、碎片、爆竹、烟花弹", conflicts="爆炸/炸裂/碎片问题必须设collision_type=explosion", state_outputs=["v1f", "v2f", "v_final"])
def collision(params):
    m1 = params.get("mass1")
    v1i = params.get("velocity1_before")
    m2 = params.get("mass2")
    v2i = params.get("velocity2_before")
    v1f = params.get("velocity1_after")
    v2f = params.get("velocity2_after")
    col_type = params.get("collision_type")

    steps = ["【已知条件】"]
    for name, val, unit in [("物体1质量 m₁", m1, "kg"), ("物体1碰前速度 v₁ᵢ", v1i, "m/s"),
                             ("物体2质量 m₂", m2, "kg"), ("物体2碰前速度 v₂ᵢ", v2i, "m/s"),
                             ("物体1碰后速度 v₁_f", v1f, "m/s"), ("物体2碰后速度 v₂_f", v2f, "m/s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    if col_type:
        type_map = {"elastic": "弹性碰撞", "inelastic": "完全非弹性碰撞", "partially": "非完全弹性碰撞", "explosion": "爆炸（动量守恒）"}
        steps.append(f"  碰撞类型: {type_map.get(col_type, col_type)}")

    if m1 is None or m2 is None:
        return {"error": "碰撞计算需要两个物体的质量"}
    if v1i is None or v2i is None:
        return {"error": "碰撞计算需要两个物体的碰前速度"}

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 碰前动量和动能
    p_before = m1 * v1i + m2 * v2i
    KE_before = 0.5 * m1 * v1i**2 + 0.5 * m2 * v2i**2

    steps.append(f"  {step_n}. 碰前总动量 p = m₁v₁ᵢ + m₂v₂ᵢ = {_fmt(m1)}×{_fmt(v1i)} + {_fmt(m2)}×{_fmt(v2i)} = {_fmt(p_before)} kg·m/s")
    step_n += 1
    steps.append(f"  {step_n}. 碰前总动能 KE = ½m₁v₁ᵢ² + ½m₂v₂ᵢ² = {_fmt(0.5*m1*v1i**2)} + {_fmt(0.5*m2*v2i**2)} = {_fmt(KE_before)} J")
    step_n += 1

    result = {"p_before": round(p_before, 4), "KE_before": round(KE_before, 4),
              "m1": m1, "m2": m2, "v1i": v1i, "v2i": v2i}

    # ---- 模式1：已知碰后速度 → 验证+分析 ----
    if v1f is not None and v2f is not None:
        p_after = m1 * v1f + m2 * v2f
        KE_after = 0.5 * m1 * v1f**2 + 0.5 * m2 * v2f**2

        steps.append(f"  {step_n}. 碰后总动量 p' = m₁v₁_f + m₂v₂_f = {_fmt(m1)}×{_fmt(v1f)} + {_fmt(m2)}×{_fmt(v2f)} = {_fmt(p_after)} kg·m/s")
        step_n += 1
        steps.append(f"  {step_n}. 碰后总动能 KE' = ½m₁v₁_f² + ½m₂v₂_f² = {_fmt(0.5*m1*v1f**2)} + {_fmt(0.5*m2*v2f**2)} = {_fmt(KE_after)} J")
        step_n += 1

        # 动量守恒验证
        dp = abs(p_after - p_before)
        if dp < 0.01 * max(abs(p_before), 1):
            steps.append(f"  {step_n}. 动量守恒验证：p' ≈ p（差值 {_fmt(dp)} kg·m/s），✓ 动量守恒")
        else:
            steps.append(f"  {step_n}. 动量守恒验证：p' ≠ p（差值 {_fmt(dp)} kg·m/s），⚠ 动量不守恒（可能有外力）")
        step_n += 1

        # 能量分析
        delta_KE = KE_after - KE_before
        if abs(delta_KE) < 0.01 * max(abs(KE_before), 1):
            collision_name = "弹性碰撞"
            steps.append(f"  {step_n}. 动能变化 ΔKE ≈ 0 → 弹性碰撞，动能守恒")
        elif KE_after < KE_before * 0.999:
            collision_name = "非弹性碰撞"
            loss_pct = abs(delta_KE) / KE_before * 100 if KE_before != 0 else 0
            steps.append(f"  {step_n}. 动能损失 ΔKE = {_fmt(delta_KE)} J（损失 {_fmt(loss_pct)}%）→ 非弹性碰撞")
            if abs(v1f - v2f) < 0.001:
                collision_name = "完全非弹性碰撞"
                steps.append(f"  {step_n}. v₁_f ≈ v₂_f → 完全非弹性碰撞（两物体粘在一起）")
            step_n += 1
        else:
            collision_name = "超弹性碰撞"
            steps.append(f"  {step_n}. 动能增加 ΔKE = {_fmt(delta_KE)} J → 超弹性碰撞（有内能释放，如爆炸）")
        step_n += 1

        result["v1f"] = v1f
        result["v2f"] = v2f
        result["p_after"] = round(p_after, 4)
        result["KE_after"] = round(KE_after, 4)
        result["delta_KE"] = round(delta_KE, 4)
        conclusion = f"碰后速度 v₁_f={_fmt(v1f)} m/s, v₂_f={_fmt(v2f)} m/s；{collision_name}"

    # ---- 模式2：弹性碰撞 → 求碰后速度 ----
    elif col_type == "elastic" or (v1f is None and v2f is None and col_type is None):
        # 默认按弹性碰撞计算
        steps.append(f"  {step_n}. 按弹性碰撞计算（动量+动能均守恒）")
        step_n += 1

        v1f_calc = ((m1 - m2) * v1i + 2 * m2 * v2i) / (m1 + m2)
        v2f_calc = ((m2 - m1) * v2i + 2 * m1 * v1i) / (m1 + m2)

        steps.append(f"  {step_n}. v₁_f = (m₁-m₂)v₁ᵢ + 2m₂v₂ᵢ / (m₁+m₂) = {_fmt(v1f_calc)} m/s")
        step_n += 1
        steps.append(f"  {step_n}. v₂_f = (m₂-m₁)v₂ᵢ + 2m₁v₁ᵢ / (m₁+m₂) = {_fmt(v2f_calc)} m/s")
        step_n += 1

        # 验证
        p_after = m1 * v1f_calc + m2 * v2f_calc
        KE_after = 0.5 * m1 * v1f_calc**2 + 0.5 * m2 * v2f_calc**2
        steps.append(f"  {step_n}. 验证：碰后动量 = {_fmt(p_after)} kg·m/s（碰前 {_fmt(p_before)}）")
        step_n += 1
        steps.append(f"  {step_n}. 验证：碰后动能 = {_fmt(KE_after)} J（碰前 {_fmt(KE_before)}）")

        # 特殊情况分析
        if abs(m1 - m2) / max(m1, m2) < 0.01:
            steps.append(f"  {step_n}. m₁ ≈ m₂ → 速度交换（v₁_f≈v₂ᵢ, v₂_f≈v₁ᵢ）")
        elif m1 > m2 * 10:
            steps.append(f"  {step_n}. m₁ >> m₂ → 物体1几乎不变速，物体2被弹飞")
        elif m2 > m1 * 10:
            steps.append(f"  {step_n}. m₂ >> m₁ → 物体1被弹回")

        result["v1f"] = round(v1f_calc, 4)
        result["v2f"] = round(v2f_calc, 4)
        result["p_after"] = round(p_after, 4)
        result["KE_after"] = round(KE_after, 4)
        conclusion = f"弹性碰撞：v₁_f={_fmt(v1f_calc)} m/s, v₂_f={_fmt(v2f_calc)} m/s"

    # ---- 模式3：爆炸（动量守恒，动能不守恒） ----
    elif col_type == "explosion":
        steps.append(f"  {step_n}. 爆炸模式：仅动量守恒，动能不守恒（内能→动能）")
        step_n += 1

        # 已知v1f求v2f，或已知v2f求v1f
        if v1f is not None and v2f is None:
            v2f_calc = (p_before - m1 * v1f) / m2
            steps.append(f"  {step_n}. 动量守恒：m₁v₁_f + m₂v₂_f = p_before")
            step_n += 1
            steps.append(f"  {step_n}. v₂_f = (p - m₁v₁_f) / m₂ = ({_fmt(p_before)} - {_fmt(m1)}×{_fmt(v1f)}) / {_fmt(m2)} = {_fmt(v2f_calc, 4)} m/s")
            step_n += 1
            v1f_out, v2f_out = v1f, v2f_calc
        elif v2f is not None and v1f is None:
            v1f_calc = (p_before - m2 * v2f) / m1
            steps.append(f"  {step_n}. 动量守恒：m₁v₁_f + m₂v₂_f = p_before")
            step_n += 1
            steps.append(f"  {step_n}. v₁_f = (p - m₂v₂_f) / m₁ = ({_fmt(p_before)} - {_fmt(m2)}×{_fmt(v2f)}) / {_fmt(m1)} = {_fmt(v1f_calc, 4)} m/s")
            step_n += 1
            v1f_out, v2f_out = v1f_calc, v2f
        else:
            return {"error": "爆炸模式需要提供其中一个碰后速度，才能由动量守恒求另一个"}

        # 验证碰后动量
        p_after = m1 * v1f_out + m2 * v2f_out
        steps.append(f"  {step_n}. 验证：碰后动量 = {_fmt(p_after)} kg·m/s（碰前 {_fmt(p_before)}）")
        step_n += 1

        # 动能变化
        KE_after = 0.5 * m1 * v1f_out**2 + 0.5 * m2 * v2f_out**2
        delta_KE = KE_after - KE_before
        steps.append(f"  {step_n}. 碰后总动能 KE' = {_fmt(KE_after)} J（碰前 {_fmt(KE_before)} J）")
        step_n += 1
        if delta_KE > 0:
            steps.append(f"  {step_n}. 动能增加 {_fmt(delta_KE)} J → 内能释放（化学能→动能）")
        step_n += 1

        # 方向说明
        if v1f_out * v2f_out < 0:
            steps.append(f"  {step_n}. v₁_f与v₂_f符号相反 → 两碎片向相反方向飞出")
        elif abs(v1f_out) > 0 and abs(v2f_out) > 0:
            steps.append(f"  {step_n}. v₁_f与v₂_f同号 → 两碎片向同一方向飞出")

        result["v1f"] = round(v1f_out, 4)
        result["v2f"] = round(v2f_out, 4)
        result["p_after"] = round(p_after, 4)
        result["KE_after"] = round(KE_after, 4)
        result["delta_KE"] = round(delta_KE, 4)
        direction1 = "正方向" if v1f_out >= 0 else "反方向"
        direction2 = "正方向" if v2f_out >= 0 else "反方向"
        conclusion = f"爆炸：v₁_f={_fmt(v1f_out, 4)} m/s（{direction1}），v₂_f={_fmt(v2f_out, 4)} m/s（{direction2}）；动能增加{_fmt(delta_KE)} J"

    # ---- 模式4：完全非弹性碰撞 ----
    elif col_type == "inelastic":
        # 两物体碰后粘在一起
        v_f = (m1 * v1i + m2 * v2i) / (m1 + m2)
        KE_after = 0.5 * (m1 + m2) * v_f**2
        delta_KE = KE_after - KE_before
        loss_pct = abs(delta_KE) / KE_before * 100 if KE_before != 0 else 0

        steps.append(f"  {step_n}. 完全非弹性碰撞：两物体碰后粘在一起")
        step_n += 1
        steps.append(f"  {step_n}. 碰后共同速度 v = (m₁v₁ᵢ+m₂v₂ᵢ)/(m₁+m₂) = {_fmt(v_f)} m/s")
        step_n += 1
        steps.append(f"  {step_n}. 碰后动能 KE' = ½(m₁+m₂)v² = {_fmt(KE_after)} J")
        step_n += 1
        steps.append(f"  {step_n}. 动能损失 = {_fmt(abs(delta_KE))} J（{_fmt(loss_pct)}%）")

        result["v_final"] = round(v_f, 4)
        result["KE_after"] = round(KE_after, 4)
        result["delta_KE"] = round(delta_KE, 4)
        result["energy_loss_percent"] = round(loss_pct, 2)
        conclusion = f"完全非弹性碰撞：碰后共同速度 {_fmt(v_f)} m/s，动能损失 {_fmt(loss_pct)}%"

    return {"formula": "collision", "steps": steps, "result": result, "conclusion": conclusion}


@formula("pressure", "压强 P=F/S（压力与受力面积）", {
    "force": ("压力", "N", None),
    "area": ("受力面积", "m²", None),
    "pressure": ("压强", "Pa", None),
    "mass": ("物体质量", "kg", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "length": ("接触面长度", "m", None),
    "width": ("接触面宽度", "m", None),
}, scenarios="压强、压力、受力面积、履带压地、冰面承重、针尖压强、承压、踩在地面上的压强", state_outputs=["pressure"])
def pressure(params):
    F = params.get("force")
    S = params.get("area")
    P = params.get("pressure")
    m = params.get("mass")
    g = params.get("gravity", G)
    l = params.get("length")
    w = params.get("width")

    steps = ["【已知条件】"]
    for name, val, unit in [("压力 F", F, "N"), ("受力面积 S", S, "m²"),
                             ("压强 P", P, "Pa"), ("物体质量 m", m, "kg"),
                             ("接触面长度 l", l, "m"), ("接触面宽度 w", w, "m")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 从质量算压力（竖直放置在水平面上）
    if F is None and m is not None:
        F = m * g
        steps.append(f"  {step_n}. 压力 F = mg = {_fmt(m)} × {_fmt(g)} = {_fmt(F)} N（水平面上压力=重力）")
        step_n += 1

    # 从长宽算面积
    if S is None and l is not None and w is not None:
        S = l * w
        steps.append(f"  {step_n}. 受力面积 S = l × w = {_fmt(l)} × {_fmt(w)} = {_fmt(S)} m²")
        step_n += 1

    # 核心计算 P = F/S
    if F is not None and S is not None and P is None:
        P = F / S
        steps.append(f"  {step_n}. 压强 P = F/S = {_fmt(F)} / {_fmt(S)} = {_fmt(P)} Pa")
        step_n += 1
        # 换算常见单位
        if P >= 1e6:
            steps.append(f"  {step_n}. 换算：{_fmt(P)} Pa = {_fmt(P/1e6)} MPa")
            step_n += 1
        elif P >= 1e3:
            steps.append(f"  {step_n}. 换算：{_fmt(P)} Pa = {_fmt(P/1e3)} kPa")
            step_n += 1
        # 大气压比较
        atm = 101325
        ratio = P / atm
        steps.append(f"  {step_n}. 对比：{_fmt(P)} Pa ≈ {_fmt(ratio, 2)} 个标准大气压")
        conclusion = f"压强 P = {_fmt(P)} Pa（{_fmt(ratio, 2)} atm）"
        result = {"pressure": round(P, 4), "atm_ratio": round(ratio, 4)}

    elif P is not None and S is not None and F is None:
        F = P * S
        steps.append(f"  {step_n}. 压力 F = P × S = {_fmt(P)} × {_fmt(S)} = {_fmt(F)} N")
        conclusion = f"压力 F = {_fmt(F)} N"
        result = {"force": round(F, 4)}

    elif P is not None and F is not None and S is None:
        S = F / P
        steps.append(f"  {step_n}. 受力面积 S = F/P = {_fmt(F)} / {_fmt(P)} = {_fmt(S)} m²")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(S)} m² = {_fmt(S * 1e4)} cm²")
        conclusion = f"受力面积 S = {_fmt(S)} m²（{_fmt(S * 1e4)} cm²）"
        result = {"area": round(S, 4), "area_cm2": round(S * 1e4, 2)}

    else:
        return {"error": "压强计算需要至少两个已知量（F, S, P），或质量m配合面积S"}

    return {"formula": "pressure", "steps": steps, "result": result, "conclusion": conclusion}


@formula("power", "功率 P=W/t（做功快慢）", {
    "work": ("做功", "J", None),
    "time": ("时间", "s", None),
    "power": ("功率", "W", None),
    "force": ("力", "N", None),
    "velocity": ("速度", "m/s", None),
    "efficiency": ("效率", "", None),
}, scenarios="功率、做功快慢、马力、电机功率、爬楼功率、机械功率、千瓦、瓦特", state_outputs=[])
def power_formula(params):
    W = params.get("work")
    t = params.get("time")
    P = params.get("power")
    F = params.get("force")
    v = params.get("velocity")
    eff = params.get("efficiency")

    steps = ["【已知条件】"]
    for name, val, unit in [("做功 W", W, "J"), ("时间 t", t, "s"),
                             ("功率 P", P, "W"), ("力 F", F, "N"),
                             ("速度 v", v, "m/s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    if eff is not None:
        steps.append(f"  效率 η = {_fmt(eff * 100)}%")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    result = {}

    # ---- 模式1：P = W/t ----
    if W is not None and t is not None and P is None:
        P = W / t
        steps.append(f"  {step_n}. 功率 P = W/t = {_fmt(W)} / {_fmt(t)} = {_fmt(P)} W")
        step_n += 1

    elif P is not None and t is not None and W is None:
        W = P * t
        steps.append(f"  {step_n}. 做功 W = P × t = {_fmt(P)} × {_fmt(t)} = {_fmt(W)} J")
        step_n += 1

    elif P is not None and W is not None and t is None:
        t = W / P
        steps.append(f"  {step_n}. 时间 t = W/P = {_fmt(W)} / {_fmt(P)} = {_fmt(t)} s")
        step_n += 1
        if t > 60:
            steps.append(f"  {step_n}. 换算：{_fmt(t)} s = {_fmt(t/60, 2)} 分钟")
            step_n += 1
        result["time"] = round(t, 4)

    # ---- 模式2：P = Fv（恒力匀速做功） ----
    if F is not None and v is not None and P is None:
        P = F * v
        steps.append(f"  {step_n}. 功率 P = Fv = {_fmt(F)} × {_fmt(v)} = {_fmt(P)} W")
        step_n += 1
    elif P is not None and v is not None and F is None:
        F = P / v
        steps.append(f"  {step_n}. 牵引力 F = P/v = {_fmt(P)} / {_fmt(v)} = {_fmt(F)} N")
        step_n += 1
    elif P is not None and F is not None and v is None:
        v = P / F
        steps.append(f"  {step_n}. 速度 v = P/F = {_fmt(P)} / {_fmt(F)} = {_fmt(v)} m/s")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(v)} m/s = {_fmt(v * 3.6)} km/h")
        step_n += 1

    if P is None:
        return {"error": "功率计算需要提供：功和时间(P=W/t)，或力和速度(P=Fv)"}

    # 单位换算
    if P >= 1e6:
        steps.append(f"  {step_n}. 换算：{_fmt(P)} W = {_fmt(P/1e6)} MW")
        step_n += 1
    elif P >= 1e3:
        steps.append(f"  {step_n}. 换算：{_fmt(P)} W = {_fmt(P/1e3)} kW")
        step_n += 1

    # 马力换算
    hp = P / 735.5  # 公制马力
    steps.append(f"  {step_n}. 马力换算：{_fmt(P)} W ≈ {_fmt(hp, 2)} 公制马力（PS）")
    step_n += 1

    # 效率修正
    P_input = P
    if eff is not None and 0 < eff <= 1:
        P_input = P / eff
        steps.append(f"  {step_n}. 考虑效率 η={_fmt(eff*100)}%：输入功率 = P/η = {_fmt(P)} / {_fmt(eff)} = {_fmt(P_input)} W")
        step_n += 1
        result["input_power"] = round(P_input, 4)

    # 常见参照
    refs = [("人步行功率", 75), ("电灯泡", 60), ("家用电暖器", 2000), ("小汽车", 73550), ("高铁", 8.8e6)]
    for name, ref_p in refs:
        if abs(P - ref_p) / max(ref_p, 1) < 2:
            steps.append(f"  {step_n}. 参照：{name}约{_fmt(ref_p)} W")
            step_n += 1
            break

    result["power"] = round(P, 4)
    result["power_kW"] = round(P / 1e3, 4)
    result["horsepower"] = round(hp, 2)
    if W is not None: result["work"] = round(W, 4)
    if F is not None: result["force"] = round(F, 4)
    if v is not None: result["velocity"] = round(v, 4)

    conclusion = f"功率 P = {_fmt(P)} W（{_fmt(P/1e3)} kW，{_fmt(hp, 2)} PS）"

    return {"formula": "power", "steps": steps, "result": result, "conclusion": conclusion}


@formula("lever_torque", "杠杆/力矩 M=Fl（杠杆平衡与力矩计算）", {
    "force1": ("动力（施力）", "N", None),
    "arm1": ("动力臂（施力到支点距离）", "m", None),
    "force2": ("阻力（被克服的力）", "N", None),
    "arm2": ("阻力臂（阻力到支点距离）", "m", None),
    "mass1": ("施力端物体质量", "kg", None),
    "mass2": ("阻力端物体质量", "kg", None),
    "gravity": ("重力加速度", "m/s²", 9.8),
    "mechanical_advantage": ("机械优势（省力倍数）", "", None),
}, scenarios="杠杆、跷跷板、撬棍、扳手、力矩、撬动、省力、杆秤、天平", state_outputs=["torque1", "torque2"])
def lever_torque(params):
    F1 = params.get("force1")
    L1 = params.get("arm1")
    F2 = params.get("force2")
    L2 = params.get("arm2")
    m1 = params.get("mass1")
    m2 = params.get("mass2")
    g = params.get("gravity", G)
    MA = params.get("mechanical_advantage")

    steps = ["【已知条件】"]
    for name, val, unit in [("动力 F₁", F1, "N"), ("动力臂 L₁", L1, "m"),
                             ("阻力 F₂", F2, "N"), ("阻力臂 L₂", L2, "m"),
                             ("施力端质量 m₁", m1, "kg"), ("阻力端质量 m₂", m2, "kg"),
                             ("机械优势 MA", MA, "")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  重力加速度 g = {_fmt(g)} m/s²")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 从质量换算力
    if F1 is None and m1 is not None:
        F1 = m1 * g
        steps.append(f"  {step_n}. 动力 F₁ = m₁g = {_fmt(m1)} × {_fmt(g)} = {_fmt(F1)} N")
        step_n += 1
    if F2 is None and m2 is not None:
        F2 = m2 * g
        steps.append(f"  {step_n}. 阻力 F₂ = m₂g = {_fmt(m2)} × {_fmt(g)} = {_fmt(F2)} N")
        step_n += 1

    # ---- 模式1：杠杆平衡 F₁L₁ = F₂L₂ 求未知量 ----
    known = [(F1, "F₁"), (L1, "L₁"), (F2, "F₂"), (L2, "L₂")]
    known_count = sum(1 for v, _ in known if v is not None)

    if known_count >= 3:
        if F1 is None:
            # F₁ = F₂L₂/L₁
            F1 = F2 * L2 / L1
            steps.append(f"  {step_n}. 杠杆平衡：F₁L₁ = F₂L₂")
            step_n += 1
            steps.append(f"  {step_n}. 动力 F₁ = F₂L₂/L₁ = {_fmt(F2)} × {_fmt(L2)} / {_fmt(L1)} = {_fmt(F1)} N")
            step_n += 1
        elif L1 is None:
            L1 = F2 * L2 / F1
            steps.append(f"  {step_n}. 杠杆平衡：F₁L₁ = F₂L₂")
            step_n += 1
            steps.append(f"  {step_n}. 动力臂 L₁ = F₂L₂/F₁ = {_fmt(F2)} × {_fmt(L2)} / {_fmt(F1)} = {_fmt(L1)} m")
            step_n += 1
        elif F2 is None:
            F2 = F1 * L1 / L2
            steps.append(f"  {step_n}. 杠杆平衡：F₁L₁ = F₂L₂")
            step_n += 1
            steps.append(f"  {step_n}. 阻力 F₂ = F₁L₁/L₂ = {_fmt(F1)} × {_fmt(L1)} / {_fmt(L2)} = {_fmt(F2)} N")
            step_n += 1
        elif L2 is None:
            L2 = F1 * L1 / F2
            steps.append(f"  {step_n}. 杠杆平衡：F₁L₁ = F₂L₂")
            step_n += 1
            steps.append(f"  {step_n}. 阻力臂 L₂ = F₁L₁/F₂ = {_fmt(F1)} × {_fmt(L1)} / {_fmt(F2)} = {_fmt(L2)} m")
            step_n += 1

    # 力矩计算
    M1 = None
    M2 = None
    MA_calc = None
    if F1 is not None and L1 is not None:
        M1 = F1 * L1
        steps.append(f"  {step_n}. 动力矩 M₁ = F₁ × L₁ = {_fmt(F1)} × {_fmt(L1)} = {_fmt(M1)} N·m")
        step_n += 1
    if F2 is not None and L2 is not None:
        M2 = F2 * L2
        steps.append(f"  {step_n}. 阻力矩 M₂ = F₂ × L₂ = {_fmt(F2)} × {_fmt(L2)} = {_fmt(M2)} N·m")
        step_n += 1

    # 机械优势
    if F1 is not None and F2 is not None and F1 > 0 and F2 > 0:
        MA_calc = F2 / F1
        steps.append(f"  {step_n}. 机械优势 MA = F₂/F₁ = {_fmt(F2)}/{_fmt(F1)} = {_fmt(MA_calc, 2)}")
        step_n += 1
        if MA_calc > 1:
            steps.append(f"  {step_n}. MA > 1：省力杠杆（省力 {_fmt(MA_calc, 2)} 倍，但费距离）")
        elif MA_calc < 1:
            steps.append(f"  {step_n}. MA < 1：费力杠杆（费力，但省距离/方便操作）")
        else:
            steps.append(f"  {step_n}. MA = 1：等臂杠杆（不省力不费力，如天平）")
    elif L1 is not None and L2 is not None and L2 > 0:
        MA_calc = L1 / L2
        steps.append(f"  {step_n}. 机械优势 MA = L₁/L₂ = {_fmt(L1)}/{_fmt(L2)} = {_fmt(MA_calc, 2)}")
        step_n += 1

    # 杠杆类型判断
    if L1 is not None and L2 is not None:
        if L1 > L2:
            lever_type = "省力杠杆"
        elif L1 < L2:
            lever_type = "费力杠杆"
        else:
            lever_type = "等臂杠杆"
        steps.append(f"  {step_n}. 杠杆类型：{lever_type}（L₁={_fmt(L1)}m, L₂={_fmt(L2)}m）")

    if known_count < 3:
        return {"error": "杠杆/力矩计算需要至少3个已知量（F₁, L₁, F₂, L₂中知3），或质量配合力臂"}

    # 结论
    parts = []
    if F1 is not None: parts.append(f"动力F₁={_fmt(F1)}N")
    if L1 is not None: parts.append(f"动力臂L₁={_fmt(L1)}m")
    if F2 is not None: parts.append(f"阻力F₂={_fmt(F2)}N")
    if L2 is not None: parts.append(f"阻力臂L₂={_fmt(L2)}m")
    if MA_calc is not None:
        parts.append(f"MA={_fmt(MA_calc, 2)}")
    conclusion = "，".join(parts)

    result = {}
    if F1 is not None: result["force1"] = round(F1, 4)
    if L1 is not None: result["arm1"] = round(L1, 4)
    if F2 is not None: result["force2"] = round(F2, 4)
    if L2 is not None: result["arm2"] = round(L2, 4)
    if MA_calc is not None: result["mechanical_advantage"] = round(MA_calc, 4)
    if M1 is not None: result["torque1"] = round(M1, 4)
    if M2 is not None: result["torque2"] = round(M2, 4)

    return {"formula": "lever_torque", "steps": steps, "result": result, "conclusion": conclusion}


# ======================== 热学公式 ========================


@formula("density", "密度 ρ=m/V，已知两个量求第三个", {
    "density": ("密度", "kg/m³", None),
    "mass": ("质量", "kg", None),
    "volume": ("体积", "m³", None),
}, scenarios="密度、质量体积关系、判断材质、求体积、求质量、ρ=m/V", state_outputs=["density", "volume"])
def density(params):
    rho = params.get("density")
    m = params.get("mass")
    V = params.get("volume")

    provided = sum(1 for v in [rho, m, V] if v is not None)
    if provided < 2:
        return {"error": "密度公式 ρ=m/V 需要提供至少两个参数"}

    steps = ["【已知条件】"]
    if rho is not None:
        steps.append(f"  密度 ρ = {_fmt(rho)} kg/m³")
    if m is not None:
        steps.append(f"  质量 m = {_fmt(m)} kg")
    if V is not None:
        steps.append(f"  体积 V = {_fmt(V)} m³")

    steps.append("")
    steps.append("【计算过程】")

    if rho is None:
        rho = m / V
        steps.append(f"  ρ = m/V = {_fmt(m)} / {_fmt(V)} = {_fmt(rho)} kg/m³")
        conclusion = f"密度 ρ = {_fmt(rho)} kg/m³"
        result = {"density": round(rho, 4)}
    elif m is None:
        m = rho * V
        steps.append(f"  m = ρV = {_fmt(rho)} × {_fmt(V)} = {_fmt(m)} kg")
        # 换算为吨/克
        if m >= 1000:
            steps.append(f"  换算：{_fmt(m)} kg = {_fmt(m/1000)} 吨")
        elif m < 1:
            steps.append(f"  换算：{_fmt(m)} kg = {_fmt(m*1000)} g")
        conclusion = f"质量 m = {_fmt(m)} kg"
        result = {"mass": round(m, 4)}
    else:
        V = m / rho
        steps.append(f"  V = m/ρ = {_fmt(m)} / {_fmt(rho)} = {_fmt(V)} m³")
        # 换算为升/cm³
        if V < 1:
            steps.append(f"  换算：{_fmt(V)} m³ = {_fmt(V*1000)} L = {_fmt(V*1e6)} cm³")
        elif V >= 1:
            steps.append(f"  换算：{_fmt(V)} m³ = {_fmt(V*1000)} L")
        conclusion = f"体积 V = {_fmt(V)} m³"
        result = {"volume": round(V, 6)}

    return {"formula": "density", "steps": steps, "result": result, "conclusion": conclusion}


@formula("heat_capacity", "比热容 Q=cmΔT，热量与温度变化", {
    "heat": ("吸收/放出的热量", "J", None),
    "specific_heat": ("比热容", "J/(kg·°C)", None),
    "mass": ("物体质量", "kg", None),
    "temp_change": ("温度变化量", "°C", None),
    "temp_initial": ("初温", "°C", None),
    "temp_final": ("末温", "°C", None),
}, scenarios="比热容、吸热、放热、升温、降温、Q=cmΔT、热平衡、热量计算", conflicts="热力学温度和摄氏温度差值相同，无需换算", state_outputs=["temp_final", "temp_change"])
def heat_capacity(params):
    Q = params.get("heat")
    c = params.get("specific_heat")
    m = params.get("mass")
    dT = params.get("temp_change")
    T1 = params.get("temp_initial")
    T2 = params.get("temp_final")

    # 从初温末温算温度变化
    if dT is None and T1 is not None and T2 is not None:
        dT = T2 - T1

    # 如果dT仍缺失，但Q/c/m都已知，可以反算dT
    dT_from_calc = False
    if dT is None and Q is not None and c is not None and m is not None:
        dT = Q / (c * m)  # 吸热为正
        dT_from_calc = True

    steps = ["【已知条件】"]
    if Q is not None:
        steps.append(f"  热量 Q = {_fmt(Q)} J")
    if c is not None:
        steps.append(f"  比热容 c = {_fmt(c)} J/(kg·°C)")
    if m is not None:
        steps.append(f"  质量 m = {_fmt(m)} kg")
    if dT is not None:
        steps.append(f"  温度变化 ΔT = {_fmt(dT)} °C")
    if T1 is not None:
        steps.append(f"  初温 T₁ = {_fmt(T1)} °C")
    if T2 is not None:
        steps.append(f"  末温 T₂ = {_fmt(T2)} °C")

    if dT is None:
        return {"error": "比热容公式 Q=cmΔT 需要提供温度变化量ΔT（或初温+末温），或提供Q/c/m反算ΔT"}

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    if T1 is not None and T2 is not None and params.get("temp_change") is None:
        steps.append(f"  {step_n}. ΔT = T₂ - T₁ = {_fmt(T2)} - {_fmt(T1)} = {_fmt(dT)} °C")
        step_n += 1

    # 从Q/c/m反算ΔT
    if dT_from_calc:
        steps.append(f"  {step_n}. ΔT = Q/(cm) = {_fmt(Q)} / ({_fmt(c)} × {_fmt(m)}) = {_fmt(dT)} °C")
        step_n += 1
        # 如果有初温，算末温
        if T1 is not None:
            T2 = T1 + dT
            steps.append(f"  {step_n}. 末温 T₂ = T₁ + ΔT = {_fmt(T1)} + {_fmt(dT)} = {_fmt(T2)} °C")
            step_n += 1

    provided = sum(1 for v in [Q, c, m] if v is not None)
    if provided < 2 and Q is None:
        return {"error": "比热容公式 Q=cmΔT 需要提供Q、c、m中的至少两个"}

    if Q is None:
        Q = c * m * abs(dT)
        steps.append(f"  {step_n}. Q = cm|ΔT| = {_fmt(c)} × {_fmt(m)} × {_fmt(abs(dT))} = {_fmt(Q)} J")
        step_n += 1
        if Q >= 1e6:
            steps.append(f"  {step_n}. 换算：{_fmt(Q)} J = {_fmt(Q/1e6)} MJ")
            step_n += 1
        elif Q >= 1000:
            steps.append(f"  {step_n}. 换算：{_fmt(Q)} J = {_fmt(Q/1000)} kJ")
            step_n += 1
        conclusion = f"热量 Q = {_fmt(Q)} J（{'吸热' if dT > 0 else '放热'}）"
        result = {"heat": round(Q, 4)}
    elif c is None:
        c = Q / (m * abs(dT))
        steps.append(f"  {step_n}. c = Q/(m|ΔT|) = {_fmt(Q)} / ({_fmt(m)} × {_fmt(abs(dT))}) = {_fmt(c)} J/(kg·°C)")
        step_n += 1
        conclusion = f"比热容 c = {_fmt(c)} J/(kg·°C)"
        result = {"specific_heat": round(c, 4)}
    elif m is None:
        m = Q / (c * abs(dT))
        steps.append(f"  {step_n}. m = Q/(c|ΔT|) = {_fmt(Q)} / ({_fmt(c)} × {_fmt(abs(dT))}) = {_fmt(m)} kg")
        step_n += 1
        conclusion = f"质量 m = {_fmt(m)} kg"
        result = {"mass": round(m, 4)}
    else:
        # Q/c/m/dT全已知（dT_from_calc已算出dT），输出末温
        conclusion = f"温度变化 ΔT = {_fmt(dT)} °C"
        result = {"temp_change": round(dT, 4)}
        if T1 is not None:
            T2 = T1 + dT
            conclusion += f"，末温 T₂ = {_fmt(T2)} °C"
            result["temp_final"] = round(T2, 4)

    return {"formula": "heat_capacity", "steps": steps, "result": result, "conclusion": conclusion}


@formula("ideal_gas", "理想气体状态方程 PV=nRT", {
    "pressure": ("压强", "Pa", None),
    "volume": ("体积", "m³", None),
    "moles": ("物质的量", "mol", None),
    "temperature": ("热力学温度", "K", None),
    "pressure2": ("状态2压强", "Pa", None),
    "volume2": ("状态2体积", "m³", None),
    "temperature2": ("状态2温度", "K", None),
}, scenarios="理想气体、气态方程、PV=nRT、等温膨胀、等压变化、气体状态变化", state_outputs=[])
def ideal_gas(params):
    R = 8.314  # J/(mol·K)
    P = params.get("pressure")
    V = params.get("volume")
    n = params.get("moles")
    T = params.get("temperature")
    P2 = params.get("pressure2")
    V2 = params.get("volume2")
    T2 = params.get("temperature2")

    steps = ["【已知条件】"]
    for name, val, unit in [("压强 P", P, "Pa"), ("体积 V", V, "m³"),
                             ("物质的量 n", n, "mol"), ("温度 T", T, "K"),
                             ("状态2压强 P₂", P2, "Pa"), ("状态2体积 V₂", V2, "m³"),
                             ("状态2温度 T₂", T2, "K")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  气体常数 R = 8.314 J/(mol·K)")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # ---- 模式1：两状态对比 P₁V₁/T₁ = P₂V₂/T₂ ----
    state2_known = sum(1 for v in [P2, V2, T2] if v is not None)
    if state2_known > 0:
        # 收集状态1已知量
        state1_known = [P, V, T]
        # 两状态方程
        steps.append(f"  {step_n}. 两状态对比：P₁V₁/T₁ = P₂V₂/T₂")
        step_n += 1

        # 简化场景
        if P2 is None and V2 is not None and T2 is not None and P is not None and V is not None and T is not None:
            P2 = P * V * T2 / (T * V2)
            steps.append(f"  {step_n}. P₂ = P₁V₁T₂/(T₁V₂) = {_fmt(P)}×{_fmt(V)}×{_fmt(T2)}/({_fmt(T)}×{_fmt(V2)}) = {_fmt(P2)} Pa")
            step_n += 1
            conclusion = f"状态2压强 P₂ = {_fmt(P2)} Pa"
            result = {"pressure2": round(P2, 4)}
        elif V2 is None and P2 is not None and T2 is not None and P is not None and V is not None and T is not None:
            V2 = P * V * T2 / (T * P2)
            steps.append(f"  {step_n}. V₂ = P₁V₁T₂/(T₁P₂) = {_fmt(P)}×{_fmt(V)}×{_fmt(T2)}/({_fmt(T)}×{_fmt(P2)}) = {_fmt(V2)} m³")
            step_n += 1
            conclusion = f"状态2体积 V₂ = {_fmt(V2)} m³"
            result = {"volume2": round(V2, 6)}
        elif T2 is None and P2 is not None and V2 is not None and P is not None and V is not None and T is not None:
            T2 = P2 * V2 * T / (P * V)
            steps.append(f"  {step_n}. T₂ = P₂V₂T₁/(P₁V₁) = {_fmt(P2)}×{_fmt(V2)}×{_fmt(T)}/({_fmt(P)}×{_fmt(V)}) = {_fmt(T2)} K")
            step_n += 1
            steps.append(f"  {step_n}. 换算：{_fmt(T2)} K = {_fmt(T2 - 273.15)} °C")
            step_n += 1
            conclusion = f"状态2温度 T₂ = {_fmt(T2)} K（{_fmt(T2 - 273.15)} °C）"
            result = {"temperature2": round(T2, 4)}
        else:
            return {"error": "两状态对比需要状态1三个量(P,V,T)全已知，状态2已知两个求第三个"}

        return {"formula": "ideal_gas", "steps": steps, "result": result, "conclusion": conclusion}

    # ---- 模式2：单状态 PV=nRT 求未知量 ----
    provided = sum(1 for v in [P, V, n, T] if v is not None)
    if provided < 3:
        return {"error": "理想气体方程 PV=nRT 需要提供至少三个参数（或使用两状态对比）"}

    if T is None:
        T = P * V / (n * R)
        steps.append(f"  {step_n}. T = PV/(nR) = {_fmt(P)}×{_fmt(V)}/({_fmt(n)}×8.314) = {_fmt(T)} K")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(T)} K = {_fmt(T - 273.15)} °C")
        conclusion = f"温度 T = {_fmt(T)} K（{_fmt(T - 273.15)} °C）"
        result = {"temperature": round(T, 4)}
    elif P is None:
        P = n * R * T / V
        steps.append(f"  {step_n}. P = nRT/V = {_fmt(n)}×8.314×{_fmt(T)}/{_fmt(V)} = {_fmt(P)} Pa")
        conclusion = f"压强 P = {_fmt(P)} Pa"
        result = {"pressure": round(P, 4)}
    elif V is None:
        V = n * R * T / P
        steps.append(f"  {step_n}. V = nRT/P = {_fmt(n)}×8.314×{_fmt(T)}/{_fmt(P)} = {_fmt(V)} m³")
        step_n += 1
        steps.append(f"  {step_n}. 换算：{_fmt(V)} m³ = {_fmt(V*1000)} L")
        conclusion = f"体积 V = {_fmt(V)} m³（{_fmt(V*1000)} L）"
        result = {"volume": round(V, 6)}
    else:
        n = P * V / (R * T)
        steps.append(f"  {step_n}. n = PV/(RT) = {_fmt(P)}×{_fmt(V)}/(8.314×{_fmt(T)}) = {_fmt(n, 4)} mol")
        conclusion = f"物质的量 n = {_fmt(n, 4)} mol"
        result = {"moles": round(n, 4)}

    return {"formula": "ideal_gas", "steps": steps, "result": result, "conclusion": conclusion}


# ======================== 电学公式 ========================


@formula("coulomb_law", "库仑定律 F=kq₁q₂/r²", {
    "charge1": ("电荷1", "C", None),
    "charge2": ("电荷2", "C", None),
    "distance": ("两点电荷间距", "m", None),
    "force": ("库仑力", "N", None),
}, scenarios="库仑力、两点电荷间力、静电引力/斥力、kq₁q₂/r²", state_outputs=[])
def coulomb_law(params):
    k_e = 8.99e9  # N·m²/C²
    q1 = params.get("charge1")
    q2 = params.get("charge2")
    r = params.get("distance")
    F = params.get("force")

    steps = ["【已知条件】"]
    for name, val, unit in [("电荷 q₁", q1, "C"), ("电荷 q₂", q2, "C"),
                             ("间距 r", r, "m"), ("库仑力 F", F, "N")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")
    steps.append(f"  静电力常量 k = 8.99×10⁹ N·m²/C²")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    provided = sum(1 for v in [q1, q2, r, F] if v is not None)

    if F is None:
        if q1 is None or q2 is None or r is None:
            return {"error": "库仑定律 F=kq₁q₂/r² 需要提供q₁、q₂、r来求力"}
        F = k_e * abs(q1) * abs(q2) / r**2
        steps.append(f"  {step_n}. F = k|q₁||q₂|/r² = 8.99×10⁹ × {_fmt(abs(q1))} × {_fmt(abs(q2))} / {_fmt(r)}² = {_fmt(F)} N")
        step_n += 1
        # 判断引力/斥力
        if q1 * q2 > 0:
            steps.append(f"  {step_n}. q₁q₂ > 0 → 同号电荷，库仑斥力")
        else:
            steps.append(f"  {step_n}. q₁q₂ < 0 → 异号电荷，库仑引力")
        conclusion = f"库仑力 F = {_fmt(F)} N（{'斥力' if q1*q2 > 0 else '引力'}）"
        result = {"force": round(F, 6)}
    elif r is None:
        if q1 is None or q2 is None:
            return {"error": "求间距需要q₁、q₂和F"}
        r = math.sqrt(k_e * abs(q1) * abs(q2) / F)
        steps.append(f"  {step_n}. r = √(k|q₁||q₂|/F) = √(8.99×10⁹ × {_fmt(abs(q1))} × {_fmt(abs(q2))} / {_fmt(F)}) = {_fmt(r)} m")
        conclusion = f"间距 r = {_fmt(r)} m"
        result = {"distance": round(r, 6)}
    else:
        return {"error": "库仑定律需要提供q₁、q₂、r中的至少三个来求未知量"}

    return {"formula": "coulomb_law", "steps": steps, "result": result, "conclusion": conclusion}


@formula("ohm_law", "欧姆定律 U=IR，已知两个量求第三个", {
    "voltage": ("电压", "V", None),
    "current": ("电流", "A", None),
    "resistance": ("电阻", "Ω", None),
}, scenarios="欧姆定律、电压电流电阻、U=IR、求电流、求电压、求电阻", state_outputs=["current", "voltage", "resistance"])
def ohm_law(params):
    U = params.get("voltage")
    I = params.get("current")
    R = params.get("resistance")

    provided = sum(1 for v in [U, I, R] if v is not None)
    if provided < 2:
        return {"error": "欧姆定律 U=IR 需要提供至少两个参数"}

    steps = ["【已知条件】"]
    if U is not None:
        steps.append(f"  电压 U = {_fmt(U)} V")
    if I is not None:
        steps.append(f"  电流 I = {_fmt(I)} A")
    if R is not None:
        steps.append(f"  电阻 R = {_fmt(R)} Ω")

    steps.append("")
    steps.append("【计算过程】")

    if U is None:
        U = I * R
        steps.append(f"  U = I × R = {_fmt(I)} × {_fmt(R)} = {_fmt(U)} V")
        conclusion = f"电压 U = {_fmt(U)} V"
        result = {"voltage": round(U, 4)}
    elif I is None:
        I = U / R
        steps.append(f"  I = U / R = {_fmt(U)} / {_fmt(R)} = {_fmt(I, 4)} A")
        # 换算mA
        if abs(I) < 1:
            steps.append(f"  换算：{_fmt(I, 4)} A = {_fmt(I*1000, 2)} mA")
        conclusion = f"电流 I = {_fmt(I, 4)} A"
        result = {"current": round(I, 6)}
    else:
        R = U / I
        steps.append(f"  R = U / I = {_fmt(U)} / {_fmt(I)} = {_fmt(R)} Ω")
        # 换算kΩ
        if R >= 1000:
            steps.append(f"  换算：{_fmt(R)} Ω = {_fmt(R/1000)} kΩ")
        conclusion = f"电阻 R = {_fmt(R)} Ω"
        result = {"resistance": round(R, 4)}

    return {"formula": "ohm_law", "steps": steps, "result": result, "conclusion": conclusion}


@formula("electric_power", "电功率 P=UI=I²R=U²/R", {
    "power": ("电功率", "W", None),
    "voltage": ("电压", "V", None),
    "current": ("电流", "A", None),
    "resistance": ("电阻", "Ω", None),
    "time": ("通电时间", "s", None),
}, scenarios="电功率、用电功率、P=UI、I²R、U²/R、千瓦时、度电、耗电量", state_outputs=[])
def electric_power(params):
    P = params.get("power")
    U = params.get("voltage")
    I = params.get("current")
    R = params.get("resistance")
    t = params.get("time")

    steps = ["【已知条件】"]
    for name, val, unit in [("电功率 P", P, "W"), ("电压 U", U, "V"),
                             ("电流 I", I, "A"), ("电阻 R", R, "Ω"),
                             ("时间 t", t, "s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # ---- 计算功率 ----
    if P is None:
        if U is not None and I is not None:
            P = U * I
            steps.append(f"  {step_n}. P = UI = {_fmt(U)} × {_fmt(I)} = {_fmt(P)} W")
            step_n += 1
        elif I is not None and R is not None:
            P = I**2 * R
            steps.append(f"  {step_n}. P = I²R = {_fmt(I)}² × {_fmt(R)} = {_fmt(P)} W")
            step_n += 1
        elif U is not None and R is not None:
            P = U**2 / R
            steps.append(f"  {step_n}. P = U²/R = {_fmt(U)}² / {_fmt(R)} = {_fmt(P)} W")
            step_n += 1
        else:
            return {"error": "电功率计算需要提供U和I、I和R、或U和R中的任一组"}

        # 功率换算
        if P >= 1e6:
            steps.append(f"  {step_n}. 换算：{_fmt(P)} W = {_fmt(P/1e6)} MW")
            step_n += 1
        elif P >= 1000:
            steps.append(f"  {step_n}. 换算：{_fmt(P)} W = {_fmt(P/1000)} kW")
            step_n += 1

    # ---- 补算未知量 ----
    if U is None and I is not None and R is not None:
        U = I * R
        steps.append(f"  {step_n}. U = IR = {_fmt(I)} × {_fmt(R)} = {_fmt(U)} V")
        step_n += 1
    if I is None and U is not None and R is not None:
        I = U / R
        steps.append(f"  {step_n}. I = U/R = {_fmt(U)}/{_fmt(R)} = {_fmt(I, 4)} A")
        step_n += 1
    if R is None and U is not None and I is not None:
        R = U / I
        steps.append(f"  {step_n}. R = U/I = {_fmt(U)}/{_fmt(I)} = {_fmt(R)} Ω")
        step_n += 1

    conclusion = f"电功率 P = {_fmt(P)} W"
    result = {"power": round(P, 4)}
    if U is not None:
        result["voltage"] = round(U, 4)
    if I is not None:
        result["current"] = round(I, 6)
    if R is not None:
        result["resistance"] = round(R, 4)

    # ---- 电功/耗电量 ----
    if t is not None:
        W = P * t
        steps.append(f"  {step_n}. 电功 W = Pt = {_fmt(P)} × {_fmt(t)} = {_fmt(W)} J")
        step_n += 1
        if W >= 3.6e6:
            kWh = W / 3.6e6
            steps.append(f"  {step_n}. 换算：{_fmt(W)} J = {_fmt(kWh, 4)} kWh（度）")
            step_n += 1
            steps.append(f"  {step_n}. 电费参考：{_fmt(kWh, 4)} 度 × 0.6元/度 ≈ {_fmt(kWh*0.6, 2)} 元")
            step_n += 1
        conclusion += f"，电功 {_fmt(W)} J"
        result["energy"] = round(W, 4)

    return {"formula": "electric_power", "steps": steps, "result": result, "conclusion": conclusion}


@formula("capacitor_energy", "电容储能 W=½CU²，含 Q=CV 电荷计算", {
    "capacitance": ("电容", "F", None),
    "voltage": ("电压", "V", None),
    "charge": ("电荷量", "C", None),
}, scenarios="电容储能、电容器能量、平行板电容器、W=½CU²、Q=CV、电容充电",
    conflicts="不是电功率P=UI！电容器储能用W=½CU²", state_outputs=[])
def capacitor_energy(params):
    C = params.get("capacitance")
    U = params.get("voltage")
    Q = params.get("charge")

    steps = ["【已知条件】"]
    if C is not None:
        steps.append(f"  电容 C = {_fmt(C)} F")
    if U is not None:
        steps.append(f"  电压 U = {_fmt(U)} V")
    if Q is not None:
        steps.append(f"  电荷量 Q = {_fmt(Q)} C")

    steps.append("")
    steps.append("【计算过程】")

    step_n = 1

    # 如果缺 U 或 Q，但 C 和另一个都有，先算出缺的
    if C is not None and U is not None and Q is None:
        Q = C * U
        steps.append(f"  {step_n}. 电荷量 Q = C × U = {_fmt(C)} × {_fmt(U)} = {_fmt(Q, 4)} C")
        step_n += 1

    elif C is not None and Q is not None and U is None:
        U = Q / C
        steps.append(f"  {step_n}. 电压 U = Q / C = {_fmt(Q)} / {_fmt(C)} = {_fmt(U, 4)} V")
        step_n += 1

    elif U is not None and Q is not None and C is None:
        C = Q / U
        steps.append(f"  {step_n}. 电容 C = Q / U = {_fmt(Q)} / {_fmt(U)} = {_fmt(C, 4)} F")
        step_n += 1

    # 现在需要 C 和 U 来算储能
    if C is None or U is None:
        return {"error": "电容储能 W=½CU² 需要提供电容C和电压U（或C+Q或U+Q）"}

    W = 0.5 * C * U**2
    steps.append(f"  {step_n}. 储能 W = ½CU² = 0.5 × {_fmt(C)} × {_fmt(U)}² = {_fmt(W, 4)} J")
    step_n += 1

    # 额外信息
    if Q is not None:
        steps.append(f"  {step_n}. 电荷量 Q = {_fmt(Q, 4)} C")
        step_n += 1

    # 直观比较
    if W >= 1:
        steps.append(f"  {step_n}. 直观参照：{_fmt(W, 4)} J 相当于将 {_fmt(W/9.8, 2)} kg 物体举高 1 米所需的能量")
    elif W > 0:
        steps.append(f"  {step_n}. 直观参照：{_fmt(W, 4)} J 是较小的能量值")

    conclusion = f"电容储能 W = {_fmt(W, 4)} J"
    result = {"energy": round(W, 6)}
    if Q is not None:
        result["charge"] = round(Q, 6)
    if U is not None:
        result["voltage"] = round(U, 4)

    return {"formula": "capacitor_energy", "steps": steps, "result": result, "conclusion": conclusion}


@formula("circuit_resistance", "串并联电阻：串联R=R₁+R₂+…，并联1/R=1/R₁+1/R₂+…", {
    "circuit_type": ("连接方式: series/parallel", "", None),
    "R1": ("电阻1", "Ω", None),
    "R2": ("电阻2", "Ω", None),
    "R3": ("电阻3(可选)", "Ω", None),
    "R4": ("电阻4(可选)", "Ω", None),
    "R5": ("电阻5(可选)", "Ω", None),
}, scenarios="串联电阻、并联电阻、等效电阻、总电阻、电路电阻组合、混联(可分步算)",
    conflicts="仅计算纯串联或纯并联！混联需分步计算", state_outputs=["equivalent_resistance"])
def circuit_resistance(params):
    ct = params.get("circuit_type", "series")
    resistors = []
    for key in ["R1", "R2", "R3", "R4", "R5"]:
        if key in params and params[key] is not None:
            resistors.append((key, params[key]))

    if len(resistors) < 2:
        return {"error": "串并联电阻计算至少需要两个电阻值"}

    for name, val in resistors:
        if val <= 0:
            return {"error": f"电阻值必须为正数（{name}={val}）"}

    steps = [
        "【已知条件】",
        f"  连接方式：{'串联' if ct == 'series' else '并联'}",
    ]
    for name, val in resistors:
        steps.append(f"  {name} = {_fmt(val)} Ω")

    steps.append("")
    steps.append("【计算过程】")

    if ct == "series":
        R_eq = sum(val for _, val in resistors)
        expr = " + ".join(_fmt(val) for _, val in resistors)
        steps.append(f"  1. 串联等效电阻 R = R₁ + R₂ + … = {expr} = {_fmt(R_eq)} Ω")
        # 串联特性
        steps.append(f"  2. 串联特性：各电阻流过相同电流，电压按电阻比例分配")
        if len(resistors) == 2:
            r1_name, r1_val = resistors[0]
            r2_name, r2_val = resistors[1]
            ratio = r1_val / r2_val
            steps.append(f"  3. 电压分配比：{r1_name}:{r2_name} = {_fmt(r1_val)}:{_fmt(r2_val)} = {_fmt(ratio)}:1")
        conclusion = f"串联等效电阻 R = {_fmt(R_eq)} Ω"
        result = {"equivalent_resistance": round(R_eq, 4), "circuit_type": "series", "resistor_count": len(resistors)}

    elif ct == "parallel":
        inv_sum = sum(1/val for _, val in resistors)
        R_eq = 1 / inv_sum
        inv_parts = " + ".join(f"1/{_fmt(val)}" for _, val in resistors)
        steps.append(f"  1. 并联等效电阻 1/R = 1/R₁ + 1/R₂ + … = {inv_parts}")
        steps.append(f"     1/R = {_fmt(inv_sum, 6)}")
        steps.append(f"     R = 1/{_fmt(inv_sum, 6)} = {_fmt(R_eq)} Ω")
        # 并联特性
        steps.append(f"  2. 并联特性：各支路电压相同，电流按电阻反比分配")
        if len(resistors) == 2:
            r1_name, r1_val = resistors[0]
            r2_name, r2_val = resistors[1]
            ratio = r2_val / r1_val  # 电流与电阻成反比
            steps.append(f"  3. 电流分配比：I₁:I₂ = R₂:R₁ = {_fmt(r2_val)}:{_fmt(r1_val)} = {_fmt(ratio)}:1")
        conclusion = f"并联等效电阻 R = {_fmt(R_eq)} Ω"
        result = {"equivalent_resistance": round(R_eq, 4), "circuit_type": "parallel", "resistor_count": len(resistors)}

    else:
        return {"error": f"未知的连接方式: {ct}，请使用 series(串联) 或 parallel(并联)"}

    return {"formula": "circuit_resistance", "steps": steps, "result": result, "conclusion": conclusion}


# ======================== 补充力学公式 ========================


@formula("shm_period", "简谐运动周期 T=2π√(m/k)（弹簧振子）", {
    "mass": ("振子质量", "kg", None),
    "spring_constant": ("劲度系数k", "N/m", None),
    "period": ("周期", "s", None),
    "frequency": ("频率", "Hz", None),
}, scenarios="弹簧振子、简谐运动、振动周期、弹簧振动频率、T=2π√(m/k)", conflicts="单摆周期用simple_pendulum，不是弹簧振子", state_outputs=["period"])
def shm_period(params):
    m = params.get("mass")
    k = params.get("spring_constant")
    T = params.get("period")
    f = params.get("frequency")

    steps = ["【已知条件】"]
    if m is not None:
        steps.append(f"  振子质量 m = {_fmt(m)} kg")
    if k is not None:
        steps.append(f"  劲度系数 k = {_fmt(k)} N/m")
    if T is not None:
        steps.append(f"  周期 T = {_fmt(T)} s")
    if f is not None:
        steps.append(f"  频率 f = {_fmt(f)} Hz")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 从频率算周期
    if T is None and f is not None:
        T = 1 / f
        steps.append(f"  {step_n}. T = 1/f = 1/{_fmt(f)} = {_fmt(T, 4)} s")
        step_n += 1

    if T is not None:
        # 已知T，求m或k
        if m is None and k is not None:
            # T = 2π√(m/k) → m = k(T/2π)²
            m = k * (T / (2 * math.pi))**2
            steps.append(f"  {step_n}. T = 2π√(m/k) → m = k(T/2π)²")
            step_n += 1
            steps.append(f"  {step_n}. m = {_fmt(k)} × ({_fmt(T)}/(2π))² = {_fmt(m)} kg")
            step_n += 1
            conclusion = f"振子质量 m = {_fmt(m)} kg"
            result = {"mass": round(m, 4), "period": round(T, 4)}
        elif k is None and m is not None:
            # k = m(2π/T)²
            k = m * (2 * math.pi / T)**2
            steps.append(f"  {step_n}. T = 2π√(m/k) → k = m(2π/T)²")
            step_n += 1
            steps.append(f"  {step_n}. k = {_fmt(m)} × (2π/{_fmt(T)})² = {_fmt(k)} N/m")
            step_n += 1
            conclusion = f"劲度系数 k = {_fmt(k)} N/m"
            result = {"spring_constant": round(k, 4), "period": round(T, 4)}
        else:
            # T已知但m/k也已知，验证
            if m is not None and k is not None:
                T_calc = 2 * math.pi * math.sqrt(m / k)
                steps.append(f"  {step_n}. 验证：T = 2π√(m/k) = 2π√({_fmt(m)}/{_fmt(k)}) = {_fmt(T_calc, 4)} s")
                step_n += 1
                f_calc = 1 / T_calc
                steps.append(f"  {step_n}. 频率 f = 1/T = {_fmt(f_calc, 4)} Hz")
                step_n += 1
                conclusion = f"周期 T = {_fmt(T_calc, 4)} s，频率 f = {_fmt(f_calc, 4)} Hz"
                result = {"period": round(T_calc, 4), "frequency": round(f_calc, 4)}
            else:
                return {"error": "弹簧振子周期计算需要提供m和k，或T配合m/k之一"}
    else:
        # 从m和k算T
        if m is None or k is None:
            return {"error": "弹簧振子周期公式 T=2π√(m/k) 需要提供质量和劲度系数"}
        T = 2 * math.pi * math.sqrt(m / k)
        f_calc = 1 / T
        steps.append(f"  {step_n}. T = 2π√(m/k) = 2π × √({_fmt(m)}/{_fmt(k)}) = {_fmt(T, 4)} s")
        step_n += 1
        steps.append(f"  {step_n}. 频率 f = 1/T = {_fmt(f_calc, 4)} Hz")
        step_n += 1

        # 直观对比
        if T > 1:
            steps.append(f"  {step_n}. 直观对比：周期 {_fmt(T, 4)} s，每秒振动约 {_fmt(f_calc, 2)} 次")
            step_n += 1
        else:
            steps.append(f"  {step_n}. 直观对比：每秒振动 {_fmt(f_calc, 2)} 次")
            step_n += 1

        conclusion = f"周期 T = {_fmt(T, 4)} s，频率 f = {_fmt(f_calc, 4)} Hz"
        result = {"period": round(T, 4), "frequency": round(f_calc, 4)}

    return {"formula": "shm_period", "steps": steps, "result": result, "conclusion": conclusion}


@formula("momentum_conservation", "动量守恒：系统总动量不变（不限碰撞，含反冲/火箭/连续流）", {
    "mass1": ("物体1质量", "kg", None),
    "velocity1_before": ("物体1初速度", "m/s", None),
    "mass2": ("物体2质量", "kg", None),
    "velocity2_before": ("物体2初速度", "m/s", None),
    "velocity1_after": ("物体1末速度", "m/s", None),
    "velocity2_after": ("物体2末速度", "m/s", None),
    "system_momentum": ("系统总动量（已知时直接给出）", "kg·m/s", None),
}, scenarios="动量守恒、反冲、火箭喷气、人船模型、两物体系统总动量不变、无外力系统", conflicts="碰撞求碰后速度用collision；此公式侧重动量守恒原理本身，不自动推导碰后速度", state_outputs=["velocity1_after", "velocity2_after"])
def momentum_conservation(params):
    m1 = params.get("mass1")
    v1i = params.get("velocity1_before")
    m2 = params.get("mass2")
    v2i = params.get("velocity2_before")
    v1f = params.get("velocity1_after")
    v2f = params.get("velocity2_after")
    p_sys = params.get("system_momentum")

    steps = ["【已知条件】"]
    for name, val, unit in [("物体1质量 m₁", m1, "kg"), ("物体1初速度 v₁ᵢ", v1i, "m/s"),
                             ("物体2质量 m₂", m2, "kg"), ("物体2初速度 v₂ᵢ", v2i, "m/s"),
                             ("物体1末速度 v₁_f", v1f, "m/s"), ("物体2末速度 v₂_f", v2f, "m/s"),
                             ("系统总动量 p", p_sys, "kg·m/s")]:
        if val is not None:
            steps.append(f"  {name} = {_fmt(val)} {unit}")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 计算碰前总动量
    p_before = None
    if m1 is not None and v1i is not None:
        p_before = m1 * v1i
        if m2 is not None and v2i is not None:
            p_before += m2 * v2i
            steps.append(f"  {step_n}. 碰前总动量 p = m₁v₁ᵢ + m₂v₂ᵢ = {_fmt(m1)}×{_fmt(v1i)} + {_fmt(m2)}×{_fmt(v2i)} = {_fmt(p_before)} kg·m/s")
        else:
            steps.append(f"  {step_n}. 物体1动量 p₁ = m₁v₁ᵢ = {_fmt(m1)}×{_fmt(v1i)} = {_fmt(p_before)} kg·m/s")
        step_n += 1

    # 如果直接给了系统总动量，以此为准
    if p_sys is not None:
        p_total = p_sys
        steps.append(f"  {step_n}. 系统总动量（给定）p = {_fmt(p_sys)} kg·m/s")
        step_n += 1
    elif p_before is not None:
        p_total = p_before
    else:
        return {"error": "动量守恒需要提供：两物体碰前状态，或直接给出系统总动量"}

    # ---- 模式1：已知末状态，验证守恒 ----
    if v1f is not None and v2f is not None:
        p_after = 0
        if m1 is not None:
            p_after += m1 * v1f
        if m2 is not None:
            p_after += m2 * v2f
        steps.append(f"  {step_n}. 碰后总动量 p' = {_fmt(p_after)} kg·m/s")
        step_n += 1

        dp = abs(p_after - p_total)
        if dp < 0.01 * max(abs(p_total), 1):
            steps.append(f"  {step_n}. 动量守恒验证：p' ≈ p（差值 {_fmt(dp)} kg·m/s），✓ 动量守恒")
        else:
            steps.append(f"  {step_n}. 动量守恒验证：p' ≠ p（差值 {_fmt(dp)} kg·m/s），⚠ 动量不守恒")
        step_n += 1

        # 动能分析（如果有完整信息）
        KE_before = KE_after = None
        if m1 is not None and v1i is not None:
            KE_before = 0.5 * m1 * v1i**2
            if m2 is not None and v2i is not None:
                KE_before += 0.5 * m2 * v2i**2
            KE_after = 0.5 * m1 * v1f**2
            if m2 is not None:
                KE_after += 0.5 * m2 * v2f**2
            delta_KE = KE_after - KE_before
            steps.append(f"  {step_n}. 碰前动能 KE = {_fmt(KE_before)} J，碰后 KE' = {_fmt(KE_after)} J，ΔKE = {_fmt(delta_KE)} J")
            step_n += 1

        result = {"p_before": round(p_total, 4), "p_after": round(p_after, 4), "momentum_conserved": dp < 0.01 * max(abs(p_total), 1)}
        if KE_before is not None:
            result["delta_KE"] = round(delta_KE, 4)
        conclusion = f"碰后总动量 {_fmt(p_after)} kg·m/s，{'✓ 动量守恒' if dp < 0.01 * max(abs(p_total), 1) else '⚠ 动量不守恒'}"

    # ---- 模式2：已知一个末速度，求另一个（动量守恒求未知末速度） ----
    elif v1f is not None and v2f is None and m2 is not None:
        v2f_calc = (p_total - m1 * v1f) / m2
        steps.append(f"  {step_n}. 动量守恒：m₁v₁_f + m₂v₂_f = p")
        step_n += 1
        steps.append(f"  {step_n}. v₂_f = (p - m₁v₁_f) / m₂ = ({_fmt(p_total)} - {_fmt(m1)}×{_fmt(v1f)}) / {_fmt(m2)} = {_fmt(v2f_calc, 4)} m/s")
        step_n += 1

        result = {"p_before": round(p_total, 4), "velocity1_after": round(v1f, 4), "velocity2_after": round(v2f_calc, 4)}
        conclusion = f"物体2末速度 v₂_f = {_fmt(v2f_calc, 4)} m/s"

    elif v2f is not None and v1f is None and m1 is not None:
        v1f_calc = (p_total - m2 * v2f) / m1
        steps.append(f"  {step_n}. 动量守恒：m₁v₁_f + m₂v₂_f = p")
        step_n += 1
        steps.append(f"  {step_n}. v₁_f = (p - m₂v₂_f) / m₁ = ({_fmt(p_total)} - {_fmt(m2)}×{_fmt(v2f)}) / {_fmt(m1)} = {_fmt(v1f_calc, 4)} m/s")
        step_n += 1

        result = {"p_before": round(p_total, 4), "velocity1_after": round(v1f_calc, 4), "velocity2_after": round(v2f, 4)}
        conclusion = f"物体1末速度 v₁_f = {_fmt(v1f_calc, 4)} m/s"

    # ---- 模式3：只有碰前信息，输出总动量 ----
    else:
        steps.append(f"  {step_n}. 系统总动量 p = {_fmt(p_total)} kg·m/s（守恒量）")
        step_n += 1
        steps.append(f"  {step_n}. 根据动量守恒定律，无外力时 p 保持不变")
        step_n += 1

        # 人船模型特殊提示
        if v1i is not None and v2i is not None and abs(v1i) < 0.001 and abs(v2i) < 0.001:
            steps.append(f"  {step_n}. 两物体初速均为0 → 人船模型：m₁v₁_f + m₂v₂_f = 0")
            step_n += 1

        result = {"p_before": round(p_total, 4)}
        conclusion = f"系统总动量 p = {_fmt(p_total)} kg·m/s（守恒）"

    return {"formula": "momentum_conservation", "steps": steps, "result": result, "conclusion": conclusion}


@formula("shm_displacement", "简谐运动位移方程 x=A·sin(ωt+φ)，含速度和加速度导出", {
    "amplitude": ("振幅A", "m", None),
    "angular_frequency": ("角频率ω（rad/s）", "rad/s", None),
    "time": ("时间t", "s", None),
    "phase": ("初相位φ", "rad", 0),
    "spring_constant": ("劲度系数k", "N/m", None),
    "mass": ("振子质量", "kg", None),
}, scenarios="简谐运动位移、弹簧振子x-t方程、振动某时刻位置/速度/加速度、x=A·sin(ωt+φ)", conflicts="只算周期用shm_period；单摆用simple_pendulum", state_outputs=["displacement", "velocity", "acceleration"])
def shm_displacement(params):
    A = params.get("amplitude")
    omega = params.get("angular_frequency")
    t = params.get("time")
    phi = params.get("phase", 0)
    k = params.get("spring_constant")
    m = params.get("mass")

    steps = ["【已知条件】"]
    if A is not None:
        steps.append(f"  振幅 A = {_fmt(A)} m")
    if omega is not None:
        steps.append(f"  角频率 ω = {_fmt(omega, 4)} rad/s")
    if t is not None:
        steps.append(f"  时间 t = {_fmt(t, 4)} s")
    if phi != 0:
        steps.append(f"  初相位 φ = {_fmt(phi, 4)} rad")
    if k is not None:
        steps.append(f"  劲度系数 k = {_fmt(k)} N/m")
    if m is not None:
        steps.append(f"  振子质量 m = {_fmt(m)} kg")

    steps.append("")
    steps.append("【计算过程】")
    step_n = 1

    # 确定角频率ω
    if omega is None:
        if k is not None and m is not None:
            omega = math.sqrt(k / m)
            steps.append(f"  {step_n}. 角频率 ω = √(k/m) = √({_fmt(k)}/{_fmt(m)}) = {_fmt(omega, 4)} rad/s")
            step_n += 1
        else:
            return {"error": "简谐运动位移方程需要角频率ω（或劲度系数k+质量m来推导）"}

    # 周期和频率
    T = 2 * math.pi / omega
    f = 1 / T
    steps.append(f"  {step_n}. 周期 T = 2π/ω = {_fmt(T, 4)} s，频率 f = {_fmt(f, 4)} Hz")
    step_n += 1

    if t is None:
        # 只给ω和A，输出方程形式和周期信息
        steps.append(f"  {step_n}. 位移方程 x(t) = {_fmt(A)} × sin({_fmt(omega, 4)}t + {_fmt(phi, 4)})")
        step_n += 1
        steps.append(f"  {step_n}. 速度方程 v(t) = {_fmt(A * omega, 4)} × cos({_fmt(omega, 4)}t + {_fmt(phi, 4)})")
        step_n += 1
        steps.append(f"  {step_n}. 加速度方程 a(t) = -{_fmt(A * omega**2, 4)} × sin({_fmt(omega, 4)}t + {_fmt(phi, 4)})")
        step_n += 1

        result = {"period": round(T, 4), "frequency": round(f, 4), "angular_frequency": round(omega, 4)}
        conclusion = f"周期 T = {_fmt(T, 4)} s，角频率 ω = {_fmt(omega, 4)} rad/s，方程 x = {_fmt(A)}·sin({_fmt(omega, 4)}t + {_fmt(phi, 4)})"
    else:
        # 计算具体时刻的位移、速度、加速度
        phase_total = omega * t + phi
        x = A * math.sin(phase_total)
        v = A * omega * math.cos(phase_total)
        a = -A * omega**2 * math.sin(phase_total)

        steps.append(f"  {step_n}. 相位 ωt + φ = {_fmt(omega, 4)} × {_fmt(t, 4)} + {_fmt(phi, 4)} = {_fmt(phase_total, 4)} rad")
        step_n += 1
        steps.append(f"  {step_n}. 位移 x = A·sin(ωt+φ) = {_fmt(A)} × sin({_fmt(phase_total, 4)}) = {_fmt(x, 4)} m")
        step_n += 1
        steps.append(f"  {step_n}. 速度 v = Aω·cos(ωt+φ) = {_fmt(A * omega, 4)} × cos({_fmt(phase_total, 4)}) = {_fmt(v, 4)} m/s")
        step_n += 1
        steps.append(f"  {step_n}. 加速度 a = -Aω²·sin(ωt+φ) = -{_fmt(A * omega**2, 4)} × sin({_fmt(phase_total, 4)}) = {_fmt(a, 4)} m/s²")
        step_n += 1

        # 动能和势能（如果有质量）
        if m is not None:
            KE = 0.5 * m * v**2
            if k is not None:
                PE = 0.5 * k * x**2
            else:
                PE = 0.5 * m * omega**2 * x**2
            E_total = KE + PE
            steps.append(f"  {step_n}. 动能 KE = ½mv² = {_fmt(KE, 4)} J")
            step_n += 1
            steps.append(f"  {step_n}. 势能 PE = ½kx² = {_fmt(PE, 4)} J")
            step_n += 1
            steps.append(f"  {step_n}. 总机械能 E = KE + PE = {_fmt(E_total, 4)} J")
            step_n += 1

            result = {
                "displacement": round(x, 6), "velocity": round(v, 4), "acceleration": round(a, 4),
                "kinetic_energy": round(KE, 4), "potential_energy": round(PE, 4), "total_energy": round(E_total, 4),
                "period": round(T, 4), "angular_frequency": round(omega, 4),
            }
        else:
            result = {
                "displacement": round(x, 6), "velocity": round(v, 4), "acceleration": round(a, 4),
                "period": round(T, 4), "angular_frequency": round(omega, 4),
            }

        conclusion = f"t={_fmt(t, 4)}s 时：位移 x = {_fmt(x, 4)} m，速度 v = {_fmt(v, 4)} m/s，加速度 a = {_fmt(a, 4)} m/s²"

    return {"formula": "shm_displacement", "steps": steps, "result": result, "conclusion": conclusion}


if __name__ == "__main__":
    print("=== 公式目录 ===")
    print(get_formula_catalog())
    print("\n=== 测试 lever_torque ===")
    result = calculate("lever_torque", {"mass1": 60, "arm1": 2, "mass2": 100, "arm2": 1})
    print("\n".join(result["steps"]))
    print(f"\n结论: {result['conclusion']}")
    print("\n=== 测试 lever_torque (撬棍) ===")
    result = calculate("lever_torque", {"force2": 5000, "arm2": 0.05, "arm1": 1.5})
    print("\n".join(result["steps"]))
    print(f"\n结论: {result['conclusion']}")
