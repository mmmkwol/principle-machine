"""时间轴绘图模块 —— 将 Timeline 渲染为 matplotlib 图表

支持图表类型：
- v-t (速度-时间)
- x-t (位移/位置-时间)
- E-t (能量-时间，仅SHM阶段)
- x-y (二维轨迹，仅抛体阶段)
- phase-gantt (阶段甘特图)

图表自动适配 Timeline 中的演化类型，
不同阶段的物理量名称统一映射到绘图字段。
"""

from __future__ import annotations

import math
from typing import Optional

try:
    import matplotlib
    matplotlib.use('Agg')  # 非交互式后端，生成图片
    import matplotlib.pyplot as plt
    from matplotlib.figure import Figure
    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei", "SimHei", "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False
    HAS_MPL = True
except ImportError:
    HAS_MPL = False

from timeline import Timeline, Phase


# ======================== 字段统一映射 ========================

# 不同演化类型的状态key → 统一绘图字段
VELOCITY_KEYS = ["velocity", "speed", "velocity_y", "vy", "velocity_x", "vx"]
POSITION_KEYS = ["position", "displacement", "position_x"]
POSITION_Y_KEYS = ["position_y"]
VX_KEYS = ["vx"]
VY_KEYS = ["vy"]
KE_KEYS = ["kinetic_energy"]
PE_KEYS = ["potential_energy"]
TE_KEYS = ["total_energy"]
ELECTRICAL_ENERGY_KEYS = ["energy"]


def _find_value(state: dict, key_list: list) -> Optional[float]:
    """从状态字典中查找第一个匹配的值"""
    for k in key_list:
        if k in state and state[k] is not None:
            return state[k]
    return None


# ======================== 数据采样 ========================

def _sample_field(timeline: Timeline, field_keys: list,
                  obj_name: str = None) -> list[tuple[float, Optional[float]]]:
    """沿时间轴采样一个统一字段

    Returns: [(t, value), ...]  value=None表示该时刻无此字段
    """
    if not timeline.phases:
        return []

    t_total = timeline.total_time
    n_points = max(int(t_total * 50), 100)  # 每秒50个点，最少100
    n_points = min(n_points, 500)            # 最多500

    result = []
    dt = t_total / (n_points - 1) if n_points > 1 else 0

    for i in range(n_points):
        t = i * dt
        state = timeline.state_at(t, obj_name=obj_name)
        v = _find_value(state, field_keys)
        result.append((round(t, 4), v))

    return result


def _sample_xy_trajectory(timeline: Timeline,
                          obj_name: str = None) -> list[tuple[float, float]]:
    """采样二维轨迹 (x, y)

    仅同时具有 position_x 和 position_y 的二维阶段生成轨迹。
    """
    result = []
    for phase in timeline.phases:
        if phase.is_instant():
            continue
        n = max(int(phase.duration() * 30), 20)
        n = min(n, 100)
        if n < 2:
            continue
        dt = phase.duration() / (n - 1)
        for i in range(n):
            t_local = i * dt
            state = phase.evolution.state_at(t_local)
            px = _find_value(state, ["position_x"])
            py = _find_value(state, POSITION_Y_KEYS)
            if px is not None and py is not None:
                result.append((round(px, 4), round(py, 4)))
    return result


def _sample_energy(timeline: Timeline,
                   obj_name: str = None) -> dict[str, list[tuple]]:
    """采样能量-时间数据（仅SHM阶段有效）"""
    ke_data = _sample_field_with_keys(timeline, KE_KEYS, obj_name)
    pe_data = _sample_field_with_keys(timeline, PE_KEYS, obj_name)
    te_data = _sample_field_with_keys(timeline, TE_KEYS, obj_name)
    electrical_data = _sample_field_with_keys(
        timeline, ELECTRICAL_ENERGY_KEYS, obj_name,
    )
    result = {}
    if any(v is not None for _, v in ke_data):
        result["KE"] = ke_data
    if any(v is not None for _, v in pe_data):
        result["PE"] = pe_data
    if any(v is not None for _, v in te_data):
        result["E_total"] = te_data
    if any(v is not None for _, v in electrical_data):
        result["Energy"] = electrical_data
    return result


def _uses_vertical_position(timeline: Timeline) -> bool:
    has_vertical = any(
        "position_y" in state
        for phase in timeline.phases
        for state in (phase.state_start, phase.state_end)
    )
    has_horizontal = any(
        any(key in state for key in ("position", "displacement", "position_x"))
        for phase in timeline.phases
        for state in (phase.state_start, phase.state_end)
    )
    return has_vertical and not has_horizontal


def _sample_field_with_keys(timeline, field_keys, obj_name=None):
    """同_sample_field但直接用keys"""
    return _sample_field(timeline, field_keys, obj_name)


# ======================== 绘图函数 ========================

# 暗色主题配色
_DARK_BG = "#1a1a1a"
_DARK_FG = "#b0b0b0"
_DARK_GRID = "#2a2a2a"
_COLORS = ["#d4a843", "#5a9bd5", "#6bc46b", "#e06060", "#b080d0"]


