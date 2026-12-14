import math

from split_mismatched_events import find_outliers, issue_text


def cos(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_splits_only_when_far_from_event_and_representative():
    embs = {
        "rep": [1.0, 0.0],
        "same": [0.95, 0.3],     # 같은 사건
        "far": [0.0, 1.0],       # 다른 사건
    }
    members = [{"id": k} for k in embs]
    out = find_outliers(members, [1.0, 0.0], "rep", embs, cos)
    assert [m["id"] for m, _, _ in out] == ["far"]


def test_keeps_article_close_to_representative_even_if_far_from_event():
    # 사건 임베딩은 대표 기사 본문으로 만들어 글감이 다르다 — 대표 기사와 가까우면 둔다
    embs = {"rep": [0.6, 0.8], "close": [0.6, 0.8]}
    members = [{"id": "rep"}, {"id": "close"}]
    assert find_outliers(members, [1.0, -0.2], "rep", embs, cos) == []


def test_no_event_embedding_means_no_judgment():
    embs = {"rep": [1.0, 0.0], "far": [0.0, 1.0]}
    members = [{"id": "rep"}, {"id": "far"}]
    assert find_outliers(members, None, "rep", embs, cos) == []


def test_never_splits_representative():
    embs = {"rep": [0.0, 1.0], "x": [0.0, 1.0]}
    members = [{"id": "rep"}, {"id": "x"}]
    assert find_outliers(members, [1.0, 0.0], "rep", embs, cos) == []


def test_issue_text_joins_title_and_summary():
    assert issue_text({"title": "가", "summary": "나"}) == "가 나"
    assert issue_text({"title": "가", "summary": None}) == "가"


from split_mismatched_events import plan_event, recluster


def _m(i, day, hour=0):
    return {"id": i, "published_at": f"2026-10-{day:02d}T{hour:02d}:00:00+00:00", "title": i}


def test_recluster_keeps_same_story_together_and_splits_others():
    embs = {
        "a1": [1.0, 0.0, 0.0], "a2": [0.98, 0.1, 0.0], "a3": [0.97, 0.0, 0.1],
        "b1": [0.0, 1.0, 0.0], "b2": [0.1, 0.97, 0.0],
    }
    members = [_m("a1", 1), _m("b1", 1, 5), _m("a2", 2), _m("b2", 2, 3), _m("a3", 3)]
    groups = recluster(members, embs, cos)
    assert sorted(sorted(m["id"] for m in g) for g in groups) == [["a1", "a2", "a3"], ["b1", "b2"]]


def test_recluster_does_not_join_across_long_gap():
    embs = {"x1": [1.0, 0.0], "x2": [1.0, 0.0]}
    groups = recluster([_m("x1", 1), _m("x2", 20)], embs, cos)
    assert len(groups) == 2


def test_plan_event_keeps_representative_group_and_unembedded_articles():
    embs = {"rep": [1.0, 0.0], "same": [0.99, 0.1], "other": [0.0, 1.0]}
    members = [_m("rep", 1), _m("same", 1, 2), _m("other", 1, 3), {"id": "noemb", "published_at": None}]
    keep, moves = plan_event(members, "rep", embs, cos)
    assert sorted(m["id"] for m in keep) == ["noemb", "rep", "same"]
    assert [[m["id"] for m in g] for g in moves] == [["other"]]


def test_plan_event_nothing_to_split():
    embs = {"rep": [1.0, 0.0], "same": [0.99, 0.1]}
    assert plan_event([_m("rep", 1), _m("same", 1, 1)], "rep", embs, cos) == ([], [])


def test_recluster_group_span_counts_from_first_article():
    # 매일 하나씩 이어지는 비슷한 기사도 첫 기사에서 7일을 넘으면 새 묶음
    embs = {f"d{d}": [1.0, 0.0] for d in range(1, 12)}
    members = [_m(f"d{d}", d) for d in range(1, 12)]
    groups = recluster(members, embs, cos)
    assert [len(g) for g in groups] == [8, 3]
