"""큰 이슈 — 정치가 아니어도 나라 전체가 이야기하는 일을 따로 모은다.

## 왜

사이트는 정치 기사만 모은다(크롤러 RSS·네이버 검색이 정치면만 본다). 그런데 독자는
정치가 아니어도 크게 번진 일(AI·디지털 이슈, 중동 충돌 같은 국제 정세, 사회 사건)을
"그래서 무슨 일이었는데?" 하고 찾는다. 이런 일은 정치 사안에 끼워 넣지 않고
따로 "큰 이슈" 로 묶어 정치 사안과 같은 방식(날짜별 흐름)으로 보여 준다.

## "크다" 의 기준 (근거)

느낌이 아니라 보도량으로 정한다. 한 번 반짝한 일은 빼고, 여러 언론이 며칠에 걸쳐
다룬 일만 남긴다.

1. 후보 찾기 — 주요 언론 전체기사 RSS(정치면 아님) 최근 72시간 제목을 비슷한
   제목끼리 묶는다. 서로 다른 언론사 CANDIDATE_MIN_OUTLETS 곳 이상이 같은 일을 다뤄야 후보다.
2. 판정 — Haiku 가 후보 묶음이 한 가지 일인지, 정치인지, 어떤 분야인지, 네이버에서
   무엇으로 검색하면 되는지(검색어·필수 낱말)를 낸다. 국내 정치(국회·정당·선거·정치인)는
   기존 사안 파이프라인이 맡으므로 뺀다. 연예인 사생활도 뺀다.
3. 재기 — 네이버 뉴스 검색으로 최근 WINDOW_DAYS 일 기사를 모아 필수 낱말이 든 것만 센다.
   - 기사 수 ≥ BIG_MIN_ARTICLES
   - 서로 다른 매체 ≥ BIG_MIN_OUTLETS, 그 가운데 이름을 아는 주요 매체 ≥ BIG_MIN_MAJOR
   - 기사가 BIG_DAY_MIN 건 이상 나온 날 ≥ BIG_MIN_DAYS (하루짜리 반짝 뉴스는 아니다)
   잰 값은 big_stories.evidence 에 남기고 화면에도 "기사 N건 · 언론사 M곳 · K일간" 으로 보인다.

문턱은 2026-12-14 측정(calibrate)에서 정했다. 바꾸면 이 주석과 테스트를 같이 고친다.
  같은 자로 잰 기준선 (7일, 기사 · 주요 매체 기사 · 주요 매체 곳 · 보도된 날):
    트럼프 관세 905·463·35·7  챗GPT 912·253·33·5  쿠팡 유출 175·62·22·7  가자지구 72·41·21·4  → 큰 이슈
    신혼부부 통계(하루 발표) 23·16·9·1  HD현대중공업 감독 61·29·19·1  리트 시험지 52·37·25·1  → 아님(아직)
    지자체 '그냥드림' 홍보 기사는 전체 241건이지만 대부분 지역지라 주요 매체 기준을 따로 둔다.

## 흐름

storyline_flow.write_flow 를 그대로 쓴다 — 날짜는 근거 기사 보도일·전날·기사에 적힌 날만,
"누가" 는 근거 기사에 나와야 한다. 다만 지시문과 소속 목록은 정치용이 아니다(아래 SYSTEM).

## 저작권

기사 본문은 받지 않는다. 제목·매체·보도일·링크와 우리가 쓴 흐름만 싣는다.

CLI:
  python big_stories.py probe                     # 피드가 살아 있는지
  python big_stories.py run [--apply] [--limit N] # 후보 찾기·재기·흐름 (apply 없으면 DB 안 씀)
  python big_stories.py measure --query "..." --anchor "..."  # 한 주제 보도량만
  python big_stories.py flow --slug x [--apply]   # 흐름 다시 쓰기
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# ── 문턱 ─────────────────────────────────────────────────────────────────────
HEADLINE_KEEP_DAYS = 10
CLUSTER_HOURS = 72
CLUSTER_SIM = 0.34              # 제목 bigram TF-IDF 코사인. 아래 calibrate 출력으로 정했다
CANDIDATE_MIN_OUTLETS = 4       # 피드 12곳 가운데
WINDOW_DAYS = 7
BIG_MIN_ARTICLES = 60
BIG_MIN_OUTLETS = 15
BIG_MIN_MAJOR = 10              # 주요 매체 곳 수
BIG_MIN_MAJOR_ARTICLES = 30     # 주요 매체 기사 수
BIG_DAY_MIN = 3                 # 주요 매체 기사가 이만큼 나온 날을 '보도된 날' 로 센다
BIG_MIN_DAYS = 2
CLOSE_AFTER_DAYS = 5            # 새 기사가 이만큼 없으면 '지난 일'
REMEASURE_HOURS = 5             # 작다고 본 후보를 다시 재는 간격
FORGET_SMALL_DAYS = 4           # 이만큼 지나도 안 크면 더 재지 않는다
MAX_STORE_ARTICLES = 400
NAVER_PAGES = 10                # display 100 × 10 = 1000 (API 상한)

CATEGORIES = ["경제", "사회", "IT·과학", "국제", "생활·문화", "재난·사고"]
CATEGORY_SLUG = {"경제": "economy", "사회": "society", "IT·과학": "tech", "국제": "world",
                 "생활·문화": "life", "재난·사고": "disaster"}
SECTIONS = CATEGORIES + ["정치", "연예"]

# 주요 언론 '전체기사·최신기사' 피드 (정치면 아님). 대부분 최근 50~100건(몇 시간치)만 주므로
# 워크플로가 매시간 돌며 trend_headlines 에 쌓고, 묶기는 쌓인 72시간치로 한다.
# 2026-12-14 점검: JTBC 피드는 2024년에 멈췄고 한국경제는 0건이라 뺐다. 이름은 config.MEDIA_LEAN/MEDIA_DOMAINS 표기와 같게.
FEEDS: list[dict[str, str]] = [
    {"name": "연합뉴스", "url": "https://www.yna.co.kr/rss/news.xml"},
    {"name": "한겨레", "url": "https://www.hani.co.kr/rss/"},
    {"name": "경향신문", "url": "https://www.khan.co.kr/rss/rssdata/total_news.xml"},
    {"name": "동아일보", "url": "https://rss.donga.com/total.xml"},
    {"name": "조선일보", "url": "https://www.chosun.com/arc/outboundfeeds/rss/?outputType=xml"},
    {"name": "뉴시스", "url": "https://newsis.com/RSS/sokbo.xml"},
    {"name": "국민일보", "url": "https://www.kmib.co.kr/rss/data/kmibRssAll.xml"},
    {"name": "오마이뉴스", "url": "http://rss.ohmynews.com/rss/ohmynews.xml"},
    {"name": "세계일보", "url": "https://www.segye.com/Articles/RSSList/segye_recent.xml"},
    {"name": "SBS", "url": "https://news.sbs.co.kr/news/newsflashRssFeed.do?plink=RSSREADER"},
    {"name": "매일경제", "url": "https://www.mk.co.kr/rss/30000001/"},
]

OPINION = ("사설", "칼럼", "오피니언", "시론", "논설", "기고", "[인터뷰]", "기자의 눈", "만평", "[포토]", "포토]")


# ── 시간 ─────────────────────────────────────────────────────────────────────

def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.strptime(s, "%a, %d %b %Y %H:%M:%S %z")
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt


def kst_day(value) -> date | None:
    dt = _parse_dt(value)
    return dt.astimezone(KST).date() if dt else None


# ── 제목 묶기 ────────────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")
_BRACKET_RE = re.compile(r"^\s*[\[【(<][^\]】)>]{1,12}[\]】)>]\s*")


def norm_title(title: str) -> str:
    t = title or ""
    for _ in range(2):
        t = _BRACKET_RE.sub("", t)
    return t.strip()


def bigrams(title: str) -> Counter:
    """제목 → 낱말 안 글자 두 개씩. 조사가 붙어도('국세청이') 앞 bigram 이 같아 묶인다."""
    out: Counter = Counter()
    for tok in _TOKEN_RE.findall(norm_title(title).lower()):
        if len(tok) == 1:
            continue
        if len(tok) == 2:
            out[tok] += 1
            continue
        for i in range(len(tok) - 1):
            out[tok[i:i + 2]] += 1
    return out


def _vectors(rows: list[dict]) -> list[dict[str, float]]:
    grams = [bigrams(r["title"]) for r in rows]
    df: Counter = Counter()
    for g in grams:
        df.update(set(g))
    n = max(1, len(rows))
    vecs = []
    for g in grams:
        v = {k: c * math.log((n + 1) / (df[k] + 0.5)) for k, c in g.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({k: x / norm for k, x in v.items()})
    return vecs


def _cos(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(k, 0.0) for k, x in a.items())


def cluster_headlines(rows: list[dict], sim: float = CLUSTER_SIM, min_outlets: int = CANDIDATE_MIN_OUTLETS) -> list[list[dict]]:
    """비슷한 제목끼리 묶는다 (연결 요소). 서로 다른 언론사가 min_outlets 곳 이상인 묶음만 돌려준다.

    사슬처럼 엉뚱한 제목이 이어 붙는 것은 판정 단계(Haiku 가 고르는 member)에서 걸러진다.
    """
    if not rows:
        return []
    vecs = _vectors(rows)
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # 같은 bigram 을 가진 쌍만 비교한다 (전부 비교하면 수천 건에서 느리다)
    index: dict[str, list[int]] = defaultdict(list)
    for i, v in enumerate(vecs):
        for k in v:
            index[k].append(i)
    seen: set[tuple[int, int]] = set()
    for i, v in enumerate(vecs):
        for k in v:
            posting = index[k]
            if len(posting) > 200:   # 너무 흔한 bigram 은 짝 찾기에 쓰지 않는다
                continue
            for j in posting:
                if j <= i or (i, j) in seen:
                    continue
                seen.add((i, j))
                if _cos(v, vecs[j]) >= sim:
                    parent[find(i)] = find(j)

    groups: dict[int, list[dict]] = defaultdict(list)
    for i, r in enumerate(rows):
        groups[find(i)].append(r)
    out = [g for g in groups.values() if len({r["outlet"] for r in g}) >= min_outlets]
    out.sort(key=lambda g: -len({r["outlet"] for r in g}))
    return out


# ── 재기 ─────────────────────────────────────────────────────────────────────

def _squash(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def relevant(article: dict, anchors: list[str]) -> bool:
    """필수 낱말이 제목이나 요약에 모두 들어 있나 (띄어쓰기 무시)."""
    if not anchors:
        return False
    blob = _squash(f"{article.get('title') or ''} {article.get('summary') or ''}")
    return all(_squash(a) in blob for a in anchors if a.strip())


def measure(articles: list[dict], window_end: date, window_days: int = WINDOW_DAYS,
            major: set[str] | None = None) -> dict:
    """보도량을 잰다. articles 는 이미 관련 기사만.

    전국 단위 관심을 보려고 '주요 매체'(config.MEDIA_DOMAINS 에 이름이 있는 언론) 기사를 따로 센다.
    지역지·보도자료 전재가 많은 정책 홍보 기사는 전체 건수만 크고 주요 매체 건수는 작다.
    """
    start = window_end - timedelta(days=window_days - 1)
    inside = []
    for a in articles:
        d = kst_day(a.get("published_at"))
        if d and start <= d <= window_end:
            inside.append((d, a))
    major = major or set()
    by_day = Counter(d for d, _ in inside)
    major_by_day = Counter(d for d, a in inside if a.get("outlet") in major)
    outlets = {a.get("outlet") or "" for _, a in inside} - {""}
    return {
        "articles": len(inside),
        "outlets": len(outlets),
        "major_articles": sum(major_by_day.values()),
        "major_outlets": len(outlets & major),
        # 하루 반짝(통계 발표 같은)과 며칠 이어진 일을 가른다 — 그날 주요 매체 기사가
        # BIG_DAY_MIN 건 이상이고 가장 많았던 날의 15% 이상일 때만 '보도된 날' 로 센다
        "active_days": sum(1 for n in major_by_day.values()
                           if n >= max(BIG_DAY_MIN, math.ceil(0.15 * max(major_by_day.values(), default=0)))),
        "days": len(by_day),
        "first": min(by_day).isoformat() if by_day else "",
        "last": max(by_day).isoformat() if by_day else "",
        "peak_day": max(by_day.items(), key=lambda kv: kv[1])[0].isoformat() if by_day else "",
        "per_day": {d.isoformat(): n for d, n in sorted(by_day.items())},
        "window_days": window_days,
    }


def is_big(ev: dict) -> bool:
    return (ev.get("articles", 0) >= BIG_MIN_ARTICLES
            and ev.get("major_articles", 0) >= BIG_MIN_MAJOR_ARTICLES
            and ev.get("outlets", 0) >= BIG_MIN_OUTLETS
            and ev.get("major_outlets", 0) >= BIG_MIN_MAJOR
            and ev.get("active_days", 0) >= BIG_MIN_DAYS)


def major_outlets() -> set[str]:
    from config import MEDIA_DOMAINS
    return set(MEDIA_DOMAINS.values())


# ── 판정 (Haiku) ─────────────────────────────────────────────────────────────

JUDGE_SYSTEM = """너는 한국 뉴스 데스크다. 여러 언론사 제목 묶음을 보고, 이것이 한 가지 일을 다룬 묶음인지 판정한다.

