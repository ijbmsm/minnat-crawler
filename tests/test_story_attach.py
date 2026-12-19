"""같은 소식 기사를 이슈에 붙일 때의 매체 목록 계산과 사건 집계."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
import story_match
from event_manager import reporting_sources
from story_attach import merged_sources


def test_새_매체만_더한다():
    issue = {
        "source_name": "연합뉴스",
        "cross_verified_sources": [{"name": "SBS", "lean": "center"}],
        "ai_analysis": {"also_reported_by": [{"name": "뉴시스"}]},
    }
    cross, matched, changed = merged_sources(issue, "경향신문")
    assert changed
    assert [s["name"] for s in cross] == ["SBS", "경향신문"]
    assert {s["name"] for s in matched} == {"SBS", "뉴시스", "경향신문"}

    for same in ("연합뉴스", "SBS", "뉴시스", ""):
        assert merged_sources(issue, same)[2] is False, same


def test_사건_매체_수는_붙은_매체까지_센다():
    members = [
        {"source_name": "연합뉴스", "ai_analysis": {"also_reported_by": [{"name": "SBS"}, {"name": "뉴시스"}]}},
        {"source_name": "SBS", "ai_analysis": None},
    ]
    assert reporting_sources(members) == ["연합뉴스", "SBS", "뉴시스"]


def _article(title: str) -> dict:
    return {"title": title, "summary": "", "source": "조선일보",
            "source_url": "https://example.invalid/1", "published_at": "2026-12-19T10:07:00+09:00"}


def test_같은_소식이면_분석하지_않고_붙인다(monkeypatch):
    idx = story_match.StoryIndex()
    idx.add("issue-1", "연합뉴스", "李대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가", "",
            "2026-12-19T10:00:00+09:00")
    monkeypatch.setattr(main, "STORY_INDEX", idx)
    monkeypatch.setattr(main, "mentions_known_politician", lambda *a, **k: True)
    attached, marked = [], []
    monkeypatch.setattr(main.story_attach, "attach", lambda *a, **k: attached.append(a) or True)
    monkeypatch.setattr(main.raw_store, "mark_analyzed", lambda *a, **k: marked.append(k.get("skip_reason")))

    def no_ai(*a, **k):
        raise AssertionError("같은 소식인데 AI 를 불렀다")

    monkeypatch.setattr(main, "analyze_article", no_ai)
    result = main.process_article(_article("이 대통령, 강금실 국정원장·홍익표 통일부 장관 임명안 재가"),
                                  3, {}, {}, [], [], raw_id="raw-1")
    assert result == "skip_dup"
    assert attached[0][:2] == ("issue-1", "조선일보")
    assert marked == ["같은 소식 합침: issue-1"]


def test_법안_판결은_합치지_않는다(monkeypatch):
    idx = story_match.StoryIndex()
    idx.add("issue-1", "국회", "소득세법 일부개정법률안", "", None)
    monkeypatch.setattr(main, "STORY_INDEX", idx)
    monkeypatch.setattr(main, "mentions_known_politician", lambda *a, **k: True)
    monkeypatch.setattr(main.raw_store, "mark_analyzed", lambda *a, **k: None)
    called = []
    monkeypatch.setattr(main, "analyze_article", lambda *a, **k: called.append(1) or None)
    assert main.process_article(_article("소득세법 일부개정법률안"), 1, {}, {}, [], [], raw_id="r") == "skip_analysis"
    assert called == [1]
