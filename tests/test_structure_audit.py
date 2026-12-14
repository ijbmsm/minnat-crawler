"""구조 점검 — DB·LLM 없이 도는 부분."""
import json

from structure_audit import eval_golden, integrity_plan, link_checks, rejudge, story_checks


def test_integrity_finds_ghost_and_missing_membership():
    issues = [{"id": "i1", "event_id": "new"}, {"id": "i2", "event_id": "e2"}, {"id": "i3", "event_id": None}]
    memberships = [{"cluster_id": "old", "issue_id": "i1"},   # 유령: 기사는 new 로 옮겼는데 old 소속이 남음
                   {"cluster_id": "x", "issue_id": "i3"}]     # 사건 없는 기사 — 손대지 않는다
    clusters = [{"id": "old", "issue_count": 1, "is_active": True}, {"id": "new", "issue_count": 1, "is_active": True},
                {"id": "e2", "issue_count": 1, "is_active": True}, {"id": "x", "issue_count": 1, "is_active": True}]
    p = integrity_plan(issues, memberships, clusters)
    assert p["ghost"] == [{"cluster_id": "old", "issue_id": "i1"}]
    assert sorted(m["issue_id"] for m in p["missing"]) == ["i1", "i2"]
    assert p["counts"] == [{"id": "old", "old": 1, "new": 0, "deactivate": True}]
    assert p["no_event"] == 1


def test_link_checks_direction_and_contradiction():
    items = {"a": {"published_at": "2026-12-10T00:00:00Z"}, "b": {"published_at": "2026-12-12T00:00:00Z"},
             "c": {"published_at": "2026-12-10T05:00:00Z"}}
    rows = [{"issue_id": "a", "related_id": "b", "kind": "earlier"},     # b 가 이틀 뒤인데 '이전' → 방향 틀림
            {"issue_id": "a", "related_id": "c", "kind": "earlier"},     # 같은 날 — 따지지 않는다
            {"issue_id": "c", "related_id": "a", "kind": "earlier"}]     # 양쪽이 서로를 '이전'이라 함 → 모순
    d = link_checks(rows, items)
    assert [r["related_id"] for r in d["wrong_direction"]] == ["b"]
    assert len(d["contradict"]) == 1


def test_rejudge_returns_only_changed():
    items = {k: {"id": k, "title": k, "published_at": "2026-12-14T00:00:00Z"} for k in "abc"}
    rows = [{"issue_id": "a", "related_id": "b", "kind": "other_side"}, {"issue_id": "a", "related_id": "c", "kind": "earlier"}]

    def fake(anchor, cands):
        return [{"item": items["b"], "kind": "none", "raw": {"relation": "same"}},
                {"item": items["c"], "kind": "earlier", "raw": {"relation": "earlier"}}]
    ch = rejudge(rows, items, fake)
    assert len(ch) == 1 and ch[0]["said"] == "same" and ch[0]["old"]["related_id"] == "b"


def test_story_checks():
    stories = [{"id": "s1", "flow": {"beats": [
        {"date": "2026-12-01", "issue_ids": ["x"]},
        {"date": "2026-11-30", "issue_ids": ["y"], "reacts_to": 1},
        {"date": "2026-12-05", "issue_ids": []}]}}]
    m = story_checks(stories, {"x": "2026-12-01T00:00:00Z", "y": "2026-11-29T00:00:00Z"})
    assert m["out_of_order"] == 1 and m["reacts_forward"] == 1 and m["beat_no_source"] == 1
    assert m["beat_after_sources"] == 1   # 11-30 장면의 근거 기사는 11-29 뿐


def test_golden_fixture_is_well_formed_and_eval_counts(tmp_path):
    data = json.load(open("tests/fixtures/structure_golden.json", encoding="utf-8"))
    labels = {"correct", "same_news", "unrelated", "wrong_direction", "unsure"}
    assert data["links"] and all(p["label"] in labels for p in data["links"])
    ids = {p["issue_id"] for p in data["links"]} | {p["related_id"] for p in data["links"]}
    items = {i: {"id": i, "title": i, "published_at": "2026-12-14T00:00:00Z"} for i in ids}

    def keep_correct(anchor, cands):   # 맞는 연결만 그대로 잇는 이상적인 판정기
        gold = {(p["issue_id"], p["related_id"]): p for p in data["links"]}
        out = []
        for c in cands:
            p = gold[(anchor["id"], c["id"])]
            ok = p["label"] == "correct"
            out.append({"item": c, "kind": p["kind"] if ok else "none",
                        "raw": {"relation": p["kind"] if ok else ("same" if p["label"] == "same_news" else "none")}})
        return out
    r = eval_golden("tests/fixtures/structure_golden.json", keep_correct, items)
    bad = sum(1 for p in data["links"] if p["label"] not in ("correct", "unsure"))
    assert r["errors_removed"] == f"{bad}/{bad}" and r["after_error_rate"] == 0
    assert r["new_judge"]["error_rate"] == 0


def test_rejudge_keeps_gate_drops_and_applies_same_none_and_flips():
    old = [{"issue_id": "a", "related_id": x, "kind": "earlier"} for x in "bcde"]
    items = {i: {"id": i, "title": i, "published_at": "2026-12-10T00:00:00Z"} for i in "abcde"}
    said = {"b": ("none", "earlier"), "c": ("none", "same"), "d": ("other_side", "other_side"), "e": ("none", "none")}

    def judge(anchor, cands):
        return [{"item": c, "kind": said[c["id"]][0], "raw": {"relation": said[c["id"]][1]}} for c in cands]
    changed = rejudge(old, items, judge)
    assert sorted(ch["old"]["related_id"] for ch in changed) == ["c", "d", "e"]
