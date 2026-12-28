"""프롬프트 캐시 점검 — 시스템 프롬프트 길이와 캐시 읽기를 소량으로 확인한다 (2026-12-22).

1) count_tokens(무료)로 캐시를 단 시스템 프롬프트마다 토큰 수를 잰다. 512 토큰 밑이면 캐시가 조용히 안 걸린다.
2) --live 면 관계 판정(Haiku)·사안 원고(Sonnet) 시스템 프롬프트로 같은 요청을 두 번 보내
   첫 번째 cache_creation / 두 번째 cache_read 를 찍는다. 운영과 같은 설정이고 max_tokens 는 작다.
   호출은 model_caps 의 예산 문을 거친다 — 오늘 한도가 찼으면 BudgetExceeded 로 건너뛴다.
   비용은 두 쌍 합쳐 1센트 안쪽이다.

  python tools/cache_probe.py           # 토큰 수만
  python tools/cache_probe.py --live    # + 캐시 읽기 확인
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import anthropic  # noqa: E402

import model_caps as mc  # noqa: E402  (예산 문 설치)
from config import ANTHROPIC_API_KEY  # noqa: E402

CLIENT = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
MIN_TOKENS = 512  # Sonnet 5.5·Haiku 5.5 최소 캐시 길이
DUMMY = [{"role": "user", "content": "점검용 요청입니다. 답하지 않아도 됩니다."}]


def prompts() -> list[tuple[str, str, str]]:
    import big_stories, community_reactions, easy_explain, radar, relation_judge, storyline_author, storyline_flow
    from storyline_debate import CONCLUDE_SYSTEM, SYSTEM as DEBATE_SYSTEM
    return [
        ("관계 판정", mc.FAST_MODEL, relation_judge.SYSTEM),
        ("사안 원고", mc.QUALITY_MODEL, storyline_author.SYSTEM),
        ("사안 흐름", mc.QUALITY_MODEL, storyline_flow.SYSTEM),
        ("큰 이슈 흐름", mc.QUALITY_MODEL, big_stories.SYSTEM),
        ("큰 이슈 판정", mc.FAST_MODEL, big_stories.JUDGE_SYSTEM),
        ("토론", mc.QUALITY_MODEL, DEBATE_SYSTEM),
        ("토론 결론", mc.QUALITY_MODEL, CONCLUDE_SYSTEM),
        ("레이더 판정", mc.QUALITY_MODEL, radar.JUDGE_SYSTEM),
        ("레이더 설명", mc.QUALITY_MODEL, radar.EXPLAIN_SYSTEM),
        ("커뮤니티 판정", mc.QUALITY_MODEL, community_reactions.JUDGE_SYSTEM),
        ("커뮤니티 거르기", mc.FAST_MODEL, community_reactions.SCREEN_SYSTEM),
        ("쉽게 보기 사안", mc.QUALITY_MODEL, easy_explain.STORY_SYSTEM),
        ("쉽게 보기 기사", mc.FAST_MODEL, easy_explain.ARTICLE_SYSTEM),
        ("쉽게 보기 사전", mc.QUALITY_MODEL, easy_explain.GLOSSARY_SYSTEM),
    ]


def count(model: str, system: str | None) -> int:
    kw = {"system": system} if system else {}
    return CLIENT.messages.count_tokens(model=model, messages=DUMMY, **kw).input_tokens


def sizes() -> None:
    base: dict[str, int] = {}
    print("시스템 프롬프트 토큰 수 (count_tokens, 무료)")
    for label, model, system in prompts():
        if model not in base:
            base[model] = count(model, None)
        n = count(model, system) - base[model]
        flag = "캐시 걸림" if n >= MIN_TOKENS else "512 미만 — 캐시 안 걸림"
        print(f"  {label:<10} {model:<18} {n:>6} 토큰  {flag}")


def live_pair(label: str, model: str, system: str, **kw) -> None:
    for i in (1, 2):
        try:
            r = CLIENT.messages.create(model=model, max_tokens=1, system=mc.cached_system(system),
                                       messages=DUMMY, **kw)
        except mc._api_budget.BudgetExceeded as e:  # noqa: SLF001
            print(f"  {label}: 예산 문에서 막힘 — {e}")
            return
        u = r.usage
        print(f"  {label} #{i}: 입력 {u.input_tokens} / 캐시 쓰기 {u.cache_creation_input_tokens} "
              f"/ 캐시 읽기 {u.cache_read_input_tokens}")


def live() -> None:
    import relation_judge, storyline_author
    print("같은 요청 두 번 (운영과 같은 설정, max_tokens=1)")
    live_pair("관계 판정", mc.FAST_MODEL, relation_judge.SYSTEM,
              output_config=mc.json_output(relation_judge.OUTPUT_SCHEMA), thinking={"type": "adaptive"})
    live_pair("사안 원고", mc.QUALITY_MODEL, storyline_author.SYSTEM,
              output_config={**mc.json_output(storyline_author.OUTPUT_SCHEMA), **mc.write_effort(mc.QUALITY_MODEL)})


if __name__ == "__main__":
    sizes()
    if "--live" in sys.argv:
        live()
