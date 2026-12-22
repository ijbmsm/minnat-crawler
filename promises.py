"""대통령 공약 이행 상태를 새 기사 제목으로 갱신한다 (API 호출 없음).

사이트 대통령 페이지의 '공약 이행률' 칸(president_promises)이 시드 값(전부 미착수)에서
멈춰 있었다(2026-12-22 확인). 공약마다 근거·출처를 사람이 한 번 채우고(2026-12-22),
그 뒤로는 이 스크립트가 매일 돈다.

규칙 — 틀린 상태를 쓰느니 안 바꾼다.
  1) 재임 중인 대통령(term_ended_by='ongoing')의 공약만 본다.
  2) 수집: 최근 WINDOW 안에 모은 raw_articles 제목이 공약의 watch_re 에 맞으면
     promise_news 에 넣는다(공약·주소 쌍은 한 번만). 사이트가 '최근 소식'으로 보여 준다.
  3) 상태 이동: 공약의 auto_rules [{re, to, not_re?}] 중 하나에 맞는 제목이
     **서로 다른 매체 2곳 이상**에 있을 때만 to 로 옮긴다.
     - 앞으로만 옮긴다: 미착수 → 진행 중 → 부분이행 → 이행. 뒤로 가는 판정(미이행·폐기)은
       자동으로 하지 않는다. 제목만으로는 '보류'와 '폐기'를 가르기 어렵다.
     - not_re 에 맞는 제목은 뺀다 (예: 정년 연장 규칙에서 공무원·경찰 정년).
     - 옮길 때 detail 끝에 '(자동 갱신: 날짜 제목 — 매체)'를 붙이고 source_url 을 그 기사로 바꾼다.
  4) checked_at 은 매 실행마다 새로 적는다 — 사이트가 '확인일'로 보여 준다.

사용:
    python promises.py                    # 바뀔 것만 출력
    python promises.py --apply
    python promises.py --apply --days 400 # 지난 기사로 '관련 소식'만 채움 (상태는 안 옮김)
"""
import re
import sys
from datetime import datetime, timedelta, timezone

from db import fetch_all, get_client

KST = timezone(timedelta(hours=9))
WINDOW = timedelta(hours=72)
MIN_OUTLETS = 2
ORDER = ["not_started", "ongoing", "partial", "fulfilled"]
LABEL = {"not_started": "미착수", "ongoing": "진행 중", "partial": "부분이행", "fulfilled": "이행"}

# 제목에 있으면 '단계' 표시로 남기는 말 (사이트에서 작은 표시로 쓴다)
MILESTONE_RE = re.compile(
    r"본회의 통과|국회 통과|국회 문턱|상임위 통과|소위 통과|법사위 통과|공포|시행|출범|착공|준공|개교|개청|"
    r"발의|폐기|철회|무산|부결|거부권|보류|연기"
)

# 확정이 아닌 제목 — 상태 이동 판단에서 뺀다 ("국회 통과 촉구", "연내 통과 목표", "통과될까")
NOT_FINAL_RE = re.compile(r"촉구|해야|목표|추진|예정|전망|불발|무산|앞두고|되나|될까|할까|못|않|\?")


def _compile(pattern: str | None):
    if not pattern:
        return None
    try:
        return re.compile(pattern)
    except re.error as e:
        print(f"  [promises] 정규식 오류 {pattern!r}: {e}")
        return None


def match_news(promise: dict, rows: list[dict]) -> list[dict]:
    """공약 watch_re 에 맞는 기사 → promise_news 행."""
    watch = _compile(promise.get("watch_re"))
    if watch is None:
        return []
    out, seen = [], set()
    for r in rows:
        title = (r.get("title") or "").strip()
        url = r.get("source_url")
        if not title or not url or url in seen or not watch.search(title):
            continue
        seen.add(url)
        m = MILESTONE_RE.search(title)
        out.append({
            "promise_id": promise["id"],
            "url": url,
            "title": title[:300],
            "source_name": r.get("source_name"),
            "published_at": r.get("published_at") or r.get("collected_at"),
            "milestone": m.group(0) if m else None,
        })
    return out


