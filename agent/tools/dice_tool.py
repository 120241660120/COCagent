import random
from langchain_core.tools import tool
from langchain.tools import ToolRuntime

from services.session_store import get_active_character_id, load_character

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


def roll_d100(bonus_dice: int = 0, penalty_dice: int = 0) -> int:
    """掷一次 d100。奖励骰取十位最小值，惩罚骰取十位最大值，00 判作 100。"""
    if bonus_dice > 0:
        extra = [random.randint(0, 9) for _ in range(bonus_dice)]
        tens = min(random.randint(0, 9), *extra)
    elif penalty_dice > 0:
        extra = [random.randint(0, 9) for _ in range(penalty_dice)]
        tens = max(random.randint(0, 9), *extra)
    else:
        tens = random.randint(0, 9)

    units = random.randint(0, 9)
    return 100 if (tens == 0 and units == 0) else tens * 10 + units


def grade_check(roll: int, skill_value: int) -> str:
    """COC 7e 成功等级判定。skill_check_tool 与 /api/check 共用这一处。"""
    if roll == 1:
        return "大成功"
    if roll <= skill_value // 5:
        return "极难成功"
    if roll <= skill_value // 2:
        return "困难成功"
    if roll <= skill_value:
        return "成功"
    if roll >= 96:
        return "大失败"
    return "失败"


@tool
def harm_dict_tool(quantity: int, value: int, fixed_value: int) -> int:
    """伤害计算工具，用于计算伤害"""
    harm = 0
    for i in range(quantity):
        harm += random.randint(1, value)
    return harm + fixed_value


@tool
def skill_check_tool(runtime : ToolRuntime, skill_name: str, skill_value: int = 0, bonus_dice: int = 0, penalty_dice: int = 0,) -> str:
    """COC 第七版技能检定工具。玩家进行技能检定时必须使用此工具。
    会自动从当前角色卡读取技能值，角色卡有值时忽略传入的 skill_value。

    参数:
    - skill_name: 技能名称，如"侦查"、"图书馆使用"
    - skill_value: 该技能的数值 (1~100)，角色卡有值时会被忽略
    - bonus_dice: 奖励骰数量，默认为0
    - penalty_dice: 惩罚骰数量，默认为0
    """

    # 尝试从角色卡读取技能值
    # 磁盘索引优先，context 兜底（与 character_tool._current_cid 保持一致，原因见该处注释）
    sid = runtime.context["session_id"]
    cid = get_active_character_id(sid) or runtime.context.get("character_id") or "default"
    char = load_character(sid, cid)
    stored = _resolve_skill(char, skill_name)
    if stored is not None:
        skill_value = stored
    elif skill_value <= 0:
        return f"未找到技能 '{skill_name}' 的数值。请先车卡并将该技能分配到角色卡上，或手动指定 skill_value。"

    # ── 掷骰与判定（与 /api/check 共用同一实现）──
    roll = roll_d100(bonus_dice, penalty_dice)
    grade = grade_check(roll, skill_value)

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
