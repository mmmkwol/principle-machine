"""3D动画渲染模块 —— 从Timeline生成物理过程动画

使用 matplotlib 3D + FuncAnimation，输出 GIF（便携）或 MP4（需FFmpeg）。
场景元素（地面、桌子、弹簧、墙壁）从Timeline数据自动推断。
"""

import math
import os
import tempfile
from typing import Optional, Tuple, List

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d import Axes3D
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from matplotlib.animation import FuncAnimation, PillowWriter
    import numpy as np
    matplotlib.rcParams["font.sans-serif"] = [
        "Microsoft YaHei", "SimHei", "DejaVu Sans",
    ]
    matplotlib.rcParams["axes.unicode_minus"] = False
    HAS_3D = True
except ImportError:
    HAS_3D = False

from timeline import Timeline, Phase, InstantEvent
from evolution import (
    UniformAccel1D, Projectile2D, SHM1D, UniformMotion1D, InstantState,
)
from diagnostics import record_diagnostic


# ======================== 常量 ========================

_DARK_BG = '#1a1a1a'
_DARK_FG = '#b0b0b0'
_DARK_GRID = '#2a2a2a'
_BALL_COLOR = '#e0a040'
_CART_COLOR = '#5090d0'
_GROUND_COLOR = '#2a4a2a'
_TABLE_COLOR = '#6B3A20'
_SPRING_COLOR = '#999999'
_WALL_COLOR = '#555555'
_TRAIL_COLOR = '#e0a040'
_SHADOW_COLOR = '#333333'


# ======================== 坐标映射 ========================

def _to_3d(px: float, py: float, pz: float = 0.0) -> Tuple[float, float, float]:
    """物理坐标 → 3D渲染坐标

    物理: px=水平前, py=高度(竖直), pz=深度(侧向)
    3D:   x=水平前, y=深度, z=高度(竖直)
    """
    return (px, pz, py)


# ======================== 绝对位置计算 ========================

def _compute_equilibrium_positions(timeline: Timeline) -> dict:
    """为每个SHM Phase计算平衡位置（x, y）"""
    eq_positions = {}
    entries = timeline._entries

    for i, entry in enumerate(entries):
        if not isinstance(entry, Phase):
            continue
        if not isinstance(entry.evolution, SHM1D):
            continue

        # 从前一个Phase/Event的终点取位置作为平衡点
        eq_x, eq_y = 0.0, 0.0
        for j in range(i - 1, -1, -1):
            prev = entries[j]
            state = None
            if isinstance(prev, InstantEvent):
                state = prev.state_after
            elif isinstance(prev, Phase):
                state = prev.state_end
            if state:
                eq_x = state.get("position_x", state.get("position", 0))
                eq_y = state.get("position_y", 0)
                break

        eq_positions[id(entry)] = (eq_x, eq_y)

    return eq_positions


