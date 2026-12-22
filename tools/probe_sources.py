"""후보 커뮤니티 점검. 커뮤니티 반응 워크플로를 mode=sources 로 돌리면 실행된다. robots.txt 를 먼저 읽고, 허용된 곳만 목록 첫 쪽을 한 번 연다.

출력: 사이트마다 robots 상태 코드, 우리 UA 허용 여부, AI 봇 차단 여부, 목록 첫 쪽 상태·크기·글 링크 수.
로그인·봇 확인이 나오면 그 사실만 적고 더 하지 않는다.
"""
import re
import sys
import time
import urllib.robotparser

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"
AI_BOTS = ["ClaudeBot", "anthropic-ai", "Claude-Web", "GPTBot", "ChatGPT-User", "CCBot", "Google-Extended", "PerplexityBot", "Bytespider"]

CANDIDATES = [
    ("todayhumor", "https://www.todayhumor.co.kr", "/board/list.php?table=sisa&page=1"),
    ("slrclub", "https://www.slrclub.com", "/bbs/zboard.php?id=free"),
    ("82cook", "https://www.82cook.com", "/entiz/enti.php?bn=15"),
    ("instiz", "https://www.instiz.net", "/pt"),
    ("pann", "https://pann.nate.com", "/talk/c20025"),
    ("dcinside", "https://gall.dcinside.com", "/board/lists/?id=politics"),
    ("theqoo", "https://theqoo.net", "/square"),
    ("ilbe", "https://www.ilbe.com", "/list/politics"),
    ("etoland", "https://www.etoland.co.kr", "/bbs/board.php?bo_table=etoboard01"),
    ("inven", "https://www.inven.co.kr", "/board/webzine/2097"),
    ("dogdrip", "https://www.dogdrip.net", "/dogdrip"),
    ("humoruniv", "https://web.humoruniv.com", "/board/humor/list.html?table=pds"),
    ("ygosu", "https://ygosu.com", "/board/politics"),
    ("gasengi", "https://www.gasengi.com", "/main/board.php?bo_table=politics"),
    ("arca", "https://arca.live", "/b/politics"),
    ("ddanzi", "https://www.ddanzi.com", "/free"),
    ("ppomppu", "https://www.ppomppu.co.kr", "/zboard/zboard.php?id=issue"),
    ("fmkorea", "https://www.fmkorea.com", "/politics"),
    ("mlbpark", "https://mlbpark.donga.com", "/mp/b.php?b=bullpen"),
    ("natepann_m", "https://m.pann.nate.com", "/talk/c20025"),
    ("damoang", "https://damoang.net", "/free"),
    ("todayhumor_m", "https://m.todayhumor.co.kr", "/list.php?table=sisa"),
    ("youtube", "https://www.youtube.com", "/"),
    ("reddit", "https://www.reddit.com", "/r/korea/new/"),
]

BLOCK_HINTS = ["captcha", "cf-chl", "challenge-platform", "Just a moment", "로그인이 필요", "보안 문자", "Access Denied", "접근이 차단"]


def main() -> int:
    only = set(sys.argv[1:])
    c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}, timeout=25, follow_redirects=True)
    for key, base, path in CANDIDATES:
        if only and key not in only:
            continue
        print(f"\n=== {key} {base}{path}")
        try:
            r = c.get(base + "/robots.txt")
            print(f"robots: {r.status_code} {len(r.content)}B")
            text = r.text if r.status_code == 200 else ""
        except Exception as e:
            print(f"robots: ERROR {str(e)[:120]}")
            continue
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(text.splitlines())
        ours = rp.can_fetch(UA, base + path) if text else (r.status_code in (404, 410))
        star = rp.can_fetch("*", base + path) if text else ours
        ai_block = [b for b in AI_BOTS if text and not rp.can_fetch(b, base + path)]
        print(f"allowed(our UA)={ours} allowed(*)={star} ai_blocked={ai_block}")
        # robots 원문 요약(앞 40줄)
        for line in text.splitlines()[:40]:
            line = line.strip()
            if line and not line.startswith("#"):
                print("  | " + line[:140])
        if not ours:
            print("list: SKIP (robots 불허)")
            continue
        time.sleep(2)
        try:
            lr = c.get(base + path)
            body = lr.content.decode(lr.encoding or "utf-8", errors="replace")
            hints = [h for h in BLOCK_HINTS if h.lower() in body.lower()]
            links = len(re.findall(r"<a\s", body))
            print(f"list: {lr.status_code} final={str(lr.url)[:120]} {len(lr.content)}B links={links} hints={hints}")
            title = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
            print(f"title: {(title.group(1).strip() if title else '')[:100]}")
        except Exception as e:
            print(f"list: ERROR {str(e)[:120]}")
        time.sleep(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
