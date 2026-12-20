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

## fv2 (2026-12-20) — 묶음 요약이 아니라 기사 제목으로

fv1 은 한 묶음(issue_clusters 행)의 단계를 묶음 요약(summary)으로 정했다. 요약은 묶음의 첫 기사라서
같은 묶음에 뒤 단계 기사가 붙어도 단계가 바뀌지 않았다. 실제로
  - 오세훈: 묶음 기사 49건 중 46건이 "2심 무죄"인데 첫 기사 "1심 당선무효형, 2심 진행" 때문에 1심 유죄로 판에 남았다.
  - 윤석열: "정치자금 2심 무죄" 묶음에 "허위사실공표 2심 유죄" 기사 15건이 붙어, 선거법 사건이 판에서 빠졌다.
그래서 크롤러가 모은 묶음은 기사 제목마다 단계와 사건(case_rules)을 따로 붙인다.
  - 한 사건 안에서는 가장 늦은 처분 기사 날의 앞 3일 안에서 가장 많은 단계를 쓴다(제목 한두 개 오타에 흔들리지 않게).
  - 같은 묶음에 다른 사건 기사가 있으면 그 사건은 따로 한 줄(part)로 저장한다.
  - 2026-09-16 손 시드는 기사 날짜가 믿을 수 없어 fv1 방식 그대로 둔다.
  - 사람 검토(overrides)의 kind 는 검토일(as_of) 뒤에 새 처분 기사가 나오면 기사 쪽이 이긴다.

    python disposition_cases.py            # 얼마나 바뀌는지만 본다
    python disposition_cases.py --apply    # 코드를 저장하고 모든 판을 다시 매긴다
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

FEATURE_VERSION = "fv2"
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

# ── 기사 제목 한 줄의 단계 (fv2) ─────────────────────────────────────────
# 순서가 중요하다: 절차 → 파기환송 → 무죄 → 사면 → 확정 → 2심 → 1심 → 기소.
PARDON = re.compile(r"사면|복권")
PARDON_TALK = re.compile(r"사면\s*(요구|건의|촉구|반대|논란|거론|검토|불가|가능성)")
CONFIRM = re.compile(r"확정|대법원?[^,·…]{0,12}유죄")
SECOND = re.compile(r"2심|항소심|고법")
FIRST = re.compile(r"1심")
STAGE = re.compile(r"2심|항소심|고법|1심")
VERDICT = re.compile(r"유죄|징역|벌금|집행유예|집유|실형|당선무효|법정구속|선고유예")
SUSPENDED = re.compile(r"기소유예")
INDICT = re.compile(r"기소")
# 같은 사건 안에서 "가장 늦은 처분"을 볼 때 그 앞 며칠까지를 한 결정으로 본다
WINDOW_DAYS = 3
REVIEW_AS_OF = "2026-12-16"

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
    if is_seed(r):
        last = _day(r.get("last_reported_at"))
        if last in ("2025-05-25", "2025-05-26"):
            return last, "placeholder"
        return last, "seed"
    return _day(r.get("first_reported_at")) or _day(r.get("last_reported_at")), "report"


def is_seed(r: dict) -> bool:
    av = (r.get("av") or "-")
    return av in ("-", "") and (r.get("created_at") or "").startswith("2026-09-16")


def article_kind(title: str) -> str | None:
    """기사 제목 한 줄 → 형사 단계. 처분이 아니면(절차·주장·반응) None."""
    t = title or ""
    if PROCEDURAL.search(t):
        return None
    if REMAND.search(t):
        return "remanded"
    if ACQUITTAL.search(t):
        return "not_guilty"
    if PARDON.search(t) and not PARDON_TALK.search(t):
        return "pardoned"
    if CONFIRM.search(t):
        return "confirmed"
    v = VERDICT.search(t)
    if v:
        # 판결 말 바로 앞의 심급을 쓴다: "1심 당선무효형, 2심 진행" 은 1심 유죄다
        marks = [(m.start(), "guilty_2nd" if SECOND.fullmatch(m.group()) else "guilty_1st")
                 for m in STAGE.finditer(t)]
        before = [k for pos, k in marks if pos < v.start()]
        if before:
            return before[-1]
        if marks:
            return marks[0][1]
    if SUSPENDED.search(t):
        return "suspended_indictment"
    if INDICT.search(t):
        return "indicted"
    return None


