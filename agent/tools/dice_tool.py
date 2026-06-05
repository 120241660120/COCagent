import random
from langchain_core.tools import tool


@tool
def harm_dict_tool(quantity: int, value: int, fixed_value: int) -> int:
    """伤害计算工具，用于计算伤害"""
    harm = 0
    for i in range(quantity):
        harm += random.randint(1, value)
    return harm + fixed_value


@tool
def skill_check_tool(skill_name: str, skill_value: int, bonus_dice: int = 0, penalty_dice: int = 0) -> str:
    """COC 第七版技能检定工具。玩家进行技能检定时必须使用此工具。

    参数:
    - skill_name: 技能名称，如"侦查"、"图书馆使用"
    - skill_value: 该技能的数值 (1~100)
    - bonus_dice: 奖励骰数量，默认为0
    - penalty_dice: 惩罚骰数量，默认为0
    """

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

    return (
        f"技能检定 {dice_desc}\n"
        f"技能：{skill_name}（{skill_value}%）\n"
        f"掷骰结果：{roll}\n"
        f"判定：{grade}"
    )
