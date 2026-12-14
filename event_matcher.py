"""Event 매칭 파이프라인 — 4단계 매칭으로 새 기사를 기존 사건(Event)에 연결

Stage 0: DB 필터 (7일 윈도우 active events)
Stage 1: actor_name + category 룰 매칭
Stage 2: Embedding cosine similarity
Stage 3: LLM 판정 (Haiku 배치, 고영향은 Sonnet)
"""
import json
import re
import numpy as np

import anthropic

from model_caps import (
    FAST_MODEL, QUALITY_MODEL, is_refusal, json_output, no_thinking_kwargs,
    supports_prefill, text_of,
)
import embedder
from config import (
    ANTHROPIC_API_KEY,
    EMBEDDING_COLUMN,
    EVENT_MATCH_THRESHOLD,
    EVENT_REJECT_THRESHOLD,
    EVENT_HIGH_IMPACT_COVERAGE,
)

anthropic_client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)


# ── Embedding ──

# 실행 중 누적되는 임베딩 실패 — main.py 가 끝에서 요약해 조용한 실패를 막는다
EMBEDDING_FAILURES: list[str] = []


def get_embedding(text: str) -> list[float] | None:
    """로컬 다국어 모델(embedder.py)로 임베딩 벡터 생성. 실패하면 None.

    ⚠ 실패 시 영벡터([0.0]*1536)를 돌려주면 안 된다.
    영벡터는 코사인 거리의 분모가 0이라 pgvector 의 `<=>` 가 NaN 을 낸다.
    Postgres 는 NaN 을 최댓값으로 취급하므로, 그 행이 유사도 임계값을 통과하고
    ORDER BY similarity DESC 에서 1위로 올라온다 — 즉 "유사 사례" 가 무작위가 된다.
    실제로 2026-09 에 프로덕션 클러스터 67건 중 16건이 영벡터로 저장돼 있었고,
    원인은 OpenAI 크레딧 소진이었는데 아무도 몰랐다.

    저장 쪽에서는 None 을 그대로 NULL 로 넣어야 한다. RPC 가 `embedding IS NULL` 을
    제외하므로, 비어 있는 편이 가짜 벡터보다 안전하다.
    """
    if not text.strip():
        return None
    try:
        return embedder.encode([text[:2000]])[0]
    except Exception as e:
        print(f"  [embedding] 실패: {e}")
        EMBEDDING_FAILURES.append(f"{type(e).__name__}: {e}")
        return None


def _parse_embedding(emb) -> list[float]:
    """DB에서 읽은 embedding을 list[float]로 변환."""
    if isinstance(emb, list):
        return emb
    if isinstance(emb, str):
        # pgvector 문자열: "[0.1,0.2,...]" 또는 Python str(list)
        import json
        try:
            return json.loads(emb)
        except (json.JSONDecodeError, ValueError):
            # str(list) 형태: "[0.1, 0.2, ...]" (공백 포함)
            cleaned = emb.strip("[] ")
            if not cleaned:
                return []
            return [float(x) for x in cleaned.split(",")]
    return []


def cosine_similarity(a, b) -> float:
    """두 벡터의 코사인 유사도 계산."""
    va = np.array(_parse_embedding(a), dtype=np.float32)
    vb = np.array(_parse_embedding(b), dtype=np.float32)
    dot = np.dot(va, vb)
    norm_a = np.linalg.norm(va)
    norm_b = np.linalg.norm(vb)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


# ── Stage 1: 룰 기반 매칭 ──

def stage1_rule_match(
    issue: dict,
    events: list[dict],
) -> list[dict]:
    """actor_name + category가 일치하는 event 후보를 반환한다.

    actor_name이 없는 경우 category만으로 필터.
    반환: 최대 5개 후보 (최신순).
    """
    actor = issue.get("actor_name", "")
    category = issue.get("category", "")
    candidates = []

    for event in events:
        # category 일치 필수
        if event.get("category") != category:
            continue
        # actor 일치 (둘 다 있을 때만 비교)
        if actor and event.get("actor_name") and actor != event["actor_name"]:
            continue
        candidates.append(event)

    # 최신순 정렬, 최대 5개
    candidates.sort(key=lambda e: e.get("last_reported_at", ""), reverse=True)
    return candidates[:5]


# ── Stage 2: Embedding 매칭 ──

