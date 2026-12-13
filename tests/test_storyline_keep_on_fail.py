"""원고가 실패해도 그 사건을 덮던 옛 사안은 남긴다 (2026-12-14)."""
from storyline_author import is_soft_problem
from storyline_builder import covering_story_ids, orphan_ids


class _Q:
    def __init__(self, rows):
        self.rows, self.ids = rows, None

    def select(self, *_):
        return self

    def in_(self, _col, ids):
        self.ids = set(ids)
        return self

    def execute(self):
        class R:
            pass
        r = R()
        r.data = [x for x in self.rows if x["issue_id"] in self.ids]
        return r


class _Client:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _name):
        return _Q(self.rows)


def test_실패한_묶음의_기사를_덮던_사안은_고아가_아니다():
    links = [{"storyline_id": "old-a", "issue_id": f"i{n}"} for n in range(60)]
    links += [{"storyline_id": "other", "issue_id": "z1"}]
    kept = covering_story_ids(_Client(links), [f"i{n}" for n in range(60)] + [None])
    assert kept == {"old-a"}
    rows = [{"id": "old-a", "hidden": False}, {"id": "other", "hidden": False}]
    assert orphan_ids(rows, kept) == ["other"]


def test_끝말_반복만_부드러운_흠이다():
    assert is_soft_problem("같은 끝말 '했다' 이 세 번 연달아")
    assert not is_soft_problem("'이준석 대통령' — 이 사람은 대통령이 아니다")
    assert not is_soft_problem("기 장이 결과를 말한다")


def test_새_사안이_이어받은_옛_사안만_내린다():
    from storyline_builder import superseded
    links = [{"storyline_id": "new", "issue_id": i} for i in ("a", "b", "c")]
    links += [{"storyline_id": "old-merged", "issue_id": i} for i in ("a", "b", "x")]   # 2/3 이어받음
    links += [{"storyline_id": "old-alone", "issue_id": i} for i in ("p", "q", "r")]    # 0/3
    out = superseded(["old-merged", "old-alone", "old-empty"], links, {"new"})
    assert set(out) == {"old-merged", "old-empty"}
