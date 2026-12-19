"""같은 소식 판정 — AI 분석 **전에** 쓰는 가벼운 규칙.

왜: 2026-12-19 기준 최근 3일 이슈 216건 중 상당수가 같은 소식의 다른 매체 기사였다
("강금실·홍익표 임명 재가" 7건, "한미 정상회담·전작권" 13건). 기사마다 분석(Haiku)과
집필(Sonnet)을 따로 돌려 하루 $0.9 한도를 오전에 다 쓰고, 같은 날 823건이 한도에 걸려
버려졌다. 두 번째 매체부터는 AI 를 부르지 않고 첫 이슈에 '같이 보도한 매체'로 붙인다.

규칙 (2026-12-16~19 이슈 216건의 원문 제목 쌍으로 맞춤):
  - 원문 제목 글자쌍(bigram) 자카드 ≥ 0.45 → 같은 소식
  - 또는 제목 ≥ 0.35 이면서 요약(티저) ≥ 0.30 → 같은 소식
  - 발행 시각이 36시간 안일 때만 비교한다 (주간 여론조사처럼 제목이 매번 같은 기사를 다른 날과 묶지 않게)
  0.45 이상 쌍은 표본에서 전부 같은 소식이었다. 0.30~0.36 구간에는 같은 사건의 다른 소식
  ("임명 재가" vs "한병도, 임명 재가 결단 존중")이 섞여 있어 제목만으로는 묶지 않는다.

외부 패키지 없이 돈다 — 크롤러 실행마다 수백 건을 비교해도 비용이 없다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

TITLE_SAME = 0.45
TITLE_WITH_BODY = 0.35
BODY_SAME = 0.30
WINDOW_HOURS = 36

# 신문 제목의 한자 약칭. 같은 기사가 "李대통령"/"이 대통령" 으로 갈리면 글자쌍이 어긋난다.
_HANJA = {
    "李": "이", "與": "여", "野": "야", "韓": "한", "美": "미", "尹": "윤", "北": "북",
    "中": "중", "日": "일", "曺": "조", "文": "문", "朴": "박", "靑": "청", "檢": "검",
    "法": "법", "軍": "군", "英": "영", "佛": "불", "獨": "독", "露": "러", "前": "전",
}
# 꼬리표: [단독] [한국갤럽] (종합) (2보) 같은 것은 소식의 내용이 아니다
_TAGS = re.compile(r"\[[^\]]{0,20}\]|\((?:종합|\d+보|상보|속보|일문일답)[^)]*\)")
# 제목에서 자주 쓰는 군말. 둘 다 있으면 유사도가 부풀고 하나만 있으면 깎인다
_FILLER = ("대통령", "종합")


def norm(text: str | None) -> str:
    s = text or ""
    for k, v in _HANJA.items():
        s = s.replace(k, v)
    s = _TAGS.sub("", s)
    for f in _FILLER:
        s = s.replace(f, "")
    return re.sub(r"[^가-힣A-Za-z0-9]", "", s)


def bigrams(text: str | None) -> frozenset[str]:
    s = norm(text)
    return frozenset(s[i:i + 2] for i in range(len(s) - 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def similarity(title_a: frozenset[str], body_a: frozenset[str],
               title_b: frozenset[str], body_b: frozenset[str]) -> tuple[float, float]:
    return jaccard(title_a, title_b), jaccard(body_a, body_b)


def is_same(title_sim: float, body_sim: float) -> bool:
    return title_sim >= TITLE_SAME or (title_sim >= TITLE_WITH_BODY and body_sim >= BODY_SAME)


@dataclass
class Entry:
    issue_id: str
    source: str
    title: frozenset[str]
    body: frozenset[str]
    at: datetime | None
    extra: dict = field(default_factory=dict)


class StoryIndex:
    """이미 이슈가 된 기사들. find 로 새 기사가 그중 하나와 같은 소식인지 본다."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []

    def __len__(self) -> int:
        return len(self.entries)

    def add(self, issue_id: str, source: str, title: str, body: str | None,
            published_at=None, **extra) -> Entry:
        e = Entry(issue_id, source or "", bigrams(title), bigrams(body), parse_time(published_at), extra)
        self.entries.append(e)
        return e

    def find(self, title: str, body: str | None, published_at=None) -> Entry | None:
        """가장 비슷한 같은 소식 이슈. 없으면 None."""
        tb, bb = bigrams(title), bigrams(body)
        at = parse_time(published_at)
        best, best_score = None, 0.0
        for e in self.entries:
            if at and e.at and abs((at - e.at).total_seconds()) > WINDOW_HOURS * 3600:
                continue
            ts, bs = similarity(tb, bb, e.title, e.body)
            if is_same(ts, bs) and ts + bs > best_score:
                best, best_score = e, ts + bs
        return best
