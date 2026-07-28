"""结构化运行记录与完整 IR 的离线重放。

本模块故意不导入 core/llm_client：重放不调用 LLM，也不依赖 GUI。
给定完整、已消歧的 IR，它只执行参数解析、公式计算和声明式状态回写。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from formula_engine import FORMULAS, calculate
from ir_model import IR_VERSION, attach_initial_state, load_ir, migrate_ir, save_ir, to_execution_data, validate_ir
from law_registry import apply_state_outputs, execute_law, get_law
from param_resolver import resolve_params
from state_machine import PhysicsStateMachine

SCHEMA_VERSION = "yuanli.run-record/v1"
PROJECT_ROOT = Path(__file__).resolve().parent
CODE_FILES = (
    "formula_engine.py",
    "law_model.py",
    "law_executors.py",
    "law_registry.py",
    "law_test_generation.py",
    "param_resolver.py",
    "physics_reference.py",
    "state_machine.py",
    "evolution.py",
    "timeline.py",
    "diagnostics.py",
    "intuitive_reference.py",
    "ir_model.py",
    "schemas/translation_ir_v1.schema.json",
    "run_record.py",
    "requirements.lock",
)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_manifest() -> dict[str, str | None]:
    manifest = {}
    for relative in CODE_FILES:
        path = PROJECT_ROOT / relative
        manifest[relative] = _sha256_bytes(path.read_bytes()) if path.exists() else None
    return manifest


def _package_versions() -> dict[str, str | None]:
    versions = {}
    for name in ("PyQt5", "openai", "matplotlib", "numpy", "Pillow"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def environment_snapshot() -> dict[str, Any]:
    """返回不会包含 API 密钥或主机用户名的环境摘要。"""
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "packages": _package_versions(),
        "code_manifest": _file_manifest(),
    }


def _load_initial_state(machine: PhysicsStateMachine, initial_state: dict | None) -> None:
    if not initial_state:
        return
    ok, message = machine.import_state(json.dumps({"objects": initial_state}, ensure_ascii=False))
    if not ok:
        raise ValueError(f"初始状态无效: {message}")


def _formula_items(ir: dict) -> list[dict]:
    if ir.get("formulas"):
        return ir["formulas"]
    if ir.get("formula"):
        return [{
            "formula": ir["formula"],
            "params": ir.get("params", {}),
            "param_sources": ir.get("param_sources", {}),
            "object_name": ir.get("object_name", "default"),
        }]
    return []


def replay_ir(ir: dict, initial_state: dict | None = None) -> dict[str, Any]:
    """确定性重放一份完整 IR。

    重放器不负责调用 LLM、猜测缺失参数或替用户消歧。多公式 IR 必须包含
    每一步执行所需的完整参数。persistent=False 时仍计算，但不修改状态。
    """
    try:
        canonical_ir = migrate_ir(ir)
    except (TypeError, ValueError) as error:
        return {
            "ir_version": ir.get("ir_version", "unknown") if isinstance(ir, dict) else "unknown",
            "success": False, "intent": None, "persistent": False,
            "execution": [], "errors": [{"stage": "ir.migrate", "error": str(error)}],
            "state_before": {}, "state_after": {},
        }
    ir_validation = validate_ir(canonical_ir)
    if not ir_validation["valid"]:
        return {
            "ir_version": canonical_ir.get("ir_version"), "success": False,
            "intent": canonical_ir.get("intent"), "persistent": False,
            "execution": [], "errors": [{"stage": "ir.validate", **issue} for issue in ir_validation["issues"]],
            "state_before": {}, "state_after": {},
        }
    execution_ir = to_execution_data(canonical_ir)

    machine = PhysicsStateMachine()
    _load_initial_state(machine, initial_state)
    # 初始世界无论是否 hypothetical 都必须载入；persistent 只控制结果是否成为真实世界提交。
    scene_sources = execution_ir.get("scene_object_sources")
    # v0 records predate scene-level provenance.  Their historic replay
    # contract treated the whole serialized scene as supplied input, so retain
    # that deterministic behaviour only for this explicit legacy path.
    if (
        ir.get("ir_version") in (None, "yuanli.ir/v0")
        and "scene_object_sources" not in ir
    ):
        scene_sources = None
    machine.update_from_scene_objects(
        execution_ir.get("scene_objects", {}),
        persistent=True,
        scene_object_sources=scene_sources,
    )
    state_before = machine.get_all_objects()
    persistent = bool(execution_ir.get("persistent", True))
    execution = []
    errors = []

    items = _formula_items(execution_ir)
    if not items:
        errors.append({"stage": "ir", "error": "IR 中没有 formula/formulas"})

    for index, item in enumerate(items):
        formula_name = item.get("formula")
        object_name = item.get("object_name", execution_ir.get("object_name", "default"))
        if formula_name not in FORMULAS:
            errors.append({
                "stage": "formula_lookup",
                "index": index,
                "formula": formula_name,
                "error": "未知公式",
            })
            continue

        resolved, resolution_log = resolve_params(
            deepcopy(item.get("params", {})),
            item.get("param_sources", ir.get("param_sources", {})),
        )
        object_type = execution_ir.get("object_types", {}).get(object_name, "generic")
        law_execution = execute_law(formula_name, resolved, state=machine, object_id=object_name,
                                    object_type=object_type)
        result = law_execution.output or {
            "error": "; ".join(issue["message"] for issue in law_execution.issues)
        }
        step = {
            "index": index,
            "formula": formula_name,
            "object_name": object_name,
            "params": resolved,
            "resolution_log": resolution_log,
            "output": result,
            "law_reference": deepcopy(law_execution.evidence.get("law_reference", {})),
        }
        execution.append(step)

        if not law_execution.success:
            errors.append({
                "stage": "calculate",
                "index": index,
                "formula": formula_name,
                "error": "; ".join(issue["message"] for issue in law_execution.issues),
                "law_issues": deepcopy(law_execution.issues),
            })
            continue

        law = get_law(formula_name)
        if persistent and law is not None and law.migration_status == "native":
            apply_state_outputs(law, result.get("result", {}), machine, object_name)
        else:
            machine.update_from_result(
                formula_name, result.get("result", {}),
                state_outputs=FORMULAS[formula_name].get("state_outputs", []),
                obj_name=object_name, persistent=persistent,
            )

    return {
        "ir_version": canonical_ir.get("ir_version", IR_VERSION),
        "success": not errors and bool(execution),
        "intent": execution_ir.get("intent", "solve"),
        "persistent": persistent,
        "execution": execution,
        "errors": errors,
        "state_before": state_before,
        "state_after": machine.get_all_objects(),
    }


def build_run_record(
    *,
    question: str,
    ir: dict,
    replay: dict,
    case_id: str | None = None,
    metadata: dict | None = None,
) -> dict[str, Any]:
    canonical_ir = attach_initial_state(ir, replay.get("state_before"))
    validation = validate_ir(canonical_ir)
    if not validation["valid"]:
        raise ValueError("拒绝记录无效 IR")
    record = {
        "schema_version": SCHEMA_VERSION,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "case_id": case_id,
        "question": question,
        "ir": canonical_ir,
        "replay": deepcopy(replay),
        "environment": environment_snapshot(),
        "metadata": deepcopy(metadata or {}),
    }
    record["record_hash"] = _sha256_bytes(_canonical_json(record).encode("utf-8"))
    return record


def verify_record(record: dict) -> bool:
    candidate = deepcopy(record)
    expected = candidate.pop("record_hash", None)
    actual = _sha256_bytes(_canonical_json(candidate).encode("utf-8"))
    return bool(expected) and expected == actual


def append_record(record: dict, output_path: str | Path | None = None) -> Path:
    if not verify_record(record):
        raise ValueError("运行记录哈希无效，拒绝写入")
    if output_path is None:
        day = datetime.now(timezone.utc).date().isoformat()
        output_path = PROJECT_ROOT / "run_records" / f"{day}.jsonl"
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(_canonical_json(record) + "\n")
    return path


def _load_case(path: Path, case_id: str) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data.get("cases", data if isinstance(data, list) else [])
    for case in cases:
        if case.get("id") == case_id:
            return case
    raise KeyError(f"找不到测试案例: {case_id}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="原理机结构化 IR 离线重放")
    subparsers = parser.add_subparsers(dest="command", required=True)
    replay_parser = subparsers.add_parser("replay", help="重放 fixture 中的案例")
    replay_parser.add_argument("fixture", type=Path)
    replay_parser.add_argument("--case", required=True, dest="case_id")
    replay_parser.add_argument("--record", action="store_true")
    replay_parser.add_argument("--output", type=Path)
    replay_ir_parser = subparsers.add_parser("replay-ir", help="重放保存的 .yuanli.json IR 文档")
    replay_ir_parser.add_argument("document", type=Path)
    migrate_parser = subparsers.add_parser("migrate-ir", help="把旧 JSON 迁移并保存为 v1 IR 文档")
    migrate_parser.add_argument("input", type=Path)
    migrate_parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)

    if args.command == "replay":
        case = _load_case(args.fixture, args.case_id)
        replay = replay_ir(case["ir"], initial_state=case.get("initial_state"))
        payload = {"case_id": case["id"], "replay": replay}
        if args.record:
            record = build_run_record(
                question=case.get("question", ""),
                ir=case["ir"],
                replay=replay,
                case_id=case["id"],
                metadata={"fixture": str(args.fixture)},
            )
            payload["record_path"] = str(append_record(record, args.output))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if replay["success"] else 1
    if args.command == "replay-ir":
        ir = load_ir(args.document)
        replay = replay_ir(ir)
        print(json.dumps({"document": str(args.document), "replay": replay}, ensure_ascii=False, indent=2))
        return 0 if replay["success"] else 1
    if args.command == "migrate-ir":
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        saved = save_ir(migrate_ir(raw), args.output)
        print(json.dumps({"saved": str(saved), "ir_version": IR_VERSION}, ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
