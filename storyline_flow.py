"""사안 흐름 — "언제 누가 뭘 했고, 누가 어떻게 받았나" 를 날짜순으로 쓴다.

## 왜 따로 두나

사안 원고(storyline_author)는 장(章) 단위로 쓴다. 그런데 현안 정치 사안은 장이 거의
쪼개지지 않는다 — 2026-12-14 실측으로 보이는 큰 사안 대부분이 1장이었다
(CPTPP 330건, DMZ 지뢰 76건). 장이 하나면 "처음/그 뒤/지금" 세 문단이 76건을
뭉개서 말하게 되고, 원고는 날짜를 쓰지 못하게 막혀 있어(보도일≠발생일 사고 때문)
독자는 언제 무슨 일이 있었는지 알 수 없었다. 사용자가 DMZ 사안을 두고
"언제 뭐가 있었고 이런 반응이었구나, 그 다음엔 이랬구나 가 이해돼야 하는데
하나도 이해가 안 된다" 고 했다.

이 모듈은 장과 상관없이 기사 하나하나를 **보도일과 함께** 넘기고, 모델이
날짜별 흐름(beats)과 세 줄 요약(무슨 일 / 누가 어떻게 맞서나 / 지금)을 쓰게 한다.
사안과 상관없는 기사(같은 사람 이름으로 딸려 온 것)는 따로 표시하게 한다.

## 날짜를 어떻게 믿나

모델이 쓴 날짜를 그대로 믿지 않는다. 흐름의 각 줄은 근거 기사를 반드시 달고,
그 줄의 날짜는 다음 중 하나여야 한다:
  - 근거 기사의 보도일(KST) 또는 그 전날 (전날 저녁 일을 아침에 보도하는 일이 흔하다)
  - 근거 기사 제목·요약이 직접 말한 날 ("지난 21일", "9월 21일") — 보도일 이전 31일 안
그 밖의 날짜면 그 줄을 버린다. 본문 문장에 날짜가 들어가도 같은 기준으로 본다.
"누가" 도 근거 기사에 그 이름이 나와야 한다.

## 저장

storylines.flow (jsonb, minnat supabase/033). 사이트는 flow 가 있으면 새 흐름 화면을,
없으면 기사 날짜로 만든 기계적 흐름을 보여 준다.

CLI:
  python storyline_flow.py --slug dmz-138a224d            # 미리 보기 (DB 안 씀)
  python storyline_flow.py --slug a,b,c --apply            # 그 사안들만 flow 저장
  python storyline_flow.py --missing --apply [--limit N]   # flow 가 빈 사안 채우기
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import json
import re
from datetime import date, datetime, timedelta, timezone

from expression_filter import filter_expression

KST = timezone(timedelta(hours=9))
VERSION = 1

# 큰 사안은 기사를 다 넘기면 같은 날 같은 사람 말이 수십 건 겹친다.
# 이 수를 넘으면 (날짜, 행위자) 마다 몇 건만 남긴다.
MAX_INPUT_ARTICLES = 140
PER_DAY_ACTOR = 3
MAX_BEATS = 40
# 한도는 상한일 뿐 쓴 만큼만 낸다. 2026-12-16: 16000 에서 사흘에 17번 끊겨 32000 으로
# 다시 불렀다 — 끊긴 호출 값만 버렸다. 처음부터 32000 으로 부르고, 끊기면 같은 한도로
# 다시 부르지 않는다(또 끊긴다). 형식 오류·네트워크 실패만 한 번 더 부른다.
_MAX_TOKENS = 32000
_MAX_TOKENS_RETRY = 32000

KINDS = ["사건", "발언", "절차", "반응"]
PARTIES = [
    "더불어민주당", "국민의힘", "조국혁신당", "개혁신당", "진보당",
    "대통령실", "정부", "국회", "검찰·경찰", "법원", "시민사회", "해외", "기타",
]
# actor_party 표기 → 위 이름
_PARTY_ALIASES = {
    "민주당": "더불어민주당", "더불어민주당": "더불어민주당",
    "국민의힘": "국민의힘", "국힘": "국민의힘",
    "조국혁신당": "조국혁신당", "개혁신당": "개혁신당", "진보당": "진보당",
}

SYSTEM = """너는 한국 정치 뉴스 편집자다. 한 사안에 묶인 기사 목록을 받아,
처음 보는 독자가 "아, 이런 일이 있었고 이렇게 흘러왔구나" 하고 바로 이해하도록
날짜순 흐름과 세 줄 요약을 쓴다.

