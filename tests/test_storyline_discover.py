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