def stage2_embedding_match(
    issue_embedding: list[float] | None,
    candidates: list[dict],
    allow_confirm: bool = True,
) -> tuple[dict | None, list[dict]]:
    """후보 events와 cosine similarity 비교.

    Args:
        allow_confirm: False 면 임계값을 넘겨도 확정하지 않고 전부 회색지대로 넘긴다.
            카테고리가 다른 사건에 붙일 때 쓴다 — 임베딩만으로 확정하면 안 된다.

    Returns:
        (confirmed_match, gray_zone_candidates)
        - confirmed_match: 유사도 >= MATCH_THRESHOLD인 최고 event (or None)
        - gray_zone_candidates: REJECT < sim < MATCH인 후보들
    """
    if issue_embedding is None:
        return None, []

    scored = []
    for event in candidates:
        event_emb = event.get(EMBEDDING_COLUMN)
        if not event_emb:
            continue
        sim = cosine_similarity(issue_embedding, event_emb)
        # 과거에 저장된 영벡터는 유사도가 0 으로 나온다 — 매칭 후보로 쓰지 않는다
        if sim <= 0.0:
            continue
        scored.append((sim, event))

    if not scored:
        return None, []

    # 유사도 내림차순
    scored.sort(key=lambda x: x[0], reverse=True)

    best_sim, best_event = scored[0]

    # 확정 매칭
    if allow_confirm and best_sim >= EVENT_MATCH_THRESHOLD:
        return best_event, []

    # 확정 배제 + 회색지대 분리
    gray_zone = []
    for sim, event in scored:
        if sim > EVENT_REJECT_THRESHOLD:
            gray_zone.append({"event": event, "similarity": sim})

    return None, gray_zone


# ── Stage 3: LLM 판정 ──

# 모델이 JSON 대신 서두를 먼저 쓰는 걸 막는다. assistant 턴을 이걸로 시작시킨다
PREFILL = '{"match":'

# structured outputs 스키마 — prefill 을 못 쓰는 모델에서 응답 형식을 강제한다
MATCH_SCHEMA = {
    "type": "object",
    "properties": {"match": {"type": "integer"}},
    "required": ["match"],
    "additionalProperties": False,
}


def _parse_match(text: str) -> int | None:
    """prefill 로 시작한 응답에서 match 번호를 뽑는다. 못 읽으면 None."""
    body = text[: text.index("}") + 1] if "}" in text else text
    try:
        value = json.loads(body).get("match")
    except (json.JSONDecodeError, AttributeError):
        # 중괄호가 잘렸을 때를 위한 최후 수단
        m = re.search(r'"match"\s*:\s*(\d+)', text)
        value = int(m.group(1)) if m else None
    return value if isinstance(value, int) else None


def stage3_llm_judgment(
    issue: dict,
    gray_candidates: list[dict],
) -> dict | None:
    """회색지대 후보들을 LLM에게 배치로 판정시킨다.

    고영향 사건(coverage_count >= HIGH_IMPACT)은 Sonnet, 나머지는 Haiku.
    Returns: 매칭된 event 또는 None.
    """
    if not gray_candidates:
        return None

    new_title = issue.get("title", "")
    new_summary = issue.get("summary", "")[:200]

    # 배치 프롬프트 구성
    comparisons = []
    for i, cand in enumerate(gray_candidates[:5]):  # 최대 5개
        evt = cand["event"]
        comparisons.append(
            f"[Event {i+1}] "
            f"제목: {evt.get('summary', '')[:100]} | "
            f"행위자: {evt.get('actor_name', '?')} | "
            f"카테고리: {evt.get('category', '?')} | "
            f"유사도: {cand['similarity']:.2f}"
        )

    events_text = "\n".join(comparisons)

    # 고영향 여부 확인 (가장 높은 coverage 기준)
    max_coverage = max(
        (c["event"].get("coverage_count", 1) for c in gray_candidates),
        default=1,
    )
    use_sonnet = max_coverage >= EVENT_HIGH_IMPACT_COVERAGE
    model = QUALITY_MODEL if use_sonnet else FAST_MODEL

    # 2026-12: Haiku 5.5·Sonnet 5.5 모두 prefill 을 받지 않는다(400).
    # 대신 structured outputs 로 {"match": 정수} 형태를 강제한다 — 서두가 붙어 잘리는
    # 2026-09-19 실패가 원천적으로 막힌다. 모델이 바뀌어 prefill 이 되는 경우만 예전 경로.
    prefill = supports_prefill(model)

    messages: list[dict] = [{
        "role": "user",
        "content": (
            f"새 기사:\n"
            f"제목: {new_title}\n"
            f"요약: {new_summary}\n"
            f"행위자: {issue.get('actor_name', '?')}\n"
            f"카테고리: {issue.get('category', '?')}\n\n"
            f"기존 사건 목록:\n{events_text}\n\n"
            f"같은 사건이 있으면 Event 번호를, 없으면 0을 반환하세요."
        ),
    }]
    extra: dict = {}
    if prefill:
        messages.append({"role": "assistant", "content": PREFILL})
    else:
        extra["output_config"] = json_output(MATCH_SCHEMA)
        extra.update(no_thinking_kwargs(model))

    try:
        resp = anthropic_client.messages.create(
            model=model,
            max_tokens=16 if prefill else 64,
            system=(
                "한국 정치 뉴스 이벤트 매칭기입니다. "
                "새 기사가 기존 사건 중 하나와 같은 사건인지 판단하세요. "
                "JSON으로 답하세요: {\"match\": 1} (Event 번호) 또는 {\"match\": 0} (모두 다른 사건)"
            ),
            messages=messages,
            **extra,
        )
        if is_refusal(resp):
            print("  [stage3] 모델 거절 — 새 사건으로 둔다")
            return None

        text = (PREFILL if prefill else "") + text_of(resp)
        match_idx = _parse_match(text)
        if match_idx is None:
            print(f"  [stage3] 판정 형식 오류: {text[:60]!r}")
            return None

        if match_idx > 0 and match_idx <= len(gray_candidates):
            matched = gray_candidates[match_idx - 1]["event"]
            model_tag = "sonnet" if use_sonnet else "haiku"
            print(f"  [stage3:{model_tag}] 매칭: {matched.get('summary', '')[:40]}")
            return matched

        return None

    except Exception as e:
        print(f"  [stage3] LLM 판정 실패: {e}")
        return None


