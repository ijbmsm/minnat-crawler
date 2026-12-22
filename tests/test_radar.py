"""이슈 레이더 — 파싱·묶기·문턱·설명 거르기 (네트워크 없이)."""
from datetime import datetime, timedelta, timezone

import radar as rd

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _n(title, outlet, mins=30):
    return {"source": f"news:{outlet}", "kind": "news", "title": title, "url": f"https://n/{outlet}/{abs(hash(title))}",
            "metric": None, "ai_ok": True, "published_at": (NOW - timedelta(minutes=mins)).isoformat()}


def _c(title, board, mins=20, ai=True):
    return {"source": f"community:{board}", "kind": "community", "title": title,
            "url": f"https://c/{board}/{abs(hash(title))}", "metric": 1, "ai_ok": ai, "published_at": None,
            "seen_at": (NOW - timedelta(minutes=mins)).isoformat()}


FILLER = ["환율 1400원대 등락", "프로야구 FA 시장 개장", "서울 아파트값 3주 연속 상승", "반도체 수출 증가세",
          "미국 연준 금리 동결 전망", "겨울 독감 환자 늘어", "전기차 보조금 개편안", "한파 특보 확대",
          "카카오 새 서비스 공개", "중국 경기 둔화 우려", "넷플릭스 신작 공개", "물가 상승률 둔화"]


def test_parse_ruliweb_strips_rank_and_comment_count():
    html = '''<a class="deco" href="https://bbs.ruliweb.com/best/board/300143/read/12345?m=all">17 이상민 징역 9년 확정 (52)</a>
              <a href="/best/board/300143">게시판</a>
              <a href="https://bbs.ruliweb.com/best/board/300143/read/12346">공지 이용 규칙 안내</a>'''
    rows = rd.parse_board("ruliweb", html)
    assert [r["title"] for r in rows] == ["이상민 징역 9년 확정"]
    assert rows[0]["ai_ok"] is True and rows[0]["url"].endswith("/read/12345")


def test_ai_blocked_boards_are_not_fetched():
    assert not {"theqoo", "instiz", "dcbest"} & set(rd.BOARDS)
    assert all(cfg["ai"] for cfg in rd.BOARDS.values())


def test_parse_trends_keyword_and_news():
    xml = """<rss><channel><item><title>이상민</title><ht:approx_traffic>2,000+</ht:approx_traffic>
    <pubDate>Mon, 14 Dec 2026 01:20:00 -0800</pubDate>
    <ht:news_item><ht:news_item_title>이상민 징역 9년 확정</ht:news_item_title>
    <ht:news_item_url>https://news.example/a</ht:news_item_url><ht:news_item_source>연합뉴스</ht:news_item_source></ht:news_item>
    </item></channel></rss>"""
    rows = rd.parse_trends(xml)
    assert rows[0]["title"] == "이상민" and rows[0]["metric"] == 2000
    assert rows[0]["news"][0]["source"] == "news:연합뉴스"


def test_wiki_top_skips_special_pages():
    from datetime import date
    payload = {"items": [{"articles": [{"article": "위키백과:대문", "views": 9}, {"article": "특수:검색", "views": 8},
                                       {"article": "이상민_(1965년)", "views": 7}]}]}
    rows = rd.parse_wiki_top(payload, date(2026, 12, 13))
    assert [r["title"] for r in rows] == ["이상민 (1965년)"]


def test_cluster_joins_news_community_and_trend():
    rows = [_n("이상민 전 장관 징역 9년 확정", "연합뉴스"), _n("대법, 이상민 징역 9년 확정 판결", "한겨레"),
            _n("이상민 징역 9년 확정…내란 가담", "조선일보"), _c("이상민 징역 9년 확정 떴네", "ruliweb"),
            _c("이상민 9년 확정 속보", "ppomppu"),
            {"source": "trend:google", "kind": "trend", "title": "이상민", "url": "t", "metric": 2000, "ai_ok": True,
             "published_at": (NOW - timedelta(minutes=40)).isoformat()}]
    rows += [_n(t, f"o{i % 5}") for i, t in enumerate(FILLER)]
    groups = rd.cluster_signals(rows)
    big = max(groups, key=len)
    kinds = {r["kind"] for r in big}
    assert kinds == {"news", "community", "trend"}
    st = rd.cluster_stats(big, NOW)
    assert st["news_outlets"] == 3 and st["boards"] == 2 and st["trend"]["traffic"] == 2000
    assert rd.passes_gate(st)


def test_gate_rejects_single_board_chatter():
    assert not rd.passes_gate({"news_outlets": 4, "boards": 0, "trend": None})
    st = {"news_outlets": 0, "boards": 1, "trend": None}
    assert not rd.passes_gate(st)
    assert rd.passes_gate({"news_outlets": 1, "boards": 2, "trend": None})


