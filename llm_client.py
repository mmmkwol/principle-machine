"""LLM客户端 —— 翻译层 + 渲染层

翻译层：自然语言 → 结构化参数JSON（含参数来源、置信度、缺失提示）
渲染层：计算结果 → 自然语言

不确定性被隔离在翻译层，计算层全确定性。
"""

import json
import re
from pathlib import Path

from openai import OpenAI

from formula_engine import get_formula_catalog
from physics_reference import get_reference_text

CONFIG_DIR = Path(__file__).parent / "configs"
CONFIG_FILE = CONFIG_DIR / "models.json"


# ======================== 配置管理 ========================

def _ensure_config_dir():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_all_configs():
    _ensure_config_dir()
    if not CONFIG_FILE.exists():
        return {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}


def save_config(name, base_url, api_key, model, temperature=0.3):
    _ensure_config_dir()
    configs = load_all_configs()
    configs[name] = {
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "temperature": temperature,
    }
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(configs, f, ensure_ascii=False, indent=2)


def delete_config(name):
    configs = load_all_configs()
    if name in configs:
        del configs[name]
        _ensure_config_dir()
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(configs, f, ensure_ascii=False, indent=2)
        return True
    return False


def list_config_names():
    return list(load_all_configs().keys())


def get_config(name):
    configs = load_all_configs()
    return configs.get(name)


# ======================== LLM 调用 ========================

def _create_client(base_url, api_key):
    return OpenAI(base_url=base_url, api_key=api_key)


def test_connection(base_url, api_key, model):
    try:
        client = _create_client(base_url, api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "你好，请回复'连接成功'"}],
            max_tokens=20,
            timeout=30,
        )
        reply = resp.choices[0].message.content.strip()
        return True, f"连接成功！模型回复：{reply}"
    except Exception as e:
        return False, f"连接失败：{e}"


def _extract_json(text):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            pass

    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end != -1:
        try:
            return json.loads(text[brace_start:brace_end + 1])
        except json.JSONDecodeError:
            pass

    return None


