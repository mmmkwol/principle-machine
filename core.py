"""core.py —— Qt版业务逻辑层

将 yuanli/app.py 中的判定逻辑完整复制，去除所有 Gradio 依赖。
do_judge / do_patch_and_continue 返回 dict，配置函数返回纯值。
"""

import json
import re
import math
from copy import deepcopy

from formula_engine import calculate, get_formula_catalog, FORMULAS
from timeline import build_timeline, Timeline
from llm_client import (
    load_all_configs, save_config, delete_config, list_config_names,
    get_config, test_connection, translate, render,
    format_translation_display, format_raw_translation_json, get_estimated_params,
    has_missing_params, format_missing_prompt,
)
from param_resolver import resolve_params
from router import route, chat_answer, format_route_display
from state_machine import PhysicsStateMachine, ComputationLog
from translation_validator import validate_translation
from diagnostics import record_diagnostic
from intuitive_reference import build_intuitive_references
from ir_model import migrate_ir, preserve_world_evidence, to_execution_data, validate_ir
from law_registry import LAW_REGISTRY, apply_state_outputs, execute_law, get_law, resolve_state_inputs
from candidate_engine import (
    evaluate_candidates, format_adjudication, select_candidate,
)
from simulation_session import SimulationSessionManager
from simulation_observer import (
    format_simulation_initial, format_simulation_operation,
)


# ======================== 辅助函数 ========================

def _make_result(translation="", calculation="", final="", prev_data="",
                 state_display="", log_display="", simulation_display=""):
    """统一返回结构：替代 Gradio 7-元组"""
    return {
        "translation": translation,
        "calculation": calculation,
        "final": final,
        "prev_data": prev_data,
        "state_display": state_display,
        "log_display": log_display,
        "simulation_display": simulation_display,
    }


def _get_effective_config(config_name, base_url, api_key, model, temperature):
    """获取有效配置：优先用已保存的，否则用界面上的"""
    if config_name and get_config(config_name):
        cfg = get_config(config_name)
        return cfg["base_url"], cfg["api_key"], cfg["model"], cfg["temperature"]
    return base_url, api_key, model, temperature


# LLM翻译层有时用字符串标记参数应从状态机获取（如 "state_machine:ball_speed"）
# auto_fill 机制只补 null 值，因此需要程序兜底清洗这些字符串 → None
_SM_REF_PATTERN = re.compile(r"^(state_machine:?|from_state|sm:?|auto_fill:?)", re.IGNORECASE)


def _cleanse_sm_strings(params):
    """将 "state_machine:xxx" 等字符串标记转为 None（普适兜底）

    LLM翻译层有时用字符串标记参数来源，而非传 null。
    清洗后 auto_fill 可以正常识别缺失参数并从状态机补全。
    仅转换匹配模式的字符串，其他字符串（如枚举值 "elastic"）不受影响。
    """
    for key in list(params.keys()):
        value = params[key]
        if isinstance(value, str) and _SM_REF_PATTERN.match(value.strip()):
            params[key] = None


def _apply_discrete_formula_transitions(
    formula_name: str,
    *,
    formula_index: int,
    resolved: dict,
    data: dict,
    state_machine: PhysicsStateMachine | None,
) -> list[dict]:
    """Apply cross-object state changes implied by a completed native law."""
    if formula_name != "spring_launch" or state_machine is None:
        return []
    compression = resolved.get("compression")
    if not isinstance(compression, (int, float)) or isinstance(compression, bool):
        return []

    candidates = []
    raw_translation = data.get("_raw_translation")
    raw_formulas = (
        raw_translation.get("formulas", [])
        if isinstance(raw_translation, dict) else []
    )
    if formula_index < len(raw_formulas):
        raw_object = raw_formulas[formula_index].get("object_name")
        if (
            isinstance(raw_object, str)
            and state_machine.has(raw_object, "compression")
        ):
            candidates.append(raw_object)

    object_types = data.get("object_types", {})
    scene_objects = data.get("scene_objects", {})
    for object_id, attrs in scene_objects.items():
        if not isinstance(attrs, dict):
            continue
        if (
            object_types.get(object_id) == "spring"
            or ("spring_constant" in attrs and "compression" in attrs)
        ):
            candidates.append(object_id)

    if not candidates:
        for object_id, attrs in state_machine.get_all_objects().items():
            if "spring_constant" in attrs and "compression" in attrs:
                candidates.append(object_id)

    unique_candidates = list(dict.fromkeys(candidates))
    if len(unique_candidates) != 1:
        return []

    spring_id = unique_candidates[0]
    before = state_machine.get(spring_id, "compression")
    if not isinstance(before, (int, float)) or isinstance(before, bool):
        return []
    state_machine.set_object_attr(
        spring_id,
        "compression",
        0,
        source="计算(spring_launch: 完全释放)",
    )
    return [{
        "property_path": f"world.objects.{spring_id}.properties.compression",
        "before": before,
        "after": 0,
        "reason": "spring_launch 完全释放",
    }]


def _run_calculation(data, comp_log=None, persistent=True, intent="solve",
                     state_machine=None):
    """事务化执行公式链。

    公式在状态机和计算日志的副本中运行。只有整条链全部成功后才提交；
    hypothetical 仍可在副本中链式传参，但不会修改真实状态。
    """
    if "formulas" in data:
        formula_list = data["formulas"]
    elif data.get("formula"):
        formula_list = [{
            "formula": data["formula"],
            "params": data.get("params", {}),
            "param_sources": data.get("param_sources", {}),
            "object_name": data.get("object_name", "default"),
        }]
    else:
        return "", [], {}, [], "无法匹配公式"

    working_state = state_machine.clone() if state_machine is not None else None
    working_log = comp_log.clone() if comp_log is not None else None

    # 场景事实先进入工作副本，再执行规律；失败时与公式结果一起回滚。
    if working_state is not None:
        scene_objects = data.get("scene_objects")
        if scene_objects:
            working_state.update_from_scene_objects(
                scene_objects,
                persistent=True,
                scene_object_sources=data.get("scene_object_sources"),
            )
        else:
            working_state.update_from_translation(data, persistent=True)

    all_steps, all_conclusions = [], []
    all_results, formula_result_pairs, params_list = {}, [], []
    calculation_errors = []

    for i, item in enumerate(formula_list):
        fname = item.get("formula")
        raw_params = item.get("params", {})
        obj_name = item.get("object_name", data.get("object_name", "default"))

        if fname not in FORMULAS:
            message = f"未知公式: {fname}"
            all_steps.append(f"\n❌ {message}")
            calculation_errors.append(message)
            continue

        _cleanse_sm_strings(raw_params)
        item["params"] = raw_params

        if i > 0 and working_state is not None:
            chain_data = {"formulas": [item], "intent": intent, "object_name": obj_name}
            chain_fill_log = _auto_fill_params(
                chain_data, working_state, comp_log=working_log
            )
            if chain_fill_log:
                all_steps.append("  [链式补全] " + "; ".join(chain_fill_log))
                item["params"] = chain_data["formulas"][0].get("params", raw_params)
                raw_params = item["params"]

        param_sources = item.get("param_sources", data.get("param_sources", {}))
        resolved, resolution_log = resolve_params(raw_params, param_sources)
        if resolution_log:
            all_steps.extend(f"  {line}" for line in resolution_log)

        object_type = data.get("object_types", {}).get(obj_name, "generic")
        execution = execute_law(fname, resolved, state=working_state, object_id=obj_name,
                                object_type=object_type)
        result = execution.output or {"error": "; ".join(issue["message"] for issue in execution.issues)}
        if not execution.success:
            message = f"规律 {fname} 执行被拒绝: " + "; ".join(issue["message"] for issue in execution.issues)
            all_steps.append(f"\n❌ {message}")
            calculation_errors.append(message)
            continue

        all_steps.append(f"\n{'='*40}")
        all_steps.append(f"公式 #{i+1}: {fname}")
        all_steps.extend(result["steps"])
        all_conclusions.append(result["conclusion"])
        all_results[fname] = result["result"]

        state_outputs = FORMULAS[fname].get("state_outputs", [])
        formula_result_pairs.append((fname, result["result"], state_outputs, obj_name))
        params_list.append(dict(resolved))

        # 即使是假设分支也写入工作副本，以支持后续公式链；真实状态稍后决定是否提交。
        actual_state_writes = []
        if working_state is not None and state_outputs:
            law = get_law(fname)
            if law is not None and law.migration_status == "native":
                writes = apply_state_outputs(
                    law, result["result"], working_state, obj_name,
                )
                actual_state_writes = [
                    write["property_path"] for write in writes
                ]
            else:
                working_state.update_from_result(
                    fname, result["result"], state_outputs=state_outputs,
                    obj_name=obj_name, persistent=True,
                )
                actual_state_writes = [
                    f"world.objects.{obj_name}.properties.{name}"
                    for name in state_outputs
                    if isinstance(result["result"].get(name), (int, float))
                    and not isinstance(result["result"].get(name), bool)
                ]

        discrete_writes = _apply_discrete_formula_transitions(
            fname,
            formula_index=i,
            resolved=resolved,
            data=data,
            state_machine=working_state,
        )
        for write in discrete_writes:
            actual_state_writes.append(write["property_path"])
            all_steps.append(
                "  [状态转移] "
                f"{write['property_path']}: {write['before']} → {write['after']}"
                f"（{write['reason']}）"
            )

        if working_log is not None:
            working_log.record(
                fname, resolved, result["result"], intent=intent,
                persistent=persistent, obj_name=obj_name,
                state_writes=actual_state_writes,
            )

    if calculation_errors:
        all_steps.append("\n【事务回滚】公式链未全部成功，状态机和计算日志均未提交。")
        return ("\n".join(all_steps), all_conclusions, all_results,
                formula_result_pairs, "; ".join(calculation_errors))

    if formula_result_pairs and working_state is not None:
        try:
            timeline = build_timeline(formula_result_pairs, params_list)
            working_state.set_timeline(timeline)
            if timeline.n_phases > 0 or timeline.n_events > 0:
                all_steps.append(f"\n{'─'*40}")
                all_steps.append(timeline.format_display())
        except (ValueError, TypeError, ArithmeticError) as error:
            diagnostic = record_diagnostic(
                "timeline.build", error,
                context={"formulas": [pair[0] for pair in formula_result_pairs]},
                fallback="保留公式计算结果，跳过时间线",
            )
            all_steps.append(
                f"\n[时间轴构建跳过: {diagnostic['error_type']}: {diagnostic['message']}]"
            )
        except Exception as error:
            diagnostic = record_diagnostic(
                "timeline.unexpected", error,
                context={"formulas": [pair[0] for pair in formula_result_pairs]},
                fallback="保留公式计算结果，跳过时间线",
            )
            all_steps.append(
                f"\n[时间轴意外退化: {diagnostic['error_type']}: {diagnostic['message']}]"
            )

    # 链式补全发生在逐步执行期间；提交前把实际参数固化进正式 IR，
    # 否则保存记录会保留 null 而无法离线重放。
    if not _refresh_runtime_ir_after_chain(data):
        all_steps.append("\n【事务回滚】实际链式参数未能固化为可重放 IR。")
        return (
            "\n".join(all_steps), all_conclusions, all_results,
            formula_result_pairs, "实际链式参数未能固化为可重放 IR",
        )

    # 提交点：世界状态只在 persistent=True 时提交；成功的假设计算仍进入计算日志。
    if state_machine is not None and persistent and working_state is not None:
        state_machine.restore(working_state.snapshot())
    if comp_log is not None and working_log is not None:
        comp_log.restore(working_log.snapshot())

    return ("\n".join(all_steps), all_conclusions, all_results,
            formula_result_pairs, None)