def test_judgement_drops_generic_anchors():
    raw = {"same_event": True, "exclude": False, "members": [0, 1, 9], "section": "사회", "title": "“이상민” 징역 확정",
           "query": "이상민 징역", "anchors": ["논란", "이상민"]}
    j = rd.clean_judgement(raw, 3)
    assert j["anchors"] == ["이상민"] and j["members"] == [0, 1] and j["title"] == "이상민 징역 확정"
    assert rd.clean_judgement({**raw, "anchors": ["논란"]}, 3) is None


def test_same_issue_by_anchor_overlap():
    assert rd.same_issue(["이상민"], ["이상민", "징역"])
    assert not rd.same_issue(["이상민"], ["한준호"])


def _arts():
    return [{"url": f"https://a/{i}", "title": f"이상민 징역 9년 확정 {i}", "summary": "대법원이 12월 14일 확정했다",
             "outlet": o, "published_at": (NOW - timedelta(hours=5 - i)).isoformat()}
            for i, o in enumerate(["연합뉴스", "한겨레", "조선일보", "경향신문"])]


def test_validate_explain_drops_uncited_and_bad_dates():
    raw = {"headline": "이상민 징역 9년 확정", "summary": "대법원이 확정했다",
           "what": [{"text": "대법원이 징역 9년을 확정했다.", "cites": [1, 2]},
                    {"text": "근거 없는 문장.", "cites": []},
                    {"text": "12월 3일 선고가 나왔다.", "cites": [1]}],
           "why": [{"text": "충격적인 판결이다.", "cites": [1]}],
           "trail": [{"ref": 2, "text": "확정 보도"}, {"ref": 9, "text": "없는 번호"}],
           "next": [], "unclear": ["형 집행 시점"]}
    ex, problems = rd.validate_explain(raw, _arts())
    assert [s["text"] for s in ex["what"]] == ["대법원이 징역 9년을 확정했다."]
    assert ex["what"][0]["outlets"] == 2
    assert ex["why"] == [] and len(ex["trail"]) == 1
    assert any("날짜" in p for p in problems)


def test_verdicts_drop_unsupported():
    ex = {"what": [{"text": "a", "cites": [1]}, {"text": "b", "cites": [1]}], "why": [{"text": "c", "cites": [1]}],
          "next": [{"text": "d", "cites": [1]}]}
    ex, kept, dropped = rd.apply_verdicts(ex, {0: "yes", 1: "partial", 2: "partial", 3: "no"})
    assert [s["text"] for s in ex["what"]] == ["a"] and [s["text"] for s in ex["why"]] == ["c"]
    assert ex["next"] == [] and (kept, dropped) == (2, 2)


def test_publish_gate_and_status():
    assert rd.publishable({"articles": 4, "outlets": 3})
    assert not rd.publishable({"articles": 10, "outlets": 2})
    rows = [_n("이상민 징역 확정", f"o{i}", mins=10 + i) for i in range(4)]
    hrs = rd.hourly(rows, ["이상민"], NOW)
    assert sum(b["news"] for b in hrs) == 4
    assert rd.status_for(hrs, NOW, NOW) == "rising"
    assert rd.status_for(hrs, NOW - timedelta(hours=60), NOW) == "past"


def test_slug_stable():
    a = rd.issue_slug("사회", ["이상민", "징역"], NOW)
    assert a == rd.issue_slug("사회", ["징역", "이상민"], NOW) and a.startswith("society-20261214-")


def test_headline_replaced_when_not_supported():
    ex = {"headline": "A가 위반", "summary": "요약", "what": [{"text": "a", "cites": [1]}], "why": [], "next": []}
    out = rd.apply_title_verdicts(dict(ex), {1: "partial", 2: "yes"}, 1, "B 임용 위반 판단")
    assert out["headline"] == "B 임용 위반 판단" and out["summary"] == "요약"
    out = rd.apply_title_verdicts(dict(ex), {1: "yes", 2: "no"}, 1, "x")
    assert out["headline"] == "A가 위반" and out["summary"] == ""


def test_quote_must_be_verbatim_and_speaker_named():
    rows = [{"title": "김어준 \"알바 좀 길게 했네\"", "summary": "김어준은 \"저 정도 숙련도는 아무것도 아니다\"라고 말했다.",
             "outlet": "매일경제", "published_at": "2026-12-14T10:54:00+00:00"},
            {"title": "토스트 영상 화제", "summary": "조회수 3400만", "outlet": "뉴스1",
             "published_at": "2026-12-14T02:00:00+00:00"}]
    ok = rd.check_quote({"speaker": "김어준", "quote": "저 정도 숙련도는 아무것도 아니다", "context": "", "cites": [1, 2]}, rows)
    assert ok and ok["cites"] == [1]
    assert rd.check_quote({"speaker": "김어준", "quote": "숙련도가 대단하다", "context": "", "cites": [1]}, rows) is None
    assert rd.check_quote({"speaker": "홍길동", "quote": "저 정도 숙련도는 아무것도 아니다", "context": "", "cites": [1]}, rows) is None


def test_question_rules():
    q = {"text": "포상금 500만원, 적절하다고 보나요?", "choices": ["적절하다", "과하다", "적절하다"]}
    assert rd.clean_question(q, "사회") == {"text": q["text"], "choices": ["적절하다", "과하다"]}
    assert rd.clean_question(q, "재난·사고") is None
    assert rd.clean_question({"text": "", "choices": []}, "사회") is None


