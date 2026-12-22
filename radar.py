"""이슈 레이더 — 여러 곳에서 동시에 늘어나는 이야기를 먼저 잡아, 무슨 일인지 기사로 확인해 정리한다.

## 왜

사람들은 "요즘 뭐가 난리야?" 를 하루 스무 곳 커뮤니티를 돌며 알아낸다. 이걸 대신한다.
  1. 30분마다 뉴스 RSS · 구글 트렌드 · 공개 커뮤니티 인기글 목록을 읽는다(신호).
  2. 비슷한 제목끼리 묶어, 여러 곳에서 동시에 늘어나는 묶음을 고른다(감지).
  3. 그 묶음이 한 가지 일인지 Haiku 가 판정하고, 네이버 뉴스 검색으로 근거 기사를 모은다.
  4. Sonnet 이 기사만 보고 "무슨 일 · 어떻게 시작됐나 · 다음은" 을 쓰고, 문장마다 근거 기사 번호를 단다.
  5. Haiku 가 문장과 근거 기사를 맞대 보고, 기사로 확인되지 않는 문장은 지운다(사실 확인).
  6. 기사 4건·언론사 3곳이 안 되면 싣지 않는다. 커뮤니티에서만 도는 이야기는 기사가 나올 때까지 기다린다.

## 무엇을 읽고 무엇을 안 읽나 (2026-12-14 GitHub Actions 에서 robots.txt 확인, run 49278297691)

  - 구글 트렌드 일간 RSS(KR): robots 허용. 검색어·대략 검색량·관련 기사 제목.
  - 언론사 RSS 11곳: big_stories.FEEDS 와 같다.
  - 위키백과 많이 본 문서(어제): Wikimedia 공개 API. 확인용으로만 쓴다.
  - 커뮤니티 인기글 첫 쪽 — robots 가 허용한 곳만, 쪽 하나, 2초 간격:
      루리웹 베스트, 보배드림 베스트, 뽐뿌 HOT, 82쿡 자유, 인벤 오픈이슈 (robots 가 AI 봇을 막지 않는 곳)
  - 뺀 곳: 더쿠·인스티즈·디시(robots 가 AI 봇을 막고 약관상 자동 수집 여부를 확인하지 못해 아예 읽지 않는다, 2026-12-14),
    네이버·네이트 뉴스 랭킹과 네이트판·클리앙 추천글(robots 차단), 오늘의유머(봇 차단 403),
    SLR클럽(응답 없음), 와이고수(목록이 스크립트로만 그려짐), 에펨코리아·엠팍(robots 차단, community_reactions 조사),
    네이버 데이터랩(지금 키에 권한 없음 — 사용자가 네이버 개발자센터에서 켜야 함),
    유튜브 인기 동영상(API 키 필요 — 사용자가 만들 일), X(유료).

## 지키는 것

  - 커뮤니티 글 제목·글쓴이는 화면에 싣지 않는다(약관의 복제 금지). 셈과 감지에만 쓰고 7일 뒤 지운다.
  - 화면에는 우리가 쓴 설명, 근거 기사 제목·매체·시각·링크, 잰 숫자만 싣는다. 기사 본문은 받지 않는다.
  - 일반인 신상, 확인되지 않은 사생활 소문, 자살·자해, 성범죄 피해 상세, 광고는 판정에서 뺀다.
  - 문장마다 근거 기사를 단다. 한 곳만 보도한 내용은 화면에 "한 곳 보도" 로 표시한다.

## 비용 (2026-12-14 추정, 단가는 model_caps.PRICES)

  Haiku 5.5 판정·확인: 실행마다 몇 번 → 하루 몇 센트. Sonnet 5.5 설명: 이슈 하나 약 $0.02,
  하루 EXPLAIN_DAILY_CAP 번 넘게 쓰지 않는다 → 하루 최대 약 $1. 실행마다 radar_runs.cost 에 남긴다.

CLI:
  python radar.py probe              # 각 출처 첫 쪽 파싱 결과만
  python radar.py run [--apply]      # 수집·감지·설명 (apply 없으면 DB 에 안 쓰고 출력만)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from html import unescape

KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; minnat-radar/0.1; +https://drinkplace.kr/about)"
VERSION = 2   # 2: 기사형(최신 전개 먼저 · 발언 인용 · 배경) + 독자 질문

# ── 문턱 ─────────────────────────────────────────────────────────────────────
WINDOW_HOURS = 6              # 감지에 쓰는 최근 신호
CLUSTER_SIM = 0.34            # 제목 bigram TF-IDF 코사인 (big_stories 와 같은 자)
GATE_NEWS_OUTLETS = 5         # 후보: 뉴스만이면 서로 다른 언론사 수 (3이면 보도자료 전재가 걸린다, 2026-12-14 시험)
GATE_MIX_OUTLETS = 1          # 후보: 커뮤니티 2곳 이상이면 언론사는 이만큼
GATE_MIX_BOARDS = 2
JUDGE_PER_RUN = 10            # 실행마다 새로 판정할 묶음 수 (Haiku)
PUBLISH_MIN_ARTICLES = 4      # 실으려면 근거 기사
PUBLISH_MIN_OUTLETS = 3       # 실으려면 언론사
SEARCH_HOURS = 48
ACTIVE_HOURS = 48             # 이만큼 새 신호·기사가 없으면 지난 일
EXPLAIN_DAILY_CAP = 40        # Sonnet 설명 하루 상한
EXPLAIN_PER_ISSUE_DAY = 3     # 한 이슈를 하루에 다시 쓰는 최대 횟수
DUP_SHARE = 0.5               # 근거 기사가 작은 쪽의 이 비율 이상 겹치면 같은 일 (2026-12-15: 중복 세 쌍은 64~100%)
DUP_MIN = 3                   # 그리고 겹친 기사가 이만큼 (작은 쪽이 이보다 적으면 전부)
REEXPLAIN_GROWTH = 1.5        # 기사 수가 이만큼 늘면 다시 쓴다
REEXPLAIN_MIN_HOURS = 3
MAX_EXPLAIN_ARTICLES = 36
# 메아리 — 한 언론사가 먼저 쓰고 하루 뒤 커뮤니티에서 도는 이야기 (2026-12-22 해외 유학생 SNS 정지 누락에서)
ECHO_HOURS = 48               # 커뮤니티 새 글과 맞춰 볼 뉴스 제목의 범위
ECHO_MIN_SHARED = 3           # 둘이 같이 가진 내용 낱말
ECHO_RARE_DF = 6              # 그중 하나는 이 기간 뉴스 제목에 이 수 이하로만 나온 낱말
ECHO_JUDGE_PER_RUN = 3        # 실행마다 Haiku 판정 상한 (한 번 약 $0.0002)
ECHO_PUBLISH_ARTICLES = 5     # 문턱을 덜 넘고 들어온 만큼 실을 때는 더 많이 확인한다
ECHO_PUBLISH_OUTLETS = 4
ECHO_EXPLAIN_DAILY_CAP = 8    # 메아리로 들어온 이슈의 Sonnet 설명 하루 상한 (약 $0.02 × 8). EXPLAIN_DAILY_CAP 안에서 센다
KEEP_SIGNAL_DAYS = 7
DELAY_SEC = 2.0

SECTIONS = ["정치", "경제", "사회", "IT·과학", "국제", "생활·문화", "재난·사고", "연예", "스포츠"]
SECTION_SLUG = {"정치": "politics", "경제": "economy", "사회": "society", "IT·과학": "tech", "국제": "world",
                "생활·문화": "life", "재난·사고": "disaster", "연예": "culture", "스포츠": "sports"}

# 커뮤니티 인기글. post 는 글 주소 모양(목록의 다른 링크와 가른다).
# robots 가 AI 봇을 막는 곳은 셈만 하려고 해도 아예 넣지 않는다(더쿠·인스티즈·디시를 2026-12-14 뺌).
BOARDS: dict[str, dict] = {
    "ruliweb": {"name": "루리웹", "url": "https://bbs.ruliweb.com/best/all", "ai": True,
                "post": r"/best/board/\d+/read/\d+", "base": "https://bbs.ruliweb.com"},
    "bobaedream": {"name": "보배드림", "url": "https://www.bobaedream.co.kr/list?code=best", "ai": True,
                   "post": r"/view\?code=best&(?:amp;)?No=\d+", "base": "https://www.bobaedream.co.kr"},
    "ppomppu": {"name": "뽐뿌", "url": "https://www.ppomppu.co.kr/hot.php", "ai": True, "encoding": "euc-kr",
                "post": r"view\.php\?id=\w+&(?:amp;)?(?:page=\d+&(?:amp;)?)?no=\d+", "base": "https://www.ppomppu.co.kr/zboard/"},
    "82cook": {"name": "82쿡", "url": "https://www.82cook.com/entiz/enti.php?bn=15", "ai": True,
               "post": r"read\.php\?bn=15&(?:amp;)?num=\d+", "base": "https://www.82cook.com/entiz/"},
    "inven": {"name": "인벤", "url": "https://www.inven.co.kr/board/webzine/2097", "ai": True,
              "post": r"/board/webzine/2097/\d+", "base": "https://www.inven.co.kr"},
}
# 공지·고정글처럼 매번 보이는 제목은 감지에서 뺀다
_BOARD_NOISE = re.compile(r"공지|이용\s*(안내|규칙)|규정|비밀번호|당부|무단\s*게재|이벤트|광고|필독")

TRENDS_URL = "https://trends.google.com/trending/rss?geo=KR"


# ── 시간 ─────────────────────────────────────────────────────────────────────

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dt(value) -> datetime | None:
    from big_stories import _parse_dt
    return _parse_dt(value)


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


# ── 출처 파싱 (순수 함수 — 테스트한다) ─────────────────────────────────────────

def _strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def clean_board_title(source: str, text: str) -> str:
    t = _strip_tags(text)
    if source == "ruliweb":
        t = re.sub(r"^\d+\s+", "", t)                      # 순위
    if source == "inven":
        t = re.sub(r"^\[?(유머|감동|계층|연예|이슈|기타|정보|게임)\]?\s+", "", t)
    t = re.sub(r"\s*\(\d+\)\s*$", "", t)                   # 댓글 수
    t = re.sub(r"\s+\d{1,4}$", "", t)
    return t.strip()


def parse_board(source: str, html: str) -> list[dict]:
    """목록 첫 쪽에서 글 제목·주소만. 글쓴이·본문은 읽지 않는다."""
    cfg = BOARDS[source]
    post_re = re.compile(cfg["post"])
    out: list[dict] = []
    seen: set[str] = set()
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', html or "", re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        hm = re.search(r'href\s*=\s*"([^"]+)"', attrs) or re.search(r"href\s*=\s*'([^']+)'", attrs)
        if not hm:
            continue
        href = unescape(hm.group(1))
        if not post_re.search(href):
            continue
        tm = re.search(r'title\s*=\s*"([^"]{6,200})"', attrs)
        title = clean_board_title(source, tm.group(1) if tm else inner)
        if len(title) < 6 or not re.search(r"[가-힣A-Za-z]", title) or _BOARD_NOISE.search(title):
            continue
        url = href if href.startswith("http") else cfg["base"] + (href if href.startswith("/") or cfg["base"].endswith("/") else "/" + href)
        url = re.sub(r"[?&](m|t|page)=[^&]*", "", url) if source == "ruliweb" else url
        if url in seen:
            continue
        seen.add(url)
        out.append({"source": f"community:{source}", "kind": "community", "title": title[:200], "url": url,
                    "metric": len(out) + 1, "ai_ok": cfg["ai"], "published_at": None})
    return out


def _traffic(text: str) -> int:
    m = re.match(r"([\d,]+)\s*([천만KkMm]?)\+?", (text or "").strip())
    if not m:
        return 0
    n = int(m.group(1).replace(",", ""))
    unit = m.group(2).lower()
    return n * {"천": 1000, "k": 1000, "만": 10000, "m": 1000000}.get(unit, 1)


def parse_trends(xml: str) -> list[dict]:
    """구글 트렌드 RSS → 검색어 신호 하나 + 관련 기사 제목 신호들."""
    out: list[dict] = []
    for item in re.findall(r"<item>(.*?)</item>", xml or "", re.S):
        kw = _strip_tags(re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(r"<title>(.*?)</title>", item, re.S) or [None, ""])[1]))
        if not kw:
            continue
        traffic = _traffic(_strip_tags((re.search(r"<ht:approx_traffic>(.*?)</ht:approx_traffic>", item, re.S) or [None, ""])[1]))
        when = _dt(_strip_tags((re.search(r"<pubDate>(.*?)</pubDate>", item, re.S) or [None, ""])[1]))
        news = []
        for ni in re.findall(r"<ht:news_item>(.*?)</ht:news_item>", item, re.S):
            t = _strip_tags((re.search(r"<ht:news_item_title>(.*?)</ht:news_item_title>", ni, re.S) or [None, ""])[1])
            u = _strip_tags((re.search(r"<ht:news_item_url>(.*?)</ht:news_item_url>", ni, re.S) or [None, ""])[1])
            src = _strip_tags((re.search(r"<ht:news_item_source>(.*?)</ht:news_item_source>", ni, re.S) or [None, ""])[1])
            if t and u:
                news.append({"source": f"news:{src or '구글 트렌드'}", "kind": "news", "title": t[:200], "url": u,
                             "metric": None, "ai_ok": True, "published_at": _iso(when)})
        day = (when or _now()).astimezone(KST).strftime("%Y%m%d")
        out.append({"source": "trend:google", "kind": "trend", "title": kw[:100],
                    "url": f"https://trends.google.com/trending?geo=KR#{day}-{kw}", "metric": traffic,
                    "ai_ok": True, "published_at": _iso(when), "news": news})
    return out


def parse_wiki_top(payload: dict, day: date, limit: int = 40) -> list[dict]:
    out = []
    try:
        arts = payload["items"][0]["articles"]
    except (KeyError, IndexError, TypeError):
        return out
    for a in arts:
        name = (a.get("article") or "").replace("_", " ")
        if not name or ":" in name or name in ("대문", "위키백과:대문"):
            continue
        out.append({"source": "wiki:ko", "kind": "wiki", "title": name[:100],
                    "url": f"https://ko.wikipedia.org/wiki/{a.get('article')}#{day.isoformat()}",
                    "metric": int(a.get("views") or 0), "ai_ok": True,
                    "published_at": datetime(day.year, day.month, day.day, 23, 59, tzinfo=KST).isoformat()})
        if len(out) >= limit:
            break
    return out


# ── 감지 (순수 함수) ─────────────────────────────────────────────────────────

def _sq(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def cluster_signals(rows: list[dict], sim: float = CLUSTER_SIM) -> list[list[dict]]:
    """뉴스·트렌드·커뮤니티 제목을 함께 묶는다. 위키 신호는 묶지 않는다(확인용)."""
    from big_stories import _cos, _vectors
    rows = [r for r in rows if r["kind"] in ("news", "community", "trend")]
    if not rows:
        return []
    vecs = _vectors(rows)
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    index: dict[str, list[int]] = defaultdict(list)
    for i, v in enumerate(vecs):
        for k in v:
            index[k].append(i)
    seen: set[tuple[int, int]] = set()
    for i, v in enumerate(vecs):
        for k in v:
            posting = index[k]
            if len(posting) > 150:
                continue
            for j in posting:
                if j <= i or (i, j) in seen:
                    continue
                seen.add((i, j))
                # 검색어 하나짜리 트렌드 신호는 제목 안에 그 낱말이 통째로 있어야 잇는다
                ri, rj = rows[i], rows[j]
                if ri["kind"] == "trend" or rj["kind"] == "trend":
                    kw, other = (ri, rj) if ri["kind"] == "trend" else (rj, ri)
                    if other["kind"] != "trend" and len(_sq(kw["title"])) >= 2 and _sq(kw["title"]) in _sq(other["title"]):
                        parent[find(i)] = find(j)
                    continue
                if _cos(v, vecs[j]) >= sim:
                    parent[find(i)] = find(j)
    groups: dict[int, list[dict]] = defaultdict(list)
    for i, r in enumerate(rows):
        groups[find(i)].append(r)
    return [g for g in groups.values() if len(g) >= 2]


def cluster_stats(group: list[dict], now: datetime) -> dict:
    outlets = {r["source"] for r in group if r["kind"] == "news"}
    boards = {r["source"] for r in group if r["kind"] == "community"}
    trends = [r for r in group if r["kind"] == "trend"]
    times = [_dt(r.get("published_at") or r.get("seen_at")) for r in group]
    times = [t for t in times if t]
    recent = sum(1 for t in times if now - t <= timedelta(hours=2))
    earlier = sum(1 for t in times if timedelta(hours=2) < now - t <= timedelta(hours=WINDOW_HOURS))
    traffic = max([t.get("metric") or 0 for t in trends] or [0])
    families = sorted({r["kind"] for r in group})
    score = (len(outlets) + 1.5 * len(boards) + (3 + min(3.0, math.log2(1 + traffic / 1000)) if trends else 0)
             + (2 if len(families) >= 2 else 0) + (1 if recent > earlier else 0))
    return {"news_outlets": len(outlets), "boards": len(boards), "board_keys": sorted(boards),
            "trend": ({"keyword": trends[0]["title"], "traffic": traffic} if trends else None),
            "families": families, "recent": recent, "earlier": earlier, "score": round(score, 2)}


def passes_gate(st: dict) -> bool:
    if st["news_outlets"] >= GATE_NEWS_OUTLETS:
        return True
    if st["boards"] >= GATE_MIX_BOARDS and st["news_outlets"] >= GATE_MIX_OUTLETS:
        return True
    return bool(st["trend"]) and st["news_outlets"] >= 2


_JOSA = ("에서는", "에서", "으로", "에게", "까지", "부터", "들이", "들은", "들을", "들의", "들", "은", "는", "이", "가",
         "을", "를", "에", "의", "도", "로", "와", "과", "만")
_STOP = {"속보", "단독", "종합", "영상", "사진", "포토", "오늘", "어제", "근황", "논란", "반응", "그리고", "하지만",
         "이유", "결국", "정말", "진짜", "이번", "지금", "관련", "있다", "없다", "했다", "한다", "된다", "만에", "까지",
         "jpg", "gif", "jpe", "jpeg", "mp4"}


def content_words(title: str) -> set[str]:
    """제목의 내용 낱말 — 조사를 떼고 두 글자 이상만. 형태소 분석 없이 거칠게."""
    out = set()
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", title or ""):
        for j in _JOSA:
            if w.endswith(j) and len(w) - len(j) >= 2:
                w = w[: -len(j)]
                break
        if w not in _STOP and not w[0].isdigit():
            out.add(w.lower())
    return out


def shared_words(a: set[str], b: set[str]) -> set[str]:
    """b 쪽 낱말 가운데 a 와 겹치는 것. '시국선언'과 '시국선언문'처럼 한쪽이 다른 쪽의 앞부분이면 같은 낱말로 본다.
    앞부분 맞춤은 세 글자 이상일 때만 — 두 글자('부산'·'부산슈퍼')로 맞추면 엉뚱한 기사가 붙는다(echo-probe 2026-12-22)."""
    return {y for y in b if any(x == y or (min(len(x), len(y)) >= 3 and (x.startswith(y) or y.startswith(x))) for x in a)}


def echo_groups(recent: list[dict], now: datetime, skip_urls: set[str] = frozenset()) -> list[list[dict]]:
    """방금 커뮤니티에 올라온 글이 지난 이틀 사이 뉴스 제목과 같은 일을 말하면 둘을 한 묶음으로 낸다.

    6시간 문턱(GATE_*)은 '여러 곳에서 동시에' 늘어나는 일만 잡는다. 2026-12-21 '시국선언 해외 유학생 SNS 정지'는
    조선일보가 먼저 쓰고(우리 RSS 에 잡힌 곳은 거기 하나) 19시간 뒤 82쿡에 올라왔다. 나머지 매체(채널A·YTN·위키트리·
    경기일보 등)는 우리 RSS 에 없다. 제목도 '소셜미디어 계정 정지 당해' / 'SNS 줄줄이 정지' 라 bigram 유사도가
    0.19 로 묶이지 않았다. 그래서 커뮤니티 새 글 하나를 기준으로 뉴스 제목과 내용 낱말을 맞춰 본다.
    """
    since = now - timedelta(hours=ECHO_HOURS)
    news = [r for r in recent if r["kind"] == "news" and (_dt(r.get("published_at") or r.get("seen_at")) or now) >= since]
    words = [content_words(r["title"]) for r in news]
    df: Counter = Counter(w for ws in words for w in ws)
    exact: dict[str, set[int]] = defaultdict(set)    # 낱말 → 뉴스 번호
    by_prefix: dict[str, set[int]] = defaultdict(set)  # 낱말의 앞부분(두 글자 이상) → 뉴스 번호
    for i, ws in enumerate(words):
        for w in ws:
            exact[w].add(i)
            for k in range(3, len(w) + 1):
                by_prefix[w[:k]].add(i)
    fresh = [r for r in recent if r["kind"] == "community" and r.get("ai_ok", True)
             and (_dt(r.get("seen_at")) or since) >= now - timedelta(minutes=40)]
    out: list[list[dict]] = []
    used: set[str] = set(skip_urls)
    for c in fresh:
        cands: set[int] = set()
        for x in content_words(c["title"]):
            cands |= exact.get(x, set()) | by_prefix.get(x, set())
            for k in range(3, len(x) + 1):
                cands |= exact.get(x[:k], set())
        cw = content_words(c["title"])
        hits = []
        for i in sorted(cands):
            r = news[i]
            if r["url"] in used:
                continue
            sh = shared_words(cw, words[i])
            if len(sh) >= ECHO_MIN_SHARED and any(df[w] <= ECHO_RARE_DF for w in sh):
                hits.append(r)
        if hits:
            used |= {r["url"] for r in hits}
            out.append([c] + hits)
    return out


def matches_anchors(text: str, anchors: list[str]) -> bool:
    blob = _sq(text)
    return bool(anchors) and all(_sq(a) in blob for a in anchors if a.strip())


def same_issue(anchors_a: list[str], anchors_b: list[str]) -> bool:
    a, b = {_sq(x) for x in anchors_a}, {_sq(x) for x in anchors_b}
    if not a or not b:
        return False
    return a <= b or b <= a or any(x in y or y in x for x in a for y in b if min(len(x), len(y)) >= 3)


def same_articles(a: set[str], b: set[str]) -> bool:
    """근거 기사 묶음이 크게 겹치면 낱말이 달라도 같은 일이다 ('일본·식료품' 과 '일본·소비세')."""
    if not a or not b:
        return False
    shared = len(a & b)
    small = min(len(a), len(b))
    return shared >= min(DUP_MIN, small) and shared / small >= DUP_SHARE


def keep_of(x: dict, y: dict) -> tuple[dict, dict]:
    """중복 둘 중 남길 쪽과 접을 쪽. 보이는 것 > 점수 높았던 것 > 먼저 잡힌 것."""
    def key(i):
        return (not i.get("hidden"), bool(i.get("explain")), i.get("peak_score") or i.get("score") or 0,
                -(_dt(i.get("first_seen_at")) or _now()).timestamp())
    return (x, y) if key(x) >= key(y) else (y, x)


def group_matches(group: list[dict], anchors: list[str], share: float = 0.4) -> bool:
    titles = [r["title"] for r in group if r["kind"] != "trend"]
    if not titles:
        return any(_sq(r["title"]) in "".join(_sq(a) for a in anchors) for r in group)
    return sum(matches_anchors(t, anchors) for t in titles) / len(titles) >= share


def hourly(signals: list[dict], anchors: list[str], now: datetime, hours: int = 24) -> list[dict]:
    """이 이슈 낱말이 든 신호를 시간마다, 출처 종류별로 센다 (화면의 '어디서 퍼졌나')."""
    buckets = [{"h": (now - timedelta(hours=hours - 1 - i)).astimezone(KST).strftime("%Y-%m-%dT%H:00"),
                "news": 0, "community": 0, "trend": 0} for i in range(hours)]
    start = now - timedelta(hours=hours)
    for s in signals:
        if s["kind"] == "wiki" or not matches_anchors(s["title"], anchors):
            continue
        t = _dt(s.get("published_at") or s.get("seen_at"))
        if not t or t < start or t > now + timedelta(minutes=10):
            continue
        idx = min(hours - 1, int((t - start).total_seconds() // 3600))
        buckets[idx][s["kind"]] += 1
    return buckets


def spread(signals: list[dict], articles: list[dict], anchors: list[str]) -> list[dict]:
    """처음 잡힌 순서 — 종류마다 가장 이른 시각과 출처 이름 (커뮤니티는 게시판 이름만)."""
    firsts: dict[str, dict] = {}
    for s in signals:
        if s["kind"] == "wiki" or not matches_anchors(s["title"], anchors):
            continue
        t = _dt(s.get("published_at") or s.get("seen_at"))
        if not t:
            continue
        key = s["kind"]
        if key not in firsts or t < firsts[key]["_t"]:
            firsts[key] = {"_t": t, "kind": key, "source": source_label(s["source"])}
    for a in articles:
        t = _dt(a.get("published_at"))
        if t and ("news" not in firsts or t < firsts["news"]["_t"]):
            firsts["news"] = {"_t": t, "kind": "news", "source": a.get("outlet") or ""}
    out = sorted(firsts.values(), key=lambda x: x["_t"])
    return [{"at": _iso(x["_t"]), "kind": x["kind"], "source": x["source"]} for x in out]


def source_label(source: str) -> str:
    kind, _, key = source.partition(":")
    if kind == "community":
        return BOARDS.get(key, {}).get("name", key)
    if kind == "trend":
        return "구글 트렌드"
    if kind == "wiki":
        return "위키백과"
    return key


def status_for(hours: list[dict], last_seen: datetime, now: datetime) -> str:
    if now - last_seen > timedelta(hours=ACTIVE_HOURS):
        return "past"
    tot = [b["news"] + b["community"] + b["trend"] for b in hours]
    recent, prev = sum(tot[-2:]), sum(tot[-4:-2])
    last6 = sum(tot[-6:])
    if recent >= 3 and recent > prev:
        return "rising"
    if last6 >= 5:
        return "hot"
    return "cooling"


def issue_slug(section: str, anchors: list[str], first_seen: datetime) -> str:
    day = first_seen.astimezone(KST).strftime("%Y%m%d")
    h = hashlib.sha1(("|".join(sorted(_sq(a) for a in anchors)) + day).encode()).hexdigest()[:6]
    return f"{SECTION_SLUG.get(section, 'issue')}-{day}-{h}"


# ── 판정 (Haiku) ─────────────────────────────────────────────────────────────

JUDGE_SYSTEM = """너는 한국 뉴스 데스크다. 같은 시간대에 여러 언론사·커뮤니티에 올라온 제목 묶음을 보고
이것이 지금 화제가 된 한 가지 일인지 판정한다.

