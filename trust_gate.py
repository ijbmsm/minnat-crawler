"""신뢰도 게이트 v1.1 — cross_verify + auto_verify 통합"""
from config import MEDIA_LEAN, EVIDENCE_KEYWORDS
from dedup import text_similarity
from story_match import bigrams, similarity, is_same


def _get_lean(source: str) -> str:
    for media, lean in MEDIA_LEAN.items():
        if media in source:
            return lean
    return "unknown"


def _has_evidence_keywords(text: str) -> bool:
    """물증 키워드 존재 여부"""
    return any(kw in text for kw in EVIDENCE_KEYWORDS)


def _is_costly_signal(source_lean: str, actor_camp: str) -> bool:
    """자기 진영 매체가 자기 진영을 비판하는 costly signal인지"""
    if source_lean == "progressive" and actor_camp == "blue":
        return True
    if source_lean == "conservative" and actor_camp == "red":
        return True
    return False


def evaluate_trust(
    issue: dict,
    all_articles: list[dict],
    similarity_threshold: float = 0.55,
) -> dict:
    """이슈의 신뢰도를 평가한다.

    다른 매체에서 같은 소식을 찾는 기준은 둘이다.
      - 예전 기준: 문자열 유사도(SequenceMatcher) 제목·요약 평균 ≥ 0.55
      - 같은 소식 기준(story_match): 원문 제목 글자쌍 자카드 — 분석 전 중복 합치기와 같은 규칙
    예전 기준만 쓸 때는 issue 의 요약이 AI 가 쓴 문장이라 원문 티저와 거의 겹치지 않아,
    20개 매체가 쓴 한미 정상회담도 "연합뉴스 단독" 으로 저장됐다(2026-12-19, 3일 216건 중 196건 단독).

    Returns:
        {
            "trust_level": "high" | "medium" | "low" | "pending",
            "verified": bool,
            "matched_sources": [...],
            "signals": [...],
            "note": str,
        }
    """
    title = issue.get("title", "")
    summary = issue.get("summary", "")
    source = issue.get("source_name", issue.get("source", ""))
    # 원문 티저가 있으면 그걸로 비교한다 — 상대도 원문 티저다
    body = issue.get("body") or summary
    title_bg, body_bg = bigrams(title), bigrams(body)

    matched_sources: list[dict] = []
    seen: set[str] = set()
    for article in all_articles:
        art_source = article.get("source", article.get("source_name", ""))
        if not art_source or art_source == source or art_source in seen:
            continue
        art_title = article.get("title", "")
        art_body = article.get("summary", article.get("content", "")) or ""

        t_sim = text_similarity(title, art_title)
        s_sim = text_similarity(summary, art_body)
        combined = t_sim * 0.5 + s_sim * 0.5
        same = is_same(*similarity(title_bg, body_bg, bigrams(art_title), bigrams(art_body)))
        if combined < similarity_threshold and not same:
            continue

        seen.add(art_source)
        matched_sources.append({
            "name": art_source,
            "lean": _get_lean(art_source),
            "similarity": round(combined, 3),
        })

    return judge(issue, matched_sources)


def judge(issue: dict, matched_sources: list[dict]) -> dict:
    """같은 소식을 쓴 다른 매체 목록으로 신뢰도를 매긴다.

    evaluate_trust 가 수집 시점에 찾은 매체로 부르고, 나중에 같은 소식 기사가 붙을 때
    (story_attach) 붙은 매체까지 넣어 다시 부른다. 두 곳이 같은 판정을 내야 한다.
    """
    signals: list[str] = []

    title = issue.get("title", "")
    summary = issue.get("summary", "")
    source = issue.get("source_name", issue.get("source", ""))
    actor_camp = issue.get("camp", "")
    source_lean = _get_lean(source)
    text = f"{title} {summary}"

    # ── 공식 기관 처분 (Tier 1) → HIGH ──
    source_tier = issue.get("source_tier", 3)
    if source_tier <= 1:
        signals.append("TIER1_OFFICIAL")

    # ── 물증 키워드 ──
    if _has_evidence_keywords(text):
        signals.append("EVIDENCE_KEYWORD")

    # ── 본인 시인 감지 ──
    admission_kw = ["사과", "시인", "인정", "죄송", "반성", "사퇴"]
    if any(kw in text for kw in admission_kw):
        signals.append("SELF_ADMISSION_HINT")

    # ── costly signal ──
    for s in matched_sources:
        lean = s.get("lean") or _get_lean(s.get("name", ""))
        if _is_costly_signal(lean, actor_camp):
            signals.append(f"COSTLY_SIGNAL:{s.get('name', '')}")

    # ── 매체 다양성 ──
    all_leans = {s.get("lean") or _get_lean(s.get("name", "")) for s in matched_sources}
    all_leans.add(source_lean)
    all_leans.discard("unknown")

    has_prog = "progressive" in all_leans
    has_cons = "conservative" in all_leans
    has_center = "center" in all_leans

    if has_prog and has_cons and has_center:
        signals.append("DIVERSITY_3WAY")  # 좌+중+우
    elif (has_prog and has_cons) or (has_prog and has_center) or (has_cons and has_center):
        signals.append("DIVERSITY_2WAY")

    unique_sources = len(set(s["name"] for s in matched_sources))

    # ── 판정 ──
    trust_level = "pending"
    verified = False

    high_signals = {"TIER1_OFFICIAL", "DIVERSITY_3WAY", "SELF_ADMISSION_HINT"}
    has_high = bool(high_signals & set(signals))
    has_costly = any(s.startswith("COSTLY_SIGNAL") for s in signals)
    has_evidence = "EVIDENCE_KEYWORD" in signals
    has_diversity2 = "DIVERSITY_2WAY" in signals

    if has_high or (has_costly and unique_sources >= 2):
        trust_level = "high"
        verified = True
    elif has_diversity2 and unique_sources >= 2:
        trust_level = "medium"
        verified = True
    elif has_evidence and unique_sources >= 1:
        trust_level = "medium"
        verified = True
    elif unique_sources >= 1:
        trust_level = "low"
        verified = False
    else:
        trust_level = "pending"
        verified = False

    note_parts = []
    if verified:
        note_parts.append(f"검증 완료: {unique_sources + 1}개 매체")
        if signals:
            note_parts.append(f"신호: {', '.join(signals[:3])}")
    elif unique_sources >= 1:
        # 다른 매체가 썼는데 '단독' 이라 적으면 틀린 말이다
        note_parts.append(f"검증 대기: {unique_sources + 1}개 매체")
    else:
        note_parts.append(f"검증 대기: {source} 단독")

    return {
        "trust_level": trust_level,
        "verified": verified,
        "matched_sources": matched_sources[:5],
        "signals": signals,
        "note": " | ".join(note_parts),
    }
