"""새 묶음이 옛 사안을 이어받는다 (2026-12-14: 한준호 사안 세 벌)."""
from storyline_builder import pick_successor


def test_가장_많이_겹치는_사안을_이어받는다():
    group = {f"i{n}" for n in range(60)}
    shared = {"hanjunho": 38, "gukgam": 9, "budongsan": 1}
    totals = {"hanjunho": 38, "gukgam": 14, "budongsan": 30}
    assert pick_successor(group, shared, totals, set()) == "hanjunho"


def test_이미_다른_묶음의_사안은_이어받지_않는다():
    group = {f"i{n}" for n in range(10)}
    assert pick_successor(group, {"a": 8, "b": 6}, {"a": 8, "b": 6}, {"a"}) == "b"


def test_조금만_겹치면_새_사안이다():
    group = {f"i{n}" for n in range(20)}
    assert pick_successor(group, {"a": 3}, {"a": 40}, set()) is None


def test_내려간_잡동사니_사안은_작은_묶음을_집어삼키지_않는다():
    group = {f"i{n}" for n in range(10)}
    assert pick_successor(group, {"junk": 3}, {"junk": 4}, set(), {"junk"}) is None
    # 김지용 기사 9건이 전부 205건짜리 잡동사니 사안에 있었다
    assert pick_successor({f"j{n}" for n in range(9)}, {"junk": 9}, {"junk": 205}, set(), {"junk"}) is None
    assert pick_successor(group, {"old": 6}, {"old": 7}, set(), {"old"}) == "old"


def test_기사_하나만_겹치면_잇지_않는다():
    assert pick_successor({"i1", "i2"}, {"a": 1}, {"a": 1}, set()) is None