- same_event: 대부분의 제목이 같은 일(같은 사건·발표·발언·논란)을 다루면 true. 주제만 비슷하고 서로 다른 일이면 false.
- members: 그 일을 다룬 제목 번호만.
- exclude: 아래에 해당하면 true. 사이트에 싣지 않는다.
  · 일반인(공인이 아닌 사람)의 신상이 중심인 일 · 확인되지 않은 사생활 소문(열애설·불륜설 등 당사자가 인정하지 않은 것)
  · 자살·자해가 중심인 일 · 성범죄 피해 내용이 중심인 일 · 상품 광고·할인 정보 · 게임·만화 속 이야기
  · 지자체·공공기관·기업의 보도자료성 소식(사업 선정, 협약 체결, 행사 개최, 수상)
- section: 신문의 어느 면 기사인지 하나. 정치 = 국내 정치(국회·정당·선거·대통령실·장관 인사·정치인·사법부와 정치권).
  연예 = 가수·배우·방송인·아이돌의 활동과 사생활. 스포츠 = 경기·선수·구단. 운동선수 출신이 아니면 연예인을 스포츠로 두지 않는다.
  지자체·기관 보도자료(사업 선정·협약·행사)는 화제가 아니므로 exclude 를 true 로 둔다.
- title: 처음 보는 사람이 무슨 일인지 알 수 있는 중립적인 제목. 25자 안팎. 평가어·자극적 표현·따옴표 인용 없이 사실만.
- query: 네이버 뉴스에서 이 일만 찾을 검색어. 2~4 낱말.
- anchors: 이 일을 다룬 기사라면 제목이나 요약에 반드시 들어가는 고유한 낱말 1~2개(고유명사·사건 이름).
  흔한 낱말(정부, 논란, 사고, 대통령)은 안 된다. 두 개를 주면 둘 다 들어가야 같은 일로 센다.