def _refresh_runtime_ir_after_chain(data: dict) -> bool:
    """Freeze chain-resolved parameters into the replayable canonical IR."""
    try:
        executed_ir = migrate_ir(data)
        source_ir = data.get("_canonical_ir")
        if isinstance(source_ir, dict) and validate_ir(source_ir)["valid"]:
            executed_ir = preserve_world_evidence(executed_ir, source_ir)
        if not validate_ir(executed_ir)["valid"]:
            return False
        data["_canonical_ir"] = executed_ir
        return True
    except (TypeError, ValueError):
        return False


def _refresh_translation_execution_display(
    translation_text: str,
    previous_display: str,
    data: dict,
) -> str:
    """Replace the pre-execution adapter snapshot with final replayable data."""
    current_display = format_translation_display(data)
    if previous_display in translation_text:
        return translation_text.replace(previous_display, current_display, 1)
    return (
        translation_text
        + "\n\n── 执行后正式 IR（链式参数已固化） ──\n"
        + json.dumps(data.get("_canonical_ir", {}), ensure_ascii=False, indent=2)
    )


def _detect_hypothetical(question, data):
    """程序级假设性检测：关键词匹配强制覆盖intent

    兜底LLM分类器在"如果"+"是多少"同时出现时偏向solve的问题。
    当问题包含假设性关键词时，强制设置 intent=hypothetical, persistent=false。
    返回 (是否覆盖, 原intent, 原persistent)
    """
    HYPOTHETICAL_KEYWORDS = ["如果", "假设", "若", "改为", "换成", "变成", "变为"]
    is_hypothetical = any(kw in question for kw in HYPOTHETICAL_KEYWORDS)

    if is_hypothetical and data.get("intent") != "simulate":
        original_intent = data.get("intent")
        original_persistent = data.get("persistent")
        data["intent"] = "hypothetical"
        data["persistent"] = False
        return True, original_intent, original_persistent

    return False, None, None


def _is_simulation_question(question):
    patterns = [
        r"持续模拟", r"逐步推进", r"推进到", r"演化到",
        r"模拟.{0,8}(?:秒|分钟|落地|停止|碰撞|接下来)",
    ]
    return any(re.search(pattern, question) for pattern in patterns)


def _detect_simulation(question, data):
    """显式持续模拟关键词只建立隔离会话，不允许自动提交世界状态。"""
    requested = data.get("intent") == "simulate" or _is_simulation_question(question)
    if not requested:
        return False, None, None
    original_intent = data.get("intent")
    original_persistent = data.get("persistent")
    data["intent"] = "simulate"
    data["persistent"] = False
    simulation = data.get("simulation")
    if not isinstance(simulation, dict):
        data["simulation"] = {"dt": 0.01, "formula_index": 0, "auto_run": False}
    else:
        simulation["auto_run"] = False
    return original_intent != "simulate" or original_persistent is not False, original_intent, original_persistent


