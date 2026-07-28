import json
import sys
import tempfile
import types
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

if "openai" not in sys.modules:
    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = object
    sys.modules["openai"] = fake_openai

from core import do_judge
from ir_model import (
    IR_VERSION, infer_object_type, load_ir, migrate_ir, preserve_world_evidence,
    save_ir, unit_for_property, to_execution_data, validate_ir,
)
from run_record import build_run_record, replay_ir
from state_machine import ComputationLog, PhysicsStateMachine


LEGACY = {
    "formula": "projectile_horizontal",
    "params": {"initial_velocity": 10, "height": 5, "gravity": 9.8},
    "param_sources": {
        "initial_velocity": {"source": "explicit", "note": "用户给出", "confidence": 1.0},
        "height": {"source": "estimated", "note": "桌面约高5米", "confidence": 0.6},
        "gravity": {"source": "program", "note": "默认常量", "confidence": 1.0},
    },
    "intent": "solve",
    "persistent": True,
    "object_name": "ball",
    "scene_objects": {"ball": {"position_y": 5}, "table": {"height": 5}},
    "relations": [{"type": "on", "subject": "ball", "object": "table"}],
    "analysis": "选择平抛公式。",
    "assumptions": ["忽略空气阻力"],
}


class MigrationTests(unittest.TestCase):
    def test_v0_migrates_to_v1_without_llm(self):
        ir = migrate_ir(LEGACY)
        self.assertEqual(IR_VERSION, ir["ir_version"])
        self.assertTrue(validate_ir(ir)["valid"])
        binding = ir["program"][0]["bindings"]["initial_velocity"]
        self.assertEqual("m/s", binding["unit"])
        self.assertEqual("velocity", binding["dimension"])
        self.assertEqual("explicit", binding["provenance"]["source"])
        self.assertEqual("user", binding["provenance"]["actor"])

    def test_null_confidence_uses_deterministic_source_default(self):
        legacy = deepcopy(LEGACY)
        legacy["params"]["height"] = None
        legacy["param_sources"]["height"] = {
            "source": "missing",
            "note": "用户没有给出高度",
            "confidence": None,
        }
        ir = migrate_ir(legacy)
        binding = ir["program"][0]["bindings"]["height"]
        self.assertEqual("missing", binding["provenance"]["source"])
        self.assertEqual(0.0, binding["provenance"]["confidence"])
        self.assertTrue(validate_ir(ir)["valid"])

    def test_facts_estimates_and_assumptions_are_separate(self):
        ir = migrate_ir(LEGACY)
        facts = ir["knowledge"]["facts"]
        estimates = ir["knowledge"]["estimates"]
        assumptions = ir["knowledge"]["assumptions"]
        fact_paths = {item["path"] for item in facts}
        estimate_paths = {item["path"] for item in estimates}
        self.assertIn("program[0].bindings.initial_velocity", fact_paths)
        self.assertNotIn("world.objects.ball.properties.position_y", fact_paths)
        self.assertIn("world.objects.ball.properties.position_y", estimate_paths)
        self.assertEqual(2, len(estimates))
        self.assertEqual("忽略空气阻力", assumptions[0]["statement"])

    def test_null_scene_attribute_is_not_a_world_property_or_fact(self):
        legacy = deepcopy(LEGACY)
        legacy["scene_objects"]["ball"]["mass"] = None
        ir = migrate_ir(legacy)
        properties = ir["world"]["objects"]["ball"]["properties"]
        fact_paths = {
            item["path"] for item in ir["knowledge"]["facts"]
            if isinstance(item, dict)
        }
        self.assertNotIn("mass", properties)
        self.assertNotIn("world.objects.ball.properties.mass", fact_paths)

    def test_null_optional_simulation_value_is_omitted(self):
        legacy = deepcopy(LEGACY)
        legacy["intent"] = "simulate"
        legacy["persistent"] = False
        legacy["simulation"] = {
            "dt": 0.01, "duration": None, "formula_index": 0,
            "auto_run": False,
        }
        ir = migrate_ir(legacy)
        execution = to_execution_data(ir)
        self.assertNotIn("duration", ir["simulation"])
        self.assertNotIn("duration", execution["simulation"])

    def test_world_enum_and_structured_label_dimensions_are_valid(self):
        legacy = deepcopy(LEGACY)
        legacy["scene_objects"]["ball"]["direction"] = "right"
        legacy["scene_objects"]["ball"]["launch_description"] = {
            "axis": "horizontal", "sign": 1,
        }
        ir = migrate_ir(legacy)
        properties = ir["world"]["objects"]["ball"]["properties"]
        self.assertEqual("enum", properties["direction"]["dimension"])
        self.assertEqual("label", properties["launch_description"]["dimension"])
        self.assertEqual("", properties["direction"]["unit"])
        self.assertEqual("", properties["launch_description"]["unit"])
        self.assertTrue(validate_ir(ir)["valid"])

    def test_world_label_evidence_survives_numeric_execution_round_trip(self):
        legacy = deepcopy(LEGACY)
        legacy["scene_objects"]["ball"]["direction"] = "right"
        source_ir = migrate_ir(legacy)
        runtime_ir = migrate_ir(to_execution_data(source_ir))
        self.assertNotIn(
            "direction",
            runtime_ir["world"]["objects"]["ball"]["properties"],
        )
        restored = preserve_world_evidence(runtime_ir, source_ir)
        direction = restored["world"]["objects"]["ball"]["properties"]["direction"]
        self.assertEqual("right", direction["value"])
        self.assertEqual("enum", direction["dimension"])
        fact_paths = {
            item["path"] for item in restored["knowledge"]["facts"]
            if isinstance(item, dict)
        }
        self.assertNotIn("world.objects.ball.properties.direction", fact_paths)
        self.assertTrue(validate_ir(restored)["valid"])

    def test_projectile_scene_provenance_is_not_blanket_user_explicit(self):
        legacy = {
            "formula": "projectile_horizontal",
            "params": {"initial_velocity": 10, "height": 5, "gravity": 9.8},
            "param_sources": {
                "initial_velocity": {
                    "source": "explicit", "note": "用户给出10 m/s",
                    "confidence": 1.0,
                },
                "height": {
                    "source": "explicit", "note": "用户给出5 m",
                    "confidence": 1.0,
                },
                "gravity": {
                    "source": "explicit", "note": "用户给出9.8 m/s²",
                    "confidence": 1.0,
                },
            },
            "object_name": "ball",
            "scene_objects": {
                "ball": {
                    "position_x": 0, "position_y": 5, "vx": 10, "vy": 0,
                },
                "ground": {"position_y": 0},
            },
            "scene_object_sources": {
                "ball": {
                    "position_x": {"source": "estimated", "confidence": 0.4},
                    "vy": {"source": "estimated", "confidence": 0.4},
                },
                "ground": {
                    "position_y": {"source": "estimated", "confidence": 0.4},
                },
            },
        }
        migrated = migrate_ir(legacy)
        properties = migrated["world"]["objects"]
        self.assertEqual(
            "explicit",
            properties["ball"]["properties"]["position_y"]["provenance"]["source"],
        )
        self.assertEqual(
            "explicit",
            properties["ball"]["properties"]["vx"]["provenance"]["source"],
        )
        self.assertEqual(
            "program",
            properties["ball"]["properties"]["position_x"]["provenance"]["source"],
        )
        self.assertEqual(
            "program",
            properties["ball"]["properties"]["vy"]["provenance"]["source"],
        )
        self.assertEqual(
            "program",
            properties["ground"]["properties"]["position_y"]["provenance"]["source"],
        )
        execution = to_execution_data(migrated)
        self.assertEqual(
            "program",
            execution["scene_object_sources"]["ball"]["position_x"]["source"],
        )
        self.assertEqual(
            "program",
            execution["scene_object_sources"]["ground"]["position_y"]["source"],
        )

    def test_numeric_scene_vectors_expand_to_unit_bearing_scalar_properties(self):
        legacy = deepcopy(LEGACY)
        legacy["scene_objects"]["ball"] = {
            "position": {"x": 0, "y": 5},
            "velocity": {"vx": 10, "vy": 0},
        }
        ir = migrate_ir(legacy)
        properties = ir["world"]["objects"]["ball"]["properties"]
        self.assertNotIn("position", properties)
        self.assertNotIn("velocity", properties)
        self.assertEqual(("m", "length"), (
            properties["position_y"]["unit"],
            properties["position_y"]["dimension"],
        ))
        self.assertEqual(("m/s", "velocity"), (
            properties["vx"]["unit"],
            properties["vx"]["dimension"],
        ))
        self.assertEqual("program", properties["position_x"]["provenance"]["source"])
        execution = to_execution_data(ir)
        self.assertEqual(5, execution["scene_objects"]["ball"]["position_y"])
        self.assertEqual(10, execution["scene_objects"]["ball"]["vx"])
        self.assertTrue(validate_ir(ir)["valid"])

    def test_object_types_and_relations_are_explicit(self):
        ir = migrate_ir(LEGACY)
        self.assertEqual("rigid_body", ir["world"]["objects"]["ball"]["type"])
        self.assertEqual("surface", ir["world"]["objects"]["table"]["type"])
        self.assertEqual("on", ir["world"]["relations"][0]["type"])
        self.assertEqual("spring", infer_object_type("spring_1"))
        self.assertEqual("度", unit_for_property("angle"))
        self.assertEqual("N", unit_for_property("applied_force"))

    def test_execution_adapter_preserves_current_engine_contract(self):
        ir = migrate_ir(LEGACY)
        execution = to_execution_data(ir)
        self.assertEqual("projectile_horizontal", execution["formula"])
        self.assertEqual(10, execution["params"]["initial_velocity"])
        replay = replay_ir(ir)
        self.assertTrue(replay["success"], replay["errors"])
        self.assertEqual(10.1, replay["execution"][0]["output"]["result"]["range"])