- same_event: 대부분의 제목이 같은 일(같은 사건·발표·논란)을 다루면 true. 주제만 비슷하고 서로 다른 일이면 false.
- members: 그 일을 다룬 제목 번호만.
- section: 그 일이 신문의 어느 면 기사인지 하나.
  정치 = 국내 정치(국회·정당·선거·대통령실·장관 인사·정치인 의혹·특검·탄핵, 사법부와 정치권의 갈등).
  정부 정책 발표라도 경제·사회 문제가 중심이면 그 면으로. 지자체·기관의 홍보성 실적 발표는 생활·문화나 사회로.
  연예 = 연예인 개인사·방송가 소식. 국제 = 외국·국제 정세(전쟁·외교·해외 사건).
- title: 처음 보는 사람이 무슨 일인지 알 수 있는 중립적인 제목. 25자 안팎. 평가어·자극적 표현·따옴표 인용 없이 사실만.
- query: 네이버 뉴스에서 이 일만 찾을 검색어. 2~4 낱말.
- anchors: 이 일을 다룬 기사라면 제목이나 요약에 반드시 들어가는 고유한 낱말 1~2개(고유명사·사건 이름).
  흔한 낱말(정부, 논란, 사고)은 안 된다. 두 개를 주면 둘 다 들어가야 같은 일로 센다.
