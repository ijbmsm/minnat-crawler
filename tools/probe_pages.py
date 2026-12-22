"""후보 페이지를 한 번씩 받아 저장한다(파서 작성용, 일회성). robots 가 막는 주소는 받지 않는다."""
import os
import re
import sys
import time
import urllib.robotparser
from urllib.parse import urlsplit

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"
URLS = [
    ("82cook_list", "https://www.82cook.com/entiz/enti.php?bn=15"),
    ("82cook_terms", "https://www.82cook.com/help/raw.php?to=join"),
    ("inven_list", "https://www.inven.co.kr/board/webzine/2097"),
    ("inven_list_p2", "https://www.inven.co.kr/board/webzine/2097?p=2"),
    ("ilbe_list", "https://www.ilbe.com/list/politics"),
    ("ilbe_list_p2", "https://www.ilbe.com/list/politics?page=2"),
    ("ygosu_list", "https://ygosu.com/board/politics"),
    ("instiz_list", "https://www.instiz.net/pt"),
]

robots: dict[str, urllib.robotparser.RobotFileParser] = {}


def allowed(c: httpx.Client, url: str) -> bool:
    base = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    if base not in robots:
        rp = urllib.robotparser.RobotFileParser()
        r = c.get(base + "/robots.txt")
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        robots[base] = rp
        time.sleep(1)
    return robots[base].can_fetch(UA, url)


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else "probe_out"
    os.makedirs(out, exist_ok=True)
    c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}, timeout=25, follow_redirects=True)
    for key, url in URLS:
        try:
            if not allowed(c, url):
                print(f"{key}: robots 불허 {url}")
                continue
            r = c.get(url)
            enc = "euc-kr" if "82cook" in url and b"euc-kr" in r.content[:2000].lower() else (r.encoding or "utf-8")
            body = r.content.decode(enc, errors="replace")
            open(os.path.join(out, key + ".html"), "w").write(body)
            import base64, gzip
            print(f"B64BEGIN {key}")
            b = base64.b64encode(gzip.compress(body.encode("utf-8"))).decode()
            for i in range(0, len(b), 4000):
                print("B64 " + b[i:i + 4000])
            print(f"B64END {key}")
            t = re.search(r"<title>(.*?)</title>", body, re.S | re.I)
            print(f"{key}: {r.status_code} {len(r.content)}B final={str(r.url)[:100]} title={(t.group(1).strip() if t else '')[:80]}")
        except Exception as e:
            print(f"{key}: ERROR {str(e)[:120]}")
        time.sleep(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
