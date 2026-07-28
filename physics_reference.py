"""常识物理参数参考库

分类轴设计：穷举分类维度，而非穷举角色实例。
LLM只选标签，程序层查表组合出数值。

核心轴：
  - BODY_CLASS: 年龄段×性别 → 基准推力
  - EFFORT_LEVEL: 发力程度 → 系数
  - FRICTION: 地面材质 → 摩擦系数
  - COMMON_MASS: 物品类型 → 典型质量
"""

# 人体分类轴1: 体格类型 → 基准推力(正常发力时的推力，单位N)
# 推力 = base_push_force × effort_ratio
BODY_CLASS = {
    "幼童":   {"age_range": "3-6岁",   "mass_typical": 15, "base_push_force": 80},
    "儿童":   {"age_range": "7-12岁",  "mass_typical": 30, "base_push_force": 180},
    "少年":   {"age_range": "13-17岁", "mass_typical": 50, "base_push_force": 380},
    "青年男性": {"age_range": "18-35岁", "mass_typical": 70, "base_push_force": 700},
    "青年女性": {"age_range": "18-35岁", "mass_typical": 55, "base_push_force": 520},
    "中年男性": {"age_range": "36-55岁", "mass_typical": 75, "base_push_force": 800},
    "中年女性": {"age_range": "36-55岁", "mass_typical": 60, "base_push_force": 550},
    "老年男性": {"age_range": "56岁以上", "mass_typical": 68, "base_push_force": 520},
    "老年女性": {"age_range": "56岁以上", "mass_typical": 55, "base_push_force": 350},
}

# 人体分类轴2: 发力程度 → 推力系数
# 实际推力 = base_push_force × ratio
EFFORT_LEVEL = {
    "轻推": {"ratio": 0.4, "note": "随手推，不大用力"},
    "正常": {"ratio": 1.0, "note": "正常力度推动"},
    "用力": {"ratio": 1.3, "note": "明显用力但没到极限"},
    "全力": {"ratio": 1.7, "note": "竭尽全力"},
}

# 摩擦系数
FRICTION = {
    "冰面": {"static": 0.03, "kinetic": 0.02, "note": "冰刀与冰面"},
    "雪地": {"static": 0.1, "kinetic": 0.08},
    "蜡面": {"static": 0.05, "kinetic": 0.04},
    "湿沥青": {"static": 0.35, "kinetic": 0.25},
    "干沥青": {"static": 0.6, "kinetic": 0.5},
    "木地板": {"static": 0.4, "kinetic": 0.3},
    "瓷砖": {"static": 0.4, "kinetic": 0.3},
    "混凝土": {"static": 0.6, "kinetic": 0.5},
    "水泥地": {"static": 0.6, "kinetic": 0.5},
    "橡胶地面": {"static": 0.7, "kinetic": 0.6},
    "皮革": {"static": 0.5, "kinetic": 0.4},
    "钢铁-钢铁": {"static": 0.74, "kinetic": 0.57},
    "钢铁-钢铁(润滑)": {"static": 0.15, "kinetic": 0.09},
    "铜-钢铁": {"static": 0.53, "kinetic": 0.36},
    "木头-木头": {"static": 0.5, "kinetic": 0.3},
    "绳子-木头": {"static": 0.5, "kinetic": 0.3},
    "轮胎-干路面": {"static": 0.7, "kinetic": 0.6},
    "轮胎-湿路面": {"static": 0.4, "kinetic": 0.3},
    "轮胎-雪地": {"static": 0.2, "kinetic": 0.15},
}

# 物质密度 (kg/m³)
DENSITY = {
    "空气(20°C)": 1.2,
    "木材(松木)": 500,
    "木材(橡木)": 700,
    "冰": 917,
    "水(4°C)": 1000,
    "海水": 1025,
    "牛奶": 1030,
    "砖": 1800,
    "混凝土": 2400,
    "玻璃": 2500,
    "铝": 2700,
    "钢铁": 7850,
    "铜": 8960,
    "铅": 11340,
    "水银": 13600,
    "金": 19320,
}

