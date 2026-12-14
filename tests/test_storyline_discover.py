"""사안 발견 — 말뭉치가 커져도 흔한 말이 사안을 만들지 않는다 (2026-12-13: "발의" 267건)."""
from storyline_discover import distinctive_terms, group_events


def ev(i, summary, day=1):
    return {"id": f"e{i:04d}", "summary": summary, "first_reported_at": f"2026-10-{day:02d}T00:00:00Z"}


def test_흔한_말은_비율이_낮아도_절대_상한으로_걸러진다():
    events = [ev(i, f"{i}번째 고유사안{i} 신설 조항") for i in range(300)]
    events += [ev(1000 + i, "군공항 이전 특별법 시행령") for i in range(3)]
    terms = distinctive_terms(events)
    # "신설"·"조항" 은 300건(23%)에 나온다. 비율 상한(35%) 아래지만 절대 상한(80)을 넘는다
    assert "신설" not in terms["e0000"]
    assert "군공항" in terms["e1000"]


def test_의정활동_낱말만_공유하면_묶지_않는다():
    events = [ev(1, "홍길동 산업안전 법안 대표발의"), ev(2, "김철수 문화유산 개정안 대표발의")]
    assert group_events(events) == []


def test_고유명사_둘을_공유하면_묶는다():
    events = [ev(1, "대장동 화천대유 배임 기소"), ev(2, "대장동 화천대유 1심 선고", day=5)]
    groups = group_events(events)
    assert len(groups) == 1 and len(groups[0][1]) == 2
    assert groups[0][0] in ("대장동", "화천대유")


def _filler(n=20):
    # 말뭉치가 작으면 모든 낱말이 "흔한 말" 비율에 걸린다
    return [ev(500 + i, f"무관사안{i} 단독보도{i}") for i in range(n)]


def test_긴_고유명사_하나만_공유해도_가까우면_묶는다():
    # 2026-12-13: "미래대응기금" 12건이 서로 그 이름 하나만 공유해 사안이 둘로 쪼개졌다
    events = [ev(1, "미래대응기금 국감서 여야 공방"), ev(2, "박수영 미래대응기금 졸속 비판", day=9),
              ev(3, "미래대응기금 적립비율 법안", day=20)] + _filler()
    groups = group_events(events)
    assert len(groups) == 1 and len(groups[0][1]) == 3


def test_강한_낱말도_멀리_떨어지면_잇지_않는다():
    events = [ev(1, "미래대응기금 국감서 질의"),
              {"id": "e0002", "summary": "미래대응기금 적립 법안", "first_reported_at": "2026-12-20T00:00:00Z"}] + _filler()
    assert group_events(events) == []


def test_청문회_같은_일반_명칭은_강한_낱말이_아니다():
    events = [ev(1, "갑 후보자 인사청문회 자료제출"), ev(2, "을 청장 인사청문회 도입 법안", day=3)] + _filler()
    assert group_events(events) == []


def test_숫자가_든_낱말은_강한_낱말이_아니다():
    events = [ev(1, "후원금 500만원 반환"), ev(2, "벌금 500만원 선고", day=3)] + _filler()
    assert group_events(events) == []


def test_공방_같은_다툼_말로는_잇지_않는다():
    events = [ev(1, "지뢰폭발 조사 여야 공방 설전"), ev(2, "대법관 재제청 여야 공방 설전", day=2)] + _filler()
    assert group_events(events) == []


# ── 인사 사안 (2026-12-14: 한준호 기사가 세 사안에 흩어졌다) ──
from storyline_discover import personnel_subject

PEOPLE = {"한준호", "강유정", "장동혁", "김영진", "이재명"}