"""

JUDGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["same_event", "exclude", "members", "section", "title", "query", "anchors"],
    "properties": {
        "same_event": {"type": "boolean"},
        "exclude": {"type": "boolean"},
        "members": {"type": "array", "items": {"type": "integer"}},
        "section": {"type": "string", "enum": SECTIONS},
        "title": {"type": "string"},
        "query": {"type": "string"},
        "anchors": {"type": "array", "items": {"type": "string"}},
    },
}

_GENERIC = {"정부", "논란", "사고", "사건", "발표", "한국", "국내", "정책", "대통령", "기업", "시장", "의혹", "속보",
            "오늘", "뉴스", "이슈", "근황", "반응", "영상", "사진"}


def clean_judgement(raw: dict, n: int) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("same_event"):
        return None
    anchors = [a.strip() for a in (raw.get("anchors") or []) if isinstance(a, str) and a.strip()]
    anchors = [a for a in anchors if a not in _GENERIC and len(_sq(a)) >= 2][:2]
    members = sorted({m for m in (raw.get("members") or []) if isinstance(m, int) and 0 <= m < n})
    title = re.sub(r"[\"'“”‘’]", "", (raw.get("title") or "")).strip()
    query = (raw.get("query") or "").strip()
    section = raw.get("section") if raw.get("section") in SECTIONS else ""
    if not (anchors and members and title and query and section):
        return None
    return {"title": title[:60], "query": query[:40], "anchors": anchors, "members": members,
            "section": section, "exclude": bool(raw.get("exclude"))}


# ── 설명 (Sonnet) 과 확인 (Haiku) ────────────────────────────────────────────

EXPLAIN_SYSTEM = """너는 한국 신문 기자다. 지금 갑자기 화제가 된 일 하나에 대한 기사 목록(번호·보도 시각·매체·제목·요약)을 받아,
처음 보는 사람이 한 번 읽고 "아, 이런 일이 있었구나" 하고 바로 알 수 있는 짧은 기사로 다시 쓴다.
기사는 위에서 아래로 한 흐름으로 읽힌다: 지금 무슨 일 → 누가 뭐라고 했나 → 어떻게 여기까지 왔나 → 다음.