TRANSLATION_SYSTEM_PROMPT = """你是一个物理问题分析助手。你的唯一任务是：将用户的自然语言物理问题**翻译**成结构化参数。计算交给程序层做。

可用公式列表：

{catalog}

{reference}

请分析用户的问题，选择最合适的公式，并提取所有参数。

【公式选择规则——优先级最高】
- 涉及"坡/斜面/上坡/下坡/倾斜" → inclined_plane（不要用can_push！）
- 水平面上的推力vs摩擦力判断 → can_push（仅水平面！）
- 涉及"水平扔/平抛" → projectile_horizontal
- 涉及"斜着扔/斜抛/抛射角" → projectile_angled
- 纯下落无初速度 → free_fall
- 浮力/浮沉/在水中 → buoyancy
- 涉及"圆周/旋转/转弯/向心力/角速度/周期/转速" → circular_motion
- 涉及"弹簧/弹力/形变/伸长/压缩/弹簧秤/k值" → hooke_law
- 涉及"弹簧发射/弹簧枪/弹射/弹簧弹出/压缩弹簧释放/蹦床弹射/弹簧弹丸/弹簧弹出速度" → spring_launch（弹簧发射求速度，不是hooke_law！）
- 涉及"万有引力/行星/卫星/轨道/宇宙速度/天体" → universal_gravitation
- 涉及"单摆/钟摆/秋千/摆动/摆长" → simple_pendulum（不是弹簧！）
- 涉及"能量转化/动能变势能/机械能守恒/从某高度滑下求速度" → work_energy
  注意：如果有摩擦（给了μ和斜面/距离），传 friction_coeff + slope_angle + distance 参数，不要传 friction_work=null！公式会内部计算摩擦做功
  注意：已知阻力大小求位移（如已知沙地阻力求坑深），传 resistance_force 参数，不传 height2 和 distance
- 涉及"碰撞/撞击/弹性碰撞/非弹性碰撞/追尾/台球" → collision
- 涉及"爆炸/炸裂/碎片/爆竹/烟花弹/分裂/一分为二" → collision（collision_type必须填"explosion"！这是爆炸，不是弹性碰撞）
- 涉及"压强/压力/受力面积/承压/履带/针尖压强" → pressure
- 涉及"功率/做功快慢/马力/电机功率/爬楼功率/千瓦" → power
- 涉及"杠杆/跷跷板/撬棍/力矩/撬动/省力/天平/杆秤" → lever_torque
- 涉及"密度/质量体积/判断材质/ρ=m/V" → density
- 涉及"比热容/吸热/放热/升温/降温/热量/Q=cmΔT" → heat_capacity
- 涉及"理想气体/气态方程/PV=nRT/等温/等压/气体膨胀" → ideal_gas
- 涉及"库仑力/点电荷/静电力/静电引力/静电斥力" → coulomb_law
- 涉及"欧姆定律/电压电流电阻/U=IR/求电流/求电压/求电阻" → ohm_law
- 涉及"电功率/用电功率/P=UI/千瓦时/度电/耗电量/瓦特" → electric_power
- 涉及"电容储能/电容器能量/平行板电容器/W=½CU²/电容充电/Q=CV" → capacitor_energy（不是electric_power！）
- 涉及"串联/并联/等效电阻/总电阻/电路组合/混联" → circuit_resistance
- 涉及"弹簧振子/简谐运动/振动周期/弹簧振动/T=2π√(m/k)" → shm_period（弹簧振子！单摆用simple_pendulum）
- 先看每个公式的"适用"和"⚠注意"字段，它们是最直接的指引

【核心规则——绝对禁止】
- 禁止在analysis或任何字段中进行数值计算！不要写"f_max=2940N"、"结果=xxx"这类内容
- 禁止预判结论！analysis只写你选择了什么公式、为什么选择、参数是怎么提取的
- 你的职责是翻译和分类选择，不是推理和计算。算错了反而误导用户

【公式选择补充规则】
- 优先选一个公式覆盖用户问题。很多公式本身就能算出多个结果（如平抛公式同时给出射程和落地速度）
- 不要因为用户问了两个子问题就选两个公式！先看一个公式能否同时回答
- 如果确实需要多个公式，在formulas数组中按执行顺序列出
- 系统支持有限的链式传参：程序只会从已提交状态或前序公式的声明式 state_outputs 补全明确缺失值；不能依赖LLM自造中间结果
- 每个公式仍应尽量填写所有已知参数；无法确定且期望程序补全的参数必须传null，并标明来源

【关于输出参数——不要标为missing】
- 很多公式的参数既可以作为输入也可以作为输出（如动量冲量中的force，给出m/v0/vf/t就能算出F）
- 只有用户没提供、且公式也无法自动推算的参数才标missing
- 不要把公式的计算结果（待求量）标为missing！程序会自己算

【标签参数规则——最重要】
以下参数不要直接填数字，而是填分类标签，由程序查表得到数值：

1. applied_force（推力）→ 必须填标签：{{"body_class": "体格标签", "effort": "发力程度标签"}}
   - body_class 从参考表"人体体格分类"中选：幼童/儿童/少年/青年男性/青年女性/中年男性/中年女性/老年男性/老年女性
   - effort 从参考表"发力程度"中选：轻推/正常/用力/全力
   - 例：用户说"成年男性全力推"→ applied_force = {{"body_class": "中年男性", "effort": "全力"}}
   - 例：用户说"小明（小学生）用力推"→ applied_force = {{"body_class": "儿童", "effort": "用力"}}

2. friction_coeff（摩擦系数）→ 优先填标签：{{"surface": "地面材质标签"}}
   - surface 从参考表"地面材质"中选，如：冰面/木地板/混凝土/水泥地/橡胶地面...
   - 例：用户说"水泥地"→ friction_coeff = {{"surface": "水泥地"}}
   - 如果用户直接给了数值（如"摩擦系数0.3"），也可以直接填数字

3. object_mass（物体质量）→ 如果用户只说了物体没说质量，填标签：{{"object_type": "物品标签"}}
   - object_type 从参考表"常见物体质量"中选
   - 例：用户说"推冰箱"→ object_mass = {{"object_type": "冰箱"}}
   - 如果用户给了明确数值，直接填数字

其他参数（angle、velocity、height、gravity等）直接填数字。

【必须遵守的规则】
- 如果用户使用非国际单位（如"斤"），请换算为国际单位（1斤=0.5kg，1吨=1000kg，1公里=1000m，1厘米=0.01m）
- 角度参数使用度（°），程序内部会转换为弧度
- 如果问题不能匹配任何公式，formula设为null并在analysis中说明

对每个参数标注来源：
- explicit: 用户明确给出
- converted: 用户给出但经过单位换算
- estimated: 用户**提到了**相关描述，但没给精确值，需要从参考表选标签或推断
- missing: 用户**没提到**这个方面，没有任何线索，不应凭空编造

【核心规则：没提到的就是不存在的】
判断estimated还是missing，看用户是否提到了相关描述：
✅ estimated — 用户提到了，只是没给精确值：
  - "小明推" → 提到了人 → applied_force可estimated（选body_class+effort）
  - "水泥地上" → 提到了地面 → friction_coeff可estimated（选surface）
  - "比较瘦弱" → 提到了体型 → body_class可选偏弱的
  - "上坡" → 提到了坡 → angle可estimated（但confidence要低，0.3-0.4）
❌ missing — 用户完全没提到这个方面：
  - "把箱子推上坡" → 没提谁推 → applied_force标missing，不要替用户假设"青年男性"
  - "把箱子推上坡" → 没提什么地面 → friction_coeff标missing，不要假设"木地板"
  - "推箱子" → 没提坡度 → angle标missing，不要假设10度
  - "推箱子" → 没提箱子里装了什么 → mass标missing，不要假设空箱子
禁止凭空编造用户没提到的场景细节！宁可多问，不要瞎猜。

【多候选协议——LLM没有最终模型选择权】
- 语义明确时仍输出下方单候选格式，不要为了凑数制造候选
- 只有确实存在两种或三种互斥解释时，输出 candidates 数组（最多3个）
- candidates 中每项是一种完整解释；formulas 数组仍表示同一解释内的顺序公式链，不能把链式步骤拆成候选
- 你只能给出 candidate_id、label、reason 和结构化参数，不得在候选间裁决胜负
- 程序会逐个检查IR、前置条件、对象类型、已知量和沙盒计算；只有唯一合法解释才自动执行

多候选格式：
{{
  "ir_version": "yuanli.ir/v0",
  "candidates": [
    {{
      "candidate_id": "c1", "label": "解释名称",
      "reason": "这项解释对应了用户话语中的什么语义",
      "formula": "公式名称", "params": {{...}},
      "param_sources": {{...}}, "object_name": "对象名"
    }},
    {{
      "candidate_id": "c2", "label": "另一互斥解释",
      "reason": "候选理由", "formula": "另一公式名称",
      "params": {{...}}, "param_sources": {{...}}, "object_name": "对象名"
    }}
  ],
  "intent": "solve|hypothetical|event|setup|query", "persistent": true或false,
  "scene_objects": {{...}}, "object_types": {{...}}, "relations": [],
  "analysis": "仅说明歧义来源，不得替程序或用户作最终选择", "assumptions": []
}}

请严格以JSON格式输出：
{{
  "ir_version": "yuanli.ir/v0",
  "formula": "公式名称",
  "params": {{
    "参数名": 数值或标签dict,
    ...
  }},
  "param_sources": {{
    "参数名": {{
      "source": "explicit|converted|estimated|missing|state_machine|calc_log",
      "note": "说明这个值/标签怎么来的",
      "confidence": 1.0
    }}
  }},
  "missing_params": [
    {{"name": "参数名", "description": "参数说明", "suggested_values": "参考值或建议范围"}}
  ],
  "intent": "solve|hypothetical|event|setup|query|simulate",
  "persistent": true或false,
  "simulation": {{"dt": 0.01, "duration": 需要模拟的秒数, "formula_index": 0, "auto_run": false}} 或 null,
  "object_name": "计算结果归属的对象英文名",
  "scene_objects": {{
    "对象英文名": {{"属性名": 数值, ...}},
    ...
  }},
  "scene_object_sources": {{
    "对象英文名": {{
      "属性名": {{
        "source": "explicit|converted|estimated|state_machine|calc_log",
        "note": "该场景属性从哪里来",
        "confidence": 1.0
      }}
    }}
  }},
  "analysis": "简要说明：选了什么公式、为什么选这个、参数从哪里提取的。禁止包含任何数值计算过程和结论预判。",
  "assumptions": ["假设列表"]
}}

confidence规则：
- explicit/converted: 1.0
- estimated: 0.3~0.8，视推断可靠程度
- missing: 不填confidence

如果需要多个公式依次计算，使用：
{{
  "ir_version": "yuanli.ir/v0",
  "formulas": [
    {{"formula": "公式名称1", "params": {{...}}, "param_sources": {{...}}, "object_name": "对象名"}},
    ...
  ],
  "missing_params": [...],
  "intent": "solve|hypothetical|event|setup|query|simulate",
  "persistent": true或false,
  "simulation": {{"dt": 0.01, "duration": 需要模拟的秒数, "formula_index": 0, "auto_run": false}} 或 null,
  "scene_objects": {{
    "对象英文名": {{"属性名": 数值, ...}},
    ...
  }},
  "scene_object_sources": {{
    "对象英文名": {{"属性名": {{"source": "explicit", "note": "来源说明", "confidence": 1.0}}}}
  }},
  "analysis": "...",
  "assumptions": [...]
}}

【IR兼容字段】
- 顶层 ir_version 固定输出 "yuanli.ir/v0"；程序会确定性迁移为正式的 yuanli.ir/v1
- 可以输出 object_types：{{"ball":"rigid_body","ground":"surface"}}；不确定时省略，由程序按对象名保守推断
- 可以输出 relations 数组：{{"type":"on","subject":"ball","object":"table"}}；type仅可用 on/inside/contains/connected_to/attached_to/touching/supported_by/part_of/near/above/below
- 关系两端必须出现在 scene_objects 中，禁止创造未提及对象

【再次强调】你是翻译员+分类器，不是计算器。只负责：理解语义→选公式→选标签/提参数。数值由程序查表和计算完成。

【状态机规则——场景延续】
如果用户问题前附带了"【当前状态机——已知物理量】"上下文，说明这是一个延续场景：
- 状态机中的物理量是之前计算的结果，可以直接作为参数使用
- 用户可能只说"继续"、"然后呢"、"撞墙后呢"等，你需要从状态机推断下一步该用什么公式
- 从状态机取用的参数，source标为"state_machine"，confidence标为1.0
- 状态机的值是确定性的（程序计算的），比estimated更可靠
- 如果用户问题中的参数与状态机冲突，以用户本次输入为准

【计算日志——历史计算结果】
如果问题前附带了"【最近计算记录】"上下文，这是之前公式计算的结果摘要：
- 计算日志中的数值是确定性计算结果，可以作为已知参数使用
- 例如：之前算出 average_resistance_force=505，本次求位移时可将其作为 resistance_force 参数传入
- source标为"calc_log"，confidence标为1.0

【速度字段使用规则——重要】
状态机中速度可能以两种形式存在，不要混用：
- 1D运动后：只有 velocity（标量，含正负方向）
- 2D运动后：有 vx + vy（分量），状态机会自动展示合速度 speed
- 需要合速度时，直接用状态机展示的 speed 值作为参数传入
- 不要直接拿 vx 当合速度用！vx 只是水平分量

【意图与持久化规则——必须填写】
每次输出必须包含 intent 和 persistent 字段：

intent（意图分类）：
- solve: 用户以已知条件+求解目标的方式提问。"求/计算/是多少/已知…求…"。"假设无空气阻力"等简化条件仍是 solve
- hypothetical: 用户在做条件推演，世界并未实际进入此状态。"如果/要是/假设…然后/会不会/能否"
- event: 用户叙述已发生的事件或状态变化。完成态"了"（"撞了/移动了/落到了"）
- setup: 用户在描述场景、建立世界，没有求解目标。"墙在10米处/地面摩擦系数0.3"
- query: 用户询问当前状态，无需计算。"球现在在哪/当前速度多少"
- simulate: 用户明确要求持续模拟、逐步推进或运行一段时间。"模拟接下来5秒/逐步推进到落地/开始持续演化"

persistent（是否写入状态机）：
- solve → true（计算结果更新世界状态）
- hypothetical → false（假设推演不改变世界）
- event → true（事件已发生，世界已变）
- setup → true（场景设定是世界事实）
- query → false（只是查看，不改变状态）
- simulate → false（先建立隔离模拟会话；只有用户明确提交后才改变真实状态）

simulation（仅 intent=simulate 时填写）：
- dt：固定时间步。用户未指定时填0.01；这是程序配置，不是物理事实
- duration：用户明确要求的模拟时长；若是“推进到落地”等自然终止事件可省略
- formula_index：要持续模拟 formulas 中第几个公式，从0开始，默认0
- auto_run：固定为false。LLM无权自动推进或提交模拟
- 非simulate意图填null或省略

object_name（对象名）：
- 用合理的英文标识本次计算结果归属的物理对象
- 例如：ball、car、person、box、spring、wall
- 如果没有明确对象，用"default"
- 多个对象时，每个公式可以有不同的 object_name

scene_objects（场景对象）——必须填写：
- 列出用户问题中提到的所有物理对象，每个对象下挂属于它的属性
- 即使某对象未被赋予任何属性，也要列出（空字典{{}}），表示该对象存在于场景中
- 属性来源：用户明确给出的数值或简短标签（explicit/converted），不填estimated的值
- 常见对象名：ball、car、person、box、slope、wall、ground、spring、rope、pendulum、earth、moon
- 常见属性分类：
  • 运动体（ball/car/person）：mass、velocity、acceleration、position
  • 环境（slope/wall/ground）：angle、height、length、friction_coeff、position
  • 弹性体（spring）：spring_constant、compression、natural_length
- 例1："小球从斜面滑下"→ {{"ball": {{"mass": 0.5}}, "slope": {{"height": 2, "angle": 30}}}}
- 例2："往墙上扔球"→ {{"ball": {{"mass": 0.5, "velocity": 20}}, "wall": {{}}}}
- 例3："推箱子"→ {{"box": {{"mass": 100}}, "person": {{"body_class": "青年男性", "effort": "用力"}}, "ground": {{"friction_coeff": 0.3}}}}
- scene_objects 中允许数值和简短字符串标签；方向可写成 direction: "right" 等标签
- 二维/三维位置和速度必须拆成 position_x、position_y、position_z 与 vx、vy、vz，不要输出嵌套向量字典
- 不要把带单位数值写成 {{"value": 10, "unit": "m/s"}} 结构；数值保持标量，单位由程序按属性名确定
- 公式所需的标签参数仍必须放在 params 中；scene_objects 中的标签只用于记录明确场景事实
- scene_object_sources 必须与 scene_objects 的对象和属性对应；不得把模型补出的坐标原点、
  地面零点或其他假设标为 explicit。用户没有明确给出且不能由程序规则确定的属性应省略
""" 


