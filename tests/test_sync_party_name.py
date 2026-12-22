"""sync_politicians 가 화면 표기용 실제 정당명(party_name, 057)을 쓰는지.

parties 는 진영마다 한 줄이라 조국혁신당 의원이 '더불어민주당'으로 나왔다.
진영(party_id)은 그대로 두고 party_name 만 따로 채워야 한다.
"""
import sync_politicians as sp


class _Q:
    def __init__(self, store, table):
        self.store, self.table, self._update, self._eq = store, table, None, None

    def select(self, *_a, **_k):
        return self

    def insert(self, rows):
        self.store.setdefault("insert", []).extend(rows if isinstance(rows, list) else [rows])
        return self

    def update(self, changes):
        self._update = changes
        return self

    def eq(self, _col, val):
        self._eq = val
        return self

    def execute(self):
        if self._update is not None:
            self.store.setdefault("update", []).append((self._eq, self._update))

        class R:
            pass

        r = R()
        r.data = self.store["rows"].get(self.table, [])
        return r


class _Client:
    def __init__(self, store):
        self.store = store

    def table(self, name):
        return _Q(self.store, name)


def _run(monkeypatch, existing, members):
    store = {"rows": {
        "parties": [{"id": "P-BLUE", "camp": "blue"}, {"id": "P-RED", "camp": "red"}],
        "politicians": existing,
    }}
    monkeypatch.setattr(sp, "get_client", lambda: _Client(store))
    monkeypatch.setattr(sp, "fetch_assembly_members", lambda: members)
    monkeypatch.setattr(sp, "GOVERNMENT_OFFICIALS", [])
    sp.sync_to_db()
    return store


def test_existing_member_gets_real_party_name(monkeypatch):
    existing = [{"id": "x1", "name": "신장식", "party_id": "P-BLUE", "position": "의원", "party_name": None}]
    members = [{"name": "신장식", "party_name": "조국혁신당", "camp": "blue", "position": "의원"}]
    store = _run(monkeypatch, existing, members)
    assert store["update"] == [("x1", {"party_name": "조국혁신당"})]  # 진영(party_id)은 그대로


def test_new_member_inserted_with_party_name(monkeypatch):
    members = [{"name": "새의원", "party_name": "개혁신당", "camp": "red", "position": "의원"}]
    store = _run(monkeypatch, [], members)
    assert store["insert"][0]["party_name"] == "개혁신당"
    assert store["insert"][0]["party_id"] == "P-RED"


def test_unchanged_party_name_is_not_rewritten(monkeypatch):
    existing = [{"id": "x1", "name": "김의원", "party_id": "P-BLUE", "position": "의원", "party_name": "더불어민주당"}]
    members = [{"name": "김의원", "party_name": "더불어민주당", "camp": "blue", "position": "의원"}]
    store = _run(monkeypatch, existing, members)
    assert "update" not in store


def test_satellite_party_is_shown_as_merged_party(monkeypatch):
    existing = [{"id": "x1", "name": "비례의원", "party_id": "P-RED", "position": "의원", "party_name": "국민의미래"}]
    members = [{"name": "비례의원", "party_name": "국민의미래", "camp": "red", "position": "의원"}]
    store = _run(monkeypatch, existing, members)
    assert store["update"] == [("x1", {"party_name": "국민의힘"})]


def test_mixed_satellite_party_is_left_blank(monkeypatch):
    # 더불어민주연합 몫에는 진보당·기본소득당 의원도 있어 한 이름으로 못 바꾼다
    existing = [{"id": "x1", "name": "비례의원", "party_id": "P-BLUE", "position": "의원", "party_name": None}]
    members = [{"name": "비례의원", "party_name": "더불어민주연합", "camp": "blue", "position": "의원"}]
    store = _run(monkeypatch, existing, members)
    assert "update" not in store