def _auto_fill_params(data, state_machine, comp_log=None, question=""):
    """从状态机自动补全公式缺失参数（程序兜底）

    核心原则：只补null，不改判。
    - 补缺：LLM传null/None时，从状态机/计算日志填入
    - 不改判：LLM传了显式值（即使是0），不覆盖
    - 补全时同步更新param_sources，标记source=auto_fill，便于白箱可视化

    补全项：
    - velocity1：null时从状态机合速度补全，并同步修正height1
    - resistance_force：null且params含velocity2键时，从状态机或计算日志补全
    - velocity2：params中velocity2键存在且值为null、且resistance_force存在时补0
    - gravity：null或9.8（默认）时，状态机有非默认值则覆盖
    """
    if not state_machine:
        return []

    log = []
    param_sources = data.get("param_sources", {})

    # 统一获取公式列表
    if "formulas" in data and data["formulas"]:
        formula_items = data["formulas"]
    elif data.get("formula"):
        formula_items = [{"formula": data["formula"], "params": data.get("params", {})}]
    else:
        return []

    for item in formula_items:
        fname = item.get("formula")
        if fname not in FORMULAS:
            continue
        params = item.get("params", {})
        obj_name = item.get("object_name", data.get("object_name", "default"))
        item_sources = item.setdefault("param_sources", {})

        # 原生规律首先使用声明式映射补参；只允许读取明确绑定的目标对象。
        law = LAW_REGISTRY.get(fname)
        if law is not None:
            declared_fills = resolve_state_inputs(law, params, state_machine, obj_name)
            for fill in declared_fills:
                item_sources[fill["parameter"]] = {
                    "source": "auto_fill", "note": f"从 {fill['property_path']} 补全", "confidence": 1.0,
                }
                log.append(f"{fill['parameter']} = {fill['value']}（声明映射 {fill['property_path']}）")

        if fname == "work_energy":
            # ── 补全 velocity1：null 时从状态机合速度补全 ──
            # 只补null，不改判：LLM传了显式值（含0）不覆盖
            # 假设性场景亦补——persistent=false保证SM不被污染，补值来自真实世界状态
            v1_current = params.get("velocity1")
            if v1_current is None:
                speed_sm = None
                vx = state_machine.get(obj_name, "vx")
                vy = state_machine.get(obj_name, "vy")
                if vx is not None and vy is not None:
                    speed_sm = round(math.sqrt(vx**2 + vy**2), 4)
                else:
                    vel = state_machine.get(obj_name, "velocity")
                    if vel is not None:
                        speed_sm = abs(vel)
                if speed_sm is not None:
                    params["velocity1"] = speed_sm
                    log.append(f"velocity1 = {speed_sm}（从状态机 {obj_name} 合速度补全）")
                    param_sources["velocity1"] = {"source": "auto_fill", "note": f"从状态机 {obj_name} 合速度补全", "confidence": 1.0}
                    # velocity1 是当前位置速度，同步修正 height1 为当前位置高度
                    pos_y = state_machine.get(obj_name, "position_y")
                    if pos_y is not None:
                        old_h1 = params.get("height1")
                        if old_h1 != pos_y:
                            params["height1"] = pos_y
                            log.append(f"height1 = {pos_y}（因velocity1补全，同步修正为当前高度；原值={old_h1}）")
                            param_sources["height1"] = {"source": "auto_fill", "note": f"因velocity1补全同步修正，原值={old_h1}", "confidence": 1.0}

            # ── 补全 resistance_force：从状态机或计算日志 ──
            # 守卫：仅当LLM的params中包含velocity2键时才补（LLM提了v2说明公式涉及停止）
            rf = params.get("resistance_force")
            if rf is None and "velocity2" in params:
                # 优先从状态机查找 average_resistance_force
                for attr_name in ("average_resistance_force", "resistance_force"):
                    rf_sm = state_machine.get(obj_name, attr_name)
                    if rf_sm is None:
                        # 也查其他对象
                        for oname in state_machine.get_object_names():
                            rf_sm = state_machine.get(oname, attr_name)
                            if rf_sm is not None:
                                break
                    if rf_sm is not None:
                        params["resistance_force"] = rf_sm
                        log.append(f"resistance_force = {rf_sm}（从状态机 {attr_name} 补全）")
                        param_sources["resistance_force"] = {"source": "auto_fill", "note": f"从状态机 {attr_name} 补全", "confidence": 1.0}
                        break
                # 如果状态机也没有，从计算日志查找
                if params.get("resistance_force") is None and comp_log:
                    for entry in reversed(comp_log.get_entries()):
                        result = entry.get("result", {})
                        if "average_resistance_force" in result:
                            rf_val = result["average_resistance_force"]
                            params["resistance_force"] = rf_val
                            log.append(f"resistance_force = {rf_val}（从计算日志 [{entry.get('formula')}] 补全）")
                            param_sources["resistance_force"] = {"source": "auto_fill", "note": f"从计算日志 [{entry.get('formula')}] 补全", "confidence": 1.0}
                            break

            # ── 补全 velocity2=0：阻力存在且物体应停止 ──
            # 守卫：仅当LLM的params中已包含velocity2键（值为null）时才补
            if "velocity2" in params and params["velocity2"] is None and params.get("resistance_force") is not None:
                params["velocity2"] = 0
                log.append(f"velocity2 = 0（阻力存在，物体停止）")
                param_sources["velocity2"] = {"source": "auto_fill", "note": "阻力存在，物体停止", "confidence": 1.0}

            # ── 补全 gravity：从状态机全局常量 ──
            g_sm = _get_state_gravity(state_machine, obj_name)
            if g_sm is not None:
                g_current = params.get("gravity")
                # 状态机有非默认值(≠9.8)时，覆盖当前默认值
                if g_current is None or (g_current == 9.8 and g_sm != 9.8):
                    params["gravity"] = g_sm
                    log.append(f"gravity = {g_sm}（从状态机补全，覆盖默认9.8）")
                    param_sources["gravity"] = {"source": "auto_fill", "note": f"从状态机补全，覆盖默认9.8", "confidence": 1.0}

        elif fname == "projectile_horizontal":
            # ── 补全 initial_velocity：null 时从状态机速度补全 ──
            # 平抛初速度 = 水平抛出时的速度，通常来自前序公式（如斜面滑下/水平摩擦后的速度）
            iv_current = params.get("initial_velocity")
            if iv_current is None:
                iv_sm = None
                # 优先取1D标量速度（斜面/水平面滑行后的速度）
                vel = state_machine.get(obj_name, "velocity")
                if vel is not None:
                    iv_sm = abs(vel)
                else:
                    # 尝试从vx取（2D运动的水平分量）
                    vx = state_machine.get(obj_name, "vx")
                    if vx is not None:
                        iv_sm = abs(vx)
                if iv_sm is not None:
                    params["initial_velocity"] = iv_sm
                    log.append(f"initial_velocity = {iv_sm}（从状态机 {obj_name} 速度补全）")
                    param_sources["initial_velocity"] = {"source": "auto_fill", "note": f"从状态机 {obj_name} 速度补全", "confidence": 1.0}

            # ── 补全 gravity：从状态机全局常量 ──
            g_sm = _get_state_gravity(state_machine, obj_name)
            if g_sm is not None:
                g_current = params.get("gravity")
                if g_current is None or (g_current == 9.8 and g_sm != 9.8):
                    params["gravity"] = g_sm
                    log.append(f"gravity = {g_sm}（从状态机补全，覆盖默认9.8）")
                    param_sources["gravity"] = {"source": "auto_fill", "note": f"从状态机补全，覆盖默认9.8", "confidence": 1.0}

        elif fname in ("momentum_conservation", "collision"):
            # ── 补全 velocity1_before：null 时从状态机速度补全 ──
            # 动量守恒/碰撞的碰前速度，通常来自前序公式的计算结果
            # 需跨对象查找：碰撞的object_name可能是系统名(如cart_ball_system)，
            #   但速度属于个体对象(如ball)，所以优先查本对象，再查所有对象
            v1b_current = params.get("velocity1_before")
            if v1b_current is None:
                v_sm = _lookup_velocity(state_machine, obj_name)
                if v_sm is not None:
                    params["velocity1_before"] = v_sm
                    log.append(f"velocity1_before = {v_sm}（从状态机速度补全）")
                    param_sources["velocity1_before"] = {"source": "auto_fill", "note": "从状态机速度补全", "confidence": 1.0}

        elif fname == "shm_displacement":
            # ── 补全 amplitude：从 ½mv² = ½kA² 推导 A = |v|×√(m/k) ──
            # 普适场景：物体以速度v撞弹簧开始SHM，振幅由能量守恒决定
            A_current = params.get("amplitude")
            if A_current is None:
                k = params.get("spring_constant")
                m = params.get("mass")
                if k is not None and m is not None and k > 0 and m > 0:
                    v_sm = _lookup_velocity(state_machine, obj_name)
                    if v_sm is not None:
                        A_calc = v_sm * math.sqrt(m / k)
                        params["amplitude"] = round(A_calc, 4)
                        log.append(f"amplitude = {round(A_calc, 4)}（从½mv²=½kA²推导：v={v_sm}, m={m}, k={k}）")
                        param_sources["amplitude"] = {"source": "auto_fill", "note": f"从½mv²=½kA²推导，v={v_sm}, m={m}, k={k}", "confidence": 1.0}

        item["params"] = params

    # 同步回 data["params"] 和 data["param_sources"]
    if "formulas" not in data and formula_items:
        data["params"] = formula_items[0].get("params", data.get("params", {}))
    data["param_sources"] = param_sources

    return log


def _lookup_velocity(state_machine, obj_name):
    """从状态机查找速度值（跨对象查找，优先1D标量velocity）

    查找顺序：
    1. 本对象的 velocity（1D标量，斜面/水平面后的速度）
    2. 本对象的 v_final（collision inelastic结果）
    3. 本对象的 vx（2D水平分量）
    4. 遍历所有对象重复上述查找（碰撞的object_name可能是系统名）
    返回绝对值，或 None
    """
    def _check_obj(oname):
        # 1D标量速度
        vel = state_machine.get(oname, "velocity")
        if vel is not None:
            return abs(vel)
        # collision inelastic的共同速度
        v_final = state_machine.get(oname, "v_final")
        if v_final is not None:
            return abs(v_final)
        # 2D水平分量
        vx = state_machine.get(oname, "vx")
        if vx is not None:
            return abs(vx)
        return None

    # 优先查本对象
    result = _check_obj(obj_name)
    if result is not None:
        return result

    # 跨对象查找
    for oname in state_machine.get_object_names():
        if oname == obj_name:
            continue
        result = _check_obj(oname)
        if result is not None:
            return result

    return None