RENDERING_SYSTEM_PROMPT = """你是一个物理判定结果渲染助手。你会收到公式引擎的确定性计算结果，请将其翻译为清晰、生动、易懂的自然语言。

【绝对禁止——核心规则】
- 禁止编造任何数值！你输出的每一个数字都必须来自"完整计算过程"或"详细结果"中的原始数据
- 如果你想引用某个中间量（如沿斜面分力、摩擦力），必须从"完整计算过程"中找到对应数值，不得凭记忆或推理给出
- 如果你找不到某个数值，就不要提它，绝不可自己估算

要求：
1. 用通俗语言解释计算结论
2. 适当补充物理直觉（为什么是这个结果），但引用的数字必须与计算过程完全一致
3. 如果有假设条件或估计值（标有⚠），提醒用户这些是估计值，实际结果可能不同
4. 语气自然、简洁，不要过度修饰
5. 禁止自行做任何换算或生活化数值比较。只有输入中的“程序化直观参照”已经给出某项换算时，才可以原样复述；没有给出就不比较
6. 不得根据常识补充步行速度、楼层高度、吨力等新数字
"""


def translate(question, base_url, api_key, model, temperature=0.3, supplement="", state_context=""):
    """翻译层：自然语言 → 结构化参数

    supplement: 用户补充的参数信息，会追加到问题后
    state_context: 状态机上下文文本（由程序生成，LLM只读）
    返回 (success, data_or_error_message)
    """
    try:
        client = _create_client(base_url, api_key)
        catalog = get_formula_catalog()
        reference = get_reference_text()
        system_prompt = TRANSLATION_SYSTEM_PROMPT.format(catalog=catalog, reference=reference)

        user_content = question

        # 状态机上下文（程序主导，LLM只读）
        if state_context and state_context.strip():
            user_content = f"{state_context}\n\n{user_content}"

        if supplement and supplement.strip():
            user_content += f"\n\n【用户补充信息】：{supplement.strip()}\n【重要】用户补充了新信息，请重新审视公式选择是否正确！不要惯性沿用之前的公式，根据补充后的完整信息重新判断。"

        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=temperature,
            timeout=90,
        )

        raw = resp.choices[0].message.content.strip()
        parsed = _extract_json(raw)

        if parsed is None:
            return False, f"LLM输出无法解析为JSON，原始回复：\n{raw}"

        return True, parsed

    except Exception as e:
        return False, f"翻译层调用失败：{e}"


