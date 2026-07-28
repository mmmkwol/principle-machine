"""时间轴模块 —— 物理过程的连续描述

从链式计算结果自动构建，记录每个对象的运动过程。
支持：任意时刻查询、曲线数据生成、文本摘要。

核心概念：
- Phase: 连续物理阶段（有演化函数，可查任意时刻状态）
- InstantEvent: 瞬时事件（碰撞等，持续时间为0）
- Timeline: Phase + InstantEvent 的有序序列
"""

import math
from dataclasses import dataclass, field
from typing import Union

from evolution import (
    EvolutionFunction, InstantState,
    map_formula_to_evolution, compute_phase_duration,
)


# ======================== 数据结构 ========================


@dataclass
class Phase:
    """一个连续物理过程阶段"""
    t_start: float               # 绝对起始时间(s)
    t_end: float                 # 绝对结束时间(s)
    formula_name: str            # 触发此阶段的公式名
    obj_name: str                # 对象名
    evolution: EvolutionFunction # 演化函数
    state_start: dict = field(default_factory=dict)
    state_end: dict = field(default_factory=dict)

    def state_at(self, t: float) -> dict:
        """计算时刻t的完整状态"""
        dt = t - self.t_start
        if dt < -1e-9:
            raise ValueError(f"t={t} < t_start={self.t_start}")
        if dt > self.duration() + 1e-9:
            raise ValueError(f"t={t} > t_end={self.t_end}")
        dt = max(0, min(dt, self.duration()))
        return self.evolution.state_at(dt)

    def duration(self) -> float:
        return self.t_end - self.t_start

    def is_instant(self) -> bool:
        return self.duration() < 1e-9


@dataclass
class InstantEvent:
    """瞬时事件（碰撞、弹簧释放等）—— 持续时间=0"""
    t: float                     # 事件发生的绝对时刻
    event_name: str              # 事件名
    obj_name: str                # 对象名
    state_before: dict = field(default_factory=dict)
    state_after: dict = field(default_factory=dict)


# ======================== Timeline ========================


