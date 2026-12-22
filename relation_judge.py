"""사건 관계 판정 — Sonnet 5.5.

사이트의 관계 규칙(minnat `src/lib/relations.ts`)은 **겹치는 말**이 있어야만 두 기사를 잇는다.
그래서 정확하지만 놓치는 게 있다. 2026-12-13 표본에서 놓친 것은 거의 전부 말이 안 겹치는
원인 → 결과였다.

    최민희 "하이에나" 발언  →  윤리심판원 징계          (겹치는 말: 없음)
    김상욱 성매매 의혹 고발  →  경찰 불송치             (겹치는 말: 없음)

이 모듈이 그 빈자리를 메운다. 규칙을 대신하지 않는다 — 규칙이 이은 것은 그대로 두고,
여기서 판정한 연결을 **덧붙인다.**

틀린 연결보다 빈칸이 낫다. 그래서 받아들이는 조건이 좁다.
  1. 두 기사 본문에서 근거 문장을 **그대로** 인용해야 한다. 인용이 입력에 없으면 버린다.
  2. 확신(confidence)이 low 면 잇지 않는다 (high·medium 만 잇는다).
  3. 날짜 방향이 맞아야 한다. "앞선 원인" 인데 날짜가 뒤면 버린다.

같은 일을 다룬 다른 매체 기사는 same 으로 따로 답하게 한다 (2026-12-14: 판정 연결 165개 중 48개가
같은 날 같은 일 보도를 앞뒤·반론으로 이은 것이었다 — 고르는 칸에 '같은 일'이 없었기 때문이다).

판정 결과는 `issue_relations` 에 쌓는다(minnat `supabase/032-issue-relations.sql`).
잇지 않기로 한 쌍도 kind='none' 으로 남긴다 — 다음 실행에서 같은 쌍을 다시 묻지 않는다.

사용법
  python relation_judge.py --days 14 --max-anchors 60            # 판정만 하고 출력 (쓰지 않음)
  python relation_judge.py --days 14 --max-anchors 60 --apply    # issue_relations 에 저장
  python relation_judge.py --dump-holdout out.json                # 평가용 표본 뽑기 (읽기만)
  python relation_judge.py --eval tests/fixtures/relation_holdout.json   # 라벨 붙인 표본으로 채점
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from datetime import datetime, timedelta, timezone

from model_caps import FAST_MODEL, QUALITY_FALLBACK_MODEL, QUALITY_MODEL, cached_system, is_refusal, json_output, log_usage, no_thinking_kwargs, text_of

# 2026-12-16 예산: Sonnet → Haiku 5.5, adaptive 생각 켬. 독자가 읽는 글이 아니라 판정이고,
# 받아들이는 조건(원문 그대로 인용·확신·날짜 방향)은 모델과 상관없이 여기서 검사한다.
# 놓친 연결은 빈칸으로 남을 뿐이다. 품질은 --eval 로 확인한다.
MODEL = os.environ.get("RELATION_JUDGE_MODEL") or FAST_MODEL
# 평가용 손잡이 (기본값은 운영 그대로): RELATION_JUDGE_THINKING=on 이면 adaptive 생각을 켜고,
# RELATION_JUDGE_EFFORT 로 effort 를 정한다. 관계 판정 평가 워크플로에서 모델·생각을 바꿔 잴 때 쓴다.
# 같은 날 두 표본에서 잰 값 (정밀 / 재현):
#   Sonnet 5.5(생각 high) 1.0/0.68, 1.0/0.75 · Haiku 생각 끔 0.80/0.48, 0.83/0.31 · Haiku 생각 켬 1.0/0.76, 1.0/0.69
#   Haiku 생각 켬은 호출당 약 $0.0017 (Sonnet 은 약 $0.04). 그래서 생각을 켠다.
THINKING = os.environ.get("RELATION_JUDGE_THINKING", "on")
EFFORT = os.environ.get("RELATION_JUDGE_EFFORT") or None

SAME_ACTOR_DAYS = 120     # 같은 인물 기사는 넉 달 안에서 찾는다 (사이트 규칙과 같다)
OTHER_ACTOR_DAYS = 60     # 다른 사람이 이 인물을 부른 기사는 두 달 안
MAX_CANDIDATES = 12       # 한 번에 묻는 후보 수 — 많으면 판정이 흐려진다
MIN_QUOTE = 4             # 인용이 이보다 짧으면 근거로 치지 않는다

KINDS = ("earlier", "later", "other_side")

# 판정 기준 표시 — issue_relations.model 에 붙는다. structure_audit.py 는 이 표시가 없는
# (예전 기준으로 판정한) 이은 쌍만 다시 묻는다.
PROMPT_TAG = "#same"

# 2026-12-13 새 표본(규칙과 겹치지 않는 25개, 234쌍)에서 잰 값:
#   high 만     → 정밀 10/10, 재현 10/25
#   high+medium → 정밀 18/19, 재현 18/25  (틀린 1건은 '반론'과 '다음 단계'를 헷갈린 것)
# medium 까지 받기로 한 건 이 표본을 보고 정한 것이라, 이 표본 숫자는 깨끗한 값이 아니다.
# 깨끗한 값은 두 번째 표본(tests/fixtures/relation_holdout2.json)에서 잰다.
ACCEPT_CONFIDENCE = ("high", "medium")

SYSTEM = """한국 정치 기사 기록 서비스의 편집자다. 기준 기사 하나와 후보 기사 여러 개를 받는다.
후보마다 기준 기사와 **같은 일의 앞뒤인지** 판정한다.