def render(calc_summary, base_url, api_key, model, temperature=0.3, assumptions=None):
    """渲染层：计算结果 → 自然语言

    返回 (success, rendered_text_or_error_message)
    """
    try:
        client = _create_client(base_url, api_key)

        user_msg = f"计算过程与结果：\n{calc_summary}"
        if assumptions:
            user_msg += f"\n\n注意：以下参数为估计值，结果可能受影响：\n" + "\n".join(f"  ⚠ {a}" for a in assumptions)

        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": RENDERING_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            temperature=temperature,
            timeout=90,
        )

        rendered = resp.choices[0].message.content.strip()
        return True, rendered

    except Exception as e:
        return False, f"渲染层调用失败：{e}"


def format_translation_display(data):
    """格式化程序执行适配数据：关键信息前置+视觉标签，分析文本后置

    布局：
    ━━ 决策摘要 ━━  公式|意图|persistent|对象
    ━━ 参数速览 ━━  参数名=值 + 来源标签（一眼扫完）
    ── 分析 ──      LLM的分析文本（可跳过）
    ── 假设 ──      假设条件
    ── 执行适配 JSON ──  经过候选裁决、正式 IR 迁移后的执行数据
    """
    lines = []

    # ━━ 决策摘要 ━━
    lines.append("━━ 决策摘要 ━━")

    # 公式
    if "formulas" in data:
        formula_names = [f.get('formula', '?') for f in data["formulas"]]
        lines.append(f"公式: {' → '.join(formula_names)}")
    elif "formula" in data:
        lines.append(f"公式: {data['formula']}")

    # 意图/persistent/对象（可能被后续覆盖，这里先放LLM原始输出）
    intent = data.get("intent", "?")
    persistent = data.get("persistent", "?")
    obj_name = data.get("object_name", "default")
    scene_objs = list(data.get("scene_objects", {}).keys()) if data.get("scene_objects") else [obj_name]
    lines.append(f"意图: {intent} | 持久: {'是' if persistent else '否'} | 对象: {', '.join(scene_objs)}")

    # ━━ 参数速览 ━━
    param_sources = data.get("param_sources", {})
    params = data.get("params", {})
    if param_sources:
        lines.append("")
        lines.append("━━ 参数速览 ━━")
        for pname, psrc in param_sources.items():
            source = psrc.get("source", "unknown")
            note = psrc.get("note", "")
            confidence = psrc.get("confidence", "")
            value = params.get(pname, "?")

            # 标签参数显示为标签文字而非dict
            if isinstance(value, dict):
                value_str = " | ".join(f"{k}={v}" for k, v in value.items())
            else:
                value_str = str(value)

            # 来源标签：一行一个参数，左对齐，标签在最前面
            if source in {"explicit", "user_corrected"}:
                tag = "✅"
            elif source == "state_machine":
                tag = "🔵"
            elif source == "calc_log":
                tag = "📋"
            elif source == "converted":
                tag = "🔄"
            elif source == "estimated":
                tag = f"⚠️c={confidence}"
            elif source == "missing":
                tag = "❌"
            elif source == "auto_fill":
                tag = "🔧"
            else:
                tag = "❓"

            # 对齐：参数名12字符宽
            lines.append(f"  {tag}  {pname:<14s} = {value_str}  — {note}")

    # 缺失参数
    missing = data.get("missing_params", [])
    if missing:
        lines.append("")
        lines.append("❓ 缺失参数（需要补充）：")
        for mp in missing:
            lines.append(f"  • {mp.get('name', '?')}({mp.get('description', '')}) — 建议值: {mp.get('suggested_values', '无')}")

    # ── 分析 ──（可跳过的长文本）
    if data.get("analysis"):
        lines.append("")
        lines.append("── 分析 ──")
        lines.append(data["analysis"])
    if data.get("assumptions"):
        lines.append("")
        lines.append("── 假设 ──")
        for a in data["assumptions"]:
            lines.append(f"  • {a}")

    # 内部保存的模型原始翻译由独立证据区展示，避免递归嵌套和误标。
    display_data = {
        key: value for key, value in data.items()
        if key != "_raw_translation"
    }

    # ── 执行适配 JSON ──
    lines.append("")
    lines.append("── 执行适配 JSON（含正式 IR） ──")
    lines.append(json.dumps(display_data, ensure_ascii=False, indent=2))

    return "\n".join(lines)