class CoreIntegrationTests(unittest.TestCase):
    def test_core_migrates_validates_and_retains_runtime_ir(self):
        machine = PhysicsStateMachine()
        log = ComputationLog()
        with patch("core.route", return_value=(True, {"mode": "compute", "reason": "test"})), \
             patch("core.translate", return_value=(True, deepcopy(LEGACY))), \
             patch("core.render", return_value=(True, "渲染完成")):
            result = do_judge(
                LEGACY["analysis"], "", "", "https://example.invalid/v1", "test-key",
                "test-model", 0.0, machine, log,
            )
        self.assertIn("【IR验证】✅ yuanli.ir/v1", result["translation"])
        saved = json.loads(result["prev_data"])
        self.assertEqual(IR_VERSION, saved["_canonical_ir"]["ir_version"])
        self.assertEqual(0, machine.get("ball", "position_y"))


class ValidationTests(unittest.TestCase):
    def test_dimension_tampering_is_rejected(self):
        ir = migrate_ir(LEGACY)
        binding = ir["program"][0]["bindings"]["initial_velocity"]
        binding["unit"] = "kg"
        binding["dimension"] = "mass"
        result = validate_ir(ir)
        codes = {item["code"] for item in result["issues"]}
        self.assertFalse(result["valid"])
        self.assertIn("unit_mismatch", codes)
        self.assertIn("dimension_mismatch", codes)

    def test_nonnumeric_world_property_cannot_claim_a_physical_unit(self):
        legacy = deepcopy(LEGACY)
        legacy["scene_objects"]["ball"]["direction"] = "right"
        ir = migrate_ir(legacy)
        binding = ir["world"]["objects"]["ball"]["properties"]["direction"]
        binding["unit"] = "m"
        binding["dimension"] = "length"
        result = validate_ir(ir)
        codes = {item["code"] for item in result["issues"]}
        self.assertFalse(result["valid"])
        self.assertIn("unit_mismatch", codes)

    def test_invalid_relation_endpoint_is_rejected(self):
        ir = migrate_ir(LEGACY)
        ir["world"]["relations"][0]["object"] = "missing_table"
        result = validate_ir(ir)
        self.assertFalse(result["valid"])
        self.assertIn("relation_endpoint", {item["code"] for item in result["issues"]})

    def test_hypothetical_cannot_be_persistent(self):
        ir = migrate_ir({**LEGACY, "intent": "hypothetical", "persistent": True})
        result = validate_ir(ir)
        self.assertFalse(result["valid"])
        self.assertIn("persistence", {item["code"] for item in result["issues"]})

    def test_string_persistent_is_not_silently_coerced(self):
        ir = migrate_ir({**LEGACY, "persistent": "false"})
        result = validate_ir(ir)
        self.assertFalse(result["valid"])
        self.assertIn("persistent_type", {item["code"] for item in result["issues"]})

    def test_unknown_future_version_fails_explicitly(self):
        with self.assertRaisesRegex(ValueError, "不支持的 IR 版本"):
            migrate_ir({"ir_version": "yuanli.ir/v99"})


