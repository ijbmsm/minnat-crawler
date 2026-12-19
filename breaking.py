"""빠른 수집 — 확정 뉴스만 30분마다.

전체 수집(main.py)은 3시간마다 돈다. 기사 1건 = LLM 1회라 더 자주 돌리면 비용이
그대로 늘어난다. 그런데 사안의 상태를 바꾸는 소식(임명 재가·법안 가결·선고·사퇴)은
3시간 늦으면 사이트가 틀린 말을 하게 된다 — 2026-12-14 한준호 장관 재가가 그랬다.

그래서 여기서는 **제목이 확정 소식인 기사만** 골라 같은 파이프라인에 넣는다.
  1) RSS(무료) + 네이버 검색(확정 검색어)에서 모은다
  2) 이미 본 URL·확정이 아닌 제목·등재 정치인 미언급을 LLM 전에 버린다
  3) 남은 것(상한 MAX_ARTICLES)만 분석·집필·사건 매칭 — main.process_article 그대로
  4) 저장된 게 있으면 사안 재구성. 확정 소식이 붙은 사안은 원고를 다시 쓴다
     (storyline_builder.refresh_reason)
  5) 인사 결과(재가·지명 철회·사퇴)는 대통령 인사 기록에 남긴다 (appointments.py)

사용:
    python breaking.py            # 후보만 출력 (LLM·DB 쓰기 없음)
    python breaking.py --apply
"""
import sys
from datetime import datetime, timedelta, timezone

from actor_resolver import mentions_known_politician
from crawlers.naver_news import search_news
from crawlers.news import fetch_all_news
from db import get_active_events, get_client, get_recent_source_urls, load_politician_positions
from decisive import BREAKING_QUERIES, is_decisive

# 한 번에 분석하는 기사 상한. 확정 소식은 한 시간에 몇 건이다. 넘치면 최신부터.
MAX_ARTICLES = 20
# 이보다 오래된 기사는 전체 수집이 맡는다
MAX_AGE = timedelta(hours=6)


def _published(article: dict) -> datetime | None:
    raw = article.get("published_at")
    if not raw:
        return None
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone(timedelta(hours=9)))


def collect() -> list[dict]:
    """확정 소식 후보. 같은 URL 은 한 번만."""
    out: list[dict] = []
    seen: set[str] = set()

    def add(items: list[dict]) -> None:
        for a in items:
            url = a.get("source_url") or ""
            if url and url not in seen:
                seen.add(url)
                out.append(a)

    try:
        add(fetch_all_news())
    except Exception as e:  # RSS 하나 죽어도 네이버로 간다
        print(f"  [breaking] RSS 실패: {e}")
    for q in BREAKING_QUERIES:
        add(search_news(q, display=20))
    return out


def pick(articles: list[dict], seen_urls: set[str], politicians_map: dict, positions: dict,
         now: datetime | None = None) -> list[dict]:
    """LLM 에 넣을 기사만 고른다. 순수 함수 — 테스트한다."""
    now = now or datetime.now(timezone.utc)
    picked = []
    for a in articles:
        url = a.get("source_url") or ""
        if not url or url in seen_urls:
            continue
        if not is_decisive(a.get("title", "")):
            continue
        t = _published(a)
        if t and now - t > MAX_AGE:
            continue
        if not mentions_known_politician(f"{a.get('title', '')} {a.get('summary', '')}",
                                         politicians_map, positions):
            continue
        picked.append(a)
    picked.sort(key=lambda a: _published(a) or now, reverse=True)
    return picked[:MAX_ARTICLES]


def analyzed_urls(urls: list[str]) -> set[str]:
    """원문 저장소에서 이미 분석한(저장했든 버렸든) URL.

    issues 에는 저장된 기사만 있다. 분석에서 버린 기사를 30분마다 다시 분석하면
    같은 돈을 계속 낸다 — 버린 것도 여기서 거른다.
    """
    client = get_client()
    out: set[str] = set()
    for i in range(0, len(urls), 100):
        rows = (client.table("raw_articles").select("source_url")
                .in_("source_url", urls[i:i + 100]).not_.is_("analyzed_at", "null")
                .execute().data) or []
        out |= {r["source_url"] for r in rows}
    return out


def run(apply: bool, since_minutes: int = 90) -> int:
    started = datetime.now(timezone.utc)
    # main 은 분석기 클라이언트를 만든다 — 드라이런에도 필요한 함수만 쓴다
    from main import _process_batch, drop_seen, load_politicians_map

    politicians_map = load_politicians_map()
    positions = load_politician_positions()
    seen_urls = get_recent_source_urls(days=14)
    collected = collect()
    decisive_urls = [a["source_url"] for a in collected
                     if a.get("source_url") and is_decisive(a.get("title", ""))]
    seen_urls |= analyzed_urls(decisive_urls)
    picked = pick(collected, seen_urls, politicians_map, positions)
    print(f"[breaking] 모음 {len(collected)}건 → 확정 소식 신규 {len(picked)}건")
    for a in picked:
        print(f"  - [{a.get('source')}] {a.get('title', '')[:70]}")
    if not apply:
        return 0

    stats: dict[str, int] = {}
    if picked:
        active_events = get_active_events()
        # 이미 이슈가 된 소식은 분석하지 않고 그 이슈에 매체로 붙인다 (main.process_article · story_match)
        import main
        import story_attach
        main.STORY_INDEX = story_attach.load_index()
        # 교차검증(같은 소식을 다른 매체도 냈나)은 모은 기사 전부와 비교한다
        fresh = drop_seen(picked, set(seen_urls), stats)
        _process_batch(fresh, 3, politicians_map, positions, active_events, collected, stats,
                       limit=MAX_ARTICLES)
        print(f"[breaking] 결과 {stats}")

    # 인사 기록이 먼저다 — 가볍고, 사안 재작성이 길어져 시간이 다 돼도 남는다
    try:
        from appointments import record_recent
        record_recent(apply=True)
    except Exception as e:
        print(f"  [warn] 인사 기록 실패: {e}")
    # 새로 넣은 게 없어도 돈다 — 앞 눈금에서 넣고 못 다시 쓴 사안을 챙긴다 (LLM 은 그때만)
    from storyline_builder import build as build_storylines
    try:
        # 최근 기사가 붙은 사안만, 최대 3편. 창을 눈금(30분)보다 넉넉히 잡아
        # 전체 수집 중이라 건너뛴 눈금에 들어온 기사도 다음 눈금에서 챙긴다.
        # 이미 그 뒤에 다시 쓴 사안은 refresh_reason 이 걸러 두 번 쓰지 않는다.
        build_storylines(apply=True, refresh_cap=3, fresh_since=started - timedelta(minutes=since_minutes))
    except Exception as e:
        print(f"  [warn] 사안 재구성 실패: {e}")
    # 다시 쓴 사안의 쉽게 보기도 지금 — 매시간 실행을 기다리면 옛 '다음엔?' 이 남는다
    try:
        from easy_explain import refresh_changed
        refresh_changed(get_client(), since=started, limit=3)
    except Exception as e:
        print(f"  [warn] 쉽게 보기 갱신 실패: {e}")
    return 0


if __name__ == "__main__":
    _since = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--since-minutes=")), 90)
    sys.exit(run(apply="--apply" in sys.argv, since_minutes=_since))
