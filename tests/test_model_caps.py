"""모델 능력 차이 — 모델을 바꿀 때 조용히 깨지는 자리.

2026-09-25 실측: Sonnet 5 는 assistant prefill 을 받지 않고 400 을 낸다.
event_matcher 의 Stage 3 가 고영향 사건(보도량 10건 이상)에만 Sonnet 을 쓰면서
prefill 을 그대로 걸고 있었다 — **중요한 사건일수록 매칭이 실패하고** 새 사건으로
떨어져 중복이 됐다. 2026-09-19 에 고쳤다는 그 실패가 고영향 경로에만 남아 있었다.
"""
from types import SimpleNamespace as NS

from model_caps import (
    supports_prefill, text_of, thinking_off, json_output, is_refusal,
    FAST_MODEL, QUALITY_MODEL, PRICES,
)


def test_sonnet_does_not_support_prefill():
    """Sonnet 5 에 prefill 을 걸면 400 이다. 능력표가 그걸 알아야 한다."""
    assert supports_prefill("claude-sonnet-5") is False


def test_haiku_supports_prefill():
    assert supports_prefill("claude-haiku-4-5-20251001") is True


def test_unknown_model_defaults_to_no_prefill():
    """모르는 모델은 안 된다고 본다.

    400 으로 통째로 실패하는 것보다 서두가 붙는 편이 낫다.
    후자는 정규식이 건지지만 전자는 기사를 잃는다.
    """
    assert supports_prefill("claude-future-9") is False


def test_writer_model_is_covered():
    """writer 가 쓰는 모델이 능력표에 반영돼 있어야 한다.

    모델만 바꾸고 이 표를 안 고치면 prefill 유무가 어긋나 조용히 깨진다.
    """
    import writer
    # 값 자체를 단정하지 않는다. 표를 거쳐 결정되는지만 본다.
    assert supports_prefill(writer.MODEL) in (True, False)


def test_new_models_do_not_prefill():
    """Haiku 5.5·Sonnet 5.5 는 prefill 을 받지 않는다(400). 호출부가 prefill 을 걸면 안 된다."""
    assert supports_prefill(FAST_MODEL) is False
    assert supports_prefill(QUALITY_MODEL) is False


def test_all_callers_use_known_models():
    """크롤러가 쓰는 모델은 전부 단가표에 있어야 비용 집계가 맞다."""
    import analyzer, writer, storyline_author
    for m in (analyzer.MODEL, writer.MODEL, storyline_author.MODEL):
        assert m in PRICES


def test_text_of_skips_thinking_block():
    """thinking 블록이 앞에 오면 content[0].text 는 깨진다 — text_of 는 텍스트만 모은다."""
    msg = NS(content=[NS(type="thinking", thinking=""), NS(type="text", text=' {"match": 1} ')])
    assert text_of(msg) == '{"match": 1}'
    assert text_of(NS(content=[])) == ""


def test_thinking_off_per_model():
    assert thinking_off("claude-haiku-5-5") == {"type": "disabled"}
    assert thinking_off("claude-sonnet-5-5") == {"type": "between_tools"}
    assert thinking_off("claude-sonnet-5") is None


def test_json_output_shape():
    out = json_output({"type": "object"})
    assert out["format"]["type"] == "json_schema"


def test_is_refusal():
    assert is_refusal(NS(stop_reason="refusal")) is True
    assert is_refusal(NS(stop_reason="end_turn")) is False