def decide(promise: dict, rows: list[dict]) -> dict | None:
    """auto_rules 로 앞으로 옮길 상태를 고른다. 옮길 게 없으면 None.

    돌려주는 값: {"to", "title", "source_name", "url", "date"}
    """
    cur = promise.get("status")
    if cur not in ORDER:          # 미이행·이행불가 같은 판정은 자동으로 건드리지 않는다
        return None
    best = None
    for rule in promise.get("auto_rules") or []:
        to = rule.get("to")
        if to not in ORDER or ORDER.index(to) <= ORDER.index(cur):
            continue
        pat, neg = _compile(rule.get("re")), _compile(rule.get("not_re"))
        if pat is None:
            continue
        hits = [r for r in rows
                if pat.search(r.get("title") or "")
                and not NOT_FINAL_RE.search(r.get("title") or "")
                and not (neg and neg.search(r.get("title") or ""))]
        outlets = {(h.get("source_name") or "").strip() for h in hits} - {""}
        if len(outlets) < MIN_OUTLETS:
            continue
        if best is None or ORDER.index(to) > ORDER.index(best["to"]):
            first = min(hits, key=lambda h: str(h.get("published_at") or h.get("collected_at") or ""))
            when = str(first.get("published_at") or first.get("collected_at") or "")[:19]
            try:
                day = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(KST).date().isoformat()
            except ValueError:
                day = datetime.now(KST).date().isoformat()
            best = {"to": to, "title": first["title"], "source_name": first.get("source_name"),
                    "url": first.get("source_url"), "date": day}
    return best


def updated_detail(detail: str | None, move: dict) -> str:
    note = f"(자동 갱신 {move['date']}: {move['title']} — {move.get('source_name') or '언론 보도'})"
    return f"{(detail or '').strip()} {note}".strip()


def run(apply: bool = False, now: datetime | None = None, days: int | None = None) -> int:
    """days 를 주면 그만큼 지난 기사로 '관련 소식'만 채운다(상태는 옮기지 않는다)."""
    client = get_client()
    now = now or datetime.now(timezone.utc)
    window = timedelta(days=days) if days else WINDOW
    pres = (client.table("president_profiles").select("id")
            .eq("term_ended_by", "ongoing").execute().data or [])
    if not pres:
        print("[promises] 재임 중인 대통령 없음")
        return 0
    pres_ids = [p["id"] for p in pres]
    promises = (client.table("president_promises")
                .select("id, president_id, promise, status, detail, watch_re, auto_rules")
                .in_("president_id", pres_ids).execute().data or [])
    since = (now - window).isoformat()
    rows = fetch_all(lambda a, b: client.table("raw_articles")
                     .select("title, source_name, source_url, published_at, collected_at")
                     .gte("collected_at", since).order("collected_at").range(a, b).execute().data)
    print(f"[promises] 공약 {len(promises)}건, 최근 기사 {len(rows)}건")

    moved = 0
    for p in promises:
        news = match_news(p, rows)
        move = None if days else decide(p, rows)
        if news:
            print(f"  · {p['promise']}: 관련 기사 {len(news)}건")
        if move:
            moved += 1
            print(f"  ▶ {p['promise']}: {LABEL.get(p['status'])} → {LABEL[move['to']]} "
                  f"({move['date']} {move['title']} — {move.get('source_name')})")
        if not apply:
            continue
        if news:
            for i in range(0, len(news), 200):
                client.table("promise_news").upsert(news[i:i + 200], on_conflict="promise_id,url",
                                                    ignore_duplicates=True).execute()
        patch = {"checked_at": now.isoformat()}
        if move:
            patch.update({
                "status": move["to"],
                "status_changed_on": move["date"],
                "detail": updated_detail(p.get("detail"), move),
                "source_url": move.get("url"),
                "updated_at": now.isoformat(),
            })
        client.table("president_promises").update(patch).eq("id", p["id"]).execute()
    print(f"[promises] 상태 이동 {moved}건{' (적용)' if apply else ' (출력만)'}")
    return moved


if __name__ == "__main__":
    days = None
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])
    run(apply="--apply" in sys.argv, days=days)
