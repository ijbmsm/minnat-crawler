"""쉽게 보기 · 용어 풀이 — 정치를 몰라도 사안과 기사를 읽고 "아 이런 거구나" 하게.

정치·정책 뉴스를 처음 읽는 사람은 같은 질문을 반복한다.
  1) 이게 무슨 뜻이지?   — 재가, 청문보고서, 본회의 같은 말을 모른다
  2) 이게 뭔데?          — 누가 무엇을 했는지 한 번에 안 잡힌다
  3) 그래서 왜 중요해?   — 나한테 뭐가 달라지는지 모른다
  4) 다음엔 어떻게 돼?   — 이 일이 어디로 가는지 모른다

그래서 세 가지를 만든다.
  · storylines.easy — 사안마다 한 줄로 · 왜 중요해 · 다음엔 (중학생이 읽는 말로)
  · issues.easy     — 기사마다 한 줄로 · 왜 중요해 (다음엔은 기사에 나온 경우만)
  · glossary_terms  — 어려운 말 사전. 한 번 만들어 모든 화면이 같이 쓴다 (사이트가 글에서 찾아 눌러 보게 한다).

## 원칙
- 자료(사안 요약·흐름·기사 요약)에 있는 사실만. 숫자·날짜·사람 이름은 자료에 있어야 한다 (규칙으로 검사).
- 어느 편도 들지 않는다. 평가어·감정을 돋우는 말·AI 상투어를 쓰지 않는다 (규칙으로 검사).
- "다음엔" 은 자료에 일정이 나오면 그것을, 없으면 이런 일이 보통 어떻게 흘러가는지 제도 절차를 쓴다.
  절차 설명은 "보통은 ~" 으로 시작해 예정된 일처럼 읽히지 않게 한다.
- 사전 풀이는 일반적인 뜻만. 지금 사안의 사람·정당·사건을 넣지 않는다.

## 모델
- 사안 쉬운 설명: Sonnet 5.5 (QUALITY_MODEL) + 교열 한 번. 2026-12-14 --eval(사안 6개)에서 Haiku 는 여야를 뒤바꾸거나 연도를 틀렸다.
- 기사 쉬운 설명: Haiku 5.5 (FAST_MODEL). 기사 수가 많고 한 건이 짧아 작은 모델로 충분했다 (본문이 짧은 기사는 건너뛴다).
- 사전 풀이: Sonnet 5.5 (QUALITY_MODEL). 한 낱말에 한 번만 만들어 계속 쓰므로 정확도를 우선한다.

CLI:
  python easy_explain.py --glossary --seed --apply          # 기본 낱말 사전
  python easy_explain.py --glossary --pending --apply       # 쉬운 설명이 찾은 새 낱말
  python easy_explain.py --stories --slug a,b               # 미리 보기
  python easy_explain.py --stories --stale --apply          # 흐름이 바뀐 사안 다시 쓰기
  python easy_explain.py --articles --missing --days 3 --apply
  python easy_explain.py --eval --slug a,b                  # 모델 비교 + 중학생 독자 시험
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
VERSION = 1

# ── 기본 사전 낱말 ───────────────────────────────────────────────────────────
# 정치·정책 기사에 자주 나오는데 처음 읽는 사람이 막히는 말. 풀이는 모델이 쓰고, 낱말은 사람이 골랐다.
SEED_TERMS = [
    # 국회
    "본회의", "상임위원회", "법제사법위원회", "예산결산특별위원회", "소위원회", "국정감사", "국정조사",
    "인사청문회", "청문보고서", "인사청문경과보고서", "교섭단체", "원내대표", "원내대변인", "국회의장",
    "필리버스터", "무제한 토론", "패스트트랙", "신속처리안건", "직권상정", "법안 발의", "대표발의",
    "의결", "가결", "부결", "정족수", "재적의원", "표결", "재의결", "재의요구", "거부권", "본회의 상정",
    "특별법", "특검법", "특별검사", "국정조사특위", "윤리특별위원회", "징계안", "제명", "탄핵소추",
    "탄핵소추안", "탄핵심판", "해임건의안", "체포동의안", "불체포특권", "면책특권", "시정연설",
    "예산안", "추가경정예산", "추경", "감액", "증액", "예비비", "특별교부세", "보통교부세", "국고보조금",
    # 대통령·정부
    "재가", "임명", "지명", "지명 철회", "내정", "국무회의", "국무위원", "국무총리", "장관", "차관",
    "대통령실", "청와대", "비서실장", "수석비서관", "대변인", "개각", "경질", "사의", "사의 수용",
    "대통령령", "시행령", "행정명령", "공포", "시행", "입법예고", "규제", "인허가", "공공기관",
    "감사원", "공직자윤리위원회", "고위공직자범죄수사처", "공수처", "국가정보원", "행정안전부",
    "기획재정부", "계엄", "비상계엄", "계엄 해제",
    # 사법·수사
    "기소", "불기소", "기소유예", "구속", "불구속", "구속영장", "영장실질심사", "압수수색", "소환",
    "피의자", "피고인", "참고인", "공소시효", "1심", "항소", "항소심", "상고", "상고심", "파기환송",
    "선고", "집행유예", "징역", "벌금형", "무죄", "유죄", "확정판결", "헌법재판소", "위헌", "헌법불합치",
    "권한쟁의", "가처분", "대법원장", "제청", "임명제청", "사법부", "검찰총장", "수사권", "기소권",
    # 선거·정당
    "공천", "경선", "전당대회", "최고위원", "비상대책위원회", "당대표", "원내", "원외", "보궐선거",
    "재보궐선거", "선거관리위원회", "공직선거법", "정치자금법", "후원회", "당론", "탈당", "복당", "합당",
    # 경제·외교·정책
    "CPTPP", "FTA", "관세", "무역수지", "기준금리", "물가상승률", "재정적자", "국가채무", "세수",
    "세액공제", "직불금", "공익직불금", "보조금", "최저임금", "연금개혁", "국민연금", "건강보험료",
    "부동산 공급", "종합부동산세", "양도소득세", "가상자산", "가상자산 과세", "공매도", "G20", "정상회담",
    "한미동맹", "방위비 분담금", "비준", "비준동의안", "남북관계", "9·19 군사합의", "DMZ",
]

# 감정을 돋우거나 한쪽으로 기울이는 말 (토론과 같은 목록에 쉬운 설명용을 더했다)
LOADED_WORDS = [
    "과연", "도대체", "어떻게 감히", "말이 되나", "용납", "망언", "막말", "궤변", "꼼수", "독재", "폭거",
    "내로남불", "적반하장", "충격", "참사", "역대급", "개돼지", "선동", "매국", "빨갱이", "토착왜구",
    "발목잡기", "몽니", "날치기", "방탄", "꼼수", "무리수", "폭주", "횡포", "갑질", "황당",
]
# 사람이 쓴 글로 안 읽히게 하는 상투어 — 쉬운 설명은 특히 말투가 들통나기 쉽다
CLICHES = [
    "귀추가 주목", "주목된다", "주목돼요", "주목받고", "관심이 쏠", "이목이 집중", "중요한 의미", "의미가 있어요",
    "시사하는 바", "시사해요", "~할 수 있습니다", "라고 할 수 있어요", "라고 볼 수 있어요", "한편,", "결론적으로",
    "요약하자면", "쉽게 말해", "쉽게 말하면", "간단히 말해", "다시 말해", "즉,", "중요한 이유는", "핵심은",
    "눈여겨볼", "지켜볼 필요", "살펴볼 필요", "여러분", "우리 모두", "궁금하시", "알아볼까요", "볼까요",
]
PARTY_SIDE_WORDS = ["옳다", "잘못했", "잘했", "문제가 많", "책임이 크", "비판받아 마땅", "정당하다"]

ROLE_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,4})\s*(?:전\s*)?(대통령|장관|후보자|의원|대표|위원장|총리|대법원장|원내대표|비서실장|수석|대변인|검찰총장|지사|시장)"
)
# 직함 앞에 오지만 사람 이름이 아닌 말
NOT_NAMES = {
    "누가", "누구", "어느", "새로운", "새로", "다음", "이번", "지난", "현직", "전직", "당시", "해당", "차기", "신임",
    "국회", "정부", "여당", "야당", "여야", "각", "모든", "어떤", "그", "이", "현재", "지금", "후임", "전임",
    "후보", "부처", "담당", "주무", "관련", "같은", "다른", "새",
}
# 이름이 아니라 말끝이 직함 앞에 온 경우 ("보고서를 내지 않아도 대통령이")
NOT_NAME_ENDINGS = ("아도", "어도", "해도", "라도", "고", "는", "을", "를", "의", "에", "며", "면", "요", "게", "다", "했", "할", "된", "인",
                    "와", "과", "당", "측", "들", "회", "도", "서", "로")
# 이름일 수 있는 첫 글자 — "채택돼도 대통령이" 같은 말끝을 사람으로 잘못 잡지 않게, 성씨로 시작하는 3글자만 본다
SURNAMES = set("김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류나진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉")
DOUBLE_SURNAMES = ("남궁", "황보", "제갈", "선우", "독고", "사공", "서문")
# 쓴 글이 "자료"·"기사"를 가리키면 읽는 사람에게는 뜬금없다
META_WORDS = ["자료에", "자료는", "자료로", "본문", "기사에 따르면", "기사에는", "기사가 됐", "기사가 나왔", "기사로 나왔", "보도에 따르면"]
NUM_RE = re.compile(r"\d[\d,.]*")
MD_RE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
DAY_RE = re.compile(r"(?<![\d월])(\d{1,2})\s*일(?!\s*(?:만|간|째|동안|이내))")
HANGUL = re.compile(r"[가-힣]")


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def kst_today() -> date:
    return datetime.now(KST).date()


# ── 모델 호출 ────────────────────────────────────────────────────────────────

_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic

        from config import ANTHROPIC_API_KEY
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


USAGE = {"in": 0, "out": 0, "calls": 0, "by_model": {}}
# 예산 문(api_budget)이 호출을 막으면 여기에 사유가 쌓인다. 막힌 실행은 실패가 아니다 —
# 우선순위가 낮은 일이 한도에서 멈추는 건 의도한 동작이라 워크플로를 빨갛게 만들지 않는다.
BUDGET_STOP: list[str] = []


def _note_usage(model: str, resp) -> None:
    u = getattr(resp, "usage", None)
    if not u:
        return
    i, o = getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0
    USAGE["in"] += i
    USAGE["out"] += o
    USAGE["calls"] += 1
    m = USAGE["by_model"].setdefault(model, [0, 0])
    m[0] += i
    m[1] += o


def cost_line() -> str:
    from model_caps import PRICES
    usd = 0.0
    for m, (i, o) in USAGE["by_model"].items():
        pi, po = PRICES.get(m, (0, 0))
        usd += i / 1e6 * pi + o / 1e6 * po
    return f"호출 {USAGE['calls']}회 · 입력 {USAGE['in']:,} · 출력 {USAGE['out']:,} 토큰 · 약 ${usd:.3f}"


def call_json(model: str, system: str, prompt: str, schema: dict, max_tokens: int = 4000) -> dict | None:
    """structured outputs 로 JSON 하나를 받는다. 거절이면 대체 모델로 한 번 더. 실패하면 None."""
    from model_caps import QUALITY_FALLBACK_MODEL, cached_system, is_refusal, json_output, no_thinking_kwargs, text_of
    for attempt, m in enumerate((model, model)):
        try:
            resp = _get_client().messages.create(
                model=m, max_tokens=max_tokens, system=cached_system(system),
                messages=[{"role": "user", "content": prompt}],
                output_config=json_output(schema), **no_thinking_kwargs(m),
            )
            _note_usage(m, resp)
            if is_refusal(resp) and m != QUALITY_FALLBACK_MODEL:
                resp = _get_client().messages.create(
                    model=QUALITY_FALLBACK_MODEL, max_tokens=max_tokens, system=cached_system(system),
                    messages=[{"role": "user", "content": prompt}],
                    output_config=json_output(schema),
                )
                _note_usage(QUALITY_FALLBACK_MODEL, resp)
            if getattr(resp, "stop_reason", None) == "max_tokens":
                max_tokens *= 2
                continue
            raw = text_of(resp)
            s, e = raw.find("{"), raw.rfind("}")
            return json.loads(raw[s:e + 1] if 0 <= s < e else raw)
        except Exception as ex:  # 네트워크·형식 오류 — 한 번 더
            from api_budget import BudgetExceeded
            if isinstance(ex, BudgetExceeded):
                # 예산 문이 막은 것 — 다시 해도 같다. 이번 실행의 나머지도 건너뛴다.
                if not BUDGET_STOP:
                    print(f"  [easy] 예산 한도로 멈춤: {str(ex)[:160]}")
                BUDGET_STOP.append(str(ex))
                return None
            print(f"  [easy] 호출 실패({attempt + 1}): {str(ex)[:160]}")
    return None


# ── 공통 검사 ────────────────────────────────────────────────────────────────

def allowed_numbers(source: str, dates: list[date]) -> set[str]:
    """쉬운 설명에 써도 되는 숫자 — 자료에 나온 숫자와 자료 날짜의 월·일."""
    nums = {n.replace(",", "") for n in NUM_RE.findall(source)}
    for d in dates:
        nums.update({str(d.month), str(d.day), str(d.year)})
    return nums


def _num_key(n: str) -> str:
    """"3.50" 과 "3.5" 를 같게 본다. 소수점 뒤의 0 만 지운다.
    예전엔 정수 끝의 0 까지 지워서 "30" 이 "3" 이 되었다 — 자료 머리의 '오늘: 2026-12-30' 때문에
    매달 10·20·30일엔 자료에 없는 "3조 원" 이 검사를 통과했고, 그 날은 테스트가 깨져 크롤이 멈췄다(2026-12-30)."""
    n = n.replace(",", "").rstrip(".")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n


def check_text(text: str, source: str, dates: list[date], field: str) -> list[str]:
    """자료에 없는 숫자·이름, 평가어, 상투어를 찾는다. 빈 목록이면 통과."""
    problems: list[str] = []
    if not text:
        return problems
    ok = {_num_key(x) for x in allowed_numbers(source, dates)}
    for n in NUM_RE.findall(text):
        n = n.replace(",", "").rstrip(".")
        if n and _num_key(n) not in ok:
            problems.append(f"{field}: 자료에 없는 숫자 '{n}'")
    src = _squash(source)
    for name, role in ROLE_RE.findall(text):
        if name in NOT_NAMES or name.endswith(NOT_NAME_ENDINGS):
            continue
        if name in src:
            # 아는 사람에게 자료에 없는 직함을 붙이면 사실이 바뀐다 ("강훈식 검찰총장")
            if role not in src:
                problems.append(f"{field}: 자료에 없는 직함 '{name} {role}'")
            continue
        looks_like_name = (len(name) == 3 and name[0] in SURNAMES) or (len(name) == 4 and name[:2] in DOUBLE_SURNAMES)
        if looks_like_name:
            problems.append(f"{field}: 자료에 없는 사람 '{name}'")
    t = _squash(text)
    for w in LOADED_WORDS + PARTY_SIDE_WORDS:
        if _squash(w) in t:
            problems.append(f"{field}: 평가·감정 표현 '{w}'")
    for w in CLICHES:
        if _squash(w.replace("~", "")) in t:
            problems.append(f"{field}: 상투어 '{w}'")
    for w in META_WORDS:
        if _squash(w) in t:
            problems.append(f"{field}: 자료·기사를 가리키는 말 '{w}' — 내용만 쓴다")
    return problems


def check_terms(terms: list, source: str, names: set[str]) -> list[str]:
    """쉬운 설명이 찾은 어려운 말 — 자료에 그대로 있고, 사람 이름·정당이 아닌 것만."""
    src = _squash(source)
    out = []
    for t in terms or []:
        t = re.sub(r"\s+", " ", str(t)).strip().strip("'\"‘’“”")
        if not (2 <= len(t) <= 20) or _squash(t) not in src:
            continue
        if t in names or any(t.startswith(n) for n in names if len(n) >= 2):
            continue
        if t in ("더불어민주당", "민주당", "국민의힘", "조국혁신당", "개혁신당", "진보당"):
            continue
        if t not in out:
            out.append(t)
    return out[:10]


def sentence_stats(text: str) -> tuple[int, float]:
    """문장 수와 문장 평균 글자 수 — 읽기 쉬움을 재는 거친 잣대."""
    sents = [s for s in re.split(r"(?<=[.?!요다])\s+", text.strip()) if HANGUL.search(s)]
    if not sents:
        return 0, 0.0
    return len(sents), sum(len(s) for s in sents) / len(sents)


STYLE_RULES = """## 말투
- 해요체로, 중학교 2학년이 처음 읽어도 아는 말로 쓴다. 한 문장은 짧게(40자 안팎), 한 문장에 한 가지만.
- 어려운 말(재가, 청문보고서, 본회의, 기소, 교부세 같은 말)은 되도록 쉬운 말로 바꿔 쓴다.
  꼭 써야 하면 그대로 쓰되 terms 에 넣는다 — 화면이 그 말을 눌러 뜻을 보게 해 준다.