## 흐름(beats) 쓰는 법
- 한 줄 = 한 날 한 사람(또는 기관)이 한 일 하나. 문장 하나, 40자 안팎.
- 주어를 문장 안에 다시 쓰지 않는다. who 칸에 이미 있다. 예) who="국방부", text="폭발 원인을 북한군 지뢰로 특정했다"
- 같은 날 여러 언론이 같은 말을 보도했으면 한 줄로 합치고 기사 id 를 모두 단다.
- 앞선 줄에 대한 반응이면 reacts_to 에 그 줄의 번호(0부터)를 쓴다. 아니면 -1.
- kind: 사건(일이 벌어짐) · 발언(주장·비판) · 절차(고발·수사·표결·회의·판결 같은 제도 절차) · 반응(앞선 일에 대한 맞대응)
- date 는 그 일이 **일어난 날**이다. 기사 목록의 날짜는 **보도일**이다. 보도일 전날 일일 수 있다.
  제목·요약에 "지난 21일" 처럼 날이 나오면 그날을 쓴다. 모르면 보도일을 쓴다. 지어내지 않는다.
- 중요하지 않은 되풀이(같은 비판의 반복)는 빼도 된다. 대신 흐름이 바뀐 순간은 빠뜨리지 않는다.
- 최대 40줄. 시간 순서대로.
- party 는 그 사람·기관의 소속을 목록에서 고른다. 모르면 "기타".

## 세 줄 요약(summary)
- what: 무슨 일인지 한두 문장. 처음 보는 사람 기준. 날짜가 확실하면 what_date 에 YYYY-MM-DD, 아니면 "". 화면이 what 앞에 그 날짜를 붙여 주므로 what 을 날짜로 시작하지 않는다.
- sides: 누가 어떻게 맞서는지 2~3개. who 는 진영·기관 이름(예: 국민의힘, 정부, 시민단체), says 는 그쪽 주장 한 문장.
  한쪽 말만 있으면 한 개만.
- now: 가장 최근 기사 기준으로 어디까지 왔는지 한두 문장. 결과가 기사에 없으면 "아직 나오지 않았다" 고 쓴다. "기사에 없다", "확인되지 않는다" 처럼 자료를 가리키는 말은 쓰지 않는다.

## 이 사안과 상관없는 기사(off_topic)
같은 정치인이 등장할 뿐 이 사안과 다른 일을 다루는 기사 id 를 적는다.
(예: 지뢰 사고 사안에 섞인 '수시 먹통·코인 과세 공세' 기사)

