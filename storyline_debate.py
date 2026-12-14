"""쟁점 토론 — 의견이 실제로 갈리는 사안에 질문 하나와 양쪽의 가장 강한 논거를 붙인다.

## 원칙

- 싸움을 붙이는 글이 아니다. 독자가 양쪽 논리를 같은 무게로 읽고 스스로 판단하게 한다.
  질문·라벨·논거에 비꼼·평가어·감정을 돋우는 말을 쓰지 않는다. 사실을 먼저 둔다.
- 양쪽은 같은 수의 논거를 가진다. 논거마다 근거 기사(이 사안에 묶인 기사)를 단다.
- 질문은 "정책·결정·행동이 옳은가/필요한가" 를 묻는다. 정당·정치인·선거·지지를 묻지 않는다
  (공직선거법 제108조: 선거 관련 여론조사·모의투표는 공표 시기·방식 제한이 있다. 사이트 투표는
  표본을 뽑은 조사가 아니므로 선거와 엮이는 질문을 아예 만들지 않는다).
- 실제로 갈리지 않는 사안(한쪽 주장뿐, 사실 확인만 남은 사건)은 토론을 만들지 않는다.

## 저장

story_debates (minnat supabase/036). 투표가 하나라도 붙은 토론은 질문·양쪽을 바꾸지 않는다
(사람들이 눌러 놓은 선택지의 뜻이 바뀌면 안 된다).

CLI:
  python storyline_debate.py --slug x            # 미리 보기
  python storyline_debate.py --missing --apply [--limit N]
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone

from expression_filter import filter_expression

MIN_ARTICLES = 8
MAX_ARGS = 3

# 질문·라벨에 들어가면 안 되는 말 — 선거·지지 여론조사로 읽힐 수 있다
ELECTION_WORDS = [
    "선거", "후보", "지지율", "지지도", "당선", "낙선", "공천", "출마", "대선", "총선", "지방선거",
    "재보궐", "보궐", "투표하", "정당 지지", "정권 심판", "정권 교체", "정권 재창출",
]
PARTY_WORDS = [
    "더불어민주당", "민주당", "국민의힘", "국힘", "조국혁신당", "개혁신당", "진보당", "정의당",
    "여당", "야당", "여권", "야권", "보수 진영", "진보 진영", "보수층", "진보층", "좌파", "우파",
    "친윤", "친명", "친한",
]
# 감정을 돋우거나 한쪽으로 기울이는 말
LOADED_WORDS = [
    "과연", "도대체", "어떻게 감히", "말이 되나", "용납", "망언", "막말", "궤변", "꼼수", "독재", "폭거",
    "내로남불", "적반하장", "충격", "참사", "역대급", "개돼지", "선동", "매국", "빨갱이", "토착왜구",
]

SYSTEM = """너는 한국 신문의 토론면 편집자다. 한 사안의 날짜별 흐름과 기사 목록을 받아,
이 사안에 대해 사람들이 실제로 의견이 갈리는 질문 하나와 양쪽의 가장 강한 논거를 정리한다.

## 먼저 판단
- debatable: 기사 속에서 서로 다른 입장이 실제로 맞서고, 독자가 근거를 보고 판단할 수 있는 정책·결정·행동의
  옳고 그름이 걸려 있으면 true. 사실 확인만 남은 사건(누가 했나, 유죄인가), 한쪽 주장뿐인 사안,
  사람에 대한 호불호만 남는 사안은 false.

## 질문
- 하나만. "~해야 하나?", "~는 필요한가?", "~는 적절했나?" 처럼 정책·결정·행동을 묻는다.
- 정당·정치인 이름, 진영(여당·야당·보수·진보), 선거·후보·지지·투표 같은 말을 넣지 않는다.
- 처음 보는 사람도 알 수 있게 구체적으로. 40자 안팎. 물음표로 끝낸다.
- background: 질문을 이해하는 데 필요한 사실 한두 문장. 평가 없이.

## 양쪽
- side_a 는 "그렇다" 쪽, side_b 는 "아니다" 쪽. label 은 입장을 짧게(예: "확대해야 한다", "신중해야 한다"). 정당·진영 이름 금지.
- position: 그 쪽 입장 한 문장.
- arguments: 각 쪽 1~3개, 양쪽 개수가 같아야 한다. 각 논거는 그쪽 사람들이 실제로 내세운 가장 강한 근거를
  한 문장으로 쓰고, sources 에 그 근거가 나온 기사 id 를 단다. 기사에 없는 논거는 쓰지 않는다.
- 상대를 깎아내리는 말이 아니라 자기 근거를 쓴다. 두 쪽을 같은 공들임으로 쓴다.

