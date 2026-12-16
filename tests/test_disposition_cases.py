"""disposition_cases.build — 처분 기록을 사건·코드로 나누는 규칙 (LLM 없음)."""
from disposition_cases import build, FEATURE_VERSION


def row(i, **kw):
    base = {
        "id": f"{i:08d}-0000-0000-0000-000000000000",
        "category": "criminal_conviction",
        "camp": "red",
        "actor_name": "홍길동",
        "criminal_stage": "indicted",
        "institutional_stage": None,
        "source_tier": 1,
        "verified": True,
        "first_reported_at": "2026-10-01T00:00:00+00:00",
        "last_reported_at": "2026-10-02T00:00:00+00:00",
        "summary": "기소",
        "av": "v3",
    }
    base.update(kw)
    return base


def run(rows, ov=None, rules=None):
    return build(rows, ov or {}, rules or [])


def test_stages_of_one_case_share_a_case_key():
    cases, codes = run([
        row(1, criminal_stage="indicted", summary="기소"),
        row(2, criminal_stage="guilty_1st", summary="1심 징역 2년"),
        row(3, criminal_stage="confirmed", summary="대법 확정"),
    ])
    assert len(cases) == 1
    assert {c["case_key"] for c in codes} == {"red|홍길동|형사"}
    assert [c["kind"] for c in codes] == ["indicted", "guilty_1st", "confirmed"]
    assert all(c["feature_version"] == FEATURE_VERSION for c in codes)


def test_procedural_news_is_not_a_disposition():
    _, codes = run([row(1, criminal_stage="guilty_1st", summary="결심 공판에서 징역 3년 구형")])
    assert codes[0]["is_disposition"] is False
    assert codes[0]["kind"] is None


def test_acquittal_overrides_llm_stage():
    # LLM 이 2심 무죄를 guilty_2nd 로 잡은 경우가 실제로 있었다
    _, codes = run([row(1, criminal_stage="guilty_2nd", summary="항소심 무죄")])
    assert codes[0]["kind"] == "not_guilty"


def test_investigation_is_excluded():
    _, codes = run([row(1, criminal_stage="investigation", summary="압수수색")])
    assert codes[0]["is_disposition"] is False


def test_unverified_low_tier_fails_gate():
    _, codes = run([row(1, source_tier=3, verified=False), row(2, source_tier=4)])
    assert [c["verified_gate"] for c in codes] == [False, False]


def test_rules_split_cases_by_charge():
    rules = [["홍길동", "뇌물", "뇌물"], ["홍길동", "선거법", "선거법"]]
    cases, _ = run([row(1, summary="뇌물 기소"), row(2, summary="선거법 기소")], rules=rules)
    assert set(cases) == {"red|홍길동|뇌물", "red|홍길동|선거법"}


def test_override_role_marks_case_and_label():
    ov = {row(1)["id"]: {"role": "family", "case_label": "배우자 사건"}}
    cases, codes = run([row(1)], ov=ov)
    (case,) = cases.values()
    assert case["person_role"] == "family"
    assert case["case_key"] == "red|홍길동|배우자 사건·family"
    assert codes[0]["coder"].startswith("review:")


def test_override_not_disposition():
    ov = {row(1)["id"]: {"not_disposition": "정책 결정"}}
    _, codes = run([row(1)], ov=ov)
    assert codes[0]["is_disposition"] is False
    assert codes[0]["exclude_reason"] == "정책 결정"


def test_impeachment_rows_are_one_constitutional_case():
    cases, codes = run([
        row(1, category="official_misconduct", institutional_stage="impeachment_passed"),
        row(2, category="official_misconduct", institutional_stage="impeachment_upheld"),
    ])
    assert list(cases) == ["red|홍길동|탄핵"]
    assert codes[1]["kind"] == "impeachment_upheld"


def test_non_scored_categories_are_skipped():
    cases, codes = run([row(1, category="policy")])
    assert cases == {} and codes == []


def test_seed_placeholder_dates_are_flagged():
    _, codes = run([row(1, av="-", created_at="2026-09-16T03:00:00+00:00",
                           last_reported_at="2025-05-25T00:00:00+00:00")])
    assert codes[0]["date_quality"] == "placeholder"
