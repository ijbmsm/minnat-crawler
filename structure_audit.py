"""구조 점검 — 기사 사이 연결·사건 묶음·사안 순서가 맞는지 재고, 뚜렷한 오류는 고친다.

사용자가 물은 것 (2026-12-14): 연결이 이상하거나, 묶음이 이상하거나, '이전 일'이라는데 그냥 같은 뉴스거나,
아예 다른 일이거나, 순서가 바뀐 것을 검증하고 있나?

이 스크립트가 보는 것
  1. 묶음 정합성 (결정적)
     - 기사 event_id 와 cluster_issues 가 어긋난 것 (유령 소속 · 소속 빠짐)
     - issue_count 가 실제 기사 수와 다른 사건
     → --apply 면 고친다. 되돌리기 정보는 structure_audit_backup_<시각>.json 과 기록 테이블에 남긴다.
  2. 판정 연결 (LLM)
     - issue_relations 에서 이은 쌍(earlier/later/other_side)을 지금 판정 기준(같은 일 다른 보도 = same 포함)으로
       다시 묻는다. 같은 보도·다른 일로 바뀌면 --apply 에서 kind='none', said=새 답으로 고친다 (백업 후).
     - 결정적 검사: 날짜와 방향이 어긋난 것, 한 쌍을 양쪽에서 서로 반대로 판정한 것
  3. 사건 묶음 (결정적 + LLM 표본)
     - 같은 날 거의 같은 사건(임베딩 코사인 ≥ 0.92)이 둘로 갈린 쌍, 30일 넘게 늘어진 사건
     - LLM 표본: 기사 3건 이상 사건의 제목을 보여 주고 다른 일이 섞였는지 묻는다 (보고만 — 떼는 것은
       split_mismatched_events.py 가 한다)
  4. 사안 순서 (결정적)
     - 흐름(beats)의 날짜가 거꾸로 된 것, reacts_to 가 뒤 장면을 가리키는 것, 근거 기사가 없는 장면

결과는 structure_audit_runs 에 한 줄로 쌓는다 (minnat supabase/040-structure-audit.sql).

사용법
  python structure_audit.py                          # 재기만 한다 (DB 를 바꾸지 않는다, LLM 안 씀)
  python structure_audit.py --llm                    # LLM 판정까지 (연결 재판정·묶음 표본) — 바꾸지는 않는다
  python structure_audit.py --llm --apply            # 뚜렷한 오류를 고치고 기록을 남긴다
  python structure_audit.py --eval tests/fixtures/structure_golden.json   # 사람이 라벨 붙인 연결로 판정 기준 채점
  python structure_audit.py --judge-shown flow.json  # 사이트가 실제로 보여 주는 연결(flow_dump.mjs 출력)을 LLM 으로 채점
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

# 2026-12-16 예산: 점검은 독자가 읽는 글이 아니라 Haiku 5.5, 생각 끔.
from model_caps import FAST_MODEL as AUDIT_MODEL, no_thinking_kwargs as _no_think

DUP_COS = 0.92          # 이 이상이고 시작일이 2일 안이면 같은 일이 둘로 갈린 것으로 본다
DUP_DAYS = 2
LONG_SPAN_DAYS = 30
EVENT_DAYS = 45         # 묶음 검사는 최근 45일 사건만
BUNDLE_SAMPLE = 15      # LLM 으로 볼 사건 수
BUNDLE_TITLES = 12
PAGE = 1000

NOW = datetime.now(timezone.utc)


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _days(a: str | None, b: str | None) -> float | None:
    x, y = _ts(a), _ts(b)
    return None if x is None or y is None else (y - x).total_seconds() / 86400


def fetch_all(q, page: int = PAGE) -> list[dict]:
    """supabase 쿼리 빌더를 받아 끝까지 넘겨 읽는다. q 는 매번 새로 만드는 함수다."""
    out, start = [], 0
    while True:
        rows = q().range(start, start + page - 1).execute().data or []
        out.extend(rows)
        if len(rows) < page:
            return out
        start += page


# ── 1. 묶음 정합성 ──────────────────────────────────────────────────────

def integrity_plan(issues: list[dict], memberships: list[dict], clusters: list[dict]) -> dict:
    """기사·소속·사건 목록에서 고칠 것을 계산한다 (DB 를 건드리지 않는다).

    issues: [{id, event_id}], memberships: [{cluster_id, issue_id}], clusters: [{id, issue_count, is_active}]
    """
    event_of = {i["id"]: i.get("event_id") for i in issues}
    cluster_ids = {c["id"] for c in clusters}
    by_issue: dict[str, set[str]] = defaultdict(set)
    for m in memberships:
        by_issue[m["issue_id"]].add(m["cluster_id"])

    ghost, missing = [], []
    for iid, cids in by_issue.items():
        ev = event_of.get(iid)
        if ev is None:
            continue  # 사건 없는 기사의 소속은 손대지 않는다 — 어느 쪽이 맞는지 모른다
        for cid in cids:
            if cid != ev and ev in cluster_ids:
                ghost.append({"cluster_id": cid, "issue_id": iid})
    for iid, ev in event_of.items():
        if ev and ev in cluster_ids and ev not in by_issue.get(iid, set()):
            missing.append({"cluster_id": ev, "issue_id": iid})

    # 고친 뒤의 실제 기사 수
    members: dict[str, set[str]] = defaultdict(set)
    for m in memberships:
        members[m["cluster_id"]].add(m["issue_id"])
    for g in ghost:
        members[g["cluster_id"]].discard(g["issue_id"])
    for m in missing:
        members[m["cluster_id"]].add(m["issue_id"])
    counts = []
    for c in clusters:
        n = len(members.get(c["id"], ()))
        if (c.get("issue_count") or 0) != n:
            counts.append({"id": c["id"], "old": c.get("issue_count"), "new": n,
                           "deactivate": n == 0 and bool(c.get("is_active"))})
    return {"ghost": ghost, "missing": missing, "counts": counts,
            "no_event": sum(1 for v in event_of.values() if not v)}


def integrity(client, apply: bool, backup: dict) -> dict:
    issues = fetch_all(lambda: client.table("issues").select("id, event_id").order("id"))
    memberships = fetch_all(lambda: client.table("cluster_issues").select("cluster_id, issue_id").order("issue_id"))
    clusters = fetch_all(lambda: client.table("issue_clusters").select("id, issue_count, is_active").order("id"))
    plan = integrity_plan(issues, memberships, clusters)
    m = {"issues": len(issues), "events": len(clusters), "no_event": plan["no_event"],
         "ghost_memberships": len(plan["ghost"]), "missing_memberships": len(plan["missing"]),
         "count_mismatch": len(plan["counts"])}
    print(f"[묶음 정합성] 유령 소속 {m['ghost_memberships']} · 빠진 소속 {m['missing_memberships']} · "
          f"기사 수 어긋남 {m['count_mismatch']} · 사건 없는 기사 {m['no_event']}")
    if apply and (plan["ghost"] or plan["missing"] or plan["counts"]):
        backup["integrity"] = plan
        for g in plan["ghost"]:
            client.table("cluster_issues").delete().eq("cluster_id", g["cluster_id"]).eq("issue_id", g["issue_id"]).execute()
        if plan["missing"]:
            client.table("cluster_issues").upsert(plan["missing"], on_conflict="cluster_id,issue_id",
                                                  ignore_duplicates=True).execute()
        for c in plan["counts"]:
            upd = {"issue_count": c["new"]}
            if c["deactivate"]:
                upd["is_active"] = False
            client.table("issue_clusters").update(upd).eq("id", c["id"]).execute()
        m["fixed"] = True
    return m


# ── 2. 판정 연결 ──────────────────────────────────────────────────────

REL_COLS = "issue_id, related_id, kind, said, confidence, anchor_quote, related_quote, reason, model, judged_at"
ITEM_COLS = "id, title, summary, camp, actor_name, published_at"


def link_checks(rows: list[dict], items: dict[str, dict]) -> dict:
    """결정적 검사 — 날짜와 어긋난 방향, 한 쌍을 양쪽에서 반대로 본 것."""
    wrong_dir, contradict = [], []
    seen: dict[frozenset, tuple[str, str]] = {}
    flip = {"earlier": "later", "later": "earlier", "other_side": "other_side"}
    for r in rows:
        a, b = items.get(r["issue_id"]), items.get(r["related_id"])
        if not a or not b:
            continue
        gap = _days(a["published_at"], b["published_at"])
        # 같은 날(반나절 안) 순서는 기사 올린 시각이라 따지지 않는다
        if gap is not None and ((r["kind"] == "earlier" and gap > 0.5) or (r["kind"] == "later" and gap < -0.5)):
            wrong_dir.append(r)
        key = frozenset((r["issue_id"], r["related_id"]))
        here = (r["issue_id"], r["kind"])
        if key in seen:
            other_anchor, other_kind = seen[key]
            if other_anchor != r["issue_id"] and flip.get(other_kind) != r["kind"]:
                contradict.append(r)
        else:
            seen[key] = here
    return {"wrong_direction": wrong_dir, "contradict": contradict}


def rejudge(rows: list[dict], items: dict[str, dict], judge_fn) -> list[dict]:
    """이은 쌍을 기준 기사별로 묶어 지금 기준으로 다시 묻는다. 바뀐 것만 돌려준다."""
    by_anchor: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_anchor[r["issue_id"]].append(r)
    changed = []
    for aid, rs in by_anchor.items():
        anchor = items.get(aid)
        cands = [items[r["related_id"]] for r in rs if r["related_id"] in items]
        if not anchor or not cands:
            continue
        results = judge_fn(anchor, cands)
        if not results:
            continue
        old = {r["related_id"]: r for r in rs}
        for res in results:
            o = old.get(res["item"]["id"])
            if o is None:
                continue
            said = (res.get("raw") or {}).get("relation")
            # 모델이 "같은 보도"·"관계 없음"이라고 했거나 다른 관계라고 확실히 한 것만 바꾼다.
            # 관계라고는 했는데 확신·인용 문턱에서 떨어진 것은 그대로 둔다 — 2026-12-14 골든셋에서
            # 그렇게 떨어진 12쌍은 전부 맞는 연결이었다.
            if said in ("same", "none") or (res["kind"] in ("earlier", "later", "other_side") and res["kind"] != o["kind"]):
                changed.append({"old": o, "new_kind": res["kind"], "said": said, "result": res})
    return changed


def links(client, apply: bool, use_llm: bool, days: int, backup: dict) -> dict:
    """use_llm 이면 예전 판정 기준(PROMPT_TAG 없음)으로 이은 쌍을 지금 기준으로 다시 묻는다.
    한 번 다시 물은 쌍은 표시가 붙어 다음부터 묻지 않는다 — 크롤마다 돌아도 비용이 거의 없다."""
    since = (NOW - timedelta(days=days)).isoformat()
    rows = fetch_all(lambda: client.table("issue_relations").select(REL_COLS).neq("kind", "none")
                     .gte("judged_at", since).order("judged_at"))
    ids = sorted({r["issue_id"] for r in rows} | {r["related_id"] for r in rows})
    items: dict[str, dict] = {}
    for i in range(0, len(ids), 200):
        for it in client.table("issues").select(ITEM_COLS).in_("id", ids[i:i + 200]).execute().data or []:
            items[it["id"]] = it
    det = link_checks(rows, items)
    m = {"links": len(rows), "wrong_direction": len(det["wrong_direction"]), "contradict": len(det["contradict"])}
    print(f"[판정 연결] 최근 {days}일 이은 쌍 {len(rows)} · 날짜와 방향 어긋남 {m['wrong_direction']} · "
          f"양쪽 판정 모순 {m['contradict']}")
    if not use_llm or not rows:
        return m

    import relation_judge
    stale = [r for r in rows if relation_judge.PROMPT_TAG not in (r.get("model") or "")]
    m["stale"] = len(stale)
    if not stale:
        return m
    changed = rejudge(stale, items, relation_judge.judge)
    by = defaultdict(int)
    for c in changed:
        by["same" if c["said"] == "same" else (c["new_kind"] if c["new_kind"] != "none" else "none")] += 1
    m.update({"rejudged": len(stale), "changed": len(changed), "now_same": by["same"], "now_none": by["none"],
              "now_other_kind": sum(v for k, v in by.items() if k not in ("same", "none")),
              "error_rate": round(len(changed) / len(stale), 3)})
    print(f"  다시 물으니 {len(changed)}/{len(stale)} 이 바뀜 — 같은 일 다른 보도 {by['same']} · 관계 없음 {by['none']}")
    for c in changed[:40]:
        a, b = items[c["old"]["issue_id"]], items[c["old"]["related_id"]]
        print(f"    {c['old']['kind']:<10}→ {c['said'] or c['new_kind']:<10} {a['title'][:30]} ↔ {b['title'][:30]}")
    if apply:
        changed_keys = {(c["old"]["issue_id"], c["old"]["related_id"]) for c in changed}
        if changed:
            backup["links"] = [c["old"] for c in changed]
        for c in changed:
            row = relation_judge.row_of(items[c["old"]["issue_id"]], c["result"])
            row["model"] = f"{row['model']}·audit"
            row["judged_at"] = NOW.isoformat()
            client.table("issue_relations").upsert(row).execute()
        # 바뀌지 않은 쌍도 지금 기준으로 본 것이라 표시만 붙인다 (다음에 다시 묻지 않게)
        for r in stale:
            if (r["issue_id"], r["related_id"]) in changed_keys:
                continue
            client.table("issue_relations").update({"model": (r.get("model") or "") + relation_judge.PROMPT_TAG + "·audit"}) \
                .eq("issue_id", r["issue_id"]).eq("related_id", r["related_id"]).execute()
        m["fixed"] = bool(changed)
    return m


# ── 3. 사건 묶음 ──────────────────────────────────────────────────────

def _vec(v) -> list[float] | None:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return list(v)


def duplicate_events(events: list[dict]) -> list[tuple[dict, dict, float]]:
    import numpy as np
    evs = [e for e in events if e.get("_v") is not None]
    if len(evs) < 2:
        return []
    mat = np.array([e["_v"] for e in evs], dtype=float)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True) + 1e-9
    sim = mat @ mat.T
    out = []
    for i in range(len(evs)):
        for j in range(i + 1, len(evs)):
            if sim[i, j] < DUP_COS:
                continue
            gap = _days(evs[i].get("first_reported_at"), evs[j].get("first_reported_at"))
            if gap is not None and abs(gap) <= DUP_DAYS:
                out.append((evs[i], evs[j], float(sim[i, j])))
    return out


BUNDLE_SYSTEM = """한국 정치 기사 기록 서비스의 편집자다. 한 '사건'으로 묶인 기사 제목 목록을 받는다.
한 사건은 하나의 일(같은 결정·발언·사고와 그 직접 후속)이어야 한다.
목록 대부분이 다루는 일과 **다른 일**을 다룬 제목의 번호만 고른다.
같은 인물이라도 다른 일이면 다른 일이다. 같은 일의 다음 단계(지명 → 청문회 → 임명)는 같은 일로 본다.
확실하지 않으면 고르지 않는다."""

BUNDLE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["main", "off_topic"],
    "properties": {
        "main": {"type": "string"},
        "off_topic": {"type": "array", "items": {"type": "integer"}},
    },
}


def judge_bundle(titles: list[str]) -> dict | None:
    from model_caps import QUALITY_MODEL, json_output, text_of
    import relation_judge
    body = "\n".join(f"{i}. {t}" for i, t in enumerate(titles))
    try:
        resp = relation_judge._anthropic().messages.create(
            model=AUDIT_MODEL, **_no_think(AUDIT_MODEL), max_tokens=800, system=BUNDLE_SYSTEM,
            messages=[{"role": "user", "content": f"사건에 묶인 기사 제목:\n{body}"}],
            output_config=json_output(BUNDLE_SCHEMA),
        )
        raw = text_of(resp)
        return json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except Exception as e:
        print(f"  [묶음] 판정 실패: {e}")
        return None


def bundles(client, use_llm: bool) -> dict:
    since = (NOW - timedelta(days=EVENT_DAYS)).isoformat()
    events = fetch_all(lambda: client.table("issue_clusters")
                       .select("id, summary, issue_count, first_reported_at, last_reported_at, embedding_local")
                       .gte("first_reported_at", since).gt("issue_count", 0).order("id"))
    for e in events:
        e["_v"] = _vec(e.pop("embedding_local", None))
    dups = duplicate_events(events)
    long_span = [e for e in events
                 if (_days(e.get("first_reported_at"), e.get("last_reported_at")) or 0) > LONG_SPAN_DAYS]
    m = {"events": len(events), "duplicate_pairs": len(dups), "long_span": len(long_span),
         "duplicates": [{"a": a["id"], "b": b["id"], "cos": round(s, 3), "a_title": (a.get("summary") or "")[:60],
                         "b_title": (b.get("summary") or "")[:60]} for a, b, s in dups[:30]]}
    print(f"[사건 묶음] 최근 {EVENT_DAYS}일 {len(events)}개 · 같은 일이 둘로 갈린 쌍 {len(dups)} · "
          f"{LONG_SPAN_DAYS}일 넘게 늘어진 사건 {len(long_span)}")
    for a, b, s in dups[:10]:
        print(f"    {s:.3f}  {(a.get('summary') or '')[:34]}  ≈  {(b.get('summary') or '')[:34]}")
    if not use_llm:
        return m

    big = sorted([e for e in events if (e.get("issue_count") or 0) >= 3],
                 key=lambda e: e.get("last_reported_at") or "", reverse=True)[:BUNDLE_SAMPLE]
    mixed, off_total, seen_total, details = 0, 0, 0, []
    for e in big:
        rows = (client.table("issues").select("id, title").eq("event_id", e["id"])
                .order("published_at").limit(BUNDLE_TITLES).execute().data or [])
        if len(rows) < 3:
            continue
        verdict = judge_bundle([r["title"] for r in rows])
        if verdict is None:
            continue
        off = [i for i in verdict.get("off_topic") or [] if 0 <= i < len(rows)]
        seen_total += len(rows)
        off_total += len(off)
        if off:
            mixed += 1
            details.append({"event": e["id"], "main": verdict.get("main"), "off": [rows[i]["id"] for i in off],
                            "off_titles": [rows[i]["title"][:50] for i in off]})
            print(f"    섞임: {verdict.get('main', '')[:30]} ← {', '.join(rows[i]['title'][:24] for i in off)}")
    judged = len([e for e in big])
    m.update({"bundles_judged": judged, "bundles_mixed": mixed, "articles_seen": seen_total,
              "articles_off_topic": off_total,
              "mixed_rate": round(mixed / judged, 3) if judged else None,
              "mixed_detail": details[:20]})
    print(f"  LLM 표본 {judged}개 중 다른 일이 섞인 사건 {mixed} · 섞인 기사 {off_total}/{seen_total}")
    return m


# ── 4. 사안 순서 ──────────────────────────────────────────────────────

def _kst_day(ts: str) -> str:
    t = _ts(ts)
    return (t + timedelta(hours=9)).strftime("%Y-%m-%d") if t else (ts or "")[:10]


def story_checks(stories: list[dict], article_dates: dict[str, str]) -> dict:
    """흐름(beats) 순서 검사. stories: [{id, flow}], article_dates: {issue_id: published_at}."""
    out_of_order, reacts_forward, no_source, after_sources, beats_total = [], [], [], [], 0
    for s in stories:
        beats = ((s.get("flow") or {}).get("beats")) or []
        beats_total += len(beats)
        dates = [b.get("date") or "" for b in beats]
        for i in range(1, len(dates)):
            if dates[i] and dates[i - 1] and dates[i][:10] < dates[i - 1][:10]:
                out_of_order.append(s["id"])
                break
        for i, b in enumerate(beats):
            r = b.get("reacts_to")
            if isinstance(r, int) and r >= i:
                reacts_forward.append(s["id"])
            ids = b.get("issue_ids") or []
            if not ids:
                no_source.append(s["id"])
                continue
            # 장면 날짜는 한국 시각이다 — 기사 시각(UTC)을 한국 날짜로 바꿔 비교한다
            src = [_kst_day(article_dates[x]) for x in ids if x in article_dates]
            if src and (b.get("date") or "")[:10] > max(src):
                after_sources.append(s["id"])
    return {"stories": len(stories), "beats": beats_total, "out_of_order": len(set(out_of_order)),
            "reacts_forward": len(reacts_forward), "beat_no_source": len(no_source),
            "beat_after_sources": len(after_sources)}


def stories(client) -> dict:
    rows = fetch_all(lambda: client.table("storylines").select("id, flow").not_.is_("flow", "null").order("id"), page=200)
    ids = sorted({x for s in rows for b in ((s.get("flow") or {}).get("beats") or []) for x in (b.get("issue_ids") or [])})
    dates: dict[str, str] = {}
    for i in range(0, len(ids), 200):
        for it in client.table("issues").select("id, published_at").in_("id", ids[i:i + 200]).execute().data or []:
            dates[it["id"]] = it["published_at"] or ""
    m = story_checks(rows, dates)
    print(f"[사안 순서] 흐름 있는 사안 {m['stories']} · 장면 {m['beats']} · 날짜 거꾸로 {m['out_of_order']} · "
          f"뒤 장면에 반응 {m['reacts_forward']} · 근거 없는 장면 {m['beat_no_source']} · "
          f"근거보다 늦은 장면 {m['beat_after_sources']}")
    return m


# ── 사안 페이지에 붙은 엉뚱한 기사 ──────────────────────────────────────
#
# 사안은 사건 묶음을 통째로 끌어온다. 묶음 하나가 섞이면(2026-12-14: 'G20 순방 출국' 묶음에 한준호 청문회
# 기사가 들어감) 그 묶음의 다른 기사(순방 일정·지지율 조사·CNBC 인터뷰)가 한준호 장관 사안 페이지에 붙는다.
# 그래서 사안마다 붙은 기사 제목을 사안 제목·요약과 대어 보고, 관계없는 기사는 페이지에서 내린다
# (storyline_articles.hidden, hidden_reason='off_topic'). 판정은 storyline_offtopic 에 남겨 사안을 다시 쓰거나
# 기사를 다시 붙일 때(storyline_builder) 그 기사를 빼고 쓴다.

STORY_SYSTEM = """한국 정치 기사 기록 서비스의 편집자다. '사안'(여러 날에 걸쳐 이어진 하나의 이야기)의 제목·요약과,
그 사안 페이지에 붙은 기사 제목 목록을 받는다. 이 사안과 **관계없는** 기사의 번호만 고른다.
- 사안의 한 단계(예: 지명 → 의혹 → 청문회 → 보고서 채택 → 임명)이거나 그 단계에 대한 반응·평가면 관계있다.
- 같은 인물이 나오거나 같은 날이라도 다른 일이면 관계없다
  (예: 장관 임명을 다룬 사안에 대통령의 순방 일정·동포간담회·지지율 조사·외신 인터뷰, 다른 정치인의 다른 발언).
