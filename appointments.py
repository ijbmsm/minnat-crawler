"""대통령 인사 기록(president_appointments)을 뉴스에서 채운다.

이 표는 사이트의 대통령 페이지 '인사 기록' 칸이다. 논란이 있었던 인사의 결말
(임명·임명 강행·자진사퇴·지명 철회·사퇴·경질)을 적는다. 2023-09 뒤로 사람이 손으로만
넣어 현 정부 행이 하나도 없었다(2026-12-14 확인).

규칙 — 틀린 기록을 남기느니 안 남긴다.
  1) 후보: 최근 48시간 수집 제목 중 인사 결말 표현(decisive.APPOINTMENT_RE)이 있는 것
  2) 추출: Haiku 가 제목에서 (누가, 무슨 자리, 결말)을 뽑는다 — 제목에 적힌 것만
  3) 교차: 서로 다른 매체 두 곳 이상의 제목이 같은 사람·결말을 말해야 한다
  4) 논란 기준: 그 사람이 사이트 사안(storylines) 제목·요지에 나와야 한다.
     사안이 될 만큼 보도된 인사만 '인사 기록'에 들어간다. 의례적인 인사는 안 넣는다.
  5) '임명 강행'은 제목이 청문보고서 없이·채택 무산을 말할 때만. 언론이 보고서가
     채택된 임명에도 '강행'이라 쓰는 경우가 있어(2026-12-14 한준호) 그 말만으로는 안 쓴다.
  6) 이미 있는 사람이면 결말·날짜만 갱신한다.

사용:
    python appointments.py           # 뽑은 것만 출력
    python appointments.py --apply
"""
import json
import re
import sys
from datetime import datetime, timedelta, timezone

from db import fetch_all, get_client
from decisive import APPOINTMENT_RE, is_decisive

KST = timezone(timedelta(hours=9))
RESULTS = ["임명", "임명 강행", "자진사퇴", "지명 철회", "사퇴", "경질"]
WINDOW = timedelta(hours=48)
MIN_OUTLETS = 2

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "appointee_name": {"type": "string"},
                    "position": {"type": "string"},
                    "result": {"type": "string", "enum": RESULTS},
                    "headline_ids": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["appointee_name", "position", "result", "headline_ids"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["items"],
    "additionalProperties": False,
}

SYSTEM = """한국 정부 인사 기록 담당이다. 기사 제목 목록에서 대통령 인사의 **확정된 결말**만 뽑는다.

- 대상: 국무총리·장관·장관급 위원장·처장·대통령실 실장·수석·비서관 등 대통령이 임명하는 자리.
  당직·지자체·기업 인사는 뽑지 않는다.
- 결말이 제목에 확정형으로 적힌 것만: 임명안 재가·임명했다 → "임명", 지명 철회 → "지명 철회",
  후보자가 스스로 물러남 → "자진사퇴", 재직 중 물러남·사의 수용 → "사퇴", 경질 → "경질".
- "임명 강행"은 제목이 청문보고서 없이·채택 무산·미채택 상태에서 임명했다고 말할 때만 쓴다.
  "강행"이라는 말만 있고 보고서가 채택됐다고 하면 "임명"이다.
- 전망·가능성·요구·여부는 뽑지 않는다.
- position 은 자리 이름을 정식으로 쓴다(행안부 장관 → 행정안전부장관, 문체부 → 문화체육관광부장관).
  후보 단계에서 물러났으면 "○○부장관 후보"처럼 쓴다.
- headline_ids 에는 그 결말을 말하는 제목 번호를 전부 넣는다.
- 제목에 없는 사람·자리를 만들지 않는다. 없으면 items 를 빈 배열로 둔다."""

ISSUE_SCHEMA = {
    "type": "object",
    "properties": {"issue": {"type": "string"}},
    "required": ["issue"],
    "additionalProperties": False,
}