# 常见物体质量 (kg)
COMMON_MASS = {
    "篮球": 0.6,
    "足球": 0.43,
    "台球": 0.17,
    "自行车": 15,
    "电动车": 50,
    "小汽车": 1500,
    "大卡车": 10000,
    "冰箱": 70,
    "洗衣机": 60,
    "电视机": 20,
    "书": 0.5,
    "手机": 0.18,
    "椅子": 5,
    "桌子": 20,
    "门": 25,
    "沙发": 50,
    "箱子(空)": 5,
    "箱子(装满书)": 30,
    "沙袋": 50,
    "石头(拳头大)": 2,
    "砖头": 2.5,
}

# 重力加速度
GRAVITY = {
    "地球标准": 9.8,
    "地球赤道": 9.78,
    "地球极地": 9.83,
    "月球": 1.62,
    "火星": 3.72,
    "木星": 24.79,
}

# 常见速度 (m/s)
COMMON_VELOCITY = {
    "步行": 1.4,
    "慢跑": 3,
    "快跑": 7,
    "自行车": 5,
    "电动车": 8,
    "城市开车": 14,
    "高速公路": 30,
    "高铁": 83,
    "飞机": 250,
    "声音(空气中)": 340,
}

# 常见高度 (m)
COMMON_HEIGHT = {
    "桌子": 0.75,
    "门": 2.0,
    "一层楼": 3.0,
    "篮球框": 3.05,
    "十层楼": 30,
    "东方明珠": 468,
}

# 常见弹簧劲度系数 (N/m)
SPRING_CONSTANT = {
    "橡皮筋": 10,
    "弹簧秤(小)": 50,
    "弹簧秤(大)": 100,
    "床垫弹簧": 200,
    "汽车悬挂弹簧": 20000,
    "蹦床": 5000,
    "拉力器弹簧": 400,
    "圆珠笔弹簧": 100,
    "门用弹簧": 500,
    "蹦极绳": 80,
}

# 常见圆周运动半径 (m)
COMMON_RADIUS = {
    "旋转木马": 5,
    "摩天轮": 50,
    "过山车弯道": 20,
    "汽车转弯": 15,
    "自行车转弯": 3,
    "跑步弯道": 30,
    "甩干机": 0.25,
    "离心机": 0.1,
}

# 天体质量 (kg)
CELESTIAL_MASS = {
    "月球": 7.342e22,
    "地球": 5.972e24,
    "火星": 6.417e23,
    "木星": 1.898e27,
    "太阳": 1.989e30,
}

# 天体半径 (m)
CELESTIAL_RADIUS = {
    "月球": 1.737e6,
    "地球": 6.371e6,
    "火星": 3.390e6,
    "木星": 6.991e7,
    "太阳": 6.957e8,
}

# 常见轨道高度 (m)
ORBIT_ALTITUDE = {
    "国际空间站": 408000,
    "地球同步轨道": 35786000,
    "GPS卫星": 20200000,
    "月球轨道(绕地)": 384400000,
}

# 常见摆长 (m)
COMMON_PENDULUM_LENGTH = {
    "爷爷钟": 1.0,
    "挂钟": 0.25,
    "秋千": 2.5,
    "吊灯": 1.5,
}

# 常见压强 (Pa)
COMMON_PRESSURE = {
    "标准大气压": 101325,
    "人站立对地面": 15000,
    "高跟鞋对地面": 3000000,
    "履带式坦克对地面": 100000,
    "冰面承压极限": 100000,
    "汽车轮胎": 250000,
    "深海1000米": 1e7,
    "针尖": 1e9,
}

# 常见功率 (W)
COMMON_POWER = {
    "人步行": 75,
    "LED灯泡": 10,
    "白炽灯泡": 60,
    "台式电脑": 300,
    "家用电暖器": 2000,
    "家用空调": 3000,
    "小汽车(100PS)": 73550,
    "高铁": 8.8e6,
}

