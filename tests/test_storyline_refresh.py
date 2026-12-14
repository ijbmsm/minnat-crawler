"""구성이 같아도 확정 소식이 오면 사안을 다시 쓴다 (2026-12-14 한준호)."""
from datetime import datetime, timedelta, timezone

from storyline_builder import refresh_reason

NOW = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)


def a(title, hours_ago):
    return {"title": "AI 제목", "source_title": title,
            "created_at": (NOW - timedelta(hours=hours_ago)).isoformat()}


def test_decisive_after_authored():
    prior = {"authored_at": (NOW - timedelta(hours=5)).isoformat()}
    arts = [a("한준호 청문회", 30), a("이 대통령, 한준호 임명안 재가", 1)]
    assert "확정 소식" in refresh_reason(prior, arts, NOW)


def test_decisive_before_authored_ignored():
    prior = {"authored_at": (NOW - timedelta(hours=1)).isoformat()}
    assert refresh_reason(prior, [a("이 대통령, 한준호 임명안 재가", 2)], NOW) is None


def test_falls_back_to_updated_at():
    prior = {"authored_at": None, "updated_at": (NOW - timedelta(hours=5)).isoformat()}
    assert refresh_reason(prior, [a("특검법 본회의 통과", 1)], NOW)


def test_growth_needs_age():
    arts = [a(f"한준호 공방 {i}", 1) for i in range(6)]
    fresh = {"authored_at": (NOW - timedelta(hours=3)).isoformat()}
    stale = {"authored_at": (NOW - timedelta(hours=30)).isoformat()}
    assert refresh_reason(fresh, arts, NOW) is None
    assert "새 기사" in refresh_reason(stale, arts, NOW)


def test_no_timestamp_no_refresh():
    assert refresh_reason({}, [a("재가", 1)], NOW) is None
