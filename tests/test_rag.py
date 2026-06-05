from services.rag_service import _rrf_fusion


def make_result(content: str, page: str = "1") -> dict:
    """快捷构造测试数据"""
    return {"content": content, "score": 0.0, "page": page}


class TestRRFFusion:
    """倒数排名融合"""

    def test_merge_two_sources(self):
        """两边各有结果，合并后应包含来自两边的数据"""
        a = [make_result("aaa content"), make_result("bbb content")]
        b = [make_result("ccc content"), make_result("ddd content")]
        merged = _rrf_fusion(a, b)
        assert len(merged) == 4

    def test_duplicate_in_both_lists_ranked_higher(self):
        """相同文档出现在两路中，排名应比只出现在一路的更高"""
        shared = make_result("射手技能涵盖多种远程武器")
        a = [shared, make_result("aaa 无关")]
        b = [shared, make_result("bbb 无关")]

        merged = _rrf_fusion(a, b)

        # shared 在两路都排第1 → RRF 得分 = 1/61 + 1/61 = 0.03278
        # aaa 只在 a 排第2               → RRF 得分 = 1/62      = 0.01613
        # 所以 shared 应该排第一
        assert merged[0]["content"] == shared["content"], "出现在两路的文档应排第一"

    def test_duplicate_key_is_first_100_chars(self):
        """去重 key 是 content 的前100字，内容相同但超过100字时应视为同一篇"""
        text = "A" * 200
        a = [make_result(text)]
        b = [make_result(text)]
        merged = _rrf_fusion(a, b)
        assert len(merged) == 1  # 前100字相同，去重成功

    def test_duplicate_first_100_same_but_different_full(self):
        """前100字相同但后面不同的两篇文档，会被视为同一篇"""
        shared_prefix = "X" * 100
        a = [make_result(shared_prefix + "aaa")]
        b = [make_result(shared_prefix + "bbb")]
        merged = _rrf_fusion(a, b)
        assert len(merged) == 1  # 前100字相同 → 合并为一条

    def test_empty_inputs(self):
        """空列表也不应崩溃"""
        merged = _rrf_fusion([], [])
        assert merged == []

    def test_one_side_empty(self):
        """一边有结果，一边为空"""
        a = [make_result("only from a")]
        merged = _rrf_fusion(a, [])
        assert len(merged) == 1
        assert merged[0]["content"] == "only from a"

    def test_ranking_order_preserved(self):
        """单路结果：原始排名应保持不变"""
        a = [make_result("first"), make_result("second"), make_result("third")]
        merged = _rrf_fusion(a, [])
        assert [m["content"] for m in merged] == ["first", "second", "third"]
