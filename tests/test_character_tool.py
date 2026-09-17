"""车卡逻辑测试。

覆盖三块最容易出错、且此前完全没有测试的地方：
  1. _calc_derived —— 派生值、年龄修正、幂等性
  2. _parse_skill_formula —— 职业技能点公式解析（13 种真实公式）
  3. 工具层 —— 空白卡防御、完整车卡流程
"""
import shutil
from types import SimpleNamespace

import pytest

from agent.tools.character_tool import (
    OCCUPATIONS, _calc_derived, _format_card, _parse_skill_formula,
    allocate_skills, get_investigator, new_character,
    set_investigator, set_occupation,
)

# ── fixtures / helpers ──────────────────────────────────

BASE_ATTRS = {"STR": 60, "CON": 60, "SIZ": 55, "DEX": 70,
              "APP": 45, "POW": 65, "INT": 80, "EDU": 75}


def attrs(**over) -> dict:
    """构造一份属性字典，可覆盖个别字段。"""
    return {**BASE_ATTRS, **over}


@pytest.fixture
def session(tmp_path, monkeypatch):
    """把角色卡存储重定向到 tmp_path，返回 (sid, runtime)。"""
    import services.session_store as store
    monkeypatch.setattr(store, "_DATA_DIR", str(tmp_path))
    sid = "test_session"
    runtime = SimpleNamespace(
        context={"session_id": sid, "character_id": "default"}
    )
    yield sid, runtime
    shutil.rmtree(tmp_path / "characters", ignore_errors=True)


# ── 1. 派生值 ────────────────────────────────────────────

class TestCalcDerived:
    """派生值计算"""

    def test_hp_mp_san(self):
        """HP=(CON+SIZ)/10, MP=POW/5, SAN=POW"""
        d = _calc_derived(attrs(age=30))
        assert d["HP"] == (60 + 55) // 10 == 11
        assert d["MP"] == 65 // 5 == 13
        assert d["SAN"] == 65
        assert d["max_hp"] == d["HP"] and d["max_san"] == d["SAN"]

    def test_luck_in_range(self):
        """幸运 = 3D6×5，范围 15~90"""
        for _ in range(50):
            d = _calc_derived(attrs(age=30))
            assert 15 <= d["Luck"] <= 90
            assert d["Luck"] % 5 == 0

    def test_luck_preserved(self):
        """已有 Luck 时不重掷 —— 否则改个名字幸运值就变了"""
        d = _calc_derived(attrs(age=30, Luck=45))
        assert d["Luck"] == 45

    @pytest.mark.parametrize("str_val,siz,expected_db,expected_build", [
        (15, 40, "-2", -2),    # 55  <= 64
        (30, 50, "-1", -1),    # 80  <= 84
        (60, 55, "0", 0),      # 115 <= 124
        (80, 60, "+1D4", 1),   # 140 <= 164
        (90, 90, "+1D6", 2),   # 180 <= 204
    ])
    def test_damage_bonus_brackets(self, str_val, siz, expected_db, expected_build):
        """DB/Build 按 STR+SIZ 分档"""
        d = _calc_derived(attrs(STR=str_val, SIZ=siz, age=30))
        assert d["DB"] == expected_db
        assert d["Build"] == expected_build

    @pytest.mark.parametrize("dex,str_val,siz,expected", [
        (40, 40, 60, 7),   # DEX<SIZ 且 STR<SIZ
        (70, 70, 55, 9),   # DEX>=SIZ 且 STR>=SIZ
        (70, 40, 55, 8),   # 一个满足一个不满足
    ])
    def test_mov(self, dex, str_val, siz, expected):
        """MOV 按 DEX/STR 与 SIZ 的比较分三档"""
        d = _calc_derived(attrs(DEX=dex, STR=str_val, SIZ=siz, age=30))
        assert d["MOV"] == expected

    def test_default_age(self):
        """age=0 时按 25 岁处理，不触发年龄修正"""
        d = _calc_derived(attrs(age=0))
        assert d["age"] == 25
        assert "_age_adjusted" not in d