def label_for(actor: str, text: str, rules: list) -> str | None:
    for a, pat, label in rules:
        if a == actor and re.search(pat, text or ""):
            return label
    return None


def pick_kind(arts: list[dict]) -> dict | None:
    """한 사건의 기사들(kind 붙은 것) → 현재 결정 하나.

    가장 늦은 처분 기사 날 D 에서 앞 WINDOW_DAYS 일 안의 기사로 다수결한다. 같으면 더 늦게 나온 쪽.
    결정일은 이긴 단계가 처음 보도된 날(D 앞 14일 안).
    """
    disp = [a for a in arts if a.get("kind")]
    if not disp:
        return None
    last = max(a["day"] for a in disp)
    lo = (date.fromisoformat(last) - timedelta(days=WINDOW_DAYS)).isoformat()
    recent = [a for a in disp if a["day"] >= lo]
    count: dict[str, list] = {}
    for a in recent:
        count.setdefault(a["kind"], []).append(a)
    kind = max(count, key=lambda k: (len(count[k]), max(x["day"] for x in count[k])))
    far = (date.fromisoformat(last) - timedelta(days=14)).isoformat()
    same = sorted((a for a in disp if a["kind"] == kind and a["day"] >= far), key=lambda a: a["day"])
    return {"kind": kind, "decided_on": same[0]["day"], "issue_id": same[-1].get("id"),
            "votes": len(count[kind]), "of": len(recent)}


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
            "part": "",
            "issue_id": None,
        },
    }


def _criminal_parts(r: dict, ov: dict, rules: list, main: dict) -> list[dict]:
    """크롤러 묶음을 기사 제목으로 다시 판정한다 (fv2). main = code_row 결과(묶음 요약 기준)."""
    arts = r.get("articles") or []
    o = ov.get(r["id"], {})
    if (main["case"]["track"] != "criminal" or is_seed(r) or not arts
            or "not_disposition" in o or "case_label" in o or "role" in o):
        return [main]
    actor = r.get("actor_name") or "?"
    mine = [(pat, label) for a, pat, label in rules if a == actor]
    catch_all = {label for pat, label in mine if pat == "."}
    main_label = main["case"]["charge_label"]
    groups: dict[str, list] = {main_label: []}
    for a in arts:
        lab = label_for(actor, a.get("title"), rules) if mine else None
        if lab is None or lab == main_label:
            lab = main_label
        elif lab in catch_all:
            # 제목에 혐의 표지가 없어 "나머지" 규칙에 걸렸다. 묶음 자체가 그 나머지 사건이면 같이 세고,
            # 다른 사건 묶음이면 어느 사건 기사인지 모르니 세지 않는다
            # (예: 윤석열 정치자금 묶음의 "항소심 집행유예, 대법원 상고" 는 선거법 기사다).
            continue
        groups.setdefault(lab, []).append({
            "id": a.get("id"), "day": (a.get("published_at") or "")[:10],
            "kind": article_kind(a.get("title")),
        })
    out = []
    camp = main["case"]["camp_at_act"]
    for lab, items in groups.items():
        items = [x for x in items if x["day"]]
        got = pick_kind(items)
        if lab == main_label:
            code = dict(main["code"])
            override_kind = "kind" in o
            newer = got and got["decided_on"] > o.get("as_of", REVIEW_AS_OF)
            if got and (not override_kind or newer):
                code.update(kind=got["kind"], is_disposition=True, exclude_reason=None,
                            decided_on=got["decided_on"], date_quality="article",
                            issue_id=got["issue_id"], coder=RULE_CODER,
                            note=f"기사 {got['votes']}/{got['of']}건")
            out.append({"case": main["case"], "code": code})
            continue
        if not got:
            continue
        case = dict(main["case"], case_key=f"{camp}|{actor}|{lab}", charge_label=lab)
        code = dict(main["code"], part=lab, kind=got["kind"], is_disposition=True, exclude_reason=None,
                    decided_on=got["decided_on"], date_quality="article", issue_id=got["issue_id"],
                    coder=RULE_CODER, note=f"같은 묶음의 다른 사건 · 기사 {got['votes']}/{got['of']}건")
        out.append({"case": case, "code": code})
    if not any(x["code"]["part"] == "" for x in out):
        out.insert(0, main)
    return out


