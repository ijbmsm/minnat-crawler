"""큰 이슈 — 묶기·재기·판정 정리 (네트워크 없이)."""
from datetime import date

import big_stories as bs


def _h(title, outlet, when="2026-12-13T09:00:00+09:00"):
    return {"url": f"https://x/{outlet}/{hash(title)}", "title": title, "summary": "", "outlet": outlet,
            "published_at": when}


FILLER = [
    "환율 1400원대 등락", "프로야구 FA 시장 개장", "서울 아파트값 3주 연속 상승", "반도체 수출 증가세 이어져",
    "미국 연준 금리 동결 전망", "겨울 독감 환자 늘어", "수능 성적 발표 앞두고 입시 설명회", "전기차 보조금 개편안",
    "한파 특보 확대", "카카오 새 서비스 공개", "삼성전자 인사 단행", "중국 경기 둔화 우려", "일본 엔화 약세 지속",
    "프리미어리그 손흥민 결장", "넷플릭스 신작 공개", "교통사고 사망자 감소", "고속도로 정체 예상",
    "청년 취업률 소폭 개선", "물가 상승률 둔화", "부동산 대출 규제 강화", "가자지구 휴전 협상 재개",
    "우크라이나 전선 교착", "AI 반도체 투자 확대", "편의점 매출 증가", "공항 이용객 역대 최다",
]


def test_norm_title_strips_tags():
    assert bs.norm_title("[속보] [단독] 국세청 세무조사") == "국세청 세무조사"


def test_cluster_groups_same_event_across_outlets():
    rows = [
        _h("국세청, 유명 앱 세무냥 세무조사 착수", "연합뉴스"),
        _h("세무냥 세무조사 착수…국세청 전방위 점검", "한겨레"),
        _h("국세청 '세무냥' 세무조사 돌입", "조선일보"),
        _h("세무냥 운영사에 국세청 세무조사", "동아일보"),
        _h("코스피 2% 하락 마감", "매일경제"),
        _h("내일 전국 눈 소식", "SBS"),
    ] + [_h(t, f"기타{i}") for i, t in enumerate(FILLER)]
    groups = bs.cluster_headlines(rows, min_outlets=4)
    assert len(groups) == 1
    assert {r["outlet"] for r in groups[0]} == {"연합뉴스", "한겨레", "조선일보", "동아일보"}


def test_cluster_needs_distinct_outlets():
    rows = [_h(f"세무냥 세무조사 착수 {i}", "연합뉴스") for i in range(6)]
    assert bs.cluster_headlines(rows, min_outlets=4) == []


def test_relevant_needs_all_anchors_ignoring_spaces():
    a = {"title": "세무 냥 운영사 국세청 조사", "summary": ""}
    assert bs.relevant(a, ["세무냥", "국세청"])
    assert not bs.relevant(a, ["세무냥", "검찰"])
    assert not bs.relevant(a, [])


def _arts(per_day: dict[str, int], outlets: int = 20):
    out = []
    k = 0
    for d, n in per_day.items():
        for _ in range(n):
            out.append({"published_at": f"{d}T10:00:00+09:00", "outlet": f"매체{k % outlets}"})
            k += 1
    return out


def test_measure_counts_window_and_active_days():
    arts = _arts({"2026-12-01": 50, "2026-12-12": 40, "2026-12-13": 30, "2026-12-14": 2})
    major = {f"매체{i}" for i in range(10)}
    ev = bs.measure(arts, date(2026, 12, 14), major=major)
    assert ev["articles"] == 72          # 12-01 은 창 밖
    assert ev["major_articles"] == 32    # 매체0~9 만
    assert ev["active_days"] == 2        # 14일은 주요 매체 기사가 2건뿐
    assert ev["days"] == 3
    assert ev["major_outlets"] == 10
    assert ev["first"] == "2026-12-12" and ev["peak_day"] == "2026-12-12"


def test_active_days_ignore_trickle_around_spike():
    # 통계 발표 하루에 몰리고 다른 날은 몇 건씩 — 하루짜리로 본다
    major = {f"매체{i}" for i in range(20)}
    arts = _arts({"2026-12-13": 4, "2026-12-14": 60}, outlets=20)
    ev = bs.measure(arts, date(2026, 12, 14), major=major)
    assert ev["active_days"] == 1
    arts = _arts({"2026-12-12": 15, "2026-12-13": 4, "2026-12-14": 60}, outlets=20)
    assert bs.measure(arts, date(2026, 12, 14), major=major)["active_days"] == 2


def test_is_big_rejects_one_day_spike():
    spike = {"articles": 300, "major_articles": 80, "outlets": 40, "major_outlets": 12, "active_days": 1}
    assert not bs.is_big(spike)
    assert bs.is_big({**spike, "active_days": 2})
    assert not bs.is_big({**spike, "active_days": 3, "articles": 59})
    assert not bs.is_big({**spike, "active_days": 3, "outlets": 14})
    # 지역지 보도자료가 대부분인 홍보 기사
    assert not bs.is_big({**spike, "active_days": 7, "major_articles": 12})


def test_clean_judgement():
    raw = {"same_event": True, "members": [0, 2, 9, -1], "section": "경제", "title": "'세무냥' 세무조사",
           "query": "세무냥 세무조사", "anchors": ["세무냥", "정부"]}
    jd = bs.clean_judgement(raw, 5)
    assert jd["members"] == [0, 2]
    assert jd["anchors"] == ["세무냥"]       # 흔한 낱말은 뺀다
    assert jd["title"] == "세무냥 세무조사"   # 따옴표 뺀다
    assert bs.clean_judgement({**raw, "same_event": False}, 5) is None
    assert bs.clean_judgement({**raw, "anchors": ["정부"]}, 5) is None


def test_match_known_by_anchor_share():
    stories = [{"anchors": ["세무냥"], "title": "a"}, {"anchors": ["가자지구"], "title": "b"}]
    g = [{"title": "세무냥 조사"}, {"title": "세무냥 해명"}, {"title": "다른 일"}]
    assert bs.match_known(g, stories)["title"] == "a"
    assert bs.match_known([{"title": "무관"}], stories) is None


def test_flow_due():
    arts = [{"published_at": "2026-12-13T10:00:00+09:00"}] * 10
    assert bs.flow_due(None, arts)
    fp = bs.fingerprint(arts)
    assert not bs.flow_due(fp, arts)
    assert bs.flow_due(fp, arts + [{"published_at": "2026-12-14T10:00:00+09:00"}])
    assert bs.flow_due(fp, arts * 2)


def test_slug_stable():
    a = bs.story_slug("IT·과학", ["b", "a"], "2026-12-10")
    assert a == bs.story_slug("IT·과학", ["a", "b"], "2026-12-10")
    assert a.startswith("tech-")


def test_flow_schema_uses_groups():
    from storyline_flow import build_schema
    s = build_schema(bs.GROUPS)
    assert "기업" in s["properties"]["beats"]["items"]["properties"]["party"]["enum"]


def test_politics_markers_override():
    titles = ["서울중앙지법 부장판사회의, 대법원장 탄핵 대응 논의", "부장판사회의 정족수 미달", "법관들 탄핵소추 유감"]
    assert bs.politics_share(titles) >= 0.4
    assert bs.politics_share(["쿠팡 개인정보 유출 조사", "챗GPT 새 모델 공개"]) == 0
