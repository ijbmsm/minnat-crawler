"""모델별 능력 차이 — 한 곳에 모은다.

모델을 바꿀 때 조용히 깨지는 자리가 있다. 2026-09-25 실측으로 확인한 것:

- **assistant prefill**: Haiku 4.5 는 되고 Sonnet 5 는 400 을 낸다
  ("This model does not support assistant message prefill").
  event_matcher 의 Stage 3 가 고영향 사건(보도량 10건 이상)에만 Sonnet 을 쓰면서
  prefill 을 그대로 걸고 있었다. 즉 **중요한 사건일수록 매칭이 실패하고**
  새 사건으로 떨어져 중복이 됐다. 2026-09-19 에 고쳤다는 그 실패가
  고영향 경로에만 되살아나 있었다.

- **프롬프트 캐시 최소 길이**: Haiku 4.5 는 4,096 토큰(2,048 이 아니다).
  임계 밑이면 cache_control 이 조용히 무시된다. Sonnet 5 는 1,797 토큰에서
  걸리는 것을 확인했다.

- **2026-12 모델 교체**: 분류·매칭(대량, 짧은 판정)은 Haiku 5.5, 사람이 읽는 글
  (사건 요약·사건 흐름 원고)과 고영향 매칭은 Sonnet 5.5. 둘 다 prefill 을 받지 않는다(400).
  JSON 이 필요한 곳은 prefill 대신 structured outputs(output_config.format) 로 형식을 강제한다.
  Haiku 5.5·Sonnet 5.5 는 기본으로 생각(thinking)을 켜서, 응답 content 맨 앞에 thinking
  블록이 올 수 있다 — content[0].text 를 읽으면 깨진다. text_of() 로 읽는다.
  temperature/top_p/top_k 를 기본값이 아닌 값으로 보내면 400 이다.

새 모델을 추가하면 **여기서 먼저 확인한다.** 호출부에 흩어 놓으면 한 곳만
고치고 나머지를 놓친다.
"""

# prefill 을 받는 모델. 모르는 모델은 안 된다고 본다 —
# 400 으로 통째로 실패하는 것보다 서두가 붙는 편이 낫다.
_PREFILL_OK = {
    "claude-haiku-4-5-20251001",
}


def supports_prefill(model: str) -> bool:
    """assistant 턴으로 응답 앞부분을 미리 채울 수 있는가."""
    return model in _PREFILL_OK


# ── 2026-12 모델 표 ──────────────────────────────────────────────────────────
FAST_MODEL = "claude-haiku-5-5"       # 분류·매칭 — 대량, 짧은 판정
QUALITY_MODEL = "claude-sonnet-5-5"   # 사람이 읽는 글, 고영향 판정
# Sonnet 5.5 안전 분류기가 드물게 거절(stop_reason == "refusal")한다. 그때 한 번 다시 부를 모델.
QUALITY_FALLBACK_MODEL = "claude-sonnet-5"

# 단가 ($/MTok 입력, 출력). Haiku 5.5 는 프롬프트 100K 토큰 이하 기준.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
}


# 실행 한 번에 쓴 토큰과 추정 비용. 로그에 남겨야 어디서 돈이 나가는지 보인다
# (2026-12 비용 조사: 사안 원고·흐름·관계 판정이 로그에 없어서 추정만 할 수 있었다).
_RUN_COST: dict[str, list[float]] = {}


