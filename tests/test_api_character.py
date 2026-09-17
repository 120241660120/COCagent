"""PATCH /api/characters/<cid> 与 POST /api/check 的行为。

这两个端点是「可检定 + 可增减」的角色卡所依赖的新增能力：
前者只允许改 HP/MP/SAN 并夹在 0..max_*，后者复用 dice_tool 的判定实现。
"""
import pytest

import app as app_module
import services.session_store as store


@pytest.fixture(autouse=True)
def _isolate_storage(tmp_path, monkeypatch):
    """角色卡存储重定向到 tmp_path，避免污染真实的 data/characters/。"""
    monkeypatch.setattr(store, "_DATA_DIR", str(tmp_path))


@pytest.fixture
def client():
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c


SID = "test_session"
CID = "abc12345"


def _save_card(**overrides):
    """写一张属性齐全的卡，派生值上限固定，方便断言夹取边界。"""
    card = {
        "name": "张启山", "age": 34,
        "STR": 60, "CON": 55, "SIZ": 65, "DEX": 70,
        "APP": 50, "POW": 55, "INT": 80, "EDU": 75,
        "HP": 12, "max_hp": 12, "MP": 11, "max_mp": 11, "SAN": 55, "max_san": 55,
        "Luck": 65, "DB": "0", "Build": 0, "MOV": 8,
        "skills": {"侦查": 65, "图书馆使用": 50},
    }
    card.update(overrides)
    store.save_character(SID, CID, card)
    return card


class TestPatchCharacter:
    """只开放 HP / MP / SAN，且夹在 0..max_*"""

    def test_patch_san(self, client):
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}", json={"SAN": 40})
        assert r.status_code == 200
        assert r.get_json()["changed"] == {"SAN": 40}
        assert store.load_character(SID, CID)["SAN"] == 40

    def test_clamp_upper(self, client):
        """超过 max_san 时夹到上限，而不是报错"""
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}", json={"SAN": 999})
        assert r.status_code == 200
        assert r.get_json()["changed"]["SAN"] == 55

    def test_clamp_lower(self, client):
        """负值夹到 0 —— 理智归零是合法状态"""
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}", json={"HP": -5})
        assert r.status_code == 200
        assert r.get_json()["changed"]["HP"] == 0

    def test_multiple_fields(self, client):
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}",
                         json={"HP": 3, "MP": 4, "SAN": 20})
        assert r.get_json()["changed"] == {"HP": 3, "MP": 4, "SAN": 20}

    def test_attributes_not_writable(self, client):
        """属性/技能不在这里开放：写入被忽略，且因无有效字段而 400。

        这是刻意的边界 —— 技能值由 allocate_skills 写入，那里有点数校验，
        从这里放开就能绕过校验。
        """
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}",
                         json={"STR": 99, "skills": {"侦查": 99}})
        assert r.status_code == 400
        saved = store.load_character(SID, CID)
        assert saved["STR"] == 60
        assert saved["skills"]["侦查"] == 65

    def test_non_integer(self, client):
        _save_card()
        r = client.patch(f"/api/characters/{CID}?session_id={SID}", json={"HP": "abc"})
        assert r.status_code == 400

    def test_missing_max_rejected(self, client):
        """还没算派生值的空白卡：拒绝改动而不是拿 1 当上限"""
        store.save_character(SID, CID, {"name": "未命名调查员"})
        r = client.patch(f"/api/characters/{CID}?session_id={SID}", json={"HP": 5})
        assert r.status_code == 400
        assert "max_hp" in r.get_json()["error"]

    def test_unknown_character(self, client):
        r = client.patch(f"/api/characters/nope?session_id={SID}", json={"SAN": 1})
        assert r.status_code == 404


class TestApiCheck:
    """技能检定：值一律从角色卡读，不接受前端传值"""

    def test_reads_skill_from_card(self, client):
        _save_card()
        store.set_active_character(SID, CID)
        r = client.post("/api/check", json={"session_id": SID, "character_id": CID,
                                            "skill_name": "侦查"})
        assert r.status_code == 200
        data = r.get_json()
        assert data["skill_value"] == 65
        assert 1 <= data["roll"] <= 100
        assert data["grade"] in {"大成功", "极难成功", "困难成功", "成功", "失败", "大失败"}

    def test_alias_resolved(self, client):
        """别名走 dice_tool._resolve_skill，与守秘人掷骰认同一套名字"""
        _save_card()
        r = client.post("/api/check", json={"session_id": SID, "character_id": CID,
                                            "skill_name": "图书馆"})
        assert r.status_code == 200
        assert r.get_json()["skill_value"] == 50

    def test_client_cannot_supply_value(self, client):
        """前端传 skill_value 不生效 —— 否则改一下请求就能拿任意成功率"""
        _save_card()
        r = client.post("/api/check", json={"session_id": SID, "character_id": CID,
                                            "skill_name": "侦查", "skill_value": 99})
        assert r.get_json()["skill_value"] == 65

    def test_unassigned_skill_rejected(self, client):
        _save_card()
        r = client.post("/api/check", json={"session_id": SID, "character_id": CID,
                                            "skill_name": "爆破"})
        assert r.status_code == 400

    def test_missing_skill_name(self, client):
        _save_card()
        r = client.post("/api/check", json={"session_id": SID, "character_id": CID})
        assert r.status_code == 400


class TestGradeParity:
    """/api/check 与 skill_check_tool 判定一致 —— 同一实现，不是两份表"""

    def test_grade_table_matches_tool(self):
        from agent.tools.dice_tool import grade_check
        for skill in range(0, 101):
            for roll in range(1, 101):
                grade = grade_check(roll, skill)
                # 逐条复核 COC 7e 的判定顺序
                if roll == 1:
                    assert grade == "大成功"
                elif roll <= skill // 5:
                    assert grade == "极难成功"
                elif roll <= skill // 2:
                    assert grade == "困难成功"
                elif roll <= skill:
                    assert grade == "成功"
                elif roll >= 96:
                    assert grade == "大失败"
                else:
                    assert grade == "失败"

    def test_roll_range(self):
        from agent.tools.dice_tool import roll_d100
        for _ in range(500):
            assert 1 <= roll_d100() <= 100
            assert 1 <= roll_d100(bonus_dice=2) <= 100
            assert 1 <= roll_d100(penalty_dice=2) <= 100