def test_old_version_is_rewritten():
    now = rd._now()
    issue = {"explain": {"version": 1}, "explained_at": rd._iso(now), "explain_count": 3, "signals": {}}
    assert rd.needs_explain(issue, 10, now, 5) is True
    issue["explain"]["version"] = rd.VERSION
    assert rd.needs_explain(issue, 10, now, 5) is False


def test_same_articles_overlap():
    a = {f"u{i}" for i in range(36)}
    b = {f"u{i}" for i in range(13, 49)}          # 23/36 겹침 (유승민 딸 두 건)
    assert rd.same_articles(a, b)
    assert rd.same_articles({"x1", "x2", "x3", "x4"}, {"x1", "x2", "x3", "x4"})   # 여군 4/4
    assert not rd.same_articles({f"u{i}" for i in range(30)}, {"u1", "u2", "z1", "z2", "z3", "z4"})  # 2건만
    assert not rd.same_articles(set(), {"u1"})
    assert not rd.same_articles({f"u{i}" for i in range(10)}, {f"u{i}" for i in range(6, 30)})   # 4/10


def test_keep_of_prefers_visible_then_peak():
    a = {"hidden": False, "explain": {}, "peak_score": 0.07, "first_seen_at": "2026-12-13T07:01:00+00:00"}
    b = {"hidden": False, "explain": {}, "peak_score": 10, "first_seen_at": "2026-12-13T07:01:00+00:00"}
    assert rd.keep_of(a, b) == (b, a)
    c = {"hidden": True, "explain": None, "peak_score": 99}
    assert rd.keep_of(a, c) == (a, c)


# ── 메아리 (2026-12-22 해외 유학생 SNS 정지 누락) ─────────────────────────────

def test_content_words_strips_josa_and_stopwords():
    assert rd.content_words("시국선언문 올린 해외 유학생들, 소셜미디어 계정 정지 당해") >= {"시국선언문", "유학생", "계정", "정지"}
    assert "근황" not in rd.content_words("흔한 SNS 한일전 근황")


def test_echo_pairs_late_community_post_with_day_old_news():
    news = _n("시국선언문 올린 해외 유학생들, 소셜미디어 계정 정지 당해", "조선일보", mins=19 * 60)
    other = [_n(f"대학가 시국선언 확산 {i}", f"o{i}", mins=60 * i) for i in range(10)] + [_n(t, "f") for t in FILLER]
    post = _c("시국선언 참여한 유학생 SNS 줄줄이 정지", "82cook", mins=10)
    gs = rd.echo_groups([news, post] + other, NOW)
    assert len(gs) == 1 and gs[0][0] is post and gs[0][1] is news
    # 6시간 문턱으로는 안 잡히던 묶음이다
    assert rd.cluster_signals([news, post]) == []


def test_echo_needs_a_rare_word_and_three_shared():
    common = [_n(f"대학생 시국선언 확산 정지 계정 {i}", f"o{i}", mins=60 * i) for i in range(10)]
    post = _c("대학생 시국선언 확산", "82cook", mins=10)          # 흔한 낱말만 겹친다
    assert rd.echo_groups(common + [post], NOW) == []
    news = _n("해외 유학생 계정 정지", "조선일보", mins=600)
    weak = _c("유학생 모임 후기", "82cook", mins=10)               # 하나만 겹친다
    assert rd.echo_groups([news, weak], NOW) == []


def test_echo_skips_old_posts_judged_urls_and_old_news():
    news = _n("시국선언문 올린 해외 유학생들, 소셜미디어 계정 정지 당해", "조선일보", mins=19 * 60)
    old_post = _c("시국선언 참여한 유학생 SNS 줄줄이 정지", "82cook", mins=90)
    assert rd.echo_groups([news, old_post], NOW) == []
    post = _c("시국선언 참여한 유학생 SNS 줄줄이 정지", "82cook", mins=10)
    assert rd.echo_groups([news, post], NOW, {news["url"]}) == []
    stale = _n("시국선언문 올린 해외 유학생들, 소셜미디어 계정 정지 당해", "조선일보", mins=60 * (rd.ECHO_HOURS + 1))
    assert rd.echo_groups([stale, post], NOW) == []


def test_echo_born_issue_needs_more_evidence():
    ev = {"articles": 4, "outlets": 3}
    assert rd.publishable(ev) and not rd.publishable(ev, echo=True)
    assert rd.publishable({"articles": 10, "outlets": 7}, echo=True)


def test_judge_answered_flag(monkeypatch):
    monkeypatch.setattr(rd, "_ask", lambda *a, **k: None)
    assert rd.judge(["가", "나"]) is None and rd.JUDGE_ANSWERED is False
    monkeypatch.setattr(rd, "_ask", lambda *a, **k: {"same_event": False})
    assert rd.judge(["가", "나"]) is None and rd.JUDGE_ANSWERED is True
