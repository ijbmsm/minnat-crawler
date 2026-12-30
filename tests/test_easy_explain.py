"""쉽게 보기 · 용어 풀이 검사 (네트워크 없이)."""
from datetime import date

import easy_explain as ee

FLOW = {
    "summary": {
        "what": "한준호 행정안전부 장관 후보자가 10일 국회 인사청문회를 치렀다.",
        "now": "민주당은 14일 청문보고서 채택을 추진한다.",
        "as_of": "2026-12-13",
        "what_date": "2026-12-10",
        "sides": [{"who": "국민의힘", "says": "지명을 철회해야 한다."}],
    },
    "beats": [
        {"date": "2026-12-10", "who": "한준호 후보자", "text": "인사청문회에 출석했다."},
        {"date": "2026-12-13", "who": "이재명 대통령", "text": "G20 순방길에 올랐다."},
    ],
}


def _src():
    return ee.story_source("한준호 장관 후보자 청문회", FLOW, "ongoing")


def _raw(**over):
    raw = {
        "one_line": "한준호 후보자가 장관이 되기 전 국회 검증을 받았어요.",
        "why": "행정안전부는 재난 대응과 지방 살림을 맡아요. 누가 장관이 되는지가 그 일에 영향을 줘요.",
        "next": "보통은 국회가 보고서를 내지 않아도 대통령이 장관을 임명할 수 있어요.",
        "next_kind": "procedure",
        "terms": ["청문보고서", "인사청문회", "국민의힘", "없는말"],
    }
    raw.update(over)
    return raw


def test_valid_story_passes_and_filters_terms():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(), src, dates, ee.flow_names(FLOW))
    assert easy is not None, problems
    assert easy["terms"] == ["청문보고서", "인사청문회"]
    assert easy["next_kind"] == "procedure"


def test_rejects_numbers_not_in_source():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(why="예산 3조 원이 걸린 일이에요."), src, dates, set())
    assert easy is None
    assert any("숫자" in p for p in problems)


def test_dates_from_flow_are_allowed():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(next="민주당은 12월 14일 보고서 채택을 추진해요.", next_kind="scheduled"),
                                       src, dates, set())
    assert easy is not None, problems


def test_rejects_unknown_person():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(one_line="홍길동 장관이 사퇴했어요."), src, dates, set())
    assert easy is None
    assert any("사람" in p for p in problems)


def test_rejects_loaded_words_and_cliches():
    src, dates = _src()
    for bad in ["야당의 발목잡기가 이어져요.", "이 일은 중요한 의미가 있어요. 주목돼요."]:
        easy, _ = ee.validate_story(_raw(why=bad), src, dates, set())
        assert easy is None, bad


def test_procedure_must_start_with_botong():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(next="대통령이 곧 임명할 거예요."), src, dates, set())
    assert easy is None
    assert any("보통" in p for p in problems)


def test_none_kind_clears_next():
    src, dates = _src()
    easy, _ = ee.validate_story(_raw(next="아무거나", next_kind="none"), src, dates, set())
    assert easy is not None and easy["next"] == ""


def test_flow_key_changes_with_flow():
    k1 = ee.flow_key("t", FLOW, "ongoing")
    flow2 = {**FLOW, "beats": FLOW["beats"] + [{"date": "2026-12-14", "text": "재가했다"}]}
    assert k1 != ee.flow_key("t", flow2, "ongoing")
    assert k1 == ee.flow_key("t", FLOW, "ongoing")


def test_article_validation():
    a = {"id": "x", "title": "여야, 추경 처리 합의", "summary": "여야가 15일 본회의에서 추경안을 처리하기로 했다.",
         "published_at": "2026-12-12T01:00:00+00:00", "source_name": "연합뉴스", "actor_name": "", "actor_party": ""}
    src, dates = ee.article_source(a)
    easy, problems = ee.validate_article(
        {"one_line": "여야가 15일 추가 예산을 처리하기로 했어요.", "why": "나라가 올해 더 쓸 돈이 정해지는 일이에요.",
         "next": "", "terms": ["추경안", "본회의"]}, a, src, dates)
    assert easy is not None, problems
    assert easy["terms"] == ["추경안", "본회의"]
    easy, problems = ee.validate_article(
        {"one_line": "여야가 20일 처리하기로 했어요.", "why": "x" * 10, "next": "", "terms": []}, a, src, dates)
    assert easy is None


def test_glossary_item_rules():
    ok, p = ee.validate_glossary_item({"term": "재가", "skip": False, "short": "대통령이 서류에 최종 승인하는 것이에요.",
                                       "detail": "장관 임명 같은 일은 대통령이 재가해야 효력이 생겨요.", "aliases": ["재가 결정", "재가"],
                                       "kind": "정부"})
    assert ok and ok["aliases"] == ["재가 결정"], p
    bad, _ = ee.validate_glossary_item({"term": "탄핵", "skip": False, "short": "윤석열 대통령이 받은 것이에요.",
                                        "detail": "", "aliases": [], "kind": "국회"})
    assert bad is None
    skip, _ = ee.validate_glossary_item({"term": "서울", "skip": True, "short": "", "detail": "", "aliases": [], "kind": "사회"})
    assert skip is None


