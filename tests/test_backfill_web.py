"""과거 처분 웹 보충 — 진영·형식·중복·확인 규칙.

진영은 모델이 고르지 않는다. 계보 표가 정한다. 여기가 깨지면 한쪽 처분이 다른 쪽 몫이 된다.
"""
from types import SimpleNamespace

import backfill_web_dispositions as b


def test_camp_from_party_lineage():
    assert b.resolve_camp("새누리당", None)[0] == "red"
    assert b.resolve_camp("자유한국당", "문재인")[0] == "red"  # 당적이 정부보다 먼저
    assert b.resolve_camp("더불어민주당", None)[0] == "blue"
    assert b.resolve_camp("더불어시민당", None)[0] == "blue"


def test_camp_outside_lineage_is_dropped():
    assert b.resolve_camp("정의당", None)[0] is None
    assert b.resolve_camp("국민의당", "문재인")[0] is None
    assert b.resolve_camp("조국혁신당", None)[0] is None


def test_partyless_official_follows_government():
    assert b.resolve_camp("없음", "문재인 정부")[0] == "blue"
    assert b.resolve_camp(None, "윤석열")[0] == "red"
    assert b.resolve_camp("없음", None)[0] is None


def _raw(**kw):
    base = {
        "actor": "홍길동", "position": "의원", "party_at_time": "새누리당", "government": None,
        "category": "criminal_conviction", "criminal_stage": "guilty_1st", "date": "2017-03-02",
        "headline": "홍길동 의원, 1심 벌금형", "summary": "…",
        "sources": ["https://www.yna.co.kr/view/1", "https://namu.wiki/w/x", "https://www.donga.com/a"],
    }
    base.update(kw)
    return base


def test_normalize_keeps_valid_and_strips_wiki():
    r = b.normalize_record(_raw(), 2017)
    assert r and r["camp"] == "red"
    assert all("namu.wiki" not in u for u in r["sources"])


def test_normalize_rejects_wrong_year_stage_and_category():
    assert b.normalize_record(_raw(date="2018-01-01"), 2017) is None
    assert b.normalize_record(_raw(criminal_stage="investigation"), 2017) is None  # 수사는 처분이 아니다
    assert b.normalize_record(_raw(criminal_stage="not_guilty"), 2017) is None
    assert b.normalize_record(_raw(category="controversial_statement"), 2017) is None
    assert b.normalize_record(_raw(sources=["https://namu.wiki/w/x"]), 2017) is None


def test_non_criminal_drops_stage():
    r = b.normalize_record(_raw(category="ethics_violation", criminal_stage="guilty_1st"), 2017)
    assert r and r["criminal_stage"] is None


def test_duplicate_same_actor_stage_within_window():
    r = b.normalize_record(_raw(), 2017)
    near = {"actor": "홍 길동", "category": "criminal_conviction", "criminal_stage": "guilty_1st", "date": "2017-03-20"}
    far = dict(near, date="2017-09-01")
    other_stage = dict(near, criminal_stage="guilty_2nd")
    assert b.is_duplicate(r, [near])
    assert not b.is_duplicate(r, [far])
    assert not b.is_duplicate(r, [other_stage])


def test_confirmation_needs_two_independent_outlets_or_official():
    assert b.confirmed_enough(["https://www.yna.co.kr/a", "https://www.hani.co.kr/b"]) == (True, 3)
    # 같은 계열은 한 곳으로 센다
    assert b.confirmed_enough(["https://www.chosun.com/a", "https://www.tvchosun.com/b"])[0] is False
    assert b.confirmed_enough(["https://www.yna.co.kr/a"])[0] is False
    assert b.confirmed_enough(["https://www.scourt.go.kr/a"]) == (True, 1)


def test_extract_json_array_from_fence_and_prose():
    text = '찾았습니다.\n```json\n[{"actor": "가"}]\n```'
    assert b.extract_json_array(text) == [{"actor": "가"}]
    assert b.extract_json_array('앞말 [{"actor": "나"}] 끝') == [{"actor": "나"}]
    assert b.extract_json_array("없음") == []


def test_spend_counts_tokens_and_searches():
    s = b.Spend(budget=1.0)
    u = SimpleNamespace(input_tokens=100_000, output_tokens=10_000, cache_creation_input_tokens=0,
                        cache_read_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=5))
    cost = s.add("claude-sonnet-5-5", u)
    assert round(cost, 4) == round(0.2 + 0.1 + 0.05, 4)
    assert s.searches == 5
    assert not s.can_afford(0.7)


def test_position_weight_variants():
    assert b.position_weight("전 대통령") == 0.9
    assert b.position_weight("서울시장") == 0.8
    assert b.position_weight("알수없음") == 0.8