## 칸
- headline: 지금 가장 새로운 전개를 한 줄로, 30자 안팎. 중립. 평가어·자극적 표현 없이.
- summary: 공유 카드에 들어갈 한 문장, 60자 안팎. headline 과 같은 일.
- what: 첫 문단 2~3문장. headline 이 말하는 '가장 새로운 전개'를 먼저 쓴다(누가·언제·어디서·무엇을).
  배경을 첫 문단에 먼저 쓰지 않는다. 예: 제목이 어떤 사람의 발언이면 첫 문장은 그 발언이다.
  둘째·셋째 문장은 그 전개가 왜 눈길을 끄는지 기사에 나온 만큼만(앞선 화제를 한 문장으로 잇는 정도).
- quotes: 핵심 발언 0~2개. 기사 제목·요약에 큰따옴표로 실린 말을 글자 그대로 옮긴다(띄어쓰기·말줄임 포함, 고치지 않는다).
  speaker 는 말한 사람(기사에 나온 이름·직함), context 는 어디서 한 말인지 짧게(기사에 나온 것만, 없으면 빈 칸).
  일반인의 말, 피해자의 말은 넣지 않는다. 기사에 따옴표로 실린 말이 없으면 비운다.
  quotes 에 넣은 말은 what 에서 글자 그대로 되풀이하지 않는다. what 에는 누가 무엇을 두고 어떤 취지로 말했는지만 쓰고,
  말 그대로는 quotes 가 보여 준다(같은 말이 두 번 나오면 읽는 흐름이 끊긴다).
- why: 배경과 경과 2~4문장. 처음 일이 어떻게 시작됐고 어떻게 커졌는지 오래된 일부터 순서대로.
  첫 문단과 같은 말을 되풀이하지 않는다.
- trail: 시작부터 지금까지 흐름이 바뀐 순간 2~6개. ref 는 그 순간을 가장 먼저 보도한 기사 번호. 시간 순서.
- next: 기사에 나온 앞으로의 일정·절차·예고만 0~2문장. 기사에 없으면 비운다. 추측 금지.
- unclear: 아직 확인되지 않았거나 기사끼리 말이 다른 점 0~2개. 없으면 비운다.
- question: 다 읽은 독자에게 의견을 묻는 질문 하나와 고를 보기 2~3개.
  기사에 나온 실제 쟁점(엇갈리는 시각·논쟁)을 묻는다. 어느 쪽으로도 기울지 않게, 보기는 서로 대칭으로 짧게(15자 안팎).
  사람의 인격·외모·사생활을 평가하게 하거나, 사망·재난·범죄 피해·질병을 다루는 일이면 text 를 빈 칸, choices 를 빈 배열로 둔다.

## 근거
- what·why·next 의 모든 문장, quotes 의 모든 인용에 cites(근거 기사 번호)를 단다. 그 기사 제목·요약에 실제로 있는 내용만 쓴다.
- 여러 기사가 같은 말을 하면 번호를 모두 단다.
- 기사에 없는 숫자·날짜·이름·원인을 지어내지 않는다. 날짜는 기사에 나온 것만.
- 주장은 누구의 주장인지 밝힌다("~라고 밝혔다", "~라는 주장이 나왔다"). 혐의는 혐의로.
- 일반인의 이름·신상은 쓰지 않는다.

