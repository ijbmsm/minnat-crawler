"""커뮤니티 반응 — 파싱·시각·낱말 맞추기·판정 정리·집계 (네트워크 없이)."""
from datetime import datetime
from pathlib import Path

import community_reactions as cr

FX = Path(__file__).parent / "fixtures" / "community"
NOW = datetime(2026, 12, 14, 15, 10, tzinfo=cr.KST)


def _fx(name):
    return (FX / f"{name}.html").read_text(encoding="utf-8")


def test_parse_time_forms():
    assert cr.parse_time("14:25", NOW) == datetime(2026, 12, 14, 14, 25, tzinfo=cr.KST)
    # 지금보다 늦은 시각은 어제 글
    assert cr.parse_time("23:50", NOW).day == 13
    assert cr.parse_time("26.02.27 13:08:30", NOW) == datetime(2026, 2, 27, 13, 8, 30, tzinfo=cr.KST)
    assert cr.parse_time("2026-12-14 14:53:53", NOW).minute == 53
    assert cr.parse_time("2026.12.13", NOW).day == 13
    assert cr.parse_time("12/12", NOW) == datetime(2026, 12, 12, tzinfo=cr.KST)
    assert cr.parse_time("12/30", NOW.replace(month=1, day=1)).year == 2025
    assert cr.parse_time("어제", NOW) is None


def test_parse_ruliweb_skips_notice_and_author():
    rows = cr.parse_ruliweb(_fx("ruliweb"), NOW)
    assert [r["post_id"] for r in rows] == ["38845215", "38845100"]
    a = rows[0]
    assert a["title"] == "장관 임명 강행하는구나"
    assert a["url"] == "https://bbs.ruliweb.com/community/board/300148/read/38845215"
    assert a["comments"] == 12 and a["views"] == 4 and a["likes"] == 0
    assert rows[1]["views"] == 1208 and rows[1]["likes"] == 1
    assert "테스트닉" not in str(rows)


def test_parse_bobaedream():
    rows = cr.parse_bobaedream(_fx("bobaedream"), NOW)
    assert rows[0]["post_id"] == "1065244"
    assert rows[0]["comments"] == 2 and rows[0]["likes"] == 2 and rows[0]["views"] == 152
    assert rows[0]["url"] == "https://www.bobaedream.co.kr/view?code=politic&No=1065244"
    assert rows[1]["title"] == "조희대 탄핵 표결 앞두고"
    assert rows[1]["posted_at"].day == 12


def test_parse_ppomppu_skips_notice():
    rows = cr.parse_ppomppu(_fx("ppomppu"), NOW)
    assert len(rows) == 1
    r = rows[0]
    assert r["post_id"] == "732480" and r["comments"] == 3 and r["likes"] == 2 and r["views"] == 1034
    assert r["posted_at"] == datetime(2026, 12, 14, 13, 8, 30, tzinfo=cr.KST)
    assert "?" in r["url"] and "no=732480" in r["url"]


def test_parse_clien_canonical_url_and_no_author():
    rows = cr.parse_clien(_fx("clien"), NOW)
    assert len(rows) == 1
    r = rows[0]
    assert r["url"] == "https://www.clien.net/service/board/park/19307927"
    assert r["comments"] == 4 and r["likes"] == 6 and r["views"] == 507
    assert "someone" not in str(r)


STORIES = [
    {"slug": "cho", "title": "조희대 탄핵소추", "match_keywords": ["조희대", "탄핵소추"], "people": [{"name": "조희대"}]},
    {"slug": "han", "title": "한준호 청문회 공방", "match_keywords": ["한준호", "청문회", "임명"], "people": []},
]


def test_keyword_match_needs_two_distinct_hits_and_no_tie():
    assert cr.keyword_match("한준호 임명 강행", STORIES) == "han"
    assert cr.keyword_match("한준호 근황", STORIES) is None          # 하나만
    # 각 사안 두 개씩 맞으면 동점 → 붙이지 않는다
    assert cr.keyword_match("조희대 탄핵소추 vs 한준호 임명", STORIES) is None


def test_clean_judgements_drops_bad_items():
    raw = {"items": [
        {"i": 0, "s": 1, "stance": "pro_gov"},
        {"i": 0, "s": 0, "stance": "pro_opp"},    # 중복
        {"i": 1, "s": 9, "stance": "neutral"},    # 없는 사안 → -1
        {"i": 2, "s": 0, "stance": "angry"},      # 모르는 성향
        {"i": 7, "s": 0, "stance": "neutral"},    # 범위 밖
    ]}
    assert cr.clean_judgements(raw, 3, 2) == {0: (1, "pro_gov"), 1: (-1, "neutral")}