관계는 다섯 중 하나다.
- same: 후보가 기준 기사와 **같은 일을 다룬 다른 보도**다. 같은 결정·발언·사건을 매체나 표현만 바꿔 쓴 기사.
  예) "대통령, 순방 중 장관 임명 재가" 와 "청문보고서 채택 4시간 만에 장관 임명" — 둘 다 임명 재가 보도다.
  같은 보도는 앞뒤도 반론도 아니다. 한쪽이 반응 몇 줄을 덧붙였어도 중심이 같은 일이면 same 이다.
- earlier: 후보가 기준 기사가 생긴 **원인이거나 바로 앞 단계**다. 예) 발언 → (기준) 그 발언에 대한 징계.
  같은 절차의 다른 단계는 다른 일이다. 예) 청문보고서 채택 → (기준) 임명 재가 는 earlier.
- later: 후보가 기준 기사의 **결과이거나 다음 단계**다. 예) (기준) 고발 → 수사 결과 불송치.
- other_side: 같은 일을 두고 **다른 사람·다른 쪽이 낸 반응·반론**이다. 예) (기준) 여당 대표 발언 → 야당 대변인 반박.
  반응을 낸 사람이 기준 기사의 주인공과 같으면 other_side 가 아니다.
- none: 위 넷이 아니다. 같은 사람이 같은 시기에 한 **다른 일**은 none 이다.
  같은 당·같은 위원회·같은 법안 이름이 우연히 나오는 것만으로는 none 이다.

규칙
1. 근거를 두 기사에서 **글자 그대로** 인용한다. anchor_quote 는 기준 기사 본문에서,
   other_quote 는 후보 본문에서 연속된 구절을 그대로 옮긴다. 바꿔 쓰거나 줄이지 않는다.
   인용할 구절이 없으면 관계는 none 이다.
