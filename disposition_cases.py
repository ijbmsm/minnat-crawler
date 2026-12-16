"""처분 기록 → 사건(case) + 코드(feature) — 코드북 fv1 (2026-12-16)

## 왜 이것이 있나

예전 점수(scorer.score_core)는 한 행 = 한 보도 묶음이었다. 그래서
  - 같은 사건이 여러 번 셌다 (기소·1심·2심·확정·사면이 각각 한 행, 같은 시드가 두 번).
  - 처분이 아닌 것(논란·정책·탄핵 기각·수사 착수·결심 공판)도 점수를 받았다.
  - 점수의 65%가 보도량·헤드라인 일수라, 같은 확정 판결도 어디서 들어왔는지에 따라 5배 차이가 났다.

이제 두 층으로 나눈다.
  1) **코드(feature)** — 이 파일. 각 처분 기록에 "처분인가, 무슨 단계인가, 어느 사건인가, 본인인가"를
     붙인다. 규칙(정규식)과 codebook/disposition_overrides.json 의 개별 판정만 쓴다. LLM 호출 없음.
  2) **채점(score)** — DB 함수 rescore(version). scoring_versions.spec 만 바꾸면 SQL 한 번으로 다시 매긴다.

규칙을 고치면 FEATURE_VERSION 을 올린다(이전 코드는 그대로 남아 비교된다).

    python disposition_cases.py            # 얼마나 바뀌는지만 본다
    python disposition_cases.py --apply    # 코드를 저장하고 모든 판을 다시 매긴다
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

FEATURE_VERSION = "fv1"
RULE_CODER = f"rule:{FEATURE_VERSION}"
REVIEW_CODER = "review:claude-2026-12-16"

SCORED = (
    "criminal_conviction", "civil_judgment", "ethics_violation",
    "factcheck_false", "self_admission", "official_misconduct",
)
CRIMINAL_KINDS = {
    "indicted", "suspended_indictment", "guilty_1st", "guilty_2nd", "confirmed", "pardoned",
    "not_guilty", "no_charges", "dismissed",
}

# 처분이 아니라 절차를 알리는 보도
PROCEDURAL = re.compile(r"결심|구형|선고\s*(예정|앞두|연기|지연|기일)|선고\s*\d+월|첫\s*공판|공판\s*(시작|진행)|혐의\s*부인")
ACQUITTAL = re.compile(r"무죄|공소\s*기각|무혐의|불기소")
REMAND = re.compile(r"파기\s*환송")
# 비형사 분류에서 기관의 결정이 있다는 표지
SANCTION = re.compile(r"징계|경고|제명|당원권|출당|처분|과태료|고발|요구|확정|판결|패소|배상|해임|파면|주의|시정")
ALLEGATION = re.compile(r"의혹|논란|공방|갈등")

ROOT = Path(__file__).resolve().parent
OVERRIDES_PATH = ROOT / "codebook" / "disposition_overrides.json"
RULES_PATH = ROOT / "codebook" / "case_rules.json"


def load_codebook() -> tuple[dict, list]:
    ov = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    ov.pop("_about", None)
    rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))["rules"]
    return ov, rules


def _day(v: str | None) -> str | None:
    return v[:10] if v else None


def decided_on(r: dict) -> tuple[str | None, str]:
    """처분일 추정. 보도일이지 결정문 날짜가 아니다 — date_quality 로 알린다.

    2026-09-16 손 시드는 여러 해를 한 행에 담아 last_reported_at 이 마지막 상태다.
    그중 2025-05-25/26 은 시드를 넣을 때 박힌 자리값이라 날짜로 믿을 수 없다.
    """
    av = (r.get("av") or "-")
    seeded = av in ("-", "") and (r.get("created_at") or "").startswith("2026-09-16")
    if seeded:
        last = _day(r.get("last_reported_at"))
        if last in ("2025-05-25", "2025-05-26"):
            return last, "placeholder"
        return last, "seed"
    return _day(r.get("first_reported_at")) or _day(r.get("last_reported_at")), "report"


def track_of(r: dict) -> str:
    ist = r.get("institutional_stage") or ""
    if ist.startswith("impeachment_"):
        return "constitutional"
    return {
        "criminal_conviction": "criminal",
        "official_misconduct": "administrative",
        "ethics_violation": "ethics",
        "civil_judgment": "civil",
        "self_admission": "admission",
        "factcheck_false": "admission",
    }.get(r["category"], "administrative")


def case_label(r: dict, rules: list) -> str:
    actor = r.get("actor_name") or "?"
    t = track_of(r)
    if t == "constitutional":
        return "탄핵"  # 한 사람의 탄핵은 한 사건 (소추·인용 보도가 여러 행이어도)
    if t != "criminal":
        return f"#{r['id'][:8]}"  # 비형사는 행마다 한 사건 (묶을 근거가 아직 없다)
    s = r.get("summary") or ""
    for a, pat, label in rules:
        if a == actor and re.search(pat, s):
            return label
    return "형사"


def code_row(r: dict, ov: dict, rules: list) -> dict:
    """한 처분 기록 → 코드 한 줄 + 그 사건의 열쇠."""
    o = ov.get(r["id"], {})
    track = o.get("track") or track_of(r)
    s = r.get("summary") or ""
    ist = r.get("institutional_stage") or ""
    reason = None
    kind = None

    if track == "constitutional":
        kind = {
            "impeachment_upheld": "impeachment_upheld",
            "impeachment_rejected": "impeachment_rejected",
            "impeachment_passed": "impeachment_passed",
        }.get(ist)
        if kind is None:
            reason = "탄핵 발의·진행 — 결정 아님"
    elif track == "criminal":
        st = r.get("criminal_stage")
        if PROCEDURAL.search(s):
            reason = "절차 뉴스(결심·구형·선고 예정)"
        elif REMAND.search(s):
            kind = "remanded"
        elif ACQUITTAL.search(s):
            kind = "not_guilty"
        elif st in CRIMINAL_KINDS:
            kind = st
        elif st == "investigation":
            reason = "수사 단계 — 처분 아님"
        else:
            reason = "형사 단계 없음"
    elif track == "admission":
        kind = "admission"
    elif track == "civil":
        kind = "civil_loss"
    else:  # administrative / ethics
        if ALLEGATION.search(s) and not SANCTION.search(s):
            reason = "의혹·논란 — 기관 결정 표지 없음"
        else:
            kind = "sanction"

    coder = RULE_CODER
    note = o.get("note")
    if "kind" in o:
        kind, reason, coder = o["kind"], None, REVIEW_CODER
    if "not_disposition" in o:
        kind, reason, coder = None, o["not_disposition"], REVIEW_CODER
    if "role" in o or "case_label" in o:
        coder = REVIEW_CODER

    role = o.get("role", "officeholder")
    label = o.get("case_label") or case_label(r, rules)
    camp = r.get("camp") if r.get("camp") in ("blue", "red") else "other"
    actor = r.get("actor_name") or "?"
    if role != "officeholder":
        label = f"{label}·{role}"
    on, quality = decided_on(r)
    tier, verified = r.get("source_tier"), bool(r.get("verified"))
    return {
        "case": {
            "case_key": f"{camp}|{actor}|{label}",
            "person_name": actor,
            "person_role": role,
            "camp_at_act": camp,
            "charge_label": label,
            "track": track,
        },
        "code": {
            "cluster_id": r["id"],
            "feature_version": FEATURE_VERSION,
            "is_disposition": kind is not None,
            "exclude_reason": reason,
            "kind": kind,
            "decided_on": on,
            "date_quality": quality,
            "verified_gate": not (tier == 4 or (tier == 3 and not verified)),
            "coder": coder,
            "note": note,
        },
    }


def build(rows: list[dict], ov: dict | None = None, rules: list | None = None) -> tuple[dict, list]:
    """순수 함수: 처분 기록 → (case_key → case, codes)."""
    if ov is None or rules is None:
        ov, rules = load_codebook()
    cases: dict[str, dict] = {}
    codes: list[dict] = []
    for r in rows:
        if r.get("category") not in SCORED:
            continue
        out = code_row(r, ov, rules)
        k = out["case"]["case_key"]
        cases.setdefault(k, out["case"])
        # 한 사건에 형사·헌법이 섞이면 먼저 본 트랙을 쓴다 — 열쇠가 트랙별로 갈리므로 드물다
        out["code"]["case_key"] = k
        codes.append(out["code"])
    return cases, codes


# ── DB ─────────────────────────────────────────────────────────────────

def fetch_rows(client) -> list[dict]:
    from db import fetch_all
    rows = fetch_all(lambda a, b: client.table("issue_clusters").select(
        "id, category, camp, actor_name, criminal_stage, institutional_stage, source_tier, verified, "
        "first_reported_at, last_reported_at, created_at, summary, case_id"
    ).in_("category", list(SCORED)).order("id").range(a, b).execute().data)
    # 시드/백필 구분(analyzer_version)은 issues 에 있다
    ids = [r["id"] for r in rows]
    av: dict[str, str] = {}
    for i in range(0, len(ids), 200):
        part = client.table("issues").select("event_id, analyzer_version").in_("event_id", ids[i:i + 200]).execute().data
        for p in part:
            if p.get("analyzer_version"):
                av[p["event_id"]] = p["analyzer_version"]
    for r in rows:
        r["av"] = av.get(r["id"], "-")
    return rows


def apply(client, cases: dict, codes: list, current: dict | None = None) -> None:
    """코드를 저장하고 모든 판을 다시 매긴다. current = {cluster_id: 지금 붙어 있는 case_id}."""
    keys = list(cases)
    for i in range(0, len(keys), 200):
        client.table("disp_cases").upsert([cases[k] for k in keys[i:i + 200]], on_conflict="case_key").execute()
    id_of: dict[str, str] = {}
    for i in range(0, len(keys), 200):
        for c in client.table("disp_cases").select("id, case_key").in_("case_key", keys[i:i + 200]).execute().data:
            id_of[c["case_key"]] = c["id"]
    payload = []
    for c in codes:
        row = {k: v for k, v in c.items() if k != "case_key"}
        row["case_id"] = id_of[c["case_key"]]
        payload.append(row)
    for i in range(0, len(payload), 200):
        client.table("disp_codes").upsert(payload[i:i + 200], on_conflict="cluster_id,feature_version").execute()
    current = current or {}
    for c in payload:
        want = c["case_id"] if c["is_disposition"] else None
        if current.get(c["cluster_id"]) != want:
            client.table("issue_clusters").update({"case_id": want}).eq("id", c["cluster_id"]).execute()
    res = client.rpc("rescore_all", {}).execute().data
    print(f"[cases] 다시 매김: {res}")


def summarize(cases: dict, codes: list) -> None:
    from collections import Counter
    disp = [c for c in codes if c["is_disposition"]]
    print(f"[cases] 기록 {len(codes)} → 처분 {len(disp)} · 사건 {len(cases)} ({FEATURE_VERSION}, {date.today()})")
    print("  빠진 이유:", dict(Counter(c["exclude_reason"] for c in codes if not c["is_disposition"]).most_common(8)))
    print("  단계:", dict(Counter(c["kind"] for c in disp)))


def main(argv: list[str]) -> None:
    from db import get_client
    client = get_client()
    rows = fetch_rows(client)
    cases, codes = build(rows)
    summarize(cases, codes)
    if "--apply" in argv:
        apply(client, cases, codes, {r["id"]: r.get("case_id") for r in rows})


if __name__ == "__main__":
    main(sys.argv[1:])