"""

JUDGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["same_event", "members", "section", "title", "query", "anchors"],
    "properties": {
        "same_event": {"type": "boolean"},
        "members": {"type": "array", "items": {"type": "integer"}},
        "section": {"type": "string", "enum": SECTIONS},
        "title": {"type": "string"},
        "query": {"type": "string"},
        "anchors": {"type": "array", "items": {"type": "string"}},
    },
}

# 판정 모델이 정치를 사회로 잘못 넣는 일이 있었다 (2026-12-14: 대법원장 탄핵 대응 법관회의를 '사회' 로).
# 묶음 제목의 40% 이상에 이 낱말이 있으면 모델 판정과 상관없이 정치로 본다.
POLITICS_MARKERS = [
    "탄핵", "특검", "국회", "의원", "대통령실", "여당", "야당", "여야", "정당", "공천", "선거", "청문",
    "국정조사", "내란", "민주당", "국민의힘", "대법원장", "장관 후보", "원내대표", "당대표",
]


def politics_share(titles: list[str]) -> float:
    if not titles:
        return 0.0
    return sum(any(m in t for m in POLITICS_MARKERS) for t in titles) / len(titles)


_GENERIC_ANCHORS = {"정부", "논란", "사고", "사건", "발표", "한국", "국내", "정책", "대통령", "기업", "시장", "의혹", "속보"}


def clean_judgement(raw: dict, n_titles: int) -> dict | None:
    if not isinstance(raw, dict):
        return None
    anchors = [a.strip() for a in (raw.get("anchors") or []) if isinstance(a, str) and a.strip()]
    anchors = [a for a in anchors if a not in _GENERIC_ANCHORS and len(_squash(a)) >= 2][:2]
    members = sorted({m for m in (raw.get("members") or []) if isinstance(m, int) and 0 <= m < n_titles})
    title = re.sub(r"[\"'“”‘’]", "", (raw.get("title") or "")).strip()
    query = (raw.get("query") or "").strip()
    section = raw.get("section") if raw.get("section") in SECTIONS else ""
    if not (raw.get("same_event") and anchors and members and title and query and section):
        return None
    return {"title": title[:60], "query": query[:40], "anchors": anchors, "members": members, "section": section}


def judge(titles: list[str]) -> dict | None:
    from model_caps import FAST_MODEL, cached_system, json_output, no_thinking_kwargs, text_of
    from storyline_flow import _get_client
    lines = "\n".join(f"[{i}] {t}" for i, t in enumerate(titles[:60]))
    try:
        resp = _get_client().messages.create(
            model=FAST_MODEL, max_tokens=1500, system=cached_system(JUDGE_SYSTEM),
            messages=[{"role": "user", "content": f"제목 {min(len(titles), 60)}개\n{lines}"}],
            output_config=json_output(JUDGE_SCHEMA), **no_thinking_kwargs(FAST_MODEL),
        )
        return clean_judgement(json.loads(text_of(resp)), min(len(titles), 60))
    except Exception as e:  # 판정 실패는 후보 하나를 건너뛸 뿐
        print(f"  [big] 판정 실패: {str(e)[:120]}")
        return None


# ── 흐름 지시문 ──────────────────────────────────────────────────────────────

GROUPS = ["정부", "국회·정당", "지자체", "기업", "업계·단체", "전문가", "시민·이용자",
          "수사기관·법원", "해외 정부", "국제기구", "언론", "기타"]

SYSTEM = """너는 한국 뉴스 편집자다. 정치 기사는 아니지만 크게 화제가 된 일 하나에 묶인 기사 목록을 받아,
처음 보는 독자가 "아, 이런 일이 있었고 이렇게 흘러왔구나" 하고 바로 이해하도록
날짜순 흐름과 세 줄 요약을 쓴다. 독자를 자극하거나 편을 가르는 글이 아니라, 무슨 일이 있었는지 정리하는 글이다.

