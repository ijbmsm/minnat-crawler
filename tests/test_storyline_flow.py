"""사안 흐름 검사 — 날짜·인물·근거 기사가 없는 줄을 버리는가.

DMZ 지뢰 사안(2026-12)에서 독자가 "언제 뭐가 있었는지 모르겠다" 고 했다.
흐름은 날짜를 쓰게 하되, 그 날짜가 근거 기사의 보도일(또는 전날)이나 기사가 직접
말한 날이 아니면 버린다. 틀린 날짜가 실린 흐름은 없느니만 못하다.
"""
from datetime import date

from storyline_flow import (
    _dates_said, allowed_dates, is_usable, kst_date, prepare, validate, who_grounded,
)

ARTICLES = [
    {"id": "u1", "published_at": "2026-09-23T22:10:00+00:00",  # KST 9/24 07:10
     "title": "국힘, DMZ 지뢰 사고 조사 지연 비판", "summary": "국민의힘 장동혁 대표는 지난 21일 DMZ에서 일어난 폭발 사고의 현장조사가 늦다고 비판했다.",
     "source_name": "경향신문", "actor_name": "장동혁", "actor_party": "국민의힘"},
    {"id": "u2", "published_at": "2026-09-25T02:00:00+00:00",
     "title": "국방부, 폭발 원인 북한군 지뢰로 특정", "summary": "국방부는 서부전선 폭발 원인을 북한군이 매설한 지뢰로 특정했다.",
     "source_name": "SBS", "actor_name": "", "actor_party": None},
    {"id": "u3", "published_at": "2026-09-26T03:00:00+00:00",
     "title": "민주 \"DMZ 사고 정쟁화\" 국힘 비판", "summary": "더불어민주당 박성준 의원은 국민의힘이 사고를 정쟁화한다고 비판했다.",
     "source_name": "뉴시스", "actor_name": "박성준", "actor_party": "민주당"},
    {"id": "u4", "published_at": "2026-09-24T01:00:00+00:00",
     "title": "국민의힘, 수시먹통·코인과세 공세", "summary": "국민의힘은 수시 원서 접수 먹통과 코인 과세를 두고 정부를 비판했다.",
     "source_name": "경향신문", "actor_name": "장동혁", "actor_party": "국민의힘"},
]


def rows():
    return prepare([dict(a) for a in ARTICLES])


def sid(rs, uid):
    return next(r["_sid"] for r in rs if r["id"] == uid)


def good_raw(rs):
    return {
        "summary": {
            "what": "서부전선 DMZ에서 폭발 사고가 나 장병들이 다쳤다.",
            "what_date": "2026-09-21",
            "sides": [{"who": "국민의힘", "party": "국민의힘", "says": "현장조사가 늦다고 비판한다."},
                      {"who": "더불어민주당", "party": "더불어민주당", "says": "사고를 정쟁화하지 말라고 한다."}],
            "now": "국방부는 원인을 북한군 지뢰로 특정했다.",
        },
        "beats": [
            {"date": "2026-09-24", "kind": "발언", "who": "장동혁", "party": "기타",
             "text": "현장조사가 늦다고 비판했다", "reacts_to": -1, "sources": [sid(rs, "u1")]},
            {"date": "2026-09-25", "kind": "절차", "who": "국방부", "party": "정부",
             "text": "폭발 원인을 북한군 지뢰로 특정했다", "reacts_to": -1, "sources": [sid(rs, "u2")]},
            {"date": "2026-09-26", "kind": "반응", "who": "박성준", "party": "기타",
             "text": "국민의힘이 사고를 정쟁화한다고 비판했다", "reacts_to": 0, "sources": [sid(rs, "u3")]},
        ],
        "off_topic": [sid(rs, "u4")],
    }


class TestDates:
    def test_보도일은_KST로_읽는다(self):
        assert kst_date("2026-09-23T22:10:00+00:00") == date(2026, 9, 24)

    def test_기사가_말한_날을_받는다(self):
        said = _dates_said("지난 21일 DMZ에서", date(2026, 9, 24))
        assert date(2026, 9, 21) in said

    def test_기간_표현은_날짜가_아니다(self):
        assert _dates_said("사고 3일 만에 조사", date(2026, 9, 24)) == set()

    def test_보도일과_전날은_허용(self):
        rs = rows()
        allowed = allowed_dates([r for r in rs if r["id"] == "u2"])
        assert {date(2026, 9, 25), date(2026, 9, 24)} <= allowed
        assert date(2026, 9, 21) not in allowed