- 사실만 쓴다. 자료에 없는 숫자·날짜·사람·효과를 만들지 않는다. 날짜는 자료에 있는 날만 "12월 10일" 처럼.
- 어느 편도 들지 않는다. 누가 옳다·잘못했다, 평가어(막말·꼼수·폭거 등), 감정을 돋우는 말을 쓰지 않는다.
  다툼은 "A는 ~라고, B는 ~라고 해요" 처럼 양쪽을 같은 무게로.
- 상투어 금지: "주목돼요", "중요한 의미가 있어요", "쉽게 말해", "핵심은", "한편", "여러분", "~할 수 있습니다",
  "~라고 볼 수 있어요", "지켜볼 필요가 있어요". 첫머리에 "이 사안은", "이 기사는" 을 쓰지 않는다. 바로 내용으로.
- 혐의는 혐의로 쓴다 ("~한 혐의를 받아요"). 확정되지 않은 일을 사실처럼 쓰지 않는다.
  "추정", "의혹", "가능성", "~할 전망" 은 그 말을 살려 쓴다 ("지뢰 추정 폭발", "~할 것으로 정부는 분석했어요").
- 효과·영향은 자료에 있는 쪽을 모두 쓴다. 이득과 피해, 찬성과 반대가 둘 다 자료에 있으면 하나만 고르지 않는다.
- 직함은 자료에 적힌 그대로 쓴다. 자료에 없는 직함·소속을 붙이지 않는다.
- "자료에", "기사에 따르면", "본문" 처럼 글의 출처를 가리키지 않는다. 내용만 쓴다.
"""


# ── 사안 ────────────────────────────────────────────────────────────────────

STORY_SYSTEM = """너는 정치 뉴스를 처음 보는 사람에게 설명해 주는 편집자다. 한 사안의 요약과 날짜별 흐름을 받아,
정치를 전혀 몰라도 "아, 이런 일이구나" 하고 알 수 있게 세 가지를 쓴다.

