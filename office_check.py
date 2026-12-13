"""직함 사실 검사 — 대통령이 아닌 사람을 대통령이라 부르는 문장을 잡는다.

## 왜 필요한가

한국 기사는 대통령을 "이 대통령", "李대통령" 처럼 성으로만 부른다. 모델이 이 약칭을
실명으로 풀면서 성이 같은 다른 정치인을 고른다. 2026-09~10 운영 데이터에서
"이준석 대통령" 이 들어간 사건 제목·요약이 17건, 사안 9건, 장 7건이었다.
일부는 행위자까지 이준석으로 저장돼 진영이 뒤집혔다(대통령 일정이 빨강으로).

`actor_resolver.resolve_actor` 는 **행위자 이름**만 본문과 대조한다. 집필(writer)과
사안 원고(storyline_author)가 쓴 **문장**은 아무도 보지 않았다. 이 모듈이 그 문장을 본다.

## 규칙

"{이름} 대통령" · "{이름} 전 대통령" 의 {이름} 이 정치인 DB 에 있고, 그 사람의 DB 직책이
대통령도 전 대통령도 아니고, 역대 대통령 명단에도 없으면 틀린 문장이다.
DB 에 없는 이름(외국 정상 등)은 판단하지 않는다 — 모르는 것은 건드리지 않는다.

"대통령실", "대통령 후보", "대통령 권한대행" 처럼 직함이 아닌 합성어는 제외한다
("이준석 대통령 후보" 는 2025 년에 사실이었다).
"""
import re

# 역대 대통령. DB 에 '전 대통령' 으로 없을 수 있어 따로 둔다.
FORMER_PRESIDENTS = frozenset({
    "이승만", "윤보선", "박정희", "최규하", "전두환", "노태우", "김영삼",
    "김대중", "노무현", "이명박", "박근혜", "문재인", "윤석열",
})

PRESIDENT_POSITIONS = ("대통령", "전 대통령")

# 직함 뒤에 붙으면 직함이 아니라 합성어다
_NOT_A_TITLE = (
    r"(?!\s?(?:실|비서|직속|선거|후보|예비|당선|권한|기록|경호|특보|특사|소속|"
    r"배우자|부인|직|령|선|궁|중심|제|탄핵|임기|취임|출마))"
)

# 성(姓) 약칭: "이 대통령", "李대통령", "李 대통령"
_HANJA = {"李": "이", "尹": "윤", "文": "문", "朴": "박", "金": "김", "盧": "노", "全": "전"}


def _pattern(names) -> re.Pattern | None:
    names = sorted((n for n in names if n), key=len, reverse=True)
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in names)
    return re.compile(rf"(?<![가-힣])({alt})\s?(전\s?)?대통령{_NOT_A_TITLE}")


def is_president(name: str, positions: dict[str, str]) -> bool:
    return positions.get(name) in PRESIDENT_POSITIONS or name in FORMER_PRESIDENTS


def wrong_president_titles(text: str, positions: dict[str, str]) -> list[str]:
    """대통령이 아닌 정치인을 대통령이라 부른 구절을 돌려준다. 없으면 []."""
    if not text or not positions:
        return []
    pat = _pattern(positions.keys())
    if pat is None:
        return []
    return [m.group(0) for m in pat.finditer(text) if not is_president(m.group(1), positions)]


def current_president(positions: dict[str, str]) -> str:
    """DB 직책이 '대통령' 인 사람. 정확히 한 명일 때만."""
    found = [n for n, p in positions.items() if p == "대통령"]
    return found[0] if len(found) == 1 else ""


def _source_calls_president_by_surname(source: str, surname: str, president: str) -> bool:
    if president and president in source:
        return True
    for m in re.finditer(r"([가-힣一-鿿])\s?대통령", source or ""):
        if _HANJA.get(m.group(1), m.group(1)) == surname:
            return True
    return False


def repair_president_titles(
    text: str, positions: dict[str, str], source: str,
) -> tuple[str, list[str], list[str]]:
    """틀린 대통령 호칭을 고칠 수 있으면 고친다.

    고칠 수 있는 경우는 하나뿐이다: 틀린 이름이 현직 대통령과 **성이 같고**,
    원문이 대통령을 그 성으로(또는 실명으로) 부른다. "이 대통령" 을 이준석으로
    잘못 푼 경우다. 그 밖에는 무엇이 맞는지 모르므로 고치지 않는다.

    Returns:
        (고친 텍스트, 고친 구절들, 못 고친 구절들)
    """
    bad = wrong_president_titles(text, positions)
    if not bad:
        return text, [], []
    president = current_president(positions)
    fixed, unresolved = [], []
    out = text
    for phrase in dict.fromkeys(bad):
        name = re.match(r"[가-힣]+", phrase).group(0)
        if (
            president
            and name[0] == president[0]
            and _source_calls_president_by_surname(source, president[0], president)
        ):
            out = re.sub(
                rf"(?<![가-힣]){re.escape(name)}\s?(?:전\s?)?대통령{_NOT_A_TITLE}",
                f"{president} 대통령", out,
            )
            fixed.append(phrase)
        else:
            unresolved.append(phrase)
    return out, fixed, unresolved