def test_clean_summary_rejects_quotes_and_copied_titles():
    titles = ["대통령이 결국 장관 임명 강행했네요"]
    assert cr.clean_summary("임명 강행을 두고 비판하는 글이 많다.", titles)
    assert cr.clean_summary("“강행” 이라는 말이 많다", titles) is None
    assert cr.clean_summary("대통령이 결국 장관 임명 강행했네요 라는 글이 많다", titles) is None


def _p(source, pid, slug, stance, matched_by="ai", comments=0):
    return {"source": source, "post_id": str(pid), "url": f"https://x/{source}/{pid}", "title": f"t{pid}",
            "posted_at": "2026-12-14T10:00:00+09:00", "views": 10, "comments": comments,
            "storyline_slug": slug, "stance": stance, "matched_by": matched_by}


def test_build_reactions_hides_small_stance_and_never_for_keyword_sources():
    posts = [_p("ruliweb", i, "han", "pro_gov" if i < 4 else "pro_opp", comments=i) for i in range(6)]
    posts += [_p("ruliweb", 100 + i, "cho", "neutral") for i in range(2)]
    posts += [_p("clien", 200 + i, "han", None, "keyword") for i in range(9)]
    rows = {(r["storyline_slug"], r["source"]): r for r in cr.build_reactions(posts)}
    han = rows[("han", "ruliweb")]
    assert han["post_count"] == 6 and han["pro_gov"] == 4 and han["pro_opp"] == 2 and han["show_stance"]
    assert len(han["links"]) == cr.TOP_LINKS and han["links"][0]["url"].endswith("/5")
    assert not rows[("cho", "ruliweb")]["show_stance"]
    clien = rows[("han", "clien")]
    assert clien["post_count"] == 9 and clien["judged_count"] == 0 and not clien["show_stance"]
    assert "title" not in str(han["links"])


def test_build_leans_counts_only_ai_sources_and_excludes_non_political():
    posts = [_p("ruliweb", i, None, "pro_gov") for i in range(20)]
    posts += [_p("ruliweb", 50 + i, None, "not_political") for i in range(40)]
    posts += [_p("ruliweb", 100 + i, None, "pro_opp") for i in range(12)]
    posts += [_p("clien", i, "han", None, "keyword") for i in range(50)]
    leans = cr.build_leans(posts)
    assert len(leans) == 1
    l = leans[0]
    assert l["source"] == "ruliweb" and l["n"] == 32 and l["not_political"] == 40 and l["show"]


def test_clean_screen():
    raw = {"items": [{"i": 0, "s": 1, "political": True}, {"i": 1, "s": 9, "political": False},
                     {"i": 2, "s": -1, "political": False}, {"i": 0, "s": 0, "political": True},
                     {"i": 5, "s": 0, "political": True}, {"i": 3, "s": 0, "political": "y"}]}
    out = cr.clean_screen(raw, 4, 2)
    assert out == {0: (1, True), 1: (-1, False), 2: (-1, False)}
    # 사안에 붙은 글은 정치 글로 본다
    assert cr.clean_screen({"items": [{"i": 0, "s": 0, "political": False}]}, 1, 1) == {0: (0, True)}


def test_pick_for_stance():
    import random
    rows = [{"id": i, "source": "ruliweb" if i % 2 else "bobaedream"} for i in range(20)]
    screened = [(rows[0], 0, True), (rows[1], 1, True)] + [(r, -1, True) for r in rows[2:16]] \
        + [(r, -1, False) for r in rows[16:]]
    picked = cr.pick_for_stance(screened, 100, 3, random.Random(1))
    assert picked[:2] == [rows[0], rows[1]]
    assert len(picked) == 2 + 3 + 3
    assert all(r["id"] < 16 for r in picked)
    assert cr.pick_for_stance(screened, 1, 3, random.Random(1)) == [rows[0]]
    assert cr.pick_for_stance(screened, -5, 3, random.Random(1)) == []


def test_ppomppu_off():
    assert "ppomppu" not in cr.SOURCE_ORDER
    assert any("뽐뿌" in e["name"] for e in cr.EXCLUDED)


def test_parse_82cook_skips_notice_and_author():
    rows = cr.parse_82cook(_fx("82cook"), NOW)
    assert [r["post_id"] for r in rows] == ["4271893", "4271891"]
    a = rows[0]
    assert a["title"] == "장관 임명 어떻게 보세요"
    assert a["url"] == "https://www.82cook.com/entiz/read.php?bn=15&num=4271893"
    assert a["comments"] == 6 and a["views"] == 1193
    assert a["posted_at"] == datetime(2026, 12, 14, 14, 27, 26, tzinfo=cr.KST)
    assert rows[1]["comments"] == 0
    assert "테스트닉" not in str(rows) and "다른닉" not in str(rows)