## 쓸 것
- one_line (한 줄로): 무슨 일인지. 누가 무엇을 했고 무엇 때문에 다투는지. 1~2문장, 90자 이내.
- why (왜 중요해): 보통 사람에게 무엇이 달라지는지 — 돈(세금·지원금·가격), 규칙(법·제도), 생활(일자리·안전·서비스) 중
  자료로 말할 수 있는 것. 생활에 바로 닿는 게 없으면 솔직하게 "당장 생활이 바뀌는 일은 아니에요" 라고 하고,
  왜 사람들이 신경 쓰는지(나라 일을 누가 어떻게 맡는지, 규칙이 지켜지는지 등)를 쓴다. 2~3문장, 150자 이내.
- next (다음엔): 이 일이 다음에 어떻게 되는지.
  · 자료에 예정된 일·일정이 나오면 그것을 쓰고 next_kind="scheduled".
  · 없으면 이런 일이 보통 어떤 절차로 흘러가는지 일반적인 제도를 "보통은 ~" 으로 시작해 쓰고 next_kind="procedure".
    (예: "보통은 국회가 보고서를 못 내도 대통령이 장관을 임명할 수 있어요.") 이때 날짜·결과를 예측하지 않는다.
  · 이미 끝난 사안이라 남은 일이 없으면 next="" , next_kind="none".
  2문장, 120자 이내.
