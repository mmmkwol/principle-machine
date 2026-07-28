"""PAPER_DRAFT_V3 core experiment runner.

This runner deliberately excludes LLM and GUI code.  It measures four things
that belong to the deterministic simulation core:

1. error against analytic solutions;
2. fixed-step sensitivity;
3. record/replay verification;
4. repeated-run record hash identity in one declared environment.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import platform
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from simulation import (
    make_coupled_pair,
    make_force_balance,
    make_free_fall,
    make_projectile,
    make_shm,
    make_uniform_acceleration,
    replay_record,
)


@dataclass(frozen=True)
class ExperimentCase:
    case_id: str
    description: str
    baseline_dt: float
    builder: Callable[[float], object]
    evaluator: Callable[[object], dict]


def _event_pre_state(engine, object_id: str) -> dict:
    if not engine.event_log:
        return {}
    return engine.event_log[-1]["state_before_transition"]["objects"][object_id]


def _free_fall_metrics(engine) -> dict:
    height, gravity = 5.0, 9.8
    expected_t = math.sqrt(2.0 * height / gravity)
    expected_v = -gravity * expected_t
    pre = _event_pre_state(engine, "ball")
    return {
        "time_actual": engine.state.time,
        "time_expected": expected_t,
        "time_abs_error": abs(engine.state.time - expected_t),
        "primary_actual": pre.get("velocity_y"),
        "primary_expected": expected_v,
        "primary_abs_error": abs(pre.get("velocity_y", math.nan) - expected_v),
        "secondary_actual": pre.get("position_y"),
        "secondary_expected": 0.0,
        "secondary_abs_error": abs(pre.get("position_y", math.nan)),
        "energy_drift": None,
    }


def _projectile_metrics(engine) -> dict:
    y0, vx0, vy0, gravity = 5.0, 10.0, 0.0, 9.8
    expected_t = (vy0 + math.sqrt(vy0 * vy0 + 2.0 * gravity * y0)) / gravity
    expected_x = vx0 * expected_t
    expected_vy = vy0 - gravity * expected_t
    pre = _event_pre_state(engine, "ball")
    return {
        "time_actual": engine.state.time,
        "time_expected": expected_t,
        "time_abs_error": abs(engine.state.time - expected_t),
        "primary_actual": pre.get("position_x"),
        "primary_expected": expected_x,
        "primary_abs_error": abs(pre.get("position_x", math.nan) - expected_x),
        "secondary_actual": pre.get("vy"),
        "secondary_expected": expected_vy,
        "secondary_abs_error": abs(pre.get("vy", math.nan) - expected_vy),
        "energy_drift": None,
    }


def _uniform_acceleration_metrics(engine) -> dict:
    x0, v0, acceleration, duration = 1.0, 2.0, 3.0, 2.0
    expected_x = x0 + v0 * duration + 0.5 * acceleration * duration**2
    expected_v = v0 + acceleration * duration
    state = engine.state.objects["body"]
    return {
        "time_actual": engine.state.time,
        "time_expected": duration,
        "time_abs_error": abs(engine.state.time - duration),
        "primary_actual": state["position"],
        "primary_expected": expected_x,
        "primary_abs_error": abs(state["position"] - expected_x),
        "secondary_actual": state["velocity"],
        "secondary_expected": expected_v,
        "secondary_abs_error": abs(state["velocity"] - expected_v),
        "energy_drift": None,
    }


def _shm_metrics(engine) -> dict:
    x0, v0, omega, duration = 0.5, 0.0, 2.0, math.pi
    expected_x = x0 * math.cos(omega * duration) + (v0 / omega) * math.sin(omega * duration)
    expected_v = -x0 * omega * math.sin(omega * duration) + v0 * math.cos(omega * duration)
    state = engine.state.objects["oscillator"]
    initial_energy = 0.5 * v0**2 + 0.5 * omega**2 * x0**2
    final_energy = 0.5 * state["velocity"] ** 2 + 0.5 * omega**2 * state["displacement"] ** 2
    return {
        "time_actual": engine.state.time,
        "time_expected": duration,
        "time_abs_error": abs(engine.state.time - duration),
        "primary_actual": state["displacement"],
        "primary_expected": expected_x,
        "primary_abs_error": abs(state["displacement"] - expected_x),
        "secondary_actual": state["velocity"],
        "secondary_expected": expected_v,
        "secondary_abs_error": abs(state["velocity"] - expected_v),
        "energy_drift": final_energy - initial_energy,
    }


def _coupled_pair_metrics(engine) -> dict:
    duration = math.pi
    expected_a = math.cos(duration)
    expected_b = -math.sin(duration)
    state_a = engine.state.objects["a"]["value"]
    state_b = engine.state.objects["b"]["value"]
    return {
        "time_actual": engine.state.time,
        "time_expected": duration,
        "time_abs_error": abs(engine.state.time - duration),
        "primary_actual": state_a,
        "primary_expected": expected_a,
        "primary_abs_error": abs(state_a - expected_a),
        "secondary_actual": state_b,
        "secondary_expected": expected_b,
        "secondary_abs_error": abs(state_b - expected_b),
        "energy_drift": 0.5 * (state_a**2 + state_b**2) - 0.5,
    }


def _force_balance_metrics(engine) -> dict:
    duration = 2.0
    net_acceleration = 2.0
    expected_position = 0.5 * net_acceleration * duration**2
    expected_velocity = net_acceleration * duration
    state = engine.state.objects["body"]
    return {
        "time_actual": engine.state.time,
        "time_expected": duration,
        "time_abs_error": abs(engine.state.time - duration),
        "primary_actual": state["position"],
        "primary_expected": expected_position,
        "primary_abs_error": abs(state["position"] - expected_position),
        "secondary_actual": state["velocity"],
        "secondary_expected": expected_velocity,
        "secondary_abs_error": abs(state["velocity"] - expected_velocity),
        "energy_drift": None,
    }


CASES = [
    ExperimentCase(
        "A1_free_fall",
        "自由落体 h=5 m, g=9.8 m/s²",
        0.025,
        lambda dt: make_free_fall(5.0, gravity=9.8, dt=dt),
        _free_fall_metrics,
    ),
    ExperimentCase(
        "A2_projectile",
        "平抛 y0=5 m, vx0=10 m/s, vy0=0, g=9.8 m/s²",
        0.025,
        lambda dt: make_projectile(y0=5.0, vx0=10.0, vy0=0.0, gravity=9.8, dt=dt),
        _projectile_metrics,
    ),
    ExperimentCase(
        "A3_uniform_acceleration",
        "匀加速 x0=1 m, v0=2 m/s, a=3 m/s², T=2 s",
        0.025,
        lambda dt: make_uniform_acceleration(
            position=1.0, velocity=2.0, acceleration=3.0, duration=2.0, dt=dt
        ),
        _uniform_acceleration_metrics,
    ),
    ExperimentCase(
        "A4_shm",
        "简谐运动 x0=0.5 m, v0=0, ω=2 rad/s, T=π s",
        0.01,
        lambda dt: make_shm(
            displacement=0.5,
            velocity=0.0,
            angular_frequency=2.0,
            duration=math.pi,
            dt=dt,
        ),
        _shm_metrics,
    ),
    ExperimentCase(
        "A5_coupled_pair",
        "双对象耦合 da/dt=b, db/dt=-a, a0=1, b0=0, T=π",
        0.01,
        lambda dt: make_coupled_pair(value_a=1.0, value_b=0.0, duration=math.pi, dt=dt),
        _coupled_pair_metrics,
    ),
    ExperimentCase(
        "A6_force_balance",
        "多规律合成 drive=3 m/s², oppose=1 m/s², T=2 s",
        0.025,
        lambda dt: make_force_balance(
            driving_acceleration=3.0,
            opposing_acceleration=1.0,
            duration=2.0,
            position=0.0,
            velocity=0.0,
            dt=dt,
        ),
        _force_balance_metrics,
    ),
]


def _run_once(case: ExperimentCase, dt: float) -> tuple[dict, dict]:
    engine = case.builder(dt)
    engine.run_until_complete()
    record = engine.export_record()
    replay = replay_record(record)
    metrics = case.evaluator(engine)
    metrics.update(
        {
            "case_id": case.case_id,
            "description": case.description,
            "dt": dt,
            "steps": len(engine.trace),
            "events": len(engine.event_log),
            "record_hash": record["record_hash"],
            "replay_success": bool(replay["success"]),
            "replay_errors": replay["errors"],
        }
    )
    return metrics, record


def run_experiments(repeats: int) -> dict:
    dts = [0.1, 0.05, 0.025]
    rows = []
    repeat_summaries = []
    records = {}
    for case in CASES:
        case_dts = sorted(set(dts + [case.baseline_dt]), reverse=True)
        for dt in case_dts:
            metrics, record = _run_once(case, dt)
            rows.append(metrics)
            records[f"{case.case_id}@{dt}"] = record

        repeat_hashes = []
        repeat_step_hashes = []
        repeat_replay = []
        for _ in range(repeats):
            metrics, record = _run_once(case, case.baseline_dt)
            repeat_hashes.append(record["record_hash"])
            repeat_step_hashes.append([step["step_hash"] for step in record["trace"]])
            repeat_replay.append(metrics["replay_success"])
        repeat_summaries.append(
            {
                "case_id": case.case_id,
                "dt": case.baseline_dt,
                "repeats": repeats,
                "unique_record_hashes": len(set(repeat_hashes)),
                "unique_step_hash_sequences": len(
                    {json.dumps(value, separators=(",", ":")) for value in repeat_step_hashes}
                ),
                "all_replays_successful": all(repeat_replay),
                "record_hash": repeat_hashes[0],
            }
        )

    return {
        "protocol_version": "yuanli.paper-v3-core-experiment/v1",
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "implementation": platform.python_implementation(),
        },
        "rows": rows,
        "repeat_summaries": repeat_summaries,
        "records": records,
    }


def _write_outputs(result: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "core_results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fieldnames = [
        "case_id",
        "description",
        "dt",
        "steps",
        "events",
        "time_actual",
        "time_expected",
        "time_abs_error",
        "primary_actual",
        "primary_expected",
        "primary_abs_error",
        "secondary_actual",
        "secondary_expected",
        "secondary_abs_error",
        "energy_drift",
        "record_hash",
        "replay_success",
        "replay_errors",
    ]
    with (output_dir / "core_metrics.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in result["rows"]:
            writer.writerow({key: row.get(key) for key in fieldnames})

    lines = [
        "# PAPER V3 核心实验结果",
        "",
        f"- 生成时间：{result['generated_at']}",
        f"- Python：{result['environment']['python'].split()[0]}",
        f"- 平台：{result['environment']['platform']}",
        "",
        "## 解析解对照",
        "",
        "| 场景 | dt | 步数 | 时间绝对误差 | 主指标绝对误差 | 次指标绝对误差 | 能量漂移 | 重放 |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for row in result["rows"]:
        drift = "—" if row["energy_drift"] is None else f"{row['energy_drift']:.6g}"
        lines.append(
            f"| {row['case_id']} | {row['dt']:.6g} | {row['steps']} | "
            f"{row['time_abs_error']:.6g} | {row['primary_abs_error']:.6g} | "
            f"{row['secondary_abs_error']:.6g} | {drift} | "
            f"{'通过' if row['replay_success'] else '失败'} |"
        )

    lines.extend(
        [
            "",
            "## 重复运行",
            "",
            "| 场景 | 基线 dt | 重复次数 | 唯一记录哈希数 | 唯一步骤哈希序列数 | 全部重放通过 |",
            "|---|---:|---:|---:|---:|---|",
        ]
    )
    for item in result["repeat_summaries"]:
        lines.append(
            f"| {item['case_id']} | {item['dt']:.6g} | {item['repeats']} | "
            f"{item['unique_record_hashes']} | {item['unique_step_hash_sequences']} | "
            f"{'是' if item['all_replays_successful'] else '否'} |"
        )
    lines.extend(
        [
            "",
            "> 解释边界：哈希一致说明在本次声明环境和程序版本中记录内容一致；"
            "它不单独证明物理模型正确。解析解误差和步长敏感性必须独立报告。",
            "",
        ]
    )
    (output_dir / "CORE_RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run PAPER_DRAFT_V3 deterministic core experiments")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("paper_experiments") / "v3_core",
        help="Directory for JSON, CSV and Markdown results",
    )
    parser.add_argument("--repeats", type=int, default=10)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be >= 1")
    result = run_experiments(args.repeats)
    _write_outputs(result, args.output_dir)
    print(f"Wrote PAPER V3 experiment outputs to {args.output_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