def _get_object_position(timeline: Timeline, t: float, obj_name: str,
                          eq_positions: dict = None) -> Optional[Tuple[float, float]]:
    """获取对象在时刻t的绝对物理位置 (x, y)

    x: 水平位移, y: 高度
    """
    # 优先找非瞬时Phase
    for entry in timeline._entries:
        if not isinstance(entry, Phase):
            continue
        if entry.obj_name != obj_name:
            continue
        if not (entry.t_start - 1e-9 <= t <= entry.t_end + 1e-9):
            continue
        if entry.is_instant():
            continue

        t_clamped = min(max(t, entry.t_start), entry.t_end)
        state = entry.state_at(t_clamped)
        evo = entry.evolution

        if isinstance(evo, Projectile2D):
            return (state.get("position_x", 0), state.get("position_y", 0))

        if isinstance(evo, SHM1D):
            disp = state.get("displacement", 0)
            eq = (eq_positions or {}).get(id(entry), (0, 0))
            return (eq[0] + disp, eq[1])

        if isinstance(evo, (UniformAccel1D, UniformMotion1D)):
            pos = state.get("position", state.get("position_x", 0))
            y = entry.state_start.get("position_y", 0)
            # 如果state_start有position_x，用position_x；否则position是沿运动方向的标量
            if "position_x" in entry.state_start:
                return (state.get("position_x", pos), y)
            return (pos, y)

        # Continuous simulation traces use a generic piecewise interpolation
        # rather than one of the analytic evolution classes.
        if any(key in state for key in ("position", "position_x", "position_y")):
            return (
                state.get("position_x", state.get("position", 0)),
                state.get("position_y", 0),
            )

    # 瞬时Phase：返回state_end
    for entry in timeline._entries:
        if not isinstance(entry, Phase):
            continue
        if entry.obj_name != obj_name:
            continue
        if not (entry.t_start - 1e-9 <= t <= entry.t_end + 1e-9):
            continue
        x = entry.state_end.get("position_x", entry.state_end.get("position", 0))
        y = entry.state_end.get("position_y", 0)
        return (x, y)

    # InstantEvent
    for entry in timeline._entries:
        if not isinstance(entry, InstantEvent):
            continue
        if entry.obj_name != obj_name:
            continue
        if abs(entry.t - t) < 0.05:  # 宽松匹配
            x = entry.state_after.get("position_x", entry.state_after.get("position", 0))
            y = entry.state_after.get("position_y", 0)
            return (x, y)

    return None


def _get_active_phase_name(timeline: Timeline, t: float) -> str:
    """获取时刻t对应的阶段名称"""
    for entry in timeline._entries:
        if isinstance(entry, Phase) and not entry.is_instant():
            if entry.t_start - 1e-9 <= t <= entry.t_end + 1e-9:
                evo = entry.evolution
                if isinstance(evo, Projectile2D):
                    return "抛体运动"
                if isinstance(evo, SHM1D):
                    return "简谐运动"
                if isinstance(evo, UniformAccel1D):
                    return "匀变速运动"
                if isinstance(evo, UniformMotion1D):
                    return "匀速运动"
                return entry.formula_name
    for entry in timeline._entries:
        if isinstance(entry, InstantEvent):
            if abs(entry.t - t) < 0.05:
                return entry.event_name
    return ""


# ======================== 场景绘制原语 ========================

def _draw_ground(ax, x_range, z_max):
    """绘制地面"""
    xs = np.array([[x_range[0], x_range[1]], [x_range[0], x_range[1]]])
    ys = np.array([[-1.5, -1.5], [1.5, 1.5]])
    zs = np.array([[0, 0], [0, 0]])
    ax.plot_surface(xs, ys, zs, alpha=0.12, color=_GROUND_COLOR, zorder=0)


def _draw_box(ax, x, y, z, dx, dy, dz, color=_TABLE_COLOR, alpha=0.5):
    """绘制长方体"""
    v = np.array([
        [x, y, z], [x+dx, y, z], [x+dx, y+dy, z], [x, y+dy, z],
        [x, y, z+dz], [x+dx, y, z+dz], [x+dx, y+dy, z+dz], [x, y+dy, z+dz],
    ])
    faces = [
        [v[0], v[1], v[5], v[4]], [v[2], v[3], v[7], v[6]],
        [v[0], v[3], v[7], v[4]], [v[1], v[2], v[6], v[5]],
        [v[0], v[1], v[2], v[3]], [v[4], v[5], v[6], v[7]],
    ]
    ax.add_collection3d(
        Poly3DCollection(faces, alpha=alpha, facecolor=color,
                         edgecolor='#444', linewidth=0.5, zorder=1)
    )


def _draw_spring_line(ax, x_start, x_end, y=0.0, z=0.0,
                       n_coils=8, radius=0.06):
    """绘制弹簧（锯齿线）"""
    n_pts = n_coils * 4 + 2
    t = np.linspace(0, 1, n_pts)
    xs = x_start + t * (x_end - x_start)
    ys_arr = np.full(n_pts, y)
    zs_arr = np.full(n_pts, z)
    # 锯齿偏移
    for k in range(1, n_pts - 1):
        phase = (k - 1) % 4
        if phase == 0:
            zs_arr[k] = z + radius
        elif phase == 2:
            zs_arr[k] = z - radius
    ax.plot(xs, ys_arr, zs_arr, color=_SPRING_COLOR, linewidth=1.2, alpha=0.7, zorder=2)