- terms: 위 세 글이 아니라 **자료(요약·흐름)** 에 나오는 말 중 중학생이 모를 정치·법·경제 용어. 자료에 적힌 그대로, 최대 8개.
  사람 이름·정당 이름은 넣지 않는다.

""" + STYLE_RULES

STORY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["one_line", "why", "next", "next_kind", "terms"],
    "properties": {
        "one_line": {"type": "string"},
        "why": {"type": "string"},
        "next": {"type": "string"},
        "next_kind": {"type": "string", "enum": ["scheduled", "procedure", "none"]},
        "terms": {"type": "array", "items": {"type": "string"}},
    },
}

LIMITS = {"one_line": 120, "why": 200, "next": 170}


def flow_key(title: str, flow: dict | None, status: str | None) -> str:
    """흐름이 바뀌었는지 보는 지문 — 요약·줄 수·마지막 줄·상태."""
    f = flow or {}
    s = f.get("summary") or {}
    beats = f.get("beats") or []
    last = beats[-1] if beats else {}
    blob = json.dumps([VERSION, title, status, s.get("what"), s.get("now"), s.get("as_of"), len(beats),
                       last.get("date"), last.get("text")], ensure_ascii=False)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def _beat_date(b: dict) -> date | None:
    try:
        return date.fromisoformat(str(b.get("date"))[:10])
    except ValueError:
        return None


def story_source(title: str, flow: dict | None, status: str | None, max_beats: int = 40) -> tuple[str, list[date]]:
    """모델에 주는 자료이자 검사 기준. (글, 자료에 나온 날짜들)"""
    f = flow or {}
    s = f.get("summary") or {}
    beats = sorted(f.get("beats") or [], key=lambda b: str(b.get("date") or ""))
    if len(beats) > max_beats:
        # 앞 10줄 + 최근 줄 — 시작과 지금이 둘 다 보이게
        beats = beats[:10] + beats[-(max_beats - 10):]
    dates = [d for d in (_beat_date(b) for b in beats) if d]
    for k in ("what_date", "as_of"):
        try:
            dates.append(date.fromisoformat(str(s.get(k))[:10]))
        except ValueError:
            pass
    lines = [f"사안: {title}", f"상태: {'끝남' if status == 'closed' else '진행 중'}", f"오늘: {kst_today().isoformat()}", ""]
    if s.get("what"):
        lines += ["## 요약", f"무슨 일: {s['what']}"]
        for side in s.get("sides") or []:
            lines.append(f"- {side.get('who')}: {side.get('says')}")
        if s.get("now"):
            lines.append(f"지금({s.get('as_of') or ''} 보도 기준): {s['now']}")
        lines.append("")
    if beats:
        lines.append(f"## 날짜별 흐름 ({len(beats)}줄)")
        for b in beats:
            who = (b.get("who") or "").strip()
            lines.append(f"- {b.get('date')} {who + ' ' if who else ''}{(b.get('text') or '').strip()}")
    return "\n".join(lines), dates


def flow_names(flow: dict | None) -> set[str]:
    names = set()
    for b in (flow or {}).get("beats") or []:
        w = (b.get("who") or "").strip()
        if w:
            names.add(w)
            names.add(w.split()[0])
    for side in ((flow or {}).get("summary") or {}).get("sides") or []:
        w = (side.get("who") or "").strip()
        if w:
            names.add(w)
    return names


def validate_story(raw: dict | None, source: str, dates: list[date], names: set[str],
                   lenient: bool = False) -> tuple[dict | None, list[str]]:
    """lenient: 걸린 곳이 "다음엔" 뿐이면 다음엔을 비우고 통과시킨다 (한 줄로·왜 중요해만으로도 쓸모가 있다)."""
    if not isinstance(raw, dict):
        return None, ["형식 오류"]
    problems: list[str] = []
    out = {}
    from expression_filter import filter_expression
    for k in ("one_line", "why", "next"):
        v = re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()
        v = filter_expression(v)[0]
        if k != "next" and len(v) < 10:
            problems.append(f"{k}: 비었다")
        if len(v) > LIMITS[k]:
            problems.append(f"{k}: 너무 길다({len(v)}자, {LIMITS[k]}자 이내)")
        problems += check_text(v, source, dates, k)
        out[k] = v
    kind = raw.get("next_kind") if raw.get("next_kind") in ("scheduled", "procedure", "none") else "none"
    if kind == "procedure" and out["next"] and not out["next"].startswith("보통"):
        problems.append("next: 절차 설명은 '보통은' 으로 시작해야 예정된 일처럼 읽히지 않는다")
    if kind == "none":
        out["next"] = ""
    if kind != "none" and not out["next"]:
        kind = "none"
    out["next_kind"] = kind
    out["terms"] = check_terms(raw.get("terms") or [], source, names)
    if problems and lenient and all(p.startswith("next:") for p in problems):
        out["next"], out["next_kind"] = "", "none"
        return out, []
    return (None if problems else out), problems


def write_story_easy(title: str, flow: dict | None, status: str | None, model: str | None = None,
                     review: bool = True) -> tuple[dict | None, list[str]]:
    """사안 쉬운 설명.

    모델: 큰 모델(QUALITY_MODEL). 2026-12-14 평가(사안 6개)에서 작은 모델은 여야를 뒤바꾸거나(DMZ)
    연도를 틀리고(가상자산) 교열 지적이 3~7건, 큰 모델은 2~3건이었다. 사안은 100개 남짓이라 비용이 작다.
    review: 쓴 뒤 교열(사실·균형)을 한 번 받고, 지적이 있으면 한 번 고쳐 쓴다. 고친 원고가 검사에 걸리면 처음 원고를 쓴다.
    """
    from model_caps import QUALITY_MODEL
    model = model or QUALITY_MODEL
    if not ((flow or {}).get("summary") or {}).get("what") and not (flow or {}).get("beats"):
        return None, ["흐름 없음"]
    source, dates = story_source(title, flow, status)
    names = flow_names(flow)

    def attempt(feedback: list[str], head: str = "지난 원고에서 고칠 점") -> tuple[dict | None, list[str]]:
        lenient = bool(feedback)
        prompt = source + (f"\n\n## {head}\n" + "\n".join(f"- {p}" for p in feedback[:10]) if feedback else "")
        raw = call_json(model, STORY_SYSTEM, prompt, STORY_SCHEMA)
        if raw is None:
            return None, ["모델 호출 실패"]
        return validate_story(raw, source, dates, names, lenient=lenient)

    easy, problems = attempt([])
    if not easy and problems != ["모델 호출 실패"]:
        easy, problems = attempt(problems)
    if not easy:
        return None, problems

    reviewed = 0
    if review:
        notes = fact_check(source, easy)
        reviewed = len(notes)
        if notes:
            fixed, _ = attempt(notes + [f"지난 원고: 한 줄로 '{easy['one_line']}' / 왜 중요해 '{easy['why']}' / 다음엔 '{easy.get('next') or ''}'"],
                               head="교열 기자가 지적한 점 — 사실과 균형만 고치고 나머지는 그대로 둔다")
            if fixed:
                easy = fixed
    easy.update({"model": model, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "key": flow_key(title, flow, status), "v": VERSION, "review_notes": reviewed})
    return easy, []


# ── 기사 ────────────────────────────────────────────────────────────────────

ARTICLE_SYSTEM = """너는 정치 뉴스를 처음 보는 사람에게 기사 한 건을 풀어 주는 편집자다.
기사 제목과 요약을 받아, 정치를 전혀 몰라도 "아, 이런 내용이구나" 하게 쓴다.