class PersistenceTests(unittest.TestCase):
    def test_run_record_embeds_external_initial_state(self):
        legacy = {
            "formula": "uniform_acceleration",
            "params": {"initial_velocity": 2, "acceleration": 3, "time": 4},
            "intent": "hypothetical", "persistent": False, "object_name": "car",
        }
        replay = replay_ir(legacy, initial_state={"car": {"velocity": 2, "position": 0}})
        record = build_run_record(question="假设测试", ir=legacy, replay=replay)
        properties = record["ir"]["world"]["objects"]["car"]["properties"]
        self.assertEqual(2, properties["velocity"]["value"])
        replay_without_external_state = replay_ir(record["ir"])
        self.assertEqual({"car": {"velocity": 2, "position": 0}}, replay_without_external_state["state_before"])
        self.assertEqual(replay_without_external_state["state_before"], replay_without_external_state["state_after"])

    def test_save_load_and_hash_verification(self):
        ir = migrate_ir(LEGACY)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "scene.yuanli.json"
            save_ir(ir, path)
            self.assertEqual(ir, load_ir(path))

            document = json.loads(path.read_text(encoding="utf-8"))
            document["ir"]["program"][0]["bindings"]["height"]["value"] = 99
            path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "哈希不一致"):
                load_ir(path)


if __name__ == "__main__":
    unittest.main()