ISSUE_SYSTEM = """인사 기록의 '쟁점' 칸을 쓴다. 주어진 사안 요지에 나온 논란만, 40자 안의 명사구로 쓴다.
보도된 그대로 '~ 의혹', '~ 논란' 으로 쓰고 평가어(부적격·거짓말쟁이·막장 등)를 쓰지 않는다.
요지에 없는 내용을 더하지 않는다. 예: "학력·경력 과장 의혹", "보좌진 갑질 의혹"."""


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def candidates(rows: list[dict]) -> list[dict]:
    """인사 결말 제목만. 같은 제목·URL 은 한 번만."""
    out, seen = [], set()
    for r in rows:
        t = r.get("title") or ""
        key = (norm(t), r.get("source_url"))
        if key in seen or not APPOINTMENT_RE.search(t) or not is_decisive(t):
            continue
        seen.add(key)
        out.append(r)
    return out


def verify(items: list[dict], heads: list[dict], story_text: str) -> list[dict]:
    """LLM 이 뽑은 것을 규칙으로 다시 본다. 통과한 것만 돌려준다."""
    ok = []
    for it in items:
        name = (it.get("appointee_name") or "").strip()
        if not re.fullmatch(r"[가-힣]{2,4}", name):
            continue
        support = [heads[i] for i in it.get("headline_ids") or [] if 0 <= i < len(heads)]
        # 제목에 이름이 실제로 있어야 한다
        support = [h for h in support if name in (h.get("title") or "")]
        outlets = {h.get("source_name") for h in support if h.get("source_name")}
        if len(outlets) < MIN_OUTLETS:
            continue
        if name not in story_text:
            continue  # 사안이 된 적 없는 인사 — 논란 기록 대상이 아니다
        result = it.get("result")
        if result == "임명 강행" and not any(
                re.search(r"보고서\s*(?:없이|미채택|채택\s*(?:무산|불발|안))", h.get("title") or "")
                for h in support):
            result = "임명"
        dates = sorted(h["published_at"] for h in support if h.get("published_at"))
        day = None
        if dates:
            t = datetime.fromisoformat(str(dates[0]).replace("Z", "+00:00"))
            day = t.astimezone(KST).date().isoformat()
        ok.append({
            "appointee_name": name,
            "position_appointed": (it.get("position") or "").strip()[:40],
            "result": result,
            "date": day,
            "source_url": support[0].get("source_url"),
            "outlets": sorted(outlets),
        })
    return ok


def _client_llm():
    import anthropic
    from config import ANTHROPIC_API_KEY
    return anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


def extract(heads: list[dict]) -> list[dict]:
    from model_caps import FAST_MODEL, json_output, no_thinking_kwargs, text_of
    lines = "\n".join(f"{i}) [{h.get('source_name') or '?'}] {h.get('title')}" for i, h in enumerate(heads))
    msg = _client_llm().messages.create(
        model=FAST_MODEL, max_tokens=2000, system=SYSTEM,
        **no_thinking_kwargs(FAST_MODEL),
        messages=[{"role": "user", "content": f"제목 목록:\n{lines}"}],
        output_config=json_output(SCHEMA),
    )
    try:
        return json.loads(text_of(msg)).get("items") or []
    except (ValueError, AttributeError):
        return []


def issue_phrase(blurbs: list[str]) -> str:
    from model_caps import FAST_MODEL, json_output, no_thinking_kwargs, text_of
    msg = _client_llm().messages.create(
        model=FAST_MODEL, max_tokens=300, system=ISSUE_SYSTEM,
        **no_thinking_kwargs(FAST_MODEL),
        messages=[{"role": "user", "content": "사안 요지:\n" + "\n".join(f"- {b}" for b in blurbs)}],
        output_config=json_output(ISSUE_SCHEMA),
    )
    try:
        return (json.loads(text_of(msg)).get("issue") or "").strip()[:60]
    except (ValueError, AttributeError):
        return ""


def current_president_id(client) -> str | None:
    rows = (client.table("president_profiles").select("id, term_start, term_end")
            .is_("term_end", "null").order("term_start", desc=True).limit(1).execute().data)
    return rows[0]["id"] if rows else None


