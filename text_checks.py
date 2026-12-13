"""생성 문장을 원문에 대어 보는 검사 — 원고 검수(storyline_structure)와 기사 검사(article_check)가 같이 쓴다.

LLM 이 쓴 문장은 두 가지로 틀린다.
  1) 원문에 없는 말을 한다 — 이름·숫자·날짜가 바뀌거나, 근거 없는 문장이 끼어든다.
  2) 사람이 쓴 글처럼 읽히지 않는다 — "귀추가 주목된다", "한편," 으로 시작하는 문장의 반복.

여기 있는 건 둘 다 **규칙**이다. 의미를 판정하지 않고, 원문에 없는 말과 정해진 상투어만 찾는다.
그래서 놓치는 게 있어도 같은 입력에 매번 같은 답을 내고, 테스트로 고정할 수 있다.
"""
import re

# ── 낱말 ─────────────────────────────────────────────────────────────

JOSA = (
    "에서는", "으로는", "에게서", "이라며", "이라고", "이라는", "하겠다고", "했다고", "한다고",
    "에서", "에게", "으로", "까지", "부터", "처럼", "보다", "이나", "이며", "라며", "라고", "라는",
    "했다", "한다", "됐다", "된다", "했고", "하고", "하며", "이다", "였다",
    "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과", "도", "만",
)

# 근거로 치지 않는 말 — 어느 정치 기사에나 나온다
STOP = {
    "그리고", "그러나", "하지만", "이후", "당시", "이번", "지난", "다음", "이듬해", "그해", "이날",
    "사건", "사안", "관련", "대해", "위해", "통해", "따라", "있다", "없다", "했다", "됐다", "밝혔다",
    "말했다", "주장했다", "것으로", "것이", "등을", "국회", "정부", "의원", "대표", "위원장",
    "민주당", "국민의힘", "여당", "야당", "여야", "검찰은", "법원은", "그는", "이에", "한편", "아울러",
}

_WORD = re.compile(r"[가-힣A-Za-z]{2,}")


def _strip(w: str) -> str:
    for j in JOSA:
        if len(w) - len(j) >= 2 and w.endswith(j):
            return w[: -len(j)]
    return w


def words(text: str) -> set[str]:
    """내용어 집합 — 두 글자 이상, 조사 떼고, 흔한 말 빼고."""
    out = set()
    for raw in _WORD.findall(text or ""):
        w = _strip(raw)
        if len(w) >= 2 and w not in STOP and raw not in STOP:
            out.add(w)
    return out


def same_word(a: str, b: str) -> bool:
    """"검찰" 과 "검찰총장" 은 같은 말로 본다. 짧은 쪽이 두 글자 이상이고 앞머리가 같을 때만."""
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 2 and long_.startswith(short)


def overlap(text: str, source: str) -> list[str]:
    """text 의 내용어 중 source 에도 나오는 것."""
    src = words(source)
    return sorted(w for w in words(text) if any(same_word(w, s) for s in src))


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|\n+", (text or "").strip())
    return [p.strip() for p in parts if len(p.strip()) >= 4]


def grounded(sentence: str, source: str, min_shared: int = 1) -> bool:
    """문장이 원문과 내용어를 min_shared 개 이상 공유하는가. 내용어가 아예 없는 짧은 문장은 통과."""
    ws = words(sentence)
    if not ws:
        return True
    return len(overlap(sentence, source)) >= min(min_shared, len(ws))


# ── 이름·숫자·날짜 ───────────────────────────────────────────────────

_NUM = re.compile(r"\d[\d,.]*")
_DATE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일|(\d{4})\s*년")
_QUOTE = re.compile(r"[\"“”‘’']([^\"“”‘’']{2,40})[\"“”‘’']")
# 직함 앞의 사람 이름 — "한동훈 대표", "정청래 의원"
_TITLED = re.compile(
    r"([가-힣]{2,4})\s*(?:전\s*)?(?:대표|의원|장관|위원장|원내대표|대통령|총리|후보자?|시장|지사|대법원장|검찰총장|최고위원|대변인)"
)


def _norm_num(s: str) -> str:
    return s.replace(",", "").rstrip(".")


def entities(text: str) -> dict[str, set[str]]:
    return {
        "numbers": {_norm_num(n) for n in _NUM.findall(text or "") if _norm_num(n)},
        "names": {m for m in _TITLED.findall(text or "")},
        "quotes": {q.strip() for q in _QUOTE.findall(text or "")},
    }


def entity_mismatches(text: str, source: str) -> list[str]:
    """생성문에 나온 이름·숫자·따옴표 인용이 원문에 있는가. 없으면 그 표기를 돌려준다."""
    got, src = entities(text), entities(source)
    src_flat = re.sub(r"\s+", "", source or "")
    bad: list[str] = []
    for n in sorted(got["numbers"]):
        if n not in src["numbers"] and n not in src_flat:
            bad.append(f"숫자 {n}")
    for name in sorted(got["names"]):
        if name not in src_flat:
            bad.append(f"이름 {name}")
    for q in sorted(got["quotes"]):
        if re.sub(r"\s+", "", q) not in src_flat:
            bad.append(f"인용 \"{q}\"")
    return bad


# ── 상투어·문체 ──────────────────────────────────────────────────────

CLICHES = (
    "귀추가 주목", "주목된다", "파장이 일", "파장이 예상", "시사하는 바", "이는 ~을 의미",
    "의미를 갖는다", "의미를 가진다", "귀추", "주목할 만하", "눈길을 끈", "관심이 쏠리",
    "논란이 일고 있다", "논란이 거세", "향후 귀추", "결과가 주목", "행보가 주목",
    "에 있어서", "을 가지고 있", "를 가지고 있", "라고 할 수 있다", "것으로 보인다",
    "것으로 풀이된다", "것으로 분석된다", "적지 않은", "불가피할 전망", "~게이트", "파문",
)

# 문장 첫머리에 반복되면 기계 글처럼 읽히는 접속어
CONNECTORS = ("한편", "이에 따라", "아울러", "또한", "이와 함께", "특히", "이에", "더불어")


def cliches_in(text: str) -> list[str]:
    t = text or ""
    return [c for c in CLICHES if c.replace("~", "") in t]


def connector_share(text: str) -> float:
    ss = sentences(text)
    if not ss:
        return 0.0
    hits = sum(1 for s in ss if s.lstrip("\"'“ ").startswith(CONNECTORS))
    return hits / len(ss)


def repeated_endings(text: str, run: int = 3) -> list[str]:
    """같은 끝말("했다.")이 run 번 이상 연달아 나오면 그 끝말."""
    ends = [re.sub(r"[.!?]+$", "", s)[-2:] for s in sentences(text)]
    out, streak = [], 1
    for i in range(1, len(ends)):
        streak = streak + 1 if ends[i] == ends[i - 1] and ends[i] else 1
        if streak == run:
            out.append(ends[i])
    return out


def style_problems(text: str) -> list[str]:
    """사람이 쓴 글처럼 읽히지 않게 만드는 것들."""
    probs = [f"상투어 '{c}'" for c in cliches_in(text)]
    ss = sentences(text)
    if len(ss) >= 3 and connector_share(text) > 0.34:
        probs.append("문장 첫머리 접속어가 잦다")
    probs += [f"같은 끝말 '{e}' 이 세 번 연달아" for e in repeated_endings(text)]
    return probs