class TestValidate:
    def test_정상_원고는_그대로(self):
        rs = rows()
        flow, problems = validate(good_raw(rs), rs)
        assert problems == []
        assert [b["date"] for b in flow["beats"]] == ["2026-09-24", "2026-09-25", "2026-09-26"]
        assert flow["beats"][2]["reacts_to"] == 0
        assert flow["off_topic"] == ["u4"]
        assert flow["summary"]["as_of"] == "2026-09-26"
        assert flow["summary"]["what_date"] == "2026-09-21"

    def test_기사의_소속을_믿는다(self):
        rs = rows()
        flow, _ = validate(good_raw(rs), rs)
        assert flow["beats"][0]["party"] == "국민의힘"
        assert flow["beats"][2]["party"] == "더불어민주당"

    def test_근거_없는_날짜는_버린다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["beats"][1]["date"] = "2026-09-10"
        flow, problems = validate(raw, rs)
        assert len(flow["beats"]) == 2
        assert any("날짜" in p for p in problems)

    def test_기사가_말한_날은_받는다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["beats"].insert(0, {"date": "2026-09-21", "kind": "사건", "who": "장동혁", "party": "국민의힘",
                                "text": "DMZ 폭발 사고 현장조사를 요구했다", "reacts_to": -1,
                                "sources": [sid(rs, "u1")]})
        raw["beats"][3]["reacts_to"] = 1
        flow, problems = validate(raw, rs)
        assert flow["beats"][0]["date"] == "2026-09-21"
        assert problems == []

    def test_근거기사에_없는_인물은_버린다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["beats"][1]["who"] = "한동훈"
        flow, problems = validate(raw, rs)
        assert len(flow["beats"]) == 2
        assert any("한동훈" in p for p in problems)

    def test_없는_기사_id는_버린다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["beats"][0]["sources"] = ["a99"]
        flow, _ = validate(raw, rs)
        assert len(flow["beats"]) == 2

    def test_딴얘기_기사를_근거로_달면_뺀다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["beats"][0]["sources"] = [sid(rs, "u4")]
        flow, _ = validate(raw, rs)
        assert all("u4" not in b["issue_ids"] for b in flow["beats"])

    def test_정렬되면_반응_번호도_따라간다(self):
        rs = rows()
        raw = good_raw(rs)
        # 모델이 순서를 섞어 냈다: 반응(9/26)이 맨 앞, 그 대상(9/24)이 뒤
        b0, b1, b2 = raw["beats"]
        b2 = dict(b2, reacts_to=-1)
        raw["beats"] = [b1, b0, dict(b2)]
        raw["beats"][2]["reacts_to"] = 1  # 장동혁 줄
        flow, _ = validate(raw, rs)
        dates = [b["date"] for b in flow["beats"]]
        assert dates == sorted(dates)
        last = flow["beats"][-1]
        assert flow["beats"][last["reacts_to"]]["who"] == "장동혁"

    def test_요약에_지어낸_날짜는_치명적(self):
        rs = rows()
        raw = good_raw(rs)
        raw["summary"]["now"] = "국방위는 10월 30일 결의문을 채택했다."
        flow, problems = validate(raw, rs)
        assert not is_usable(flow, problems, 3)

    def test_작은_사안은_두_줄도_받는다(self):
        flow = {"beats": [{}, {}]}
        assert is_usable(flow, [], 2)
        assert not is_usable({"beats": [{}]}, [], 1)
        assert not is_usable(flow, [], 3)

    def test_정부는_일반_주체로_받는다(self):
        assert who_grounded("정부", rows()[:1])

    def test_가운뎃점으로_이은_기관은_하나씩_본다(self):
        rs = rows()
        assert who_grounded("국방부·국민의힘", rs)
        assert not who_grounded("국방부·외교부", rs)

    def test_딴얘기가_전부면_무시한다(self):
        rs = rows()
        raw = good_raw(rs)
        raw["off_topic"] = [r["_sid"] for r in rs]
        flow, problems = validate(raw, rs)
        assert flow["off_topic"] == []


class TestWho:
    def test_약칭도_받는다(self):
        rs = rows()
        assert who_grounded("더불어민주당", [r for r in rs if r["id"] == "u3"])

    def test_빈_이름은_안된다(self):
        assert not who_grounded("", rows())


class TestPrepare:
    def test_많으면_날짜_행위자별로_줄인다(self):
        many = [{"id": f"x{i}", "published_at": "2026-10-01T01:00:00+00:00", "title": "t", "summary": "s",
                 "actor_name": "같은사람"} for i in range(50)]
        many += [{"id": f"y{i}", "published_at": f"2026-10-{(i % 28) + 1:02d}T01:00:00+00:00", "title": "t",
                  "summary": "s", "actor_name": f"사람{i}"} for i in range(200)]
        rs = prepare(many)
        assert len(rs) <= 140
        assert sum(1 for r in rs if r["actor_name"] == "같은사람") <= 3
        assert rs[0]["_sid"] == "a1"
