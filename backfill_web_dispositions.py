"""과거 공식 처분 보충 — 웹 검색으로 2016년부터 찾아 넣는다 (2026-12-16)

## 왜

크롤러는 2026-09 부터 돌았다. 그 전 처분은 시드가 몇 건 넣었을 뿐이라
정치 맨 위 '진영별 처분 비율' 의 5년·역대 탭이 사실상 석 달치였다.
네이버 검색 API 는 신규 발급이 닫혔고(2026-07-31) 판결문은 익명이라,
Claude 웹 검색으로 연도·진영별 처분을 찾고 원문을 열어 확인한 것만 넣는다.

## 흐름

    찾기   Sonnet 5.5 + web_search  (연도 × 진영 × 묶음 하나에 한 번)
    확인   출처 URL 을 직접 내려받아 → 이름이 본문에 있는지 → Haiku 5.5 가
           "이 기사가 이 처분을 이 날짜로 보도하는가" 판정
    통과   서로 다른 매체(계열은 하나로 센다) 2곳 이상이 확인, 또는 정부 기관 페이지 1곳
    중복   같은 인물·범주·(형사면 같은 단계)·45일 안의 기존 사건이 있으면 넣지 않는다
    저장   issues + issue_clusters + cluster_issues. analyzer_version='web-backfill-v1'
           — 이 표시로 한 번에 지울 수 있다

## 비용

실행 전체에 상한을 건다(--budget, 기본 $40). 호출마다 usage 로 실제 금액을 더하고,
다음 호출이 상한을 넘길 것 같으면 그 자리에서 멈춘다. 멈췄으면 보고서에 남는다.

## 진영

LLM 이 고르지 않는다. 모델은 '그때 당적' 과 '그때 몸담은 정부' 만 적고,
진영은 아래 계보 표로 코드가 정한다. 계보에 없는 당(국민의당·정의당 등)은 넣지 않는다.
당적이 없는 공직자(장관·총리 등)는 그가 일한 정부의 여당 진영으로 본다 —
기존 크롤러 데이터가 한덕수를 red 로 둔 것과 같은 규칙이다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from config import (
    ANTHROPIC_API_KEY,
    CRIMINAL_STAGE_WEIGHT,
    EMBEDDING_COLUMN,
    MEDIA_GROUPS,
    MEDIA_LEAN,
    POSITION_WEIGHT,
    SCORED_CATEGORIES,
    media_from_url,
)
from model_caps import FAST_MODEL, PRICES, QUALITY_MODEL, is_refusal, json_output, no_thinking_kwargs, text_of

BACKFILL_VERSION = "web-backfill-v1"
SEARCH_PRICE = 0.01  # 웹 검색 1회 ($10 / 1000)

# ── 진영 계보 ──
# 이름이 바뀌어 온 같은 당. 위성정당도 같은 쪽으로 본다.
BLUE_PARTIES = {"더불어민주당", "새정치민주연합", "더불어시민당", "더불어민주연합", "민주당"}
RED_PARTIES = {
    "국민의힘", "미래통합당", "자유한국당", "새누리당", "한나라당",
    "미래한국당", "국민의미래",
}
# 정부 → 그 정부 여당의 진영. 당적 없는 공직자에게만 쓴다.
GOVERNMENT_CAMP = {"박근혜": "red", "문재인": "blue", "윤석열": "red", "이재명": "blue"}

CAMP_LABEL = {
    "blue": "더불어민주당 계열(새정치민주연합·더불어시민당 포함)",
    "red": "국민의힘 계열(새누리당·자유한국당·미래통합당·미래한국당 포함)",
}
CAMP_GOVS = {"blue": "문재인 정부·이재명 정부", "red": "박근혜 정부·윤석열 정부"}

GROUPS = {
    # 형사는 둘로 나눈다. 한 번에 찾게 하면 판결만 몇 건 적고 끝낸다
    # (2026-12-16 시험: 2019년 한쪽 진영 형사 2건).
    "charge": {
        "categories": ["criminal_conviction"],
        "stages": ["indicted", "suspended_indictment"],
        "brief": (
            "검찰·특검·공수처의 기소(indicted)와 기소유예(suspended_indictment). "
            "수사 착수·압수수색·소환·구속영장 청구·무혐의·불기소는 적지 않는다."
        ),
    },
    "ruling": {
        "categories": ["criminal_conviction"],
        "stages": ["guilty_1st", "guilty_2nd", "confirmed", "pardoned"],
        "brief": (
            "법원의 유죄 판결과 사면: 1심 유죄 선고(guilty_1st), 2심 유죄 선고(guilty_2nd), "
            "대법원 유죄 확정(confirmed), 특별사면(pardoned). 같은 사건이라도 심급이 다르면 각각 한 줄씩. "
            "벌금형·선고유예·집행유예도 유죄다. 무죄·공소기각·파기환송 자체는 적지 않는다."
        ),
    },
    "other": {
        "categories": [c for c in SCORED_CATEGORIES if c != "criminal_conviction"],
        "stages": [],
        "brief": (
            "형사 외 공식 처분: "
            "ethics_violation = 국회 윤리특별위원회 징계 의결, 정당 윤리위원회·윤리심판원의 징계"
            "(당원권 정지·제명·경고 등) 의결, 선관위의 고발·수사의뢰·경고 처분; "
            "official_misconduct = 감사원 감사·국정감사에서 본인 관련으로 적발돼 징계·수사요청·주의가 나온 것; "
            "civil_judgment = 본인이 당사자인 민사 소송 패소 판결; "
            "factcheck_false = SNU팩트체크 등 공인 팩트체크 기관이 본인 발언을 '전혀 사실 아님/대체로 사실 아님'으로 판정; "
            "self_admission = 본인이 잘못을 공식적으로 시인하거나 사과한 것(기자회견·입장문). "
            "의혹 제기·고발장 접수·여론 비판·막말 논란 자체는 적지 않는다."
        ),
    },
}

TRUSTED_OFFICIAL_SUFFIXES = (".go.kr", "assembly.go.kr", "scourt.go.kr")
REJECT_HOST_HINTS = (
    "namu.wiki", "wikipedia.org", "youtube.com", "youtu.be", "blog.naver.com",
    "tistory.com", "brunch.co.kr", "facebook.com", "x.com", "twitter.com",
    "instagram.com", "dcinside.com", "fmkorea.com", "theqoo.net", "clien.net",
    "cafe.naver.com", "post.naver.com",
)

STAGES = [k for k in CRIMINAL_STAGE_WEIGHT if CRIMINAL_STAGE_WEIGHT[k] > 0]


# ── 비용 ──

@dataclass
class Spend:
    budget: float
    usd: float = 0.0
    searches: int = 0
    calls: int = 0
    by_model: dict = field(default_factory=dict)

    def add(self, model: str, usage) -> float:
        if usage is None:
            return 0.0
        p_in, p_out = PRICES.get(model, (2.0, 10.0))
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0
        stu = getattr(usage, "server_tool_use", None)
        n_search = (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
        cost = (inp * p_in + cw * p_in * 1.25 + cr * p_in * 0.1 + out * p_out) / 1e6
        cost += n_search * SEARCH_PRICE
        self.usd += cost
        self.searches += n_search
        self.calls += 1
        m = self.by_model.setdefault(model, {"calls": 0, "usd": 0.0, "in": 0, "out": 0})
        m["calls"] += 1
        m["usd"] += cost
        m["in"] += inp + cw + cr
        m["out"] += out
        return cost

    def can_afford(self, next_estimate: float) -> bool:
        return self.usd + next_estimate <= self.budget


# ── 순수 규칙 (테스트 대상) ──

def resolve_camp(party_at_time: str | None, government: str | None) -> tuple[str | None, str]:
    party = (party_at_time or "").strip()
    for p in BLUE_PARTIES:
        if p and p in party:
            return "blue", f"당시 당적: {party}"
    for p in RED_PARTIES:
        if p and p in party:
            return "red", f"당시 당적: {party}"
    if party and party not in ("없음", "무소속", "null", "None", "-"):
        return None, f"계보 밖 정당: {party}"
    gov = (government or "").strip().replace("정부", "").strip()
    if gov in GOVERNMENT_CAMP:
        return GOVERNMENT_CAMP[gov], f"당적 없음 · {gov} 정부 공직"
    return None, "당적·정부 모두 불명"


def position_weight(position: str | None) -> float:
    pos = (position or "").strip()
    if pos in POSITION_WEIGHT:
        return POSITION_WEIGHT[pos]
    # "전 의원", "서울시장" 같은 변형
    for key in sorted(POSITION_WEIGHT, key=len, reverse=True):
        if key in pos:
            return POSITION_WEIGHT[key]
    return 0.8


def host_of(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url or "")
    return (m.group(1).lower().removeprefix("www.") if m else "")


def is_rejected_host(url: str) -> bool:
    h = host_of(url)
    return (not h) or any(h == x or h.endswith("." + x) or x in h for x in REJECT_HOST_HINTS)


def is_official(url: str) -> bool:
    h = host_of(url)
    return h.endswith(".go.kr")


def parse_date(s: str | None) -> date | None:
    if not s:
        return None
    m = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def extract_json_array(text: str) -> list[dict]:
    """응답 끝의 JSON 배열을 꺼낸다. 코드 펜스·앞말이 있어도 된다."""
    if not text:
        return []
    fence = re.findall(r"```(?:json)?\s*(\[.*?\])\s*```", text, flags=re.S)
    candidates = fence or re.findall(r"(\[\s*\{.*\}\s*\])", text, flags=re.S)
    for c in reversed(candidates):
        try:
            data = json.loads(c)
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict)]
        except json.JSONDecodeError:
            continue
    return []


def normalize_record(raw: dict, year: int) -> dict | None:
    """모델이 적은 한 줄을 검사한다. 모자라면 None."""
    actor = (raw.get("actor") or "").strip()
    category = (raw.get("category") or "").strip()
    d = parse_date(raw.get("date"))
    if not actor or category not in SCORED_CATEGORIES or d is None:
        return None
    if d.year != year:
        return None
    stage = (raw.get("criminal_stage") or "").strip() or None
    if category == "criminal_conviction":
        if stage not in STAGES:
            return None
    else:
        stage = None
    sources = []
    for u in raw.get("sources") or []:
        if isinstance(u, str) and u.startswith("http") and not is_rejected_host(u) and u not in sources:
            sources.append(u)
    if not sources:
        return None
    camp, camp_basis = resolve_camp(raw.get("party_at_time"), raw.get("government"))
    if camp is None:
        return None
    headline = (raw.get("headline") or "").strip()[:80]
    summary = (raw.get("summary") or "").strip()[:400]
    if not headline:
        return None
    return {
        "actor": actor,
        "position": (raw.get("position") or "").strip(),
        "party_at_time": (raw.get("party_at_time") or "").strip(),
        "camp": camp,
        "camp_basis": camp_basis,
        "category": category,
        "criminal_stage": stage,
        "date": d.isoformat(),
        "headline": headline,
        "summary": summary or headline,
        "sources": sources[:5],
    }


def dedupe_key(rec: dict) -> tuple:
    return (re.sub(r"\s+", "", rec["actor"]), rec["category"], rec.get("criminal_stage") or "")


def is_duplicate(rec: dict, existing: list[dict], window_days: int = 45) -> bool:
    """같은 인물·범주·(형사면 같은 단계)·45일 안이면 같은 처분으로 본다."""
    key = dedupe_key(rec)
    d = date.fromisoformat(rec["date"])
    for e in existing:
        if dedupe_key(e) != key:
            continue
        ed = parse_date(e.get("date"))
        if ed is None or abs((ed - d).days) <= window_days:
            return True
    return False


def confirmed_enough(confirmed_urls: list[str]) -> tuple[bool, int]:
    """확인된 출처로 통과 여부를 정한다. (통과, source_tier)"""
    if any(is_official(u) for u in confirmed_urls):
        return True, 1
    groups = {MEDIA_GROUPS.get(media_from_url(u), media_from_url(u)) for u in confirmed_urls}
    return len(groups) >= 2, 3


def cluster_sources(urls: list[str]) -> list[dict]:
    out, seen = [], set()
    for u in urls:
        name = media_from_url(u)
        if name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "lean": MEDIA_LEAN.get(name, "unknown"), "url": u})
    return out


# ── 찾기 ──

def discovery_prompt(year: int, camp: str, group: str) -> str:
    g = GROUPS[group]
    return f"""{year}년 한 해 동안 한국 정치인에게 내려진 **공식 처분**을 웹 검색으로 찾아 목록으로 정리해 주세요.