def _apply_dark_style(ax):
    """应用暗色主题到坐标轴"""
    ax.set_facecolor(_DARK_BG)
    ax.tick_params(colors=_DARK_FG, labelsize=9)
    ax.xaxis.label.set_color(_DARK_FG)
    ax.yaxis.label.set_color(_DARK_FG)
    ax.title.set_color("#d4a843")
    for spine in ax.spines.values():
        spine.set_color(_DARK_GRID)
    ax.grid(True, color=_DARK_GRID, alpha=0.5, linewidth=0.5)


def _visual_phase_boundaries(timeline: Timeline) -> list[float]:
    boundaries, previous = [], None
    for phase in timeline.phases:
        identity = (phase.formula_name, phase.obj_name)
        if not phase.is_instant() and identity != previous:
            boundaries.append(phase.t_start)
            previous = identity
    return boundaries


def plot_velocity_time(timeline: Timeline, obj_name: str = None) -> Optional[Figure]:
    """绘制速度-时间图"""
    if not HAS_MPL:
        return None

    data = _sample_field(timeline, VELOCITY_KEYS, obj_name)
    if not data or all(v is None for _, v in data):
        return None

    fig, ax = plt.subplots(figsize=(8, 3.5), dpi=100)
    fig.patch.set_facecolor(_DARK_BG)

    ts = [t for t, v in data]
    vs = [v if v is not None else float('nan') for t, v in data]
    ax.plot(ts, vs, color=_COLORS[0], linewidth=1.5)

    # 标注阶段分界线
    for boundary in _visual_phase_boundaries(timeline):
        ax.axvline(boundary, color=_DARK_GRID, linestyle='--', linewidth=0.5)

    ax.set_xlabel("t (s)")
    ax.set_ylabel("v (m/s)")
    ax.set_title("Speed - Time")
    _apply_dark_style(ax)
    fig.tight_layout()
    return fig


def plot_position_time(timeline: Timeline, obj_name: str = None) -> Optional[Figure]:
    """绘制位置/位移-时间图"""
    if not HAS_MPL:
        return None

    data = _sample_field(timeline, POSITION_KEYS + POSITION_Y_KEYS, obj_name)
    if not data or all(v is None for _, v in data):
        return None

    fig, ax = plt.subplots(figsize=(8, 3.5), dpi=100)
    fig.patch.set_facecolor(_DARK_BG)

    ts = [t for t, v in data]
    xs = [v if v is not None else float('nan') for t, v in data]
    ax.plot(ts, xs, color=_COLORS[1], linewidth=1.5)

    for boundary in _visual_phase_boundaries(timeline):
        ax.axvline(boundary, color=_DARK_GRID, linestyle='--', linewidth=0.5)

    ax.set_xlabel("t (s)")
    vertical = _uses_vertical_position(timeline)
    ax.set_ylabel("y (m)" if vertical else "x (m)")
    ax.set_title("Vertical Position - Time" if vertical else "Position - Time")
    _apply_dark_style(ax)
    fig.tight_layout()
    return fig


def plot_energy_time(timeline: Timeline, obj_name: str = None) -> Optional[Figure]:
    """绘制能量-时间图（仅SHM阶段有效）"""
    if not HAS_MPL:
        return None

    energy_data = _sample_energy(timeline, obj_name)
    if not energy_data:
        return None

    fig, ax = plt.subplots(figsize=(8, 3.5), dpi=100)
    fig.patch.set_facecolor(_DARK_BG)

    for i, (label, data) in enumerate(energy_data.items()):
        ts = [t for t, v in data]
        es = [v if v is not None else float('nan') for t, v in data]
        ax.plot(ts, es, color=_COLORS[i % len(_COLORS)], linewidth=1.2, label=label)

    ax.set_xlabel("t (s)")
    ax.set_ylabel("E (J)")
    ax.set_title("Energy - Time")
    ax.legend(fontsize=8, facecolor=_DARK_BG, edgecolor=_DARK_GRID,
              labelcolor=_DARK_FG)
    _apply_dark_style(ax)
    fig.tight_layout()
    return fig


def plot_trajectory(timeline: Timeline, obj_name: str = None) -> Optional[Figure]:
    """绘制二维运动轨迹（x-y）"""
    if not HAS_MPL:
        return None

    xy = _sample_xy_trajectory(timeline, obj_name)
    if not xy:
        return None

    fig, ax = plt.subplots(figsize=(8, 4), dpi=100)
    fig.patch.set_facecolor(_DARK_BG)

    xs = [p[0] for p in xy]
    ys = [p[1] for p in xy]
    ax.plot(xs, ys, color=_COLORS[0], linewidth=1.5)
    ax.plot(xs[0], ys[0], 'o', color=_COLORS[2], markersize=6)  # 起点
    ax.plot(xs[-1], ys[-1], 's', color=_COLORS[3], markersize=6)  # 终点

    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title("Trajectory (x-y)")
    ax.set_aspect('equal', adjustable='datalim')
    _apply_dark_style(ax)
    fig.tight_layout()
    return fig


