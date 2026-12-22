"""와플보드 목록 커뮤니티 점검 (일회성): robots(우리 UA·AI 봇), 첫 화면에서 정치·시사 게시판 링크 찾기."""
import re
import time
import urllib.robotparser
from urllib.parse import urljoin, urlsplit

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"
AI = ["ClaudeBot", "anthropic-ai", "GPTBot", "CCBot", "Google-Extended"]
SITES = ["https://waffleboard.io/ranking", "https://www.teamblind.com/kr/", "https://www.tossinvest.com/", "https://quasarzone.com/",
         "https://www.dmitory.com/", "https://mania.kr/", "https://www.jobplanet.co.kr/community", "https://everytime.kr/",
         "https://orbi.kr/", "https://www.soccerline.kr/", "https://coinpan.com/", "https://coolenjoy.net/", "https://pgr21.com/",
         "https://hygall.com/", "https://news.hada.io/", "https://www.serieamania.com/", "https://www.38.co.kr/",
         "https://www.paxnet.co.kr/", "https://www.gamemeca.com/", "https://www.thinkpool.com/", "https://okky.kr/",
         "https://te31.com/", "https://community.rememberapp.co.kr/main", "https://www.gamechosun.co.kr/",
         "https://www.thisisgame.com/", "https://www.itooza.com/", "https://cobak.co/", "https://www.autospy.net/",
         "https://coffeechat.kr/", "https://www.playforum.net/", "https://www.kiasportage.net/", "https://www.ddengle.com/",
         "https://kldp.org/", "https://www.dogdrip.net/", "https://web.humoruniv.com/", "https://www.etoland.co.kr/"]
KW = re.compile(r"정치|시사|사회|이슈|토론|정책|뉴스")
BLOCK = ["captcha", "cf-chl", "challenge-platform", "Just a moment"]


def main() -> int:
    c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}, timeout=25, follow_redirects=True)
    for url in SITES:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        print(f"\n=== {url}")
        try:
            r = c.get(base + "/robots.txt")
            txt = r.text if r.status_code == 200 else ""
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(txt.splitlines())
            ours = rp.can_fetch(UA, url) if r.status_code == 200 else r.status_code in (404, 410)
            ai = [b for b in AI if txt and not rp.can_fetch(b, url)]
            sig = re.findall(r"Content-Signal:[^\n]*", txt)
            print(f"robots {r.status_code} ours={ours} ai_blocked={ai} {sig[:1]}")
        except Exception as e:
            print(f"robots ERROR {str(e)[:100]}")
            continue
        if not ours:
            continue
        time.sleep(2)
        try:
            h = c.get(url)
            body = h.text
            hints = [b for b in BLOCK if b.lower() in body.lower()]
            print(f"home {h.status_code} {len(h.content)}B hints={hints}")
            seen = []
            for m in re.finditer(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', body, re.S):
                text = re.sub(r"<[^>]+>|\s+", " ", m.group(2)).strip()
                if KW.search(text) and len(text) <= 20:
                    href = urljoin(str(h.url), m.group(1))
                    if (text, href) not in seen and urlsplit(href).netloc.endswith(p.netloc.replace("www.", "")):
                        seen.append((text, href))
            for t, hr in seen[:12]:
                ok = rp.can_fetch(UA, hr) if txt else True
                print(f"   [{t}] {hr[:110]} robots={'ok' if ok else 'NO'}")
        except Exception as e:
            print(f"home ERROR {str(e)[:100]}")
        time.sleep(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
