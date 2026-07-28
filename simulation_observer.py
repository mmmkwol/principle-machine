"""White-box presentation adapters for continuous simulation sessions."""

from __future__ import annotations

import math
from copy import deepcopy

from evolution import EvolutionFunction
from timeline import InstantEvent, Phase, Timeline


def _fmt(value) -> str:
    if isinstance(value, float):
        if value == 0:
            return "0"
        return f"{value:.6g}"
    return str(value)


def _state_aliases(attrs: dict) -> dict:
    state = {
        key: value for key, value in attrs.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    if "velocity_x" in state:
        state.setdefault("vx", state["velocity_x"])
    if "velocity_y" in state:
        state.setdefault("vy", state["velocity_y"])
    if "position_x" not in state and "position" in state:
        state["position_x"] = state["position"]
    vx = state.get("vx")
    vy = state.get("vy")
    if vx is not None and vy is not None:
        state.setdefault("speed", math.sqrt(vx * vx + vy * vy))
    elif "velocity" not in state and vy is not None:
        state["velocity"] = vy
    return state


class TraceInterpolation(EvolutionFunction):
    """Piecewise-linear view of two committed simulation snapshots."""

    def __init__(self, state_start: dict, state_end: dict, duration: float):
        self.start = _state_aliases(state_start)
        self.end = _state_aliases(state_end)
        self._duration = float(duration)

    def state_at(self, dt: float) -> dict:
        ratio = 1.0 if self._duration <= 0 else max(0.0, min(1.0, dt / self._duration))
        result = {}
        for name in sorted(set(self.start) | set(self.end)):
            before, after = self.start.get(name), self.end.get(name)
            if isinstance(before, (int, float)) and isinstance(after, (int, float)):
                result[name] = before + (after - before) * ratio
            elif after is not None:
                result[name] = after
        return result

    def duration(self) -> float:
        return self._duration

    def evolution_type(self) -> str:
        return "simulation_trace"


def timeline_from_simulation_trace(trace: list[dict]) -> Timeline | None:
    """Convert the current branch trace into a Timeline-compatible view."""
    if not trace:
        return None
    timeline = Timeline()
    for record in trace:
        before = record.get("state_before", {})
        after = record.get("state_after", {})
        t_start = float(record.get("time_before", before.get("time", 0.0)))
        t_end = float(record.get("time_after", after.get("time", t_start)))
        before_objects = before.get("objects", {})
        after_objects = after.get("objects", {})
        law_by_object: dict[str, list[str]] = {}
        for law in record.get("active_laws", []):
            law_by_object.setdefault(str(law.get("object_id", "default")), []).append(
                str(law.get("law_id", "unknown_law"))
            )
        for object_id in sorted(set(before_objects) | set(after_objects)):
            state_start = _state_aliases(before_objects.get(object_id, {}))
            state_end = _state_aliases(after_objects.get(object_id, {}))
            law_names = "+".join(sorted(set(law_by_object.get(object_id, [])))) or str(
                record.get("phase_before", "simulation")
            )
            timeline.add_phase(Phase(
                t_start=t_start,
                t_end=t_end,
                formula_name=law_names,
                obj_name=object_id,
                evolution=TraceInterpolation(state_start, state_end, t_end - t_start),
                state_start=state_start,
                state_end=state_end,
            ))
        event = record.get("event")
        if isinstance(event, dict):
            object_id = str(event.get("object_id", "default"))
            transition_before = event.get("state_before_transition", {}).get("objects", {})
            transition_after = event.get("state_after_transition", {}).get("objects", {})
            timeline.add_event(InstantEvent(
                t=float(event.get("time", t_end)),
                event_name=str(event.get("event_id", "event")),
                obj_name=object_id,
                state_before=_state_aliases(transition_before.get(object_id, {})),
                state_after=_state_aliases(transition_after.get(object_id, {})),
            ))
    return timeline


def format_simulation_initial(engine) -> str:
    state = engine.state.to_dict()
    laws = sorted({law.law_id for law in engine.laws})
    lines = [
        "【持续模拟计算】会话已建立，尚未推进",
        f"  积分器: {engine.config.integrator}",
        f"  会话固定步长: {engine.config.dt} s",
        f"  当前阶段: {engine.current_phase_id}",
        f"  活动规律: {', '.join(laws) if laws else '无'}",
        f"  初始时刻: {state['time']} s",
    ]
    for object_id, attrs in sorted(state.get("objects", {}).items()):
        values = ", ".join(f"{key}={_fmt(value)}" for key, value in sorted(attrs.items()))
        lines.append(f"  初始状态 [{object_id}]: {values}")
    lines.append("  说明: 建立会话不执行积分，也不修改真实状态。")
    return "\n".join(lines)


def format_simulation_operation(action: str, records: list[dict], *,
                                value=None, commit_record: dict | None = None,
                                status: dict | None = None) -> str:
    """Summarize one UI operation while retaining its deterministic evidence."""
    lines = [f"【持续模拟操作】{action}"]
    if value is not None:
        lines.append(f"  请求值: {_fmt(value)}")
    if records:
        first, last = records[0], records[-1]
        laws = sorted({
            str(law.get("law_id"))
            for record in records for law in record.get("active_laws", [])
            if law.get("law_id")
        })
        requested = [record.get("dt_requested") for record in records]
        actual = [record.get("dt_actual") for record in records]
        lines.extend([
            f"  推进区间: {_fmt(first['time_before'])} → {_fmt(last['time_after'])} s",
            f"  积分步数: {len(records)}",
            f"  活动规律: {', '.join(laws) if laws else '无'}",
            f"  请求步长范围: {_fmt(min(requested))}..{_fmt(max(requested))} s",
            f"  实际步长范围: {_fmt(min(actual))}..{_fmt(max(actual))} s",
        ])
        before_objects = first["state_before"].get("objects", {})
        after_objects = last["state_after"].get("objects", {})
        for object_id in sorted(set(before_objects) | set(after_objects)):
            before_attrs = before_objects.get(object_id, {})
            after_attrs = after_objects.get(object_id, {})
            changes = []
            for name in sorted(set(before_attrs) | set(after_attrs)):
                before_value, after_value = before_attrs.get(name), after_attrs.get(name)
                if before_value != after_value:
                    changes.append(
                        f"{name}: {_fmt(before_value)} → {_fmt(after_value)}"
                    )
            lines.append(
                f"  状态变化 [{object_id}]: "
                + (", ".join(changes) if changes else "无")
            )
        events = [
            record["event"] for record in records
            if isinstance(record.get("event"), dict)
        ]
        for event in events:
            lines.append(
                f"  事件: {event.get('event_id')} @ {_fmt(event.get('time'))} s"
                f"（terminal={event.get('terminal')}, "
                f"phase={event.get('phase_before')}→{event.get('phase_after')}）"
            )
            lines.append(
                f"    定位证据: condition "
                f"{_fmt(event.get('condition_before'))} → "
                f"{_fmt(event.get('condition_proposed'))}"
            )
            for label, snapshot_key in (
                ("事件前状态", "state_before_transition"),
                ("事件后状态", "state_after_transition"),
            ):
                snapshot = event.get(snapshot_key, {})
                objects = (
                    snapshot.get("objects", {})
                    if isinstance(snapshot, dict) else {}
                )
                for object_id, attrs in sorted(objects.items()):
                    values = ", ".join(
                        f"{name}={_fmt(value)}"
                        for name, value in sorted(attrs.items())
                    )
                    lines.append(f"    {label} [{object_id}]: {values}")
            lines.append(
                "    转移边界: 事件前状态来自连续积分；事件后状态由确定性"
                "事件 transition/约束产生。"
            )
        lines.append(f"  末步哈希: {last.get('step_hash', '无')}")
    else:
        lines.append("  本操作未产生新的积分步骤。")
    if commit_record:
        lines.extend([
            f"  显式提交: session={commit_record['session_id']}, "
            f"branch={commit_record['branch_id']}",
            f"  模拟时刻: {_fmt(commit_record['simulation_time'])} s",
            f"  状态哈希: {commit_record['state_before_hash']} → "
            f"{commit_record['state_after_hash']}",
            f"  轨迹哈希: {commit_record['trace_hash']}",
        ])
    if status:
        state = status.get("state") or {}
        lines.append(
            f"  操作后状态: {state.get('status', 'none')}, "
            f"t={_fmt(state.get('time', 0))} s, "
            f"step={state.get('step_index', 0)}"
        )
    return "\n".join(lines)