def test_sentence_stats():
    n, avg = ee.sentence_stats("짧아요. 이것도 짧아요.")
    assert n == 2 and avg < 10


def test_allowed_numbers_include_dates():
    nums = ee.allowed_numbers("", [date(2026, 12, 10)])
    assert {"12", "10", "2026"} <= nums


def test_role_not_in_source_is_rejected():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(one_line="한준호 검찰총장이 청문회를 치렀어요."), src, dates, set())
    assert easy is None
    assert any("직함" in p for p in problems)


def test_word_endings_before_role_are_not_people():
    src, dates = _src()
    easy, problems = ee.validate_story(
        _raw(next="보통은 보고서가 채택돼도 대통령이 임명 여부를 정해요.", next_kind="procedure"), src, dates, set())
    assert easy is not None, problems


def test_meta_words_rejected():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(why="자료에는 이유가 나오지 않았어요. 기사에 따르면 논란이 커졌어요."),
                                       src, dates, set())
    assert easy is None
    assert any("가리키는 말" in p for p in problems)


def test_short_article_skipped_without_model_call():
    easy, problems = ee.write_article_easy({"title": "강훈식 사의 표현", "summary": "사진 설명."})
    assert easy is None and problems


def test_bad_next_is_dropped_when_lenient():
    src, dates = _src()
    raw = _raw(next="국회가 다시 논의해요.", next_kind="procedure")
    easy, _ = ee.validate_story(raw, src, dates, set())
    assert easy is None
    easy, problems = ee.validate_story(raw, src, dates, set(), lenient=True)
    assert easy is not None, problems
    assert easy["next"] == "" and easy["next_kind"] == "none"


def test_word_with_particle_not_person():
    src, dates = _src()
    easy, problems = ee.validate_story(_raw(why="소수당 대표가 반대했어요. 보통은 국회와 대통령이 정해요."), src, dates, set())
    assert not any("사람" in p for p in problems), problems


class _Q:
    def __init__(self, rows, log):
        self.rows, self.log = rows, log

    def select(self, *_):
        return self

    def eq(self, *a):
        self.log.append(("eq", a))
        return self

    def in_(self, *a):
        return self

    def gte(self, col, val):
        self.log.append(("gte", col, val))
        return self

    def limit(self, *_):
        return self

    def update(self, payload):
        self.log.append(("update", payload["easy"]["one_line"]))
        return self

    def execute(self):
        class R:
            pass
        r = R()
        r.data = self.rows
        return r


class _Client:
    def __init__(self, rows):
        self.log = []
        self.rows = rows

    def table(self, _):
        return _Q(self.rows, self.log)


def test_refresh_changed_rewrites_only_recent_stale(monkeypatch):
    from datetime import datetime, timezone
    rows = [
        {"id": "a", "slug": "a", "title": "한준호 장관", "status": "ongoing", "flow": FLOW, "easy": {"key": "old"}},
        {"id": "b", "slug": "b", "title": "같은 사안", "status": "ongoing", "flow": FLOW,
         "easy": {"key": ee.flow_key("같은 사안", FLOW, "ongoing")}},
    ]
    client = _Client(rows)
    monkeypatch.setattr(ee, "write_story_easy",
                        lambda t, f, s, model=None, review=True: ({"one_line": f"새 설명 {t}"}, []))
    since = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)
    assert ee.refresh_changed(client, since=since) == 1
    assert ("gte", "updated_at", since.isoformat()) in client.log
    assert ("update", "새 설명 한준호 장관") in client.log
    assert not any(e == ("update", "새 설명 같은 사안") for e in client.log)


def test_예산_문이_막으면_멈추고_실패로_치지_않는다(monkeypatch):
    """2026-12-17: 하루 한도에 걸린 실행이 152건 모두 '모델 호출 실패'로 끝나 워크플로가 빨갛게 됐다."""
    from types import SimpleNamespace as N

    import api_budget

    calls = []

    class Msgs:
        def create(self, **k):
            calls.append(1)
            raise api_budget.BudgetExceeded("easy_explain(우선순위 4): 오늘 $0.93 / 한도 $0.45")

    monkeypatch.setattr(ee, "_get_client", lambda: N(messages=Msgs()))
    monkeypatch.setattr(ee, "BUDGET_STOP", [])
    targets = [{"id": i, "title": f"기사 {i}", "summary": "국회에서 법안이 논의됐다. " * 10} for i in range(5)]
    monkeypatch.setattr(ee, "articles_to_write", lambda *a, **k: targets)
    args = N(ids="", missing=True, days=3, in_stories=False, limit=5, workers=1, model="", apply=False, verbose=False)
    assert ee.run_articles(None, args) == 0
    assert len(calls) == 1          # 한 번 막히면 나머지는 부르지도 않는다


def test_숫자_끝의_0을_지우지_않는다():
    # 자료에 '30'(오늘 날짜)만 있으면 '3' 은 자료에 없는 숫자다
    probs = ee.check_text("예산 3조 원이에요.", "오늘: 2026-12-30", [], "why")
    assert any("숫자" in p for p in probs)
    assert ee.check_text("3.50% 올랐어요.", "자료: 3.5%", [], "why") == []
    assert ee.check_text("100명이 모였다.", "자료: 100명", [], "why") == []