def test_지명자를_찾는다():
    cases = {
        "한준호 후보자 청문보고서 민주당 주도 채택": "한준호",
        "한준호 청문보고서 채택에 국민의힘 반발": "한준호",
        "행안위, 한준호 청문보고서 적격·부적격 병기 채택": "한준호",
        "이 대통령, 한준호·강유정 임명 재가": "한준호",
        "장동혁, 한준호 장관 임명 재가에 비판 글": "한준호",
        "李대통령, 한준호 행안장관·강유정 문체장관 후보자 임명 재가": "한준호",
        "강유정 문체부 장관 후보자 지명": "강유정",
        "민주당 의원 2명, 한준호 후보자 임명 촉구": "한준호",
    }
    for summary, who in cases.items():
        assert personnel_subject(summary, PEOPLE) == who, summary


def test_인사가_아닌_말은_인사_사건이_아니다():
    assert personnel_subject("이재명 원전 재가동 지시", PEOPLE) is None
    assert personnel_subject("청와대 \"한준호 문자 상대, 관계자 아니다\"", PEOPLE) is None
    assert personnel_subject("배현진, 박진영 국감 증인 채택 예고", PEOPLE) is None


def _ev(i, summary, day, actor=None, month=12):
    e = {"id": f"p{i:03d}", "summary": summary,
         "first_reported_at": f"2026-{month:02d}-{day:02d}T00:00:00Z"}
    if actor:
        e["actor_name"] = actor
    return e


def test_한_지명자의_인사_사건은_한_사안이_된다():
    events = [
        _ev(1, "배현진, 박진영 국감 증인 채택 예고", 25, "배현진", month=9),
        _ev(2, "국감 증인 채택 후 기금 납입 약속받고 철회", 9, "윤준병", month=11),
        _ev(3, "한준호 후보자 청문보고서 민주당 주도 채택", 14, "한준호"),
        _ev(4, "행안위, 한준호 청문보고서 적격·부적격 병기 채택", 14, "김영진"),
        _ev(5, "이 대통령, 한준호·강유정 임명 재가", 14, "이재명"),
        _ev(6, "청와대 \"한준호 문자 상대, 관계자 아니다\"", 7, "한준호"),
        _ev(7, "이 대통령, 불법 부동산 투기 전담기구 설치 방침", 12, "이재명"),
        _ev(8, "李 대통령, 부동산 불법 투기 전수조사 지시", 13, "이재명"),
        _ev(9, "한준호 의원, 행안부 장관 내정", 23, "한준호", month=11),
        _ev(10, "한준호 \"주파수 재할당 대가 기준 불투명\"", 28, "한준호", month=10),
    ]
    groups = dict(group_events(events, PEOPLE))
    assert "한준호" in groups
    assert {m["id"] for m in groups["한준호"]} == {"p003", "p004", "p005", "p006", "p009"}
    for label, members in groups.items():
        if label != "한준호":
            assert not ({m["id"] for m in members} & {"p003", "p004", "p005", "p006"})


def test_몇_해_뒤_다른_지명은_다른_사안이다():
    events = [
        _ev(1, "한준호 행안부 장관 후보자 지명", 1, month=1),
        _ev(2, "한준호 후보자 청문회", 10, month=1),
        _ev(3, "한준호 총리 후보자 지명", 1, month=11),
        _ev(4, "한준호 총리 후보자 청문회", 9, month=11),
    ]
    groups = [m for label, m in group_events(events, PEOPLE) if label == "한준호"]
    assert sorted(len(g) for g in groups) == [2, 2]


def test_직함만_쓴_인사_사건도_그_지명자_사안에_붙는다():
    events = [
        _ev(1, "한준호 의원, 행안부 장관 내정", 23, "한준호", month=11),
        _ev(2, "한준호 후보자 청문보고서 민주당 주도 채택", 14, "한준호"),
        _ev(3, "李대통령, 순방 중 행안·문체장관 임명 재가", 14, "이재명"),
        _ev(4, "이 대통령, 해외 순방 중 조작기소 특검법 재가", 14, "이재명"),
        _ev(5, "이 대통령, 장관 3명 임명안 재가", 14, "이재명"),
    ]
    groups = dict(group_events(events, PEOPLE))
    ids = {m["id"] for m in groups["한준호"]}
    assert "p003" in ids and "p004" not in ids and "p005" not in ids