## 흐름(beats) 쓰는 법
- 한 줄 = 한 날 한 주체(사람·기업·기관)가 한 일 하나, 또는 그날 벌어진 일 하나. 문장 하나, 40자 안팎.
- 주어를 문장 안에 다시 쓰지 않는다. who 칸에 이미 있다. 예) who="국세청", text="해당 서비스에 대한 조사를 시작했다"
- 같은 날 여러 언론이 같은 일을 보도했으면 한 줄로 합치고 기사 id 를 모두 단다.
- 앞선 줄에 대한 반응이면 reacts_to 에 그 줄의 번호(0부터)를 쓴다. 아니면 -1.
- kind: 사건(일이 벌어짐) · 발언(주장·발표·비판) · 절차(조사·소송·규제·회의 같은 제도 절차) · 반응(앞선 일에 대한 맞대응)
- date 는 그 일이 **일어난 날**이다. 기사 목록의 날짜는 **보도일**이다. 보도일 전날 일일 수 있다.
  제목·요약에 "지난 21일" 처럼 날이 나오면 그날을 쓴다. 모르면 보도일을 쓴다. 지어내지 않는다.
- 같은 내용 되풀이는 빼도 된다. 흐름이 바뀐 순간(첫 보도, 공식 발표, 대응, 결과)은 빠뜨리지 않는다.
- 최대 40줄. 시간 순서대로.
- party 칸에는 그 주체의 구분을 목록에서 고른다(정부·기업·전문가 등). 모르면 "기타".

## 세 줄 요약(summary)
- what: 무슨 일인지 한두 문장. 처음 보는 사람 기준. 날짜가 확실하면 what_date 에 YYYY-MM-DD, 아니면 "". what 을 날짜로 시작하지 않는다.
- sides: 이 일을 두고 시각이 갈리면 누가 어떻게 보는지 2~3개(who 는 주체 이름, says 는 그쪽 주장 한 문장). 갈리지 않으면 비운다.
- now: 가장 최근 기사 기준으로 어디까지 왔는지 한두 문장. 결과가 기사에 없으면 "아직 나오지 않았다" 고 쓴다.

