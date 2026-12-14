"""커뮤니티 반응 수집 가능성 점검 (출력만, 저장 없음).

목록 페이지 HTML 구조를 보기 위해 글 줄 근처를 잘라 찍는다. 글 본문은 받지 않는다.
"""
from __future__ import annotations

import re
import sys

import httpx

UA = "Mozilla/5.0 (compatible; minnat-reactions/0.1; +https://drinkplace.kr/about)"

PAGES = {
    "ruliweb": ("https://bbs.ruliweb.com/community/board/300148", ['class="table_body', 'blocktarget']),
    "bobaedream": ("https://www.bobaedream.co.kr/list?code=politic", ['class="pl14"', 'clistTable', 'bsubject']),
    "ppomppu": ("https://www.ppomppu.co.kr/zboard/zboard.php?id=issue", ['baseList', 'list_vspace', 'class="baseList-title']),
    "clien": ("https://www.clien.net/service/board/park", ['list_item symph_row', 'list_item']),
}


def squash(s: str) -> str:
    s = re.sub(r"<script.*?</script>", "", s, flags=re.S)
    s = re.sub(r"<svg.*?</svg>", "", s, flags=re.S)
    return re.sub(r"\s+", " ", s)


def main() -> int:
    with httpx.Client(headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"},
                      timeout=20, follow_redirects=True) as c:
        for name, (url, markers) in PAGES.items():
            r = c.get(url)
            body = squash(r.text)
            print(f"\n===== {name} {r.status_code} {len(body)} enc={r.encoding}")
            for m in markers:
                idx = [x.start() for x in re.finditer(re.escape(m), body)]
                print(f"-- marker {m!r} count={len(idx)}")
                if len(idx) >= 4:
                    seg = body[idx[3]: idx[3] + 2500]
                    print(seg)
                    break
    return 0


if __name__ == "__main__":
    sys.exit(main())