class TestAgeModifier:
    """年龄修正 —— 此前的 bug 集中在这里"""

    @pytest.mark.parametrize("age,expected_mod", [
        (25, 0), (39, 0),          # 40 岁以下无修正
        (40, 1), (45, 1), (49, 1),  # 40-49 → 1
        (50, 2), (59, 2),           # 50-59 → 2
        (60, 3), (69, 3),           # 60-69 → 3
        (70, 4), (80, 5),
    ])
    def test_bracket_boundaries(self, age, expected_mod):
        """档位边界。早期公式 (age-39)//10 在 49/59/69 岁才翻档，整体偏移一档。"""
        d = _calc_derived(attrs(age=age))
        assert d.get("_age_adjusted", 0) == expected_mod

    def test_attrs_written_back(self):
        """核心回归：扣减后的属性必须出现在返回值里。

        早期版本只用扣减后的值重算 HP，没有回传，所以卡上属性从未被扣减。
        """
        d = _calc_derived(attrs(age=55))  # mod=2 → 各扣 10
        assert d["STR"] == 60 - 10
        assert d["CON"] == 60 - 10
        assert d["DEX"] == 70 - 10
        assert d["EDU"] == 75 + 10  # EDU 是加

    def test_derived_use_adjusted_attrs(self):
        """HP/DB/Build/MOV 必须基于扣减后的属性重算。

        STR65+SIZ60=125 → +1D4；45 岁扣 5 后 120 → 0。
        早期版本在扣减前就算完了 DB，会错报 +1D4。
        """
        d = _calc_derived(attrs(STR=65, CON=60, SIZ=60, age=45))
        assert d["STR"] == 60
        assert d["DB"] == "0"
        assert d["Build"] == 0
        assert d["HP"] == (55 + 60) // 10  # CON 也扣了 5

    def test_idempotent(self):
        """把结果喂回去不应二次扣减 —— 靠 _age_adjusted 标记"""
        a = attrs(age=55)
        first = _calc_derived(a)
        second = _calc_derived({**a, **first})
        assert second.get("STR", first["STR"]) == first["STR"]
        assert second.get("EDU", first["EDU"]) == first["EDU"]
        assert second["Luck"] == first["Luck"]

    def test_attr_floor(self):
        """极高年龄下属性不会降到 0 或负数"""
        d = _calc_derived(attrs(STR=15, CON=15, DEX=15, age=99))
        assert d["STR"] >= 1 and d["CON"] >= 1 and d["DEX"] >= 1
        assert d["HP"] >= 1

    def test_edu_ceiling(self):
        """EDU 加成上限 99"""
        d = _calc_derived(attrs(EDU=90, age=99))
        assert d["EDU"] <= 99


# ── 2. 职业技能点公式 ────────────────────────────────────

class TestParseSkillFormula:
    """公式解析。CHAR: EDU=75 STR=60 DEX=70 APP=45 POW=65"""

    CHAR = BASE_ATTRS

    @pytest.mark.parametrize("formula,expected", [
        ("教育×4",                    75 * 4),                        # 300
        ("教育×2＋外貌×2",            75 * 2 + 45 * 2),               # 240
        ("教育×2＋敏捷×2",            75 * 2 + 70 * 2),               # 290
        ("教育×2＋力量×2",            75 * 2 + 60 * 2),               # 270
        # 含「或」：取数值最高者
        ("教育×2＋力量或敏捷×2",       75 * 2 + 70 * 2),               # DEX70 > STR60
        ("教育×2＋外貌或意志×2",       75 * 2 + 65 * 2),               # POW65 > APP45
        ("教育×2＋外貌或敏捷或力量×2", 75 * 2 + 70 * 2),               # 三选一
        ("教育×2＋教育或外貌×2",       75 * 2 + 75 * 2),               # EDU75 > APP45
    ])
    def test_known_formulas(self, formula, expected):
        pts, _ = _parse_skill_formula(formula, self.CHAR)
        assert pts == expected

    def test_all_real_formulas_parse(self):
        """occupations.json 里全部 229 个职业都能解析且点数为正。

        早期实现把各项乘数相加再乘 EDU，只有「教育×4」是对的；
        含「或」的公式会 ValueError（229 个里 80 个崩）。
        """
        for occ in OCCUPATIONS:
            pts, detail = _parse_skill_formula(occ["formula"], self.CHAR)
            assert pts > 0, f"{occ['name']} 公式 {occ['formula']!r} 算出 {pts}"
            assert detail, f"{occ['name']} 缺少计算过程说明"

    def test_detail_mentions_alternatives(self):
        """「或」的备选项要在说明里列出，方便玩家改选"""
        _, detail = _parse_skill_formula("教育×2＋力量或敏捷×2", self.CHAR)
        assert "力量" in detail and "敏捷" in detail

    def test_unknown_attr_skipped(self):
        """认不出的项跳过，其余照算，不抛异常"""
        pts, _ = _parse_skill_formula("教育×2＋魅力×2", self.CHAR)
        assert pts == 75 * 2

    def test_non_numeric_multiplier(self):
        """乘数不是数字时保守取 1，不中断车卡"""
        pts, _ = _parse_skill_formula("教育×N", self.CHAR)
        assert pts == 75


# ── 3. 空白卡防御 ────────────────────────────────────────

