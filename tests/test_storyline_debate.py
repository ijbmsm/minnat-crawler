"""쟁점 토론 검사 (네트워크 없이)."""
import storyline_debate as sd


def _rows(n=10):
    return [{"id": f"id{i}", "_sid": f"a{i}", "title": f"기사{i}", "summary": "", "actor_name": "", "actor_party": ""}
            for i in range(1, n + 1)]


def _raw(**over):
    raw = {
        "debatable": True, "reason": "",
        "question": "CPTPP 가입을 추진해야 하나?",
        "background": "정부가 가입 신청을 검토한다고 밝혔다.",
        "side_a": {"label": "추진해야 한다", "position": "수출 시장이 넓어진다.",
                   "arguments": [{"text": "관세가 낮아져 수출 기업에 유리하다", "sources": ["a1"]},
                                 {"text": "공급망 협력에 참여할 수 있다", "sources": ["a2"]}]},
        "side_b": {"label": "신중해야 한다", "position": "농업 피해가 크다.",
                   "arguments": [{"text": "농수산업 피해 대책이 부족하다", "sources": ["a3"]}]},
    }
    raw.update(over)
    return raw


def test_valid_debate_equalises_sides():
    d, problems = sd.validate(_raw(), _rows(), None)
    assert d is not None, problems
    assert len(d["side_a"]["arguments"]) == len(d["side_b"]["arguments"]) == 1
    assert d["side_a"]["arguments"][0]["issue_ids"] == ["id1"]


def test_rejects_election_and_party_words():
    for q in ["다음 총선에서 여당을 심판해야 하나?", "국민의힘 주장이 옳은가?", "후보 단일화가 필요한가?"]:
        d, problems = sd.validate(_raw(question=q), _rows(), None)
        assert d is None, q


def test_rejects_politician_name_in_question():
    flow = {"beats": [{"who": "홍길동 의원", "party": "국민의힘"}]}
    d, _ = sd.validate(_raw(question="홍길동의 발언은 적절했나?"), _rows(), flow)
    assert d is None


def test_rejects_loaded_wording_and_party_label():
    d, _ = sd.validate(_raw(question="정부의 꼼수 증세를 받아들여야 하나?"), _rows(), None)
    assert d is None
    side = _raw()["side_a"] | {"label": "민주당 편"}
    d, _ = sd.validate(_raw(side_a=side), _rows(), None)
    assert d is None


def test_drops_unsourced_or_offtopic_arguments():
    side_b = {"label": "신중해야 한다", "position": "x",
              "arguments": [{"text": "근거 없는 말", "sources": ["a99"]}]}
    d, _ = sd.validate(_raw(side_b=side_b), _rows(), None)
    assert d is None   # 한쪽 논거가 없다
    d, _ = sd.validate(_raw(), _rows(), {"off_topic": ["id3"]})
    assert d is None   # b 의 유일한 근거가 딴 얘기 기사


def test_not_debatable():
    d, problems = sd.validate({"debatable": False, "reason": "사실 확인만 남음"}, _rows(), None)
    assert d is None and problems[0].startswith("토론 아님")


def test_question_format():
    d, _ = sd.validate(_raw(question="CPTPP 가입 추진"), _rows(), None)
    assert d is None


# ── 결론 확인 ──

def _articles(n=5):
    return [{"id": f"i{k}", "title": f"기사{k}", "summary": "요약", "published_at": f"2026-12-{10 + k:02d}T01:00:00Z",
             "source_name": "연합뉴스"} for k in range(1, n + 1)]


def test_recent_rows_orders_and_numbers():
    rows = sd.recent_rows(list(reversed(_articles(5))), n=3)
    assert [r["id"] for r in rows] == ["i3", "i4", "i5"]
    assert [r["_sid"] for r in rows] == ["a1", "a2", "a3"]


def test_state_key_changes_with_articles_and_now():
    a = _articles(3)
    k1 = sd.state_key(a, {"summary": {"now": "청문보고서 채택"}})
    assert k1 == sd.state_key(list(reversed(a)), {"summary": {"now": "청문보고서 채택"}})
    assert k1 != sd.state_key(a + _articles(4)[3:], {"summary": {"now": "청문보고서 채택"}})
    assert k1 != sd.state_key(a, {"summary": {"now": "대통령 재가"}})


def test_validate_conclusion():
    rows = sd.recent_rows(_articles(3))
    assert sd.validate_conclusion({"decided": False, "conclusion": "", "sources": []}, rows) == (None, [])
    ok, probs = sd.validate_conclusion(
        {"decided": True, "conclusion": "12월 14일 대통령이 임명안을 재가했다.", "sources": ["a3", "a9"]}, rows)
    assert ok == {"conclusion": "12월 14일 대통령이 임명안을 재가했다.", "issue_ids": ["i3"]} and probs == []
    bad, probs = sd.validate_conclusion({"decided": True, "conclusion": "재가했다", "sources": ["a9"]}, rows)
    assert bad is None and probs