def format_raw_translation_json(data):
    """展示 translate() 解析出的、任何程序规范化之前的 LLM JSON。"""
    return (
        "── LLM 翻译 JSON（程序规范化前） ──\n"
        + json.dumps(data, ensure_ascii=False, indent=2)
    )


def get_estimated_params(data):
    """提取估计值参数列表，用于渲染层提示"""
    estimated = []
    param_sources = data.get("param_sources", {})
    for pname, psrc in param_sources.items():
        if psrc.get("source") == "estimated":
            conf = psrc.get("confidence", "?")
            note = psrc.get("note", "")
            estimated.append(f"{pname} (confidence={conf}, {note})")
    return estimated


def has_missing_params(data):
    """判断是否有缺失参数"""
    missing = data.get("missing_params", [])
    if missing:
        return True
    # 也检查param_sources中是否有missing
    param_sources = data.get("param_sources", {})
    for psrc in param_sources.values():
        if psrc.get("source") == "missing":
            return True
    return False


def format_missing_prompt(data):
    """生成缺失参数的用户提示文本"""
    missing = data.get("missing_params", [])
    lines = ["以下参数缺失，请在下方「补充参数」栏中填写：", ""]
    entries = {}

    # 从param_sources中找missing
    param_sources = data.get("param_sources", {})
    for pname, psrc in param_sources.items():
        if psrc.get("source") == "missing":
            entries[pname] = {
                "description": "",
                "note": psrc.get("note", "未知参数"),
                "suggested": "",
            }

    # 从missing_params列表
    for mp in missing:
        name = mp.get("name", "")
        if not name:
            continue
        entry = entries.setdefault(name, {
            "description": "", "note": "", "suggested": "",
        })
        entry["description"] = mp.get("description", "") or entry["description"]
        entry["suggested"] = mp.get("suggested_values", "") or entry["suggested"]

    for name, details in entries.items():
        line = f"• {name}"
        if details["description"]:
            line += f"（{details['description']}）"
        if details["note"]:
            line += f"：{details['note']}"
        if details["suggested"]:
            line += f"；参考：{details['suggested']}"
        lines.append(line)

    lines.append("")
    first_name = next(iter(entries), "参数名")
    lines.append(f"填写格式示例：{first_name}: <请提供的值>")

    return "\n".join(lines)
