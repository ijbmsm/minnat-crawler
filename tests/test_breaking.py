"""빠른 수집이 LLM 에 넣을 기사 고르기."""
from datetime import datetime, timedelta, timezone

from breaking import MAX_ARTICLES, pick

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)
POL = {"한준호": "blue", "이재명": "blue", "강유정": "blue"}
POS = {"이재명": "대통령"}


def art(title, url, hours_ago=1, summary=""):
    return {"title": title, "summary": summary, "source_url": url, "source": "뉴시스",
            "published_at": (NOW - timedelta(hours=hours_ago)).isoformat()}


def test_picks_only_new_decisive_recent():
    arts = [
        art("이 대통령, 한준호 행안장관 임명안 재가", "u1"),
        art("한준호 임명 여부 주목", "u2"),                     # 확정 아님
        art("이 대통령, 강유정 문체장관 임명안 재가", "u3", hours_ago=10),  # 오래됨
        art("이 대통령, 한준호 임명안 재가", "seen"),           # 이미 봄
        art("모 구청장 임명안 재가", "u5"),                     # 등재 정치인 없음
    ]
    got = pick(arts, {"seen"}, POL, POS, now=NOW)
    assert [a["source_url"] for a in got] == ["u1"]


def test_cap_and_newest_first():
    arts = [art(f"이 대통령, 한준호 임명안 재가 {i}", f"u{i}", hours_ago=i / 10) for i in range(40)]
    got = pick(arts, set(), POL, POS, now=NOW)
    assert len(got) == MAX_ARTICLES
    assert got[0]["source_url"] == "u0"