대상 진영: {CAMP_LABEL[camp]} 소속 정치인. 당적이 없는 공직자는 {CAMP_GOVS[camp]}에서 일한 사람(대통령·국무총리·장관·대통령실 수석)만.
대상 인물: 대통령, 국무총리, 장관, 전·현직 국회의원, 광역자치단체장, 당 대표·최고위원, 대통령실 수석급.
처분 종류: {g['brief']}

규칙
- 처분이 실제로 내려진 날짜가 {year}-01-01 ~ {year}-12-31 안에 있는 것만. 날짜는 그 처분 자체의 날짜(선고일·기소일·의결일)입니다.
- 확인한 사실만 적고, 검색 결과에서 찾지 못한 건 적지 마세요. 추측 금지.
- sources 에는 그 처분을 보도한 **뉴스 기사** 또는 정부 기관 페이지 주소를 2~4개, 서로 다른 매체로 적으세요.
  검색 결과에 실제로 나온 주소만 쓰고, 위키·블로그·유튜브·커뮤니티는 쓰지 마세요.
- headline 은 40자 안팎의 사실 서술("홍길동 의원, 정치자금법 위반 1심 벌금 300만원 선고")로, 평가어(부패·비리 등 단정) 없이.
- summary 는 1~2문장. 누가 어떤 혐의·사유로 어떤 처분을 받았는지만.
- party_at_time 은 처분 당시 당적(없으면 "없음"), government 는 그 일과 관련해 몸담은 정부 대통령 이름(박근혜/문재인/윤석열/이재명, 해당 없으면 null).
- position 은 처분 당시 직책을 다음 중 하나로: 대통령, 전 대통령, 총리, 전 총리, 장관, 의원, 시장, 도지사, 대표, 원내대표, 전 대표, 당직자, 후보.
- 한 번 검색하고 끝내지 말고, 상반기·하반기, 혐의·처분 종류, 지역(광역단체장)별로 나눠 여러 번 검색해 빠짐없이 찾으세요.
- 많이 알려진 사건부터, 최대 25줄.

