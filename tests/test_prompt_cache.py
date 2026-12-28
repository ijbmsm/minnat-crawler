"""프롬프트 캐시 표시 — 글자는 그대로 두고 표시만 단다 (2026-12-22)."""
import model_caps as mc


def test_cached_system_keeps_text():
    s = "고정 시스템 프롬프트"
    blocks = mc.cached_system(s)
    assert blocks == [{"type": "text", "text": s, "cache_control": {"type": "ephemeral"}}]


def test_cached_prefix_joins_back_to_same_string():
    blocks = mc.cached_prefix("앞부분", "뒷부분")
    assert "".join(b["text"] for b in blocks) == "앞부분뒷부분"
    assert "cache_control" in blocks[0] and "cache_control" not in blocks[1]
    assert mc.cached_prefix("앞부분", "") == [{"type": "text", "text": "앞부분", "cache_control": {"type": "ephemeral"}}]


def test_community_batch_body_same_as_before_and_shared_prefix_stable():
    import community_reactions as cr
    stories = [{"title": "사안 하나", "blurb": "설명", "keywords": ["가", "나"]},
               {"title": "사안 둘", "blurb": "", "keywords": []}]
    titles_a, titles_b = ["제목 1", "제목 2"], ["다른 제목"]
    shared_a, rest_a = cr._batch_body(titles_a, stories)
    shared_b, rest_b = cr._batch_body(titles_b, stories)
    old = "사안\n" + cr._story_lines(stories) + "\n\n제목\n" + "\n".join(f"[{i}] {t}" for i, t in enumerate(titles_a))
    assert shared_a + rest_a == old          # 모델이 받는 글자는 예전과 같다
    assert shared_a == shared_b              # 묶음이 달라도 앞부분은 같다 → 캐시가 맞는다



def test_system_prompts_have_no_date():
    """system 앞부분에 오늘 날짜가 들어가면 날마다(또는 실행마다) 캐시가 깨진다."""
    from datetime import date, datetime, timezone
    import relation_judge, storyline_author, storyline_flow
    days = {date.today().isoformat(), datetime.now(timezone.utc).date().isoformat()}
    for s in (relation_judge.SYSTEM, storyline_author.SYSTEM, storyline_flow.SYSTEM):
        assert not any(d in s for d in days)
