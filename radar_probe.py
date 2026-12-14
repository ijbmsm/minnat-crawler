"""이슈 레이더 출처 조사 — 조사용, 머지 전에 지운다.

출처마다 robots.txt 를 먼저 읽고, 우리 수집기를 허용하는 곳만 첫 쪽을 한 번 읽는다.
"""
import json
import os
import re
import time
from urllib import robotparser
from urllib.parse import urlparse

import httpx

UA = "Mozilla/5.0 (compatible; minnat-radar/0.1; +https://drinkplace.kr/about)"
AI_BOTS = ["ClaudeBot", "anthropic-ai", "GPTBot", "CCBot", "Google-Extended"]
TARGETS = [
    ("구글 트렌드 RSS", "https://trends.google.com/trending/rss?geo=KR"),
    ("위키백과 많이 본 문서", "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/ko.wikipedia/all-access/2026/12/13"),
    ("네이버 뉴스 랭킹", "https://news.naver.com/main/ranking/popularDay.naver"),
    ("다음 뉴스 랭킹", "https://news.daum.net/ranking/popular"),
    ("네이트 뉴스 랭킹", "https://news.nate.com/rank/"),
    ("루리웹 베스트 전체", "https://bbs.ruliweb.com/best/all"),
    ("보배드림 베스트", "https://www.bobaedream.co.kr/list?code=best"),
    ("클리앙 추천글", "https://www.clien.net/service/recommend"),
    ("뽐뿌 HOT", "https://www.ppomppu.co.kr/hot.php"),
    ("오늘의유머 베오베", "https://www.todayhumor.co.kr/board/list.php?table=bestofbest"),
    ("SLR클럽 추천", "https://www.slrclub.com/bbs/zboard.php?id=best_article"),
    ("82쿡 자유", "https://www.82cook.com/entiz/enti.php?bn=15"),
    ("인스티즈 HOT", "https://www.instiz.net/hot.htm"),
    ("네이트판 랭킹", "https://pann.nate.com/talk/ranking"),
    ("더쿠 HOT", "https://theqoo.net/hot"),
    ("디시 실베", "https://gall.dcinside.com/board/lists/?id=dcbest"),
    ("이토랜드", "https://www.etoland.co.kr/bbs/hit.php"),
    ("와이고수", "https://www.ygosu.com/board/real_article"),
    ("인벤 오픈이슈", "https://www.inven.co.kr/board/webzine/2097"),
]


def robots(url: str) -> dict:
    p = urlparse(url)
    try:
        r = httpx.get(f"{p.scheme}://{p.netloc}/robots.txt", headers={"User-Agent": UA}, timeout=15,
                      follow_redirects=True)
    except Exception as e:  # noqa: BLE001
        return {"err": str(e)[:80]}
    txt = r.text if r.status_code == 200 else ""
    rp = robotparser.RobotFileParser()
    rp.parse(txt.splitlines())
    out = {"status": r.status_code, "star": rp.can_fetch("*", url), "us": rp.can_fetch("minnat-radar", url),
           "ai_blocked": [b for b in AI_BOTS if not rp.can_fetch(b, url)]}
    sig = re.findall(r"(?im)^content-signal:.*$", txt)
    if sig:
        out["signal"] = sig[:2]
    return out


def page(url: str) -> dict:
    try:
        r = httpx.get(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR"}, timeout=20,
                      follow_redirects=True)
    except Exception as e:  # noqa: BLE001
        return {"err": str(e)[:80]}
    t = r.text
    links = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m)).strip() for m in re.findall(r"<a[^>]*>(.*?)</a>", t, re.S)]
    links = [x for x in links if 12 <= len(x) <= 80 and re.search(r"[가-힣]", x)]
    titles = [re.sub(r"<!\[CDATA\[|\]\]>", "", x).strip() for x in re.findall(r"<title>(.*?)</title>", t, re.S)]
    return {"status": r.status_code, "final": str(r.url)[:90], "bytes": len(t), "ko_links": len(links),
            "sample": links[:6], "titles": titles[:8]}


for name, url in TARGETS:
    print("=" * 8, name, url)
    rb = robots(url)
    print(" robots:", json.dumps(rb, ensure_ascii=False))
    if rb.get("star") and rb.get("us"):
        print(" page:  ", json.dumps(page(url), ensure_ascii=False)[:900])
    else:
        print(" page:   (robots 가 막아 읽지 않음)")
    time.sleep(1.5)

if robots("https://trends.google.com/trending/rss?geo=KR").get("us"):
    r = httpx.get("https://trends.google.com/trending/rss?geo=KR", headers={"User-Agent": UA}, timeout=20)
    print("TRENDS RAW:", r.text[:3000])

# 네이버 데이터랩: 이미 있는 네이버 검색 키로 되는지만 본다
cid, sec = os.getenv("NAVER_CLIENT_ID"), os.getenv("NAVER_CLIENT_SECRET")
if cid:
    body = {"startDate": "2026-12-01", "endDate": "2026-12-13", "timeUnit": "date",
            "keywordGroups": [{"groupName": "쿠팡", "keywords": ["쿠팡"]}]}
    r = httpx.post("https://openapi.naver.com/v1/datalab/search", json=body, timeout=20,
                   headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": sec})
    print("DATALAB:", r.status_code, r.text[:400])
