import json
import sys
import types
import unittest
from copy import deepcopy
from unittest.mock import patch

if "openai" not in sys.modules:
    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = object
    sys.modules["openai"] = fake_openai

from candidate_engine import (
    FORMULA_PRECONDITIONS, evaluate_candidates, expand_candidates, format_adjudication,
)
from core import (
    _normalize_translation_evidence,
    do_judge,
    do_patch_and_continue,
)
from llm_client import TRANSLATION_SYSTEM_PROMPT
from llm_client import format_missing_prompt
from run_record import replay_ir
from state_machine import ComputationLog, PhysicsStateMachine


def candidate(formula, params, candidate_id="c1", label=None, **extra):
    sources = {
        key: {"source": "explicit", "note": "test", "confidence": 1.0}
        for key, value in params.items() if value is not None
    }
    data = {
        "candidate_id": candidate_id,
        "label": label or formula,
        "formula": formula,
        "params": params,
        "param_sources": sources,
        "object_name": "ball",
    }
    data.update(extra)
    return data


def bundle(*items, scene=None, object_types=None):
    return {
        "ir_version": "yuanli.ir/v0",
        "candidates": list(items),
        "intent": "solve", "persistent": True,
        "scene_objects": scene or {"ball": {}},
        "object_types": object_types or {"ball": "rigid_body"},
        "relations": [], "assumptions": [], "analysis": "存在语义歧义",
    }