def log_usage(label: str, message, model: str) -> float:
    """응답 하나의 토큰·추정 비용을 찍고 실행 합계에 더한다. usage 가 없으면 0."""
    u = getattr(message, "usage", None)
    if u is None:
        return 0.0
    inp = getattr(u, "input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    cr = getattr(u, "cache_read_input_tokens", 0) or 0
    cw = getattr(u, "cache_creation_input_tokens", 0) or 0
    pin, pout = PRICES.get(model, PRICES[QUALITY_MODEL])
    from api_budget import cache_read_mult
    cost = (inp * pin + cr * pin * cache_read_mult(model) + cw * pin * 1.25 + out * pout) / 1_000_000
    tot = _RUN_COST.setdefault(label, [0, 0, 0, 0.0])
    tot[0] += 1; tot[1] += inp + cr + cw; tot[2] += out; tot[3] += cost
    print(f"  [usage] {label} {model} in={inp} cacheRead={cr} cacheWrite={cw} out={out} "
          f"stop={getattr(message, 'stop_reason', None)} 약 ${cost:.4f}")
    return cost


def _print_run_cost() -> None:
    for label, (n, i, o, c) in sorted(_RUN_COST.items()):
        print(f"[비용] {label}: 호출 {int(n)}회, 입력 {int(i)} / 출력 {int(o)} 토큰, 추정 ${c:.3f}")


import atexit as _atexit
_atexit.register(_print_run_cost)


# 2026-12-16 예산: 사람이 읽는 글을 쓰는 Sonnet 은 생각을 중간(medium)으로 둔다.
# 기본(high)은 생각 토큰이 출력의 대부분이었다(원고 4000 한도가 생각만으로 90번 찼다).
WRITE_EFFORT = "medium"


def write_effort(model: str) -> dict:
    """사람이 읽는 글(원고·흐름)의 output_config 에 더할 effort. Sonnet 5.5 에만."""
    return {"effort": WRITE_EFFORT} if model == "claude-sonnet-5-5" else {}


# 예산 문 — anthropic SDK 의 호출 앞뒤에 단다 (api_budget.py). model_caps 를 쓰는 모든
# 모듈이 이걸 거친다.
import api_budget as _api_budget
_api_budget.install()


# ── 프롬프트 캐시 ────────────────────────────────────────────────────────────
# 2026-12-22: Console 캐시 화면에서 Sonnet 5.5 입력의 12.5% 만 캐시로 나갔다. 크롤러에서 캐시를
# 다는 곳이 기사 분류(analyzer)·집필(writer) 둘뿐이었다. 관계 판정·사안 원고·흐름·레이더·
# 커뮤니티 반응·큰 이슈·쉽게 보기는 같은 시스템 프롬프트를 한 실행에서 수십 번 보내면서 매번 제값을 냈다.
#
# 캐시는 앞에서부터 바이트가 같은 만큼만 맞는다(도구 → system → messages 순). 그래서
#   - system 은 바뀌지 않는 문자열만 넣고 끝에 표시를 단다 (cached_system)
#   - 한 실행 안에서 여러 번 같은 덩어리(예: 사안 목록)가 user 앞에 오면, 그 덩어리 끝에도 단다 (cached_prefix)
# 최소 길이는 Sonnet 5.5·Haiku 5.5 모두 512 토큰이다. 그보다 짧으면 표시가 조용히 무시된다(돈도 안 든다).
# 쓰기는 입력값의 1.25배, 읽기는 Sonnet 5.5 0.05배·Haiku 5.5 0.1배. 5분 안에 같은 앞부분을 한 번만
# 다시 보내도 이득이다. ⚠️ 날짜·사람 이름 같은 바뀌는 값을 system 이나 표시 앞쪽에 넣지 않는다.

CACHE = {"type": "ephemeral"}


def cached_system(text: str) -> list[dict]:
    """바뀌지 않는 system 프롬프트를 캐시 표시가 붙은 블록으로 싼다. 글자는 그대로다."""
    return [{"type": "text", "text": text, "cache_control": dict(CACHE)}]


def cached_prefix(shared: str, rest: str) -> list[dict]:
    """user 내용을 [같은 실행에서 되풀이되는 앞부분 | 매번 다른 뒷부분] 두 블록으로 나눈다.
    이어 붙이면 원래 문자열과 같다. 앞부분 끝에 캐시 표시를 단다."""
    blocks = [{"type": "text", "text": shared, "cache_control": dict(CACHE)}]
    if rest:
        blocks.append({"type": "text", "text": rest})
    return blocks


def text_of(message) -> str:
    """응답에서 텍스트 블록만 이어 붙인다. thinking 블록이 앞에 와도 안전하다."""
    parts = []
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", "") or "")
    return "".join(parts).strip()


def thinking_off(model: str) -> dict | None:
    """짧은 판정에서 생각을 끄는 설정. 모델마다 받는 값이 다르다.

    - Haiku 5.5: {"type": "disabled"} (effort high 이하에서만)
    - Sonnet 5.5: "disabled" 는 400 — {"type": "between_tools"} 가 끄는 방법
    - 그 밖의 모델: 건드리지 않는다(None)
    """
    if model.startswith("claude-haiku-5"):
        return {"type": "disabled"}
    if model == "claude-sonnet-5-5":
        return {"type": "between_tools"}
    return None


def no_thinking_kwargs(model: str) -> dict:
    """messages.create(**...) 에 펼쳐 넣는다. 끌 방법이 없는 모델이면 아무것도 넣지 않는다."""
    t = thinking_off(model)
    return {"thinking": t} if t else {}


def json_output(schema: dict) -> dict:
    """structured outputs — 응답을 이 JSON 스키마로 강제한다 (output_config 에 넣는다)."""
    return {"format": {"type": "json_schema", "schema": schema}}


def is_refusal(message) -> bool:
    return getattr(message, "stop_reason", None) == "refusal"
