"""参数解析层 —— 标签查表 → 确定性数值

翻译层只输出分类标签（如 body_class="成年男性", effort="全力"），
本模块负责查表组合，输出确定性数值给公式引擎。

架构位置：翻译层 → 【参数解析层】 → 调度层 → 计算层
"""

from physics_reference import BODY_CLASS, EFFORT_LEVEL, FRICTION, COMMON_MASS


def resolve_params(params, param_sources):
    """将标签参数解析为数值。

    遍历params，遇到dict类型的标签参数则查表解析，数值直接透传。
    null和字符串类型的无效值（如"待计算"）会被过滤掉。
    返回 (resolved_params, resolution_log)
    """
    resolved = {}
    log_lines = []

    # 合法的枚举型字符串值白名单（非数字但公式引擎认可的参数）
    _VALID_ENUM_VALUES = {"elastic", "inelastic", "explosion", "partially", "series", "parallel"}

    for pname, pvalue in params.items():
        # 跳过null/None值
        if pvalue is None:
            continue
        # 处理字符串值
        if isinstance(pvalue, str):
            stripped = pvalue.strip()
            # 跳过占位符
            if stripped in ("待计算", "—", "-", "unknown", "missing", "无", ""):
                continue
            # 只放行已知枚举值（如collision_type="explosion"）
            if stripped in _VALID_ENUM_VALUES:
                resolved[pname] = stripped
            else:
                # 非法字符串（如"U"、"未知"）→ 跳过并记录
                log_lines.append(f"【过滤非法值】{pname}: '{pvalue}' 不是有效数值，已跳过")
            continue
        if isinstance(pvalue, dict):
            value, notes = _resolve_label_param(pname, pvalue)
            if value is not None:
                resolved[pname] = value
                log_lines.append(f"【标签解析】{pname}: {pvalue} → {value}")
                for note in notes:
                    log_lines.append(f"  └ {note}")
            else:
                log_lines.append(f"【标签解析失败】{pname}: {pvalue} — 无法解析，已跳过")
        else:
            resolved[pname] = pvalue

    return resolved, log_lines


def _resolve_label_param(pname, labels):
    """解析单个标签参数，返回 (value, notes) 或 (None, notes)"""

    # ---- applied_force: body_class + effort ----
    if pname == "applied_force":
        return _resolve_force(labels)

    # ---- friction_coeff: surface ----
    if pname == "friction_coeff":
        return _resolve_friction(labels)

    # ---- object_mass / mass: object_type ----
    if pname in ("object_mass", "mass"):
        return _resolve_mass(labels)

    return None, [f"未知标签参数类型: {pname}"]


def _fuzzy_match(table, query):
    """模糊匹配：子串匹配 → 关键词匹配。返回 (data, matched_key) 或 (None, None)"""
    # 1. 子串匹配：query包含key，或key包含query。优先匹配更长的key
    candidates = []
    for key, data in table.items():
        if query in key or key in query:
            candidates.append((key, data, len(key)))
    if candidates:
        candidates.sort(key=lambda x: x[2], reverse=True)
        return candidates[0][1], candidates[0][0]

    # 2. 关键词匹配：拆词后找重叠最多的
    query_words = _split_words(query)
    best_key = None
    best_score = 0
    for key in table:
        key_words = _split_words(key)
        overlap = len(query_words & key_words)
        if overlap > best_score:
            best_score = overlap
            best_key = key

    if best_key and best_score > 0:
        return table[best_key], best_key

    return None, None


def _split_words(text):
    """将中文文本拆为2字词片段集合，用于模糊匹配"""
    words = set()
    # 按2字滑动窗口
    for i in range(len(text) - 1):
        words.add(text[i:i+2])
    # 单字也加
    for ch in text:
        words.add(ch)
    return words


def _resolve_force(labels):
    """解析推力: body_class × effort_level → 力(N)"""
    body = labels.get("body_class", "")
    effort = labels.get("effort", "正常")

    if not body:
        return None, ["缺少 body_class 标签"]

    # 查 body_class（精确→模糊→关键词）
    body_data = BODY_CLASS.get(body)
    body_match = body
    if not body_data:
        body_data, body_match = _fuzzy_match(BODY_CLASS, body)
    if not body_data:
        available = ", ".join(BODY_CLASS.keys())
        return None, [f"参考表中无 '{body}'，可选: {available}"]

    base_force = body_data["base_push_force"]

    # 查 effort_level（精确→模糊→关键词）
    effort_data = EFFORT_LEVEL.get(effort)
    effort_match = effort
    if not effort_data:
        effort_data, effort_match = _fuzzy_match(EFFORT_LEVEL, effort)
    if not effort_data:
        available = ", ".join(EFFORT_LEVEL.keys())
        return None, [f"参考表中无发力程度 '{effort}'，可选: {available}"]

    ratio = effort_data["ratio"]
    force = round(base_force * ratio, 1)

    notes = [
        f"体格类型: {body_match} (典型体重{body_data['mass_typical']}kg, 基准推力{base_force}N)",
        f"发力程度: {effort_match} (系数{ratio})",
        f"推力 = {base_force} × {ratio} = {force}N",
    ]
    return force, notes


def _resolve_friction(labels):
    """解析摩擦系数: surface → 静摩擦系数"""
    surface = labels.get("surface", "")
    if not surface:
        return None, ["缺少 surface 标签"]

    # 精确查
    if surface in FRICTION:
        val = FRICTION[surface]["static"]
        return val, [f"地面材质: {surface}, 静摩擦系数={val}"]

    # 模糊匹配
    data, matched = _fuzzy_match(FRICTION, surface)
    if data:
        return data["static"], [f"地面材质: 匹配到'{matched}', 静摩擦系数={data['static']}"]

    available = ", ".join(FRICTION.keys())
    return None, [f"参考表中无 '{surface}'，可选: {available}"]


def _resolve_mass(labels):
    """解析物体质量: object_type → kg"""
    obj = labels.get("object_type", "")
    if not obj:
        return None, ["缺少 object_type 标签"]

    # 精确查
    if obj in COMMON_MASS:
        val = COMMON_MASS[obj]
        return val, [f"物体类型: {obj}, 典型质量={val}kg"]

    # 模糊匹配
    val, matched = _fuzzy_match(COMMON_MASS, obj)
    if val is not None:
        return val, [f"物体类型: 匹配到'{matched}', 典型质量={val}kg"]

    return None, [f"参考表中无 '{obj}'"]