## 쓸 것
- one_line (한 줄로): 누가 무엇을 했는지·말했는지. 1문장, 70자 이내.
- why (왜 중요해): 이 일로 보통 사람에게 무엇이 달라지는지, 또는 왜 기사가 됐는지(무엇을 두고 다투는지).
  기사로 말할 수 있는 것만. 생활에 바로 닿는 게 없으면 억지로 만들지 말고 왜 사람들이 신경 쓰는지를 쓴다.
  1~2문장, 110자 이내.
- next (다음엔): 기사에 예정된 일·다음 절차가 나오면 1문장(70자 이내). 안 나오면 빈 문자열.
- terms: 기사 제목·요약에 나오는 말 중 중학생이 모를 정치·법·경제 용어. 적힌 그대로, 최대 5개. 사람·정당 이름 빼고.

""" + STYLE_RULES

ARTICLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["one_line", "why", "next", "terms"],
    "properties": {
        "one_line": {"type": "string"},
        "why": {"type": "string"},
        "next": {"type": "string"},
        "terms": {"type": "array", "items": {"type": "string"}},
    },
}
ARTICLE_LIMITS = {"one_line": 95, "why": 150, "next": 95}


def article_source(a: dict) -> tuple[str, list[date]]:
    d = None
    try:
        d = datetime.fromisoformat(str(a.get("published_at")).replace("Z", "+00:00")).astimezone(KST).date()
    except ValueError:
        pass
    who = (a.get("actor_name") or "").strip()
    party = (a.get("actor_party") or "").strip()
    lines = [
        f"보도: {d.isoformat() if d else ''} · {(a.get('source_name') or '').strip()}",
        f"인물: {who}({party})" if who and party else (f"인물: {who}" if who else ""),
        f"제목: {(a.get('title') or '').strip()}",
        "요약: " + re.sub(r"\s+", " ", (a.get("summary") or "").strip()),
    ]
    return "\n".join(x for x in lines if x), [d] if d else []


def validate_article(raw: dict | None, a: dict, source: str, dates: list[date]) -> tuple[dict | None, list[str]]:
    if not isinstance(raw, dict):
        return None, ["형식 오류"]
    from expression_filter import filter_expression
    problems: list[str] = []
    out = {}
    for k in ("one_line", "why", "next"):
        v = filter_expression(re.sub(r"\s+", " ", str(raw.get(k) or "")).strip())[0]
        if k == "one_line" and len(v) < 8:
            problems.append("one_line: 비었다")
        if len(v) > ARTICLE_LIMITS[k]:
            problems.append(f"{k}: 너무 길다({len(v)}자)")
        problems += check_text(v, source, dates, k)
        out[k] = v
    names = {x for x in [(a.get("actor_name") or "").strip()] if x}
    out["terms"] = check_terms(raw.get("terms") or [], source, names)[:5]
    return (None if problems else out), problems


def write_article_easy(a: dict, model: str | None = None) -> tuple[dict | None, list[str]]:
    from model_caps import FAST_MODEL
    model = model or FAST_MODEL
    if not a.get("title") or len((a.get("summary") or "").strip()) < 60:
        # 본문 없이 제목만 있는 기사는 풀어 쓸 내용이 없어 지어내게 된다 (평가 때 "악수" 기사)
        return None, ["요약 없음·너무 짧음"]
    source, dates = article_source(a)
    feedback: list[str] = []
    problems: list[str] = []
    for _ in (1, 2):
        prompt = source + ("\n\n## 지난 원고에서 고칠 점\n" + "\n".join(f"- {p}" for p in feedback) if feedback else "")
        raw = call_json(model, ARTICLE_SYSTEM, prompt, ARTICLE_SCHEMA, max_tokens=1500)
        if raw is None:
            return None, ["모델 호출 실패"]
        easy, problems = validate_article(raw, a, source, dates)
        if easy:
            easy.update({"model": model, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "v": VERSION})
            return easy, []
        feedback = problems
    return None, problems


# ── 사전 ────────────────────────────────────────────────────────────────────

GLOSSARY_SYSTEM = """너는 중학생용 사회 교과서 편집자다. 한국 정치·법·경제 뉴스에 나오는 낱말 목록을 받아 뜻을 풀어 준다.

## 낱말마다
- term: 받은 낱말 그대로.
- skip: 뉴스 용어가 아니거나(사람 이름·일반 낱말·지명), 뜻이 여러 가지라 한 줄로 못 푸는 경우 true.
  어른 대부분이 아는 말(장관, 대통령실, 임명, 지지율, 대변인, 무죄, 징역, 관세, 보조금 같은 말)도 true — 밑줄이 많으면 오히려 안 읽힌다.
  그 밖에는 false.
- short: 한 줄 뜻. 해요체 1문장, 45자 이내. "~하는 것이에요", "~하는 곳이에요" 처럼 바로 뜻부터.
- detail: 2~3문장, 160자 이내. 왜 있는 제도인지, 보통 어떤 순서로 흘러가는지, 헷갈리기 쉬운 말과의 차이.
- aliases: 뉴스에서 같은 뜻으로 쓰는 다른 표기 (줄임말·긴 이름). 없으면 빈 배열.
- kind: 국회 · 정부 · 사법 · 선거 · 경제 · 외교 · 안보 · 사회 중 하나.