class Timeline:
    """物理过程时间轴

    由有序的 Phase + InstantEvent 序列构成。
    支持：任意时刻查询、曲线数据生成、按对象过滤、文本摘要。
    """

    def __init__(self):
        self._entries: list[Union[Phase, InstantEvent]] = []

    # ── 构建 ──

    def add_phase(self, phase: Phase):
        self._entries.append(phase)

    def add_event(self, event: InstantEvent):
        self._entries.append(event)

    # ── 属性 ──

    @property
    def total_time(self) -> float:
        """总时长"""
        if not self._entries:
            return 0.0
        last = self._entries[-1]
        if isinstance(last, Phase):
            return last.t_end
        return last.t

    @property
    def n_phases(self) -> int:
        return sum(1 for e in self._entries if isinstance(e, Phase) and not e.is_instant())

    @property
    def n_events(self) -> int:
        return sum(1 for e in self._entries if isinstance(e, InstantEvent))

    @property
    def phases(self) -> list[Phase]:
        return [e for e in self._entries if isinstance(e, Phase)]

    @property
    def events(self) -> list[InstantEvent]:
        return [e for e in self._entries if isinstance(e, InstantEvent)]

    # ── 查询 ──

    def state_at(self, t: float, obj_name: str = None) -> dict:
        """查询时刻t的完整状态

        自动定位到对应的Phase，调用演化函数计算。
        obj_name: 可选，指定对象；None则查最后匹配的Phase。
        """
        # 找到包含t的Phase（优先找非瞬时的）
        candidates = []
        for entry in reversed(self._entries):
            if isinstance(entry, Phase):
                if obj_name and entry.obj_name != obj_name:
                    continue
                if entry.t_start - 1e-9 <= t <= entry.t_end + 1e-9:
                    if not entry.is_instant():
                        return entry.state_at(t)
                    candidates.append(entry)

        # 如果只有瞬时Phase
        if candidates:
            return candidates[0].state_end

        # 可能t恰好在InstantEvent时刻
        for entry in self._entries:
            if isinstance(entry, InstantEvent):
                if obj_name and entry.obj_name != obj_name:
                    continue
                if abs(entry.t - t) < 1e-9:
                    return entry.state_after

        return {}

    def query(self, field: str, t_start: float = None, t_end: float = None,
              n_points: int = 200, obj_name: str = None) -> list[tuple[float, float]]:
        """查询某物理量在时间范围内的变化

        Returns: [(t₁, value₁), (t₂, value₂), ...]  用于绘图
        """
        if t_start is None:
            t_start = 0.0
        if t_end is None:
            t_end = self.total_time
        if t_end <= t_start:
            return []

        result = []
        dt = (t_end - t_start) / (n_points - 1)

        for i in range(n_points):
            t = t_start + i * dt
            state = self.state_at(t, obj_name=obj_name)
            if field in state:
                result.append((round(t, 4), state[field]))
            else:
                result.append((round(t, 4), None))

        return result

    def query_multi(self, fields: list[str], t_start: float = None,
                    t_end: float = None, n_points: int = 200,
                    obj_name: str = None) -> dict[str, list[tuple]]:
        """同时查询多个物理量"""
        return {
            field: self.query(field, t_start, t_end, n_points, obj_name)
            for field in fields
        }

    # ── 过滤 ──

    def for_object(self, obj_name: str) -> "Timeline":
        """过滤出某对象的时间轴"""
        tl = Timeline()
        for entry in self._entries:
            if isinstance(entry, Phase) and entry.obj_name == obj_name:
                tl.add_phase(entry)
            elif isinstance(entry, InstantEvent) and entry.obj_name == obj_name:
                tl.add_event(entry)
        return tl

    def get_object_names(self) -> list[str]:
        """获取时间轴中涉及的所有对象名"""
        names = set()
        for entry in self._entries:
            if isinstance(entry, Phase):
                names.add(entry.obj_name)
            elif isinstance(entry, InstantEvent):
                names.add(entry.obj_name)
        return sorted(names)

    # ── 显示 ──

    def format_display(self) -> str:
        """格式化时间轴为可读文本"""
        if not self._entries:
            return "【时间轴】空"

        lines = [f"【时间轴】总时长 {_fmt(self.total_time)} s，"
                 f"{self.n_phases} 个阶段，{self.n_events} 个瞬时事件"]

        for entry in self._entries:
            if isinstance(entry, Phase):
                if entry.is_instant():
                    lines.append(f"  >> [{_fmt(entry.t_start)} s] {entry.formula_name}"
                                 f" ({entry.obj_name}) <-- 瞬时")
                else:
                    lines.append(
                        f"  [{_fmt(entry.t_start)} ~ {_fmt(entry.t_end)} s] "
                        f"{entry.formula_name} ({entry.obj_name})"
                    )
                    # 显示起止状态摘要
                    evo_type = entry.evolution.evolution_type()
                    lines.append(f"    演化: {evo_type}")
                    if entry.state_start and entry.state_end:
                        start_summary = _state_summary(entry.state_start)
                        end_summary = _state_summary(entry.state_end)
                        if start_summary:
                            lines.append(f"    起点: {start_summary}")
                        if end_summary:
                            lines.append(f"    终点: {end_summary}")
            elif isinstance(entry, InstantEvent):
                lines.append(f"  >> [{_fmt(entry.t)} s] {entry.event_name}"
                             f" ({entry.obj_name}) <-- 瞬时事件")
                if entry.state_before or entry.state_after:
                    before_summary = _state_summary(entry.state_before)
                    after_summary = _state_summary(entry.state_after)
                    if before_summary and after_summary:
                        lines.append(f"    {before_summary} → {after_summary}")
                    elif after_summary:
                        lines.append(f"    结果: {after_summary}")

        return "\n".join(lines)

    def format_brief(self) -> str:
        """简要版（供LLM上下文）"""
        if not self._entries:
            return ""

        lines = [f"【时间轴】{self.n_phases}个阶段，总时长{_fmt(self.total_time)}s"]
        for entry in self._entries:
            if isinstance(entry, Phase) and not entry.is_instant():
                lines.append(
                    f"  [{_fmt(entry.t_start)}~{_fmt(entry.t_end)}s] "
                    f"{entry.formula_name}→{_state_summary(entry.state_end)}"
                )
        return "\n".join(lines)

    # ── 序列化 ──

    def to_dict(self) -> dict:
        """导出为可JSON化的dict（不含演化函数，仅保留端点信息）"""
        entries = []
        for entry in self._entries:
            if isinstance(entry, Phase):
                entries.append({
                    "type": "phase",
                    "t_start": entry.t_start,
                    "t_end": entry.t_end,
                    "formula_name": entry.formula_name,
                    "obj_name": entry.obj_name,
                    "evolution_type": entry.evolution.evolution_type(),
                    "state_start": entry.state_start,
                    "state_end": entry.state_end,
                })
            elif isinstance(entry, InstantEvent):
                entries.append({
                    "type": "event",
                    "t": entry.t,
                    "event_name": entry.event_name,
                    "obj_name": entry.obj_name,
                    "state_before": entry.state_before,
                    "state_after": entry.state_after,
                })
        return {"entries": entries, "total_time": self.total_time}