def test_parse_inven_strips_category_and_skips_notice():
    rows = cr.parse_inven(_fx("inven"), NOW)
    assert [r["post_id"] for r in rows] == ["2766461", "2766460"]
    a = rows[0]
    assert a["title"] == "청문회 오늘 끝났네"
    assert a["comments"] == 3 and a["views"] == 1308 and a["likes"] == 2
    assert a["posted_at"] == datetime(2026, 12, 14, 10, 26, tzinfo=cr.KST)
    assert rows[1]["title"] == "오늘 점심 뭐 먹지" and rows[1]["posted_at"].day == 13
    assert "테스트닉" not in str(rows)


def test_parse_ilbe_skips_notice_ad_and_preview():
    rows = cr.parse_ilbe(_fx("ilbe"), NOW)
    assert [r["post_id"] for r in rows] == ["11626825899", "11626822594"]
    a = rows[0]
    assert a["title"] == "탄핵 표결 결과 보고" and a["comments"] == 4 and a["views"] == 1187 and a["likes"] == 2
    assert a["url"] == "https://www.ilbe.com/view/11626825899"
    assert "미리보기" not in str(rows) and "테스트닉" not in str(rows)


def test_parse_paxnet_skips_notice_and_author():
    rows = cr.parse_paxnet(_fx("paxnet"), NOW)
    assert [r["post_id"] for r in rows] == ["150357590633023", "150357590631563"]
    a = rows[0]
    assert a["title"] == "청문회 끝나고 임명 강행"
    assert a["url"] == "https://www.paxnet.co.kr/tbbs/view?id=N00802&seq=150357590633023"
    assert a["views"] == 1210 and a["likes"] == 4 and a["comments"] == 3
    assert a["posted_at"] == datetime(2026, 12, 14, 11, 34, 18, tzinfo=cr.KST)
    # 날짜를 못 읽으면 None (글은 남긴다)
    assert rows[1]["posted_at"] is None
    assert "테스트닉" not in str(rows) and "someone" not in str(rows)


def test_new_sources_switches():
    assert {"82cook", "inven", "paxnet"} <= set(cr.SOURCE_ORDER)
    # 성향을 잴 수 없는 곳(AI 처리를 막은 곳)은 켜 두지 않는다
    assert all(cr.SOURCES[s]["ai"] for s in cr.SOURCE_ORDER)
    assert "clien" not in cr.SOURCE_ORDER and any("클리앙" in e["name"] for e in cr.EXCLUDED)
    # 일베는 운영자가 켤 때까지 꺼 둔다
    assert "ilbe" not in cr.SOURCE_ORDER
    assert set(cr.SOURCES) == set(cr.PARSERS)


def test_robots_guard(monkeypatch):
    import httpx

    class R:
        def __init__(self, code, text=""):
            self.status_code, self.text = code, text

    pages = {
        "https://a.example/robots.txt": R(200, "User-agent: *\nDisallow: /*?*\n"),
        "https://b.example/robots.txt": R(404),
        "https://c.example/robots.txt": R(403),
    }
    monkeypatch.setattr(httpx, "get", lambda url, **kw: pages[url])
    cr._ROBOTS.clear()
    assert cr.robots_allows("https://a.example/board")
    assert not cr.robots_allows("https://a.example/board?page=2")
    assert cr.robots_allows("https://b.example/x?page=1")
    assert not cr.robots_allows("https://c.example/x")
    cr._ROBOTS.clear()


def test_parse_robots_groups_and_wildcards():
    text = """User-agent: GPTBot
Disallow: /

User-agent: ClaudeBot
User-agent: anthropic-ai
Disallow: /

User-agent: *
Disallow: /tempfile/
Disallow: /entiz/read.php?bn=15&num=1
Allow: /
"""
    rules = cr.parse_robots(text)
    assert cr.robots_path_allowed(rules, "/entiz/enti.php?bn=15&page=2")
    assert not cr.robots_path_allowed(rules, "/tempfile/x")
    # AI 봇 묶음은 우리에게 해당하지 않는다
    assert cr.parse_robots(text, "ClaudeBot")[0] == (False, "/")
    clien = cr.parse_robots("User-agent: *\nDisallow: /*?*\n")
    assert cr.robots_path_allowed(clien, "/service/board/park")
    assert not cr.robots_path_allowed(clien, "/service/board/park?po=1")
    assert not cr.robots_path_allowed(cr.parse_robots("User-agent: *\nDisallow: /"), "/pt?page=2")
    assert cr.robots_path_allowed(cr.parse_robots("User-agent: *\nDisallow: /*.php$"), "/a.php?x=1")


def test_pick_for_stance_round_robins_matched_sources():
    import random
    many = [({"id": i, "source": "ruliweb"}, 0, True) for i in range(10)]
    few = [({"id": 100, "source": "82cook"}, 0, True), ({"id": 101, "source": "paxnet"}, 1, True)]
    picked = cr.pick_for_stance(many + few, 3, 0, random.Random(1))
    assert {r["source"] for r in picked} == {"82cook", "paxnet", "ruliweb"}