2. 확신이 없으면 none 이거나 confidence 를 low 로 둔다. 틀린 연결이 빈칸보다 나쁘다.
3. 날짜를 보고 방향을 정한다. earlier 는 후보가 기준보다 앞서고, later 는 뒤다.
4. why 는 한 문장으로, 두 기사를 잇는 사실만 쓴다. 평가·추측 표현은 쓰지 않는다.
5. 모든 후보에 대해 답한다."""

OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["links"],
    "properties": {
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "relation", "confidence", "anchor_quote", "other_quote", "why"],
                "properties": {
                    "id": {"type": "string"},
                    "relation": {"type": "string", "enum": ["same", "earlier", "later", "other_side", "none"]},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "anchor_quote": {"type": "string"},
                    "other_quote": {"type": "string"},
                    "why": {"type": "string"},
                },
            },
        }
    },
}

_client = None


def _anthropic():
    global _client
    if _client is None:
        import anthropic
        from config import ANTHROPIC_API_KEY
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


# ── 입력 ─────────────────────────────────────────────────────────────

def _day(item: dict) -> str:
    return (item.get("published_at") or "")[:10]


def _body(item: dict) -> str:
    """판정과 인용 검사가 같은 글을 본다 — 제목 + 요약."""
    title = (item.get("title") or "").strip()
    summary = (item.get("summary") or "").strip()
    return f"{title}\n{summary}" if summary else title


def _block(label: str, item: dict) -> str:
    who = item.get("actor_name") or "인물 미상"
    return f"[{label}] {_day(item)} · {who}\n{_body(item)}"


def build_prompt(anchor: dict, candidates: list[dict]) -> str:
    parts = [_block("기준", anchor), "", "후보:"]
    for i, c in enumerate(candidates):
        parts.append(_block(f"c{i}", c))
        parts.append("")
    parts.append("후보마다 id(c0, c1 …)로 답한다.")
    return "\n".join(parts)


# ── 검증 ─────────────────────────────────────────────────────────────

_WS = re.compile(r"\s+")
_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "「": '"', "」": '"'})


def _norm(s: str) -> str:
    return _WS.sub(" ", (s or "").translate(_QUOTES)).strip()


def quote_in(quote: str, text: str) -> bool:
    """인용이 원문에 그대로 있는가. 공백·따옴표 모양만 맞춰 본다. 앞뒤 말줄임표는 떼고 본다."""
    q = _norm(quote).strip(" .…\"'")
    return len(q) >= MIN_QUOTE and q in _norm(text)


def _days_between(anchor: dict, other: dict) -> int | None:
    try:
        a = datetime.fromisoformat(anchor["published_at"].replace("Z", "+00:00"))
        b = datetime.fromisoformat(other["published_at"].replace("Z", "+00:00"))
    except Exception:
        return None
    return round((b - a).total_seconds() / 86400)


def accept(anchor: dict, other: dict, judged: dict) -> tuple[str, str | None]:
    """판정 하나를 받아들일지. (kind, 버린 이유) — 버리면 kind 는 'none'."""
    rel = judged.get("relation")
    if rel == "same":
        # 같은 일 다른 보도 — 잇지 않는다. said='same' 으로 남아 사이트가 같은 소식으로 묶는다
        return "none", "같은 일 다른 보도"
    if rel not in KINDS:
        return "none", None
    if judged.get("confidence") not in ACCEPT_CONFIDENCE:
        return "none", f"확신 {judged.get('confidence')}"
    if not quote_in(judged.get("anchor_quote", ""), _body(anchor)):
        return "none", "기준 기사 인용이 원문에 없음"
    if not quote_in(judged.get("other_quote", ""), _body(other)):
        return "none", "후보 인용이 원문에 없음"
    gap = _days_between(anchor, other)
    if gap is not None:
        if rel == "earlier" and gap > 0:
            return "none", f"앞선 원인이라는데 {gap}일 뒤"
        if rel == "later" and gap < 0:
            return "none", f"다음 단계라는데 {-gap}일 앞"
    return rel, None


# ── 판정 ─────────────────────────────────────────────────────────────

def _request(model: str, anchor: dict, candidates: list[dict]):
    resp = _anthropic().messages.create(
        model=model,
        max_tokens=16000 if THINKING == "on" else 6000,
        system=cached_system(SYSTEM),
        messages=[{"role": "user", "content": build_prompt(anchor, candidates)}],
        output_config={**json_output(OUTPUT_SCHEMA), **({"effort": EFFORT} if EFFORT else {})},
        **({"thinking": {"type": "adaptive"}} if THINKING == "on" else no_thinking_kwargs(model)),
    )
    log_usage("관계 판정", resp, model)
    return resp


def judge(anchor: dict, candidates: list[dict], _request_fn=None) -> list[dict]:
    """후보마다 결과 하나씩. 모델이 답을 빼먹은 후보는 kind='none'(판정 없음)으로 남긴다.

    반환: [{"item": 후보, "kind": earlier|later|other_side|none, "raw": 모델 답, "dropped": 버린 이유}]
    """
    if not candidates:
        return []
    req = _request_fn or _request
    try:
        resp = req(MODEL, anchor, candidates)
        if is_refusal(resp):
            resp = req(QUALITY_FALLBACK_MODEL, anchor, candidates)
            if is_refusal(resp):
                return [{"item": c, "kind": "none", "raw": None, "dropped": "거절"} for c in candidates]
        raw = text_of(resp)
        start, end = raw.find("{"), raw.rfind("}")
        data = json.loads(raw[start:end + 1] if 0 <= start < end else raw)
    except Exception as e:
        print(f"  [relation] 판정 실패: {e}")
        return []      # 저장하지 않는다 — 다음 실행에서 다시 묻는다

    by_id = {str(j.get("id")): j for j in data.get("links") or [] if isinstance(j, dict)}
    out = []
    for i, c in enumerate(candidates):
        j = by_id.get(f"c{i}")
        if j is None:
            out.append({"item": c, "kind": "none", "raw": None, "dropped": "답 없음"})
            continue
        kind, why_dropped = accept(anchor, c, j)
        out.append({"item": c, "kind": kind, "raw": j, "dropped": why_dropped})
    return out


# ── 후보 ─────────────────────────────────────────────────────────────

COLS = "id, title, summary, camp, actor_name, published_at"


def _window(item: dict, days: int) -> tuple[str, str]:
    at = datetime.fromisoformat(item["published_at"].replace("Z", "+00:00"))
    return (at - timedelta(days=days)).isoformat(), (at + timedelta(days=days)).isoformat()


def _ilike_safe(word: str) -> str | None:
    w = re.sub(r"[%,()*\\]", "", word or "").strip()
    return w if len(w) >= 2 else None


def find_candidates(anchor: dict, client=None) -> list[dict]:
    """같은 인물 ±120일 + 이 인물 이름이 제목에 든 다른 사람 기사 ±60일. 날짜가 가까운 순으로 자른다."""
    if client is None:
        from db import get_client
        client = get_client()
    pool: dict[str, dict] = {}
    name = anchor.get("actor_name")
    if name:
        a0, a1 = _window(anchor, SAME_ACTOR_DAYS)
        rows = (client.table("issues").select(COLS).eq("actor_name", name).neq("id", anchor["id"])
                .gte("published_at", a0).lte("published_at", a1).limit(300).execute().data or [])
        for r in rows:
            pool[r["id"]] = r
        safe = _ilike_safe(name)
        if safe:
            o0, o1 = _window(anchor, OTHER_ACTOR_DAYS)
            rows = (client.table("issues").select(COLS).ilike("title", f"%{safe}%").neq("actor_name", name)
                    .gte("published_at", o0).lte("published_at", o1).limit(100).execute().data or [])
            for r in rows:
                pool[r["id"]] = r
    pool.pop(anchor["id"], None)
    # 제목이 똑같은 다른 매체 보도는 하나만 — 같은 말을 여러 번 묻지 않는다
    seen, out = set(), []
    for r in sorted(pool.values(), key=lambda r: abs(_days_between(anchor, r) or 0)):
        key = _norm(r.get("title", ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out[:MAX_CANDIDATES]


# ── 저장 ─────────────────────────────────────────────────────────────

def _judged_pairs(client, anchor_id: str, ids: list[str]) -> set[str]:
    """이미 판정한 상대 — 어느 쪽을 기준으로 판정했든."""
    if not ids:
        return set()
    a = (client.table("issue_relations").select("related_id").eq("issue_id", anchor_id)
         .in_("related_id", ids).execute().data or [])
    b = (client.table("issue_relations").select("issue_id").eq("related_id", anchor_id)
         .in_("issue_id", ids).execute().data or [])
    return {r["related_id"] for r in a} | {r["issue_id"] for r in b}


def row_of(anchor: dict, result: dict) -> dict:
    raw = result.get("raw") or {}
    keep = result["kind"] != "none"
    return {
        "issue_id": anchor["id"],
        "related_id": result["item"]["id"],
        "kind": result["kind"],
        "anchor_quote": raw.get("anchor_quote") if keep else None,
        "related_quote": raw.get("other_quote") if keep else None,
        "reason": raw.get("why") if keep else result.get("dropped"),
        # 모델이 실제로 한 말 — 'none' 이면 "같은 일 아님"이라고 본 것이다.
        # 사이트는 이 쌍을 겹치는 말 규칙이 이었더라도 지운다 (게이트에서 버린 것과 구분하려고 따로 둔다)
        "said": raw.get("relation"),
        "confidence": raw.get("confidence"),
        "model": MODEL + PROMPT_TAG,
    }


def table_ready(client) -> bool:
    try:
        client.table("issue_relations").select("issue_id").limit(1).execute()
        return True
    except Exception as e:
        print(f"[relation] issue_relations 테이블이 없다 — minnat supabase/032-issue-relations.sql 을 먼저 실행해야 한다 ({e})")
        return False


def run(days: int, max_anchors: int, apply: bool) -> dict:
    from db import get_client
    client = get_client()
    if apply and not table_ready(client):
        return {"skipped": "no_table"}
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    anchors = (client.table("issues").select(COLS).gte("published_at", since)
               .not_.is_("actor_name", "null").order("published_at", desc=True)
               .limit(max_anchors).execute().data or [])
    stats = {"anchors": 0, "asked": 0, "linked": {k: 0 for k in KINDS}, "none": 0}
    for anchor in anchors:
        cands = find_candidates(anchor, client)
        if apply:
            done = _judged_pairs(client, anchor["id"], [c["id"] for c in cands])
            cands = [c for c in cands if c["id"] not in done]
        if not cands:
            continue
        results = judge(anchor, cands)
        if not results:
            continue
        stats["anchors"] += 1
        stats["asked"] += len(cands)
        for r in results:
            if r["kind"] == "none":
                stats["none"] += 1
            else:
                stats["linked"][r["kind"]] += 1
                print(f"  {r['kind']:<10} {anchor['title'][:40]}  ↔  {r['item']['title'][:40]}")
        if apply:
            client.table("issue_relations").upsert([row_of(anchor, r) for r in results]).execute()
    return stats


# ── 평가 ─────────────────────────────────────────────────────────────

def dump_holdout(path: str, exclude_path: str, n: int, seed: int) -> None:
    """평가용 표본을 뽑는다 (읽기만). 규칙을 맞춘 표본의 인물은 기준 기사로 쓰지 않는다 —
    인물이 다르면 사안도 다르다. 라벨(labels)은 비워서 내보내고, 사람이 채운다."""
    from db import get_client
    client = get_client()
    exclude = json.load(open(exclude_path, encoding="utf-8"))
    bad_ids, bad_actors = set(exclude["ids"]), set(exclude["actors"])
    rows = (client.table("issues").select(COLS).not_.is_("actor_name", "null")
            .order("published_at", desc=True).limit(2000).execute().data or [])
    rows = [r for r in rows if r["id"] not in bad_ids and r["actor_name"] not in bad_actors]
    random.Random(seed).shuffle(rows)
    out, used_actors = [], set()
    for anchor in rows:
        if len(out) >= n:
            break
        if anchor["actor_name"] in used_actors:   # 한 사람에 몰리지 않게
            continue
        cands = [c for c in find_candidates(anchor, client) if c["id"] not in bad_ids]
        if len(cands) < 3:
            continue
        used_actors.add(anchor["actor_name"])
        out.append({"anchor": anchor, "candidates": cands, "labels": {}})
    json.dump({"about": f"seed={seed}, 규칙 표본의 인물·기사 제외, 기준 {len(out)}개", "sets": out},
              open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[relation] 표본 {len(out)}개, 후보 {sum(len(s['candidates']) for s in out)}쌍 → {path}")


def score(sets: list[dict], predicted: dict[tuple[str, str], str]) -> dict:
    """라벨과 예측을 대조한다. 라벨이 'unsure' 인 쌍은 채점에서 뺀다.

    정밀도: 이었다고 한 것 중 라벨도 같은 관계인 비율 (방향까지 맞아야 맞음)
    재현율: 라벨이 관계인 것 중 같은 관계로 이은 비율
    """
    tp = {k: 0 for k in KINDS}
    fp = {k: 0 for k in KINDS}
    pos = {k: 0 for k in KINDS}
    wrong = []
    for s in sets:
        a = s["anchor"]
        for c in s["candidates"]:
            gold = s["labels"].get(c["id"], "none")
            if gold == "unsure":
                continue
            got = predicted.get((a["id"], c["id"]), "none")
            if gold in KINDS:
                pos[gold] += 1
            if got in KINDS:
                if got == gold:
                    tp[got] += 1
                else:
                    fp[got] += 1
                    wrong.append({"anchor": a["title"], "other": c["title"], "got": got, "gold": gold})
    all_tp, all_fp, all_pos = sum(tp.values()), sum(fp.values()), sum(pos.values())
    return {
        "per_kind": {k: {"precision": f"{tp[k]}/{tp[k] + fp[k]}", "recall": f"{tp[k]}/{pos[k]}"} for k in KINDS},
        "precision": round(all_tp / (all_tp + all_fp), 3) if all_tp + all_fp else None,
        "recall": round(all_tp / all_pos, 3) if all_pos else None,
        "linked": all_tp + all_fp, "gold_links": all_pos,
        "wrong": wrong,
    }


def eval_holdout(path: str) -> dict:
    data = json.load(open(path, encoding="utf-8"))
    sets = [s for s in data["sets"] if s.get("labels")]
    predicted, dropped, said = {}, [], []
    for si, s in enumerate(sets):
        idx = {c["id"]: ci for ci, c in enumerate(s["candidates"])}
        for r in judge(s["anchor"], s["candidates"]):
            raw = r.get("raw") or {}
            if raw.get("relation") in KINDS:
                # 모델이 관계라고 말한 쌍 전부 (게이트 통과 여부와 무관) — 문턱을 바꿨을 때를 따로 계산하려고
                said.append([si, idx[r["item"]["id"]], raw["relation"], raw.get("confidence"), r.get("dropped")])
            predicted[(s["anchor"]["id"], r["item"]["id"])] = r["kind"]
            if r.get("dropped") and r.get("raw") and r["raw"].get("relation") in KINDS:
                dropped.append({"other": r["item"]["title"][:50], "said": r["raw"]["relation"], "why": r["dropped"]})
    result = score(sets, predicted)
    result["dropped_by_gate"] = dropped
    # 채점에서 뺀 쌍(unsure: 같은 날 중복 기사 등)에 무엇을 이었는지도 남긴다
    result["linked_on_unsure"] = [
        {"anchor": s["anchor"]["title"][:40], "other": c["title"][:40], "got": predicted[(s["anchor"]["id"], c["id"])]}
        for s in sets for c in s["candidates"]
        if s["labels"].get(c["id"]) == "unsure" and predicted.get((s["anchor"]["id"], c["id"]), "none") in KINDS
    ]
    result["said"] = said
    result["sets"] = len(sets)
    return result


# ── 사이트가 보여 주는 규칙 연결 확인 ─────────────────────────────────────
#
# 사이트는 판정이 없는 쌍도 '겹치는 말' 규칙으로 잇는다. 2026-12-14 사이트에 실제로 뜬 연결 25쪽 236개를
# 채점했더니 56%가 틀렸다 (같은 일 다른 보도 31%, 다른 일 12%, 자리 틀림 10%, 앞뒤 뒤바뀜 3%) — 틀린 것은
# 거의 다 판정을 거치지 않은 규칙 연결이었다. 그래서 크롤 뒤마다 새 기사 쪽에 뜨는 규칙 연결을 이 판정에
# 한 번씩 통과시킨다. 결과는 같은 issue_relations 에 쌓이고, 사이트는 판정이 있는 쌍은 판정을 따른다
# (none·same 이면 지우고, 관계가 다르면 판정 쪽 자리로 옮긴다).

def run_shown(path: str, apply: bool, max_pages: int = 2000, workers: int = 4, judge_fn=None) -> dict:
    """tools/flow_dump.mjs 출력(사이트가 보여 주는 연결)에서 판정 없는 규칙 연결을 판정한다."""
    from concurrent.futures import ThreadPoolExecutor
    pages = json.load(open(path, encoding="utf-8"))
    judge_fn = judge_fn or judge
    client = None
    if apply:
        from db import get_client
        client = get_client()
        if not table_ready(client):
            return {"skipped": "no_table"}
    slot = {"earlier": "earlier", "later": "later", "otherSide": "other_side"}
    jobs, seen = [], set()
    for page in pages[:max_pages]:
        anchor = page["issue"]
        rule = [l for l in page.get("links") or [] if l.get("src") == "rule"]
        shown_as = {l["item"]["id"]: slot.get(l["kind"]) for l in rule}
        # 같은 쌍을 두 쪽 페이지에서 두 번 묻지 않는다
        cands = []
        for l in rule:
            key = frozenset((anchor["id"], l["item"]["id"]))
            if key not in seen:
                seen.add(key)
                cands.append(l["item"])
        if client is not None and cands:
            done = _judged_pairs(client, anchor["id"], [c["id"] for c in cands])
            cands = [c for c in cands if c["id"] not in done]
        for i in range(0, len(cands), MAX_CANDIDATES):
            jobs.append((anchor, cands[i:i + MAX_CANDIDATES], shown_as))

    def one(job):
        anchor, chunk, shown_as = job
        try:
            results = judge_fn(anchor, chunk)
        except Exception as e:  # 한 기사 실패로 전체를 멈추지 않는다
            print(f"judge failed {anchor['id']}: {e}", file=sys.stderr)
            return job, []
        if results and client is not None:
            client.table("issue_relations").upsert([row_of(anchor, r) for r in results]).execute()
        return job, results or []

    stats = {"pages": len({j[0]["id"] for j in jobs}), "asked": 0, "linked": {k: 0 for k in KINDS},
             "same": 0, "none": 0, "gated": 0, "kept_slot": 0, "moved_slot": 0}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for (anchor, chunk, shown_as), results in ex.map(one, jobs):
            stats["asked"] += len(chunk) if results else 0
            for r in results:
                said = (r.get("raw") or {}).get("relation")
                if r["kind"] in KINDS:
                    stats["linked"][r["kind"]] += 1
                    if r["kind"] == shown_as.get(r["item"]["id"]):
                        stats["kept_slot"] += 1
                    else:
                        stats["moved_slot"] += 1
                elif said == "same":
                    stats["same"] += 1
                elif said in KINDS:
                    stats["gated"] += 1   # 관계라고는 했지만 문턱에서 떨어짐 — 사이트는 규칙 연결을 그대로 둔다
                else:
                    stats["none"] += 1
    return stats


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="사건 관계 판정 (Sonnet 5.5)")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--max-anchors", type=int, default=60)
    p.add_argument("--apply", action="store_true", help="issue_relations 에 저장")
    p.add_argument("--dump-holdout", metavar="OUT")
    p.add_argument("--exclude", default="tests/fixtures/relation_tuned_exclude.json")
    p.add_argument("--n", type=int, default=25)
    p.add_argument("--seed", type=int, default=20261213)
    p.add_argument("--eval", metavar="LABELED")
    p.add_argument("--shown", metavar="FLOW_JSON", help="tools/flow_dump.mjs 출력의 규칙 연결을 판정")
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args(argv)
    if a.shown:
        print("SHOWN_JUDGE " + json.dumps(run_shown(a.shown, a.apply, workers=a.workers), ensure_ascii=False))
        return 0
    if a.dump_holdout:
        dump_holdout(a.dump_holdout, a.exclude, a.n, a.seed)
        return 0
    if a.eval:
        r = eval_holdout(a.eval)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print(json.dumps(run(a.days, a.max_anchors, a.apply), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
