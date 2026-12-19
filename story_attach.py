"""같은 소식 기사를 AI 분석 없이 기존 이슈에 붙인다.

흐름 (main.process_article):
  게이트 통과 → STORY_INDEX.find(원문 제목, 티저) → 같은 소식이 이미 이슈면
  attach(...) 로 그 이슈에 '같이 보도한 매체'를 더하고 분석·집필을 건너뛴다.

붙인 매체는 세 군데에 남는다.
  - issues.ai_analysis.also_reported_by: [{name, url, at}] — 사건 집계(event_manager.reporting_sources)가 읽는다
  - issues.cross_verified_sources: 화면의 '보도한 매체'와 점수의 매체 다양성
  - issues.coverage_count·verified·trust_level·verification_note: trust_gate.judge 로 다시 매긴다
그다음 사건(issue_clusters)의 매체 수·신뢰도·점수를 다시 계산한다.

실패해도 예외를 올리지 않는다 — 붙이기는 덤이고, 수집이 멈추면 안 된다.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from db import get_client
from scorer import calculate_score
from story_match import StoryIndex
from trust_gate import _get_lean, judge

LOOKBACK_HOURS = 48       # 이슈가 만들어진 시각 기준. 같은 소식 판정 창(36시간)보다 넉넉하게
MAX_ATTACHED = 40         # 한 이슈에 남길 붙은 매체 수 상한 (행이 커지지 않게)
CROSS_CAP = 10            # cross_verified_sources 는 사건과 같이 10개까지

_ISSUE_COLS = ("id, title, summary, camp, category, source_name, source_tier, criminal_stage, "
               "headline_days, position_weight, coverage_count, cross_verified_sources, "
               "ai_analysis, event_id, verified")


def load_index(hours: int = LOOKBACK_HOURS) -> StoryIndex:
    """최근 이슈의 원문 제목·티저로 색인을 만든다. 실패하면 빈 색인."""
    index = StoryIndex()
    try:
        client = get_client()
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        rows: list[dict] = []
        page = 1000
        for start in range(0, 20000, page):
            res = (
                client.table("issues")
                .select("id, source_name, published_at, raw_article_id, source_title:ai_analysis->>source_title")
                .gte("created_at", since)
                .order("created_at")
                .range(start, start + page - 1)
                .execute()
            )
            data = res.data or []
            rows.extend(data)
            if len(data) < page:
                break

        raw_ids = [r["raw_article_id"] for r in rows if r.get("raw_article_id")]
        raw: dict[str, dict] = {}
        for i in range(0, len(raw_ids), 100):
            res = (
                client.table("raw_articles")
                .select("id, title, content")
                .in_("id", raw_ids[i:i + 100])
                .execute()
            )
            raw.update({r["id"]: r for r in (res.data or [])})

        for r in rows:
            src = raw.get(r.get("raw_article_id") or "") or {}
            title = src.get("title") or r.get("source_title") or ""
            if not title:
                continue
            index.add(r["id"], r.get("source_name") or "", title, src.get("content") or "",
                      r.get("published_at"))
    except Exception as e:  # noqa: BLE001
        print(f"  [같은 소식] 색인 실패 — 이번 실행은 합치지 않는다: {str(e)[:120]}")
    return index


def merged_sources(issue: dict, name: str) -> tuple[list[dict], list[dict], bool]:
    """이슈에 매체 하나를 더했을 때의 (also_reported_by 없이 계산한) 목록들.

    Returns: (cross_verified_sources, 판정용 matched_sources, 바뀌었는지)
    """
    own = issue.get("source_name") or ""
    cross = [dict(s) for s in (issue.get("cross_verified_sources") or []) if isinstance(s, dict)]
    ai = issue.get("ai_analysis") if isinstance(issue.get("ai_analysis"), dict) else {}
    attached = [a for a in (ai.get("also_reported_by") or []) if isinstance(a, dict)]

    names = [s.get("name") for s in cross] + [a.get("name") for a in attached]
    changed = bool(name) and name != own and name not in names

    if changed and len(cross) < CROSS_CAP:
        cross.append({"name": name, "lean": _get_lean(name)})

    matched: list[dict] = []
    seen: set[str] = {own}
    for n in names + ([name] if changed else []):
        if n and n not in seen:
            seen.add(n)
            matched.append({"name": n, "lean": _get_lean(n)})
    return cross, matched, changed


def attach(issue_id: str, source: str, url: str | None, published_at=None) -> bool:
    """같은 소식 기사를 이슈에 붙인다. 새 매체면 True."""
    try:
        from event_manager import refresh_event  # 순환 import 를 피한다

        client = get_client()
        res = client.table("issues").select(_ISSUE_COLS).eq("id", issue_id).single().execute()
        issue = res.data
        if not issue:
            return False

        cross, matched, changed = merged_sources(issue, source)
        if not changed:
            return False

        ai = dict(issue.get("ai_analysis") or {})
        attached = list(ai.get("also_reported_by") or [])
        if len(attached) < MAX_ATTACHED:
            attached.append({"name": source, "url": url or "", "at": str(published_at or "")})
        ai["also_reported_by"] = attached

        verdict = judge(issue, matched)
        updated = {
            **issue,
            "cross_verified_sources": cross,
            "coverage_count": len(matched) + 1,
            "verified": verdict["verified"],
        }
        client.table("issues").update({
            "ai_analysis": ai,
            "cross_verified_sources": cross,
            "coverage_count": len(matched) + 1,
            "verified": verdict["verified"],
            "trust_level": verdict["trust_level"],
            "verification_note": verdict["note"],
            "weighted_score": calculate_score(updated),
        }).eq("id", issue_id).execute()

        if issue.get("event_id"):
            refresh_event(issue["event_id"])
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  [같은 소식] 붙이기 실패 ({issue_id[:8]}): {str(e)[:120]}")
        return False