def _get_state_gravity(state_machine, obj_name):
    """从状态机获取 gravity 值（先查对象属性，再查所有对象）"""
    g = state_machine.get(obj_name, "gravity")
    if g is not None:
        return g
    # 遍历所有对象查找 gravity
    for oname in state_machine.get_object_names():
        g = state_machine.get(oname, "gravity")
        if g is not None:
            return g
    return None


def _store_gravity_to_state(state_machine, data, formula_result_pairs):
    """计算后将使用的 gravity 值存入状态机（跨题复用）"""
    if "formulas" in data and data["formulas"]:
        formula_items = data["formulas"]
    elif data.get("formula"):
        formula_items = [{"formula": data["formula"], "params": data.get("params", {})}]
    else:
        return

    for item in formula_items:
        params = item.get("params", {})
        obj_name = item.get("object_name", data.get("object_name", "default"))
        g = params.get("gravity")
        if g is not None:
            # 仅当状态机中尚未存储时才写入（避免反复覆盖）
            existing = state_machine.get(obj_name, "gravity")
            if existing is None:
                state_machine.set_object_attr(obj_name, "gravity", g, source="计算使用值")


# 物理符号 → 公式参数名 的别名映射
_PARAM_ALIASES = {
    # 力学
    "F": "applied_force", "f": "friction_force", "m": "mass", "v": "velocity",
    "a": "acceleration", "g": "gravity", "h": "height", "s": "distance",
    "mu": "friction_coeff", "N": "normal_force", "W": "work",
    "KE": "kinetic_energy", "PE": "potential_energy", "Ep": "elastic_potential_energy",
    "k": "spring_constant", "x": "compression", "T": "period",
    # 热学
    "Q": "heat", "c": "specific_heat", "dT": "temp_change",
    "P": "pressure", "V": "volume", "n": "moles",
    # 电学
    "U": "voltage", "I": "current", "R": "resistance",
}


def _parse_overrides(supplement: str) -> dict:
    """解析补充栏中的参数覆盖值，支持 key=value 格式

    例如: "angle=61.9" → {"angle": 61.9}
          "R=50" → {"resistance": 50}（物理符号自动映射）
          "angle: 61.9, initial_velocity=6.8" → {"angle": 61.9, "initial_velocity": 6.8}
    """
    overrides = {}
    # 匹配 key=value 或 key: value 格式
    pattern = r'(\w+)\s*[=:：]\s*(-?\d+\.?\d*)'
    for m in re.finditer(pattern, supplement):
        key = m.group(1)
        try:
            val = float(m.group(2))
            # 先尝试别名映射，否则直接用原key
            resolved_key = _PARAM_ALIASES.get(key, key)
            overrides[resolved_key] = val
        except ValueError:
            pass
    return overrides


def _iter_formula_nodes(data: dict):
    """Yield formula-bearing dictionaries from legacy or candidate IR."""
    if not isinstance(data, dict):
        return
    candidates = data.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            yield from _iter_formula_nodes(candidate)
        return
    formulas = data.get("formulas")
    if isinstance(formulas, list) and formulas:
        for item in formulas:
            if isinstance(item, dict):
                yield item
        return
    if data.get("formula"):
        yield data


def _apply_user_overrides(data: dict, overrides: dict) -> list[str]:
    """Apply explicit supplement values before adjudication and preserve provenance."""
    patched = []
    for node in _iter_formula_nodes(data):
        params = node.get("params")
        if not isinstance(params, dict):
            continue
        sources = node.get("param_sources")
        if not isinstance(sources, dict):
            sources = {}
            node["param_sources"] = sources
        for key, value in overrides.items():
            if key not in params:
                continue
            old_value = params.get(key)
            if _values_equal(old_value, value):
                continue
            params[key] = value
            sources[key] = {
                "source": "user_corrected",
                "note": "来自补充条件",
                "confidence": 1.0,
            }
            patched.append(f"{key}: {old_value} → {value}")
    return patched


def _values_equal(left, right) -> bool:
    if (
        isinstance(left, (int, float)) and not isinstance(left, bool)
        and isinstance(right, (int, float)) and not isinstance(right, bool)
    ):
        return math.isclose(float(left), float(right), rel_tol=1e-12, abs_tol=1e-12)
    return left == right


def _has_projectile_formula(data: dict) -> bool:
    return any(
        node.get("formula") in {"projectile_horizontal", "projectile_angled"}
        for node in _iter_formula_nodes(data)
    )


def _projectile_direction_is_missing(question: str, supplement: str, data: dict) -> bool:
    """Program guard for a launch whose direction/angle was never specified."""
    if not _has_projectile_formula(data):
        return False
    text = f"{question}\n{supplement}"
    if not re.search(r"[抛投掷扔]", text):
        return False
    # “求水平距离” describes the requested output, not the launch direction.
    launch_text = re.sub(r"水平(?:距离|位移|射程)", "", text)
    explicit_patterns = (
        r"平抛", r"水平(?:向左|向右)?抛", r"沿水平方向",
        r"(?:向左|向右)抛", r"斜抛", r"以.+?角", r"角度",
        r"\d+(?:\.\d+)?\s*(?:°|度)", r"向上抛", r"向下抛",
    )
    return not any(re.search(pattern, launch_text) for pattern in explicit_patterns)


def _format_rejection_reasons(evaluations: list[dict]) -> str:
    lines, seen = [], set()
    for item in evaluations:
        candidate_id = item.get("candidate_id", "?")
        details = []
        for stage in item.get("stages", []):
            detail = stage.get("detail", "")
            if stage.get("passed") or not detail or detail in {
                "输入不可满足，沙盒未完成", "通过",
            }:
                continue
            if detail not in details:
                details.append(detail)
        if not details:
            details = [issue for issue in item.get("issues", []) if issue]
        for detail in details:
            key = (candidate_id, detail)
            if key not in seen:
                seen.add(key)
                lines.append(f"  • {candidate_id}: {detail}")
    return "\n".join(lines)


def _normalize_translation_evidence(data: dict, question: str,
                                    supplement: str) -> list[str]:
    """Align LLM narrative/assumptions with the executable evidence buckets."""
    if not isinstance(data, dict):
        return []
    targets = [data]
    if isinstance(data.get("candidates"), list):
        targets.extend(item for item in data["candidates"] if isinstance(item, dict))
    notes = []
    explicit_text = f"{question}\n{supplement}"
    explicit_rest = bool(re.search(
        r"初(?:始)?速度\s*(?:为|是|=|:|：)?\s*0(?:\s|，|。|；|,|;|$)",
        explicit_text,
    ))
    duration_pattern = re.compile(
        r"duration\s*(?:字段\s*)?(?:设为|设置为|=|:|：)\s*(?:null|none|空值)",
        re.IGNORECASE,
    )
    for target in targets:
        # 弹簧提供发射参数，但发射速度属于后续被发射物。若后续抛体步骤
        # 明确声明从状态读取初速度，程序按该依赖关系统一状态输出对象。
        formula_items = (
            [item for item in target.get("formulas", []) if isinstance(item, dict)]
            if isinstance(target.get("formulas"), list) else []
        )
        for index, item in enumerate(formula_items[:-1]):
            if item.get("formula") != "spring_launch":
                continue
            source_object = item.get(
                "object_name", target.get("object_name", "default"),
            )
            for consumer in formula_items[index + 1:]:
                if consumer.get("formula") not in {
                    "projectile_horizontal", "projectile_angled",
                }:
                    continue
                params = consumer.get("params", {})
                sources = consumer.get("param_sources", {})
                velocity_source = (
                    sources.get("initial_velocity", {})
                    if isinstance(sources, dict) else {}
                )
                depends_on_state = (
                    isinstance(params, dict)
                    and params.get("initial_velocity") is None
                    and isinstance(velocity_source, dict)
                    and velocity_source.get("source") in {
                        "state_machine", "auto_fill", "calc_log",
                    }
                )
                target_object = consumer.get(
                    "object_name", target.get("object_name", "default"),
                )
                if depends_on_state and target_object != source_object:
                    item["object_name"] = target_object
                    notes.append(
                        "将 spring_launch 的状态输出对象"
                        f"从 {source_object} 纠正为后续依赖对象 {target_object}"
                    )
                break

        formula_nodes = []
        if target.get("formula") and isinstance(target.get("param_sources"), dict):
            formula_nodes.append(target)
        if isinstance(target.get("formulas"), list):
            formula_nodes.extend(
                item
                for item in target["formulas"]
                if isinstance(item, dict)
                and isinstance(item.get("param_sources"), dict)
            )
        for node in formula_nodes:
            formula_info = FORMULAS.get(node.get("formula"), {})
            param_specs = formula_info.get("param_specs", {})
            params = node.get("params", {})
            sources = node["param_sources"]
            for param_name, source_info in sources.items():
                spec = param_specs.get(param_name)
                program_default = spec[2] if isinstance(spec, tuple) and len(spec) >= 3 else None
                current_value = params.get(param_name) if isinstance(params, dict) else None
                if (
                    isinstance(source_info, dict)
                    and source_info.get("source") in {"explicit", "estimated"}
                    and "默认" in str(source_info.get("note", ""))
                    and program_default is not None
                    and _values_equal(current_value, program_default)
                ):
                    old_source = source_info["source"]
                    source_info["source"] = "program"
                    source_info["actor"] = "program"
                    source_info["confidence"] = 1.0
                    notes.append(
                        f"将默认参数 {param_name} 从 {old_source} 纠正为 program"
                    )
        analysis = target.get("analysis")
        simulation = target.get("simulation", data.get("simulation"))
        intent = target.get("intent", data.get("intent"))
        if isinstance(analysis, str) and intent == "simulate" and isinstance(simulation, dict):
            normalized = duration_pattern.sub("未设置 duration", analysis)
            if normalized != analysis:
                target["analysis"] = normalized
                notes.append("将“duration=null”规范为“未设置 duration”")
        assumptions = target.get("assumptions")
        if explicit_rest and isinstance(assumptions, list):
            kept = []
            for assumption in assumptions:
                statement = (
                    assumption if isinstance(assumption, str)
                    else assumption.get("statement", "") if isinstance(assumption, dict)
                    else ""
                )
                duplicates_explicit_rest = (
                    ("静止" in statement and any(word in statement for word in ("开始", "初始", "下落")))
                    or bool(re.search(r"初(?:始)?速度.*?0", statement))
                )
                if duplicates_explicit_rest:
                    notes.append("从假设区移除用户已明确给出的静止初态")
                else:
                    kept.append(assumption)
            target["assumptions"] = kept
    return list(dict.fromkeys(notes))