def _draw_shadow(ax, x, z_max):
    """在地面绘制物体的阴影（竖直投影）"""
    ax.scatter([x], [0], [0], s=60, c=_SHADOW_COLOR, marker='o',
               alpha=0.2, zorder=1)


# ======================== 场景推断 ========================

def _infer_scene(timeline: Timeline, scene_objects: dict = None) -> dict:
    """从Timeline数据推断3D场景元素"""
    scene = {}

    # 收集所有位置数据
    all_xy = []
    for entry in timeline._entries:
        if isinstance(entry, Phase):
            for state in (entry.state_start, entry.state_end):
                x = state.get("position_x", state.get("position", None))
                y = state.get("position_y", None)
                # Pure vertical motion legitimately has position_y without
                # position_x.  Treat its horizontal coordinate as zero so the
                # height still participates in the 3D scene bounds.
                if x is not None or y is not None:
                    all_xy.append((
                        x if x is not None else 0,
                        y if y is not None else 0,
                    ))

    # 推断平台/桌子
    for entry in timeline._entries:
        if isinstance(entry, Phase) and isinstance(entry.evolution, Projectile2D):
            evo = entry.evolution
            if evo.y0 > 0.3:
                scene['table'] = {
                    'x': -0.8, 'y0': evo.y0,
                    'width': 0.8, 'depth': 0.6,
                }

    # 推断弹簧和墙壁（从SHM阶段）
    eq_positions = _compute_equilibrium_positions(timeline)
    for entry in timeline._entries:
        if isinstance(entry, Phase) and isinstance(entry.evolution, SHM1D):
            eq = eq_positions.get(id(entry), (0, 0))
            A = entry.evolution.A
            # 弹簧连接平衡位置到墙壁，墙壁在右侧
            wall_x = eq[0] + A + 0.3
            scene['spring'] = {
                'eq_x': eq[0], 'amplitude': A,
                'wall_x': wall_x, 'z': eq[1],
            }
            scene['wall'] = {
                'x': wall_x, 'z_range': (eq[1], eq[1] + 0.5),
            }
            break

    # 从scene_objects补充
    if scene_objects:
        for name, obj in scene_objects.items():
            if 'height' in obj and name in ('platform', 'table') and 'table' not in scene:
                scene['table'] = {
                    'x': -0.8, 'y0': obj['height'],
                    'width': 0.8, 'depth': 0.6,
                }

    # 计算场景范围
    if all_xy:
        xs = [p[0] for p in all_xy]
        ys = [p[1] for p in all_xy]
        margin_x = max(1.5, (max(xs) - min(xs)) * 0.3)
        margin_z = max(1.0, max(ys) * 0.3)
        scene['x_range'] = (min(xs) - margin_x, max(xs) + margin_x + 1)
        scene['z_range'] = (-0.5, max(ys) + margin_z)
    else:
        scene['x_range'] = (-2, 10)
        scene['z_range'] = (-1, 5)

    return scene


# ======================== 动画生成 ========================

