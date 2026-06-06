import random
from langchain_core.tools import tool

from services.session_store import current_character_id, current_session_id, load_character

# 技能别名 → 角色卡存储名
_SKILL_NAME_MAP = {
    "斗殴": "格斗(斗殴)",
    "手枪": "射击(手枪)",
    "电脑": "计算机使用",
    "计算机": "计算机使用",
    "驾驶": "汽车驾驶",
    "汽车": "汽车驾驶",
    "开锁": "锁匠",
    "撬锁": "锁匠",
    "自然学": "博物学",
    "领航": "导航",
    "重型操作": "操作重型机械",
    "重型机械": "操作重型机械",
    "重型": "操作重型机械",
    "魅惑": "取悦",
    "信誉": "信用评级",
    "信用": "信用评级",
    "cm": "克苏鲁神话",
    "克苏鲁": "克苏鲁神话",
    "图书馆": "图书馆使用",
    "san": "SAN",
    "理智": "SAN",
    "幸运": "Luck",
    "运气": "Luck",
    "mp": "MP",
    "魔法": "MP",
    "hp": "HP",
    "体力": "HP",
}


def _resolve_skill(char: dict, skill_name: str) -> int | None:
    """从角色卡中查找技能值，找不到返回 None"""
    if not char:
        return None
    skills = char.get("skills", {})
    # 直接匹配
    if skill_name in skills:
        return skills[skill_name]
    # 别名匹配
    mapped = _SKILL_NAME_MAP.get(skill_name)
    if mapped and mapped in skills:
        return skills[mapped]
    # 模糊匹配（包含关系）
    for k, v in skills.items():
        if skill_name in k or k in skill_name:
            return v
    return None


@tool
def harm_dict_tool(quantity: int, value: int, fixed_value: int) -> int:
    """伤害计算工具，用于计算伤害"""
    harm = 0
    for i in range(quantity):
        harm += random.randint(1, value)
    return harm + fixed_value


@tool
def skill_check_tool(skill_name: str, skill_value: int = 0, bonus_dice: int = 0, penalty_dice: int = 0) -> str:
    """COC 第七版技能检定工具。玩家进行技能检定时必须使用此工具。
    会自动从当前角色卡读取技能值，角色卡有值时忽略传入的 skill_value。

    参数:
    - skill_name: 技能名称，如"侦查"、"图书馆使用"
    - skill_value: 该技能的数值 (1~100)，角色卡有值时会被忽略
    - bonus_dice: 奖励骰数量，默认为0
    - penalty_dice: 惩罚骰数量，默认为0
    """

    # 尝试从角色卡读取技能值
    sid = current_session_id.get()
    cid = current_character_id.get()
    char = load_character(sid, cid)
    stored = _resolve_skill(char, skill_name)
    if stored is not None:
        skill_value = stored
    elif skill_value <= 0:
        return f"未找到技能 '{skill_name}' 的数值。请先车卡并将该技能分配到角色卡上，或手动指定 skill_value。"

    # ── 掷骰 ──
    if bonus_dice > 0:
        extra = [random.randint(0, 9) for _ in range(bonus_dice)]
        tens = min(random.randint(0, 9), *extra)
    elif penalty_dice > 0:
        extra = [random.randint(0, 9) for _ in range(penalty_dice)]
        tens = max(random.randint(0, 9), *extra)
    else:
        tens = random.randint(0, 9)

    units = random.randint(0, 9)
    roll = 100 if (tens == 0 and units == 0) else tens * 10 + units

    # ── 判定成功等级 ──
    if roll == 1:
        grade = "大成功"
    elif roll <= skill_value // 5:
        grade = "极难成功"
    elif roll <= skill_value // 2:
        grade = "困难成功"
    elif roll <= skill_value:
        grade = "成功"
    elif roll >= 96:
        grade = "大失败"
    else:
        grade = "失败"

    dice_desc = ""
    if bonus_dice > 0:
        dice_desc = f"（{bonus_dice}个奖励骰）"
    elif penalty_dice > 0:
        dice_desc = f"（{penalty_dice}个惩罚骰）"

    source = "角色卡" if stored is not None else "手动"
    return (
        f"技能检定 {dice_desc}\n"
        f"技能：{skill_name}（{skill_value}%，来源：{source}）\n"
        f"掷骰结果：{roll}\n"
        f"判定：{grade}"
    )