SAME_EVENT_DAYS = 3     # 이 안의 다른 결과는 같은 일을 고쳐 적은 것(임명 ↔ 임명 강행)
REPEAT_DAYS = 30        # 이 안의 같은 결과는 이미 적은 것


def decide(existing: list[dict], f: dict) -> tuple[str, str | None]:
    """한 사람이 임명됐다가 나중에 물러나면 줄을 하나 더 쓴다. 덮어쓰면 기록이 사라진다."""
    from datetime import date as _d
    new = _d.fromisoformat(f["date"])
    for e in existing:
        if not e.get("date"):
            continue
        gap = abs((new - _d.fromisoformat(str(e["date"])[:10])).days)
        if e.get("result") == f["result"] and gap <= REPEAT_DAYS:
            return "skip", None
    for e in existing:
        if e.get("date") and abs((new - _d.fromisoformat(str(e["date"])[:10])).days) <= SAME_EVENT_DAYS:
            return "update", e["id"]
    return "insert", None


def record_recent(apply: bool, now: datetime | None = None, only_if_new: timedelta | None = timedelta(minutes=40)) -> int:
    """최근 인사 결말을 기록한다. 기록·갱신한 수를 돌려준다.

    only_if_new: 이 시간 안에 새로 모인 인사 제목이 없으면 LLM 을 부르지 않는다
    (빠른 수집이 30분마다 부르므로 같은 제목으로 매번 묻지 않게).
    """
    client = get_client()
    now = now or datetime.now(timezone.utc)
    since = (now - WINDOW).isoformat()
    rows = fetch_all(lambda a, b: client.table("raw_articles")
                     .select("title, source_name, source_url, published_at, collected_at")
                     .gte("collected_at", since).order("collected_at").range(a, b).execute().data)
    heads = candidates(rows)
    if not heads:
        return 0
    if only_if_new is not None:
        cutoff = now - only_if_new
        fresh = [h for h in heads if h.get("collected_at")
                 and datetime.fromisoformat(str(h["collected_at"]).replace("Z", "+00:00")) >= cutoff]
        if not fresh:
            return 0
    heads = heads[-60:]

    stories = fetch_all(lambda a, b: client.table("storylines").select("title, blurb")
                        .eq("hidden", False).order("id").range(a, b).execute().data)
    story_text = "\n".join(f"{s.get('title') or ''} {s.get('blurb') or ''}" for s in stories)

    found = verify(extract(heads), heads, story_text)
    pres = current_president_id(client)
    if not pres:
        print("  [appointments] 현직 대통령 행이 없다 — 기록 안 함")
        return 0

    changed = 0
    for f in found:
        existing = (client.table("president_appointments").select("id, result, date, issue")
                    .eq("president_id", pres).eq("appointee_name", f["appointee_name"])
                    .execute().data) or []
        action, target = decide(existing, f)
        if action == "skip":
            continue
        print(f"  [appointments] {f['appointee_name']} {f['position_appointed']} → {f['result']} "
              f"({f['date']}, {', '.join(f['outlets'][:4])}) [{action}]")
        changed += 1
        if not apply:
            continue
        row = {"result": f["result"], "date": f["date"], "source_url": f["source_url"],
               "position_appointed": f["position_appointed"]}
        if action == "update":
            client.table("president_appointments").update(row).eq("id", target).execute()
        else:
            blurbs = [s["blurb"] for s in stories
                      if f["appointee_name"] in f"{s.get('title')} {s.get('blurb')}" and s.get("blurb")][:3]
            row.update({"president_id": pres, "appointee_name": f["appointee_name"],
                        "issue": issue_phrase(blurbs) if blurbs else ""})
            client.table("president_appointments").insert(row).execute()
    return changed


if __name__ == "__main__":
    n = record_recent(apply="--apply" in sys.argv, only_if_new=None)
    print(f"인사 기록 {'갱신' if '--apply' in sys.argv else '후보'} {n}건")
