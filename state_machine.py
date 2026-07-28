"""物理状态机 + 计算日志 —— 跨轮次持久化物理场景

状态机：记录物理世界中"对象是什么"——对象属性、位置、速度等状态快照。
计算日志：记录"我们算了什么"——公式名、输入输出、中间量、依赖链。

核心规则：
- explicit 参数 → 写状态机（世界设定）
- state_machine 参数 → 不重复写
- estimated 参数 → 不写状态机（非用户确认的事实）
- 计算结果中 state_outputs 声明的字段 → persistent=True 时写状态机
- hypothetical 的计算结果 → 仅写计算日志
"""

import copy
import json
from datetime import datetime


# 公式局部结果名 → 世界状态规范字段名。
# 公式可保留领域内常见命名；进入状态机时必须经过这一层。
STATE_FIELD_ALIASES = {
    "final_velocity": "velocity",
    "v_final": "velocity",
}


def canonical_state_field(field: str) -> str:
    """将旧字段或公式局部字段转换为世界状态规范字段。"""
    return STATE_FIELD_ALIASES.get(field, field)


class PhysicsStateMachine:
    """对象化物理状态机

    状态按对象组织：每个对象有名字和一组属性。
    支持场景延续：下次提问时 LLM 可从状态机取参。

    序列化：支持 Gradio State（__getstate__/__setstate__）
    + 手动导入导出（export_state/import_state）
    """

    def __init__(self):
        self._objects = {}      # {object_name: {attr: value}}
        self._history = []     # 操作历史（白箱可追溯）
        self._timeline = None  # Timeline 对象（链式计算后自动构建）

    def snapshot(self) -> dict:
        """返回可用于事务回滚/提交的深拷贝快照。"""
        return {
            "objects": copy.deepcopy(self._objects),
            "history": list(self._history),
            "timeline": copy.deepcopy(self._timeline),
        }

    def restore(self, snapshot: dict):
        """原子替换当前内存状态；调用方应先在副本中完成全部校验。"""
        self._objects = copy.deepcopy(snapshot.get("objects", {}))
        self._history = list(snapshot.get("history", []))
        self._timeline = copy.deepcopy(snapshot.get("timeline"))

    def clone(self) -> "PhysicsStateMachine":
        cloned = PhysicsStateMachine()
        cloned.restore(self.snapshot())
        return cloned

    def get_history(self) -> list[str]:
        """返回迁移和状态写入历史的副本，供审计与测试使用。"""
        return list(self._history)

    # ======================== 序列化（Gradio State）========================

    def __getstate__(self):
        return {"objects": self._objects, "history": self._history,
                "timeline": self._timeline.to_dict() if self._timeline else None}

    def __setstate__(self, d):
        migration_log = []
        self._objects = self._migrate_objects(d.get("objects", {}), migration_log)
        self._history = list(d.get("history", [])) + migration_log
        self._timeline = None  # Timeline 反序列化需重建，此处暂置None

    @staticmethod
    def _migrate_objects(objects: dict, migration_log: list | None = None) -> dict:
        """把 v2 及更早状态迁移到规范字段，同时保留领域专用字段。"""
        migrated = copy.deepcopy(objects) if isinstance(objects, dict) else {}
        for object_id, attrs in migrated.items():
            if not isinstance(attrs, dict):
                continue
            for legacy, canonical in STATE_FIELD_ALIASES.items():
                if legacy in attrs:
                    attrs.setdefault(canonical, attrs[legacy])
                    del attrs[legacy]
                    if migration_log is not None:
                        migration_log.append(
                            f"[字段迁移] {object_id}.{legacy} → {object_id}.{canonical}"
                        )
        return migrated

    # ======================== 核心操作 ========================

    def set_object_attr(self, obj_name: str, attr: str, value, source: str = ""):
        """设置对象的某个属性，记录历史"""
        attr = canonical_state_field(attr)
        if obj_name not in self._objects:
            self._objects[obj_name] = {}

        old = self._objects[obj_name].get(attr)
        self._objects[obj_name][attr] = value

        if old is not None and old != value:
            record = f"{obj_name}.{attr}: {self._fmt(old)} → {self._fmt(value)} (来源: {source})"
        else:
            record = f"{obj_name}.{attr} = {self._fmt(value)} (来源: {source})"
        self._history.append(record)

        if len(self._history) > 200:
            self._history = self._history[-100:]

    def update_from_translation(self, data: dict, persistent: bool = True):
        """从翻译层输出提取参数，写入状态机（兼容旧逻辑，建议用 update_from_scene_objects）

        分流规则（基于 param_sources）：
        - explicit/converted/user_corrected → 写状态机
        - state_machine → 不重复写
        - estimated/missing → 不写

        对象名从 data["object_name"] 取，默认为 "default"。
        """
        if not persistent:
            return

        params = data.get("params", {})
        param_sources = data.get("param_sources", {})
        obj_name = data.get("object_name", "default")

        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, dict):
                continue  # 标签参数不直接写入
            if isinstance(value, str):
                continue

            source_info = param_sources.get(key, {})
            source = source_info.get("source", "unknown")

            # 分流：只有 explicit/converted/user_corrected 才写状态机
            if source in ("explicit", "converted", "user_corrected"):
                self.set_object_attr(obj_name, key, value, source=f"翻译层({source})")

    def update_from_scene_objects(self, scene_objects: dict, persistent: bool = True,
                                  scene_object_sources: dict = None):
        """从翻译层的 scene_objects 字段写入状态机

        scene_objects: {"对象名": {"属性名": 数值, ...}, ...}
        - 即使对象属性为空字典，也会在状态机中创建该对象（对象先存在）
        - 只有 persistent=True 时才写入
        - 属性值必须是数值，跳过 dict/str/None
        """
        if not persistent:
            return

        if not scene_objects or not isinstance(scene_objects, dict):
            return

        for obj_name, attrs in scene_objects.items():
            if not isinstance(attrs, dict):
                continue
            # 确保对象存在于状态机（即使无属性）
            if obj_name not in self._objects:
                self._objects[obj_name] = {}
                self._history.append(f"{obj_name}: 对象创建（场景设定）")

            # 有来源映射时，只允许可审计的事实或程序约定进入持久状态。
            # 未提供映射的旧调用仍保持原行为，避免破坏兼容性。
            object_sources = (
                scene_object_sources.get(obj_name, {})
                if isinstance(scene_object_sources, dict) else None
            )
            for attr, value in attrs.items():
                if value is None:
                    continue
                if isinstance(value, dict):
                    continue
                if isinstance(value, str):
                    continue
                if isinstance(value, (int, float)):
                    if isinstance(object_sources, dict):
                        source_info = object_sources.get(attr, {})
                        source = (
                            source_info.get("source", "unknown")
                            if isinstance(source_info, dict) else "unknown"
                        )
                        if source not in {
                            "explicit", "converted", "user_corrected",
                            "program", "state_machine", "calc_log", "auto_fill",
                        }:
                            continue
                    self.set_object_attr(obj_name, attr, value, source="场景设定")

    def update_from_result(self, formula_name: str, result: dict,
                           state_outputs: list = None, obj_name: str = "default",
                           persistent: bool = True):
        """从公式计算结果提取状态快照字段，写入状态机

        state_outputs: 公式注册时声明的状态快照字段列表。
        只写入 result 中存在且在 state_outputs 中的字段。
        persistent=False 时不写（hypothetical 模式）。

        速度字段互斥清理：写入 vx/vy 时删除旧 velocity，反之亦然。
        """
        if not persistent:
            return

        if not state_outputs:
            return

        # 速度字段互斥：2D分量与1D标量不能共存
        writes_2d = False
        writes_1d = False

        for output_field in state_outputs:
            if output_field in result:
                value = result[output_field]
                if isinstance(value, (int, float)):
                    state_field = canonical_state_field(output_field)
                    mapping_note = (f"; {output_field}→{state_field}"
                                    if state_field != output_field else "")
                    self.set_object_attr(obj_name, state_field, value,
                                         source=f"计算({formula_name}{mapping_note})")
                    if state_field in ("vx", "vy"):
                        writes_2d = True
                    elif state_field == "velocity":
                        writes_1d = True

        # 清理过时字段（仅在实际写入了新字段时才清理）
        if writes_2d and obj_name in self._objects:
            if "velocity" in self._objects[obj_name]:
                old_val = self._objects[obj_name].pop("velocity")
                self._history.append(f"{obj_name}.velocity: 清理（已被 vx/vy 替代，旧值={old_val}）")
        elif writes_1d and obj_name in self._objects:
            for stale in ("vx", "vy"):
                if stale in self._objects[obj_name]:
                    old_val = self._objects[obj_name].pop(stale)
                    self._history.append(f"{obj_name}.{stale}: 清理（已被 velocity 替代，旧值={old_val}）")

    def get(self, obj_name: str, attr: str, default=None):
        """查询对象属性；旧字段名自动映射到规范字段。"""
        attrs = self._objects.get(obj_name, {})
        canonical = canonical_state_field(attr)
        if canonical in attrs:
            return attrs[canonical]
        return default

    def get_object(self, obj_name: str) -> dict:
        """获取某个对象的全部属性（只读副本）"""
        return dict(self._objects.get(obj_name, {}))

    def get_all_objects(self) -> dict:
        """获取所有对象（只读副本）"""
        return {name: dict(attrs) for name, attrs in self._objects.items()}

    def has(self, obj_name: str, attr: str) -> bool:
        """状态机中是否存在某对象的某属性"""
        return attr in self._objects.get(obj_name, {})

    def has_object(self, obj_name: str) -> bool:
        """状态机中是否存在某对象"""
        return obj_name in self._objects

    def get_object_names(self) -> list:
        """获取所有对象名"""
        return list(self._objects.keys())

    # ======================== 时间轴 ========================

    @property
    def timeline(self):
        """获取时间轴（只读）"""
        return self._timeline

    def set_timeline(self, timeline):
        """设置时间轴（由 _run_calculation 调用）"""
        self._timeline = timeline

    # ======================== 清空 ========================

    def clear(self):
        """清空状态机"""
        self._objects.clear()
        self._history.clear()
        self._timeline = None

    # ======================== 导入/导出 ========================

    def export_state(self) -> str:
        """导出状态为JSON字符串"""
        export_data = {
            "objects": self._objects,
            "export_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "version": 3,
        }
        return json.dumps(export_data, ensure_ascii=False, indent=2)

    def import_state(self, json_str: str) -> tuple:
        """从JSON字符串导入状态

        返回 (success, message)
        """
        try:
            data = json.loads(json_str)
        except (json.JSONDecodeError, TypeError) as e:
            return False, f"JSON解析失败: {e}"

        if isinstance(data, dict) and "objects" in data:
            objects = data["objects"]
        elif isinstance(data, dict) and "state" in data:
            # 兼容旧版扁平格式
            objects = {"default": data["state"]}
        elif isinstance(data, dict):
            objects = {"default": data}
        else:
            return False, "JSON格式不正确"

        if not isinstance(objects, dict):
            return False, "状态数据必须是字典"

        migration_log = []
        objects = self._migrate_objects(objects, migration_log)

        # 清空后导入
        self._objects.clear()
        self._history.clear()
        for obj_name, attrs in objects.items():
            if isinstance(attrs, dict):
                self._objects[obj_name] = {
                    k: v for k, v in attrs.items()
                    if isinstance(v, (int, float, bool))
                }

        count = sum(len(attrs) for attrs in self._objects.values())
        self._history.extend(migration_log)
        self._history.append(f"导入状态: {len(self._objects)} 个对象, {count} 个属性")
        return True, f"导入成功，已加载 {len(self._objects)} 个对象, {count} 个规范属性"

    # ======================== 显示 ========================

    def format_display(self) -> str:
        """格式化状态机为可读文本（白箱显示）"""
        if not self._objects:
            return "【状态机】空（无历史计算结果）"

        lines = ["【状态机】当前场景状态："]
        for obj_name, attrs in sorted(self._objects.items()):
            if not attrs:
                continue
            lines.append(f"  [{obj_name}]")
            for attr, value in sorted(attrs.items()):
                lines.append(f"    {attr} = {self._fmt(value)}")

        if self._history:
            lines.append(f"  操作记录: {len(self._history)} 条")

        # 时间轴摘要
        if self._timeline is not None:
            lines.append("")
            lines.append(self._timeline.format_brief())

        return "\n".join(lines)

    def format_for_llm(self) -> str:
        """格式化状态机内容供LLM翻译层参考

        这是LLM唯一"看到"状态机的方式——只读上下文。
        """
        if not self._objects:
            return ""

        lines = ["【当前状态机——已知物理量（可作为参数使用）】"]
        for obj_name, attrs in sorted(self._objects.items()):
            obj_label = obj_name if obj_name != "default" else "场景"
            lines.append(f"  {obj_label}:")
            for attr, value in sorted(attrs.items()):
                lines.append(f"    {attr} = {self._fmt(value)}")
            # 如果有 vx 和 vy，自动展示合速度（程序计算，LLM 只需读数字）
            vx = attrs.get("vx")
            vy = attrs.get("vy")
            if vx is not None and vy is not None and isinstance(vx, (int, float)) and isinstance(vy, (int, float)):
                import math
                speed = math.sqrt(vx**2 + vy**2)
                lines.append(f"    (合速度 speed = {self._fmt(speed)}，由 vx/vy 合成)")

        lines.append("")
        lines.append("状态机使用规则：")
        lines.append("- 如果问题中缺少某个参数，但状态机中有，请直接使用状态机中的值，source标为'state_machine'")
        lines.append("- 翻译层输出增加 object_name 字段，标明本次计算涉及的对象名（如'ball'、'wall'）")
        lines.append("- 如果是新的物理对象，object_name 用合理的英文名（如 ball、car、person）")
        lines.append("- 如果问题涉及多个对象，formulas 数组中每个公式可以有不同的 object_name")
        return "\n".join(lines)

    # ======================== 内部方法 ========================

    @staticmethod
    def _fmt(v) -> str:
        """格式化数值"""
        if isinstance(v, bool):
            return str(v)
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
            return f"{v:.2f}"
        return str(v)


