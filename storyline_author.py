"""사안 원고를 쓴다 — 뼈대 위에 문장만 얹는다.

역할 분담이 중요하다:
  storyline_discover  어떤 사건이 한 사안인가   (규칙)
  storyline_shape     장을 어디서 자르나, 등급  (규칙)
  storyline_author    제목·본문·요지            (LLM)

등급과 장 구분을 LLM 에 맡기지 않는 이유는, 그게 사실관계이고 같은 입력에 매번 다른
답이 나오면 안 되기 때문이다. LLM 은 이미 정해진 뼈대를 설명하는 문장만 쓴다.

인과 문장 규칙: 사건 요약이 명시적으로 두 국면을 잇지 않으면 인과를 쓰지 않는다.
"이 보도로 검찰이 움직였다" 는 없는 인과를 만드는 문장이고, 서사에서 가장 위험한 자리다.
대신 시간 연결어("그 다음 달, 이듬해")만 허용한다.

날짜 규칙: **본문에 구체적 날짜(N월 N일)를 쓰지 못하게 한다.**
첫 시험에서 모델이 "헌법재판소는 12월 14일 파면했다"라고 썼는데, 실제 파면은 이듬해
4월이었다. 우리가 넘긴 값이 사건 발생일이 아니라 **보도일**이었기 때문이다. 요약문에는
날짜가 없으니 모델이 보도일을 발생일로 바꿔 쓴 것이다. 이런 문장은 페이지 전체의
신뢰를 무너뜨린다. 기간은 장 머리에 이미 표시되고, 날짜는 기사 목록이 각자 달고 나간다.
금지로 끝내지 않고 정규식으로 한 번 더 검사한다(_has_specific_date).
"""
from office_check import wrong_president_titles
import json

import anthropic

from config import ANTHROPIC_API_KEY
from expression_filter import filter_expression
from model_caps import QUALITY_FALLBACK_MODEL, QUALITY_MODEL, cached_system, is_refusal, json_output, log_usage, text_of, write_effort
from storyline_structure import STAGE_GUIDE, STAGES, chapter_stage, check_structure, lead_paragraphs

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# 2026-12: Haiku 4.5 → Sonnet 5.5. 사안 페이지는 사람이 처음부터 끝까지 읽는 글이라
# 문장 품질이 체류 시간을 정한다. 사안은 구성이 바뀔 때만 다시 쓰므로(fingerprint)
# 호출 수가 적다 — 단가가 올라도 총액은 작다.
# Sonnet 5.5 는 prefill 을 받지 않는다(400). 형식은 structured outputs 로 강제한다.
MODEL = QUALITY_MODEL

