import json
import os
import random
from langchain_core.tools import tool

from services.session_store import (
    create_character, current_character_id, current_session_id,
    load_character, save_character,
)

# ── occupation data ─────────────────────────────────────
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data")
with open(os.path.join(_DATA_DIR, "occupations.json"), "r", encoding="utf-8") as f:
    OCCUPATIONS: list[dict] = json.load(f)

# ── skill base values ───────────────────────────────────
SKILL_BASES = {
    "会计": 5, "人类学": 1, "估价": 5, "考古学": 1,
    "技艺": 5, "取悦": 15, "攀爬": 20, "计算机使用": 5,
    "信用评级": 0, "克苏鲁神话": 0, "乔装": 5, "闪避": 0,
    "汽车驾驶": 20, "电气维修": 10, "电子学": 1, "话术": 5,
    "格斗(斗殴)": 25, "射击(手枪)": 20, "急救": 30, "历史": 5,
    "恐吓": 15, "跳跃": 20, "外语": 1, "母语": 0,
    "法律": 5, "图书馆使用": 20, "聆听": 20, "锁匠": 1,
    "机械维修": 10, "医学": 1, "博物学": 10, "导航": 10,
    "神秘学": 5, "操作重型机械": 1, "说服": 10, "精神分析": 1,
    "心理学": 10, "骑术": 5, "科学": 1, "妙手": 10,
    "侦查": 25, "潜行": 20, "生存": 10, "游泳": 20,
    "投掷": 20, "追踪": 10, "动物驯养": 5, "潜水": 1,
    "爆破": 1, "读唇": 1, "催眠": 1, "炮术": 1,
}


def _skill_base(name: str) -> int:
    """获取技能基础值，闪避 = DEX×2（按 DEX=50 计约 25），母语 = EDU"""
    if name in ("闪避",):
        return 0  # 实际 = DEX×2，set_occupation 时会修正
    if name in ("母语",):
        return 0  # 实际 = EDU，set_occupation 时会修正
    return SKILL_BASES.get(name, 1)


# ── dice helpers ────────────────────────────────────────

def _roll_3d6():
    return sum(random.randint(1, 6) for _ in range(3))


def _roll_2d6_plus_6():
    return sum(random.randint(1, 6) for _ in range(2)) + 6


# ── derived values ──────────────────────────────────────

