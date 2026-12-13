"""사안 발견 — 말뭉치가 커져도 흔한 말이 사안을 만들지 않는다 (2026-12-13: "발의" 267건)."""
from storyline_discover import distinctive_terms, group_events


def ev(i, summary, day=1):
    return {"id": f"e{i:04d}", "summary": summary, "first_reported_at": f"2026-10-{day:02d}T00:00:00Z"}


def test_흔한_말은_비율이_낮아도_절대_상한으로_걸러진다():
    events = [ev(i, f"{i}번째 고유사안{i} 신설 조항") for i in range(300)]
    events += [ev(1000 + i, "군공항 이전 특별법 시행령") for i in range(3)]
    terms = distinctive_terms(events)
    # "신설"·"조항" 은 300건(23%)에 나온다. 비율 상한(35%) 아래지만 절대 상한(40)을 넘는다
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