# ======================== 主流程函数 ========================

def do_judge(question, supplement, config_name, base_url, api_key, model, temperature,
             state_machine, comp_log, simulation_manager=None):
    """完整判定流程：路由 → 翻译 → 验证 → 参数解析 → 调度 → 计算 → 渲染

    返回 dict，键为：translation, calculation, final, prev_data, state_display, log_display
    """
    empty_state = ""
    empty_sm = state_machine.format_display() if state_machine else "【状态机】空"
    empty_log = comp_log.format_display() if comp_log else "【计算日志】空"
    if not question.strip():
        return _make_result(prev_data=empty_state, state_display=empty_sm, log_display=empty_log)

    base_url, api_key, model, temperature = _get_effective_config(
        config_name, base_url, api_key, model, temperature
    )

    if not base_url or not model:
        return _make_result(
            final="请先配置模型（填写API地址和模型名称，或选择已保存的配置）",
            prev_data=empty_state,
            state_display=empty_sm,
            log_display=empty_log,
        )

    # ⓪ 路由器：判断问题类型
    route_ok, route_result = route(question, base_url, api_key, model)
    route_display = format_route_display(route_result)
    route_mode = route_result.get("mode", "chat")

    # 明确模拟请求不能被LLM路由误判成聊天；程序规则拥有最终路由权。
    if _is_simulation_question(question) and route_mode != "compute":
        route_mode = "compute"
        route_result = {
            "mode": "compute",
            "reason": "程序检测到明确持续模拟请求，覆盖LLM路由结果",
        }
        route_display = format_route_display(route_result)

    # ── 对话模式：LLM直接回答 ──
    if route_mode == "chat":
        ok, answer = chat_answer(question, base_url, api_key, model, temperature=0.7)
        if ok:
            final = f"{answer}\n\n---\n{route_display}"
        else:
            final = f"{answer}\n\n---\n{route_display}"
        return _make_result(
            translation=route_display,
            final=final,
            state_display=empty_sm,
            log_display=empty_log,
        )

    # ── 计算模式：走完整流程 ──
    # 生成状态机上下文供翻译层参考
    state_context = state_machine.format_for_llm() if state_machine else ""
    # 追加计算日志上下文（让LLM能看到历史计算结果）
    if comp_log:
        log_context = comp_log.format_for_llm()
        if log_context:
            state_context += "\n\n" + log_context

    # ① 翻译层（传入状态机+计算日志上下文）
    ok, data = translate(question, base_url, api_key, model, temperature,
                         supplement=supplement, state_context=state_context)
    if not ok:
        return _make_result(
            translation=route_display,
            final=f"翻译层错误：{data}",
            prev_data=empty_state,
            state_display=empty_sm,
            log_display=empty_log,
        )

    # 论文实验需要区分模型输出与程序规范化结果；在任何修正前保留深拷贝。
    raw_translation = deepcopy(data)
    raw_translation_text = format_raw_translation_json(raw_translation)

    evidence_normalizations = _normalize_translation_evidence(
        data, question, supplement,
    )
    normalization_text = (
        "\n\n【证据归类规范化】" + "；".join(evidence_normalizations)
        if evidence_normalizations else ""
    )
    supplement_overrides = _parse_overrides(supplement)
    supplement_patches = _apply_user_overrides(data, supplement_overrides)

    # Direction is semantic input, not a parameter default.  A single LLM
    # candidate must not silently turn an unspecified throw into a horizontal
    # launch merely because the question asks for horizontal distance.
    if _projectile_direction_is_missing(question, supplement, data):
        pending = {
            "_semantic_ambiguity": "projectile_direction",
            "_translated_data": data,
        }
        return _make_result(
            translation=(
                route_display + "\n\n" + raw_translation_text
                + "\n\n【程序语义检查】抛出方向或角度未明确。"
            ),
            final=("题目没有说明小球的抛出方向，程序不会默认按平抛计算。"
                   "请在补充栏说明“水平向右抛出”，或给出抛射角度，然后点击“补充判定”。"),
            prev_data=json.dumps(pending, ensure_ascii=False),
            state_display=empty_sm,
            log_display=empty_log,
        )

    # 程序级模拟/假设检测必须先于 IR 验证，避免错误 persistent 进入正式契约。
    simulation_overridden, simulation_orig_intent, simulation_orig_persistent = _detect_simulation(question, data)
    hypo_overridden, orig_intent, orig_persistent = _detect_hypothetical(question, data)

    # ①.1 候选裁决：LLM只提候选，程序在状态副本中排除和验算。
    if hypo_overridden and isinstance(data.get("candidates"), list):
        for candidate in data["candidates"]:
            if isinstance(candidate, dict):
                candidate["intent"] = "hypothetical"
                candidate["persistent"] = False
    candidate_result = evaluate_candidates(data, state_machine)
    candidate_text = format_adjudication(candidate_result)
    if candidate_result["status"] == "needs_user":
        valid_options = []
        for index, item in enumerate(candidate_result["evaluations"], 1):
            if not item["valid"]:
                continue
            valid_options.append(
                f"  候选{index} / {item['candidate_id']} · {item['label']}"
                + (f"（{item['reason']}）" if item.get("reason") else "")
            )
        bundle = {"_candidate_bundle": data}
        return _make_result(
            translation=(
                route_display + "\n\n" + raw_translation_text
                + "\n\n" + candidate_text + normalization_text
            ),
            final=("存在多个均能通过程序检查、但预测结果不同的解释。为避免程序替你决定语义，"
                   "本次未执行、状态未改变。\n\n" + "\n".join(valid_options)
                   + "\n\n请在补充栏输入“候选1 / 候选2”或“candidate=c1”。"),
            prev_data=json.dumps(bundle, ensure_ascii=False),
            state_display=empty_sm, log_display=empty_log,
        )
    if candidate_result["status"] == "rejected":
        evaluations = candidate_result["evaluations"]
        if len(evaluations) == 1 and any(
            stage["stage"] == "inputs" and not stage["passed"]
            for stage in evaluations[0]["stages"]
        ):
            candidate = evaluations[0]["candidate"]
            details = "; ".join(evaluations[0]["issues"])
            return _make_result(
                translation=(
                    route_display + "\n\n" + raw_translation_text
                    + "\n\n" + candidate_text + normalization_text
                ),
                final=(format_missing_prompt(candidate) if has_missing_params(candidate)
                       else f"候选解释成立，但已知量不足，尚不能执行：{details}"),
                prev_data=json.dumps(candidate, ensure_ascii=False),
                state_display=empty_sm, log_display=empty_log,
            )
        rejection_reasons = _format_rejection_reasons(evaluations)
        return _make_result(
            translation=(
                route_display + "\n\n" + raw_translation_text
                + "\n\n" + candidate_text + normalization_text
            ),
            final=(
                (
                    "题目条件完整，但指定的小角度单摆模型不适用于当前摆角，"
                    "程序没有使用失效近似强行计算，状态未改变。"
                    + (f"\n\n具体原因：\n{rejection_reasons}" if rejection_reasons else "")
                    + "\n\n若要继续，请把摆角改到 0–15°，"
                    "或接入适用于大摆角的非线性单摆模型。"
                )
                if any(
                    item.get("candidate", {}).get("formula") == "simple_pendulum"
                    and any("小角度近似" in issue for issue in item.get("issues", []))
                    for item in evaluations
                )
                else (
                    "所有候选均被程序规则或沙盒验算排除，状态未改变。"
                    + (f"\n\n具体原因：\n{rejection_reasons}" if rejection_reasons else "")
                    + "\n\n请补充条件或修正场景。"
                )
            ),
            prev_data=json.dumps({"_candidate_bundle": data}, ensure_ascii=False),
            state_display=empty_sm, log_display=empty_log,
        )
    data = candidate_result["selected"]

    # ①.2 正式 IR：被选候选确定性迁移 → Schema/量纲/对象/关系验证 → 执行适配。
    try:
        canonical_ir = migrate_ir(data)
        ir_validation = validate_ir(canonical_ir)
    except (TypeError, ValueError) as error:
        return _make_result(
            translation=route_display + "\n\n" + raw_translation_text,
            final=f"IR迁移失败，已停止计算：{error}",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm, log_display=empty_log,
        )
    if not ir_validation["valid"]:
        issue_text = "\n".join(
            f"  • [{item['code']}] {item['path']}: {item['message']}"
            for item in ir_validation["issues"]
        )
        return _make_result(
            translation=(
                route_display + "\n\n" + raw_translation_text
                + "\n\n【IR验证】未通过\n" + issue_text
            ),
            final="IR结构或语义验证未通过，程序拒绝执行。",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm, log_display=empty_log,
        )
    data = to_execution_data(canonical_ir)

    # 格式化执行适配数据，并明确展示已经通过的 IR 契约版本。
    execution_display = format_translation_display(data)
    translation_text = (
        route_display + "\n\n"
        + raw_translation_text + "\n\n"
        + candidate_text + "\n\n"
        + f"【IR验证】✅ {canonical_ir['ir_version']}（结构/量纲/对象/关系）\n\n"
        + execution_display
    )
    if evidence_normalizations:
        translation_text += (
            "\n\n【证据归类规范化】"
            + "；".join(evidence_normalizations)
        )
    if supplement_patches:
        translation_text += "\n\n【用户补充覆盖】" + "，".join(supplement_patches)
    if hypo_overridden:
        translation_text += f"\n\n【意图纠正】检测到假设性关键词，intent: {orig_intent}→hypothetical, persistent: {orig_persistent}→False"
    if simulation_overridden:
        translation_text += (f"\n\n【意图纠正】检测到持续模拟请求，intent: "
                             f"{simulation_orig_intent}→simulate, persistent: "
                             f"{simulation_orig_persistent}→False")

    # ①.5 翻译层验证：程序化检验analysis与JSON的一致性
    analysis_text = data.get("analysis", "")
    validation = validate_translation(analysis_text, data)
    if validation["has_warning"]:
        translation_text += "\n\n" + validation["summary"]

    # 验证阻断：>5%不一致的参数，停止后续流程，提示纠正
    serious_warnings = [w for w in validation["warnings"] if w.get("level", "").startswith("❌")]
    if serious_warnings:
        correction_hints = []
        for w in serious_warnings:
            hint = f"{w.get('param_path', w['param'])}={w['analysis_value']}"
            correction_hints.append(hint)
        hint_text = "\n".join(correction_hints)
        block_msg = "⚠️ 翻译层验证未通过，已停止计算。\n\n"
        for w in serious_warnings:
            block_msg += f"  • 参数 {w['param']}：应为 {w['analysis_value']}，但错误传导为 {w['json_value']}（偏差{w['deviation']}）\n"
        block_msg += (
            f"\n💡 请在下方「补充参数」栏中填入正确值，然后点击「补充并重新判定」按钮：\n"
            f"{hint_text}"
        )
        return _make_result(
            translation=translation_text,
            final=block_msg,
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm,
            log_display=empty_log,
        )

    # ② 参数解析层：标签 → 数值
    params = data.get("params", {})
    param_sources = data.get("param_sources", {})
    resolved_params, resolve_log = resolve_params(params, param_sources)

    # 用解析后的参数替换原始参数
    data["params"] = resolved_params

    # 如果有解析日志，追加到翻译层输出
    if resolve_log:
        resolve_text = "\n【参数解析层】\n" + "\n".join(resolve_log)
        translation_text += resolve_text

    # ②.5 参数自动补全：从状态机补全缺失参数（程序兜底，LLM不稳定时补位）
    auto_fill_log = _auto_fill_params(data, state_machine, comp_log=comp_log, question=question)
    if auto_fill_log:
        translation_text += "\n【参数自动补全】\n" + "\n".join(f"  {log_entry}" for log_entry in auto_fill_log)

    # 保存实际执行时的完整 IR（包含程序解析和自动补全后的值），用于重放。
    runtime_ir = preserve_world_evidence(migrate_ir(data), canonical_ir)
    runtime_validation = validate_ir(runtime_ir)
    if not runtime_validation["valid"]:
        return _make_result(
            translation=translation_text,
            final="参数解析后的 IR 未通过二次验证，程序拒绝执行。",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm, log_display=empty_log,
        )
    data["_canonical_ir"] = runtime_ir
    data["_raw_translation"] = raw_translation

    # ②.8 显式持续模拟：只建立隔离会话，不先计算端点、不写真实状态。
    if data.get("intent") == "simulate":
        if simulation_manager is None:
            return _make_result(
                translation=translation_text,
                final="持续模拟请求已验证，但当前调用方未提供 SimulationSessionManager，未推进也未修改状态。",
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        simulation_config = data.get("simulation", {})
        try:
            simulation_manager.prepare_from_ir(
                runtime_ir,
                dt=simulation_config.get("dt", 0.01),
                duration=simulation_config.get("duration"),
                formula_index=simulation_config.get("formula_index", 0),
            )
        except (KeyError, TypeError, ValueError, IndexError) as error:
            return _make_result(
                translation=translation_text,
                final=f"持续模拟程序建立失败，状态未改变：{type(error).__name__}: {error}",
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
                simulation_display=simulation_manager.format_display(),
            )
        simulation_text = simulation_manager.format_display()
        return _make_result(
            translation=translation_text + "\n\n" + simulation_text,
            calculation=format_simulation_initial(simulation_manager.require_engine()),
            final=("持续模拟会话已建立，但尚未推进，也未写入真实世界状态。"
                   "请显式执行 step/run_event/run_complete；确认结果后再 commit。"),
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
            simulation_display=simulation_text,
        )

    # ③ 调度层 + ④ 计算层 —— 先尝试计算，不因LLM标记missing而阻断
    persistent = data.get("persistent", True)
    intent = data.get("intent", "solve")
    calc_text, all_conclusions, all_results, formula_result_pairs, err = _run_calculation(
        data, comp_log=comp_log, persistent=persistent, intent=intent,
        state_machine=state_machine)

    # 计算失败时：结合LLM的missing提示和引擎错误信息，生成补参提示
    if err:
        if has_missing_params(data):
            missing_prompt = format_missing_prompt(data)
            return _make_result(
                translation=translation_text,
                final=missing_prompt,
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=empty_sm,
                log_display=empty_log,
            )
        analysis = data.get("analysis", err)
        return _make_result(
            translation=translation_text,
            final=f"无法匹配公式：{analysis}",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm,
            log_display=empty_log,
        )

    translation_text = _refresh_translation_execution_display(
        translation_text, execution_display, data,
    )

    if not all_conclusions:
        if has_missing_params(data):
            missing_prompt = format_missing_prompt(data)
            return _make_result(
                translation=translation_text,
                calculation=calc_text,
                final=missing_prompt,
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=empty_sm,
                log_display=empty_log,
            )
        return _make_result(
            translation=translation_text,
            calculation=calc_text,
            final="所有公式计算均失败",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=empty_sm,
            log_display=empty_log,
        )

    # 场景事实与公式结果已由 _run_calculation 在同一事务中提交。

    # 存储 gravity 到状态机（跨题复用）
    if persistent:
        _store_gravity_to_state(state_machine, data, formula_result_pairs)

    # 意图信息已在format_translation_display的决策摘要中显示
    # 仅当程序覆盖时额外标注（已在假设性检测步骤添加）

    # 构建给渲染层的摘要（包含完整计算步骤，防止LLM编数字）
    estimated = get_estimated_params(data)
    render_input = {
        "用户问题": question,
        "翻译假设": data.get("assumptions", []),
        "参数解析": resolve_log if resolve_log else "无标签参数",
        "计算结论": all_conclusions,
        "详细结果": all_results,
        "程序化直观参照": build_intuitive_references(all_results),
        "完整计算过程": calc_text,
    }
    render_summary = json.dumps(render_input, ensure_ascii=False, indent=2)

    # ⑤ 渲染层
    ok, rendered = render(
        render_summary, base_url, api_key, model, temperature,
        assumptions=estimated if estimated else None,
    )

    # 渲染层输出：前缀程序计算结论（白箱标注：程序算的 vs LLM说的）
    calc_result_prefix = ""
    if all_conclusions:
        calc_result_prefix = "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n🔬【程序计算结论】" + "；".join(all_conclusions) + "\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"

    if not ok:
        final = calc_result_prefix + f"渲染失败：{rendered}\n\n原始结论：{'；'.join(all_conclusions)}"
    else:
        final = calc_result_prefix + rendered

    return _make_result(
        translation=translation_text,
        calculation=calc_text,
        final=final,
        prev_data=json.dumps(data, ensure_ascii=False),
        state_display=state_machine.format_display(),
        log_display=comp_log.format_display(),
    )


def do_patch_and_continue(question, supplement, prev_data_str, state_machine, comp_log,
                          config_name, base_url, api_key, model, temperature,
                          simulation_manager=None):
    """修正参数后继续流程：不走重新翻译，直接修补翻译结果并继续计算

    返回 dict，键为：translation, calculation, final, prev_data, state_display, log_display
    """
    if not prev_data_str or not supplement.strip():
        return do_judge(question, supplement, config_name, base_url, api_key, model, temperature, state_machine, comp_log, simulation_manager)

    base_url, api_key, model, temperature = _get_effective_config(
        config_name, base_url, api_key, model, temperature
    )

    # 恢复上一次的翻译数据
    try:
        data = json.loads(prev_data_str)
    except (json.JSONDecodeError, TypeError):
        return _make_result(
            final="无法恢复上一次翻译结果，请重新提交判定",
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )

    # Semantic ambiguity requires retranslation with the supplement.  This is
    # still a single “补充判定” action and avoids patching numeric values onto
    # an interpretation whose physical meaning has changed.
    if data.get("_semantic_ambiguity"):
        result = do_judge(
            question, supplement, config_name, base_url, api_key, model,
            temperature, state_machine, comp_log, simulation_manager,
        )
        result["translation"] = (
            "【语义补充重判】已将本次补充并入原问题重新翻译："
            + supplement.strip() + "\n\n" + result.get("translation", "")
        )
        return result

    # 上一次若因多候选歧义停止，本次只接受用户选择，程序直接取候选，不让LLM重选。
    selected_label = None
    if isinstance(data.get("_candidate_bundle"), dict):
        match = re.search(
            r"(?:候选|candidate(?:_id)?)[\s:=#-]*(c?\d+)",
            supplement, re.IGNORECASE,
        )
        if not match and re.fullmatch(r"\s*c?\d+\s*", supplement, re.IGNORECASE):
            match = re.search(r"c?\d+", supplement, re.IGNORECASE)
        selector = match.group(1) if match and match.lastindex else (match.group(0).strip() if match else None)
        if selector is None:
            return _make_result(
                final="上一次存在多个合法解释。请明确输入“候选1 / 候选2”或“candidate=c1”。",
                prev_data=prev_data_str,
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        chosen = select_candidate(data["_candidate_bundle"], selector)
        if chosen is None:
            return _make_result(
                final=f"不存在候选 {selector}，请按上次列出的编号选择。",
                prev_data=prev_data_str,
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        data = chosen
        choice_check = evaluate_candidates(data, state_machine)
        if choice_check["status"] == "rejected":
            return _make_result(
                translation=format_adjudication(choice_check),
                final=(f"候选 {selector} 未通过当前状态下的程序复核，拒绝执行。"
                       "请从上次列出的合法候选中选择。"),
                prev_data=prev_data_str,
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        selected_label = f"用户确认 {data.get('candidate_id')} · {data.get('label')}"

    # 解析覆盖值
    overrides = _parse_overrides(supplement)
    if not overrides and selected_label is None:
        return do_judge(question, supplement, config_name, base_url, api_key, model, temperature, state_machine, comp_log, simulation_manager)

    # 用覆盖值修补params
    params = data.get("params", {})
    patched = [selected_label] if selected_label else []
    effective_overrides = {}
    for key, val in overrides.items():
        old_val = params.get(key)
        if _values_equal(old_val, val):
            continue
        params[key] = val
        patched.append(f"{key}: {old_val} → {val}")
        effective_overrides[key] = val
    data["params"] = params

    # 同步更新param_sources，标记为用户修正
    param_sources = data.get("param_sources", {})
    for key in effective_overrides:
        if key in param_sources:
            param_sources[key]["source"] = "user_corrected"
            param_sources[key]["note"] = f"用户修正（原值与analysis不一致）"
            param_sources[key]["confidence"] = 1.0
        else:
            param_sources[key] = {
                "source": "user_corrected",
                "note": "用户修正",
                "confidence": 1.0,
            }
    data["param_sources"] = param_sources

    # 清除missing_params中已修正的参数
    missing = data.get("missing_params", [])
    if isinstance(missing, list):
        data["missing_params"] = [
            m for m in missing if m.get("name") not in effective_overrides
        ]

    # 重新格式化翻译层输出
    raw_translation = data.get("_raw_translation")
    raw_evidence = (
        format_raw_translation_json(raw_translation) + "\n\n"
        if isinstance(raw_translation, dict) else ""
    )
    execution_display = format_translation_display(data)
    translation_text = (
        "【参数修正】" + "，".join(patched) + "\n\n"
        + raw_evidence + execution_display
    )

    # 重新验证
    analysis_text = data.get("analysis", "")
    validation = validate_translation(analysis_text, data)
    if validation["has_warning"]:
        translation_text += "\n\n" + validation["summary"]

    # 如果仍有严重不一致，再次阻断
    serious_warnings = [w for w in validation["warnings"] if w.get("level", "").startswith("❌")]
    if serious_warnings:
        correction_hints = [f"{w.get('param_path', w['param'])}: {w['analysis_value']}" for w in serious_warnings]
        block_msg = "⚠️ 修正后仍存在严重不一致：\n\n"
        for w in serious_warnings:
            block_msg += f"  • 参数 {w['param']}：JSON值为 {w['json_value']}，analysis中为 {w['analysis_value']}（偏差{w['deviation']}）\n"
        block_msg += f"\n💡 请在补充栏继续修正：\n" + "\n".join(correction_hints)
        return _make_result(
            translation=translation_text,
            final=block_msg,
            prev_data=prev_data_str,
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )

    # 验证通过，继续后续流程
    # ② 参数解析层
    resolved_params, resolve_log = resolve_params(params, param_sources)
    data["params"] = resolved_params

    if resolve_log:
        resolve_text = "\n【参数解析层】\n" + "\n".join(resolve_log)
        translation_text += resolve_text

    auto_fill_log = _auto_fill_params(data, state_machine, comp_log=comp_log, question=question)
    if auto_fill_log:
        translation_text += "\n【参数自动补全】\n" + "\n".join(f"  {entry}" for entry in auto_fill_log)

    patched_ir = migrate_ir(data)
    source_ir = data.get("_canonical_ir")
    if isinstance(source_ir, dict):
        try:
            source_ir = migrate_ir(source_ir)
        except (TypeError, ValueError):
            source_ir = None
        if source_ir is not None and validate_ir(source_ir)["valid"]:
            patched_ir = preserve_world_evidence(patched_ir, source_ir)
    patched_validation = validate_ir(patched_ir)
    if not patched_validation["valid"]:
        return _make_result(
            translation=translation_text,
            final="修正后的 IR 未通过结构/量纲验证，程序拒绝执行。",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )
    data["_canonical_ir"] = patched_ir

    # 补参后的模拟请求仍只建立隔离会话，不能退化为端点计算并提交。
    if data.get("intent") == "simulate":
        if simulation_manager is None:
            return _make_result(
                translation=translation_text,
                final="模拟参数已修正，但当前调用方未提供 SimulationSessionManager，状态未改变。",
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        simulation_config = data.get("simulation", {})
        try:
            simulation_manager.prepare_from_ir(
                patched_ir,
                dt=simulation_config.get("dt", 0.01),
                duration=simulation_config.get("duration"),
                formula_index=simulation_config.get("formula_index", 0),
            )
        except (KeyError, TypeError, ValueError, IndexError) as error:
            return _make_result(
                translation=translation_text,
                final=f"修正后仍无法建立模拟程序：{type(error).__name__}: {error}",
                prev_data=json.dumps(data, ensure_ascii=False),
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
                simulation_display=simulation_manager.format_display(),
            )
        simulation_text = simulation_manager.format_display()
        return _make_result(
            translation=translation_text + "\n\n" + simulation_text,
            calculation=format_simulation_initial(simulation_manager.require_engine()),
            final="模拟参数已修正，会话已建立；尚未推进，真实状态未改变。",
            prev_data=json.dumps(data, ensure_ascii=False),
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
            simulation_display=simulation_text,
        )

    # ③④ 调度+计算层
    persistent = data.get("persistent", True)
    intent = data.get("intent", "solve")
    calc_text, all_conclusions, all_results, formula_result_pairs, err = _run_calculation(
        data, comp_log=comp_log, persistent=persistent, intent=intent,
        state_machine=state_machine)

    if err:
        if has_missing_params(data):
            return _make_result(
                translation=translation_text,
                final=format_missing_prompt(data),
                prev_data=prev_data_str,
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        return _make_result(
            translation=translation_text,
            final=f"计算错误：{err}",
            prev_data=prev_data_str,
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )

    translation_text = _refresh_translation_execution_display(
        translation_text, execution_display, data,
    )

    if not all_conclusions:
        if has_missing_params(data):
            return _make_result(
                translation=translation_text,
                calculation=calc_text,
                final=format_missing_prompt(data),
                prev_data=prev_data_str,
                state_display=state_machine.format_display(),
                log_display=comp_log.format_display(),
            )
        return _make_result(
            translation=translation_text,
            calculation=calc_text,
            final="所有公式计算均失败",
            prev_data=prev_data_str,
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )

    # state_outputs 已在 _run_calculation 循环内逐步写入（支持链式计算），此处不再重复

    # ⑤ 渲染层
    estimated = get_estimated_params(data)
    render_input = {
        "用户问题": question,
        "翻译假设": data.get("assumptions", []),
        "参数修正": patched,
        "参数解析": resolve_log if resolve_log else "无标签参数",
        "计算结论": all_conclusions,
        "详细结果": all_results,
        "程序化直观参照": build_intuitive_references(all_results),
        "完整计算过程": calc_text,
    }
    render_summary = json.dumps(render_input, ensure_ascii=False, indent=2)

    ok, rendered = render(
        render_summary, base_url, api_key, model, temperature,
        assumptions=estimated if estimated else None,
    )
    if not ok:
        final = f"计算完成但渲染失败：{rendered}\n\n原始结论：{'；'.join(all_conclusions)}"
    else:
        final = rendered

    return _make_result(
        translation=translation_text,
        calculation=calc_text,
        final=final,
        prev_data=json.dumps(data, ensure_ascii=False),
        state_display=state_machine.format_display(),
        log_display=comp_log.format_display(),
    )


def do_simulation_control(action, simulation_manager, state_machine, comp_log,
                          value=None):
    """不调用 LLM 的显式模拟控制入口。commit 是唯一写入真实状态的动作。"""
    if not isinstance(simulation_manager, SimulationSessionManager):
        return _make_result(
            final="模拟控制器无效。",
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
        )
    normalized = str(action or "").strip().lower()
    labels = {
        "status": "查看状态", "step": "推进一步", "run_for": "推进指定时长",
        "run_event": "推进到下一事件", "run_complete": "推进至完成",
        "pause": "暂停", "resume": "继续", "fork": "建立分支",
        "select": "切换分支", "commit": "提交世界状态", "discard": "丢弃会话",
    }
    engine_before = simulation_manager.active_engine
    trace_start = len(engine_before.trace) if engine_before is not None else 0
    commit_record = None
    try:
        if normalized == "status":
            pass
        elif normalized == "step":
            simulation_manager.step(float(value) if value is not None else None)
        elif normalized == "run_for":
            simulation_manager.run_for(float(value))
        elif normalized == "run_event":
            simulation_manager.run_to_next_event()
        elif normalized == "run_complete":
            simulation_manager.run_until_complete()
        elif normalized == "pause":
            simulation_manager.pause()
        elif normalized == "resume":
            simulation_manager.resume()
        elif normalized == "fork":
            simulation_manager.fork(str(value))
        elif normalized == "select":
            simulation_manager.select_branch(str(value))
        elif normalized == "commit":
            commit_record = simulation_manager.commit(state_machine)
            comp_log.record(
                "simulation_commit",
                {
                    "simulation_time": commit_record["simulation_time"],
                },
                {
                    "explicit_commit": True,
                    "simulation_time": commit_record["simulation_time"],
                },
                intent="simulation_commit",
                persistent=True,
                obj_name=str(commit_record["branch_id"]),
            )
        elif normalized == "discard":
            simulation_manager.discard()
        else:
            raise ValueError(f"未知模拟动作: {action}")
    except (TypeError, ValueError, RuntimeError) as error:
        display = simulation_manager.format_display()
        return _make_result(
            final=f"模拟操作失败：{type(error).__name__}: {error}",
            state_display=state_machine.format_display(),
            log_display=comp_log.format_display(),
            simulation_display=display,
        )
    display = simulation_manager.format_display()
    engine_after = simulation_manager.active_engine
    new_records = (
        engine_after.trace[trace_start:]
        if engine_after is not None and engine_after is engine_before
        else []
    )
    calculation = format_simulation_operation(
        labels.get(normalized, normalized),
        new_records,
        value=value,
        commit_record=commit_record,
        status=simulation_manager.status(),
    )
    state_changed = normalized == "commit"
    return _make_result(
        calculation=calculation,
        final=(f"模拟操作完成：{labels.get(normalized, normalized)}。"
               + ("结果已显式提交到真实状态。" if state_changed
                  else "真实状态未改变。")),
        state_display=state_machine.format_display(),
        log_display=comp_log.format_display(),
        simulation_display=display,
    )


# ======================== 配置管理函数 ========================

def do_save_config(name, base_url, api_key, model, temperature):
    """保存配置，返回 (msg, config_names_list)"""
    if not name or not name.strip():
        return "请输入配置名称", list_config_names()
    save_config(name.strip(), base_url, api_key, model, temperature)
    return f"配置 '{name.strip()}' 已保存", list_config_names()


def do_load_config(name):
    """加载配置，返回 (base_url, api_key, model, temperature, msg)"""
    if not name:
        return "", "", "", "", 0.3, "请选择一个配置"
    cfg = get_config(name)
    if cfg is None:
        return "", "", "", "", 0.3, f"配置 '{name}' 不存在"
    return cfg["base_url"], cfg["api_key"], cfg["model"], cfg["temperature"], f"已加载配置 '{name}'"


def do_delete_config(name):
    """删除配置，返回 (msg, config_names_list)"""
    if not name:
        return "请先选择要删除的配置", list_config_names()
    if delete_config(name):
        return f"配置 '{name}' 已删除", list_config_names()
    return f"配置 '{name}' 不存在", list_config_names()


def do_test_connection(base_url, api_key, model):
    """测试连接，返回 msg"""
    if not base_url or not model:
        return "请先填写API地址和模型名称"
    ok, msg = test_connection(base_url, api_key, model)
    return msg
