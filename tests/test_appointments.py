"""인사 기록 — LLM 이 뽑은 것을 규칙으로 다시 본다."""
from appointments import candidates, verify

HEADS = [
    {"title": "[속보] 이 대통령, 한준호 행안장관·강유정 문체장관 임명안 재가", "source_name": "뉴시스",
     "source_url": "a", "published_at": "2026-12-14T05:20:00+00:00"},
    {"title": "李대통령, 한준호·강유정 임명안 재가", "source_name": "연합뉴스",
     "source_url": "b", "published_at": "2026-12-14T05:25:00+00:00"},
    {"title": "‘거짓말 논란’ 한준호 임명 강행... 민주당, 인사청문보고서 채택", "source_name": "조선일보",
     "source_url": "c", "published_at": "2026-12-14T04:00:00+00:00"},
    {"title": "이 대통령, 아무개 장관 임명안 재가", "source_name": "뉴시스",
     "source_url": "d", "published_at": "2026-12-14T05:20:00+00:00"},
]
STORIES = "한준호 행정안전부 장관 후보자 인사청문회 이후 공방 학력·경력 과장 의혹"


def test_two_outlets_and_story_required():
    items = [
        {"appointee_name": "한준호", "position": "행정안전부장관", "result": "임명", "headline_ids": [0, 1]},
        {"appointee_name": "강유정", "position": "문화체육관광부장관", "result": "임명", "headline_ids": [0, 1]},
        {"appointee_name": "아무개", "position": "장관", "result": "임명", "headline_ids": [3]},
    ]
    got = verify(items, HEADS, STORIES)
    assert [g["appointee_name"] for g in got] == ["한준호"]   # 강유정은 사안 없음, 아무개는 1곳
    assert got[0]["date"] == "2026-12-14"


def test_forced_only_without_report():
    items = [{"appointee_name": "한준호", "position": "행정안전부장관", "result": "임명 강행",
              "headline_ids": [0, 2]}]
    got = verify(items, HEADS, STORIES)
    assert got[0]["result"] == "임명"   # 보고서가 채택됐다는 제목뿐이다


def test_name_must_be_in_headline():
    items = [{"appointee_name": "홍길동", "position": "장관", "result": "임명", "headline_ids": [0, 1]}]
    assert verify(items, HEADS, "홍길동") == []


def test_candidates_filter():
    rows = HEADS + [{"title": "한준호 임명 여부 주목", "source_url": "e"}, dict(HEADS[0])]
    got = candidates(rows)
    assert [r["source_url"] for r in got] == ["a", "b", "c", "d"]


def test_decide_keeps_history():
    from appointments import decide
    rows = [{"id": "x", "result": "임명", "date": "2025-09-11"}]
    # 1년 뒤 사퇴는 새 줄
    assert decide(rows, {"result": "사퇴", "date": "2026-11-22"}) == ("insert", None)
    # 같은 결과를 다시 보면 건너뜀
    assert decide(rows, {"result": "임명", "date": "2025-09-12"}) == ("skip", None)
    # 며칠 안의 다른 결과는 같은 일을 고쳐 적는 것
    assert decide(rows, {"result": "임명 강행", "date": "2025-09-12"}) == ("update", "x")
    assert decide([], {"result": "임명", "date": "2026-12-14"}) == ("insert", None)
