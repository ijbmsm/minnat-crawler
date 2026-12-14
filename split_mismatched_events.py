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

뗀 기사는 새 사건 하나씩이 된다(create_event). 사안 묶음은 다음 수집 때
storyline_discover 가 관계로 다시 묶는다.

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
    print(f"기사 2건 이상인 사건 {len(multi)}건 검사")

    need = sorted({iid for ids in multi.values() for iid in ids if iid in by_issue})
    texts = [issue_text(by_issue[i]) for i in need]
    vecs = []
    for k in range(0, len(texts), 64):
        vecs += embedder.encode(texts[k:k + 64])
    embs = dict(zip(need, vecs))

    plan = []
    for cid, ids in multi.items():
        c = clusters.get(cid)
        if not c:
            continue
        ev = c.get(EMBEDDING_COLUMN)
        ev = _parse_embedding(ev) if ev else None
        mem = [by_issue[i] for i in ids if i in by_issue]
        for m, s_ev, s_rep in find_outliers(mem, ev, c.get("representative_issue_id"), embs, cosine_similarity):
            plan.append((c, m, s_ev, s_rep))

    print(f"뗄 기사 {len(plan)}건\n")
    for c, m, s_ev, s_rep in sorted(plan, key=lambda p: p[2]):
        print(f"  사건 {s_ev:.2f} · 대표 {s_rep:.2f}  [{c['id'][:8]}] {(c.get('summary') or '')[:40]}")
        print(f"      ✂ {(m.get('title') or '')[:70]}")

    if not apply:
        print("\n실제로 떼려면: python split_mismatched_events.py --apply")
        return 0

    rollback = []
    touched: dict[str, int] = defaultdict(int)
    for c, m, s_ev, s_rep in plan:
        client.table("cluster_issues").delete().eq("cluster_id", c["id"]).eq("issue_id", m["id"]).execute()
        new = create_event({**m, "headline": m.get("title") or ""}, embs[m["id"]])
        if not new:
            # 새 사건을 못 만들었으면 원래대로 돌린다 — 기사가 어느 사건에도 없으면 안 된다
            client.table("cluster_issues").insert({"cluster_id": c["id"], "issue_id": m["id"]}).execute()
            client.table("issues").update({"event_id": c["id"]}).eq("id", m["id"]).execute()
            print(f"  [실패] {m['id'][:8]} 원래 사건에 그대로 둠")
            continue
        rollback.append({"issue_id": m["id"], "from": c["id"], "to": new["id"],
                         "sim_event": round(s_ev, 3), "sim_rep": round(s_rep, 3)})
        touched[c["id"]] += 1

    for cid in touched:
        n = len(client.table("cluster_issues").select("issue_id").eq("cluster_id", cid).execute().data)
        client.table("issue_clusters").update({"issue_count": max(n, 1)}).eq("id", cid).execute()

    path = f"rollback_split_{datetime.now():%Y%m%d_%H%M%S}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rollback, f, ensure_ascii=False, indent=1)
    print(f"\n기사 {len(rollback)}건을 사건 {len(touched)}곳에서 뗌 · 되돌리기 정보: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(run(apply="--apply" in sys.argv))