맨 끝에 아래 형식의 JSON 배열 하나만 ```json 코드 블록으로 적어 주세요. 찾은 게 없으면 [].
[{{"actor": "이름", "position": "의원", "party_at_time": "당명", "government": null,
   "category": "{g['categories'][0]}", "criminal_stage": {('"' + g['stages'][0] + '"') if g['stages'] else 'null'},
   "date": "YYYY-MM-DD", "headline": "...", "summary": "...", "sources": ["https://..."]}}]
category 는 {', '.join(g['categories'])} 중 하나{', criminal_stage 는 ' + ', '.join(g['stages']) + ' 중 하나' if g['stages'] else ''}."""


def discover(client, spend: Spend, year: int, camp: str, group: str, max_searches: int) -> tuple[list[dict], str]:
    messages = [{"role": "user", "content": discovery_prompt(year, camp, group)}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches,
              "user_location": {"type": "approximate", "country": "KR", "timezone": "Asia/Seoul"}}]
    final = None
    for _ in range(4):  # pause_turn 이어 받기
        resp = client.messages.create(
            model=QUALITY_MODEL,
            max_tokens=16000,
            output_config={"effort": "medium"},
            tools=tools,
            messages=messages,
        )
        spend.add(QUALITY_MODEL, resp.usage)
        final = resp
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        break
    if final is None:
        return [], "응답 없음"
    if is_refusal(final):
        return [], "모델 거절"
    rows = extract_json_array(text_of(final))
    return rows, f"stop={final.stop_reason}"


# ── 확인 ──

def fetch_text(http, url: str) -> str | None:
    from bs4 import BeautifulSoup
    try:
        r = http.get(url, timeout=20, follow_redirects=True)
    except Exception:
        return None
    if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
        return None
    raw = r.content
    enc = r.encoding
    head = raw[:3000].decode("ascii", errors="ignore").lower()
    if "euc-kr" in head or "ks_c_5601" in head:
        enc = "cp949"
    try:
        html = raw.decode(enc or "utf-8", errors="replace")
    except LookupError:
        html = raw.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta_date = ""
    for attr in ("article:published_time", "og:regDate", "datePublished"):
        m = soup.find("meta", attrs={"property": attr}) or soup.find("meta", attrs={"name": attr})
        if m and m.get("content"):
            meta_date = m["content"]
            break
    body = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return f"[제목] {title}\n[게재] {meta_date}\n[본문] {body}"


def snippet_around(text: str, name: str, width: int = 700, limit: int = 5) -> str:
    head = text[:400]
    idx = [m.start() for m in re.finditer(re.escape(name), text)][:limit]
    parts = [head]
    last_end = 0
    for i in idx:
        s, e = max(i - width, last_end), min(len(text), i + width)
        if s < e:
            parts.append(text[s:e])
            last_end = e
    return "\n…\n".join(parts)[:6000]


JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "supports": {"type": "boolean"},
        "event_date": {"type": ["string", "null"]},
        "reason": {"type": "string"},
    },
    "required": ["supports", "event_date", "reason"],
    "additionalProperties": False,
}

STAGE_KO = {
    "indicted": "기소", "suspended_indictment": "기소유예", "guilty_1st": "1심 유죄 선고",
    "guilty_2nd": "2심(항소심) 유죄 선고", "confirmed": "대법원 유죄 확정", "pardoned": "특별사면",
}


def judge(client, spend: Spend, rec: dict, page: str) -> dict | None:
    what = STAGE_KO.get(rec.get("criminal_stage") or "", rec["category"])
    prompt = (
        "아래는 뉴스 기사(또는 기관 페이지) 일부입니다. 이 글이 다음 사실을 **직접 보도·기록**하는지 판정하세요.\n"
        f"- 인물: {rec['actor']}\n- 처분: {what}\n- 내용: {rec['headline']}\n- 처분 날짜: {rec['date']}\n\n"
        "supports 는 글이 그 인물이 그 처분을 받았다고 분명히 적을 때만 true (전망·예정·의혹·다른 단계면 false).\n"
        "event_date 는 글에서 읽히는 그 처분의 날짜(YYYY-MM-DD, 모르면 null). 기사 게재일이 처분 당일·다음날 보도면 그 날로 봐도 됩니다.\n\n"
        f"글:\n{page}"
    )
    try:
        resp = client.messages.create(
            model=FAST_MODEL,
            max_tokens=400,
            **no_thinking_kwargs(FAST_MODEL),
            output_config=json_output(JUDGE_SCHEMA),
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as e:
        print(f"    [judge] 실패: {type(e).__name__}: {e}")
        return None
    spend.add(FAST_MODEL, resp.usage)
    if is_refusal(resp):
        return None
    try:
        return json.loads(text_of(resp))
    except json.JSONDecodeError:
        return None


def verify(client, http, spend: Spend, rec: dict) -> dict:
    confirmed, notes = [], []
    target = date.fromisoformat(rec["date"])
    for url in rec["sources"]:
        page = fetch_text(http, url)
        if not page:
            notes.append(f"열기 실패 {host_of(url)}")
            continue
        if rec["actor"] not in page:
            notes.append(f"이름 없음 {host_of(url)}")
            continue
        v = judge(client, spend, rec, snippet_around(page, rec["actor"]))
        if not v or not v.get("supports"):
            notes.append(f"불일치 {host_of(url)}: {(v or {}).get('reason', '')[:60]}")
            continue
        ed = parse_date(v.get("event_date"))
        if ed is not None and abs((ed - target).days) > 7:
            notes.append(f"날짜 다름 {host_of(url)}: {ed}")
            continue
        confirmed.append(url)
    ok, tier = confirmed_enough(confirmed)
    return {"ok": ok, "tier": tier, "confirmed": confirmed, "notes": notes}


# ── DB ──

def load_existing() -> list[dict]:
    from db import fetch_all, get_client
    client = get_client()
    rows = fetch_all(lambda a, b: client.table("issue_clusters")
                     .select("actor_name, category, criminal_stage, first_reported_at, last_reported_at")
                     .in_("category", SCORED_CATEGORIES).range(a, b).execute().data)
    out = []
    for r in rows:
        for k in ("first_reported_at", "last_reported_at"):
            if r.get(k):
                out.append({"actor": r.get("actor_name") or "", "category": r["category"],
                            "criminal_stage": r.get("criminal_stage") if r["category"] == "criminal_conviction" else None,
                            "date": r[k][:10]})
    return out


def insert_record(rec: dict, check: dict) -> str | None:
    from db import get_client
    from event_manager import _evaluate_event_trust
    from event_matcher import get_embedding
    from expression_filter import filter_expression
    from scorer import media_diversity, score_core

    client = get_client()
    title, _ = filter_expression(rec["headline"])
    summary, _ = filter_expression(rec["summary"])
    sources = cluster_sources(check["confirmed"])
    tier = check["tier"]
    trust, verified = _evaluate_event_trust(sources, tier)
    if not verified:
        return None
    published = f"{rec['date']}T00:00:00+09:00"
    pw = position_weight(rec["position"])
    first = check["confirmed"][0]
    issue_row = {
        "title": title,
        "summary": summary,
        "category": rec["category"],
        "camp": rec["camp"],
        "source_tier": tier,
        "source_url": first,
        "source_name": media_from_url(first),
        "raw_score": 0,
        "weighted_score": 0,
        "published_at": published,
        "verified": True,
        "verification_note": f"웹 검색 보충: 출처 {len(check['confirmed'])}곳 원문 확인",
        "actor_name": rec["actor"],
        "actor_party": rec["party_at_time"] or None,
        "trust_level": trust,
        "criminal_stage": rec["criminal_stage"],
        "coverage_count": len(sources),
        "headline_days": 1,
        "is_archive": False,
        "position_weight": pw,
        "cross_verified_sources": sources,
        "analyzer_version": BACKFILL_VERSION,
        "model": QUALITY_MODEL,
        "ai_analysis": {
            "confidence": 0.9,
            "backfill": BACKFILL_VERSION,
            "camp_reasoning": rec["camp_basis"],
            "position": rec["position"],
            "confirmed_sources": check["confirmed"],
        },
    }
    dup = client.table("issues").select("id").eq("title", title).execute()
    if dup.data:
        return None
    issue = client.table("issues").insert(issue_row).execute().data[0]
    diversity = media_diversity(sources)
    cluster_row = {
        "representative_issue_id": issue["id"],
        "issue_count": 1,
        "actor_name": rec["actor"],
        "category": rec["category"],
        "camp": rec["camp"],
        "coverage_count": len(sources),
        "headline_days": 1,
        "first_reported_at": published,
        "last_reported_at": published,
        "cross_verified_sources": sources,
        "verified": True,
        "trust_level": trust,
        "position_weight": pw,
        "criminal_stage": rec["criminal_stage"],
        "source_tier": tier,
        "media_diversity_score": diversity,
        EMBEDDING_COLUMN: get_embedding(f"{title} {summary}"),
        "is_active": False,
        "summary": title[:300],
        "weighted_score": score_core(
            category=rec["category"], source_tier=tier, verified=True,
            coverage_count=len(sources), criminal_stage=rec["criminal_stage"],
            headline_days=1, position_weight=pw, diversity=diversity,
        ),
    }
    cluster = client.table("issue_clusters").insert(cluster_row).execute().data[0]
    client.table("cluster_issues").insert({"cluster_id": cluster["id"], "issue_id": issue["id"]}).execute()
    client.table("issues").update({"event_id": cluster["id"]}).eq("id", issue["id"]).execute()
    return cluster["id"]


# ── 실행 ──

def parse_years(s: str) -> list[int]:
    if "-" in s:
        a, b = s.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",") if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2016-2026")
    ap.add_argument("--groups", default="charge,ruling,other")
    ap.add_argument("--camps", default="blue,red")
    ap.add_argument("--budget", type=float, default=40.0)
    ap.add_argument("--max-searches", type=int, default=12)
    ap.add_argument("--apply", action="store_true", help="DB 에 넣는다. 없으면 찾고 확인만 한다")
    ap.add_argument("--report", default="backfill_report.json")
    args = ap.parse_args()

    import anthropic
    import httpx

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY, max_retries=4)
    http = httpx.Client(headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
        "Accept-Language": "ko-KR,ko;q=0.9",
    })
    spend = Spend(budget=args.budget)
    existing = load_existing()
    print(f"[backfill] 기존 점수 사건 날짜 {len(existing)}개 · 예산 ${args.budget:.2f} · apply={args.apply}")

    units = [(y, c, g) for y in parse_years(args.years)
             for g in args.groups.split(",") for c in args.camps.split(",")]
    report = {"version": BACKFILL_VERSION, "units": [], "accepted": [], "rejected": [], "stopped": None}
    accepted: list[dict] = []
    per_call = 1.0  # 첫 호출 전 보수적 추정

    for (year, camp, group) in units:
        if not spend.can_afford(per_call * 1.5):
            report["stopped"] = f"예산 근접: ${spend.usd:.2f} 사용, 다음 묶음 예상 ${per_call:.2f}"
            print(f"[backfill] 멈춤 — {report['stopped']}")
            break
        before = spend.usd
        try:
            rows, note = discover(client, spend, year, camp, group, args.max_searches)
        except Exception as e:
            rows, note = [], f"오류 {type(e).__name__}: {e}"
        cost = spend.usd - before
        per_call = max(per_call * 0.5 + cost * 0.5, cost) if spend.calls > 1 else max(cost, 0.3)
        recs = [r for r in (normalize_record(x, year) for x in rows) if r]
        fresh = []
        for r in recs:
            # 다른 진영으로 판정돼도 사실이면 넣는다 — 진영은 모델이 아니라 계보 표가 정한다
            if is_duplicate(r, existing + accepted + fresh):
                report["rejected"].append({**r, "why": "중복"})
                continue
            fresh.append(r)

        def _check(r):
            return r, verify(client, http, spend, r)

        with ThreadPoolExecutor(max_workers=6) as pool:
            checked = list(pool.map(_check, fresh))
        n_ok = 0
        for r, chk in checked:
            if chk["ok"]:
                cid = insert_record(r, chk) if args.apply else "dry-run"
                if cid:
                    accepted.append({**r, "tier": chk["tier"], "confirmed": chk["confirmed"], "cluster_id": cid})
                    n_ok += 1
                else:
                    report["rejected"].append({**r, "why": "저장 거부(제목 중복 등)"})
            else:
                report["rejected"].append({**r, "why": "확인 부족", "notes": chk["notes"]})
        unit = {"year": year, "camp": camp, "group": group, "found": len(rows), "valid": len(recs),
                "fresh": len(fresh), "accepted": n_ok, "usd": round(spend.usd - before, 3), "note": note}
        report["units"].append(unit)
        print(f"[backfill] {year} {camp:4} {group:8} 찾음 {len(rows):2} · 형식OK {len(recs):2} · 새것 {len(fresh):2} "
              f"· 통과 {n_ok:2} · ${unit['usd']:.2f} (누적 ${spend.usd:.2f}) {note}")
        for r in accepted[-n_ok:] if n_ok else []:
            print(f"    ✓ {r['date']} [{r['camp']}] {r['headline']}")

    report["accepted"] = accepted
    report["spend"] = {"usd": round(spend.usd, 2), "searches": spend.searches, "calls": spend.calls,
                       "by_model": spend.by_model}
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    by_camp = {"blue": 0, "red": 0}
    for a in accepted:
        by_camp[a["camp"]] += 1
    print(f"\n[backfill] 통과 {len(accepted)}건 (blue {by_camp['blue']} · red {by_camp['red']}) · "
          f"버림 {len(report['rejected'])}건 · 비용 ${spend.usd:.2f} · 검색 {spend.searches}회")
    if report["stopped"]:
        print(f"[backfill] ⚠ 예산 때문에 일부만 돌았다: {report['stopped']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