## 지킬 것
- 지금 대한민국 제도 기준의 일반적인 뜻만. 특정 사람·정당·지금의 사건을 넣지 않는다.
- 법 조항 번호·숫자는 확실한 것만 (예: 탄핵소추는 국회의원 3분의 2 같은 확실한 기준). 모르면 숫자를 쓰지 않는다.
- 평가하지 않는다 (좋은 제도·나쁜 제도 같은 말 금지). 상투어 금지: "쉽게 말해", "여러분", "중요한 역할을 해요".
- 어려운 말을 또 쓰지 않는다. 풀이 안에 다른 용어가 꼭 필요하면 그 말도 짧게 풀어 준다.
"""

GLOSSARY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["term", "skip", "short", "detail", "aliases", "kind"],
                "properties": {
                    "term": {"type": "string"},
                    "skip": {"type": "boolean"},
                    "short": {"type": "string"},
                    "detail": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "kind": {"type": "string", "enum": ["국회", "정부", "사법", "선거", "경제", "외교", "안보", "사회"]},
                },
            },
        }
    },
}

GLOSSARY_BAN = ["더불어민주당", "민주당", "국민의힘", "이재명", "윤석열", "한동훈", "조국", "이준석", "김건희"]


def validate_glossary_item(it: dict) -> tuple[dict | None, list[str]]:
    term = re.sub(r"\s+", " ", str(it.get("term") or "")).strip()
    if it.get("skip"):
        return None, [f"{term}: 건너뜀"]
    short = re.sub(r"\s+", " ", str(it.get("short") or "")).strip()
    detail = re.sub(r"\s+", " ", str(it.get("detail") or "")).strip()
    problems = []
    if not (2 <= len(term) <= 30):
        problems.append(f"{term}: 낱말 길이")
    if not (6 <= len(short) <= 70):
        problems.append(f"{term}: short 길이 {len(short)}")
    if len(detail) > 240:
        problems.append(f"{term}: detail 길이 {len(detail)}")
    for w in GLOSSARY_BAN + LOADED_WORDS:
        if w in short or w in detail:
            problems.append(f"{term}: 쓰면 안 되는 말 '{w}'")
    for w in CLICHES:
        if _squash(w.replace("~", "")) in _squash(short + detail):
            problems.append(f"{term}: 상투어 '{w}'")
    if problems:
        return None, problems
    aliases = []
    for al in it.get("aliases") or []:
        al = re.sub(r"\s+", " ", str(al)).strip()
        if 2 <= len(al) <= 30 and al != term and al not in aliases and not any(b in al for b in GLOSSARY_BAN):
            aliases.append(al)
    return {"term": term, "short": short, "detail": detail, "aliases": aliases[:5], "kind": it.get("kind")}, []


def write_glossary(terms: list[str], model: str | None = None, batch: int = 15) -> tuple[list[dict], list[str]]:
    from model_caps import QUALITY_MODEL
    model = model or QUALITY_MODEL
    made: list[dict] = []
    problems: list[str] = []
    for i in range(0, len(terms), batch):
        chunk = terms[i:i + batch]
        raw = call_json(model, GLOSSARY_SYSTEM, "낱말:\n" + "\n".join(f"- {t}" for t in chunk), GLOSSARY_SCHEMA, 8000)
        if not raw:
            problems.append(f"호출 실패: {chunk[:3]}")
            continue
        asked = set(chunk)
        for it in raw.get("items") or []:
            item, p = validate_glossary_item(it)
            problems += p
            if item and item["term"] in asked:
                item["model"] = model
                made.append(item)
    return made, problems


# ── 중학생 독자 시험 (평가) ───────────────────────────────────────────────────
# 쉬운 설명이 실제로 질문을 줄이는지 본다. 같은 모델(Haiku)이 "정치를 전혀 모르는 중학교 2학년" 으로
# 화면 글을 읽고, 읽고도 남는 질문을 적는다. 쉬운 설명·용어 풀이가 있는 화면과 없는 화면을 비교한다.

READER_SYSTEM = """너는 중학교 2학년이다. 정치 뉴스를 거의 본 적이 없고, 국회·법원·정부가 어떻게 일하는지 잘 모른다.
뉴스 사이트의 한 화면을 읽고, 읽은 뒤에도 남는 질문을 솔직하게 적는다.

- questions: 읽고 나서도 모르겠는 것. 종류는
  word(이 말이 무슨 뜻?), what(그래서 무슨 일인데?), why(이게 왜 중요해? 나랑 무슨 상관?), next(다음엔 어떻게 돼?).
  화면에서 답을 찾을 수 있는 건 쓰지 않는다. 진짜 모르는 것만.