def build(rows: list[dict], ov: dict | None = None, rules: list | None = None) -> tuple[dict, list]:
    """순수 함수: 처분 기록 → (case_key → case, codes). 한 묶음이 여러 사건(part)을 낼 수 있다."""
    if ov is None or rules is None:
        ov, rules = load_codebook()
    cases: dict[str, dict] = {}
    codes: list[dict] = []
    for r in rows:
        if r.get("category") not in SCORED:
            continue
        main = code_row(r, ov, rules)
        for out in _criminal_parts(r, ov, rules, main):
            k = out["case"]["case_key"]
            cases.setdefault(k, out["case"])
            # 한 사건에 형사·헌법이 섞이면 먼저 본 트랙을 쓴다 — 열쇠가 트랙별로 갈리므로 드물다
            code = dict(out["code"], case_key=k)
            codes.append(code)
    return cases, codes


# ── DB ─────────────────────────────────────────────────────────────────

def fetch_rows(client) -> list[dict]:
    from db import fetch_all
    rows = fetch_all(lambda a, b: client.table("issue_clusters").select(
        "id, category, camp, actor_name, criminal_stage, institutional_stage, source_tier, verified, "
        "first_reported_at, last_reported_at, created_at, summary, case_id"
    ).in_("category", list(SCORED)).order("id").range(a, b).execute().data)
    # 시드/백필 구분(analyzer_version)과 기사 제목(fv2)은 issues 에 있다
    ids = [r["id"] for r in rows]
    av: dict[str, str] = {}
    arts: dict[str, list] = {}
    for i in range(0, len(ids), 100):
        part = fetch_all(lambda a, b, chunk=ids[i:i + 100]: client.table("issues").select(
            "id, event_id, title, published_at, analyzer_version"
        ).in_("event_id", chunk).order("id").range(a, b).execute().data)
        for p in part:
            if p.get("analyzer_version"):
                av[p["event_id"]] = p["analyzer_version"]
            arts.setdefault(p["event_id"], []).append(
                {"id": p["id"], "title": p.get("title"), "published_at": p.get("published_at")})
    for r in rows:
        r["av"] = av.get(r["id"], "-")
        r["articles"] = arts.get(r["id"], [])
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
        client.table("disp_codes").upsert(payload[i:i + 200], on_conflict="cluster_id,feature_version,part").execute()
    # 지난 실행에 있었는데 이번에 안 나온 part(같은 묶음의 다른 사건)는 지운다
    from db import fetch_all
    want_parts = {(c["cluster_id"], c["part"]) for c in payload if c["part"]}
    old_parts = fetch_all(lambda a, b: client.table("disp_codes").select("cluster_id, part")
                          .eq("feature_version", FEATURE_VERSION).neq("part", "")
                          .order("cluster_id").range(a, b).execute().data)
    for o in old_parts:
        if (o["cluster_id"], o["part"]) not in want_parts:
            client.table("disp_codes").delete().eq("cluster_id", o["cluster_id"]) \
                .eq("feature_version", FEATURE_VERSION).eq("part", o["part"]).execute()
    current = current or {}
    for c in payload:
        if c["part"]:
            continue  # 묶음 자체의 사건은 요약 기준(part '') 한 줄만 issue_clusters 에 붙인다
        want = c["case_id"] if c["is_disposition"] else None
        if current.get(c["cluster_id"]) != want:
            client.table("issue_clusters").update({"case_id": want}).eq("id", c["cluster_id"]).execute()
    res = client.rpc("rescore_all", {}).execute().data
    print(f"[cases] 다시 매김: {res}")


def summarize(cases: dict, codes: list) -> None:
    from collections import Counter
    disp = [c for c in codes if c["is_disposition"]]
    print(f"[cases] 기록 {len(codes)} → 처분 {len(disp)} · 사건 {len(cases)} ({FEATURE_VERSION}, {date.today()})")
    print("  기사로 판정:", sum(1 for c in disp if c.get("date_quality") == "article"),
          "· 같은 묶음의 다른 사건:", sum(1 for c in codes if c.get("part")))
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
