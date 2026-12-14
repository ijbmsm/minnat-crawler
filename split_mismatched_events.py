"""이미 잘못 묶인 사건(Event)에서 엉뚱한 기사를 떼어 낸다.

2026-12-14 까지 event_matcher 는 임베딩이 "다른 사건"(REJECT 이하)이라고 판정해도
행위자·분야가 같은 후보가 하나뿐이면 그 사건에 붙였다. 그래서
  - "한준호·강유정 장관 임명 재가" 가 "이 대통령, 부동산 투기 전담기구" 사건에,
  - "국민의힘, 한준호 후보자 임명 철회 요구" 가 "장동혁, G20 출국 대통령에 셀카" 사건에
붙었고, 사안(storyline)도 두 주제를 한데 섞어 썼다. 매칭 수정(PR #52)은 앞으로만 막는다.
이 스크립트는 이미 쌓인 것을 정리한다.

판정 — 둘 다 REJECT(0.55) 미만이어야 뗀다:
  1. 기사(제목+요약) 임베딩 ↔ 사건 임베딩(embedding_local)
  2. 기사 임베딩 ↔ 대표 기사(제목+요약) 임베딩
사건 임베딩은 대표 기사 본문으로 만들어서 글감이 다르다. 2번을 함께 봐야 글감 차이로
멀쩡한 기사를 떼지 않는다. 지금 매처라면 둘 다 REJECT 미만인 기사는 붙지 않았다.

엉뚱한 기사가 하나라도 있는 사건은 기사 전체를 다시 나눈다(recluster). 행위자만 같다고
두 달 치 대통령 동정 635건이 한 사건에 붙은 경우가 있어서, 하나씩 떼면 "순직 소방관 조문"
기사 20건이 20개 사건으로 흩어진다. 시간 순으로 훑으며 7일 안의 묶음 중심과 0.70 이상이면
그 묶음에 넣는다. 대표 기사가 든 묶음은 원래 사건에 남기고, 나머지 묶음은 새 사건이 된다.
사안 묶음은 storyline_discover 가 관계로 다시 묶는다.

되돌리기: --apply 시 rollback_split_<타임스탬프>.json 에 원래 매핑을 남긴다.
옛 사건은 지우지 않는다.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime

from config import EMBEDDING_COLUMN, EVENT_REJECT_THRESHOLD

MIN_MEMBERS = 2


def issue_text(issue: dict) -> str:
    return f"{issue.get('title') or ''} {issue.get('summary') or ''}".strip()


def find_outliers(
    members: list[dict],
    event_emb: list[float] | None,
    rep_id: str | None,
    embs: dict[str, list[float]],
    cos,
    threshold: float = EVENT_REJECT_THRESHOLD,
) -> list[tuple[dict, float, float]]:
    """(기사, 사건과의 유사도, 대표 기사와의 유사도) — 둘 다 threshold 미만인 것만.

    대표 기사는 떼지 않는다. 사건 임베딩이 없으면 판정하지 않는다(근거가 하나뿐이다).
    """
    if not event_emb or not rep_id or rep_id not in embs:
        return []
    rep = embs[rep_id]
    out = []
    for m in members:
        if m["id"] == rep_id or m["id"] not in embs:
            continue
        e = embs[m["id"]]
        s_event = cos(e, event_emb)
        s_rep = cos(e, rep)
        if s_event < threshold and s_rep < threshold:
            out.append((m, s_event, s_rep))
    return out


# 묶음 안 기사들과의 **평균** 유사도. 중심과의 코사인을 쓰면 묶음이 커질수록 중심이 흐려져
# 값이 부풀고, "이 대통령 ~" 동정 기사가 눈덩이처럼 한 묶음(103건)으로 뭉쳤다.
JOIN_THRESHOLD = 0.66
WINDOW_DAYS = 7


def _ts(v) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def recluster(
    members: list[dict],
    embs: dict[str, list[float]],
    cos,
    join: float = JOIN_THRESHOLD,
    window_days: int = WINDOW_DAYS,
) -> list[list[dict]]:
    """사건 하나의 기사를 같은 일끼리 다시 나눈다. 임베딩 없는 기사는 빼고 돌려준다.

    시간 순으로 훑는다. **첫 기사**가 window_days 안인 묶음 가운데 기사들과의 평균 유사도가
    가장 높은 곳이 join 이상이면 거기 넣고, 아니면 새 묶음을 연다.
    """
    items = [m for m in members if m["id"] in embs and _ts(m.get("published_at"))]
    items.sort(key=lambda m: _ts(m["published_at"]))
    groups: list[dict] = []
    for m in items:
        e = embs[m["id"]]
        t = _ts(m["published_at"])
        best, best_s = None, -1.0
        for g in groups:
            # 마지막 기사 기준으로 재면 묶음이 사슬처럼 몇 주씩 늘어나 "인사 발표" 같은
            # 주제 전체(중수청장·특별감찰관·법무장관·경찰청장)가 한 사건이 된다
            if (t - g["first"]).total_seconds() > window_days * 86400:
                continue
            s = sum(cos(e, v) for v in g["vecs"]) / len(g["vecs"])
            if s > best_s:
                best, best_s = g, s
        if best is not None and best_s >= join:
            best["items"].append(m)
            best["vecs"].append(e)
            best["last"] = t
        else:
            groups.append({"items": [m], "vecs": [e], "first": t, "last": t})
    return [g["items"] for g in groups]


def plan_event(members, rep_id, embs, cos, join: float = JOIN_THRESHOLD) -> tuple[list[dict], list[list[dict]]]:
    """(원래 사건에 남길 기사, 새 사건으로 뺄 묶음들). 나눌 게 없으면 ([], [])."""
    groups = recluster(members, embs, cos, join=join)
    if len(groups) <= 1:
        return [], []
    keep = next((g for g in groups if any(m["id"] == rep_id for m in g)), None)
    if keep is None:
        return [], []
    # 임베딩·날짜가 없어 나누지 못한 기사는 원래 사건에 그대로 둔다
    placed = {m["id"] for g in groups for m in g}
    keep = keep + [m for m in members if m["id"] not in placed]
    return keep, [g for g in groups if g is not keep and not any(m["id"] == rep_id for m in g)]


def _load(client):
    from db import fetch_all

    links = fetch_all(lambda a, b: client.table("cluster_issues").select("cluster_id, issue_id").range(a, b).execute().data)
    issues = fetch_all(lambda a, b: client.table("issues").select(
        "id, title, summary, event_id, published_at, source_name, actor_name, category, camp, verified, "
        "trust_level, position_weight, criminal_stage, institutional_stage, source_tier"
    ).range(a, b).execute().data)
    by_issue = {i["id"]: i for i in issues}

    members: dict[str, set[str]] = defaultdict(set)
    for l in links:
        members[l["cluster_id"]].add(l["issue_id"])
    for i in issues:
        if i.get("event_id"):
            members[i["event_id"]].add(i["id"])
    multi = {cid: ids for cid, ids in members.items() if len(ids) >= MIN_MEMBERS}

    clusters = {}
    ids = list(multi)
    for k in range(0, len(ids), 100):
        rows = client.table("issue_clusters").select(
            f"id, summary, representative_issue_id, issue_count, {EMBEDDING_COLUMN}"
        ).in_("id", ids[k:k + 100]).execute().data
        clusters.update({r["id"]: r for r in rows})
    return multi, clusters, by_issue


def run(apply: bool) -> int:
    from db import get_client
    from event_manager import create_event
    from event_matcher import _parse_embedding, cosine_similarity
    import embedder

    client = get_client()
    multi, clusters, by_issue = _load(client)
    only = _arg("--events")
    only = {x.strip() for x in only.split(",") if x.strip()} if only else None
    if only:
        # 지정한 사건만 임베딩한다 — 전부 하면 러너 CPU 로 10분 가까이 걸린다
        multi = {cid: ids for cid, ids in multi.items() if any(cid.startswith(x) for x in only)}
    print(f"기사 2건 이상인 사건 {len(multi)}건 검사")

    need = sorted({iid for ids in multi.values() for iid in ids if iid in by_issue})
    texts = [issue_text(by_issue[i]) for i in need]
    vecs = []
    for k in range(0, len(texts), 64):
        vecs += embedder.encode(texts[k:k + 64])
    embs = dict(zip(need, vecs))

    if "--dump" in sys.argv:
        _dump(multi, clusters, by_issue, need, vecs, _parse_embedding)

    join = float(_arg("--join") or JOIN_THRESHOLD)
    limit = int(_arg("--limit") or 0)
    verbose = "--verbose" in sys.argv

    plan = []
    for cid, ids in multi.items():
        c = clusters.get(cid)
        if not c:
            continue
        ev = c.get(EMBEDDING_COLUMN)
        ev = _parse_embedding(ev) if ev else None
        mem = [by_issue[i] for i in ids if i in by_issue]
        rep = c.get("representative_issue_id")
        if not find_outliers(mem, ev, rep, embs, cosine_similarity):
            continue
        keep, moves = plan_event(mem, rep, embs, cosine_similarity, join=join)
        if moves:
            plan.append((c, keep, moves))

    # 큰 것부터. --limit 으로 한 번에 몇 곳만 나눈다
    plan.sort(key=lambda p: -sum(len(g) for g in p[2]))
    if limit:
        plan = plan[:limit]

    n_moved = sum(len(g) for _, _, moves in plan for g in moves)
    n_new = sum(len(moves) for _, _, moves in plan)
    print(f"나눌 사건 {len(plan)}건 · 옮길 기사 {n_moved}건 · 새 사건 {n_new}건\n")
    for c, keep, moves in sorted(plan, key=lambda p: -sum(len(g) for g in p[2])):
        print(f"[{c['id'][:8]}] {(c.get('summary') or '')[:50]}  (남김 {len(keep)})")
        print(f"    = {(keep[0].get('title') or '')[:60]}")
        for g in sorted(moves, key=len, reverse=True):
            print(f"    → {len(g):>3}  {(g[0].get('title') or '')[:60]}")
            if verbose and len(g) > 1:
                for m in g[1:]:
                    print(f"            · {(m.get('title') or '')[:60]}")

    if not apply:
        print("\n실제로 나누려면: python split_mismatched_events.py --apply")
        return 0

    rollback = []
    for c, keep, moves in plan:
        for g in moves:
            for m in g:
                client.table("cluster_issues").delete().eq("cluster_id", c["id"]).eq("issue_id", m["id"]).execute()
            head = g[0]
            new = create_event({**head, "headline": head.get("title") or ""}, embs[head["id"]])
            if not new:
                # 새 사건을 못 만들었으면 원래대로 돌린다 — 기사가 어느 사건에도 없으면 안 된다
                for m in g:
                    client.table("cluster_issues").insert({"cluster_id": c["id"], "issue_id": m["id"]}).execute()
                    client.table("issues").update({"event_id": c["id"]}).eq("id", m["id"]).execute()
                print(f"  [실패] {head['id'][:8]} 묶음은 원래 사건에 그대로 둠")
                continue
            for m in g[1:]:
                client.table("cluster_issues").insert({"cluster_id": new["id"], "issue_id": m["id"]}).execute()
                client.table("issues").update({"event_id": new["id"]}).eq("id", m["id"]).execute()
            moved = [m["id"] for m in g]
            client.table("issue_clusters").update(_stats(g)).eq("id", new["id"]).execute()
            rollback.append({"from": c["id"], "to": new["id"], "issue_ids": moved})

        upd = _stats(keep)
        titles = {(m.get("title") or "").strip() for m in keep}
        if (c.get("summary") or "").strip() not in titles:
            rep = next(m for m in keep if m["id"] == c.get("representative_issue_id"))
            upd["summary"] = (rep.get("title") or "")[:300]
        client.table("issue_clusters").update(upd).eq("id", c["id"]).execute()

    path = f"rollback_split_{datetime.now():%Y%m%d_%H%M%S}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rollback, f, ensure_ascii=False, indent=1)
    print(f"\n사건 {len(plan)}곳을 나눔 · 새 사건 {len(rollback)}건 · 되돌리기 정보: {path}")
    return 0


def _arg(name: str) -> str | None:
    for a in sys.argv[1:]:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def _dump(multi, clusters, by_issue, need, vecs, parse) -> None:
    """임계값을 밖에서 맞춰 보려고 임베딩과 묶음을 파일로 남긴다(드라이런 전용)."""
    import numpy as np

    ev_ids = [cid for cid in multi if clusters.get(cid) and clusters[cid].get(EMBEDDING_COLUMN)]
    np.savez_compressed(
        "split_dump.npz",
        ids=np.array(need),
        vecs=np.asarray(vecs, dtype=np.float16),
        ev_ids=np.array(ev_ids),
        ev_vecs=np.asarray([parse(clusters[c][EMBEDDING_COLUMN]) for c in ev_ids], dtype=np.float16),
    )
    meta = {
        "events": {cid: {"summary": clusters[cid].get("summary"), "rep": clusters[cid].get("representative_issue_id"),
                         "members": sorted(multi[cid])} for cid in multi if cid in clusters},
        "issues": {i: {"title": by_issue[i].get("title"), "published_at": by_issue[i].get("published_at")} for i in need},
    }
    with open("split_dump.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)


def _stats(items: list[dict]) -> dict:
    times = sorted(t for t in (_ts(m.get("published_at")) for m in items) if t)
    out = {
        "issue_count": len(items),
        "coverage_count": max(len({m.get("source_name") for m in items if m.get("source_name")}), 1),
    }
    if times:
        out["first_reported_at"] = times[0].isoformat()
        out["last_reported_at"] = times[-1].isoformat()
    return out


if __name__ == "__main__":
    sys.exit(run(apply="--apply" in sys.argv))
