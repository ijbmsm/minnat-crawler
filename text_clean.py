"""수집 단계의 텍스트 정리 — 한 곳에 모은다.

RSS 요약은 HTML 을 그대로 들고 온다(<p>, <img>, &nbsp;, 기자 이메일, "무단 전재 및
재배포 금지"). 그대로 저장하면 분석기 입력이 지저분해지고, 화면에 원문 요약을 대체
표시할 때(집필 실패 시) 태그 조각이 그대로 보인다. 네이버 검색은 <b> 강조 태그를 붙인다.

여기서 하는 일은 **지우기만** 한다. 문장을 고치거나 요약하지 않는다.
"""
from __future__ import annotations

import re
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# 글자 사이에 끼는 인라인 태그는 공백 없이, 문단·줄 태그는 공백으로 지운다
_INLINE_TAG_RE = re.compile(r"</?(?:b|i|em|strong|span|a|u|mark|font)\b[^>]*>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# 본문 끝에 붙는 상투 꼬리표 — 문장 내용이 아니다
_BOILERPLATE = [
    re.compile(r"[ⓒ©]\s*\S+.*?(무단\s*전재|재배포).*$"),
    re.compile(r"(무단\s*전재\s*(및|·)?\s*재배포\s*금지|저작권자\s*[ⓒ©(].*$)"),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),                     # 기자 이메일
    re.compile(r"\[?\s*[가-힣]{2,4}\s*기자\s*\]?\s*=?\s*$"),       # 끝에 붙은 "홍길동 기자"
    re.compile(r"^\s*\(?[가-힣]{2,6}=[가-힣]{2,8}\)?\s*[가-힣]{2,4}\s*기자\s*=\s*"),  # "(서울=연합뉴스) 홍길동 기자 ="
    re.compile(r"\.\.\.\s*$|…\s*$"),                              # 잘린 요약의 말줄임
]

# 제목 앞 머리표. 기사 내용이 아니라 편집 표시다. [단독] 은 정보라 남긴다.
_TITLE_TAG_RE = re.compile(r"^\s*(?:[\[\(【〈<]\s*(?:속보|종합|\d+보|종합\d*보|포토|사진|영상|전문|일문일답|그래픽|이슈|뉴스\s?\w*)\s*[\]\)】〉>]\s*)+")

# 추적용 쿼리 — 같은 기사를 URL 만 다르게 두 번 받는 걸 막는다
_TRACKING_KEYS = ("utm_", "fbclid", "gclid", "igshid")


def clean_text(text: str | None) -> str:
    """HTML 태그·엔티티·상투 꼬리표를 지우고 공백을 정리한다."""
    if not text:
        return ""
    out = unescape(unescape(text))          # &amp;nbsp; 같은 이중 인코딩도 푼다
    out = _INLINE_TAG_RE.sub("", out)
    out = _TAG_RE.sub(" ", out)
    out = out.replace(" ", " ").replace("​", "")
    out = _WS_RE.sub(" ", out).strip()
    for pat in _BOILERPLATE:
        out = pat.sub("", out).strip()
    return _WS_RE.sub(" ", out).strip()


def clean_title(title: str | None) -> str:
    """제목의 태그·엔티티와 [속보]·[종합] 같은 편집 머리표를 지운다."""
    out = clean_text(title)
    out = _TITLE_TAG_RE.sub("", out).strip()
    return out


def normalize_url(url: str | None) -> str:
    """추적 쿼리(utm_* 등)와 #조각을 뗀다. 기사를 가리키는 나머지는 그대로 둔다."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    if not parts.scheme:
        return url.strip()
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith(_TRACKING_KEYS)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