# ======================== 构建 ========================


def build_timeline(formula_result_pairs: list, params_list: list) -> Timeline:
    """从链式计算结果构建时间轴

    formula_result_pairs: [(formula_name, result, state_outputs, obj_name), ...]
    params_list: [params_dict, ...] 每个公式的输入参数
    """
    timeline = Timeline()
    t_current = 0.0

    for i, (fname, result, state_outputs, obj_name) in enumerate(formula_result_pairs):
        params = params_list[i] if i < len(params_list) else {}

        # 映射公式→演化函数
        evo = map_formula_to_evolution(fname, params, result)

        # 判断是瞬时事件还是连续阶段
        is_instant = (isinstance(evo, InstantState) or
                      fname in ("collision", "momentum_conservation", "spring_launch", "shm_period"))

        if is_instant:
            # 瞬时事件
            state_before = _extract_numeric(params)
            state_after = _extract_numeric(result)
            event = InstantEvent(
                t=t_current,
                event_name=fname,
                obj_name=obj_name,
                state_before=state_before,
                state_after=state_after,
            )
            timeline.add_event(event)
        else:
            # 连续阶段
            dt = compute_phase_duration(fname, result, evo, params=params)

            # 起始状态：从演化函数dt=0获取
            state_start = evo.state_at(0)
            # 结束状态：从演化函数dt=duration获取，或用result
            if dt > 1e-9:
                state_end = evo.state_at(dt)
            else:
                state_end = _extract_numeric(result, "after")

            phase = Phase(
                t_start=t_current,
                t_end=t_current + dt,
                formula_name=fname,
                obj_name=obj_name,
                evolution=evo,
                state_start=state_start,
                state_end=state_end,
            )
            timeline.add_phase(phase)
            t_current += dt

    return timeline


# ======================== 内部工具 ========================


def _extract_numeric(result: dict) -> dict:
    """提取result中的数值字段"""
    return {k: v for k, v in result.items() if isinstance(v, (int, float))}


def _state_summary(state: dict) -> str:
    """状态摘要：取关键物理量"""
    if not state:
        return ""
    keys_priority = ["velocity", "speed", "position", "displacement",
                     "vx", "vy", "position_x", "position_y",
                     "v_final", "amplitude"]
    parts = []
    for k in keys_priority:
        if k in state:
            v = state[k]
            if isinstance(v, (int, float)):
                parts.append(f"{k}={_fmt(v)}")
    # 补充其他数值字段（最多3个）
    for k, v in state.items():
        if k not in keys_priority and isinstance(v, (int, float)) and len(parts) < 5:
            parts.append(f"{k}={_fmt(v)}")
    return ", ".join(parts) if parts else ""


def _fmt(v, decimals=2) -> str:
    """格式化数值"""
    if isinstance(v, float):
        if abs(v) >= 1e10:
            return f"{v:.3e}"
        if v == 0:
            return "0"
        if abs(v) < 0.001:
            return f"{v:.4e}"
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