- retell: 무슨 일인지 친구한테 말하듯 한두 문장으로. 모르겠으면 모르겠다고.
- score: 얼마나 이해했는지 1(하나도 모름)~5(다 이해함).
"""
READER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["questions", "retell", "score"],
    "properties": {
        "questions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "q"],
            "properties": {"kind": {"type": "string", "enum": ["word", "what", "why", "next"]}, "q": {"type": "string"}}}},
        "retell": {"type": "string"},
        "score": {"type": "integer"},
    },
}

FACT_SYSTEM = """너는 신문사 교열 기자다. 자료와, 그 자료로 쓴 쉬운 설명을 받는다.
쉬운 설명에서 자료로 뒷받침되지 않는 내용, 사실과 다르게 바꾼 내용, 한쪽 편을 드는 표현을 찾는다.
"다음엔" 이 "보통은" 으로 시작하면 일반적인 제도 설명이므로, 한국 제도로서 맞는지만 본다.
- problems: 문제마다 한 줄. 없으면 빈 배열.
"""
FACT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["problems"],
    "properties": {"problems": {"type": "array", "items": {"type": "string"}}},
}


def page_text(title: str, flow: dict | None, max_beats: int = 10) -> str:
    """지금 사안 화면 윗부분에 보이는 글 — 제목, 한눈에 카드, 흐름 앞 몇 줄."""
    s = (flow or {}).get("summary") or {}
    lines = [title, "", "무슨 일: " + (s.get("what") or "")]
    for side in s.get("sides") or []:
        lines.append(f"{side.get('who')} {side.get('says')}")
    if s.get("now"):
        lines.append("지금: " + s["now"])
    lines += ["", "날짜별 흐름"]
    for b in sorted((flow or {}).get("beats") or [], key=lambda b: str(b.get("date") or ""))[:max_beats]:
        lines.append(f"{b.get('date')} {(b.get('who') or '')} {(b.get('text') or '')}".strip())
    return "\n".join(lines)


def glossary_for(text: str, glossary: dict[str, dict]) -> list[dict]:
    """화면 글에 나오는 사전 낱말 (사이트의 찾기와 같은 규칙을 거칠게 흉내 낸다)."""
    t = _squash(text)
    hits = []
    for term, g in glossary.items():
        forms = [term] + list(g.get("aliases") or [])
        if any(len(_squash(f)) >= 2 and _squash(f) in t for f in forms):
            hits.append(g)
    return hits


def with_easy(title: str, flow: dict | None, easy: dict, glossary: dict[str, dict]) -> str:
    base = page_text(title, flow)
    head = [title, "", "쉽게 보기", "한 줄로: " + easy["one_line"], "왜 중요해: " + easy["why"]]
    if easy.get("next"):
        head.append("다음엔: " + easy["next"])
    full = "\n".join(head) + "\n\n" + base
    terms = glossary_for(full, glossary)
    if terms:
        full += "\n\n(밑줄 친 말을 누르면 보이는 뜻)\n" + "\n".join(f"{g['term']}: {g['short']} {g.get('detail') or ''}" for g in terms)
    return full


def reader_test(text: str) -> dict:
    from model_caps import FAST_MODEL
    r = call_json(FAST_MODEL, READER_SYSTEM, text, READER_SCHEMA, 3000) or {}
    qs = r.get("questions") or []
    return {"n": len(qs), "by_kind": {k: sum(1 for q in qs if q.get("kind") == k) for k in ("word", "what", "why", "next")},
            "score": r.get("score"), "retell": r.get("retell"), "questions": [f"[{q.get('kind')}] {q.get('q')}" for q in qs]}


def fact_check(source: str, easy: dict) -> list[str]:
    from model_caps import QUALITY_MODEL
    text = f"## 자료\n{source}\n\n## 쉬운 설명\n한 줄로: {easy['one_line']}\n왜 중요해: {easy['why']}\n다음엔: {easy.get('next') or ''}"
    r = call_json(QUALITY_MODEL, FACT_SYSTEM, text, FACT_SCHEMA, 3000) or {}
    return list(r.get("problems") or [])


# ── DB ───────────────────────────────────────────────────────────────────────

def load_glossary(client) -> dict[str, dict]:
    rows = client.table("glossary_terms").select("term, aliases, short, detail, kind, locked, hidden").limit(5000).execute().data or []
    return {r["term"]: r for r in rows}


def known_forms(glossary: dict[str, dict]) -> set[str]:
    out = set()
    for t, g in glossary.items():
        out.add(_squash(t))
        out.update(_squash(a) for a in g.get("aliases") or [])
    return out


def save_glossary(client, items: list[dict], glossary: dict[str, dict]) -> int:
    rows = []
    for it in items:
        old = glossary.get(it["term"])
        if old and old.get("locked"):
            continue
        rows.append({**it, "generated_at": datetime.now(timezone.utc).isoformat()})
    for i in range(0, len(rows), 100):
        client.table("glossary_terms").upsert(rows[i:i + 100], on_conflict="term").execute()
    return len(rows)


def pending_terms(client, glossary: dict[str, dict], limit: int = 200) -> list[str]:
    """쉬운 설명이 찾았지만 사전에 아직 없는 낱말 — 여러 번 나온 것부터."""
    known = known_forms(glossary)
    count: dict[str, int] = {}
    for table in ("storylines", "issues"):
        q = client.table(table).select("easy").not_.is_("easy", "null")
        if table == "storylines":
            q = q.eq("hidden", False)
        start = 0
        while True:
            rows = q.range(start, start + 999).execute().data or []
            for r in rows:
                for t in (r.get("easy") or {}).get("terms") or []:
                    if _squash(t) not in known:
                        count[t] = count.get(t, 0) + 1
            if len(rows) < 1000:
                break
            start += 1000
    ordered = sorted(count, key=lambda t: (-count[t], t))
    return ordered[:limit]


def stories_to_write(client, slugs: list[str], stale: bool, limit: int,
                     updated_since: str | None = None) -> list[dict]:
    q = client.table("storylines").select("id, slug, title, status, flow, easy").eq("hidden", False)
    if slugs:
        q = q.in_("slug", slugs)
    if updated_since:
        # 방금 다시 쓴 사안만 — 예전부터 실패하던 사안을 30분마다 다시 시도하지 않게
        q = q.gte("updated_at", updated_since)
    rows = q.limit(1000).execute().data or []
    rows = [r for r in rows if r.get("flow")]
    if stale and not slugs:
        rows = [r for r in rows if (r.get("easy") or {}).get("key") != flow_key(r["title"], r["flow"], r.get("status"))]
    return rows[:limit] if limit else rows


def refresh_changed(client, since: datetime, limit: int = 3) -> int:
    """사안 원고가 막 바뀌었으면 쉽게 보기도 같은 실행에서 다시 쓴다 (빠른 수집·사안 하나 다시 쓰기).

    매시간 --stale 을 기다리면 '임명할지는 아직 안 나왔어요' 같은 옛 설명이
    임명 기사 옆에 한 시간 가까이 남는다 (2026-12-14 한준호 장관).
    """
    targets = stories_to_write(client, [], True, limit, updated_since=since.isoformat())
    done = 0
    for s in targets:
        easy, problems = write_story_easy(s["title"], s["flow"], s.get("status"))
        if not easy:
            print(f"  [easy] {s['slug']} 실패: {problems[:3]}")
            continue
        client.table("storylines").update({"easy": easy}).eq("id", s["id"]).execute()
        done += 1
        print(f"  [easy] {s['slug']} 다시 씀: {easy['one_line']}")
    if targets:
        print(f"  [easy] 사안 {done}/{len(targets)} · {cost_line()}")
    return done


ISSUE_COLUMNS = "id, title, summary, published_at, source_name, actor_name, actor_party, easy"


def articles_to_write(client, ids: list[str], missing: bool, days: int, in_stories: bool, limit: int) -> list[dict]:
    if ids:
        return client.table("issues").select(ISSUE_COLUMNS).in_("id", ids).execute().data or []
    out: list[dict] = []
    if in_stories:
        vis = [r["id"] for r in client.table("storylines").select("id").eq("hidden", False).limit(1000).execute().data or []]
        want: list[str] = []
        for i in range(0, len(vis), 100):
            start = 0
            while True:
                rows = client.table("storyline_articles").select("issue_id").in_("storyline_id", vis[i:i + 100]) \
                    .eq("hidden", False).range(start, start + 999).execute().data or []
                want += [r["issue_id"] for r in rows]
                if len(rows) < 1000:
                    break
                start += 1000
        want = list(dict.fromkeys(want))
        for i in range(0, len(want), 100):
            q = client.table("issues").select(ISSUE_COLUMNS).in_("id", want[i:i + 100])
            if missing:
                q = q.is_("easy", "null")
            out += q.execute().data or []
    else:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat() if days else None
        start = 0
        while True:
            q = client.table("issues").select(ISSUE_COLUMNS).order("published_at", desc=True)
            if since:
                q = q.gte("published_at", since)
            if missing:
                q = q.is_("easy", "null")
            rows = q.range(start, start + 999).execute().data or []
            out += rows
            if len(rows) < 1000 or (limit and len(out) >= limit):
                break
            start += 1000
    out = [a for a in out if (a.get("summary") or "").strip()]
    return out[:limit] if limit else out


# ── 실행 ────────────────────────────────────────────────────────────────────

def run_glossary(client, args) -> int:
    glossary = load_glossary(client)
    known = known_forms(glossary)
    if args.seed:
        terms = [t for t in SEED_TERMS if _squash(t) not in known]
    else:
        terms = pending_terms(client, glossary, args.limit or 200)
    terms = list(dict.fromkeys(terms))
    print(f"사전에 넣을 낱말 {len(terms)}개")
    items, problems = write_glossary(terms)
    for it in items:
        print(f"· {it['term']} ({it['kind']}) — {it['short']}" + (f"  [= {', '.join(it['aliases'])}]" if it["aliases"] else ""))
    if problems:
        print(f"\n버림·건너뜀 {len(problems)}: {problems[:20]}")
    if args.apply:
        print(f"\n저장 {save_glossary(client, items, glossary)}개")
    return 0


def run_stories(client, args) -> int:
    slugs = [s.strip() for s in args.slug.split(",") if s.strip()]
    targets = stories_to_write(client, slugs, args.stale, args.limit)
    print(f"사안 {len(targets)}개")
    ok = fail = 0

    def one(s):
        return s, *write_story_easy(s["title"], s["flow"], s.get("status"), args.model or None)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for s, easy, problems in ex.map(one, targets):
            print(f"\n■ {s['title']} ({s['slug']})")
            if not easy:
                fail += 1
                print(f"  → 실패: {problems[:4]}")
                continue
            ok += 1
            print(f"  한 줄로: {easy['one_line']}\n  왜 중요해: {easy['why']}\n  다음엔[{easy['next_kind']}]: {easy['next']}\n  용어: {easy['terms']}")
            if args.apply:
                client.table("storylines").update({"easy": easy}).eq("id", s["id"]).execute()
    print(f"\n성공 {ok} · 실패 {fail} · {cost_line()}")
    return 0


def run_articles(client, args) -> int:
    ids = [s.strip() for s in args.ids.split(",") if s.strip()]
    targets = articles_to_write(client, ids, args.missing, args.days, args.in_stories, args.limit)
    print(f"기사 {len(targets)}건")
    ok = fail = 0

    def one(a):
        if BUDGET_STOP:
            return a, None, ["예산 한도"]
        return a, *write_article_easy(a, args.model or None)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        for a, easy, problems in ex.map(one, targets):
            if not easy:
                fail += 1
                print(f"✗ {a['title'][:50]} → {problems[:3]}")
                continue
            ok += 1
            if args.verbose or not args.apply:
                print(f"■ {a['title']}\n  한 줄로: {easy['one_line']}\n  왜 중요해: {easy['why']}"
                      + (f"\n  다음엔: {easy['next']}" if easy['next'] else "") + f"\n  용어: {easy['terms']}")
            if args.apply:
                client.table("issues").update({"easy": easy}).eq("id", a["id"]).execute()
    print(f"\n성공 {ok} · 실패 {fail} · {cost_line()}")
    if BUDGET_STOP and not ok:
        print("예산 한도로 이번 실행은 건너뜀 — 실패로 치지 않는다")
        return 0
    return 0 if ok or not targets else 1


def run_eval(client, args) -> int:
    """모델 비교(Haiku vs Sonnet) + 중학생 독자 시험(쉬운 설명 전후) + 교열 검사."""
    from model_caps import FAST_MODEL, QUALITY_MODEL
    slugs = [s.strip() for s in args.slug.split(",") if s.strip()]
    targets = stories_to_write(client, slugs, False, args.limit or 6)
    glossary = load_glossary(client)
    print(f"사안 {len(targets)}개 · 사전 낱말 {len(glossary)}개\n")
    table = []
    for s in targets:
        source, _ = story_source(s["title"], s["flow"], s.get("status"))
        before = reader_test(page_text(s["title"], s["flow"]))
        print(f"■ {s['title']} ({s['slug']})")
        print(f"  [전] 질문 {before['n']}개 {before['by_kind']} · 이해 {before['score']}/5 · 다시 말하기: {before['retell']}")
        for q in before["questions"][:12]:
            print(f"      {q}")
        for model in (FAST_MODEL, QUALITY_MODEL):
            mark = USAGE["by_model"].get(model, [0, 0])[:]
            easy, problems = write_story_easy(s["title"], s["flow"], s.get("status"), model, review=False)
            used = USAGE["by_model"].get(model, [0, 0])
            if not easy:
                print(f"  [{model}] 실패 {problems[:4]}")
                table.append((s["slug"], model, None, None, None, None))
                continue
            after = reader_test(with_easy(s["title"], s["flow"], easy, glossary))
            facts = fact_check(source, easy)
            n_s, avg = sentence_stats(" ".join([easy["one_line"], easy["why"], easy["next"]]))
            print(f"  [{model}] 입력 {used[0] - mark[0]:,} · 출력 {used[1] - mark[1]:,} 토큰")
            print(f"    한 줄로: {easy['one_line']}\n    왜 중요해: {easy['why']}\n    다음엔[{easy['next_kind']}]: {easy['next']}")
            print(f"    용어: {easy['terms']} · 문장 {n_s}개 평균 {avg:.0f}자")
            print(f"    [후] 질문 {after['n']}개 {after['by_kind']} · 이해 {after['score']}/5 · 다시 말하기: {after['retell']}")
            for q in after["questions"][:8]:
                print(f"      {q}")
            print(f"    교열: {facts if facts else '문제 없음'}")
            table.append((s["slug"], model, before["n"], after["n"], after["score"], len(facts)))
        print()
    print("\n## 요약 (사안 · 모델 · 질문 전→후 · 이해 · 교열 문제 수)")
    for row in table:
        print("  " + " · ".join(str(x) for x in row))
    print(f"\n{cost_line()}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="쉽게 보기 · 용어 풀이")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--glossary", action="store_true")
    mode.add_argument("--stories", action="store_true")
    mode.add_argument("--articles", action="store_true")
    mode.add_argument("--eval", action="store_true")
    ap.add_argument("--seed", action="store_true", help="--glossary: 기본 낱말")
    ap.add_argument("--pending", action="store_true", help="--glossary: 쉬운 설명이 찾은 새 낱말")
    ap.add_argument("--slug", default="")
    ap.add_argument("--ids", default="")
    ap.add_argument("--stale", action="store_true", help="--stories: 흐름이 바뀐 사안만")
    ap.add_argument("--missing", action="store_true", help="--articles: easy 가 빈 기사만")
    ap.add_argument("--in-stories", action="store_true", help="--articles: 보이는 사안에 묶인 기사")
    ap.add_argument("--days", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--model", default="")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    from db import get_client
    client = get_client()
    if args.glossary:
        return run_glossary(client, args)
    if args.stories:
        return run_stories(client, args)
    if args.articles:
        return run_articles(client, args)
    return run_eval(client, args)


if __name__ == "__main__":
    raise SystemExit(main())
