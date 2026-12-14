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