def generate_animation(timeline: Timeline, scene_objects: dict = None,
                       fps: int = 25, speed: float = 1.0,
                       output_path: str = None,
                       figsize: Tuple[int, int] = (11, 7),
                       slow_motion: float = 1.0,
                       add_pause: float = 0.5) -> Optional[str]:
    """从Timeline生成3D物理过程动画

    Args:
        timeline: Timeline对象
        scene_objects: 场景对象字典（来自翻译层scene_objects）
        fps: 帧率
        speed: 播放速度倍率 (>1加速, <1减速)
        output_path: 输出路径(.gif或.mp4)；None则自动生成
        figsize: 图像尺寸(英寸)
        slow_motion: 短过程减速倍率（总时长<1s时自动减速）
        add_pause: 结尾暂停秒数

    Returns:
        str: 动画文件路径，或None（如果生成失败）
    """
    if not HAS_3D:
        return None

    t_total = timeline.total_time
    if t_total < 1e-6:
        return None

    # 短过程自动慢放
    if t_total < 1.0 and slow_motion > 1.0:
        speed = speed / slow_motion

    # 1. 计算平衡位置
    eq_positions = _compute_equilibrium_positions(timeline)

    # 2. 推断场景
    scene = _infer_scene(timeline, scene_objects)

    # 3. 确定所有对象名
    obj_names = timeline.get_object_names()

    # 4. 采样帧数据
    #    物理时间 → 帧数
    anim_duration = t_total / speed + add_pause  # 动画实际秒数
    n_frames = max(int(anim_duration * fps), 15)
    dt_anim = anim_duration / n_frames  # 动画中每帧间隔

    # 预计算每帧的对象位置
    frames_data = []
    for i in range(n_frames):
        t_anim = i * dt_anim
        t_phys = min(t_anim * speed, t_total)  # 映射回物理时间

        frame = {'t_phys': t_phys, 't_anim': t_anim, 'objects': {}}

        for obj_name in obj_names:
            pos = _get_object_position(timeline, t_phys, obj_name, eq_positions)
            if pos is not None:
                frame['objects'][obj_name] = _to_3d(pos[0], pos[1])

        frames_data.append(frame)

    # 5. 预计算完整轨迹（用于画尾迹）
    traj_data = {}
    n_traj_pts = 200
    for obj_name in obj_names:
        pts = []
        for k in range(n_traj_pts + 1):
            t = k * t_total / n_traj_pts
            pos = _get_object_position(timeline, t, obj_name, eq_positions)
            if pos is not None:
                pts.append(_to_3d(pos[0], pos[1]))
        if pts:
            traj_data[obj_name] = pts

    # 6. 创建图形
    fig = plt.figure(figsize=figsize, facecolor=_DARK_BG)
    ax = fig.add_subplot(111, projection='3d', facecolor=_DARK_BG)

    xr = scene.get('x_range', (-2, 10))
    zr = scene.get('z_range', (-1, 5))

    def _draw_scene_elements():
        """绘制静态场景元素（每帧调用，因为ax.cla()会清除）"""
        # 地面
        _draw_ground(ax, xr, zr[1])

        # 桌子
        if 'table' in scene:
            tb = scene['table']
            _draw_box(ax, tb['x'], -tb['depth']/2, 0,
                      tb['width'], tb['depth'], tb['y0'],
                      color=_TABLE_COLOR, alpha=0.5)

        # 墙壁
        if 'wall' in scene:
            wl = scene['wall']
            _draw_box(ax, wl['x'], -0.8, wl['z_range'][0],
                      0.08, 1.6, wl['z_range'][1] - wl['z_range'][0],
                      color=_WALL_COLOR, alpha=0.35)

    def update(frame_idx):
        ax.cla()
        frame = frames_data[frame_idx]
        t_phys = frame['t_phys']

        # ── 静态场景 ──
        _draw_scene_elements()

        # ── 轨迹尾迹 ──
        for obj_name, pts in traj_data.items():
            if len(pts) < 2:
                continue
            # 只画到当前物理时间对应的位置
            frac = min(t_phys / t_total, 1.0) if t_total > 0 else 1.0
            n_show = max(int(frac * len(pts)), 2)
            show_pts = pts[:n_show]
            xs = [p[0] for p in show_pts]
            ys = [p[1] for p in show_pts]
            zs = [p[2] for p in show_pts]
            ax.plot(xs, ys, zs, color=_TRAIL_COLOR, alpha=0.25,
                    linewidth=1.0, zorder=2)

        # ── 弹簧（动态）──
        if 'spring' in scene:
            sp = scene['spring']
            # 小车位置
            cart_obj = None
            for obj_name in obj_names:
                if 'cart' in obj_name:
                    cart_obj = obj_name
                    break
            if cart_obj and cart_obj in frame['objects']:
                cart_x = frame['objects'][cart_obj][0]
                wall_x = sp['wall_x']
                cart_z = frame['objects'][cart_obj][2]
                _draw_spring_line(ax, cart_x + 0.15, wall_x, y=0, z=cart_z + 0.075)

        # ── 物体 ──
        for obj_name, pos in frame['objects'].items():
            if 'cart' in obj_name:
                # 小车：方块
                _draw_box(ax, pos[0] - 0.15, pos[1] - 0.1, pos[2],
                          0.3, 0.2, 0.15, color=_CART_COLOR, alpha=0.8)
            else:
                # 球：散点 + 地面阴影
                ax.scatter([pos[0]], [pos[1]], [pos[2]],
                           s=150, c=_BALL_COLOR, marker='o',
                           depthshade=True, zorder=5, edgecolors='#a07020',
                           linewidth=0.5)
                if pos[2] > 0.1:
                    _draw_shadow(ax, pos[0], pos[2])

        # ── 坐标轴 & 标题 ──
        phase_name = _get_active_phase_name(timeline, t_phys)
        ax.set_title(f't = {t_phys:.2f} s    {phase_name}',
                     color=_DARK_FG, fontsize=13, pad=8, fontfamily='sans-serif')

        ax.set_xlim(xr)
        ax.set_ylim(-1.5, 1.5)
        ax.set_zlim(max(zr[0], -0.3), max(zr[1], 0.5))
        ax.set_xlabel('X 水平 (m)', color='#777', fontsize=9, labelpad=5)
        ax.set_ylabel('Y 深度 (m)', color='#777', fontsize=9, labelpad=5)
        ax.set_zlabel('Z 高度 (m)', color='#777', fontsize=9, labelpad=5)
        ax.view_init(elev=22, azim=-55)

        # 暗色主题
        ax.tick_params(colors='#555', labelsize=7)
        ax.xaxis.pane.fill = False
        ax.yaxis.pane.fill = False
        ax.zaxis.pane.fill = False
        ax.xaxis.pane.set_edgecolor('#333')
        ax.yaxis.pane.set_edgecolor('#333')
        ax.zaxis.pane.set_edgecolor('#333')
        ax.grid(True, alpha=0.15, color='#555')

        return []

    # 7. 生成动画
    anim = FuncAnimation(fig, update, frames=len(frames_data),
                         interval=1000 // fps, blit=False, repeat=True)

    # 8. 导出
    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix='.gif', prefix='physics_3d_')
        os.close(fd)

    try:
        # 尝试mp4（需要ffmpeg）
        if output_path.endswith('.mp4'):
            from matplotlib.animation import FFMpegWriter
            writer = FFMpegWriter(fps=fps, metadata={'title': 'Physics 3D'})
            anim.save(output_path, writer=writer, dpi=90)
        else:
            # GIF（Pillow，总是可用）
            anim.save(output_path, writer=PillowWriter(fps=fps), dpi=90)
    except Exception as e:
        record_diagnostic(
            "renderer_3d.animation",
            e,
            context={"output_path": output_path, "fps": fps, "frames": len(frames_data)},
            fallback="MP4时尝试GIF；GIF失败时返回None",
        )
        # MP4失败时回退GIF
        if not output_path.endswith('.gif'):
            gif_path = output_path.rsplit('.', 1)[0] + '.gif'
            try:
                anim.save(gif_path, writer=PillowWriter(fps=fps), dpi=90)
                output_path = gif_path
            except Exception as fallback_error:
                record_diagnostic(
                    "renderer_3d.animation_fallback",
                    fallback_error,
                    context={"output_path": gif_path, "fps": fps},
                    fallback="返回None",
                )
                plt.close(fig)
                return None
        else:
            plt.close(fig)
            return None

    plt.close(fig)
    return output_path


