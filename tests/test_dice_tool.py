from agent.tools.dice_tool import harm_dict_tool, ver_dict_tool


class TestHarmDictTool:
    """伤害计算工具"""

    def test_basic(self):
        """3D6: 3个6面骰，范围 3~18"""
        for _ in range(50):
            result = harm_dict_tool.invoke({"quantity": 3, "value": 6, "fixed_value": 0})
            assert 3 <= result <= 18, f"3D6 结果 {result} 不在 [3, 18] 范围"

    def test_with_fixed(self):
        """2D4+2: 范围 4~10"""
        for _ in range(50):
            result = harm_dict_tool.invoke({"quantity": 2, "value": 4, "fixed_value": 2})
            assert 4 <= result <= 10, f"2D4+2 结果 {result} 不在 [4, 10] 范围"

    def test_zero_quantity(self):
        """0个骰子：应返回 fixed_value"""
        result = harm_dict_tool.invoke({"quantity": 0, "value": 6, "fixed_value": 0})
        assert result == 0

    def test_large_dice(self):
        """10D100+5: 范围 15~1005"""
        for _ in range(30):
            result = harm_dict_tool.invoke({"quantity": 10, "value": 100, "fixed_value": 5})
            assert 15 <= result <= 1005, f"10D100+5 结果 {result} 不在 [15, 1005] 范围"


class TestVerDictTool:
    """技能检定工具"""

    def test_normal_check(self):
        """无奖惩骰：结果在 1~100"""
        for _ in range(50):
            result = ver_dict_tool.invoke({"fixed_value": 0})
            assert 1 <= result <= 100, f"D100 结果 {result} 不在 [1, 100]"

    def test_penalty_dice(self):
        """2个惩罚骰：结果在 1~100"""
        for _ in range(50):
            result = ver_dict_tool.invoke({"fixed_value": -2})
            assert 1 <= result <= 100, f"惩罚骰结果 {result} 不在 [1, 100]"

    def test_bonus_dice(self):
        """2个奖励骰：结果在 1~100"""
        for _ in range(50):
            result = ver_dict_tool.invoke({"fixed_value": 2})
            assert 1 <= result <= 100, f"奖励骰结果 {result} 不在 [1, 100]"

    def test_many_penalty_dice(self):
        """5个惩罚骰：结果仍在 1~100"""
        results = [ver_dict_tool.invoke({"fixed_value": -5}) for _ in range(30)]
        assert all(1 <= r <= 100 for r in results)

    def test_many_bonus_dice(self):
        """5个奖励骰：结果仍在 1~100"""
        results = [ver_dict_tool.invoke({"fixed_value": 5}) for _ in range(30)]
        assert all(1 <= r <= 100 for r in results)

    def test_penalty_higher_than_normal(self):
        """惩罚骰容易出现高值，验证概率倾向"""
        penalty_results = [ver_dict_tool.invoke({"fixed_value": -3}) for _ in range(200)]
        avg_penalty = sum(penalty_results) / 200
        # 3个惩罚骰，平均值应明显偏高（>60）
        assert avg_penalty > 60, f"惩罚骰平均值 {avg_penalty:.1f} 应 >60"

    def test_bonus_lower_than_normal(self):
        """奖励骰容易出现低值，验证概率倾向"""
        bonus_results = [ver_dict_tool.invoke({"fixed_value": 3}) for _ in range(200)]
        avg_bonus = sum(bonus_results) / 200
        # 3个奖励骰，平均值应明显偏低（<40）
        assert avg_bonus < 40, f"奖励骰平均值 {avg_bonus:.1f} 应 <40"