class TestBlankCardGuard:
    """create_character 建的新卡只有 {"name": ...}，没有属性字段"""

    def test_format_card_blank(self):
        """空白卡不崩，返回可操作提示"""
        out = _format_card({"name": "空白甲"})
        assert "空白甲" in out
        assert "roll_attributes" in out and "set_investigator" in out

    def test_format_card_missing_derived(self):
        """属性齐全但派生缺失（手工编辑过 JSON）时降级显示，不崩"""
        out = _format_card({"name": "半卡", **BASE_ATTRS})
        assert "STR" in out and "60" in out

    def test_get_investigator_blank(self, session):
        """new_character -> get_investigator 原来会 KeyError: 'STR'"""
        _, rt = session
        new_character.func(name="空白乙", runtime=rt)
        out = get_investigator.func(runtime=rt)
        assert "还没有属性值" in out

    def test_set_occupation_refuses_blank(self, session):
        """空白卡设职业必须被拦住 —— 否则按假的 EDU=50 算出 200 点写盘"""
        sid, rt = session
        new_character.func(name="空白丙", runtime=rt)
        out = set_occupation.func(
            occupation_name="会计师", credit_rating=50, runtime=rt
        )
        assert "无法计算技能点" in out

        # 关键：确认没有把假数据写进磁盘
        from services.session_store import get_active_character_id, load_character
        saved = load_character(sid, get_active_character_id(sid)) or {}
        assert saved.get("occupation") in (None, "")
        assert saved.get("occ_points") is None


# ── 4. 完整车卡流程 ──────────────────────────────────────

class TestFullFlow:
    """new_character → set_investigator → set_occupation → allocate_skills"""

    def _build(self, rt, age=30):
        new_character.func(name="调查员甲", runtime=rt)
        return set_investigator.func(
            name="调查员甲", str_val=60, con_val=60, siz_val=55, dex_val=70,
            app_val=45, pow_val=65, int_val=80, edu_val=75, age=age, runtime=rt,
        )

    def test_set_then_get(self, session):
        """写入后能读回，数值一致"""
        _, rt = session
        self._build(rt)
        out = get_investigator.func(runtime=rt)
        assert "调查员甲" in out
        assert "STR  60" in out and "EDU  75" in out

    def test_occupation_points(self, session):
        """会计师 = 教育×4 = 300；兴趣 = INT×2 = 160"""
        _, rt = session
        self._build(rt)
        out = set_occupation.func(
            occupation_name="会计师", credit_rating=50, runtime=rt
        )
        assert "职业 300 点" in out
        assert "兴趣 160 点" in out
        assert "教育(75)×4" in out  # 计算过程回显

    def test_allocate_deducts_from_correct_pool(self, session):
        """本职技能优先扣职业点"""
        _, rt = session
        self._build(rt)
        set_occupation.func(occupation_name="会计师", credit_rating=50, runtime=rt)
        # 侦查是会计师本职技能，基础值 25 → 65 需 40 点
        out = allocate_skills.func(
            skill_allocations={"侦查": 65}, runtime=rt
        )
        assert "职业 260 点" in out   # 300 - 40
        assert "兴趣 160 点" in out   # 未动

    def test_skill_value_readable_by_dice_tool(self, session):
        """分配后的技能值能被 skill_check_tool 读到（跨模块的关键链路）"""
        from agent.tools.dice_tool import skill_check_tool
        _, rt = session
        self._build(rt)
        set_occupation.func(occupation_name="会计师", credit_rating=50, runtime=rt)
        allocate_skills.func(skill_allocations={"侦查": 65}, runtime=rt)

        out = skill_check_tool.func(runtime=rt, skill_name="侦查")
        assert "65%" in out
        assert "来源：角色卡" in out

    def test_age_modifier_persisted(self, session):
        """55 岁的修正要落到磁盘上的角色卡里"""
        sid, rt = session
        self._build(rt, age=55)   # mod=2 → 各扣 10
        out = get_investigator.func(runtime=rt)
        assert "STR  50" in out   # 60 - 10
        assert "EDU  85" in out   # 75 + 10

    def test_set_investigator_twice_no_double_penalty(self, session):
        """重复调用 set_investigator 不应二次扣减 —— 幂等性落到工具层"""
        _, rt = session
        self._build(rt, age=55)
        first = get_investigator.func(runtime=rt)

        # 模拟 LLM 把读到的（已扣减的）值重新提交
        set_investigator.func(
            name="调查员甲", str_val=50, con_val=50, siz_val=55, dex_val=60,
            app_val=45, pow_val=65, int_val=80, edu_val=85, age=55, runtime=rt,
        )
        second = get_investigator.func(runtime=rt)
        assert "STR  50" in second, f"二次提交后属性被再扣一次\n{second}"

    def test_new_character_switches_active(self, session):
        """创建第二张卡后，后续工具应指向新卡"""
        _, rt = session
        self._build(rt)
        new_character.func(name="调查员乙", runtime=rt)
        out = get_investigator.func(runtime=rt)
        # 新卡是空白的，应提示没有属性，而不是返回甲的数据
        assert "调查员乙" in out
        assert "还没有属性值" in out