class CandidateProtocolTests(unittest.TestCase):
    def test_single_legacy_output_is_one_candidate(self):
        raw = candidate("free_fall", {"height": 10, "gravity": 9.8})
        raw.update({"intent": "solve", "persistent": True, "scene_objects": {"ball": {}}})
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected", result["status"])
        self.assertEqual("c1", result["selected_id"])

    def test_shared_fields_are_inherited_by_each_candidate(self):
        raw = bundle(candidate("free_fall", {"height": 10}, "c1"))
        expanded = expand_candidates(raw)
        self.assertEqual("solve", expanded[0]["intent"])
        self.assertEqual({"ball": "rigid_body"}, expanded[0]["object_types"])

    def test_empty_candidate_object_types_do_not_erase_shared_declaration(self):
        raw = bundle(
            candidate(
                "ohm_law",
                {"voltage": 12, "resistance": 4},
                "c1",
                object_name="circuit",
                object_types={},
            ),
            object_types={"circuit": "circuit"},
        )
        expanded = expand_candidates(raw)
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual({"circuit": "circuit"}, expanded[0]["object_types"])
        self.assertNotIn("未声明具体类型", " ".join(result["evaluations"][0]["warnings"]))

    def test_generic_warning_is_deduplicated_for_formula_chain(self):
        raw = {
            "formulas": [
                {"formula": "ohm_law", "object_name": "thing",
                 "params": {"voltage": 12, "resistance": 4}},
                {"formula": "electric_power", "object_name": "thing",
                 "params": {"voltage": 12, "current": 3}},
            ],
            "object_types": {},
        }
        result = evaluate_candidates(raw, PhysicsStateMachine())
        warnings = result["evaluations"][0]["warnings"]
        self.assertEqual(1, sum("未声明具体类型" in item for item in warnings))

    def test_known_object_name_uses_same_type_inference_as_canonical_ir(self):
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5},
            object_name="ball",
            scene_objects={"ball": {"height": 5}},
            object_types={},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertNotIn(
            "未声明具体类型",
            " ".join(result["evaluations"][0]["warnings"]),
        )

    def test_explicit_projectile_direction_label_does_not_invalidate_ir(self):
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            object_name="ball",
            scene_objects={"ball": {"height": 5, "direction": "right"}},
            object_types={"ball": "rigid_body"},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected", result["status"])
        self.assertTrue(result["evaluations"][0]["stages"][0]["passed"])

    def test_projectile_numeric_scene_vectors_are_valid_candidates(self):
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            object_name="ball",
            scene_objects={
                "ball": {
                    "position": {"x": 0, "y": 5},
                    "velocity": {"vx": 10, "vy": 0},
                },
                "ground": {"height": 0},
            },
            object_types={"ball": "rigid_body", "ground": "surface"},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected", result["status"])
        properties = result["evaluations"][0]["canonical_ir"]["world"]["objects"]["ball"]["properties"]
        self.assertIn("position_y", properties)
        self.assertIn("vx", properties)
        self.assertNotIn("position", properties)

    def test_pendulum_name_infers_system_without_generic_warning(self):
        raw = candidate(
            "simple_pendulum",
            {"length": 1, "gravity": 9.8, "amplitude_angle": 10},
            object_name="pendulum",
            scene_objects={"pendulum": {"length": 1}},
            object_types={},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected", result["status"])
        self.assertFalse(result["evaluations"][0]["warnings"])

    def test_missing_prompt_deduplicates_parameter_and_uses_relevant_example(self):
        text = format_missing_prompt({
            "params": {"height": None},
            "param_sources": {
                "height": {"source": "missing", "note": "楼顶高度未知"},
            },
            "missing_params": [{
                "name": "height",
                "description": "下落高度（米）",
                "suggested_values": "例如30",
            }],
        })
        self.assertEqual(1, text.count("• height"))
        self.assertIn("height: <请提供的值>", text)
        self.assertNotIn("applied_force", text)

    def test_prompt_defines_candidate_boundary(self):
        self.assertIn("candidates 数组", TRANSLATION_SYSTEM_PROMPT)
        self.assertIn("不得在候选间裁决胜负", TRANSLATION_SYSTEM_PROMPT)

    def test_preconditions_are_machine_readable(self):
        rule = FORMULA_PRECONDITIONS["free_fall"][0]
        self.assertEqual("zero_initial_velocity", rule["id"])
        self.assertEqual("no_nonzero_velocity", rule["predicate"])


class AdjudicationTests(unittest.TestCase):
    def test_precondition_eliminates_free_fall_with_initial_velocity(self):
        raw = bundle(
            candidate("free_fall", {"height": 5}, "c1", "自由落体"),
            candidate("projectile_horizontal", {"initial_velocity": 10, "height": 5}, "c2", "水平抛出"),
            scene={"ball": {"velocity": 10, "height": 5}},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected", result["status"])
        self.assertEqual("c2", result["selected_id"])
        rejected = result["evaluations"][0]
        self.assertIn("无初速度", " ".join(rejected["issues"]))

    def test_different_valid_predictions_require_user(self):
        raw = bundle(
            candidate("kinetic_energy", {"mass": 2, "velocity": 3}, "c1"),
            candidate("potential_energy", {"mass": 2, "height": 3}, "c2"),
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("needs_user", result["status"])
        self.assertIsNone(result["selected"])

    def test_equivalent_candidates_are_selected_deterministically(self):
        raw = bundle(
            candidate("free_fall", {"height": 10}, "c2"),
            candidate("free_fall", {"height": 10}, "c1"),
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("selected_equivalent", result["status"])
        self.assertEqual("c1", result["selected_id"])

    def test_missing_inputs_are_rejected_by_sandbox(self):
        result = evaluate_candidates(bundle(candidate("free_fall", {}, "c1")), PhysicsStateMachine())
        self.assertEqual("rejected", result["status"])
        self.assertIn("缺少必要参数", " ".join(result["evaluations"][0]["issues"]))

    def test_explicit_object_mismatch_is_rejected(self):
        raw = bundle(
            candidate("ohm_law", {"voltage": 12, "resistance": 4}, "c1"),
            object_types={"ball": "rigid_body"},
        )
        result = evaluate_candidates(raw, PhysicsStateMachine())
        self.assertEqual("rejected", result["status"])
        self.assertIn("不兼容", " ".join(result["evaluations"][0]["issues"]))

    def test_sandbox_never_changes_real_state(self):
        machine = PhysicsStateMachine()
        machine.set_object_attr("ball", "velocity", 7, "test")
        before = machine.snapshot()
        evaluate_candidates(
            bundle(candidate("free_fall", {"height": 10}), scene={"ball": {"height": 10}}),
            machine,
        )
        self.assertEqual(before, machine.snapshot())

    def test_precondition_reads_committed_state(self):
        machine = PhysicsStateMachine()
        machine.set_object_attr("ball", "velocity", 7, "test")
        result = evaluate_candidates(
            bundle(candidate("free_fall", {"height": 10}), scene={"ball": {"height": 10}}),
            machine,
        )
        self.assertEqual("rejected", result["status"])
        self.assertIn("无初速度", " ".join(result["evaluations"][0]["issues"]))

    def test_exclusion_log_is_stage_based(self):
        result = evaluate_candidates(bundle(candidate("free_fall", {}, "c1")), PhysicsStateMachine())
        text = format_adjudication(result)
        self.assertIn("[ir]", text)
        self.assertIn("[inputs]", text)
        self.assertIn("[sandbox]", text)
        self.assertIn("没有合法候选", text)


class CoreCandidateIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.raw = bundle(
            candidate("kinetic_energy", {"mass": 2, "velocity": 3}, "c1", "按动能理解"),
            candidate("potential_energy", {"mass": 2, "height": 3}, "c2", "按势能理解"),
        )

    def test_ambiguity_stops_without_state_change(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        before = machine.snapshot()
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, deepcopy(self.raw))):
            result = do_judge("这个能量是多少", "", "", "https://example.invalid/v1", "key", "model", 0, machine, log)
        self.assertIn("多个均能通过程序检查", result["final"])
        self.assertEqual(before, machine.snapshot())
        self.assertIn("_candidate_bundle", json.loads(result["prev_data"]))

    def test_user_choice_executes_without_retranslation(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        previous = json.dumps({"_candidate_bundle": self.raw}, ensure_ascii=False)
        with patch("core.render", return_value=(True, "完成")), \
             patch("core.translate") as translate_mock:
            result = do_patch_and_continue(
                "这个能量是多少", "候选2", previous, machine, log,
                "", "https://example.invalid/v1", "key", "model", 0,
            )
        translate_mock.assert_not_called()
        self.assertIn("用户确认 c2", result["translation"])
        self.assertEqual("完成", result["final"])

    def test_user_cannot_select_program_rejected_candidate(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = bundle(
            candidate("free_fall", {"height": 5}, "c1"),
            candidate("projectile_horizontal", {"initial_velocity": 10, "height": 5}, "c2"),
            scene={"ball": {"velocity": 10, "height": 5}},
        )
        previous = json.dumps({"_candidate_bundle": raw}, ensure_ascii=False)
        before = machine.snapshot()
        result = do_patch_and_continue(
            "球怎么运动", "候选1", previous, machine, log,
            "", "https://example.invalid/v1", "key", "model", 0,
        )
        self.assertIn("拒绝执行", result["final"])
        self.assertEqual(before, machine.snapshot())

    def test_single_candidate_missing_input_keeps_patch_flow(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate("free_fall", {"height": None}, "c1")
        raw.update({
            "intent": "solve", "persistent": True,
            "scene_objects": {"ball": {}},
            "missing_params": [{"name": "height", "description": "高度", "suggested_values": "米"}],
        })
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)):
            result = do_judge("下落多久", "", "", "https://example.invalid/v1", "key", "model", 0, machine, log)
        saved = json.loads(result["prev_data"])
        self.assertNotIn("_candidate_bundle", saved)
        self.assertIn("height", result["final"])

    def test_unspecified_projectile_direction_is_blocked_by_program(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            object_types={"ball": "rigid_body"},
        )
        before = machine.snapshot()
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)):
            result = do_judge(
                "\u4e00\u4e2a\u5c0f\u7403\u4ece5m\u9ad8\u5904\u4ee510m/s\u629b\u51fa\uff0c"
                "\u6c42\u843d\u5730\u65f6\u95f4\u548c\u6c34\u5e73\u8ddd\u79bb\u3002",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("\u629b\u51fa\u65b9\u5411", result["final"])
        self.assertEqual(before, machine.snapshot())
        self.assertEqual(
            "projectile_direction",
            json.loads(result["prev_data"])["_semantic_ambiguity"],
        )

    def test_explicit_projectile_direction_label_computes_end_to_end(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            object_types={"ball": "rigid_body"},
            scene_objects={"ball": {"height": 5, "direction": "right"}},
        )
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)), \
             patch("core.render", return_value=(True, "\u8ba1\u7b97\u5b8c\u6210")):
            result = do_judge(
                "\u4e00\u4e2a\u540d\u4e3a ball \u7684\u5c0f\u7403\u4ece 5 m "
                "\u9ad8\u5904\u4ee5 10 m/s \u6c34\u5e73\u5411\u53f3\u629b\u51fa\uff0c"
                "\u5ffd\u7565\u7a7a\u6c14\u963b\u529b\uff0c\u91cd\u529b\u52a0\u901f\u5ea6"
                "\u4e3a 9.8 m/s\u00b2\u3002",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("\u8ba1\u7b97\u5b8c\u6210", result["final"])
        saved = json.loads(result["prev_data"])
        self.assertEqual(
            "right",
            saved["_canonical_ir"]["world"]["objects"]["ball"]
            ["properties"]["direction"]["value"],
        )
        self.assertEqual("enum", saved["_canonical_ir"]["world"]["objects"]["ball"]
                         ["properties"]["direction"]["dimension"])

    def test_dense_b2_analysis_computes_without_cross_parameter_binding(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            object_name="ball",
            object_types={"ball": "rigid_body", "ground": "surface"},
            scene_objects={
                "ball": {
                    "mass": None, "position_x": 0, "position_y": 5,
                    "vx": 10, "vy": 0,
                },
                "ground": {"position_y": 0},
            },
        )
        raw["param_sources"] = {
            "initial_velocity": {
                "source": "explicit",
                "note": "用户明确给出：10 m/s 水平向右抛出",
                "confidence": 1.0,
            },
            "height": {
                "source": "explicit",
                "note": "用户明确给出：从 5 m 高处",
                "confidence": 1.0,
            },
            "gravity": {
                "source": "explicit",
                "note": "用户明确给出：重力加速度为 9.8 m/s²",
                "confidence": 1.0,
            },
        }
        raw["analysis"] = (
            "该公式已知水平初速度、抛出高度和重力加速度，可以同时计算出"
            "落地时间、水平距离和落地速度。用户提供了所有必需的参数："
            "initial_velocity=10 m/s, height=5 m, gravity=9.8 m/s²。"
        )
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)), \
             patch("core.render", return_value=(True, "计算完成")):
            result = do_judge(
                "一个名为 ball 的小球从 5 m 高处以 10 m/s 水平向右抛出，"
                "忽略空气阻力，重力加速度为 9.8 m/s²。"
                "求落地时间、水平距离和落地前速度。",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertNotIn("翻译层验证未通过", result["final"])
        self.assertIn("计算完成", result["final"])
        self.assertIn("1.0102 s", result["calculation"])
        self.assertIn("10.10 m", result["calculation"])
        self.assertIn("14.07 m/s", result["calculation"])
        saved = json.loads(result["prev_data"])
        properties = saved["_canonical_ir"]["world"]["objects"]
        self.assertEqual(
            "explicit",
            properties["ball"]["properties"]["position_y"]["provenance"]["source"],
        )
        self.assertEqual(
            "program",
            properties["ground"]["properties"]["position_y"]["provenance"]["source"],
        )

    def test_converted_height_is_not_rebound_to_gravity_during_execution(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "free_fall",
            {"height": 5, "gravity": 9.8},
            object_name="ball",
            object_types={"ball": "rigid_body"},
            scene_objects={"ball": {"height": 5}},
        )
        raw["param_sources"]["height"] = {
            "source": "converted",
            "note": "用户给出500 cm，换算为5 m",
            "confidence": 1.0,
        }
        raw["analysis"] = (
            "球从500 cm高处由静止释放，重力加速度为9.8 m/s²；"
            "先将500 cm换算为5 m。"
        )
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)), \
             patch("core.render", return_value=(True, "计算完成")):
            result = do_judge(
                "一个球从500 cm高处由静止释放，忽略空气阻力，"
                "重力加速度为9.8 m/s²。求落地时间和落地前速度。",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("计算完成", result["final"])
        self.assertNotIn("翻译层验证未通过", result["final"])
        self.assertIn("LLM 翻译 JSON（程序规范化前）", result["translation"])
        self.assertIn("执行适配 JSON（含正式 IR）", result["translation"])
        saved = json.loads(result["prev_data"])
        self.assertEqual(5, saved["params"]["height"])
        self.assertEqual(5, saved["_raw_translation"]["params"]["height"])

    def test_large_angle_pendulum_rejection_reports_domain_reason(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "simple_pendulum",
            {"length": 1, "gravity": 9.8, "amplitude_angle": 40},
            object_name="pendulum",
            object_types={"pendulum": "system"},
            scene_objects={"pendulum": {"length": 1}},
        )
        raw["analysis"] = "摆长1 m，最大摆角40°，要求用小角度单摆公式计算周期。"
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)):
            result = do_judge(
                "摆长1 m、最大摆角40°，用小角度近似公式求周期。",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("小角度近似", result["final"])
        self.assertIn("40", result["final"])
        self.assertIn("状态未改变", result["final"])
        self.assertIn("非线性单摆模型", result["final"])
        self.assertNotIn("请补充条件或修正场景", result["final"])
        self.assertIn("LLM 翻译 JSON（程序规范化前）", result["translation"])
        self.assertIn('"amplitude_angle": 40', result["translation"])

    def test_semantic_supplement_retranslates_and_computes_in_one_action(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        previous = json.dumps({
            "_semantic_ambiguity": "projectile_direction",
            "_translated_data": {},
        })
        raw = candidate(
            "projectile_horizontal",
            {"initial_velocity": 10, "height": 5, "gravity": 9.81},
            object_types={"ball": "rigid_body"},
        )
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)) as translate_mock, \
             patch("core.render", return_value=(True, "\u8ba1\u7b97\u5b8c\u6210")):
            result = do_patch_and_continue(
                "\u5c0f\u7403\u4ece5m\u9ad8\u5904\u4ee510m/s\u629b\u51fa",
                "\u6c34\u5e73\u5411\u53f3\u629b\u51fa\uff0cgravity: 9.8",
                previous, machine, log, "", "https://example.invalid/v1",
                "key", "model", 0,
            )
        translate_mock.assert_called_once()
        self.assertIn("\u8ba1\u7b97\u5b8c\u6210", result["final"])
        self.assertIn("【语义补充重判】", result["translation"])
        self.assertNotIn("gravity: 9.8 → 9.8", result["translation"])
        saved = json.loads(result["prev_data"])
        self.assertEqual(9.8, saved["params"]["gravity"])
        self.assertEqual("user_corrected", saved["param_sources"]["gravity"]["source"])

    def test_default_gravity_is_normalized_to_program_before_missing_prompt(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "free_fall",
            {"height": None, "gravity": 9.8},
            object_name="ball",
            scene_objects={"ball": {}, "building": {"height": None}},
        )
        raw["param_sources"] = {
            "height": {
                "source": "missing", "note": "未给出楼高", "confidence": 1.0,
            },
            "gravity": {
                "source": "estimated",
                "note": "使用默认重力加速度9.8 m/s²",
                "confidence": 0.8,
            },
        }
        raw["missing_params"] = [{
            "name": "height", "description": "楼高", "suggested_values": "",
        }]
        raw["analysis"] = "楼高缺失，重力加速度使用默认值9.8 m/s²。"
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)):
            result = do_judge(
                "一个球从楼顶自由落下，多久落地？",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("将默认参数 gravity 从 estimated 纠正为 program",
                      result["translation"])
        saved = json.loads(result["prev_data"])
        self.assertEqual("program", saved["param_sources"]["gravity"]["source"])

    def test_null_confidence_missing_height_keeps_structured_prompt(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        raw = candidate(
            "free_fall",
            {"height": None, "gravity": 9.8},
            object_name="ball",
            scene_objects={"ball": {}, "building": {}},
        )
        raw["param_sources"] = {
            "height": {
                "source": "missing",
                "note": "用户只说了楼顶，没有给出具体高度。",
                "confidence": None,
            },
            "gravity": {
                "source": "estimated",
                "note": "用户未指定重力环境，默认使用9.8 m/s²。",
                "confidence": 0.9,
            },
        }
        raw["missing_params"] = [{
            "name": "height",
            "description": "下落高度（米）",
            "suggested_values": "例如 3、30 或 100",
        }]
        before = machine.snapshot()
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, raw)):
            result = do_judge(
                "一个球从楼顶自由落下，多久落地？",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("height", result["final"])
        self.assertIn("下落高度", result["final"])
        self.assertNotIn("NoneType", result["translation"])
        self.assertNotIn("NoneType", result["final"])
        self.assertEqual(before, machine.snapshot())
        saved = json.loads(result["prev_data"])
        self.assertEqual("missing", saved["param_sources"]["height"]["source"])
        self.assertIsNone(saved["param_sources"]["height"]["confidence"])

    def test_estimated_non_registry_default_is_not_promoted_to_program(self):
        raw = candidate(
            "free_fall",
            {"height": 30, "gravity": 9.8},
        )
        raw["param_sources"]["height"] = {
            "source": "estimated",
            "note": "模型默认假设楼高为30米",
            "confidence": 0.4,
        }
        notes = _normalize_translation_evidence(raw, "从楼顶落下", "")
        self.assertEqual(
            "estimated", raw["param_sources"]["height"]["source"],
        )
        self.assertFalse(any("height" in note for note in notes))

    def test_spring_projectile_energy_chain_rebinds_and_computes(self):
        machine, log = PhysicsStateMachine(), ComputationLog()
        explicit = lambda note: {
            "source": "explicit", "note": note, "confidence": 1.0,
        }
        from_state = lambda note: {
            "source": "state_machine", "note": note, "confidence": 1.0,
        }
        raw = {
            "formulas": [
                {
                    "formula": "spring_launch",
                    "params": {
                        "spring_constant": 200, "compression": 0.5,
                        "mass": 0.5, "gravity": 9.8,
                    },
                    "param_sources": {
                        "spring_constant": explicit("用户给出200 N/m"),
                        "compression": explicit("用户给出0.5 m"),
                        "mass": explicit("用户给出0.5 kg"),
                        "gravity": explicit("用户给出9.8 m/s²"),
                    },
                    "object_name": "spring",
                },
                {
                    "formula": "projectile_horizontal",
                    "params": {
                        "initial_velocity": None, "height": 5, "gravity": 9.8,
                    },
                    "param_sources": {
                        "initial_velocity": from_state("来自弹簧发射速度"),
                        "height": explicit("用户给出5 m"),
                        "gravity": explicit("用户给出9.8 m/s²"),
                    },
                    "object_name": "ball",
                },
                {
                    "formula": "kinetic_energy",
                    "params": {"mass": 0.5, "velocity": None},
                    "param_sources": {
                        "mass": explicit("用户给出0.5 kg"),
                        "velocity": from_state("来自落地合速度"),
                    },
                    "object_name": "ball",
                },
            ],
            "missing_params": [],
            "intent": "solve",
            "persistent": True,
            "scene_objects": {
                "ball": {"mass": 0.5},
                "spring": {"spring_constant": 200, "compression": 0.5},
                "platform": {"height": 5},
                "ground": {},
            },
            "scene_object_sources": {
                "ball": {"mass": explicit("用户给出0.5 kg")},
                "spring": {
                    "spring_constant": explicit("用户给出200 N/m"),
                    "compression": explicit("用户给出0.5 m"),
                },
                "platform": {"height": explicit("用户给出5 m")},
                "ground": {},
            },
            "analysis": "弹簧发射、平抛和落地动能依次链式执行。",
            "assumptions": ["忽略空气阻力"],
        }
        with patch("core.route", return_value=(
            True, {"mode": "compute", "reason": "test"},
        )), patch("core.translate", return_value=(True, raw)), \
             patch("core.render", return_value=(True, "计算完成")):
            result = do_judge(
                "一个质量为0.5 kg的小球，被劲度系数为200 N/m、压缩量为0.5 m"
                "的弹簧从5 m高的平台水平弹出。忽略空气阻力，取重力加速度"
                "9.8 m/s²。请依次计算弹性势能、发射速度、落地时间、水平距离、"
                "落地前速度和动能。",
                "", "", "https://example.invalid/v1", "key", "model", 0,
                machine, log,
            )
        self.assertIn("计算完成", result["final"])
        self.assertIn(
            "将 spring_launch 的状态输出对象从 spring 纠正为后续依赖对象 ball",
            result["translation"],
        )
        self.assertIn("公式 #3: kinetic_energy", result["calculation"])
        self.assertIn("KE = ½mv²", result["calculation"])
        self.assertIn("= 49.50 J", result["calculation"])
        saved = json.loads(result["prev_data"])
        self.assertEqual("ball", saved["formulas"][0]["object_name"])
        self.assertAlmostEqual(
            14.0712, saved["formulas"][2]["params"]["velocity"], places=3,
        )
        execution_evidence = result["translation"].split(
            "── 执行适配 JSON（含正式 IR） ──", 1,
        )[1]
        self.assertIn('"initial_velocity": 10.0', execution_evidence)
        self.assertIn('"velocity": 14.071602609511114', execution_evidence)
        self.assertNotIn('"initial_velocity": null', execution_evidence)
        self.assertNotIn('"velocity": null', execution_evidence)
        self.assertEqual(0, machine.get("ball", "position_y"))
        self.assertEqual(0, machine.get("spring", "compression"))
        self.assertTrue(any(
            "spring.compression: 0.50 → 0" in entry
            and "spring_launch" in entry
            for entry in machine.get_history()
        ))
        self.assertEqual(
            0.5,
            saved["_canonical_ir"]["world"]["objects"]["spring"]
            ["properties"]["compression"]["value"],
        )
        replay = replay_ir(saved["_canonical_ir"])
        self.assertTrue(replay["success"], replay["errors"])
        self.assertAlmostEqual(
            49.5025,
            replay["execution"][2]["output"]["result"]["kinetic_energy"],
            places=4,
        )


if __name__ == "__main__":
    unittest.main()