def generate_animation_frames(timeline: Timeline, scene_objects: dict = None,
                               fps: int = 25, n_frames: int = None,
                               figsize: Tuple[int, int] = (10, 6)) -> List[str]:
    """生成3D动画帧图片（用于不支持动画的场景）

    Returns: [帧1路径, 帧2路径, ...]
    """
    if not HAS_3D:
        return []

    t_total = timeline.total_time
    if t_total < 1e-6:
        return []

    eq_positions = _compute_equilibrium_positions(timeline)
    scene = _infer_scene(timeline, scene_objects)
    obj_names = timeline.get_object_names()

    if n_frames is None:
        n_frames = max(int(t_total * fps), 10)

    xr = scene.get('x_range', (-2, 10))
    zr = scene.get('z_range', (-1, 5))

    # 预计算轨迹
    traj_data = {}
    n_traj_pts = 200
    for obj_name in obj_names:
        pts = []
        for k in range(n_traj_pts + 1):
            t = k * t_total / n_traj_pts
            pos = _get_object_position(timeline, t, obj_name, eq_positions)
            if pos is not None:
                pts.append(_to_3d(pos[0], pos[1]))
        if pts:
            traj_data[obj_name] = pts

    # 保存帧到临时目录
    tmpdir = tempfile.mkdtemp(prefix='yuanli_3d_frames_')
    paths = []

    for i in range(n_frames):
        t_phys = i * t_total / n_frames

        fig = plt.figure(figsize=figsize, facecolor=_DARK_BG)
        ax = fig.add_subplot(111, projection='3d', facecolor=_DARK_BG)

        # 场景
        _draw_ground(ax, xr, zr[1])
        if 'table' in scene:
            tb = scene['table']
            _draw_box(ax, tb['x'], -tb['depth']/2, 0,
                      tb['width'], tb['depth'], tb['y0'],
                      color=_TABLE_COLOR, alpha=0.5)
        if 'wall' in scene:
            wl = scene['wall']
            _draw_box(ax, wl['x'], -0.8, wl['z_range'][0],
                      0.08, 1.6, wl['z_range'][1] - wl['z_range'][0],
                      color=_WALL_COLOR, alpha=0.35)

        # 轨迹
        for obj_name, pts in traj_data.items():
            if len(pts) < 2:
                continue
            frac = min(t_phys / t_total, 1.0)
            n_show = max(int(frac * len(pts)), 2)
            show_pts = pts[:n_show]
            xs = [p[0] for p in show_pts]
            ys = [p[1] for p in show_pts]
            zs = [p[2] for p in show_pts]
            ax.plot(xs, ys, zs, color=_TRAIL_COLOR, alpha=0.25, linewidth=1.0)

        # 物体
        for obj_name in obj_names:
            pos_2d = _get_object_position(timeline, t_phys, obj_name, eq_positions)
            if pos_2d is None:
                continue
            pos = _to_3d(pos_2d[0], pos_2d[1])
            if 'cart' in obj_name:
                _draw_box(ax, pos[0]-0.15, pos[1]-0.1, pos[2],
                          0.3, 0.2, 0.15, color=_CART_COLOR, alpha=0.8)
            else:
                ax.scatter([pos[0]], [pos[1]], [pos[2]],
                           s=150, c=_BALL_COLOR, marker='o',
                           depthshade=True, zorder=5)

        phase_name = _get_active_phase_name(timeline, t_phys)
        ax.set_title(f't = {t_phys:.2f} s    {phase_name}',
                     color=_DARK_FG, fontsize=13, pad=8)
        ax.set_xlim(xr); ax.set_ylim(-1.5, 1.5)
        ax.set_zlim(max(zr[0], -0.3), max(zr[1], 0.5))
        ax.view_init(elev=22, azim=-55)
        ax.tick_params(colors='#555', labelsize=7)
        ax.xaxis.pane.fill = False; ax.yaxis.pane.fill = False; ax.zaxis.pane.fill = False
        fig.tight_layout()

        fpath = os.path.join(tmpdir, f'frame_{i:04d}.png')
        fig.savefig(fpath, facecolor=fig.get_facecolor(), bbox_inches='tight', dpi=90)
        plt.close(fig)
        paths.append(fpath)

    return paths