- 제목이 이 사안의 일을 직접 다루면 다른 일을 함께 언급해도 관계있다 ("지지율 최저 속 장관 임명" 은 관계있다).
- 확실하지 않으면 고르지 않는다."""

STORY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["off_topic"],
    "properties": {"off_topic": {"type": "array", "items": {"type": "integer"}}},
}
STORY_TITLES = 180   # 한 번에 보는 제목 수


def judge_story(title: str, blurb: str, titles: list[str]) -> list[int] | None:
    from model_caps import QUALITY_MODEL, json_output, text_of
    import relation_judge
    body = "\n".join(f"{i}. {t}" for i, t in enumerate(titles))
    err = None
    for _ in range(2):   # 생각이 길어 글이 비는 일이 있어 한 번 더 묻는다
        try:
            resp = relation_judge._anthropic().messages.create(
                model=AUDIT_MODEL, **_no_think(AUDIT_MODEL), max_tokens=6000, system=STORY_SYSTEM,
                messages=[{"role": "user", "content": f"사안 제목: {title}\n사안 요약: {blurb}\n\n붙은 기사 제목:\n{body}"}],
                output_config=json_output(STORY_SCHEMA),
            )
            raw = text_of(resp)
            if "{" not in raw:
                err = f"빈 응답 (stop={getattr(resp, 'stop_reason', None)})"
                continue
            out = json.loads(raw[raw.find("{"): raw.rfind("}") + 1]).get("off_topic") or []
            return [i for i in out if isinstance(i, int) and 0 <= i < len(titles)]
        except Exception as e:
            err = e
    print(f"  [사안] 판정 실패 ({title[:20]}): {err}")
    return None


def story_offtopic_plan(story: dict, articles: list[dict], judge_fn) -> list[dict]:
    """사안 하나에서 내릴 기사. articles 는 지금 보이는 것만."""
    off = []
    for i in range(0, len(articles), STORY_TITLES):
        chunk = articles[i:i + STORY_TITLES]
        picked = judge_fn(story.get("title") or "", story.get("blurb") or "", [a["title"] or "" for a in chunk])
        if picked is None:
            continue
        # 절반 넘게 관계없다고 하면 사안이 정말 많이 섞였거나 판정이 사안을 잘못 읽은 것이다.
        # 한 번 더 물어 두 번 다 고른 것만, 두 답이 거의 같고 기사가 3개 넘게 남을 때만 내린다.
        if len(picked) > max(3, len(chunk) // 2):
            again = judge_fn(story.get("title") or "", story.get("blurb") or "", [a["title"] or "" for a in chunk])
            both = sorted(set(picked) & set(again or []))
            if (again is None or len(both) < 0.8 * max(len(picked), len(again))
                    or len(chunk) - len(both) <= 3):
                print(f"  [사안] {story.get('slug')}: {len(picked)}/{len(chunk)} 를 관계없다고 함 — 두 번째 답과 달라 건너뜀")
                continue
            print(f"  [사안] {story.get('slug')}: 많이 섞임 — 두 번 다 고른 {len(both)}/{len(chunk)} 를 내림")
            picked = both
        off += [chunk[j] for j in picked]
    return off


def story_articles(client, apply: bool, days: float, backup: dict, judge_fn=None, new_only: bool = False) -> dict:
    """new_only: 이 기간에 새 기사가 붙은 사안만 본다 (크롤 직후 — 원고만 다시 쓴 사안은 하루 점검이 본다)."""
    judge_fn = judge_fn or judge_story
    since = (NOW - timedelta(days=days)).isoformat()
    rows = fetch_all(lambda: client.table("storylines").select("id, slug, title, blurb")
                     .eq("hidden", False).gte("updated_at", since).order("id"), page=200)
    m = {"stories": len(rows), "articles": 0, "off_topic": 0, "examples": []}
    hidden = []
    for st in rows:
        links = fetch_all(lambda: client.table("storyline_articles").select("issue_id, issues(title, created_at)")
                          .eq("storyline_id", st["id"]).eq("hidden", False).order("issue_id"))
        arts = [{"id": r["issue_id"], "title": (r.get("issues") or {}).get("title") or "",
                 "created_at": (r.get("issues") or {}).get("created_at") or ""} for r in links]
        if len(arts) < 4:
            continue
        if new_only and not any(a["created_at"] >= since for a in arts):
            continue
        m["articles"] += len(arts)
        off = story_offtopic_plan(st, arts, judge_fn)
        if not off:
            continue
        m["off_topic"] += len(off)
        print(f"  [사안] {st.get('slug')} ({st['title'][:24]}): {len(off)}/{len(arts)} 관계없음 — "
              + " / ".join(a["title"][:28] for a in off[:6]))
        m["examples"] += [{"story": st["title"][:30], "article": a["title"][:40]} for a in off[:3]]
        hidden += [{"storyline_id": st["id"], "issue_id": a["id"], "title": a["title"]} for a in off]
    m["examples"] = m["examples"][:20]
    m["off_topic_rate"] = round(m["off_topic"] / max(1, m["articles"]), 3)
    print(f"[사안 기사] 사안 {m['stories']} · 붙은 기사 {m['articles']} · 관계없는 기사 {m['off_topic']}")
    for ex in m["examples"][:8]:
        print(f"    {ex['story']}  ←  {ex['article']}")
    if apply and hidden:
        from model_caps import QUALITY_MODEL
        backup["story_off_topic"] = hidden
        for h in hidden:
            client.table("storyline_offtopic").upsert({
                "storyline_id": h["storyline_id"], "issue_id": h["issue_id"], "model": AUDIT_MODEL}).execute()
            client.table("storyline_articles").update({"hidden": True, "hidden_reason": "off_topic"}) \
                .eq("storyline_id", h["storyline_id"]).eq("issue_id", h["issue_id"]).execute()
        m["fixed"] = True
    return m


def eval_story_golden(path: str, judge_fn=None) -> dict:
    """사람이 답을 붙인 사안 기사로 사안 판정을 채점한다 (놓친 것·잘못 내린 것)."""
    judge_fn = judge_fn or judge_story
    data = json.load(open(path, encoding="utf-8"))
    m = {"articles": 0, "off": 0, "caught": 0, "missed": [], "wrongly_hidden": []}
    for st in data["stories"]:
        arts = [{"id": str(i), "title": a["title"]} for i, a in enumerate(st["articles"])]
        picked = {a["id"] for a in story_offtopic_plan(st, arts, judge_fn)}
        for i, a in enumerate(st["articles"]):
            m["articles"] += 1
            if a["off"]:
                m["off"] += 1
                if str(i) in picked:
                    m["caught"] += 1
                else:
                    m["missed"].append(a["title"])
            elif str(i) in picked:
                m["wrongly_hidden"].append(a["title"])
    m["recall"] = round(m["caught"] / max(1, m["off"]), 3)
    return m


# ── 평가: 사람이 라벨 붙인 연결 ─────────────────────────────────────────

def golden_items(data: dict, client=None) -> dict[str, dict]:
    ids = sorted({p["issue_id"] for p in data["links"]} | {p["related_id"] for p in data["links"]})
    if client is None:
        from db import get_client
        client = get_client()
    items: dict[str, dict] = {}
    for i in range(0, len(ids), 200):
        for it in client.table("issues").select(ITEM_COLS).in_("id", ids[i:i + 200]).execute().data or []:
            items[it["id"]] = it
    return items


def show_golden(path: str) -> None:
    data = json.load(open(path, encoding="utf-8"))
    items = golden_items(data)
    for p in data["links"]:
        a, b = items.get(p["issue_id"]), items.get(p["related_id"])
        if a and b:
            gap = _days(a["published_at"], b["published_at"])
            print(f"{p['label']:<15} {p['kind']:<10} {gap:+5.1f}일  {a['title'][:36]}  ↔  {b['title'][:36]}")


def eval_golden(path: str, judge_fn=None, items: dict[str, dict] | None = None) -> dict:
    """골든셋 — 사람이 본 연결 (label: correct | same_news | unrelated | wrong_direction | unsure).

    지금 판정 기준으로 다시 물어서
      - 틀린 연결(same_news·unrelated·wrong_direction)이 잇지 않게 되는 비율 (오류 제거율)
      - 맞는 연결(correct)이 그대로 이어지는 비율 (유지율)
    을 잰다. DB 에 쓰지 않는다.
    """
    data = json.load(open(path, encoding="utf-8"))
    if items is None:
        items = golden_items(data)
    pairs = [p for p in data["links"] if p["label"] != "unsure"
             and p["issue_id"] in items and p["related_id"] in items]
    if judge_fn is None:
        import relation_judge
        judge_fn = relation_judge.judge
    by_anchor: dict[str, list[dict]] = defaultdict(list)
    for p in pairs:
        by_anchor[p["issue_id"]].append(p)
    got: dict[tuple[str, str], tuple[str, str | None]] = {}
    for aid, ps in by_anchor.items():
        res = judge_fn(items[aid], [items[p["related_id"]] for p in ps])
        for r in res or []:
            got[(aid, r["item"]["id"])] = (r["kind"], (r.get("raw") or {}).get("relation"))
    bad = [p for p in pairs if p["label"] != "correct"]
    good = [p for p in pairs if p["label"] == "correct"]
    def after(p):
        """점검이 이 쌍에 남기는 것 — rejudge() 와 같은 규칙: same·none 이라고 답했으면 지우고,
        다른 관계라고 확실히 했으면 그 관계로, 문턱에서 떨어졌으면 원래 연결을 둔다."""
        kind, said = got.get((p["issue_id"], p["related_id"]), (p["kind"], None))
        if said in ("same", "none"):
            return "none"
        return kind if kind != "none" else p["kind"]
    removed = [p for p in bad if after(p) == "none"]
    kept = [p for p in good if after(p) == p["kind"]]
    raw_removed = [p for p in bad if got.get((p["issue_id"], p["related_id"]), ("none",))[0] == "none"]
    raw_kept = [p for p in good if got.get((p["issue_id"], p["related_id"]), ("none",))[0] == p["kind"]]
    still_wrong = [{"a": items[p["issue_id"]]["title"][:40], "b": items[p["related_id"]]["title"][:40],
                    "label": p["label"], "now": got.get((p["issue_id"], p["related_id"]))}
                   for p in bad if p not in removed]
    lost = [{"a": items[p["issue_id"]]["title"][:40], "b": items[p["related_id"]]["title"][:40],
             "was": p["kind"], "now": got.get((p["issue_id"], p["related_id"]))} for p in good if after(p) != p["kind"]]
    out = {
        "before_error_rate": round(len(bad) / len(pairs), 3),
        "errors_removed": f"{len(removed)}/{len(bad)}",
        "correct_kept": f"{len(kept)}/{len(good)}",
        "after_error_rate": round((len(bad) - len(removed)) / max(1, len(bad) - len(removed) + len(kept)), 3),
        # 새로 판정할 때(문턱 포함) — 새 연결에 적용되는 기준
        "new_judge": {"errors_removed": f"{len(raw_removed)}/{len(bad)}", "correct_kept": f"{len(raw_kept)}/{len(good)}",
                      "error_rate": round((len(bad) - len(raw_removed)) / max(1, len(bad) - len(raw_removed) + len(raw_kept)), 3)},
        "still_wrong": still_wrong, "lost": lost,
    }
    return out


# ── 사이트가 보여 주는 연결 채점 ────────────────────────────────────────

SHOWN_SYSTEM = """한국 정치 기사 기록 서비스의 검수자다. 기사 페이지의 '앞뒤 흐름' 칸에 기준 기사와 함께 뜬 기사들을 받는다.
각 기사가 붙은 자리(이전 일 / 다음 일 / 다른 쪽 반응)가 맞는지 판정한다.
- correct: 자리가 맞다. 이전 일은 기준의 원인·앞 단계, 다음 일은 결과·다음 단계, 다른 쪽 반응은 다른 사람이 같은 일에 낸 반응.
- same_news: 기준과 같은 일을 다룬 다른 보도다 (앞뒤도 반론도 아니다).
- unrelated: 기준과 다른 일이다 (같은 인물·같은 당이라도).
- wrong_direction: 같은 일의 앞뒤는 맞는데 이전·다음이 뒤바뀌었다.
- wrong_kind: 같은 일과 이어지지만 자리가 틀렸다 (예: 같은 사람의 다음 단계를 '다른 쪽 반응'에 넣음).
날짜를 꼭 본다. 확실하지 않으면 correct 로 둔다."""

SHOWN_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdicts"],
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "label"],
        "properties": {"id": {"type": "string"},
                       "label": {"type": "string", "enum": ["correct", "same_news", "unrelated",
                                                            "wrong_direction", "wrong_kind"]}}}}},
}

_SLOT = {"earlier": "이전 일", "later": "다음 일", "otherSide": "다른 쪽 반응"}


def judge_shown(path: str) -> dict:
    from model_caps import QUALITY_MODEL, json_output, text_of
    import relation_judge
    pages = json.load(open(path, encoding="utf-8"))
    tally: dict[str, dict[str, int]] = {"rule": defaultdict(int), "judged": defaultdict(int)}
    samples, allv = [], []
    for p in pages:
        if not p.get("links"):
            continue
        a = p["issue"]
        lines = [f"[기준] {a['published_at'][:10]} · {a.get('actor_name') or ''} · {a['title']}", ""]
        for i, l in enumerate(p["links"]):
            it = l["item"]
            lines.append(f"c{i} [{_SLOT[l['kind']]}] {it['published_at'][:10]} · {it.get('actor_name') or ''} · {it['title']}")
        try:
            resp = relation_judge._anthropic().messages.create(
                model=AUDIT_MODEL, **_no_think(AUDIT_MODEL), max_tokens=2000, system=SHOWN_SYSTEM,
                messages=[{"role": "user", "content": "\n".join(lines)}],
                output_config=json_output(SHOWN_SCHEMA))
            raw = text_of(resp)
            v = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        except Exception as e:
            print(f"  [보이는 연결] 판정 실패: {e}")
            continue
        lab = {x["id"]: x["label"] for x in v.get("verdicts") or []}
        for i, l in enumerate(p["links"]):
            label = lab.get(f"c{i}", "correct")
            tally[l["src"]][label] += 1
            allv.append({"src": l["src"], "slot": l["kind"], "label": label, "days": l.get("days"),
                         "a": a["id"], "b": l["item"]["id"]})
            if label != "correct":
                samples.append({"src": l["src"], "slot": l["kind"], "label": label,
                                "a": a["title"][:40], "b": l["item"]["title"][:40]})
    out = {"pages": len(pages)}
    for src in ("rule", "judged"):
        t = dict(tally[src])
        n = sum(t.values())
        out[src] = {"links": n, **t, "error_rate": round(1 - t.get("correct", 0) / n, 3) if n else None}
    alln = out["rule"]["links"] + out["judged"]["links"]
    allc = tally["rule"].get("correct", 0) + tally["judged"].get("correct", 0)
    out["error_rate"] = round(1 - allc / alln, 3) if alln else None
    out["wrong"] = samples[:40]
    with open(path + ".verdicts.json", "w", encoding="utf-8") as f:
        json.dump(allv, f, ensure_ascii=False)
    return out


# ── 실행 ─────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="뚜렷한 오류를 고치고 기록을 남긴다")
    ap.add_argument("--llm", action="store_true", help="예전 기준으로 이은 연결을 다시 묻는다 (새로 생긴 것만이라 싸다)")
    ap.add_argument("--bundles-llm", action="store_true", help="사건 묶음 표본을 LLM 으로 본다 (하루 한 번)")
    ap.add_argument("--link-days", type=int, default=3, help="다시 볼 판정 연결의 기간")
    ap.add_argument("--source", default="manual")
    ap.add_argument("--stories-days", type=float, default=0,
                    help="이 기간 안에 바뀐 사안의 붙은 기사를 LLM 으로 본다 (0 = 안 봄)")
    ap.add_argument("--stories-new-only", action="store_true", help="그 기간에 새 기사가 붙은 사안만")
    ap.add_argument("--stories-only", action="store_true", help="사안에 붙은 기사만 본다 (다른 점검은 건너뜀)")
    ap.add_argument("--eval")
    ap.add_argument("--eval-stories")
    ap.add_argument("--judge-shown")
    ap.add_argument("--show-golden")
    args = ap.parse_args()

    if args.eval:
        print(json.dumps(eval_golden(args.eval), ensure_ascii=False, indent=1))
        return 0
    if args.eval_stories:
        print(json.dumps(eval_story_golden(args.eval_stories), ensure_ascii=False, indent=1))
        return 0
    if args.show_golden:
        show_golden(args.show_golden)
        return 0
    if args.judge_shown:
        print(json.dumps(judge_shown(args.judge_shown), ensure_ascii=False, indent=1))
        return 0

    from db import get_client
    from model_caps import QUALITY_MODEL
    client = get_client()
    backup: dict = {}
    metrics = {} if args.stories_only else {
        "integrity": integrity(client, args.apply, backup),
        "links": links(client, args.apply, args.llm, args.link_days, backup),
        "bundles": bundles(client, args.bundles_llm),
        "stories": stories(client),
    }
    if args.stories_days:
        metrics["story_articles"] = story_articles(client, args.apply, args.stories_days, backup,
                                                   new_only=args.stories_new_only)
    fixed = None
    if backup:
        path = f"structure_audit_backup_{NOW:%Y%m%d_%H%M%S}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(backup, f, ensure_ascii=False, indent=1)
        fixed = {"backup_file": path, **{k: len(v) if isinstance(v, list) else
                                        {kk: len(vv) for kk, vv in v.items() if isinstance(vv, list)}
                                        for k, v in backup.items()},
                 # 되돌리기용 원본 — 크지 않다 (연결 수십 개·소속 수십 개)
                 "rows": backup}
        print(f"[되돌리기] {path}")
    if args.apply:
        try:
            client.table("structure_audit_runs").insert({
                "source": args.source, "metrics": metrics, "fixed": fixed,
                "model": AUDIT_MODEL if args.llm else None}).execute()
        except Exception as e:
            print(f"[기록] structure_audit_runs 에 못 씀: {e}")
    print("METRICS " + json.dumps(metrics, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
