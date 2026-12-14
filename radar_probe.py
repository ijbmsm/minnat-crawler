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
    ("루리웹 베스트 전체", "https://bbs.ruliweb.com/best/all"),
    ("보배드림 베스트", "https://www.bobaedream.co.kr/list?code=best"),
    ("뽐뿌 HOT", "https://www.ppomppu.co.kr/hot.php"),
    ("82쿡 자유", "https://www.82cook.com/entiz/enti.php?bn=15"),
    ("인벤 오픈이슈", "https://www.inven.co.kr/board/webzine/2097"),
    ("인스티즈 HOT", "https://www.instiz.net/hot.htm"),
    ("더쿠 HOT", "https://theqoo.net/hot"),
    ("디시 실베", "https://gall.dcinside.com/board/lists/?id=dcbest"),
    ("와이고수", "https://www.ygosu.com/board/real_article"),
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
    pairs = []
    for href, inner in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()
        if 6 <= len(txt) <= 120 and re.search(r"[가-힣]", txt):
            pairs.append((href[:110], txt[:70]))
    return {"status": r.status_code, "final": str(r.url)[:90], "bytes": len(t), "pairs": pairs[:70]}


for name, url in TARGETS:
    print("=" * 8, name, url)
    rb = robots(url)
    print(" robots:", json.dumps(rb, ensure_ascii=False))
    if rb.get("star") and rb.get("us"):
        print(" page:  ", json.dumps(page(url), ensure_ascii=False, indent=0)[:9000])
    else:
        print(" page:   (robots 가 막아 읽지 않음)")
    time.sleep(1.5)