## 표현
- 평가어·비꼼·감정을 돋우는 말(충격, 막말, 꼼수, 내로남불 등) 금지. 혐의는 혐의로 쓴다.
"""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["debatable", "reason", "question", "background", "side_a", "side_b"],
    "properties": {
        "debatable": {"type": "boolean"},
        "reason": {"type": "string"},
        "question": {"type": "string"},
        "background": {"type": "string"},
        **{k: {
            "type": "object",
            "additionalProperties": False,
            "required": ["label", "position", "arguments"],
            "properties": {
                "label": {"type": "string"},
                "position": {"type": "string"},
                "arguments": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["text", "sources"],
                        "properties": {
                            "text": {"type": "string"},
                            "sources": {"type": "array", "items": {"type": "string"}},
                        },
                    },
                },
            },
        } for k in ("side_a", "side_b")},
    },
}


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def forbidden_in(text: str, names: list[str]) -> list[str]:
    """질문·라벨에 들어가면 안 되는 말."""
    t = _squash(text)
    hits = [w for w in ELECTION_WORDS + PARTY_WORDS + LOADED_WORDS if _squash(w) in t]
    hits += [n for n in names if len(_squash(n)) >= 2 and _squash(n) in t]
    return hits


def politician_names(flow: dict | None, rows: list[dict]) -> list[str]:
    """이 사안에 나온 정치인 이름 — 질문에 넣지 않는다 (사람 호불호 투표가 되지 않게)."""
    from storyline_flow import PARTIES
    political = set(PARTIES[:5]) | {"대통령실"}
    names = set()
    for b in (flow or {}).get("beats") or []:
        if b.get("party") in political and b.get("who"):
            names.add(b["who"].strip())
    for r in rows:
        if (r.get("actor_party") or "").strip() and r.get("actor_name"):
            names.add(r["actor_name"].strip())
    # "이재명 대통령" → "이재명" 도
    out = set()
    for n in names:
        out.add(n)
        first = n.split()[0]
        if len(first) >= 2:
            out.add(first)
    return sorted(out)


def validate(raw: dict, rows: list[dict], flow: dict | None) -> tuple[dict | None, list[str]]:
    """모델 출력 → 저장할 토론. 쓸 수 없으면 (None, 문제들)."""
    problems: list[str] = []
    if not isinstance(raw, dict) or not raw.get("debatable"):
        return None, [f"토론 아님: {(raw or {}).get('reason', '')[:80]}"]
    by_sid = {r["_sid"]: r for r in rows}
    off = set((flow or {}).get("off_topic") or [])
    names = politician_names(flow, rows)

    q = (raw.get("question") or "").strip()
    if not (8 <= len(q) <= 80) or not q.endswith("?"):
        problems.append(f"질문 길이·형식: {q}")
    for w in forbidden_in(q, names):
        problems.append(f"질문에 쓰면 안 되는 말 '{w}'")

    sides = {}
    for key in ("side_a", "side_b"):
        side = raw.get(key) or {}
        label = (side.get("label") or "").strip()
        if not (2 <= len(label) <= 20):
            problems.append(f"{key} 라벨 길이: {label}")
        for w in forbidden_in(label, names):
            problems.append(f"{key} 라벨에 '{w}'")
        args = []
        for a in (side.get("arguments") or [])[:MAX_ARGS]:
            text = (a.get("text") or "").strip()
            sids = [s for s in (a.get("sources") or []) if s in by_sid]
            ids = [str(by_sid[s]["id"]) for s in sids if str(by_sid[s]["id"]) not in off]
            if not text or not ids:
                problems.append(f"{key} 근거 없는 논거: {text[:40]}")
                continue
            hits = [w for w in LOADED_WORDS if _squash(w) in _squash(text)]
            if hits:
                problems.append(f"{key} 논거에 '{hits[0]}'")
                continue
            clean, _ = filter_expression(text)
            args.append({"text": clean, "issue_ids": list(dict.fromkeys(ids))})
        sides[key] = {"label": label, "position": filter_expression((side.get("position") or "").strip())[0],
                      "arguments": args}
    a, b = sides["side_a"]["arguments"], sides["side_b"]["arguments"]
    if not a or not b:
        problems.append("한쪽 논거가 없다")
    elif len(a) != len(b):
        # 같은 무게로 — 많은 쪽을 줄인다
        n = min(len(a), len(b))
        sides["side_a"]["arguments"], sides["side_b"]["arguments"] = a[:n], b[:n]
    if sides["side_a"]["label"] == sides["side_b"]["label"]:
        problems.append("두 라벨이 같다")

    blocking = [p for p in problems if "근거 없는 논거" not in p and "논거에 '" not in p]
    if blocking:
        return None, problems
    return {
        "question": q,
        "background": filter_expression((raw.get("background") or "").strip())[0],
        "side_a": sides["side_a"],
        "side_b": sides["side_b"],
    }, problems


def build_prompt(title: str, flow: dict | None, rows: list[dict], feedback: list[str] | None = None) -> str:
    from storyline_flow import _article_line
    parts = [f"사안: {title}"]
    s = (flow or {}).get("summary") or {}
    if s.get("what"):
        parts += ["", "## 요약", f"무슨 일: {s['what']}"]
        for side in s.get("sides") or []:
            parts.append(f"- {side.get('who')}: {side.get('says')}")
        if s.get("now"):
            parts.append(f"지금: {s['now']}")
    parts += ["", f"## 기사 {len(rows)}건 (날짜는 보도일)"] + [_article_line(r) for r in rows]
    if feedback:
        parts += ["", "## 지난 원고에서 고칠 점", *[f"- {f}" for f in feedback[:10]]]
    return "\n".join(parts)


def write_debate(title: str, flow: dict | None, articles: list[dict]) -> tuple[dict | None, list[str]]:
    from storyline_flow import _call, prepare
    rows = prepare(articles)
    if len(rows) < MIN_ARTICLES:
        return None, ["기사 부족"]
    feedback = None
    problems: list[str] = []
    for _ in (1, 2):
        raw = _call(build_prompt(title, flow, rows, feedback), SYSTEM, SCHEMA)
        if raw is None:
            return None, ["모델 호출 실패"]
        if not raw.get("debatable"):
            return None, [f"토론 아님: {raw.get('reason', '')[:100]}"]
        debate, problems = validate(raw, rows, flow)
        if debate:
            from model_caps import QUALITY_MODEL
            debate["model"] = QUALITY_MODEL
            return debate, problems
        feedback = problems
    return None, problems


# ── DB ───────────────────────────────────────────────────────────────────────

def candidates(client, limit: int) -> list[dict]:
    """흐름이 있고 양쪽 시각이 둘 이상인 보이는 사안 중 토론이 아직 없는 것 — 기사 많은 순."""
    rows = client.table("storylines").select("id, slug, title, flow").eq("hidden", False) \
        .not_.is_("flow", "null").limit(1000).execute().data or []
    have = {r["storyline_id"] for r in client.table("story_debates").select("storyline_id").limit(5000).execute().data or []}
    out = []
    for r in rows:
        sides = ((r.get("flow") or {}).get("summary") or {}).get("sides") or []
        if r["id"] in have or len(sides) < 2:
            continue
        n = len({i for b in (r["flow"].get("beats") or []) for i in b.get("issue_ids") or []})
        out.append({**r, "_n": n})
    out.sort(key=lambda r: -r["_n"])
    return [r for r in out if r["_n"] >= MIN_ARTICLES][:limit]


def has_votes(client, storyline_id: str) -> bool:
    """표가 붙은 토론은 질문·양쪽을 바꾸지 않는다 — 눌러 둔 선택지의 뜻이 바뀌면 안 된다."""
    rows = client.table("story_debates").select("id").eq("storyline_id", storyline_id).limit(1).execute().data or []
    if not rows:
        return False
    votes = client.table("debate_votes").select("debate_id").eq("debate_id", rows[0]["id"]).limit(1).execute().data or []
    return bool(votes)


def save(client, storyline_id: str, debate: dict) -> bool:
    if has_votes(client, storyline_id):
        print("  → 이미 표가 있어 바꾸지 않음")
        return False
    row = {
        "storyline_id": storyline_id,
        "question": debate["question"],
        "background": debate["background"],
        "side_a": debate["side_a"],
        "side_b": debate["side_b"],
        "model": debate.get("model"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "hidden": False,
    }
    client.table("story_debates").upsert(row, on_conflict="storyline_id").execute()
    return True


def mark_not_debatable(client, storyline_id: str, reason: str) -> None:
    """다시 묻지 않게 숨긴 행으로 남긴다."""
    if has_votes(client, storyline_id):
        return
    client.table("story_debates").upsert({
        "storyline_id": storyline_id, "question": "", "background": reason[:300],
        "side_a": {}, "side_b": {}, "hidden": True, "hidden_reason": "not_debatable",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="storyline_id").execute()


def main() -> int:
    from db import get_client
    from storyline_flow import story_articles
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", default="")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=15)
    args = ap.parse_args()
    client = get_client()
    if args.slug:
        targets = client.table("storylines").select("id, slug, title, flow") \
            .in_("slug", [s.strip() for s in args.slug.split(",") if s.strip()]).execute().data or []
    else:
        targets = candidates(client, args.limit)
    print(f"대상 {len(targets)}개")
    made = 0
    for s in targets:
        debate, problems = write_debate(s["title"], s.get("flow"), story_articles(client, s["id"]))
        print(f"\n■ {s['title']} ({s['slug']})")
        if not debate:
            print(f"  → 만들지 않음: {problems[:3]}")
            if args.apply and problems and problems[0].startswith("토론 아님"):
                mark_not_debatable(client, s["id"], problems[0])
            continue
        made += 1
        print(f"  Q. {debate['question']}\n  배경: {debate['background']}")
        for k in ("side_a", "side_b"):
            side = debate[k]
            print(f"  [{side['label']}] {side['position']}")
            for a in side["arguments"]:
                print(f"    - {a['text']} ({len(a['issue_ids'])}건)")
        if problems:
            print(f"  (버린 것: {problems[:3]})")
        if args.apply:
            save(client, s["id"], debate)
    print(f"\n토론 {made}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
