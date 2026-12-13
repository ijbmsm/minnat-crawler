"""관계 판정 — 모델을 부르지 않고 받아들이는 조건만 고정한다."""
import json
from types import SimpleNamespace

import relation_judge as rj

A = {"id": "a", "published_at": "2026-11-10T09:00:00+09:00", "actor_name": "최민희",
     "title": "민주당 윤리심판원, 최민희 의원 당원자격정지 징계", "summary": "윤리심판원은 최 의원의 발언을 문제 삼았다."}
EARLY = {"id": "b", "published_at": "2026-10-28T09:00:00+09:00", "actor_name": "최민희",
         "title": "최민희, 국감장서 '하이에나' 발언 논란", "summary": "야당 의원들을 향해 하이에나라고 말했다."}
LATE = {"id": "c", "published_at": "2026-11-20T09:00:00+09:00", "actor_name": "최민희",
        "title": "최민희 재심 청구", "summary": "징계에 불복해 재심을 청구했다."}


def j(rel, conf="high", aq="최민희 의원 당원자격정지 징계", oq="'하이에나' 발언 논란"):
    return {"relation": rel, "confidence": conf, "anchor_quote": aq, "other_quote": oq, "why": "."}


def test_accepts_grounded_high_confidence():
    assert rj.accept(A, EARLY, j("earlier")) == ("earlier", None)


def test_accepts_medium_rejects_low_confidence():
    assert rj.accept(A, EARLY, j("earlier", "medium"))[0] == "earlier"
    assert rj.accept(A, EARLY, j("earlier", "low"))[0] == "none"


def test_row_keeps_what_model_said():
    none_row = rj.row_of(A, {"item": EARLY, "kind": "none", "raw": j("none"), "dropped": None})
    assert none_row["said"] == "none" and none_row["kind"] == "none"
    gated = rj.row_of(A, {"item": EARLY, "kind": "none", "raw": j("earlier", "low"), "dropped": "확신 low"})
    assert gated["said"] == "earlier" and gated["kind"] == "none"


def test_rejects_quote_not_in_source():
    kind, why = rj.accept(A, EARLY, j("earlier", oq="막말로 징계 위기"))
    assert kind == "none" and "후보 인용" in why
    kind, why = rj.accept(A, EARLY, j("earlier", aq="당이 중징계를 내렸다"))
    assert kind == "none" and "기준 기사 인용" in why


def test_rejects_too_short_quote():
    assert rj.accept(A, EARLY, j("earlier", oq="발언"))[0] == "none"


def test_quote_tolerates_whitespace_and_quote_marks():
    assert rj.quote_in("“하이에나”  발언", "최민희, 국감장서 '하이에나' 발언 논란".replace("'", "”"))
    assert rj.accept(A, EARLY, j("earlier", oq="국감장서  '하이에나' 발언"))[0] == "earlier"


def test_rejects_wrong_direction():
    assert rj.accept(A, LATE, j("earlier", oq="재심을 청구했다"))[0] == "none"
    assert rj.accept(A, EARLY, j("later"))[0] == "none"
    assert rj.accept(A, LATE, j("later", oq="재심을 청구했다"))[0] == "later"


def test_none_stays_none():
    assert rj.accept(A, EARLY, j("none")) == ("none", None)


def _fake(payload):
    def req(model, anchor, cands):
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=json.dumps(payload, ensure_ascii=False))])
    return req


def test_judge_maps_ids_and_marks_missing_answers():
    payload = {"links": [{"id": "c0", **j("earlier")}]}
    out = rj.judge(A, [EARLY, LATE], _request_fn=_fake(payload))
    assert [r["kind"] for r in out] == ["earlier", "none"]
    assert out[1]["dropped"] == "답 없음"


def test_judge_failure_returns_nothing_so_pair_is_retried():
    def boom(*a):
        raise RuntimeError("network")
    assert rj.judge(A, [EARLY], _request_fn=boom) == []


def test_refusal_falls_back_then_gives_up():
    calls = []
    def req(model, a, c):
        calls.append(model)
        return SimpleNamespace(stop_reason="refusal", content=[])
    out = rj.judge(A, [EARLY], _request_fn=req)
    assert calls == [rj.MODEL, rj.QUALITY_FALLBACK_MODEL]
    assert out[0]["kind"] == "none"


def test_prompt_has_dates_and_ids():
    p = rj.build_prompt(A, [EARLY, LATE])
    assert "[기준] 2026-11-10" in p and "[c0] 2026-10-28" in p and "[c1] 2026-11-20" in p


def test_row_keeps_quotes_only_for_links():
    r = rj.row_of(A, {"item": EARLY, "kind": "earlier", "raw": j("earlier")})
    assert r["related_quote"] and r["kind"] == "earlier"
    r = rj.row_of(A, {"item": LATE, "kind": "none", "raw": j("earlier", "low"), "dropped": "확신 low"})
    assert r["related_quote"] is None and r["reason"] == "확신 low"


def test_score_counts_direction():
    sets = [{"anchor": A, "candidates": [EARLY, LATE, {"id": "d", "title": "x"}],
             "labels": {"b": "earlier", "c": "later", "d": "unsure"}}]
    s = rj.score(sets, {("a", "b"): "earlier", ("a", "c"): "earlier", ("a", "d"): "later"})
    assert s["precision"] == 0.5 and s["recall"] == 0.5
    assert s["per_kind"]["earlier"] == {"precision": "1/2", "recall": "1/1"}


def test_schema_is_strict():
    item = rj.OUTPUT_SCHEMA["properties"]["links"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"])
