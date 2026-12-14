"""사안 원고를 다시 쓸 때 기사 연결이 장에서 떨어지지 않는지."""
from storyline_builder import _relink_articles, _replace_chapters, _upsert_story, article_rows


class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.op, self.filters, self.payload = db, table, "select", {}, None

    def select(self, *_):
        self.op = "select"; return self

    def delete(self):
        self.op = "delete"; return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload; return self

    def update(self, payload):
        self.op, self.payload = "update", payload; return self

    def eq(self, k, v):
        self.filters[k] = v; return self

    def execute(self):
        rows = self.db.setdefault(self.table, [])
        match = [r for r in rows if all(r.get(k) == v for k, v in self.filters.items())]
        if self.op == "delete":
            if self.table == "storyline_chapters":
                gone = {r["id"] for r in match}
                for a in self.db.get("storyline_articles", []):
                    if a.get("chapter_id") in gone:
                        a["chapter_id"] = None          # ON DELETE SET NULL
            self.db[self.table] = [r for r in rows if r not in match]
            return type("R", (), {"data": match})
        if self.op == "update":
            for r in match:
                r.update(self.payload)
            return type("R", (), {"data": match})
        if self.op == "insert":
            row = dict(self.payload)
            if self.table == "storyline_articles":
                if any(r["storyline_id"] == row["storyline_id"] and r["issue_id"] == row["issue_id"] for r in rows):
                    raise Exception("duplicate key value violates unique constraint")
            row.setdefault("id", f"{self.table}-{len(rows) + 1}-{row.get('position', row.get('issue_id'))}")
            rows.append(row)
            return type("R", (), {"data": [row]})
        return type("R", (), {"data": match})


class FakeClient:
    def __init__(self):
        self.db = {}

    def table(self, name):
        return _Q(self.db, name)


def _chapters():
    return [
        {"position": 1, "when": "2026.9", "grade": "claim",
         "events": [{"id": "a1", "published_at": "2026-09-01"}, {"id": "a2", "published_at": "2026-09-02"}]},
        {"position": 2, "when": "2026.10", "grade": "claim",
         "events": [{"id": "a3", "published_at": "2026-10-01"}]},
    ]


def _linked(db):
    return sorted((a["issue_id"], a["chapter_id"] is not None) for a in db["storyline_articles"])


def test_다시_써도_기사가_장에_붙어_있다():
    c = FakeClient()
    _replace_chapters(c, "s1", _chapters(), {"chapters": []})
    _replace_chapters(c, "s1", _chapters(), {"chapters": []})   # 원고 다시 쓰기
    assert _linked(c.db) == [("a1", True), ("a2", True), ("a3", True)]


def test_떨어진_기사를_원고_없이_다시_붙인다():
    c = FakeClient()
    _replace_chapters(c, "s1", _chapters(), {"chapters": []})
    for a in c.db["storyline_articles"]:
        a["chapter_id"] = None                                    # 예전 버그로 떨어진 상태
    assert _relink_articles(c, "s1", _chapters()) is True
    assert _linked(c.db) == [("a1", True), ("a2", True), ("a3", True)]
    assert len(c.db["storyline_chapters"]) == 2                   # 장(원고)은 그대로


def test_장_수가_다르면_다시_붙이지_않는다():
    c = FakeClient()
    _replace_chapters(c, "s1", _chapters()[:1], {"chapters": []})
    assert _relink_articles(c, "s1", _chapters()) is False


def test_같은_기사는_한_번만():
    ch = {"position": 1, "when": "x", "events": [{"id": "a1", "published_at": "d"}, {"id": "a1", "published_at": "d"}]}
    assert len(article_rows("s", "c", ch)) == 1


def test_다른_실행이_먼저_만든_묶음은_새로_넣지_않는다():
    c = FakeClient()
    c.db["storylines"] = [{"id": "s9", "group_key": "g1", "hidden": False, "title": "옛"}]
    sid = _upsert_story(c, None, {"group_key": "g1", "title": "새", "hidden": False})
    assert sid == "s9"
    assert len(c.db["storylines"]) == 1 and c.db["storylines"][0]["title"] == "새"


def test_없는_묶음은_새로_넣는다():
    c = FakeClient()
    c.db["storylines"] = [{"id": "s9", "group_key": "g1", "hidden": True}]
    _upsert_story(c, None, {"group_key": "g1", "title": "새", "hidden": False})
    assert len(c.db["storylines"]) == 2
