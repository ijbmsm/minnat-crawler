"""2차 점검 (일회성): 후보 게시판 쪽을 받아 로그로 내보내고, 첫 화면 링크 목록을 찍는다."""
import base64
import gzip
import re
import time
import urllib.robotparser
from urllib.parse import urljoin, urlsplit

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"
DUMP = [("paxnet_list", "https://www.paxnet.co.kr/tbbs/list?id=N00802"),
        ("paxnet_list_p2", "https://www.paxnet.co.kr/tbbs/list?id=N00802&page=2"),
        ("paxnet_terms", "https://www.paxnet.co.kr/customer/clause"),
        ("pgr_home", "https://pgr21.com/"),
        ("hygall_home", "https://hygall.com/"),
        ("remember_main", "https://community.rememberapp.co.kr/main")]
LINKS = ["https://pgr21.com/", "https://hygall.com/", "https://community.rememberapp.co.kr/main", "https://www.paxnet.co.kr/"]
rps: dict = {}


def ok(c, url):
    p = urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in rps:
        rp = urllib.robotparser.RobotFileParser()
        r = c.get(base + "/robots.txt")
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        rps[base] = rp
    return rps[base].can_fetch(UA, url)


def main() -> int:
    c = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"}, timeout=25, follow_redirects=True)
    bodies = {}
    for key, url in DUMP:
        if not ok(c, url):
            print(f"{key}: robots 불허")
            continue
        r = c.get(url)
        body = r.text
        bodies[url] = body
        print(f"{key}: {r.status_code} {len(r.content)}B final={str(r.url)[:100]}")
        b = base64.b64encode(gzip.compress(body.encode("utf-8"))).decode()
        print(f"B64BEGIN {key}")
        for i in range(0, len(b), 4000):
            print("B64 " + b[i:i + 4000])
        print(f"B64END {key}")
        time.sleep(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
