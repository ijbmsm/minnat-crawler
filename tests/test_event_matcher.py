"""행위자만 같다고 다른 사건에 붙이지 않는다 (2026-12-14 임명 재가 → 부동산 사건)."""
import event_matcher
from config import EMBEDDING_COLUMN


def _event(summary, emb):
    return {"id": summary, "summary": summary, "actor_name": "이재명", "category": "인사",
            "last_reported_at": "2026-12-14T00:00:00Z", EMBEDDING_COLUMN: emb}


def test_임베딩이_다르다고_하면_행위자가_같아도_새_사건이다():
    issue = {"actor_name": "이재명", "category": "인사", "title": "한준호·강유정 장관 임명 재가"}
    events = [_event("이 대통령, 불법 부동산 투기 전담기구 설치 방침", [1.0, 0.0, 0.0])]
    assert event_matcher.match_to_event(issue, events, [0.0, 1.0, 0.0]) is None


def test_후보에_임베딩이_없으면_예전처럼_행위자로_붙인다():
    issue = {"actor_name": "이재명", "category": "인사", "title": "임명 재가"}
    events = [_event("이 대통령, 장관 임명 재가", None)]
    assert event_matcher.match_to_event(issue, events, [0.0, 1.0, 0.0]) is events[0]


def test_기사_임베딩이_없을_때_LLM_후보_형식이_맞다(monkeypatch):
    seen = {}

    def fake(issue, gray):
        seen["gray"] = gray
        return None

    monkeypatch.setattr(event_matcher, "stage3_llm_judgment", fake)
    issue = {"actor_name": "이재명", "category": "인사", "title": "x"}
    events = [_event("a", [1.0]), _event("b", [1.0])]
    event_matcher.match_to_event(issue, events, None)
    assert all("event" in c for c in seen["gray"])
