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


def test_story_offtopic_plan_picks_and_guards_over_half():
    from structure_audit import story_offtopic_plan
    story = {"slug": "s", "title": "한준호 행정안전부 장관 지명·임명", "blurb": ""}
    arts = [{"id": f"a{i}", "title": t} for i, t in enumerate([
        "한준호 행안부 장관 후보자 청문회", "이 대통령 G20 순방 출국", "한준호 임명안 재가",
        "대통령 지지율 33.2%", "한준호 청문보고서 채택", "성분헌혈=조혈모세포 기증 주장 검증"])]

    def judge(title, blurb, titles):
        return [i for i, t in enumerate(titles) if "한준호" not in t]

    off = story_offtopic_plan(story, arts, judge)
    assert [a["id"] for a in off] == ["a1", "a3", "a5"]

    # 거의 다 관계없다고 하면 남는 기사가 너무 적으니 내리지 않는다
    assert story_offtopic_plan(story, arts, lambda *_: [0, 1, 2, 3, 4]) == []
    # 많이 섞였어도 두 번 다 같은 답이고 기사가 충분히 남으면 내린다
    many = [{"id": f"m{i}", "title": f"t{i}"} for i in range(12)]
    assert len(story_offtopic_plan(story, many, lambda *_: list(range(7)))) == 7
    # 두 번째 답이 많이 다르면 건너뛴다
    answers = iter([list(range(7)), [0, 8, 9, 10, 11, 1, 2]])
    assert story_offtopic_plan(story, many, lambda *_: next(answers)) == []
    # 판정 실패면 아무것도 내리지 않는다
    assert story_offtopic_plan(story, arts, lambda *_: None) == []


class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.op, self.payload = db, table, {}, "select", None

    def select(self, *_):
        return self

    def eq(self, k, v):
        self.filters[k] = v
        return self

    def gte(self, *_):
        return self

    def order(self, *_):
        return self

    def range(self, *_):
        return self

    def upsert(self, row):
        self.op, self.payload = "upsert", row
        return self

    def update(self, row):
        self.op, self.payload = "update", row
        return self

    def execute(self):
        class R:
            pass
        r = R()
        if self.op == "select":
            r.data = self.db["select"].get(self.table, [])
        else:
            self.db["writes"].append((self.table, self.op, self.payload, dict(self.filters)))
            r.data = []
        return r


class _Client:
    def __init__(self, db):
        self.db = db

    def table(self, name):
        return _Q(self.db, name)


def test_story_articles_hides_offtopic_and_records_it():
    import structure_audit as sa
    recent = sa.NOW.isoformat()
    db = {"writes": [], "select": {
        "storylines": [{"id": "st1", "slug": "s", "title": "한준호 장관 임명", "blurb": ""}],
        "storyline_articles": [{"issue_id": f"i{i}", "issues": {"title": t, "created_at": recent}}
                               for i, t in enumerate(["한준호 청문회", "G20 순방 출국", "한준호 임명", "한준호 보고서"])],
    }}
    backup = {}
    m = sa.story_articles(_Client(db), True, 1, backup,
                          judge_fn=lambda title, blurb, titles: [i for i, t in enumerate(titles) if "한준호" not in t])
    assert m["off_topic"] == 1 and m["articles"] == 4
    assert backup["story_off_topic"][0]["issue_id"] == "i1"
    kinds = [(t, op) for t, op, *_ in db["writes"]]
    assert ("storyline_offtopic", "upsert") in kinds and ("storyline_articles", "update") in kinds
    upd = [w for w in db["writes"] if w[0] == "storyline_articles"][0]
    assert upd[2] == {"hidden": True, "hidden_reason": "off_topic"} and upd[3]["issue_id"] == "i1"

    # 읽기만 하면 아무것도 쓰지 않는다
    db["writes"].clear()
    sa.story_articles(_Client(db), False, 1, {}, judge_fn=lambda *a: [1])
    assert db["writes"] == []


def test_story_golden_fixture_scores():
    from structure_audit import eval_story_golden
    data = json.load(open("tests/fixtures/story_golden.json", encoding="utf-8"))
    offs = {a["title"] for st in data["stories"] for a in st["articles"] if a["off"]}
    perfect = eval_story_golden("tests/fixtures/story_golden.json",
                                judge_fn=lambda t, b, titles: [i for i, x in enumerate(titles) if x in offs])
    assert perfect["recall"] == 1.0 and perfect["wrongly_hidden"] == []
    none = eval_story_golden("tests/fixtures/story_golden.json", judge_fn=lambda *a: [])
    assert none["caught"] == 0 and len(none["missed"]) == none["off"] == 8
