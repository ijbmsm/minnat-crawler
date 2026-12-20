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


# ── fv2: 기사 제목으로 판정 ─────────────────────────────────────────────

def art(i, title, day):
    return {"id": f"a{i}", "title": title, "published_at": f"{day}T03:00:00+00:00"}


def test_article_kind_reads_headlines():
    from disposition_cases import article_kind
    assert article_kind("오세훈 여론조사비 대납 항소심 무죄") == "not_guilty"
    assert article_kind("오세훈 1심 당선무효형, 2심 진행") == "guilty_1st"
    assert article_kind("오세훈 여론조사비 대납 의혹 2심 선고") is None      # 선고했다는 말만으로는 결과를 모른다
    assert article_kind("尹 항소심 내란 혐의 사형 구형") is None              # 절차
    assert article_kind("윤석열 항소심 집행유예, 대법원 상고") == "guilty_2nd"
    assert article_kind("대법, 한덕수 내란죄 파기환송") == "remanded"
    assert article_kind("한덕수 내란 혐의 대법원서 일부 유죄 확정") == "confirmed"
    assert article_kind("홍문종 전 의원, 광복절 특별사면 대상에 포함") == "pardoned"
    assert article_kind("여당, 전직 대통령 사면 요구") is None
    assert article_kind("심재철 의원, 예산정보 유출 혐의 검찰 기소유예 처분") == "suspended_indictment"
    assert article_kind("윤석열 항소심서 \"국회 봉쇄 없었다\" 주장") is None


def test_later_articles_beat_stale_summary():
    # 실제 오세훈 묶음: 요약은 첫 기사(1심 유죄), 뒤 기사 대부분이 2심 무죄
    arts = [art(1, "오세훈 1심 당선무효형, 2심 진행", "2026-10-22")]
    arts += [art(10 + k, "오세훈 정치자금법 항소심 무죄", "2026-10-23") for k in range(5)]
    arts += [art(20, "정치자금법 위반 2심서 벌금형 선고", "2026-10-23"),
             art(21, "오세훈 항소심 무죄…정치권 반응 엇갈려", "2026-10-26")]
    _, codes = run([row(1, criminal_stage="guilty_2nd", summary="오세훈 1심 당선무효형, 2심 진행", articles=arts)])
    (c,) = codes
    assert c["kind"] == "not_guilty"
    assert c["decided_on"] == "2026-10-23"
    assert c["date_quality"] == "article"


def test_other_case_in_same_cluster_becomes_its_own_part():
    rules = [["홍길동", "정치자금", "정치자금"], ["홍길동", "선거법|허위사실", "선거법"], ["홍길동", ".", "내란"]]
    arts = [art(1, "홍길동 정치자금법 항소심 무죄", "2026-10-23"),
            art(2, "홍길동 내란 혐의 2심 사형 구형", "2026-10-29"),
            art(3, "홍길동 허위사실공표 2심도 유죄", "2026-11-04"),
            art(4, "홍길동 선거법 위반 2심서도 유죄", "2026-11-04"),
            art(5, "홍길동 항소심 집행유예, 대법원 상고", "2026-11-04")]   # 혐의 표지 없음 → 세지 않음
    cases, codes = run([row(1, criminal_stage="guilty_2nd", summary="홍길동 정치자금법 항소심 무죄",
                            articles=arts)], rules=rules)
    by = {c["case_key"]: c for c in codes}
    assert by["red|홍길동|정치자금"]["kind"] == "not_guilty" and by["red|홍길동|정치자금"]["part"] == ""
    sel = by["red|홍길동|선거법"]
    assert sel["kind"] == "guilty_2nd" and sel["part"] == "선거법" and sel["decided_on"] == "2026-11-04"
    assert "red|홍길동|내란" not in by
    assert cases["red|홍길동|선거법"]["charge_label"] == "선거법"


def test_review_override_yields_only_to_newer_articles():
    rid = row(1)["id"]
    arts = [art(1, "홍길동 1심 무죄", "2026-10-30")]
    _, codes = run([row(1, criminal_stage="guilty_1st", summary="1심 징역 2년", articles=arts)],
                   ov={rid: {"kind": "guilty_1st"}})
    assert codes[0]["kind"] == "guilty_1st"          # 검토일(12-16) 전 기사 → 검토가 이긴다
    arts.append(art(2, "홍길동 항소심 무죄", "2026-12-18"))
    _, codes = run([row(1, criminal_stage="guilty_1st", summary="1심 징역 2년", articles=arts)],
                   ov={rid: {"kind": "guilty_1st"}})
    assert codes[0]["kind"] == "not_guilty"          # 검토 뒤에 새 결정이 나왔다


def test_seed_rows_keep_summary_coding():
    arts = [art(1, "홍길동 1심 무죄", "2024-11-15")]
    _, codes = run([row(1, av="-", created_at="2026-09-16T03:00:00+00:00", criminal_stage="guilty_1st",
                        summary="1심 징역 2년", articles=arts)])
    assert codes[0]["kind"] == "guilty_1st" and codes[0]["date_quality"] != "article"


def test_unclassifiable_articles_fall_back_to_summary():
    arts = [art(1, "홍길동 \"억울하다\" 주장", "2026-10-01")]
    _, codes = run([row(1, criminal_stage="guilty_1st", summary="1심 징역 2년", articles=arts)])
    assert codes[0]["kind"] == "guilty_1st" and codes[0]["date_quality"] == "report"