## 이 일과 상관없는 기사(off_topic)
검색 낱말이 겹쳐 들어왔지만 다른 일을 다룬 기사 id 를 적는다.

## 표현
- 기사에 있는 사실만 쓴다. 평가어(충격, 경악, 참사급, 역대급 등)와 단정 금지. 피해 규모·숫자는 기사에 나온 그대로.
- 혐의는 혐의로, 주장은 누구의 주장인지 밝힌다. 개인(일반인)의 실명·신상은 쓰지 않는다.
- 사람이 쓴 신문 문장처럼. "~하는 상황이다", "~로 보인다" 남발 금지.
"""


# ── 피드·네이버 ──────────────────────────────────────────────────────────────

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def fetch_feed(feed: dict) -> list[dict]:
    import feedparser

    from text_clean import clean_text, clean_title, normalize_url
    parsed = feedparser.parse(feed["url"], agent=USER_AGENT)
    out = []
    for e in parsed.entries:
        title = clean_title(e.get("title", ""))
        link = normalize_url(e.get("link", ""))
        if not title or not link or any(k in title for k in OPINION):
            continue
        when = None
        for key in ("published_parsed", "updated_parsed"):
            tm = getattr(e, key, None)
            if tm:
                when = datetime(*tm[:6], tzinfo=timezone.utc)
                break
        out.append({
            "url": link, "title": title,
            "summary": clean_text(e.get("summary", e.get("description", "")))[:300],
            "outlet": feed["name"],
            "published_at": (when or datetime.now(timezone.utc)).isoformat(),
        })
    return out


def naver_search(query: str, window_start: date, pages: int = NAVER_PAGES) -> list[dict]:
    """네이버 뉴스 최신순. window_start 보다 오래된 기사가 나오면 멈춘다."""
    import os

    import httpx

    from config import media_from_url
    from text_clean import clean_text, clean_title, normalize_url
    cid, secret = os.environ.get("NAVER_CLIENT_ID", ""), os.environ.get("NAVER_CLIENT_SECRET", "")
    if not cid or not secret:
        print("  [big] 네이버 키 없음")
        return []
    out: list[dict] = []
    for page in range(pages):
        try:
            resp = httpx.get(
                "https://openapi.naver.com/v1/search/news.json",
                params={"query": query, "display": 100, "start": 1 + page * 100, "sort": "date"},
                headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret},
                timeout=15,
            )
            resp.raise_for_status()
            items = resp.json().get("items", [])
        except Exception as e:
            print(f"  [big] 네이버 실패 ({query}): {str(e)[:100]}")
            break
        oldest = None
        for it in items:
            url = normalize_url(it.get("originallink") or it.get("link", ""))
            title = clean_title(it.get("title", ""))
            if not url or not title or any(k in title for k in OPINION):
                continue
            dt = _parse_dt(it.get("pubDate"))
            d = dt.astimezone(KST).date() if dt else None
            oldest = d if oldest is None or (d and d < oldest) else oldest
            out.append({
                "url": url, "title": title,
                "summary": clean_text(it.get("description", ""))[:300],
                "outlet": media_from_url(url),
                "published_at": (dt or datetime.now(timezone.utc)).isoformat(),
            })
        if len(items) < 100 or (oldest and oldest < window_start):
            break
    # 같은 주소 한 번만
    uniq: dict[str, dict] = {}
    for a in out:
        uniq.setdefault(a["url"], a)
    return list(uniq.values())


# ── 이야기 만들기 ────────────────────────────────────────────────────────────

def story_slug(category: str, anchors: list[str], first_day: str) -> str:
    h = hashlib.sha1(("|".join(sorted(anchors)) + first_day).encode()).hexdigest()[:8]
    return f"{CATEGORY_SLUG.get(category, 'issue')}-{h}"


def collect(query: str, anchors: list[str], today: date, seed: list[dict] | None = None) -> tuple[list[dict], dict]:
    """네이버 + 피드 묶음에서 관련 기사만 모으고 보도량을 잰다."""
    start = today - timedelta(days=WINDOW_DAYS - 1)
    found = naver_search(query, start)
    arts = {a["url"]: a for a in found if relevant(a, anchors)}
    for a in seed or []:
        if relevant(a, anchors):
            arts.setdefault(a["url"], a)
    rows = sorted(arts.values(), key=lambda a: a["published_at"])
    return rows, measure(rows, today, major=major_outlets())


def pick_for_flow(articles: list[dict], limit: int = 140) -> list[dict]:
    """흐름 입력 고르기 — 하루에 주요 매체 위주로 몇 건씩, 날짜 전체에 고르게."""
    major = major_outlets()
    by_day: dict[date, list[dict]] = defaultdict(list)
    for a in articles:
        d = kst_day(a.get("published_at"))
        if d:
            by_day[d].append(a)
    per_day = max(4, limit // max(1, len(by_day)))
    out = []
    for d in sorted(by_day):
        day = sorted(by_day[d], key=lambda a: (a.get("outlet") not in major, a["published_at"]))
        seen_outlets: set[str] = set()
        picked = []
        for a in day:   # 한 매체 한 건부터
            if a.get("outlet") in seen_outlets:
                continue
            seen_outlets.add(a.get("outlet"))
            picked.append(a)
            if len(picked) >= per_day:
                break
        out += picked
    if len(out) > limit:
        step = len(out) / limit
        out = [out[int(i * step)] for i in range(limit)]
    return out


def write_story_flow(title: str, articles: list[dict]) -> dict | None:
    from storyline_flow import write_flow
    rows = [{
        "id": a["id"], "title": a["title"], "summary": a.get("summary") or "",
        "published_at": a["published_at"], "source_name": a.get("outlet") or "",
        "actor_name": "", "actor_party": None,
    } for a in pick_for_flow(articles)]
    return write_flow(title, rows, None, system=SYSTEM, parties=GROUPS)


# ── DB ───────────────────────────────────────────────────────────────────────

def _client():
    from db import get_client
    return get_client()


def has_tables(client) -> bool:
    try:
        client.table("big_stories").select("id").limit(1).execute()
        return True
    except Exception:
        return False


def save_headlines(client, rows: list[dict]) -> None:
    for i in range(0, len(rows), 200):
        client.table("trend_headlines").upsert(rows[i:i + 200], on_conflict="url", ignore_duplicates=True).execute()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=HEADLINE_KEEP_DAYS)).isoformat()
    client.table("trend_headlines").delete().lt("published_at", cutoff).execute()


def recent_headlines(client, hours: int = CLUSTER_HOURS) -> list[dict]:
    from db import fetch_all
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    return fetch_all(lambda a, b: client.table("trend_headlines")
                     .select("url, title, summary, outlet, published_at")
                     .gte("published_at", since).order("url").range(a, b).execute().data)


def known_stories(client) -> list[dict]:
    since = (date.today() - timedelta(days=30)).isoformat()
    return client.table("big_stories").select(
        "id, slug, title, category, query, anchors, evidence, hidden, hidden_reason, status, "
        "started_at, last_seen_at, measured_at, created_at, flow_fingerprint"
    ).gte("created_at", since).execute().data or []


def story_urls(client, story_id: str) -> set[str]:
    rows = client.table("big_story_articles").select("url").eq("story_id", story_id).limit(2000).execute().data
    return {r["url"] for r in rows or []}


def match_known(group: list[dict], stories: list[dict]) -> dict | None:
    """이미 아는 이야기인가 — 묶음 제목 절반 이상이 그 이야기의 필수 낱말을 다 품으면."""
    best, best_share = None, 0.0
    for s in stories:
        anchors = s.get("anchors") or []
        if not anchors:
            continue
        share = sum(relevant(a, anchors) for a in group) / max(1, len(group))
        if share > best_share:
            best, best_share = s, share
    return best if best_share >= 0.5 else None


def save_articles(client, story_id: str, articles: list[dict]) -> list[dict]:
    """새 기사를 넣고, 이 이야기의 기사 전부(id 포함)를 돌려준다."""
    rows = [{"story_id": story_id, "url": a["url"], "title": a["title"][:300],
             "summary": (a.get("summary") or "")[:300], "outlet": a.get("outlet") or "",
             "published_at": a["published_at"]} for a in articles[-MAX_STORE_ARTICLES:]]
    for i in range(0, len(rows), 200):
        client.table("big_story_articles").upsert(rows[i:i + 200], on_conflict="story_id,url",
                                                  ignore_duplicates=True).execute()
    return client.table("big_story_articles").select("id, url, title, summary, outlet, published_at") \
        .eq("story_id", story_id).order("published_at").limit(2000).execute().data or []


def fingerprint(articles: list[dict]) -> str:
    days = sorted({str(kst_day(a["published_at"])) for a in articles})
    return f"{len(articles)}|{days[-1] if days else ''}"


def flow_due(old_fp: str | None, articles: list[dict]) -> bool:
    """흐름을 다시 쓸 때인가 — 처음이거나, 새 날 기사가 나왔거나, 기사가 20% 넘게 늘었을 때."""
    if not old_fp:
        return True
    try:
        n_old, last_old = old_fp.split("|", 1)
        n_old = int(n_old)
    except ValueError:
        return True
    n_new, last_new = fingerprint(articles).split("|", 1)
    return last_new > last_old or int(n_new) >= n_old * 1.2


# ── 실행 ─────────────────────────────────────────────────────────────────────

def run(apply: bool, limit: int, today: date | None = None) -> int:
    today = today or datetime.now(KST).date()
    client = _client()
    if not has_tables(client):
        print("big_stories 테이블이 없다 — minnat supabase/035-big-stories.sql 을 먼저 적용")
        return 1

    # 1) 피드
    fresh = []
    for f in FEEDS:
        try:
            got = fetch_feed(f)
        except Exception as e:
            print(f"  [big] {f['name']} 실패: {e}")
            got = []
        print(f"  [feed] {f['name']} {len(got)}건")
        fresh += got
    if apply and fresh:
        save_headlines(client, fresh)
    pool = {r["url"]: r for r in (recent_headlines(client) if apply else [])}
    for r in fresh:
        pool.setdefault(r["url"], r)
    since = datetime.now(timezone.utc) - timedelta(hours=CLUSTER_HOURS)
    rows = [r for r in pool.values() if (_parse_dt(r["published_at"]) or since) >= since]
    groups = cluster_headlines(rows)
    print(f"\n제목 {len(rows)}건 → 후보 묶음 {len(groups)}개 (언론사 {CANDIDATE_MIN_OUTLETS}곳 이상)")

    stories = known_stories(client)
    now = datetime.now(timezone.utc)
    report = []

    # 2) 새 후보 판정
    judged = 0
    for g in groups:
        known = match_known(g, stories)
        if known:
            continue
        if limit and judged >= limit:
            break
        judged += 1
        g = sorted(g, key=lambda r: r["published_at"])
        jd = judge([r["title"] for r in g])
        outs = len({r["outlet"] for r in g})
        if not jd:
            print(f"  · 한 가지 일이 아님 ({outs}곳): {g[0]['title'][:40]}")
            continue
        members = [g[i] for i in jd["members"]]
        if politics_share([r["title"] for r in members]) >= 0.4:
            jd["section"] = "정치"
        if jd["section"] in ("정치", "연예"):
            reason = "politics" if jd["section"] == "정치" else "entertainment"
            print(f"  · {jd['section']} — 뺌: {jd['title']}")
            row = {"slug": story_slug(jd["section"], jd["anchors"], today.isoformat()),
                   "title": jd["title"], "category": "기타", "query": jd["query"], "anchors": jd["anchors"],
                   "hidden": True, "hidden_reason": reason, "measured_at": now.isoformat()}
            if apply:
                client.table("big_stories").upsert(row, on_conflict="slug").execute()
            stories.append(row)
            continue
        arts, ev = collect(jd["query"], jd["anchors"], today, members)
        big = is_big(ev)
        report.append((jd["title"], jd["section"], ev, big))
        print(f"  {'★' if big else '·'} [{jd['section']}] {jd['title']} — 검색 '{jd['query']}' 필수 {jd['anchors']}: "
              f"기사 {ev['articles']}(주요 {ev['major_articles']}) · 매체 {ev['outlets']}(주요 {ev['major_outlets']}) · "
              f"보도된 날 {ev['active_days']} ({ev['first']}~{ev['last']})")
        first = ev["first"] or today.isoformat()
        row = {"slug": story_slug(jd["section"], jd["anchors"], first), "title": jd["title"],
               "category": jd["section"], "query": jd["query"], "anchors": jd["anchors"], "evidence": ev,
               "hidden": not big, "hidden_reason": None if big else "small",
               "started_at": ev["first"] or None, "last_seen_at": ev["last"] or None,
               "measured_at": now.isoformat()}
        if apply:
            saved = client.table("big_stories").upsert(row, on_conflict="slug").execute().data[0]
            if big:
                stored = save_articles(client, saved["id"], arts)
                _refresh_flow(client, saved, stored, apply)
            stories.append(saved)
        else:
            stories.append(row)

    # 3) 아는 이야기 다시 재기 (보이는 것 + 아직 작은 것)
    for s in list(stories):
        if not s.get("id") or s.get("hidden_reason") in ("politics", "entertainment", "manual"):
            continue
        measured = _parse_dt(s.get("measured_at"))
        if measured and now - measured < timedelta(hours=REMEASURE_HOURS):
            continue
        created = _parse_dt(s.get("created_at")) or now
        if s.get("hidden") and now - created > timedelta(days=FORGET_SMALL_DAYS):
            continue
        if not s.get("hidden") and s.get("status") == "closed":
            continue
        arts, ev = collect(s["query"], s["anchors"], today)
        big = is_big(ev) or (not s.get("hidden") and ev["articles"] > 0)  # 한 번 오른 이야기는 내리지 않는다
        last_seen = ev["last"] or s.get("last_seen_at")
        closed = bool(last_seen) and (today - date.fromisoformat(str(last_seen)[:10])).days >= CLOSE_AFTER_DAYS
        print(f"  ↻ {s['title']}: 기사 {ev['articles']}(주요 {ev['major_articles']}) · 매체 {ev['outlets']} · 보도된 날 {ev['active_days']}"
              f"{' → 큰 이슈' if big and s.get('hidden') else ''}{' → 지난 일' if closed else ''}")
        upd = {"measured_at": now.isoformat(), "last_seen_at": last_seen}
        if ev["articles"]:
            # 7일 창이 지나 보도량이 줄어도 처음 크게 잰 값은 남긴다 — 화면에 "가장 많이 보도된 7일" 로 보인다
            old = s.get("evidence") or {}
            if ev["articles"] >= (old.get("articles") or 0):
                upd["evidence"] = ev
        if big:
            upd.update({"hidden": False, "hidden_reason": None})
        if closed:
            upd["status"] = "closed"
        if apply:
            client.table("big_stories").update(upd).eq("id", s["id"]).execute()
            if big and arts:
                stored = save_articles(client, s["id"], arts)
                _refresh_flow(client, {**s, **upd}, stored, apply)
    print(f"\n판정 {judged}개 · 큰 이슈 {sum(1 for r in report if r[3])}개")
    return 0


def _refresh_flow(client, story: dict, stored: list[dict], apply: bool) -> None:
    if not flow_due(story.get("flow_fingerprint"), stored):
        return
    flow = write_story_flow(story["title"], stored)
    if not flow:
        print(f"    흐름 실패: {story['title']}")
        return
    print(f"    흐름 {len(flow['beats'])}줄 · {flow['summary']['what'][:60]}")
    if apply:
        client.table("big_stories").update({
            "flow": flow, "flow_fingerprint": fingerprint(stored), "blurb": flow["summary"]["what"][:300],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", story["id"]).execute()


def calibrate(n_judge: int) -> int:
    """문턱 정하기용 — DB 에 쓰지 않는다. 묶기 문턱별 후보 수, 상위 후보의 판정과 보도량을 찍는다."""
    rows = []
    for f in FEEDS:
        try:
            got = fetch_feed(f)
        except Exception as e:
            got = []
            print(f"{f['name']} 실패: {e}")
        span = sorted(r["published_at"] for r in got)
        print(f"  [feed] {f['name']}: {len(got)}건 {span[0][:16] if span else ''} ~ {span[-1][:16] if span else ''}")
        rows += got
    since = datetime.now(timezone.utc) - timedelta(hours=CLUSTER_HOURS)
    rows = [r for r in rows if (_parse_dt(r["published_at"]) or since) >= since]
    print(f"제목 {len(rows)}건 (최근 {CLUSTER_HOURS}시간)")
    for sim in (0.25, 0.3, 0.34, 0.4, 0.5):
        groups = cluster_headlines(rows, sim=sim)
        sizes = [len(g) for g in groups[:8]]
        print(f"\n== 유사도 {sim}: 후보 {len(groups)}개, 상위 크기 {sizes}")
        for g in groups[:6]:
            outs = len({r['outlet'] for r in g})
            print(f"  [{outs}곳/{len(g)}건] " + " | ".join(r["title"][:28] for r in g[:4]))
    groups = cluster_headlines(rows)
    today = datetime.now(KST).date()
    print(f"\n== 판정·재기 (유사도 {CLUSTER_SIM}, 상위 {n_judge}개)")
    for g in groups[:n_judge]:
        jd = judge([r["title"] for r in sorted(g, key=lambda r: r["published_at"])])
        if not jd:
            print(f"  · 한 가지 일 아님: {g[0]['title'][:40]}")
            continue
        if politics_share([r["title"] for r in g]) >= 0.4:
            jd["section"] = "정치"
        if jd["section"] in ("정치", "연예"):
            print(f"  · [{jd['section']}] {jd['title']}")
            continue
        _, ev = collect(jd["query"], jd["anchors"], today, g)
        print(f"  {'★' if is_big(ev) else '·'} [{jd['section']}] {jd['title']} — '{jd['query']}' {jd['anchors']}: "
              f"{json.dumps(ev, ensure_ascii=False)}")
    # 기준선: 누가 봐도 큰 일 / 작은 일 몇 개를 같은 자로 잰다 (환경변수 CAL_QUERIES="검색어|낱말,낱말;...")
    import os
    for spec in filter(None, os.environ.get("CAL_QUERIES", "").split(";")):
        q, _, anc = spec.partition("|")
        _, ev = collect(q.strip(), [a.strip() for a in anc.split(",") if a.strip()], today)
        print(f"  {'★' if is_big(ev) else '·'} [기준선] {q} {anc}: {json.dumps(ev, ensure_ascii=False)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="큰 이슈")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    c = sub.add_parser("calibrate")
    c.add_argument("--judge", type=int, default=12, help="판정·재기까지 해 볼 후보 수")
    r = sub.add_parser("run")
    r.add_argument("--apply", action="store_true")
    r.add_argument("--limit", type=int, default=25, help="한 번에 판정할 새 후보 수")
    m = sub.add_parser("measure")
    m.add_argument("--query", required=True)
    m.add_argument("--anchor", action="append", default=[])
    f = sub.add_parser("flow")
    f.add_argument("--slug", required=True)
    f.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if args.cmd == "probe":
        total = 0
        for feed in FEEDS:
            try:
                n = len(fetch_feed(feed))
            except Exception as e:
                n = -1
                print(f"{feed['name']}: 실패 {e}")
            print(f"{feed['name']}: {n}건")
            total += max(0, n)
        print(f"합계 {total}건")
        return 0
    if args.cmd == "calibrate":
        return calibrate(args.judge)
    if args.cmd == "measure":
        today = datetime.now(KST).date()
        arts, ev = collect(args.query, args.anchor, today)
        print(json.dumps(ev, ensure_ascii=False), "→", "큰 이슈" if is_big(ev) else "아님")
        for a in arts[:15]:
            print(f"  {a['published_at'][:10]} {a['outlet']}: {a['title']}")
        return 0
    if args.cmd == "flow":
        client = _client()
        s = client.table("big_stories").select("*").eq("slug", args.slug).single().execute().data
        stored = client.table("big_story_articles").select("id, url, title, summary, outlet, published_at") \
            .eq("story_id", s["id"]).order("published_at").limit(2000).execute().data
        _refresh_flow(client, {**s, "flow_fingerprint": None}, stored, args.apply)
        return 0
    return run(args.apply, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