## 문장
- 사람이 쓴 신문 문장처럼 짧고 분명하게, 문장끼리 이어지게. "충격", "경악", "역대급", "난리" 같은 말 금지.
- "~하는 상황이다", "~로 보인다" 남발 금지. 기사 요약을 이어 붙이지 말고 다시 써라.
"""

_SENT = {"type": "object", "additionalProperties": False, "required": ["text", "cites"],
         "properties": {"text": {"type": "string"}, "cites": {"type": "array", "items": {"type": "integer"}}}}
EXPLAIN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "summary", "what", "quotes", "why", "trail", "next", "unclear", "question"],
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "what": {"type": "array", "items": _SENT},
        "quotes": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                               "required": ["speaker", "quote", "context", "cites"],
                                               "properties": {"speaker": {"type": "string"}, "quote": {"type": "string"},
                                                              "context": {"type": "string"},
                                                              "cites": {"type": "array", "items": {"type": "integer"}}}}},
        "why": {"type": "array", "items": _SENT},
        "trail": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                              "required": ["ref", "text"],
                                              "properties": {"ref": {"type": "integer"}, "text": {"type": "string"}}}},
        "next": {"type": "array", "items": _SENT},
        "unclear": {"type": "array", "items": {"type": "string"}},
        "question": {"type": "object", "additionalProperties": False, "required": ["text", "choices"],
                     "properties": {"text": {"type": "string"},
                                    "choices": {"type": "array", "items": {"type": "string"}}}},
    },
}

# 질문·투표를 붙이지 않는 갈래 — 다친 사람·죽은 사람이 있을 수 있다
NO_QUESTION_SECTIONS = {"재난·사고"}

VERIFY_SYSTEM = """너는 팩트체커다. 문장마다 함께 준 근거 기사(제목·요약)가 그 문장을 뒷받침하는지 판정한다.
- yes: 근거 기사에 그 내용이 분명히 있다.
- partial: 큰 줄기는 맞지만 근거에 없는 세부(숫자·날짜·이름·원인)가 덧붙었다.
- no: 근거 기사에 없거나 다른 말을 한다.
근거 기사에 없는 것은 사실이더라도 yes 가 아니다."""

VERIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdicts"],
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "verdict"],
        "properties": {"id": {"type": "integer"}, "verdict": {"type": "string", "enum": ["yes", "partial", "no"]}}}}},
}

_BAD_WORDS = re.compile(r"충격|경악|역대급|난리|참사급|미쳤|헐|대박")


def pick_articles(articles: list[dict], limit: int = MAX_EXPLAIN_ARTICLES) -> list[dict]:
    """처음 보도(어떻게 시작됐나)와 최근 보도(지금 어디까지)를 고루. 한 매체가 다 차지하지 않게."""
    rows = sorted(articles, key=lambda a: a["published_at"])
    if len(rows) <= limit:
        return rows
    head, tail = rows[: limit // 2], rows[-(limit // 3):]
    picked = {a["url"] for a in head + tail}
    per: Counter = Counter(a.get("outlet") for a in head + tail)
    middle = []
    for a in rows:
        if a["url"] in picked or per[a.get("outlet")] >= 3:
            continue
        middle.append(a)
        per[a.get("outlet")] += 1
    need = limit - len(head) - len(tail)
    step = max(1, len(middle) // max(1, need))
    mid = middle[::step][:need]
    return sorted(head + mid + tail, key=lambda a: a["published_at"])


def article_lines(rows: list[dict]) -> str:
    out = []
    for i, a in enumerate(rows, 1):
        t = _dt(a["published_at"]).astimezone(KST).strftime("%m-%d %H:%M")
        out.append(f"[{i}] {t} · {a.get('outlet') or ''} · {a['title']}\n    {(a.get('summary') or '')[:220]}")
    return "\n".join(out)


def _flat(t: str) -> str:
    """인용 대조용 — 띄어쓰기·따옴표·문장부호 차이는 무시한다."""
    return re.sub(r"[\s\"'“”‘’`.,·…~!?()\[\]-]", "", unescape(t or ""))


def check_quote(q: dict, rows: list[dict]) -> dict | None:
    """인용은 근거 기사 제목·요약에 글자 그대로 있어야 하고, 말한 사람 이름도 그 기사에 있어야 한다."""
    n = len(rows)
    quote = re.sub(r"\s+", " ", (q.get("quote") or "")).strip().strip("\"“”'‘’ ")
    speaker = re.sub(r"\s+", " ", (q.get("speaker") or "")).strip()
    cites = sorted({c for c in q.get("cites") or [] if isinstance(c, int) and 1 <= c <= n})
    if len(_flat(quote)) < 6 or not speaker or not cites or _BAD_WORDS.search(quote):
        return None
    hits = [c for c in cites if _flat(quote) in _flat(rows[c - 1]["title"] + " " + (rows[c - 1].get("summary") or ""))]
    if not hits:
        return None
    name = speaker.split()[0]
    if not any(name in rows[c - 1]["title"] + (rows[c - 1].get("summary") or "") for c in hits):
        return None
    return {"speaker": speaker[:40], "quote": quote[:220], "context": (q.get("context") or "").strip()[:60],
            "cites": hits, "outlets": len({rows[c - 1].get("outlet") for c in hits})}


def clean_question(q: dict | None, section: str | None = None) -> dict | None:
    if not isinstance(q, dict) or section in NO_QUESTION_SECTIONS:
        return None
    text = re.sub(r"\s+", " ", (q.get("text") or "")).strip()
    choices = [re.sub(r"\s+", " ", c).strip()[:30] for c in (q.get("choices") or []) if isinstance(c, str) and c.strip()]
    choices = list(dict.fromkeys(choices))[:3]
    if not (8 <= len(text) <= 80) or len(choices) < 2 or _BAD_WORDS.search(text + " ".join(choices)):
        return None
    return {"text": text, "choices": choices}


def validate_explain(raw: dict, rows: list[dict]) -> tuple[dict | None, list[str]]:
    """번호·날짜·표현을 기계로 먼저 거른다. 걸린 문장은 버리고 이유를 남긴다."""
    from storyline_flow import allowed_dates, ungrounded_text_dates
    problems: list[str] = []
    if not isinstance(raw, dict):
        return None, ["형식"]
    n = len(rows)
    for r in rows:
        r["_date"] = _dt(r["published_at"]).astimezone(KST).date()

    def keep(sent: dict, where: str) -> dict | None:
        text = re.sub(r"\s+", " ", (sent.get("text") or "")).strip()
        cites = sorted({c for c in sent.get("cites") or [] if isinstance(c, int) and 1 <= c <= n})
        if not text or not cites:
            problems.append(f"{where}: 근거 번호 없음")
            return None
        if _BAD_WORDS.search(text):
            problems.append(f"{where}: 평가어")
            return None
        cited = [rows[c - 1] for c in cites]
        bad = ungrounded_text_dates(text, cited, allowed_dates(cited))
        if bad:
            problems.append(f"{where}: 근거 없는 날짜 {bad}")
            return None
        outlets = len({r.get("outlet") for r in cited})
        return {"text": text[:300], "cites": cites, "outlets": outlets}

    out: dict = {"headline": re.sub(r"[\"“”]", "", (raw.get("headline") or "")).strip()[:60],
                 "summary": (raw.get("summary") or "").strip()[:120]}
    for key, cap in (("what", 3), ("why", 4), ("next", 2)):
        out[key] = [s for s in (keep(x, key) for x in (raw.get(key) or [])[:cap]) if s]
    trail = []
    for t in (raw.get("trail") or [])[:6]:
        ref = t.get("ref")
        text = re.sub(r"\s+", " ", (t.get("text") or "")).strip()
        if isinstance(ref, int) and 1 <= ref <= n and text and not _BAD_WORDS.search(text):
            if ungrounded_text_dates(text, [rows[ref - 1]], allowed_dates([rows[ref - 1]])):
                problems.append("trail: 근거 없는 날짜")
                continue
            trail.append({"ref": ref, "text": text[:200], "at": rows[ref - 1]["published_at"]})
    out["trail"] = sorted(trail, key=lambda x: x["at"])
    out["unclear"] = [u.strip()[:200] for u in (raw.get("unclear") or [])[:2] if isinstance(u, str) and u.strip()]
    quotes = []
    for q in (raw.get("quotes") or [])[:3]:
        cq = check_quote(q, rows) if isinstance(q, dict) else None
        if cq:
            quotes.append(cq)
        else:
            problems.append("quotes: 기사에 그대로 없는 인용")
    out["quotes"] = quotes[:2]
    out["question"] = clean_question(raw.get("question"))
    if not out["headline"] or _BAD_WORDS.search(out["headline"]) or not out["what"]:
        return None, problems + ["제목 또는 무슨 일 없음"]
    return out, problems


def apply_verdicts(ex: dict, verdicts: dict[int, str]) -> tuple[dict, int, int]:
    """확인 결과 no 인 문장은 버린다. partial 은 '무슨 일' 에서만 버린다(첫 문단은 단단해야 한다)."""
    kept = dropped = 0
    sid = 0
    for key in ("what", "why", "next"):
        keep = []
        for s in ex[key]:
            v = verdicts.get(sid, "yes")
            sid += 1
            if v == "no" or (v == "partial" and key == "what"):
                dropped += 1
                continue
            s["check"] = v
            keep.append(s)
            kept += 1
        ex[key] = keep
    return ex, kept, dropped


def _n_sentences(ex: dict) -> int:
    return sum(len(ex[k]) for k in ("what", "why", "next"))


def sentences_for_check(ex: dict, rows: list[dict]) -> str:
    """문장마다 근거를 붙인다. 제목·한 줄 요약도 '무슨 일' 근거와 맞춰 본다 (공유 카드에 그대로 나간다)."""
    lines, sid = [], 0

    def src(cites):
        return " / ".join(f"[{c}] {rows[c - 1]['title']} — {(rows[c - 1].get('summary') or '')[:200]}" for c in cites)

    for key in ("what", "why", "next"):
        for s in ex[key]:
            lines.append(f"문장 {sid}: {s['text']}\n  근거: {src(s['cites'])}")
            sid += 1
    base = sorted({c for s in ex["what"] for c in s["cites"]})[:8]
    lines.append(f"문장 {sid}: {ex['headline']}\n  근거: {src(base)}")
    if ex.get("summary"):
        lines.append(f"문장 {sid + 1}: {ex['summary']}\n  근거: {src(base)}")
    return "\n".join(lines)


def apply_title_verdicts(ex: dict, verdicts: dict[int, str], n: int, fallback: str) -> dict:
    """제목이나 요약이 근거와 다르면(누가 무엇을 했는지 바뀌는 식) 판정 제목·첫 문장으로 바꾼다."""
    if verdicts.get(n, "yes") != "yes":
        ex["headline"] = fallback
    if ex.get("summary") and verdicts.get(n + 1, "yes") != "yes":
        ex["summary"] = ""
    return ex


# ── 모델 호출 ────────────────────────────────────────────────────────────────

USAGE: dict[str, list[int]] = defaultdict(lambda: [0, 0])


def _count(model: str, resp) -> None:
    u = getattr(resp, "usage", None)
    if u:
        USAGE[model][0] += (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
        USAGE[model][1] += getattr(u, "output_tokens", 0) or 0


def cost_usd() -> float:
    from model_caps import PRICES
    return round(sum(PRICES.get(m, (2.0, 10.0))[0] * i / 1e6 + PRICES.get(m, (2.0, 10.0))[1] * o / 1e6
                     for m, (i, o) in USAGE.items()), 4)


def _ask(model: str, system: str, prompt: str, schema: dict, max_tokens: int, think: bool = False) -> dict | None:
    from model_caps import FAST_MODEL, QUALITY_FALLBACK_MODEL, cached_system, is_refusal, json_output, no_thinking_kwargs, text_of
    from storyline_flow import _get_client
    models = [model] + ([QUALITY_FALLBACK_MODEL] if model != FAST_MODEL else [])
    for m in models:
        try:
            kwargs = {} if think else no_thinking_kwargs(m)
            fmt = json_output(schema)
            if think:
                fmt = {**fmt, "effort": "low"}
            with _get_client().messages.stream(model=m, max_tokens=max_tokens, system=cached_system(system),
                                               messages=[{"role": "user", "content": prompt}],
                                               output_config=fmt, **kwargs) as stream:
                resp = stream.get_final_message()
            _count(m, resp)
            if is_refusal(resp):
                continue
            raw = text_of(resp)
            s, e = raw.find("{"), raw.rfind("}")
            return json.loads(raw[s:e + 1] if 0 <= s < e else raw)
        except Exception as ex:  # noqa: BLE001 — 한 이슈만 건너뛴다
            print(f"  [radar] {m} 호출 실패: {str(ex)[:140]}")
    return None


JUDGE_ANSWERED = False   # 마지막 judge() 가 모델 답을 받았는지 (한도·오류로 못 받으면 False)


def judge(titles: list[str]) -> dict | None:
    global JUDGE_ANSWERED
    from model_caps import FAST_MODEL
    lines = "\n".join(f"[{i}] {t}" for i, t in enumerate(titles[:60]))
    raw = _ask(FAST_MODEL, JUDGE_SYSTEM, f"제목 {min(len(titles), 60)}개\n{lines}", JUDGE_SCHEMA, 1200)
    JUDGE_ANSWERED = raw is not None
    return clean_judgement(raw, min(len(titles), 60)) if raw else None


def explain(title: str, articles: list[dict], section: str | None = None,
            old: dict | None = None) -> tuple[dict | None, list[dict], dict]:
    from model_caps import FAST_MODEL, QUALITY_MODEL
    rows = pick_articles(articles)
    newest = [i for i, a in enumerate(rows, 1)][-6:]
    prompt = (f"화제: {title}\n지금(한국 시각): {_now().astimezone(KST).strftime('%Y-%m-%d %H:%M')}\n"
              f"가장 최근 보도: {', '.join(f'[{i}]' for i in newest)} — 첫 문단은 이 보도들이 전하는 새 전개부터.\n\n"
              f"기사 {len(rows)}건 (오래된 순)\n{article_lines(rows)}")
    raw = _ask(QUALITY_MODEL, EXPLAIN_SYSTEM, prompt, EXPLAIN_SCHEMA, 6000, think=True)
    ex, problems = validate_explain(raw, rows) if raw else (None, ["호출 실패"])
    info = {"problems": problems[:8]}
    if not ex:
        return None, rows, info
    check = _ask(FAST_MODEL, VERIFY_SYSTEM, sentences_for_check(ex, rows), VERIFY_SCHEMA, 1500)
    verdicts = {v["id"]: v["verdict"] for v in (check or {}).get("verdicts", []) if isinstance(v, dict)}
    if not check:
        info["problems"].append("확인 호출 실패 — 싣지 않음")
        return None, rows, info
    n = _n_sentences(ex)
    ex = apply_title_verdicts(ex, verdicts, n, title)
    ex, kept, dropped = apply_verdicts(ex, verdicts)
    if not ex["summary"] and ex["what"]:
        ex["summary"] = ex["what"][0]["text"][:120]
    # 투표가 쌓인 질문은 다시 써도 바꾸지 않는다(보기가 바뀌면 표가 엉킨다)
    ex["question"] = (old or {}).get("question") or (ex.get("question") if section not in NO_QUESTION_SECTIONS else None)
    ex["checked"] = {"kept": kept, "dropped": dropped}
    ex["model"] = QUALITY_MODEL
    ex["version"] = VERSION
    if not ex["what"]:
        info["problems"].append("확인 뒤 남은 '무슨 일' 없음")
        return None, rows, info
    return ex, rows, info


# ── 수집 (네트워크) ──────────────────────────────────────────────────────────

def _robots_ok(url: str, cache: dict) -> bool:
    from urllib import robotparser
    from urllib.parse import urlparse

    import httpx
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in cache:
        rp = robotparser.RobotFileParser()
        try:
            r = httpx.get(base + "/robots.txt", headers={"User-Agent": UA}, timeout=15, follow_redirects=True)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except Exception:  # noqa: BLE001 — robots 를 못 읽으면 읽지 않는다
            rp.parse(["User-agent: *", "Disallow: /"])
        cache[base] = rp
    return cache[base].can_fetch("minnat-radar", url) and cache[base].can_fetch("*", url)


def fetch_boards() -> list[dict]:
    import httpx
    out, robots = [], {}
    for key, cfg in BOARDS.items():
        if not _robots_ok(cfg["url"], robots):
            print(f"  [radar] {cfg['name']}: robots 가 막아 건너뜀")
            continue
        try:
            r = httpx.get(cfg["url"], headers={"User-Agent": UA, "Accept-Language": "ko-KR"}, timeout=20,
                          follow_redirects=True)
            html = r.content.decode(cfg.get("encoding") or r.encoding or "utf-8", errors="replace")
            rows = parse_board(key, html) if r.status_code == 200 else []
            print(f"  [radar] {cfg['name']}: {r.status_code} 글 {len(rows)}")
            out += rows
        except Exception as e:  # noqa: BLE001
            print(f"  [radar] {cfg['name']} 실패: {str(e)[:100]}")
        time.sleep(DELAY_SEC)
    return out


def fetch_trends() -> list[dict]:
    import httpx
    try:
        if not _robots_ok(TRENDS_URL, {}):
            return []
        r = httpx.get(TRENDS_URL, headers={"User-Agent": UA}, timeout=20)
        return parse_trends(r.text) if r.status_code == 200 else []
    except Exception as e:  # noqa: BLE001
        print(f"  [radar] 트렌드 실패: {str(e)[:100]}")
        return []


def fetch_wiki() -> list[dict]:
    import httpx
    day = (_now().astimezone(KST) - timedelta(days=1)).date()
    url = (f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/ko.wikipedia/all-access/"
           f"{day.year}/{day.month:02d}/{day.day:02d}")
    try:
        r = httpx.get(url, headers={"User-Agent": UA}, timeout=20)
        return parse_wiki_top(r.json(), day) if r.status_code == 200 else []
    except Exception as e:  # noqa: BLE001
        print(f"  [radar] 위키 실패: {str(e)[:100]}")
        return []


def fetch_news() -> list[dict]:
    from big_stories import FEEDS, fetch_feed
    out = []
    for f in FEEDS:
        try:
            for a in fetch_feed(f):
                out.append({"source": f"news:{a['outlet']}", "kind": "news", "title": a["title"], "url": a["url"],
                            "metric": None, "ai_ok": True, "published_at": a["published_at"]})
        except Exception as e:  # noqa: BLE001
            print(f"  [radar] {f['name']} 실패: {str(e)[:80]}")
    return out


def collect_signals() -> tuple[list[dict], Counter]:
    trends = fetch_trends()
    rows = fetch_news() + fetch_boards() + fetch_wiki()
    for t in trends:
        rows += t.pop("news", [])
        rows.append(t)
    uniq: dict[tuple[str, str], dict] = {}
    for r in rows:
        uniq.setdefault((r["source"], r["url"]), r)
    rows = list(uniq.values())
    return rows, Counter(r["kind"] for r in rows)


def search_articles(query: str, anchors: list[str], now: datetime) -> list[dict]:
    from big_stories import naver_search, relevant
    start = (now - timedelta(hours=SEARCH_HOURS)).astimezone(KST).date()
    found = naver_search(query, start, pages=3)
    cutoff = now - timedelta(hours=SEARCH_HOURS)
    out = [a for a in found if relevant(a, anchors) and (_dt(a["published_at"]) or now) >= cutoff]
    return sorted(out, key=lambda a: a["published_at"])


def evidence(articles: list[dict]) -> dict:
    from big_stories import major_outlets
    major = major_outlets()
    outlets = {a.get("outlet") for a in articles if a.get("outlet")}
    return {"articles": len(articles), "outlets": len(outlets), "major_outlets": len(outlets & major)}


def publishable(ev: dict, echo: bool = False) -> bool:
    if echo:
        return ev["articles"] >= ECHO_PUBLISH_ARTICLES and ev["outlets"] >= ECHO_PUBLISH_OUTLETS
    return ev["articles"] >= PUBLISH_MIN_ARTICLES and ev["outlets"] >= PUBLISH_MIN_OUTLETS


# ── DB ───────────────────────────────────────────────────────────────────────

def _client():
    from db import get_client
    return get_client()


def save_signals(client, rows: list[dict]) -> None:
    now = _iso(_now())
    payload = [{k: r.get(k) for k in ("source", "kind", "title", "url", "metric", "ai_ok", "published_at")} | {"seen_at": now}
               for r in rows]
    for i in range(0, len(payload), 300):
        client.table("radar_signals").upsert(payload[i:i + 300], on_conflict="source,url", ignore_duplicates=True).execute()
    cutoff = _iso(_now() - timedelta(days=KEEP_SIGNAL_DAYS))
    client.table("radar_signals").delete().lt("seen_at", cutoff).execute()


def load_signals(client, hours: int) -> list[dict]:
    from db import fetch_all
    since = _iso(_now() - timedelta(hours=hours))
    rows = fetch_all(lambda a, b: client.table("radar_signals")
                     .select("source, kind, title, url, metric, ai_ok, published_at, seen_at")
                     .gte("seen_at", since).order("id").range(a, b).execute().data)
    # 더 이상 읽지 않는 게시판(예전에 받아 둔 것)은 감지·표시에 쓰지 않는다
    return [r for r in rows if r["kind"] != "community" or r["source"].split(":", 1)[-1] in BOARDS]


def active_issues(client) -> list[dict]:
    since = _iso(_now() - timedelta(hours=ACTIVE_HOURS + 24))
    rows = client.table("radar_issues").select("*").gte("last_seen_at", since).limit(300).execute().data or []
    return [r for r in rows if r.get("hidden_reason") != "merged"]


def issue_urls(client, ids: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for i in range(0, len(ids), 50):
        rows = (client.table("radar_issue_articles").select("issue_id,url").in_("issue_id", ids[i:i + 50])
                .limit(5000).execute().data or [])
        for r in rows:
            out[r["issue_id"]].add(r["url"])
    return out


def merge_issue(client, keep: dict, drop: dict, apply: bool) -> None:
    """같은 일로 두 번 잡힌 이슈를 하나로 접는다. 사이트는 signals.merged_into 를 보고 옛 주소를 남긴 쪽으로 넘긴다."""
    print(f"  [radar] 합침: {drop['title']} → {keep['title']}")
    if not apply:
        return
    sig = {**(drop.get("signals") or {}), "merged_into": keep["slug"]}
    client.table("radar_issues").update({"hidden": True, "hidden_reason": "merged", "signals": sig,
                                         "updated_at": _iso(_now())}).eq("id", drop["id"]).execute()


def dedupe(client, apply: bool) -> int:
    """활성 이슈끼리 근거 기사가 크게 겹치면 하나로 접는다. 매 실행 끝에 돈다."""
    issues = [i for i in active_issues(client) if i.get("status") != "past"]
    urls = issue_urls(client, [i["id"] for i in issues])
    gone: set[str] = set()
    merged = 0
    for a_i, a in enumerate(issues):
        for b in issues[a_i + 1:]:
            if a["id"] in gone or b["id"] in gone:
                continue
            if same_articles(urls.get(a["id"], set()), urls.get(b["id"], set())):
                keep, drop = keep_of(a, b)
                merge_issue(client, keep, drop, apply)
                gone.add(drop["id"])
                merged += 1
    return merged


def echo_explains_today(client) -> int:
    since = _iso(_now().astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0))
    rows = (client.table("radar_issues").select("id").gte("explained_at", since).eq("signals->>via", "echo")
            .limit(1000).execute().data or [])
    return len(rows)


def explains_today(client) -> int:
    since = _iso(_now().astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0))
    rows = client.table("radar_issues").select("explained_at").gte("explained_at", since).limit(1000).execute().data or []
    return len(rows)


def related_pages(client, anchors: list[str]) -> dict:
    out: dict = {}
    try:
        for a in anchors[:1]:
            st = client.table("storylines").select("slug, title").eq("hidden", False).ilike("title", f"%{a}%") \
                .order("updated_at", desc=True).limit(1).execute().data
            if st:
                out["story"] = st[0]
            bg = client.table("big_stories").select("slug, title").eq("hidden", False).ilike("title", f"%{a}%") \
                .limit(1).execute().data
            if bg:
                out["big"] = bg[0]
    except Exception as e:  # noqa: BLE001
        print(f"  [radar] 관련 사안 찾기 실패: {str(e)[:80]}")
    return out


def save_articles(client, issue_id: str, rows: list[dict]) -> None:
    payload = [{"issue_id": issue_id, "ref": i, "url": a["url"], "title": a["title"][:300],
                "outlet": a.get("outlet"), "published_at": a["published_at"]} for i, a in enumerate(rows, 1)]
    client.table("radar_issue_articles").delete().eq("issue_id", issue_id).execute()
    for i in range(0, len(payload), 200):
        client.table("radar_issue_articles").insert(payload[i:i + 200]).execute()


# ── 실행 ─────────────────────────────────────────────────────────────────────

def needs_explain(issue: dict, n_articles: int, now: datetime, budget_left: int) -> bool:
    if budget_left <= 0:
        return False
    if not issue.get("explain"):
        return True
    if (issue["explain"].get("version") or 1) < VERSION:
        return True
    last = _dt(issue.get("explained_at"))
    prev_n = (issue.get("signals") or {}).get("explained_articles") or 0
    if last and now - last < timedelta(hours=REEXPLAIN_MIN_HOURS):
        return False
    if issue.get("explain_count", 0) >= EXPLAIN_PER_ISSUE_DAY and last and \
            last.astimezone(KST).date() == now.astimezone(KST).date():
        return False
    return n_articles >= max(prev_n + 3, prev_n * REEXPLAIN_GROWTH)


def run(apply: bool) -> int:
    started = _now()
    client = _client()
    signals_new, by_kind = collect_signals()
    print(f"[radar] 신호 {dict(by_kind)}")
    if apply:
        save_signals(client, signals_new)
        recent = load_signals(client, max(30, ECHO_HOURS))
    else:
        recent = [r | {"seen_at": _iso(started)} for r in signals_new]
    window = [r for r in recent if (_dt(r.get("published_at") or r.get("seen_at")) or started)
              >= started - timedelta(hours=WINDOW_HOURS)
              or (r["kind"] == "community" and _dt(r.get("seen_at")) >= started - timedelta(minutes=40))]
    groups = cluster_signals(window)
    stats = [(g, cluster_stats(g, started)) for g in groups]
    stats = [(g, s) for g, s in stats if passes_gate(s)]
    stats.sort(key=lambda x: -x[1]["score"])
    print(f"[radar] 묶음 {len(groups)} · 문턱 넘음 {len(stats)}")

    issues = active_issues(client)
    touched: dict[str, dict] = {}
    fresh: list[tuple[list[dict], dict]] = []
    for g, st in stats:
        hit = next((i for i in issues if group_matches(g, i["anchors"])), None)
        if hit:
            touched[hit["id"]] = hit
        else:
            fresh.append((g, st))

    # 메아리: 문턱을 못 넘은 일 가운데 커뮤니티 새 글이 이틀 안 뉴스와 같은 일을 말하는 것
    echoes: list[tuple[list[dict], dict]] = []
    seen_echo = echo_urls_seen(client) if apply else set()
    for g in echo_groups(recent, started, seen_echo):
        hit = next((i for i in issues if group_matches(g, i["anchors"])), None)
        if hit:
            touched.setdefault(hit["id"], hit)
            continue
        st = cluster_stats(g, started) | {"via": "echo"}
        echoes.append((g, st))

    counts = {"signals": dict(by_kind), "clusters": len(groups), "candidates": len(stats), "new": 0, "updated": 0,
              "explained": 0, "held": 0, "echo": len(echoes), "echo_urls": []}
    judged: list[dict] = []
    for g, st in fresh[:JUDGE_PER_RUN] + echoes[:ECHO_JUDGE_PER_RUN]:
        ai_rows = [r for r in g if r["ai_ok"] and r["kind"] != "trend"]
        if len(ai_rows) < 2:
            continue
        titles = [r["title"] for r in ai_rows]
        if st["trend"]:
            titles = [f"(검색어) {st['trend']['keyword']}"] + titles
        j = judge(titles)
        # 판정을 실제로 받은 메아리만 '이미 물어봄'으로 적는다. 비용 한도로 호출이 막히면 다음 실행에 다시 묻는다
        # (2026-12-22 첫 실행: 한도 초과로 5개 모두 실패했는데 8건이 '판정함'으로 적혀 이틀간 막힐 뻔했다)
        if st.get("via") == "echo" and JUDGE_ANSWERED:
            counts["echo_urls"] += [r["url"] for r in g if r["kind"] == "news"]
        if not j:
            continue
        if j["exclude"]:
            print(f"  [radar] 뺌: {j['title']}")
            continue
        if any(same_issue(j["anchors"], x["anchors"]) for x in judged) or \
                any(same_issue(j["anchors"], i["anchors"]) for i in issues):
            match = next((i for i in issues if same_issue(j["anchors"], i["anchors"])), None)
            if match:
                touched[match["id"]] = match
            continue
        j["stats"] = st
        judged.append(j)

    budget = EXPLAIN_DAILY_CAP - (explains_today(client) if apply else 0)
    echo_budget = ECHO_EXPLAIN_DAILY_CAP - (echo_explains_today(client) if apply else 0)
    now = _now()

    def refresh(issue: dict, st: dict | None, arts: list[dict] | None = None) -> None:
        nonlocal budget, echo_budget
        if arts is None:
            arts = search_articles(issue["query"], issue["anchors"], now)
        ev = evidence(arts)
        hrs = hourly(recent, issue["anchors"], now)
        last_art = _dt(arts[-1]["published_at"]) if arts else None
        last_sig = max([_dt(b["h"] + ":00+09:00") for b in hrs if b["news"] + b["community"] + b["trend"]] or [None],
                       key=lambda x: x or datetime.min.replace(tzinfo=timezone.utc))
        last_seen = max([t for t in (last_art, last_sig, _dt(issue.get("last_seen_at"))) if t] or [now])
        status = status_for(hrs, last_seen, now)
        wiki = next((s for s in recent if s["kind"] == "wiki" and any(_sq(a) == _sq(s["title"]) for a in issue["anchors"])), None)
        boards = sorted({source_label(s["source"]) for s in recent
                         if s["kind"] == "community" and matches_anchors(s["title"], issue["anchors"])})
        old_sig = issue.get("signals") or {}
        sig = {**old_sig, **ev, "hourly": hrs, "spread": spread(recent, arts, issue["anchors"]),
               "boards": len(boards), "board_names": boards,
               "news_outlets": (st or old_sig).get("news_outlets", 0),
               "trend": (st or {}).get("trend") or old_sig.get("trend"),
               "families": sorted({k for b in hrs for k in ("news", "community", "trend") if b[k]}),
               "wiki": ({"title": wiki["title"], "views": wiki["metric"]} if wiki else old_sig.get("wiki"))}
        score = round((st or {}).get("score") or 0.0, 2) if st else round(0.5 * (issue.get("score") or 0), 2)
        upd = {"signals": sig, "status": status, "last_seen_at": _iso(last_seen), "score": score,
               "updated_at": _iso(now)}
        # '처음 잡힘' 은 이 일의 낱말이 든 첫 신호·기사 시각이다. 묶음에 섞여 든 다른 제목의 시각이 아니라.
        firsts = [_dt(x["at"]) for x in sig["spread"] if x.get("at")]
        if firsts:
            upd["first_seen_at"] = _iso(min(firsts))
        if score > (issue.get("peak_score") or 0):
            upd |= {"peak_score": score, "peak_at": _iso(now)}
        via_echo = (st or old_sig).get("via") == "echo"
        if not publishable(ev, echo=via_echo):
            upd |= {"hidden": True, "hidden_reason": "thin"} if not issue.get("explain") else {}
            print(f"  [radar] 근거 부족 ({ev['articles']}건 {ev['outlets']}곳): {issue['title']}")
            counts["held"] += 1
        elif needs_explain(issue, ev["articles"], now, min(budget, echo_budget) if via_echo else budget):
            ex, rows, info = explain(issue["title"], arts, issue.get("section"), issue.get("explain"))
            budget -= 1
            echo_budget -= 1 if via_echo else 0
            counts["explained"] += 1
            if ex:
                sig["explained_articles"] = ev["articles"]
                upd |= {"explain": ex, "explained_at": _iso(now), "title": ex["headline"] or issue["title"],
                        "explain_count": (issue.get("explain_count") or 0) + 1, "hidden": False, "hidden_reason": None,
                        "related": related_pages(client, issue["anchors"])}
                print(f"  [radar] 설명: {ex['headline']} (확인 남김 {ex['checked']['kept']} 버림 {ex['checked']['dropped']})")
                if apply and issue.get("id"):
                    save_articles(client, issue["id"], rows)
                issue["_rows"] = rows
            else:
                print(f"  [radar] 설명 실패: {issue['title']} {info['problems']}")
                if not issue.get("explain"):
                    upd |= {"hidden": True, "hidden_reason": "unverified"}
        issue.update(upd)
        if apply and issue.get("id"):
            client.table("radar_issues").update(upd).eq("id", issue["id"]).execute()

    new_rows: list[dict] = []
    known_urls = issue_urls(client, [i["id"] for i in issues if i.get("id")]) if judged else {}
    for j in judged:
        st = j["stats"]
        j_arts = search_articles(j["query"], j["anchors"], now)
        j_urls = {a["url"] for a in j_arts}
        dup = next((i for i in issues + new_rows if same_articles(j_urls, known_urls.get(i.get("id"), set()))), None)
        if dup:
            print(f"  [radar] 이미 있는 일: {j['title']} → {dup['title']}")
            if dup in issues:
                touched[dup["id"]] = dup
            continue
        first = min([_dt(r.get("published_at") or r.get("seen_at")) for r in groups_for(j, fresh + echoes)] or [now])
        row = {"slug": issue_slug(j["section"], j["anchors"], first), "title": j["title"], "section": j["section"],
               "query": j["query"], "anchors": j["anchors"], "status": "rising", "score": st["score"],
               "peak_score": st["score"], "peak_at": _iso(now), "first_seen_at": _iso(first),
               "last_seen_at": _iso(now), "hidden": True, "hidden_reason": "thin",
               "signals": {"news_outlets": st["news_outlets"], "trend": st["trend"], "via": st.get("via")}}
        if apply:
            saved = client.table("radar_issues").upsert(row, on_conflict="slug").execute().data
            row = saved[0] if saved else row
        counts["new"] += 1
        if row.get("id"):
            known_urls[row["id"]] = j_urls
            new_rows.append(row)
        print(f"[radar] 새 이슈: {j['title']} · {j['section']} · 낱말 {j['anchors']} · 점수 {st['score']}")
        refresh(row, st, j_arts)

    for iid, issue in touched.items():
        st = next((s for g, s in stats if group_matches(g, issue["anchors"])), None)
        counts["updated"] += 1
        refresh(issue, st)

    # 묶음에 안 걸린 활성 이슈도 상태만 갱신 (식어 가는 것)
    for issue in issues:
        if issue["id"] in touched or issue.get("status") == "past":
            continue
        hrs = hourly(recent, issue["anchors"], now)
        status = status_for(hrs, _dt(issue["last_seen_at"]), now)
        if apply and status != issue.get("status"):
            client.table("radar_issues").update({"status": status, "signals": {**(issue.get("signals") or {}), "hourly": hrs},
                                                 "updated_at": _iso(now)}).eq("id", issue["id"]).execute()

    counts["merged"] = dedupe(client, apply)
    cost = {m: {"in": i, "out": o} for m, (i, o) in USAGE.items()} | {"usd": cost_usd()}
    print(f"[radar] 새 {counts['new']} · 합침 {counts['merged']} · 갱신 {counts['updated']} · 설명 {counts['explained']} · 비용 ${cost['usd']}")
    if apply:
        client.table("radar_runs").insert({"started_at": _iso(started), "finished_at": _iso(_now()),
                                           "counts": counts, "cost": cost}).execute()
        client.table("radar_runs").delete().lt("started_at", _iso(_now() - timedelta(days=30))).execute()
    return 0


def echo_urls_seen(client) -> set[str]:
    """이틀 안에 메아리로 이미 판정한 뉴스 — 같은 기사를 실행마다 다시 묻지 않는다."""
    since = _iso(_now() - timedelta(hours=ECHO_HOURS))
    rows = client.table("radar_runs").select("counts").gte("started_at", since).limit(200).execute().data or []
    return {u for r in rows for u in ((r.get("counts") or {}).get("echo_urls") or [])}


def groups_for(j: dict, fresh: list[tuple[list[dict], dict]]) -> list[dict]:
    for g, st in fresh:
        if st is j["stats"]:
            return g
    return []


def echo_probe(hours: int = 24) -> int:
    """메아리 문턱이 하루에 몇 번 걸리는지 저장된 신호로만 본다. 모델 호출·저장 없음."""
    client = _client()
    rows = load_signals(client, hours + ECHO_HOURS)
    now = _now()
    total = 0
    for k in range(hours * 2):
        t = now - timedelta(minutes=30 * k)
        recent = [r for r in rows if (_dt(r.get("seen_at")) or now) <= t]
        gs = echo_groups(recent, t)
        total += len(gs)
        for g in gs:
            print(f"  {t.astimezone(KST):%m-%d %H:%M} {g[0]['title'][:40]} ← {len(g) - 1}건: {g[1]['title'][:50]}")
    print(f"[radar] 메아리 후보 {hours}시간 {total}개 (실행당 판정 상한 {ECHO_JUDGE_PER_RUN})")
    return 0


def probe() -> int:
    for key in BOARDS:
        import httpx
        cfg = BOARDS[key]
        if not _robots_ok(cfg["url"], {}):
            print(f"{cfg['name']}: robots 차단")
            continue
        r = httpx.get(cfg["url"], headers={"User-Agent": UA}, timeout=20, follow_redirects=True)
        rows = parse_board(key, r.content.decode(cfg.get("encoding") or r.encoding or "utf-8", errors="replace"))
        print(f"== {cfg['name']} {r.status_code} 글 {len(rows)}")
        for x in rows[:8]:
            print("   ", x["title"][:60], "|", x["url"][:80])
        time.sleep(DELAY_SEC)
    tr = fetch_trends()
    print(f"== 구글 트렌드 {len(tr)}")
    for t in tr[:10]:
        print("   ", t["title"], t["metric"], len(t.get("news", [])))
    wk = fetch_wiki()
    print(f"== 위키 {len(wk)}", [w["title"] for w in wk[:8]])
    return 0


def preview(slug: str) -> int:
    client = _client()
    issue = (client.table("radar_issues").select("*").eq("slug", slug).limit(1).execute().data or [None])[0]
    if not issue:
        print("없음")
        return 1
    arts = search_articles(issue["query"], issue["anchors"], _now())
    ex, rows, info = explain(issue["title"], arts, issue.get("section"), None)
    print(json.dumps({"explain": ex, "problems": info["problems"]}, ensure_ascii=False, indent=1))
    print(f"[radar] 비용 ${cost_usd()}")
    return 0


def rewrite(limit: int, apply: bool) -> int:
    """설명 규칙이 바뀌었을 때(VERSION) 보이는 이슈를 한 번에 다시 쓴다. 기사·신호는 건드리지 않는다."""
    client = _client()
    rows = (client.table("radar_issues").select("*").eq("hidden", False).neq("status", "past")
            .order("last_seen_at", desc=True).limit(200).execute().data or [])
    todo = [r for r in rows if r.get("explain") and (r["explain"].get("version") or 1) < VERSION][:limit]
    print(f"[radar] 다시 쓸 이슈 {len(todo)}")
    now = _now()
    for issue in todo:
        arts = search_articles(issue["query"], issue["anchors"], now)
        ex, arows, info = explain(issue["title"], arts, issue.get("section"), issue.get("explain"))
        if not ex:
            print(f"  [radar] 다시 쓰기 실패(예전 설명 유지): {issue['title']} {info['problems']}")
            continue
        print(f"  [radar] 다시 씀: {ex['headline']} · 인용 {len(ex.get('quotes') or [])} · 질문 {'있음' if ex.get('question') else '없음'}")
        if apply:
            client.table("radar_issues").update({
                "explain": ex, "explained_at": _iso(now), "title": ex["headline"] or issue["title"],
                "explain_count": (issue.get("explain_count") or 0) + 1, "updated_at": _iso(now),
            }).eq("id", issue["id"]).execute()
            save_articles(client, issue["id"], arows)
    print(f"[radar] 비용 ${cost_usd()}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    ep = sub.add_parser("echo-probe", help="저장된 신호로 메아리 후보 수만 센다(모델 호출 없음)")
    ep.add_argument("--hours", type=int, default=24)
    r = sub.add_parser("run")
    r.add_argument("--apply", action="store_true")
    pv = sub.add_parser("preview", help="이슈 하나를 지금 규칙으로 다시 써서 출력만 한다")
    pv.add_argument("slug")
    rw = sub.add_parser("rewrite", help="설명 규칙이 바뀐 뒤 보이는 이슈를 다시 쓴다")
    rw.add_argument("--limit", type=int, default=30)
    rw.add_argument("--apply", action="store_true")
    dd = sub.add_parser("dedupe", help="근거 기사가 겹치는 활성 이슈를 하나로 접는다")
    dd.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    if args.cmd == "dedupe":
        n = dedupe(_client(), args.apply)
        print(f"[radar] 합침 {n}")
        return 0
    if args.cmd == "probe":
        return probe()
    if args.cmd == "echo-probe":
        return echo_probe(args.hours)
    if args.cmd == "preview":
        return preview(args.slug)
    if args.cmd == "rewrite":
        return rewrite(args.limit, args.apply)
    return run(args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