## 표현
- 기사에 있는 사실만 쓴다. 평가어(충격, 막말, 망언, 궤변, 꼼수 등)와 단정(…했다고 확인됐다) 금지.
- 혐의는 혐의로 쓴다. 주장은 누구의 주장인지 밝힌다.
- '이 대통령'·'李대통령' 은 현직 대통령이다. 다른 이씨 정치인으로 풀지 않는다.
- 사람이 쓴 신문 문장처럼. "~하는 상황이다", "~로 보인다", "~에 대한" 남발 금지.
"""

def build_schema(parties: list[str]) -> dict:
    """흐름 출력 스키마. 소속 목록(parties)만 쓰임새마다 다르다 — 정치 사안은 정당, 큰 이슈는 기업·정부·전문가."""
    return {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "beats", "off_topic"],
    "properties": {
        "summary": {
            "type": "object",
            "additionalProperties": False,
            "required": ["what", "what_date", "sides", "now"],
            "properties": {
                "what": {"type": "string"},
                "what_date": {"type": "string"},
                "sides": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["who", "party", "says"],
                        "properties": {
                            "who": {"type": "string"},
                            "party": {"type": "string", "enum": parties},
                            "says": {"type": "string"},
                        },
                    },
                },
                "now": {"type": "string"},
            },
        },
        "beats": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["date", "kind", "who", "party", "text", "reacts_to", "sources"],
                "properties": {
                    "date": {"type": "string"},
                    "kind": {"type": "string", "enum": KINDS},
                    "who": {"type": "string"},
                    "party": {"type": "string", "enum": parties},
                    "text": {"type": "string"},
                    "reacts_to": {"type": "integer"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "off_topic": {"type": "array", "items": {"type": "string"}},
    },
    }


OUTPUT_SCHEMA = build_schema(PARTIES)


# ── 입력 정리 ────────────────────────────────────────────────────────────────

def kst_date(value) -> date | None:
    """published_at(문자열·datetime) → KST 날짜."""
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST).date()


def norm_party(value: str | None) -> str:
    if not value:
        return ""
    return _PARTY_ALIASES.get(value.strip(), "")


def prepare(articles: list[dict]) -> list[dict]:
    """기사를 날짜순으로 정리하고 짧은 id(a1, a2, …)를 붙인다. 너무 많으면 줄인다."""
    rows = []
    for a in articles:
        d = kst_date(a.get("published_at"))
        if not d or not a.get("id"):
            continue
        rows.append({**a, "_date": d})
    rows.sort(key=lambda r: (r["_date"], str(r.get("published_at") or ""), str(r["id"])))

    if len(rows) > MAX_INPUT_ARTICLES:
        # (날짜, 행위자) 마다 앞쪽 몇 건만. 행위자가 없는 기사는 하나하나 다른 묶음으로 본다
        seen: dict[tuple, int] = {}
        kept = []
        for r in rows:
            key = (r["_date"], (r.get("actor_name") or "").strip() or r["id"])
            if seen.get(key, 0) < PER_DAY_ACTOR:
                kept.append(r)
                seen[key] = seen.get(key, 0) + 1
        rows = kept
        if len(rows) > MAX_INPUT_ARTICLES:
            # 그래도 많으면 날짜 전체에 고르게 솎는다 — 앞이나 뒤만 남기면 흐름이 잘린다
            step = len(rows) / MAX_INPUT_ARTICLES
            rows = [rows[int(i * step)] for i in range(MAX_INPUT_ARTICLES)]

    for i, r in enumerate(rows, 1):
        r["_sid"] = f"a{i}"
    return rows


def _article_line(r: dict) -> str:
    who = (r.get("actor_name") or "").strip()
    party = (r.get("actor_party") or "").strip()
    actor = f" · 인물: {who}({party})" if who and party else (f" · 인물: {who}" if who else "")
    src = (r.get("source_name") or "").strip()
    summary = re.sub(r"\s+", " ", (r.get("summary") or "").strip())
    return (f"[{r['_sid']}] {r['_date'].isoformat()} 보도 · {src}{actor}\n"
            f"  제목: {(r.get('title') or '').strip()}\n  요약: {summary}")


def build_prompt(title: str, rows: list[dict], feedback: list[str] | None = None) -> str:
    parts = [f"사안: {title}", f"기사 {len(rows)}건 (날짜는 보도일, 한국 시간)", ""]
    parts += [_article_line(r) for r in rows]
    if feedback:
        parts += ["", "## 지난 원고에서 고쳐야 할 점", *[f"- {f}" for f in feedback[:12]]]
    return "\n".join(parts)


# ── 검사 ─────────────────────────────────────────────────────────────────────

_MD_RE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# "지난 21일", "21일" — 앞에 숫자가 없고 "만에/간/째" 같은 기간 표현이 뒤에 오지 않는 것
_D_RE = re.compile(r"(?<![\d월·.\-])(\d{1,2})\s*일(?!\s*(?:만|간|째|동안|이내|부터\s*\d))")


def _dates_said(text: str, reported: date) -> set[date]:
    """기사 문장이 직접 말한 날짜. 보도일 기준 지난 31일 안의 날만 받는다."""
    out: set[date] = set()
    text = text or ""
    for m, d in _MD_RE.findall(text):
        for year in (reported.year, reported.year - 1):
            try:
                cand = date(year, int(m), int(d))
            except ValueError:
                continue
            if timedelta(0) <= reported - cand <= timedelta(days=31):
                out.add(cand)
    stripped = _MD_RE.sub(" ", text)
    for d in _D_RE.findall(stripped):
        day = int(d)
        for back in range(0, 32):
            cand = reported - timedelta(days=back)
            if cand.day == day:
                out.add(cand)
                break
    return out


def allowed_dates(cited: list[dict]) -> set[date]:
    out: set[date] = set()
    for r in cited:
        rep = r["_date"]
        out |= {rep, rep - timedelta(days=1)}
        out |= _dates_said(f"{r.get('title') or ''} {r.get('summary') or ''}", rep)
    return out


def _source_blob(cited: list[dict]) -> str:
    return " ".join(
        f"{r.get('title') or ''} {r.get('summary') or ''} {r.get('actor_name') or ''} {r.get('source_name') or ''}"
        for r in cited
    )


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


# 기사에 이름 그대로 안 나와도 되는 일반 주체 — "정부" 가 "산업통상부" 로만 나오는 식
GENERIC_WHO = {"정부", "국회", "여야", "여당", "야당", "대통령실", "청와대", "검찰", "경찰", "법원", "국회 본회의"}


def who_grounded(who: str, cited: list[dict]) -> bool:
    """'누가' 가 근거 기사에 나오는가. '국민의힘 의원들' 같은 꾸밈은 첫 낱말로 본다."""
    who = (who or "").strip()
    if not who:
        return False
    if who in GENERIC_WHO:
        return True
    blob = _squash(_source_blob(cited))
    if _squash(who) in blob:
        return True
    # "산업통상부·농림축산식품부" — 하나하나 본다
    if "·" in who and all(_squash(p) in blob for p in who.split("·") if p.strip()):
        return True
    head = who.split()[0]
    # 흔한 약칭
    alias = {"국민의힘": ["국힘", "野", "야당"], "더불어민주당": ["민주당", "민주", "與", "여당"]}
    return len(head) >= 2 and (head in blob or any(a in blob for a in alias.get(head, [])))


def ungrounded_text_dates(text: str, cited: list[dict], allowed: set[date]) -> list[str]:
    """문장 속 'M월 D일' 이 허용 날짜가 아니면 돌려준다."""
    bad = []
    years = {d.year for d in allowed} or {date.today().year}
    for m, d in _MD_RE.findall(text or ""):
        ok = False
        for y in years:
            try:
                if date(y, int(m), int(d)) in allowed:
                    ok = True
            except ValueError:
                pass
        if not ok:
            bad.append(f"{m}월 {d}일")
    return bad


def _clean(text: str) -> str:
    cleaned, _ = filter_expression(text or "")
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def validate(raw: dict, rows: list[dict], positions: dict[str, str] | None = None,
             parties: list[str] | None = None) -> tuple[dict, list[str]]:
    """모델 출력을 검사해 쓸 수 있는 흐름만 남긴다. (흐름, 고칠 점) 을 돌려준다."""
    parties = parties or PARTIES
    by_sid = {r["_sid"]: r for r in rows}
    problems: list[str] = []
    wrong_titles = _title_checker(positions)

    off = [s for s in (raw.get("off_topic") or []) if s in by_sid]
    # 큰 사안은 실제로 대부분이 딴 얘기일 수 있다 (CPTPP 사안 330건은 시정연설·예산·외교가
    # 한데 묶여 있었고 모델이 130건 중 112건을 상관없다고 봤다). 그래서 비율로 막지 않고,
    # 남는 기사가 너무 적을 때만 믿지 않는다
    if len(rows) - len(off) < 3:
        problems.append(f"상관없는 기사로 {len(off)}/{len(rows)}건을 골랐다 — 남는 기사가 없다")
        off = []
    off_set = set(off)

    beats: list[dict] = []
    index_map: dict[int, int] = {}  # 모델 번호 → 남긴 번호
    for i, b in enumerate(raw.get("beats") or []):
        sids = [s for s in dict.fromkeys(b.get("sources") or []) if s in by_sid and s not in off_set]
        text = _clean(b.get("text", ""))
        who = _clean(b.get("who", ""))
        if not sids:
            problems.append(f"{i}번 줄 '{text[:20]}' 에 근거 기사가 없다")
            continue
        cited = [by_sid[s] for s in sids]
        allowed = allowed_dates(cited)
        try:
            d = date.fromisoformat((b.get("date") or "")[:10])
        except ValueError:
            d = None
        if d is None or d not in allowed:
            problems.append(f"{i}번 줄 날짜 {b.get('date')} 가 근거 기사({', '.join(sids)})와 맞지 않는다")
            continue
        if not who_grounded(who, cited):
            problems.append(f"{i}번 줄의 '{who}' 가 근거 기사에 나오지 않는다")
            continue
        if not text or ungrounded_text_dates(text, cited, allowed):
            problems.append(f"{i}번 줄 문장에 근거 없는 날짜가 있다")
            continue
        wrong = wrong_titles(f"{who} {text}")
        if wrong:
            problems.append(f"'{wrong[0]}' — 이 사람은 대통령이 아니다")
            continue
        party = b.get("party") if b.get("party") in parties else "기타"
        # 행위자가 기사에 적힌 사람이면 기사에 적힌 소속을 믿는다
        for r in cited:
            if (r.get("actor_name") or "").strip() == who and norm_party(r.get("actor_party")):
                party = norm_party(r.get("actor_party"))
                break
        index_map[i] = len(beats)
        rt = b.get("reacts_to")
        beats.append({
            "date": d.isoformat(),
            "kind": b.get("kind") if b.get("kind") in KINDS else "발언",
            "who": who,
            "party": party,
            "text": text,
            "reacts_to": index_map.get(rt, -1) if isinstance(rt, int) and 0 <= rt < i else -1,
            "issue_ids": [str(by_sid[s]["id"]) for s in sids],
        })

    beats = _sort_beats(beats)[:MAX_BEATS]
    for b in beats:
        if b["reacts_to"] >= len(beats):
            b["reacts_to"] = -1

    s = raw.get("summary") or {}
    all_rows = [r for r in rows if r["_sid"] not in off_set] or rows
    all_allowed = allowed_dates(all_rows)
    what = _clean(s.get("what", ""))
    now = _clean(s.get("now", ""))
    for label, t in (("무슨 일", what), ("지금", now)):
        bad = ungrounded_text_dates(t, all_rows, all_allowed)
        if bad:
            problems.append(f"요약 '{label}' 에 근거 없는 날짜 {bad}")
        wrong = wrong_titles(t)
        if wrong:
            problems.append(f"요약 '{label}': '{wrong[0]}' — 이 사람은 대통령이 아니다")
    sides = []
    for side in (s.get("sides") or [])[:3]:
        who = _clean(side.get("who", ""))
        says = _clean(side.get("says", ""))
        if who and says and who_grounded(who, all_rows):
            sides.append({"who": who, "party": side.get("party") if side.get("party") in parties else "기타",
                          "says": says})
    what_date = ""
    try:
        wd = date.fromisoformat((s.get("what_date") or "")[:10])
        if wd in all_allowed:
            what_date = wd.isoformat()
    except ValueError:
        pass

    last = max(r["_date"] for r in all_rows)
    flow = {
        "version": VERSION,
        "summary": {"what": what, "what_date": what_date, "sides": sides, "now": now,
                    "as_of": last.isoformat()},
        "beats": beats,
        "off_topic": [str(by_sid[s]["id"]) for s in off],
        "article_count": len(rows),
    }
    if not what or not now:
        problems.append("요약의 '무슨 일' 이나 '지금' 이 비었다")
    return flow, problems


def _sort_beats(beats: list[dict]) -> list[dict]:
    """날짜순으로 정렬하고(같은 날은 모델 순서) reacts_to 번호를 새 순서로 옮긴다.
    반응이 자기보다 뒤의 줄을 가리키게 되면 끊는다."""
    order = sorted(range(len(beats)), key=lambda i: (beats[i]["date"], i))
    new_of = {old: new for new, old in enumerate(order)}
    out = []
    for new, old in enumerate(order):
        b = dict(beats[old])
        rt = b["reacts_to"]
        b["reacts_to"] = new_of[rt] if rt >= 0 and new_of.get(rt, new) < new else -1
        out.append(b)
    return out


def _title_checker(positions):
    if not positions:
        return lambda _t: []
    from office_check import wrong_president_titles
    return lambda t: wrong_president_titles(t, positions)


def is_usable(flow: dict, problems: list[str], proposed: int) -> bool:
    """버릴 원고인가. 요약 문제(날짜·직함·빈칸)는 치명적, 줄 단위 문제는 남은 줄로 판단."""
    fatal = [p for p in problems if p.startswith("요약")]
    if fatal:
        return False
    kept = len(flow["beats"])
    # 기사 서너 건짜리 작은 사안은 두 줄이 맞는 답일 수 있다 (2026-12-14 일괄 생성에서 2/2줄 원고 3개가 버려졌다).
    # 한 줄은 흐름이 아니다.
    return kept >= 2 and kept >= min(3, proposed) and kept >= proposed * 0.6


# ── 모델 호출 ────────────────────────────────────────────────────────────────

_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic

        from config import ANTHROPIC_API_KEY
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


def _request(model: str, prompt: str, max_tokens: int, system: str = SYSTEM, schema: dict | None = None):
    """스트리밍으로 받는다. 한도가 크면 SDK 가 비스트리밍 호출을 거절한다
    (2026-12-14 DMZ 사안: 24000 재시도가 "Streaming is required" 로 실패)."""
    from model_caps import cached_system, json_output, no_thinking_kwargs, write_effort
    extra = no_thinking_kwargs(model) if model.startswith("claude-haiku") else {}
    with _get_client().messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=cached_system(system),
        messages=[{"role": "user", "content": prompt}],
        output_config={**json_output(schema or OUTPUT_SCHEMA), **write_effort(model)},
        **extra,
    ) as stream:
        resp = stream.get_final_message()
    from model_caps import log_usage
    log_usage(f"흐름({_label(system)})", resp, model)
    return resp


def _label(system: str) -> str:
    """로그에서 어느 기능의 흐름 호출인지 가른다 — 사안·큰 이슈·토론이 같은 _call 을 쓴다.
    이미 불러온 모듈만 본다(여기서 새로 import 하면 부작용이 생길 수 있다)."""
    import sys
    if system is SYSTEM:
        return "사안"
    for mod, name, label in (("storyline_debate", "CONCLUDE_SYSTEM", "토론 결론 확인"),
                             ("storyline_debate", "SYSTEM", "토론"),
                             ("big_stories", "SYSTEM", "큰 이슈")):
        m = sys.modules.get(mod)
        if m is not None and system is getattr(m, name, None):
            return label
    return "기타"


def _call(prompt: str, system: str = SYSTEM, schema: dict | None = None,
          model: str | None = None) -> dict | None:
    """model 을 주면 그 모델로 부른다(판정처럼 독자가 읽지 않는 단계는 Haiku)."""
    from model_caps import QUALITY_FALLBACK_MODEL, QUALITY_MODEL, is_refusal, text_of
    model = model or QUALITY_MODEL
    for max_tokens in (_MAX_TOKENS, _MAX_TOKENS_RETRY):  # 같은 한도 — 형식 오류만 한 번 더
        try:
            resp = _request(model, prompt, max_tokens, system, schema)
            if is_refusal(resp):
                resp = _request(QUALITY_FALLBACK_MODEL, prompt, max_tokens, system, schema)
                if is_refusal(resp):
                    print("  [flow] 거절")
                    return None
            if getattr(resp, "stop_reason", None) == "max_tokens":
                print(f"  [flow] 한도 {max_tokens} 에서 끊김")
                if max_tokens >= _MAX_TOKENS_RETRY:
                    return None
                continue
            raw = text_of(resp)
            start, end = raw.find("{"), raw.rfind("}")
            return json.loads(raw[start:end + 1] if 0 <= start < end else raw)
        except Exception as e:  # 형식 오류·네트워크 — 한 번 더
            print(f"  [flow] 호출 실패: {str(e)[:120]}")
    return None


def write_flow(title: str, articles: list[dict], positions: dict[str, str] | None = None,
               system: str = SYSTEM, parties: list[str] | None = None) -> dict | None:
    """기사 목록으로 흐름을 쓴다. 쓸 수 없으면 None — 호출부는 옛 flow 를 남긴다.

    system·parties 를 바꾸면 같은 검사(날짜·인물·근거 기사)로 다른 종류의 이야기를 쓴다
    (big_stories.py 가 정치가 아닌 큰 이슈에 쓴다)."""
    schema = build_schema(parties) if parties else OUTPUT_SCHEMA
    rows = prepare(articles)
    if len(rows) < 2:
        return None
    feedback = None
    for attempt in (1, 2):
        raw = _call(build_prompt(title, rows, feedback), system, schema)
        if not isinstance(raw, dict):
            return None
        flow, problems = validate(raw, rows, positions, parties)
        proposed = len(raw.get("beats") or [])
        if is_usable(flow, problems, proposed):
            if problems:
                print(f"  [flow] 줄 {proposed - len(flow['beats'])}개 버림: {problems[:3]}")
            from model_caps import QUALITY_MODEL
            flow["model"] = QUALITY_MODEL
            flow["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            return flow
        print(f"  [flow] {attempt}차 원고 불합격 ({len(flow['beats'])}/{proposed}줄): {problems[:4]}")
        feedback = problems
    return None


# ── DB ───────────────────────────────────────────────────────────────────────

ISSUE_COLUMNS = "id, title, summary, published_at, source_name, actor_name, actor_party, camp"


def story_articles(client, story_id: str) -> list[dict]:
    links = client.table("storyline_articles").select("issue_id").eq("storyline_id", story_id).execute().data
    ids = list(dict.fromkeys(r["issue_id"] for r in links))
    out: list[dict] = []
    for i in range(0, len(ids), 50):
        out += client.table("issues").select(ISSUE_COLUMNS).in_("id", ids[i:i + 50]).execute().data
    return out


def has_flow_column(client) -> bool:
    try:
        client.table("storylines").select("flow").limit(1).execute()
        return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="사안 흐름(flow) 쓰기")
    ap.add_argument("--slug", default="", help="쉼표로 여러 개")
    ap.add_argument("--missing", action="store_true", help="flow 가 빈 사안 전부")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--workers", type=int, default=1, help="모델 호출을 동시에 몇 개")
    args = ap.parse_args()

    from db import get_client, load_politician_positions
    client = get_client()
    if not has_flow_column(client):
        print("storylines.flow 컬럼이 없다 — minnat supabase/033-storyline-flow.sql 을 먼저 적용")
        return 1
    positions = load_politician_positions()

    q = client.table("storylines").select("id, slug, title, flow").eq("hidden", False)
    slugs = [s.strip() for s in args.slug.split(",") if s.strip()]
    if slugs:
        stories = q.in_("slug", slugs).execute().data
    elif args.missing:
        stories = [s for s in q.order("id").execute().data if not s.get("flow")]
    else:
        print("--slug 나 --missing 을 주세요")
        return 1
    if args.limit:
        stories = stories[: args.limit]

    def show(s, flow):
        sm = flow["summary"]
        lines = [f"\n== {s['slug']} · {s['title']}", f"  무슨 일: {sm['what']}"]
        lines += [f"  · {x['who']}({x['party']}): {x['says']}" for x in sm["sides"]]
        lines.append(f"  지금({sm['as_of']}): {sm['now']}")
        for i, b in enumerate(flow["beats"]):
            arrow = f"↳{b['reacts_to']} " if b["reacts_to"] >= 0 else ""
            lines.append(f"  {i:2d} {b['date']} [{b['kind']}] {arrow}{b['who']}({b['party']}): {b['text']}  ({len(b['issue_ids'])}건)")
        lines.append(f"  상관없는 기사 {len(flow['off_topic'])}건")
        print("\n".join(lines), flush=True)

    # 기사 읽기·저장은 이 스레드에서, 모델 호출만 나눠서 돌린다 (사안이 수백 개면 한 줄로는 몇 시간 걸린다)
    jobs = []
    for s in stories:
        arts = story_articles(client, s["id"])
        if len(arts) < 3:
            print(f"== {s['slug']} · 기사 {len(arts)}건 — 흐름을 만들기엔 적어 건너뜀")
            continue
        jobs.append((s, arts))

    ok = fail = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(write_flow, s["title"], arts, positions): s for s, arts in jobs}
        for fut in as_completed(futures):
            s = futures[fut]
            try:
                flow = fut.result()
            except Exception as e:  # 한 사안이 실패해도 나머지는 계속
                print(f"== {s['slug']} → 오류: {e}", flush=True)
                flow = None
            if not flow:
                fail += 1
                print(f"== {s['slug']} → 실패 (옛 flow 유지)", flush=True)
                continue
            ok += 1
            show(s, flow)
            if args.apply:
                client.table("storylines").update({"flow": flow}).eq("id", s["id"]).execute()
                print(f"  → 저장 ({ok + fail}/{len(jobs)})", flush=True)
    print(f"\n성공 {ok} · 실패 {fail}")
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