SYSTEM = """한국 정치 사건 기록 서비스의 편집자다. 주어진 사건 목록으로 '사안 원고'를 쓴다.

절대 규칙:
1. 주어진 사건 요약에 없는 사실을 만들지 않는다. 날짜·금액·인원·혐의명은 주어진 것만 쓴다.
2. 단정·평가 표현 금지. "부패한", "무능한", "충격적인", "~게이트", "~파문" 같은 말을 쓰지 않는다.
   판단이 필요한 대목은 attribution 으로 쓴다: "검찰은 ~라고 봤다", "~라고 주장했다".
3. 인과를 만들지 않는다. 사건 요약이 두 국면의 인과를 명시하지 않으면
   시간 연결어만 쓴다("그 다음 달", "이듬해"). 명시했을 때만 causal=true 로 표시한다.
4. 장 제목은 명사가 아니라 문장으로 쓴다. 제목만 훑어도 줄거리가 되어야 한다.
   "수사 착수"(X) → "검찰이 전담수사팀을 꾸렸다"(O)
5. 수사·기소 단계는 확정된 사실이 아니다. "기소됐다"는 쓰되 "유죄다"는 쓰지 않는다.
6. slug 는 **영문 소문자·숫자·하이픈만**. 한글·공백·특수문자를 넣지 않는다.
   사안을 특정하는 고유명사를 로마자로 옮긴다(대장동 → daejangdong).
7. **본문에 구체적 날짜를 쓰지 않는다.** "12월 14일", "2024년 12월 3일" 같은 표현 금지.
   주어진 날짜는 보도 시점이라 사건 발생일이 아니다. 기간은 장 머리에 이미 표시된다.
   연도만 필요하면 "2024년"까지는 허용한다. 월·일은 절대 쓰지 않는다.
8. **제목·blurb·lead.now 는 마지막 장의 가장 늦은 기록 기준 지금 상태로 쓴다.**
   직함도 지금 것으로 쓴다. 후보자가 임명됐으면 "후보자"가 아니라 "장관"이다.
   마지막 장에 확정된 일(임명·재가·지명 철회·사퇴·가결·부결·선고·파면)이 있으면 blurb 와 now 에 그 일을 적는다.
   앞 장에서 "아직 정해지지 않았다"던 것이 뒤 장에서 정해졌으면 정해진 쪽을 쓴다.


이야기 흐름 (기승전결) — 처음 온 독자가 따라올 수 있게. **이 부분은 검사한다. 어기면 원고를 버린다.**
- 장마다 역할(발단·전개·전환·지금·결말)이 이미 정해져 있다. 각 장의 stage 칸에 주어진 역할을 그대로 쓰고,
  본문을 그 역할대로 쓴다. 역할 설명은 사건 목록의 각 장 머리에 있다.
- blurb 는 한 문장으로 "무엇에서 시작해 지금 어디까지 왔는지"를 담는다.
- lead 는 세 칸이다. 칸마다 그 장 기록에 나오는 말(인물·기관·절차)로 쓴다.
  origin = 발단: 1장에서 무엇이 처음 드러났나. 뒷일을 말하지 않는다.
  development = 전개: 가운데 장들에서 단계가 어떻게 바뀌었나(의혹→수사→기소→재판처럼, 주어진 단계만).
  now = 지금 또는 결말: 마지막 장 기준의 상태. 진행 중이면 아직 정해지지 않은 것을 적되 전망하지 않는다.
- 장 body 는 첫 문장에 **그 장 기록에 있는** 새로 일어난 일, 다음 문장에 앞 장과 달라진 점(단계·주체)을 쓴다.
- link 는 다음 장으로 넘어가는 다리다. 40자 안팎, 시간 연결어와 다음 장의 주체만 쓰고 결과를 미리 말하지 않는다.
  예: "석 달 뒤, 사건은 법원으로 넘어갔다." 마지막 장 link 는 빈 문자열이다.

사람이 쓴 글처럼:
- "귀추가 주목된다", "파장이 일고 있다", "이는 ~을 의미한다", "시사하는 바가 크다" 같은 상투어를 쓰지 않는다.
- 문장마다 "한편,", "이에 따라", "아울러" 로 시작하지 않는다. 번역투("~에 있어서", "~을 가지다")를 쓰지 않는다.
- 같은 어미를 연달아 쓰지 않는다. "밝혔다·기소했다·제출했다" 처럼 동작을 정확한 동사로 쓴다.
- 한 문장에 사실 하나. 60자 안팎에서 끊는다.

JSON 만 출력한다. 다른 말을 덧붙이지 않는다."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "slug": {"type": "string"},
        "blurb": {"type": "string"},
        "lead": {
            "type": "object",
            "properties": {
                "origin": {"type": "string"},
                "development": {"type": "string"},
                "now": {"type": "string"},
            },
            "required": ["origin", "development", "now"],
            "additionalProperties": False,
        },
        "figures": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"value": {"type": "string"}, "label": {"type": "string"}},
                "required": ["value", "label"],
                "additionalProperties": False,
            },
        },
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "chapter_positions": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["name", "role", "chapter_positions"],
                "additionalProperties": False,
            },
        },
        "chapters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "position": {"type": "integer"},
                    "stage": {"type": "string", "enum": list(STAGES)},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "link": {"type": "string"},
                    "causal": {"type": "boolean"},
                },
                "required": ["position", "stage", "title", "body", "link", "causal"],
                "additionalProperties": False,
            },
        },
        "outcome": {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {"label": {"type": "string"}, "description": {"type": "string"}},
                    "required": ["label", "description"],
                    "additionalProperties": False,
                },
                {"type": "null"},
            ]
        },
    },
    "required": ["title", "slug", "blurb", "lead", "figures", "people", "chapters", "outcome"],
    "additionalProperties": False,
}

import re as _re

# 일(日)까지 특정하는 표기 — 조작 위험이 가장 큰 형태
DAY_RE = _re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# 월만 특정하는 표기
MONTH_RE = _re.compile(r"(\d{1,2})\s*월(?!\s*간)")
# 입력에 등장하는 숫자 (12·3 의 12, 3 도 잡는다)
NUM_RE = _re.compile(r"\d{1,4}")


def ungrounded_dates(text: str, source: str) -> list[str]:
    """입력에 근거가 없는 날짜 표기를 찾는다.

    날짜를 통째로 금지하면 사안 이름이 "12·3 비상계엄" 인 경우까지 걸린다.
    막아야 하는 건 **없는 날짜를 만드는 것**이지 날짜 자체가 아니다.

    - "N월 M일" : 그 조합이 입력에 나오지 않으면 조작으로 본다 (일 단위는 위험이 크다)
    - "N월"     : N 이 입력 숫자에 없으면 조작으로 본다
    """
    src_nums = set(NUM_RE.findall(source or ""))
    bad: list[str] = []

    for month, day in DAY_RE.findall(text or ""):
        if not _day_in_source(month, day, source):
            bad.append(f"{month}월 {day}일")

    for month in MONTH_RE.findall(text or ""):
        if month not in src_nums:
            bad.append(f"{month}월")
    return bad


def _day_in_source(month: str, day: str, source: str) -> bool:
    """입력이 그 월·일을 실제로 말하고 있는가 ("12월 3일", "12·3", "12-03" 모두 허용)."""
    m, d = int(month), int(day)
    patterns = [
        rf"{m}\s*월\s*{d}\s*일",
        rf"{m}\s*·\s*{d}",
        rf"-0?{m}-0?{d}\b",
        rf"{m}\.0?{d}\b",
    ]
    return any(_re.search(p, source or "") for p in patterns)

SCHEMA_HINT = """{
  "title": "사안 이름. 고유명사 중심, 평가어 금지",
  "slug": "URL 용 로마자 소문자 kebab. 고유명사를 로마자로 옮긴다. 예: daejangdong, gukjeongnongdan, bisang-gyeeom",
  "blurb": "한 문장 요지",
  "lead": {"origin": "발단 문단", "development": "전개 문단", "now": "지금(또는 결말) 문단"},
  "figures": [{"value": "4,040억", "label": "민간 배당액"}],
  "people": [{"name": "이름", "role": "한 문장 역할", "chapter_positions": [1, 2]}],
  "chapters": [{"position": 1, "stage": "그 장에 주어진 역할 그대로", "title": "문장형 제목", "body": "2~3문장",
                "link": "다음 장으로 잇는 한 줄. 마지막 장은 빈 문자열",
                "causal": false}],
  "outcome": {"label": "결말 한 줄", "description": "두세 문장"} 또는 null
}"""


def _chapter_block(position: int, when: str, grade: str, events: list[dict], stage: str = "") -> str:
    """LLM 에 넘기는 재료.

    **날짜를 넘기지 않는다.** 우리가 가진 건 보도일이고 사건 발생일이 아니다.
    넘기면 모델이 그걸 발생일로 바꿔 쓴다(실제로 그랬다). 순서만 알려 준다.
    """
    head = f"[{position}장] 기간 {when} · 근거등급 {grade}"
    if stage:
        head += f" · 역할 {stage} — {STAGE_GUIDE[stage]}"
    lines = [head]
    for i, e in enumerate(events, 1):
        stage = e.get("criminal_stage") or "-"
        lines.append(f"  {i}) 단계={stage} 행위자={e.get('actor_name') or '?'} : {e.get('summary') or ''}")
    return "\n".join(lines)


def build_prompt(chapters: list[dict], status: str, feedback: list[str] | None = None) -> str:
    n = len(chapters)
    blocks = [
        _chapter_block(c["position"], c["when"], c["grade"], c["events"], chapter_stage(i, n, status))
        for i, c in enumerate(chapters)
    ]
    tail = "이 사안은 아직 진행 중이다. outcome 은 null 로 둔다."
    if status == "closed":
        tail = "이 사안은 종결됐다. outcome 을 반드시 채운다. 무죄·혐의없음·사면도 결말이다."
    fix = ""
    if feedback:
        fix = "\n\n지난 원고는 검사에서 이렇게 걸렸다. 이것을 고쳐 처음부터 다시 쓴다:\n" + "\n".join(f"- {f}" for f in feedback)
    return (
        "사건 목록:\n" + "\n\n".join(blocks) +
        f"\n\n장은 {n}개로 이미 정해졌다. 장을 합치거나 나누지 않는다.\n"
        f"{tail}{fix}\n\n이 형식으로 답한다:\n{SCHEMA_HINT}"
    )


SLUG_RE = _re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _safe_slug(value) -> str:
    """LLM 이 준 slug 를 검증한다. 규격을 벗어나면 빈 문자열 — 호출부가 해시로 대체한다."""
    if not isinstance(value, str):
        return ""
    candidate = value.strip().lower().replace("_", "-")
    candidate = _re.sub(r"[^a-z0-9-]", "", candidate).strip("-")
    candidate = _re.sub(r"-{2,}", "-", candidate)
    if 3 <= len(candidate) <= 40 and SLUG_RE.match(candidate):
        return candidate
    return ""


def _clean(text: str) -> str:
    """표현 검수를 통과시킨다. 금지어가 남으면 빈 문자열을 돌려 호출부가 알게 한다."""
    if not isinstance(text, str):
        return ""
    cleaned, changes = filter_expression(text)
    if any("금지 표현" in c or "banned" in c.lower() for c in changes):
        return ""
    return cleaned


def _source_text(chapters: list[dict]) -> str:
    out = []
    for ch in chapters:
        out.append(ch.get("when", ""))
        for e in ch["events"]:
            out.append(e.get("summary") or "")
            out.append((e.get("first_reported_at") or "")[:10])
    return " ".join(out)


# 사안이 길면 2,000 토큰에서 잘린다. 2026-09-30 실행에서 실제로 그랬다 —
# `Expecting ',' delimiter: line 44 column 6 (char 2368)` 는 JSON 이 깨진 게
# 아니라 **중간에 끊긴** 것이다. 같은 한도로 재시도하면 또 끊긴다.
# Sonnet 5.5 는 생각(thinking) 토큰도 이 한도 안에서 쓴다.
# 2026-12-16: 4000 으로 시작하던 때 사흘에 90번 끊겨 16000 으로 다시 불렀다 — 끊긴
# 호출 값만 버렸다. 한도는 상한일 뿐 쓴 만큼만 내므로 처음부터 16000 으로 부른다.
# (16000 을 넘기면 SDK 가 비스트리밍 호출을 거절한다.)
_MAX_TOKENS = 16000
_MAX_TOKENS_RETRY = 16000


def _text_of(message) -> str:
    """text 블록만 꺼낸다. content[0] 을 쓰지 않는다 — 첫 블록이 thinking 일 수 있다
    (writer.py 에서 같은 실수로 7건을 잃었다)."""
    return text_of(message)


def _request(model: str, chapters: list[dict], status: str, max_tokens: int, feedback: list[str] | None = None):
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=cached_system(SYSTEM),
        messages=[{"role": "user", "content": build_prompt(chapters, status, feedback)}],
        output_config={**json_output(OUTPUT_SCHEMA), **write_effort(model)},
    )
    log_usage("사안 원고(author)", resp, model)
    return resp


def is_soft_problem(problem: str) -> bool:
    """두 번째 원고에서도 남아 있으면 넘어가는 흠 — 흐름·사실이 아니라 문체다."""
    return problem.startswith("같은 끝말")


def author(
    chapters: list[dict], status: str, _max_tokens: int = _MAX_TOKENS, _feedback: list[str] | None = None,
    positions: dict[str, str] | None = None, _retried: bool = False,
) -> dict | None:
    """원고를 쓴다. 실패하면 None — 호출부는 사안을 만들지 않는다.

    잘려서 실패하면 한도를 키워 **한 번만** 다시 쓴다. 두 번은 안 한다 —
    두 번째도 잘릴 만큼 긴 사안이면 한도가 아니라 프롬프트 문제다.
    """
    try:
        resp = _request(MODEL, chapters, status, _max_tokens, _feedback)
        if is_refusal(resp):
            print(f"  [author] {MODEL} 거절 → {QUALITY_FALLBACK_MODEL} 로 다시 쓴다")
            resp = _request(QUALITY_FALLBACK_MODEL, chapters, status, _max_tokens, _feedback)
            if is_refusal(resp):
                return None
        truncated = getattr(resp, "stop_reason", None) == "max_tokens"
        raw = _text_of(resp)
        # 형식은 강제되지만, 앞뒤에 무언가 붙어도 JSON 만 떼어낸다
        start, end = raw.find("{"), raw.rfind("}")
        data = json.loads(raw[start: end + 1] if 0 <= start < end else raw)
    except Exception as e:
        # 잘린 건지 아닌지 갈라 읽는다. 뭉뚱그리면 원인이 안 보인다.
        r = locals().get("resp")
        if r is not None:
            usage = getattr(r, "usage", None)
            print(f"  [author] stop_reason={getattr(r, 'stop_reason', None)} "
                  f"output_tokens={getattr(usage, 'output_tokens', None)} text_len={len(locals().get('raw') or '')}")
        cut = r is not None and getattr(r, "stop_reason", None) == "max_tokens"
        if not _retried and (_max_tokens < _MAX_TOKENS_RETRY or not cut):
            # 형식이 깨졌으면 한 번 더. 같은 한도에서 끊긴 거면 다시 불러도 또 끊긴다.
            print(f"  [author] 원고가 잘렸거나 형식이 깨졌다 — 한도 {_MAX_TOKENS_RETRY} 로 한 번 더: {e}")
            return author(chapters, status, _max_tokens=_MAX_TOKENS_RETRY, _feedback=_feedback,
                          positions=positions, _retried=True)
        print(f"  [author] 원고 생성 실패: {e}")
        return None

    if truncated:
        # 파싱은 됐는데 잘렸다 — 뒷장이 통째로 빠졌을 수 있다
        if _max_tokens < _MAX_TOKENS_RETRY:
            print(f"  [author] 응답이 한도에서 끊겼다 — {_MAX_TOKENS_RETRY} 로 재시도")
            return author(chapters, status, _max_tokens=_MAX_TOKENS_RETRY, _feedback=_feedback, positions=positions)
        print("  [author] 한도를 올려도 끊긴다 — 프롬프트가 너무 긴 사안이다")

    if not isinstance(data, dict) or not data.get("chapters"):
        print("  [author] 응답 형식 오류")
        return None

    # 표현 검수 — LLM 을 믿지 않고 한 번 더 거른다
    data["title"] = _clean(data.get("title", ""))
    data["slug"] = _safe_slug(data.get("slug"))
    data["blurb"] = _clean(data.get("blurb", ""))
    lead = data.get("lead")
    if isinstance(lead, dict):
        data["lead"] = {k: _clean(lead.get(k, "")) for k in ("origin", "development", "now")}
    else:
        data["lead"] = [t for t in (_clean(x) for x in (lead or [])) if t]
    for ch in data["chapters"]:
        ch["title"] = _clean(ch.get("title", ""))
        ch["body"] = _clean(ch.get("body", ""))
        ch["link"] = _clean(ch.get("link", ""))
        ch["causal"] = bool(ch.get("causal"))
    if isinstance(data.get("outcome"), dict):
        data["outcome"]["label"] = _clean(data["outcome"].get("label", ""))
        data["outcome"]["description"] = _clean(data["outcome"].get("description", ""))

    if not data["title"] or any(not c["title"] for c in data["chapters"]):
        print("  [author] 표현 검수에서 제목이 걸렸다 — 사안을 만들지 않는다")
        return None

    # 날짜 조작 검사 — 입력에 없는 날짜가 나오면 그 원고는 버린다.
    # 틀린 날짜가 실린 페이지는 없느니만 못하다
    source = _source_text(chapters)
    texts = [data["blurb"], *lead_paragraphs(data["lead"])]
    for ch in data["chapters"]:
        texts += [ch["title"], ch["body"], ch["link"]]
    if isinstance(data.get("outcome"), dict):
        texts += [data["outcome"]["label"], data["outcome"]["description"]]

    bad = [b for t in texts for b in ungrounded_dates(t, source)]
    if bad:
        print(f"  [author] 입력에 없는 날짜 — 폐기: {sorted(set(bad))}")
        return None

    # 기승전결 검사 — 역할대로 쓰지 않았으면 문제를 알려 주고 한 번 다시 쓴다.
    # 두 번째도 걸리면 버린다. 흐름이 틀린 사안 페이지는 없느니만 못하다.
    problems = check_structure(data, chapters, status)
    # 직함 사실 검사 — "이 대통령" 을 같은 성의 다른 정치인으로 풀어
    # "이준석 대통령" 이 들어간 사안 소개가 실렸다(2026-12 발견, 9건).
    # 입력 장 문장에 그런 호칭이 없는데 원고에 나오면 지어낸 직함이다.
    if positions:
        wrong = sorted({p for t in texts for p in wrong_president_titles(t, positions)})
        for phrase in wrong:
            problems.append(
                f"'{phrase}' — 이 사람은 대통령이 아니다. 기사 속 '이 대통령'·'李대통령' 은 "
                f"현직 대통령이다. 직함을 입력 그대로 쓸 것"
            )
    if problems:
        if _feedback is None:
            print(f"  [author] 기승전결 검사 {len(problems)}건 — 고쳐서 다시 쓴다: {problems[:3]}")
            return author(chapters, status, _feedback=problems, positions=positions)
        if all(is_soft_problem(p) for p in problems):
            # 끝말 반복 같은 문체 흠만 남았으면 싣는다. 사안이 통째로 빠지면
            # 그 사건들을 덮던 옛 사안까지 고아로 내려가 더 큰 손실이 난다
            # (2026-12-14: 3건이 '했다' 반복만으로 폐기됐다)
            print(f"  [author] 문체 흠만 남았다 — 그대로 싣는다: {problems[:3]}")
        else:
            print(f"  [author] 다시 써도 기승전결 검사에 걸렸다 — 폐기: {problems[:5]}")
            return None

    data["lead"] = lead_paragraphs(data["lead"])
    return data
