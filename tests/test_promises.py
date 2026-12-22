"""공약 상태 갱신 — 제목 규칙만으로, 확정 보도 2곳 이상일 때 앞으로만 옮긴다."""
from promises import decide, match_news, updated_detail

RULE = [{"re": "포괄임금.{0,30}(본회의 통과|국회 통과)", "to": "fulfilled"}]
P = {"id": "p1", "promise": "포괄임금제 금지 명문화", "status": "ongoing", "detail": "논의 중.",
     "watch_re": "포괄임금", "auto_rules": RULE}


def row(title, src, url, when="2026-12-22T01:00:00+00:00"):
    return {"title": title, "source_name": src, "source_url": url, "published_at": when}


def test_two_outlets_required():
    one = [row("포괄임금 금지 근로기준법 개정안 본회의 통과", "연합뉴스", "a")]
    assert decide(P, one) is None
    two = one + [row("'공짜노동' 포괄임금 금지법 국회 통과", "뉴시스", "b", "2026-12-22T02:00:00+00:00")]
    got = decide(P, two)
    assert got["to"] == "fulfilled"
    assert got["url"] == "a" and got["date"] == "2026-12-22"


def test_same_outlet_twice_is_one():
    rows = [row("포괄임금 금지법 본회의 통과", "뉴시스", "a"),
            row("[속보] 포괄임금 금지법 본회의 통과", "뉴시스", "b")]
    assert decide(P, rows) is None


def test_not_final_titles_ignored():
    rows = [row("노동장관 \"포괄임금 금지법 국회 통과해야\"", "연합뉴스", "a"),
            row("포괄임금 금지법 국회 통과 촉구 기자회견", "뉴시스", "b"),
            row("포괄임금 금지법 연내 국회 통과될까?", "한겨레", "c")]
    assert decide(P, rows) is None


def test_only_forward():
    done = dict(P, status="fulfilled")
    rows = [row("포괄임금 금지법 본회의 통과", "연합뉴스", "a"), row("포괄임금 금지법 국회 통과", "뉴시스", "b")]
    assert decide(done, rows) is None
    assert decide(dict(P, status="broken"), rows) is None   # 판정된 건 자동으로 안 건드린다


def test_not_re_excludes():
    p = dict(P, promise="정년 연장", watch_re="정년 ?연장", auto_rules=[{
        "re": "(법정 ?정년|정년 ?연장 ?(법|개정안)).{0,25}(본회의 통과|국회 통과)",
        "to": "fulfilled", "not_re": "공무원|경찰"}])
    rows = [row("공무원 정년 연장법 본회의 통과", "연합뉴스", "a"),
            row("경찰 정년 연장법 국회 통과", "뉴시스", "b")]
    assert decide(p, rows) is None


def test_match_news_and_milestone():
    rows = [row("포괄임금 금지법 소위 통과", "연합뉴스", "a"), row("아동수당 확대", "뉴시스", "b"),
            row("포괄임금 금지법 소위 통과", "연합뉴스", "a")]
    news = match_news(P, rows)
    assert len(news) == 1 and news[0]["milestone"] == "소위 통과" and news[0]["promise_id"] == "p1"


def test_bad_regex_is_skipped():
    p = dict(P, watch_re="(", auto_rules=[{"re": "(", "to": "fulfilled"}])
    rows = [row("포괄임금", "연합뉴스", "a"), row("포괄임금", "뉴시스", "b")]
    assert match_news(p, rows) == [] and decide(p, rows) is None


def test_detail_note():
    move = {"to": "fulfilled", "title": "포괄임금 금지법 본회의 통과", "source_name": "연합뉴스", "date": "2026-12-22"}
    assert updated_detail("논의 중.", move) == "논의 중. (자동 갱신 2026-12-22: 포괄임금 금지법 본회의 통과 — 연합뉴스)"
