from datetime import date
from types import SimpleNamespace as N

import pytest

import api_budget as b


def _msg(model, i, o, searches=0):
    return N(model=model, usage=N(input_tokens=i, output_tokens=o, cache_read_input_tokens=0,
                                  cache_creation_input_tokens=0,
                                  server_tool_use=N(web_search_requests=searches)))


def test_비용_계산():
    assert b.cost_of(_msg("claude-sonnet-5-5", 1_000_000, 100_000)) == pytest.approx(3.0)
    assert b.cost_of(_msg("claude-haiku-5-5", 100_000, 1_000_000)) == pytest.approx(0.51)
    assert b.cost_of(_msg("claude-haiku-5-5", 200_000, 0)) == pytest.approx(0.10)  # 100K 넘으면 $0.50/MTok
    assert b.cost_of(_msg("claude-haiku-5-5", 0, 0, searches=3)) == pytest.approx(0.03)
    assert b.cost_of(N()) == 0.0


def test_기본_한도(monkeypatch):
    monkeypatch.delenv("MINNAT_AI_DAY_USD", raising=False)
    monkeypatch.delenv("MINNAT_AI_MONTH_USD", raising=False)
    assert b.default_limits(date(2026, 12, 20)) == (0.9, 14.0)
    assert b.default_limits(date(2027, 1, 5)) == (4.0, 125.0)
    monkeypatch.setenv("MINNAT_AI_DAY_USD", "2")
    assert b.default_limits(date(2027, 1, 5))[0] == 2.0


def test_우선순위가_낮은_것부터_멈춘다(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setattr(b, "default_limits", lambda today=None: (1.0, 100.0))
    led = b.Ledger()
    monkeypatch.setattr(b, "LEDGER", led)
    led.local_unsynced = 0.4
    b.check("analyzer")          # 1순위: 100%
    b.check("relation_judge")    # 2순위: 85%
    b.check("storyline_builder") # 3순위: 45%
    with pytest.raises(b.BudgetExceeded):
        b.check("radar")         # 4순위: 35%
    led.local_unsynced = 0.6
    b.check("analyzer")
    with pytest.raises(b.BudgetExceeded):
        b.check("storyline_builder")  # 사안 원고는 한도 절반을 넘기지 않는다 — 나머지는 기사 분석 몫
    led.local_unsynced = 0.95
    b.check("analyzer")
    with pytest.raises(b.BudgetExceeded):
        b.check("relation_judge")


def test_모르는_기능은_가장_낮은_순위():
    assert b.tier_of("새_실험") == 4
    assert b.tier_of("analyzer") == 1


def test_DB_없으면_다시_쓰기를_막지_않는다(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    assert b.take_rewrite_slot() is True


def test_SDK_호출_자체가_막힌다(monkeypatch):
    """model_caps 를 import 하면 anthropic SDK 의 create·stream 앞에 예산 문이 선다.
    한도 0 이면 네트워크에 가기 전에 BudgetExceeded."""
    anthropic = pytest.importorskip("anthropic")
    import model_caps  # noqa: F401 — 설치
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setattr(b, "default_limits", lambda today=None: (0.0, 0.0))
    monkeypatch.setattr(b, "LEDGER", b.Ledger())
    c = anthropic.Anthropic(api_key="test-key-not-used")
    with pytest.raises(b.BudgetExceeded):
        c.messages.create(model="claude-haiku-5-5", max_tokens=10, messages=[{"role": "user", "content": "x"}])
    with pytest.raises(b.BudgetExceeded):
        with c.messages.stream(model="claude-haiku-5-5", max_tokens=10,
                               messages=[{"role": "user", "content": "x"}]):
            pass


def test_여러_스레드가_처음_읽어도_합계를_모른다고_건너뛰지_않는다(monkeypatch):
    """2026-12-18: 워커 6개가 동시에 시작하면 첫 스레드가 읽는 동안 나머지가 '합계를 몰라' 건너뛰었다."""
    import threading
    import time as _t

    monkeypatch.setenv("SUPABASE_URL", "https://example.invalid")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "x")
    monkeypatch.setattr(b, "default_limits", lambda today=None: (10.0, 100.0))
    led = b.Ledger()
    monkeypatch.setattr(b, "LEDGER", led)

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"day_usd": 0.1, "month_usd": 1.0}]

    def slow_post(*a, **k):
        _t.sleep(0.2)
        return Resp()

    import httpx
    monkeypatch.setattr(httpx, "post", slow_post)
    errors = []

    def worker():
        try:
            b.check("easy_explain")
        except b.BudgetExceeded as e:
            errors.append(str(e))

    ts = [threading.Thread(target=worker) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []
