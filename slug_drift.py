"""사안 주소(slug)가 제목과 동떨어졌는지 판정한다.

사안은 group_key 로 신원을 유지한 채 원고를 다시 쓴다. 묶음이 다른 일로 옮겨 가면 제목은
바뀌는데 주소는 처음 것 그대로 남는다 (2026-12-20: 'assassins-film-controversy' 가
'김혜경 여사 태릉CC 골프 의혹 공방'의 주소였다). 읽을 수 있는 주소가 옛 제목을 말하고
새 제목이 옛 제목과 거의 겹치지 않으면 새 주소를 내주고, 옛 주소는 사이트가
storyline_slug_aliases 로 새 주소에 넘긴다 (minnat supabase/054).

해시 꼴 주소(story-1a2b3c4d)는 아무 뜻도 말하지 않으므로 그대로 둔다.
"""
import re

HASHY = re.compile(r"^(?:[a-z0-9]+-)*[0-9a-f]{8}$")
DRIFT_MAX_OVERLAP = 0.2


def _bigrams(s: str) -> set[str]:
    out: set[str] = set()
    for w in re.findall(r"[가-힣A-Za-z0-9]+", s or ""):
        out.update(w[i:i + 2] for i in range(len(w) - 1))
    return out


def title_overlap(old: str, new: str) -> float:
    """두 제목이 겹치는 정도 (0~1, 짧은 쪽 기준)."""
    a, b = _bigrams(old), _bigrams(new)
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def readable_slug(slug: str) -> bool:
    """뜻이 있는 주소인가. 끝이 8자리 해시면 아니다."""
    return bool(slug) and not HASHY.match(slug)


def slug_drifted(slug: str, old_title: str | None, new_title: str | None) -> bool:
    """주소를 바꿀 만큼 사안이 다른 일로 옮겨 갔나."""
    if not readable_slug(slug) or not old_title or not new_title:
        return False
    return title_overlap(old_title, new_title) < DRIFT_MAX_OVERLAP