# 常见比热容 J/(kg·°C)
SPECIFIC_HEAT = {
    "水": 4200,
    "冰": 2100,
    "水银": 140,
    "铝": 900,
    "铜": 390,
    "铁/钢": 460,
    "铅": 130,
    "银": 240,
    "空气(定压)": 1000,
    "空气(定容)": 718,
    "沙石": 920,
    "木材": 2400,
    "玻璃": 840,
    "混凝土": 880,
}

# 常见电学参数
COMMON_VOLTAGE = {
    "干电池": 1.5,
    "USB": 5,
    "汽车电瓶": 12,
    "家用插座(中国)": 220,
    "家用插座(美国)": 110,
    "高压输电": 110000,
    "特高压输电": 800000,
}

COMMON_RESISTANCE = {
    "人体(干燥)": 10000,
    "人体(潮湿)": 1000,
    "铜导线(1m,1mm²)": 0.017,
    "灯泡(60W/220V)": 807,
    "电热水壶": 25,
    "电暖器": 24,
}

# 常见电荷量 (C)
COMMON_CHARGE = {
    "电子": 1.6e-19,
    "质子": 1.6e-19,
    "1库仑": 1.0,
    "闪电单次": 5,
    "摩擦起电": 1e-6,
}


def get_reference_text():
    """生成参考表文本，供翻译层prompt注入。

    重点展示分类标签（LLM选标签用），而非数值（程序查表用）。
    """
    lines = ["【常识物理参数参考表 — 标签选择用】", ""]

    lines.append("=== 人体体格分类（选标签用） ===")
    for name, data in BODY_CLASS.items():
        lines.append(f"  {name}: {data['age_range']}, 体重约{data['mass_typical']}kg, 基准推力{data['base_push_force']}N")

    lines.append("")
    lines.append("=== 发力程度（选标签用） ===")
    for name, data in EFFORT_LEVEL.items():
        lines.append(f"  {name}: 系数{data['ratio']} ({data['note']})")

    lines.append("")
    lines.append("=== 地面材质 → 摩擦系数 ===")
    for name, data in FRICTION.items():
        lines.append(f"  {name}: 静摩擦{data['static']}, 动摩擦{data['kinetic']}")

    lines.append("")
    lines.append("=== 常见物体质量 (kg) ===")
    for name, val in COMMON_MASS.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 密度 (kg/m³) ===")
    for name, val in DENSITY.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 重力加速度 (m/s²) ===")
    for name, val in GRAVITY.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见速度 (m/s) ===")
    for name, val in COMMON_VELOCITY.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见高度 (m) ===")
    for name, val in COMMON_HEIGHT.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见弹簧劲度系数k (N/m) ===")
    for name, val in SPRING_CONSTANT.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见圆周运动半径 (m) ===")
    for name, val in COMMON_RADIUS.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 天体质量 (kg) ===")
    for name, val in CELESTIAL_MASS.items():
        lines.append(f"  {name}: {val:.3e}")

    lines.append("")
    lines.append("=== 天体半径 (m) ===")
    for name, val in CELESTIAL_RADIUS.items():
        lines.append(f"  {name}: {val:.3e}")

    lines.append("")
    lines.append("=== 常见轨道高度 (m) ===")
    for name, val in ORBIT_ALTITUDE.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见摆长 (m) ===")
    for name, val in COMMON_PENDULUM_LENGTH.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见压强 (Pa) ===")
    for name, val in COMMON_PRESSURE.items():
        lines.append(f"  {name}: {val:.0f}")

    lines.append("")
    lines.append("=== 常见功率 (W) ===")
    for name, val in COMMON_POWER.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见比热容 J/(kg·°C) ===")
    for name, val in SPECIFIC_HEAT.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见电压 (V) ===")
    for name, val in COMMON_VOLTAGE.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见电阻 (Ω) ===")
    for name, val in COMMON_RESISTANCE.items():
        lines.append(f"  {name}: {val}")

    lines.append("")
    lines.append("=== 常见电荷量 (C) ===")
    for name, val in COMMON_CHARGE.items():
        lines.append(f"  {name}: {val:.2e}" if val < 0.01 else f"  {name}: {val}")

    return "\n".join(lines)
