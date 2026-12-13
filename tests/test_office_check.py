"""직함 사실 검사 — "이 대통령" 을 이준석으로 푼 문장이 운영에 실렸다 (2026-09~10)."""
from office_check import repair_president_titles, wrong_president_titles

POSITIONS = {
    "이재명": "대통령",
    "이준석": "대표",
    "윤석열": "전 대통령",
    "강훈식": "비서실장",
    "한덕수": "전 국무총리",
    "김성수": "의원",
}


class TestWrong:
    def test_대통령이_아닌_사람을_대통령이라_부르면_잡는다(self):
        assert wrong_president_titles("이준석 대통령이 김성수를 임명했다", POSITIONS) == ["이준석 대통령"]

    def test_전_대통령도_잡는다(self):
        assert wrong_president_titles("이준석 전 대통령이 순방했다", POSITIONS) == ["이준석 전 대통령"]

    def test_현직_전직은_통과(self):
        assert wrong_president_titles("이재명 대통령과 윤석열 전 대통령", POSITIONS) == []

    def test_DB에_없는_역대_대통령도_통과(self):
        assert wrong_president_titles("노무현 대통령 서거 기일", POSITIONS | {"노무현": "의원"}) == []

    def test_합성어는_직함이_아니다(self):
        assert wrong_president_titles("강훈식 대통령비서실장이 말했다", POSITIONS) == []
        assert wrong_president_titles("이준석 대통령 후보 시절", POSITIONS) == []
        assert wrong_president_titles("한덕수 대통령 권한대행", POSITIONS) == []
        assert wrong_president_titles("이준석 대통령실 비판", POSITIONS) == []

    def test_조사는_직함이다(self):
        assert wrong_president_titles("이준석 대통령은", POSITIONS) == ["이준석 대통령"]
        assert wrong_president_titles("이준석 대통령의 순방", POSITIONS) == ["이준석 대통령"]

    def test_DB에_없는_이름은_판단하지_않는다(self):
        assert wrong_president_titles("트럼프 대통령과 마크롱 대통령", POSITIONS) == []

    def test_이름_일부가_겹쳐도_오탐하지_않는다(self):
        assert wrong_president_titles("박이준석 대통령", POSITIONS) == []


class TestRepair:
    def test_성으로_부른_원문이면_현직으로_고친다(self):
        out, fixed, left = repair_president_titles(
            "이준석 대통령, 김성수 대법관 임명장 수여", POSITIONS, "李대통령, 김성수 대법관에 임명장")
        assert out == "이재명 대통령, 김성수 대법관 임명장 수여"
        assert fixed == ["이준석 대통령"] and left == []

    def test_원문에_근거가_없으면_고치지_않는다(self):
        out, fixed, left = repair_president_titles("이준석 대통령이 말했다", POSITIONS, "개혁신당 대표가 말했다")
        assert out == "이준석 대통령이 말했다" and left == ["이준석 대통령"]

    def test_성이_다르면_고치지_않는다(self):
        pos = POSITIONS | {"한동훈": "전 대표"}
        _, fixed, left = repair_president_titles("한동훈 대통령", pos, "이 대통령")
        assert fixed == [] and left == ["한동훈 대통령"]

    def test_고칠_것이_없으면_그대로(self):
        assert repair_president_titles("이재명 대통령", POSITIONS, "") == ("이재명 대통령", [], [])


class TestOrphans:
    def test_묶음에_없는_보이는_사안만_내린다(self):
        from storyline_builder import orphan_ids
        rows = [
            {"id": "a", "hidden": False},
            {"id": "b", "hidden": False},
            {"id": "c", "hidden": True},
        ]
        assert orphan_ids(rows, {"a"}) == ["b"]

    def test_전부_살아있으면_없다(self):
        from storyline_builder import orphan_ids
        assert orphan_ids([{"id": "a"}], {"a"}) == []


class TestFetchAll:
    def test_천_건이_넘어도_끝까지_받는다(self):
        from db import fetch_all
        data = list(range(2345))
        assert fetch_all(lambda a, b: data[a:b + 1], page=1000) == data

    def test_딱_떨어져도_멈춘다(self):
        from db import fetch_all
        data = list(range(2000))
        calls = []
        def q(a, b):
            calls.append(a)
            return data[a:b + 1]
        assert fetch_all(q, page=1000) == data and calls == [0, 1000, 2000]


def test_묶음을_절반도_못_남기면_내리지_않는다():
    from storyline_builder import should_hide_orphans
    assert should_hide_orphans(96, 96)
    assert should_hide_orphans(50, 96)
    assert not should_hide_orphans(10, 96)
    assert not should_hide_orphans(0, 0)
