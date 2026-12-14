"""커뮤니티 반응 수집 가능성 점검 (출력만, 저장 없음).

각 사이트의 robots.txt 와 목록 페이지 한 장을 GitHub Actions(해외) 에서 받아 본다.
본문은 출력하지 않고 상태 코드·크기·차단 표시만 찍는다.
"""
from __future__ import annotations

import re
import sys
import urllib.robotparser

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"

SITES = {
    "dcinside": ("https://gall.dcinside.com", ["/board/lists/?id=politics", "/mgallery/board/lists/?id=politicalpartys"]),
    "fmkorea": ("https://www.fmkorea.com", ["/politics"]),
    "theqoo": ("https://theqoo.net", ["/hot"]),
    "clien": ("https://www.clien.net", ["/service/board/park"]),
    "ruliweb": ("https://bbs.ruliweb.com", ["/community/board/300148"]),
    "mlbpark": ("https://mlbpark.donga.com", ["/mp/b.php?b=bullpen"]),
    "bobaedream": ("https://www.bobaedream.co.kr", ["/list?code=politic"]),
    "ppomppu": ("https://www.ppomppu.co.kr", ["/zboard/zboard.php?id=issue"]),
    "naver_news": ("https://n.news.naver.com", ["/"]),
    "daum_news": ("https://v.daum.net", ["/"]),
    "youtube": ("https://www.youtube.com", ["/"]),
    "x": ("https://x.com", ["/"]),
}

CHALLENGE = re.compile(r"cf-chl|challenge-platform|Just a moment|captcha|Access Denied|차단|접근이 제한", re.I)


def main() -> int:
    with httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"},
                      timeout=20, follow_redirects=True) as c:
        for name, (base, paths) in SITES.items():
            print(f"\n===== {name} {base}")
            try:
                r = c.get(base + "/robots.txt")
                print(f"robots {r.status_code} {len(r.text)}B")
                lines = [l.strip() for l in r.text.splitlines() if l.strip() and not l.strip().startswith("#")]
                for l in lines[:80]:
                    print("  |", l[:160])
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(r.text.splitlines())
            except Exception as e:  # noqa: BLE001
                print("robots error", type(e).__name__, e)
                rp = None
            for p in paths:
                allowed = rp.can_fetch(UA, base + p) if rp else None
                allowed_star = rp.can_fetch("*", base + p) if rp else None
                try:
                    r = c.get(base + p)
                    body = r.text
                    ch = bool(CHALLENGE.search(body[:20000]))
                    title = re.search(r"<title>(.*?)</title>", body, re.S)
                    print(f"page {p} robots_ok(ua)={allowed} robots_ok(*)={allowed_star} "
                          f"status={r.status_code} final={r.url} size={len(body)} challenge={ch} "
                          f"title={(title.group(1).strip()[:60] if title else '')!r}")
                except Exception as e:  # noqa: BLE001
                    print(f"page {p} robots_ok={allowed} error {type(e).__name__} {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