def plot_phase_gantt(timeline: Timeline) -> Optional[Figure]:
    """绘制阶段甘特图（各阶段时间跨度一览）"""
    if not HAS_MPL:
        return None

    raw_phases = [p for p in timeline.phases if not p.is_instant()]
    # Simulation traces can contain hundreds of integration segments.  Merge
    # adjacent segments governed by the same law into one visual phase row.
    phases = []
    for phase in raw_phases:
        if (
            phases
            and phases[-1]["formula_name"] == phase.formula_name
            and phases[-1]["obj_name"] == phase.obj_name
            and abs(phases[-1]["t_end"] - phase.t_start) <= 1e-9
        ):
            phases[-1]["t_end"] = phase.t_end
        else:
            phases.append({
                "t_start": phase.t_start,
                "t_end": phase.t_end,
                "formula_name": phase.formula_name,
                "obj_name": phase.obj_name,
                "evolution_type": phase.evolution.evolution_type(),
            })
    events = timeline.events
    if not phases and not events:
        return None

    row_count = len(phases) + len(events)
    fig, ax = plt.subplots(figsize=(8, max(2, row_count * 0.5 + 1)), dpi=100)
    fig.patch.set_facecolor(_DARK_BG)

    for i, phase in enumerate(phases):
        color = _COLORS[i % len(_COLORS)]
        duration = phase["t_end"] - phase["t_start"]
        ax.barh(i, duration, left=phase["t_start"], height=0.6,
                color=color, alpha=0.8, edgecolor=_DARK_GRID)
        # 标注公式名
        mid_t = phase["t_start"] + duration / 2
        ax.text(mid_t, i, f"{phase['formula_name']} ({phase['obj_name']})",
                ha='center', va='center', fontsize=8, color=_DARK_BG)

    # 瞬时事件必须有独立可见行；仅画 t=0 竖线会在零时长
    # 时间轴中退化为空图。
    for event_index, ev in enumerate(events):
        row = len(phases) + event_index
        ax.scatter(
            [ev.t], [row], marker="D", s=42,
            color=_COLORS[3], edgecolor=_DARK_FG, linewidth=0.5, zorder=3,
        )
        ax.text(
            ev.t, row, f"  {ev.event_name} ({ev.obj_name})",
            ha="left", va="center", fontsize=8, color=_DARK_FG,
        )

    if timeline.total_time <= 1e-12:
        ax.set_xlim(-0.05, 1.0)

    ax.set_xlabel("t (s)")
    ax.set_yticks(range(row_count))
    ax.set_yticklabels(
        [p["evolution_type"] for p in phases]
        + ["instant event" for _ in events]
    )
    ax.set_title("Phase Timeline")
    ax.invert_yaxis()
    _apply_dark_style(ax)
    fig.tight_layout()
    return fig


# ======================== 批量生成 ========================

def generate_all_plots(timeline: Timeline, obj_name: str = None) -> dict[str, Figure]:
    """生成所有可用图表

    Returns: {"v-t": Figure, "x-t": Figure, ...}  跳过无数据的图表
    """
    plots = {}

    fig = plot_velocity_time(timeline, obj_name)
    if fig is not None:
        plots["v-t"] = fig

    fig = plot_position_time(timeline, obj_name)
    if fig is not None:
        plots["y-t" if _uses_vertical_position(timeline) else "x-t"] = fig

    fig = plot_energy_time(timeline, obj_name)
    if fig is not None:
        plots["E-t"] = fig

    fig = plot_trajectory(timeline, obj_name)
    if fig is not None:
        plots["trajectory"] = fig

    fig = plot_phase_gantt(timeline)
    if fig is not None:
        plots["phases"] = fig

    return plots


def save_plots_to_files(timeline: Timeline, output_dir: str,
                        obj_name: str = None, prefix: str = "") -> list[str]:
    """将所有图表保存为PNG文件

    Returns: 保存的文件路径列表
    """
    import os
    plots = generate_all_plots(timeline, obj_name)
    saved = []
    for name, fig in plots.items():
        fname = f"{prefix}{name}.png" if prefix else f"{name}.png"
        fpath = os.path.join(output_dir, fname)
        fig.savefig(fpath, facecolor=fig.get_facecolor(), bbox_inches='tight')
        plt.close(fig)
        saved.append(fpath)
    return saved


# ======================== 3D动画 ========================

def generate_3d_animation(timeline: Timeline, scene_objects: dict = None,
                           fps: int = 25, speed: float = 1.0,
                           output_path: str = None) -> str | None:
    """从Timeline生成3D物理过程动画（GIF/MP4）

    Args:
        timeline: Timeline对象
        scene_objects: 场景对象字典（来自翻译层scene_objects）
        fps: 帧率
        speed: 播放速度倍率
        output_path: 输出路径；None则自动生成

    Returns:
        str: 动画文件路径，或None
    """
    try:
        from renderer_3d import generate_animation, HAS_3D
    except ImportError:
        return None

    if not HAS_3D:
        return None

    return generate_animation(timeline, scene_objects=scene_objects,
                              fps=fps, speed=speed, output_path=output_path)