def _calc_derived(attrs: dict) -> dict:
    STR = attrs["STR"]
    CON = attrs["CON"]
    SIZ = attrs["SIZ"]
    DEX = attrs["DEX"]
    POW = attrs["POW"]
    EDU = attrs.get("EDU", 50)
    age = attrs.get("age", 0)

    hp = max(1, (CON + SIZ) // 10)
    mp = max(1, POW // 5)
    san = POW
    luck = _roll_3d6() * 5

    if age <= 0:
        age = max(15, EDU - 5)

    total = STR + SIZ
    if total <= 64:       db, build = "-2", -2
    elif total <= 84:     db, build = "-1", -1
    elif total <= 124:    db, build = "0",   0
    elif total <= 164:    db, build = "+1D4", 1
    elif total <= 204:    db, build = "+1D6", 2
    else:                 db, build = "+2D6", 3

    if DEX < SIZ and STR < SIZ:
        mov = 7
    elif DEX >= SIZ and STR >= SIZ:
        mov = 9
    else:
        mov = 8

    age_mod = max(0, (age - 39) // 10)
    if age_mod > 0 and attrs.get("_age_adjusted") is None:
        STR = max(1, STR - age_mod * 5)
        CON = max(1, CON - age_mod * 5)
        DEX = max(1, DEX - age_mod * 5)
        EDU = min(99, EDU + age_mod * 5)
        hp = max(1, (CON + SIZ) // 10)

    return {
        "HP": hp, "max_hp": hp,
        "MP": mp, "max_mp": mp,
        "SAN": san, "max_san": san,
        "Luck": luck,
        "DB": db, "Build": build, "MOV": mov,
        "age": age,
    }


# ── formatting ──────────────────────────────────────────

def _format_card(char: dict) -> str:
    lines = [
        f"角色卡：{char.get('name', '未命名')}",
        "━━━━ 属性 ━━━━",
        f"STR {char['STR']:>3} | CON {char['CON']:>3} | SIZ {char['SIZ']:>3} | DEX {char['DEX']:>3}",
        f"APP {char['APP']:>3} | POW {char['POW']:>3} | INT {char['INT']:>3} | EDU {char['EDU']:>3}",
        "━━━━ 派生 ━━━━",
        f"HP {char['HP']}/{char['max_hp']} | MP {char['MP']}/{char['max_mp']} | "
        f"SAN {char['SAN']}/{char['max_san']} | Luck {char['Luck']}",
        f"DB {char['DB']} | Build {char['Build']} | MOV {char['MOV']} | 年龄 {char['age']}",
    ]
    occ = char.get("occupation", "")
    if occ:
        cr = char.get("credit_rating", 0)
        lines.append(f"━━━━ 职业 ━━━━")
        lines.append(f"职业：{occ}  信用评级：{cr}%")
        skills = char.get("skills", {})
        if skills:
            lines.append("技能：")
            for name, val in sorted(skills.items()):
                if val > _skill_base(name):
                    lines.append(f"  {name}：{val}%")
            if not lines[-1].startswith("  "):
                lines.pop()  # 没有加过技能值
    return "\n".join(lines)


def _format_occupation(occ: dict) -> str:
    lines = [
        f"职业：{occ['name']}",
        f"信用评级：{occ['credit']}",
        f"技能点公式：{occ['formula']}（{occ['skill_points']}点）",
        f"本职技能：{occ['skills']}",
    ]
    if occ.get("contacts"):
        lines.append(f"推荐关系人：{occ['contacts']}")
    if occ.get("desc"):
        lines.append(f"简介：{occ['desc'][:200]}")
    return "\n".join(lines)


# ── tools ───────────────────────────────────────────────

@tool
def roll_attributes() -> str:
    """随机掷出 COC 第七版八大属性并自动计算派生值。
    玩家可以多次调用此工具来挑选满意的属性组，然后用 set_investigator 确认写入。"""
    attrs = {
        "STR": _roll_3d6() * 5,
        "CON": _roll_3d6() * 5,
        "SIZ": _roll_2d6_plus_6() * 5,
        "DEX": _roll_3d6() * 5,
        "APP": _roll_3d6() * 5,
        "POW": _roll_3d6() * 5,
        "INT": _roll_2d6_plus_6() * 5,
        "EDU": _roll_2d6_plus_6() * 5,
        "name": "待定",
    }
    derived = _calc_derived(attrs)
    attrs.update(derived)
    return _format_card(attrs)


@tool
def new_character(name: str) -> str:
    """为当前会话创建一个新的空白角色卡槽位。如果用户要创建多个调查员，必须先用此工具创建槽位。
    创建后自动切换为当前活跃角色，后续的 set_investigator 会写入这个槽位。
    参数 name: 调查员姓名。
    """
    sid = current_session_id.get()
    result = create_character(sid, name)
    current_character_id.set(result["id"])
    return f"已创建新角色卡「{result['name']}」(ID: {result['id']})。请使用 set_investigator 设置属性，或先用 roll_attributes 掷骰。"


@tool
def set_investigator(
    name: str,
    str_val: int, con_val: int, siz_val: int, dex_val: int,
    app_val: int, pow_val: int, int_val: int, edu_val: int,
    age: int = 0,
) -> str:
    """确认并存储调查员角色卡（属性部分）。会自动保留已有的职业和技能。
    参数：
    - name: 角色姓名
    - str_val, con_val, siz_val, dex_val, app_val, pow_val: 属性值 (15~90)
    - int_val, edu_val: 属性值 (40~90)
    - age: 年龄，传 0 则按 EDU 自动推算
    """
    for key, val, lo, hi in [
        ("STR", str_val, 15, 90), ("CON", con_val, 15, 90),
        ("SIZ", siz_val, 40, 90), ("DEX", dex_val, 15, 90),
        ("APP", app_val, 15, 90), ("POW", pow_val, 15, 90),
        ("INT", int_val, 40, 90), ("EDU", edu_val, 40, 90),
    ]:
        if not (lo <= val <= hi):
            return f"错误：{key} 值 {val} 超出范围 ({lo}~{hi})"

    sid = current_session_id.get()
    cid = current_character_id.get()
    old = load_character(sid, cid) or {}

    attrs = {
        "name": name,
        "STR": str_val, "CON": con_val, "SIZ": siz_val, "DEX": dex_val,
        "APP": app_val, "POW": pow_val, "INT": int_val, "EDU": edu_val,
        "age": age,
        # 保留已有的职业和技能
        "occupation": old.get("occupation", ""),
        "credit_rating": old.get("credit_rating", 0),
        "occupational_skills": old.get("occupational_skills", []),
        "skills": old.get("skills", {}),
    }
    derived = _calc_derived(attrs)
    attrs.update(derived)
    save_character(sid, cid, attrs)
    return _format_card(attrs)


@tool
def get_investigator() -> str:
    """获取当前会话中已存储的调查员角色卡。"""
    sid = current_session_id.get()
    cid = current_character_id.get()
    char = load_character(sid, cid)
    if char is None:
        return "还没有创建角色卡。请先使用 roll_attributes 掷骰，再用 set_investigator 确认写入。"
    return _format_card(char)


@tool
def get_occupation(keyword: str) -> str:
    """搜索 COC 第七版职业。根据关键词查找匹配的职业，返回职业详情。
    包含信用评级范围、技能点公式、本职技能列表。
    参数 keyword: 职业关键词，如"考古"、"医生"、"记者"等。"""
    keyword_lower = keyword.strip().lower()
    matches = [o for o in OCCUPATIONS if keyword_lower in o["name"].lower()]
    if not matches:
        # 模糊匹配：搜本职技能
        matches = [o for o in OCCUPATIONS
                   if keyword_lower in o.get("skills", "").lower()]
        if not matches:
            return f"未找到与 '{keyword}' 相关的职业。请尝试其他关键词。"

    matches = matches[:5]  # 最多返回 5 个
    results = [_format_occupation(m) for m in matches]
    if len(matches) > 5:
        results.append(f"\n... 还有 {len(matches) - 5} 个匹配，请缩小搜索范围。")
    return "\n\n---\n\n".join(results)


@tool
def set_occupation(occupation_name: str, credit_rating: int) -> str:
    """为当前调查员设置职业和信用评级，自动初始化本职技能。
    调用前应先用 get_occupation 确认职业存在和信用评级范围。
    参数：
    - occupation_name: 职业名称（必须与 get_occupation 返回的完全一致）
    - credit_rating: 信用评级百分比，应在职业允许的范围内
    """
    sid = current_session_id.get()
    cid = current_character_id.get()
    char = load_character(sid, cid)
    if char is None:
        return "还没有创建角色卡。请先使用 set_investigator 创建。"

    # 查找职业
    occ = next((o for o in OCCUPATIONS if o["name"] == occupation_name.strip()), None)
    if occ is None:
        return f"未找到职业 '{occupation_name}'。请先用 get_occupation 确认职业名称。"

    # 解析本职技能列表
    occ_skills = []
    raw = occ["skills"]
    # 用顿号、逗号、中文逗号分词
    for part in raw.replace("，", ",").replace("、", ",").split(","):
        s = part.strip()
        if not s or s.startswith("任意"):
            continue
        # 去掉括号注释，如"格斗（斗殴）" → "格斗(斗殴)"
        s = s.replace("（", "(").replace("）", ")")
        occ_skills.append(s)

    # 计算技能点
    edu = char.get("EDU", 50)
    int_val = char.get("INT", 50)
    formula = occ["formula"]
    occ_points = 0
    if "教育" in formula:
        parts = formula.split("＋") if "＋" in formula else formula.split("+")
        mult = 0
        for p in parts:
            p = p.strip()
            if "教育" in p:
                n = int(p.replace("教育×", "").replace("教育", "1")) if "×" in p else 1
                mult += n
            elif "敏捷" in p:
                n = int(p.replace("敏捷×", "").replace("敏捷", "1")) if "×" in p else 1
                mult += n
            elif "外貌" in p:
                n = int(p.replace("外貌×", "").replace("外貌", "1")) if "×" in p else 1
                mult += n
            elif "意志" in p:
                n = int(p.replace("意志×", "").replace("意志", "1")) if "×" in p else 1
                mult += n
            elif "力量" in p:
                n = int(p.replace("力量×", "").replace("力量", "1")) if "×" in p else 1
                mult += n
        occ_points = edu * mult if mult > 0 else edu * 4
    interest_points = int_val * 2

    # 初始化技能基础值
    skills = char.get("skills", {})
    for name in occ_skills:
        if name in skills:
            continue  # 保留已分配的值
        base = _skill_base(name)
        if name in ("闪避",):
            base = char.get("DEX", 50) // 2  # COC 7e: 闪避基础值 = DEX/2
        if name in ("母语",):
            base = char.get("EDU", 50)
        skills[name] = base

    char["occupation"] = occ["name"]
    char["credit_rating"] = credit_rating
    char["occupational_skills"] = occ_skills
    char["skills"] = skills
    char["occ_points"] = occ_points
    char["interest_points"] = interest_points
    # 信用评级本身也是一项技能
    char["skills"]["信用评级"] = credit_rating

    save_character(sid, cid, char)

    lines = [
        "职业已设置。",
        "",
        _format_card(char),
        "",
        f"可用技能点：职业 {occ_points} 点 + 兴趣 {interest_points} 点 = 共 {occ_points + interest_points} 点",
        f"本职技能（已初始化基础值，请使用 allocate_skills 分配点数）：",
    ]
    for name in occ_skills:
        cur = char["skills"].get(name, 0)
        lines.append(f"  {name}：{cur}%")
    return "\n".join(lines)


@tool
def allocate_skills(skill_allocations: dict[str, int]) -> str:
    """为当前调查员分配技能点。传入技能名称到目标百分比的映射。
    职业技能点只能分配给本职技能，兴趣技能点可分配给任意技能（包括本职）。
    工具会自动从对应点数池中扣除。

    参数：
    - skill_allocations: 字典，键为技能名称，值为目标百分比（如 {"急救": 60, "医学": 50, "侦查": 40}）
    """
    sid = current_session_id.get()
    cid = current_character_id.get()
    char = load_character(sid, cid)
    if char is None:
        return "还没有创建角色卡。请先使用 set_investigator 创建。"

    if not char.get("occupation"):
        return "还没有设置职业。请先使用 get_occupation 和 set_occupation 设置职业。"

    occ_skills = char.get("occupational_skills", [])
    skills = char.get("skills", {})
    occ_remain = char.get("occ_points", 0)
    int_remain = char.get("interest_points", 0)

    report_lines = []
    for skill_name, target in skill_allocations.items():
        if target < 0 or target > 99:
            report_lines.append(f"⚠ {skill_name}：目标值 {target} 无效（应在 0~99 之间）")
            continue

        current = skills.get(skill_name, _skill_base(skill_name))
        delta = target - current

        if delta <= 0:
            report_lines.append(f"- {skill_name}：{current}% → {target}%（无需消耗点数）")
            skills[skill_name] = target
            continue

        is_occupational = skill_name in occ_skills

        if is_occupational:
            # 先从职业技能点扣，不够再从兴趣点补
            from_occ = min(delta, occ_remain)
            from_int = delta - from_occ
            if from_int > int_remain:
                report_lines.append(f"⚠ {skill_name}：点数不足！需要 {delta} 点，职业点余 {occ_remain}，兴趣点余 {int_remain}")
                continue
            occ_remain -= from_occ
            int_remain -= from_int
            detail = f"（职业点-{from_occ}"
            if from_int > 0:
                detail += f"，兴趣点-{from_int}"
            detail += ")"
        else:
            if delta > int_remain:
                report_lines.append(f"⚠ {skill_name}：兴趣点不足！需要 {delta} 点，剩余 {int_remain}")
                continue
            int_remain -= delta
            detail = f"（兴趣点-{delta}）"

        skills[skill_name] = target
        report_lines.append(f"✓ {skill_name}：{current}% → {target}% {detail}")

    char["skills"] = skills
    char["occ_points"] = occ_remain
    char["interest_points"] = int_remain
    save_character(sid, cid, char)

    report_lines.insert(0, f"剩余点数：职业 {occ_remain} 点 | 兴趣 {int_remain} 点")
    report_lines.insert(0, "技能分配完成。")
    return "\n".join(report_lines)