# ── 오케스트레이터 ──

def _match_without_rule_candidates(
    issue: dict,
    active_events: list[dict],
    issue_embedding: list[float] | None,
) -> dict | None:
    """Stage 1 후보가 없을 때의 경로 — 같은 카테고리만 임베딩으로 확정한다."""
    category = issue.get("category", "")
    same_cat = [e for e in active_events if e.get("category") == category]
    other_cat = [e for e in active_events if e.get("category") != category]

    confirmed, gray = stage2_embedding_match(issue_embedding, same_cat)
    if confirmed:
        return confirmed

    _, cross_gray = stage2_embedding_match(issue_embedding, other_cat, allow_confirm=False)

    pool = sorted(gray + cross_gray, key=lambda c: -c["similarity"])[:5]
    if pool:
        return stage3_llm_judgment(issue, pool)
    return None


def match_to_event(
    issue: dict,
    active_events: list[dict],
    issue_embedding: list[float] | None,
) -> dict | None:
    """4단계 매칭을 실행하여 기존 event를 찾거나 None을 반환한다.

    Args:
        issue: 새 기사 정보 (title, summary, actor_name, category, camp, published_at)
        active_events: load_active_events()의 결과
        issue_embedding: get_embedding()의 결과

    Returns:
        매칭된 event dict 또는 None (새 event 생성 필요)
    """
    if not active_events:
        return None

    # 임베딩이 없으면 Stage 2 를 건너뛴다 (영벡터로 때우지 않는다)
    if issue_embedding is None:
        candidates = stage1_rule_match(issue, active_events)
        if not candidates:
            return None
        if len(candidates) == 1:
            only = candidates[0]
            actor = issue.get("actor_name", "")
            if actor and actor == only.get("actor_name"):
                print(f"  [stage1] 임베딩 없음 — actor+category 단독 매칭: {only.get('summary', '')[:40]}")
                return only
        return stage3_llm_judgment(issue, [{"event": c, "similarity": 0.0} for c in candidates])

    # Stage 1: 룰 기반 필터
    candidates = stage1_rule_match(issue, active_events)
    if not candidates:
        # Stage 1 후보 0개 → actor 표기가 흔들렸거나 카테고리가 다른 경우다.
        # 같은 카테고리는 임베딩만으로 확정해도 되지만, 카테고리가 다른 사건에
        # 붙이는 건 반드시 LLM 판정을 거친다. 여기서 자동 확정하던 탓에 공식 처분
        # 기사가 archive 사건에 조용히 빨려 들어갔다(2026-09-19 김승원 자진사퇴).
        return _match_without_rule_candidates(issue, active_events, issue_embedding)

    # Stage 2: Embedding 비교 (후보 대상)
    confirmed, gray = stage2_embedding_match(issue_embedding, candidates)
    if confirmed:
        return confirmed

    # Stage 3: LLM 판정 (회색지대)
    if gray:
        return stage3_llm_judgment(issue, gray)

    # 후보 있었지만 embedding이 없는 경우 → Stage 1 매칭만으로 판단
    # actor + category 일치 + 7일 이내면 같은 사건일 가능성 높음.
    # ⚠ 후보에 임베딩이 **있는데** 여기 왔다면 임베딩이 "다른 사건"(REJECT 이하)이라고
    # 판정한 것이다. 그걸 행위자만 같다고 붙이면 안 된다 — 2026-12-14 "한준호·강유정
    # 장관 임명 재가" 기사가 "이 대통령, 부동산 투기 전담기구" 사건에 붙었다
    # (같은 행위자 이재명·같은 분야 후보가 하나뿐이었다).
    if any(c.get(EMBEDDING_COLUMN) for c in candidates):
        return None
    if len(candidates) == 1:
        only = candidates[0]
        actor = issue.get("actor_name", "")
        if actor and actor == only.get("actor_name"):
            print(f"  [stage1] actor+category 단독 매칭: {only.get('summary', '')[:40]}")
            return only

    return None