class ComputationLog:
    """计算日志 —— 记录"我们算了什么"

    与状态机分开：状态机管世界状态，计算日志管计算过程。
    每次公式执行后自动记录，白箱可追溯。
    """

    def __init__(self):
        self._entries = []  # [{formula, params_in, result, intent, persistent}]

    def snapshot(self) -> list:
        return copy.deepcopy(self._entries)

    def restore(self, entries: list):
        self._entries = copy.deepcopy(entries)

    def clone(self) -> "ComputationLog":
        cloned = ComputationLog()
        cloned.restore(self.snapshot())
        return cloned

    def __getstate__(self):
        return {"entries": self._entries}

    def __setstate__(self, d):
        self._entries = d.get("entries", [])

    def record(self, formula_name: str, params_in: dict, result: dict,
               intent: str = "solve", persistent: bool = True,
               obj_name: str = "default", state_writes: list[str] = None):
        """记录一次计算

        params_in: 传给公式的输入参数
        result: 公式返回的 result 字段
        intent: 意图（solve/hypothetical/event/setup/query）
        persistent: 本次成功事务是否允许提交状态
        state_writes: 该公式实际写入的世界属性路径
        """
        entry = {
            "formula": formula_name,
            "object": obj_name,
            "params_in": {k: v for k, v in params_in.items()
                          if isinstance(v, (int, float))},
            "result": {k: v for k, v in result.items()
                       if isinstance(v, (int, float, bool))},
            "intent": intent,
            "persistent": persistent,
            "state_writes": list(state_writes or []),
        }
        self._entries.append(entry)

        # 上限
        if len(self._entries) > 100:
            self._entries = self._entries[-50:]

    def get_entries(self) -> list:
        """获取所有记录（只读副本）"""
        return list(self._entries)

    def get_latest(self, n: int = 5) -> list:
        """获取最近n条记录"""
        return self._entries[-n:]

    def clear(self):
        """清空计算日志"""
        self._entries.clear()

    def format_display(self) -> str:
        """格式化计算日志为可读文本"""
        if not self._entries:
            return "【计算日志】空"

        lines = [f"【计算日志】共 {len(self._entries)} 条记录："]
        for i, entry in enumerate(self._entries[-10:], 1):
            intent = entry.get("intent", "?")
            if not entry.get("persistent"):
                state_summary = "状态提交=✗"
            elif entry.get("state_writes"):
                fields = [
                    str(path).rsplit(".", 1)[-1]
                    for path in entry["state_writes"]
                ]
                state_summary = "状态提交=✓ 状态输出=" + ",".join(fields)
            else:
                state_summary = "状态提交=✓ 状态输出=无（仅计算记录）"
            lines.append(
                f"  {i}. [{entry['formula']}] "
                f"对象={entry.get('object', '?')} "
                f"意图={intent} {state_summary}"
            )
        return "\n".join(lines)

    def format_for_llm(self) -> str:
        """格式化计算日志供LLM参考（简要版）"""
        if not self._entries:
            return ""

        recent = self._entries[-3:]
        lines = ["【最近计算记录】"]
        for entry in recent:
            lines.append(
                f"  公式: {entry['formula']}, "
                f"对象: {entry.get('object', '?')}, "
                f"意图: {entry.get('intent', '?')}, "
                f"结果: {entry.get('result', {})}"
            )
        return "\n".join(lines)

    def export_log(self) -> str:
        """导出计算日志为JSON"""
        return json.dumps({"entries": self._entries, "version": 1},
                          ensure_ascii=False, indent=2)
