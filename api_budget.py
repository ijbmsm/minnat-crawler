"""AI 호출 예산 — 하루·한 달 한도를 넘으면 호출하지 않는다.

2026-12-16: 12월 13~16일 나흘에 $205 가 나갔다(하루 ~$50). 쓸 수 있는 돈은 12월 남은
기간 약 $15, 2027년 1월부터 월 약 $130 이다. 개별 기능의 상한만으로는 막지 못한다 —
새 기능, 평가 워크플로, 개선 루프가 만든 PR 의 점검이 다 같은 키를 쓴다.
그래서 **SDK 호출 자체**에 문을 단다. model_caps 를 import 하면 설치된다.

- 쓴 돈은 Supabase `api_spend` 에 (날짜·기능·모델)별로 쌓는다. 실행이 여러 개라도 합이 맞다.
- 기능마다 우선순위(tier)가 있다. 한도가 가까워지면 덜 중요한 것부터 멈춘다.
    1 새 기사 분류·집필       하루 한도의 100% 까지
    2 관계 판정·사건 매칭      85%
    3 사안 원고·흐름          45%
    4 그 밖(쉽게 보기·레이더·토론·큰 이슈·점검·평가·보충) 35%
  2026-12-19: 3·4 를 70%·50% 에서 낮췄다. 크롤러는 실행마다 기사 분석 뒤 사안 원고를 쓰는데,
  아침 첫 실행에서 사안 원고(Sonnet, 호출당 $0.04)가 $0.42 를 써 오전 11시에 하루 $0.9 가 찼다.
  그 뒤로는 새 기사 분석이 막혀 오후·저녁 소식이 다음 날 아침에야 올라왔다(7일간 823건 대기).
  사안 원고가 하루 한도의 절반을 넘지 못하게 해 나머지를 기사 분석에 남긴다.
- 한도를 넘기면 BudgetExceeded 를 던진다. 호출부는 다른 API 오류처럼 그 항목을 건너뛴다
  (크레딧이 바닥났을 때와 같은 길이다).

한도는 환경변수로 바꾼다: MINNAT_AI_DAY_USD, MINNAT_AI_MONTH_USD (달러).
기본값은 아래 default_limits().

- 따로 떼어 둔 몫(RESERVES): 2026-12-22 운영자가 "하루 AI 예산을 $0.32 더 올려 커뮤니티 반응에 쓰라" 고 했다.
  커뮤니티 반응은 4순위라 매일 다른 기능이 하루 한도의 35% 를 먼저 채워 12-16 부터 한 번도 돌지 못했다.
  그래서 이 기능은 하루 자기 몫($0.32)까지는 우선순위 문을 거치지 않고 쓰고, 그 돈은 다른 기능의 하루 한도
  계산에서 뺀다(하루 한도가 그만큼 늘어난 것과 같다). 이번 달 전체 한도는 그대로라, 한도에 닿으면 모두 멈춘다.
  몫은 MINNAT_AI_REACTIONS_DAY_USD 로 바꾼다(0 이면 없앰).
"""
from __future__ import annotations

import inspect
import os
import threading
import time
from datetime import date, datetime, timezone

# ── 기능 → 우선순위 ──────────────────────────────────────────────────────────
# 호출 스택에서 **가장 바깥쪽**에 있는 이 표의 모듈로 기능을 정한다.
# (토론 결론 확인은 storyline_flow._call 을 거치지만 storyline_debate 가 바깥에 있다.)
TIERS: dict[str, int] = {
    "analyzer": 1, "writer": 1, "appointments": 1, "reanalyze": 1,
    "relation_judge": 2, "event_matcher": 2,
    "storyline_builder": 3, "storyline_author": 3, "storyline_flow": 3,
    "storyline_debate": 4, "big_stories": 4, "easy_explain": 4, "radar": 4,
    "community_reactions": 4, "structure_audit": 4, "embedding_eval": 4,
    "backfill_web_dispositions": 4, "backfill_writer_failures": 4,
}
SHARE = {1: 1.0, 2: 0.85, 3: 0.45, 4: 0.35}
DEFAULT_TIER = 4

# 단가 ($/MTok 입력, 출력) — model_caps.PRICES 와 같다. 순환 import 를 피해 여기 둔다.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-haiku-4-5-20251001": (1.00, 5.00),
}
WEB_SEARCH_USD = 0.01   # 웹 검색 1회

# 캐시 읽기 = 입력 단가 × 이 배수. 기본 0.1배, Sonnet 5.5 는 0.05배($0.10/MTok, 2026-12-22 가격 문서).
# 예전엔 모두 0.1배로 세서 Sonnet 캐시 읽기를 두 배로 잡았다.
CACHE_READ_MULT: dict[str, float] = {"claude-sonnet-5-5": 0.05}


def cache_read_mult(model: str) -> float:
    return CACHE_READ_MULT.get(model, 0.1)


def default_reserves() -> dict[str, float]:
    """기능별로 따로 떼어 둔 하루 몫 (달러). 위 설명의 RESERVES."""
    r = float(os.environ.get("MINNAT_AI_REACTIONS_DAY_USD") or 0.32)
    return {"community_reactions": r} if r > 0 else {}


class BudgetExceeded(Exception):
    """오늘(또는 이번 달) 이 기능에 쓸 돈이 남지 않았다."""


def default_limits(today: date | None = None) -> tuple[float, float]:
    """(하루, 한 달) 한도. 2026년 12월은 남은 돈이 약 $15 라 하루 $0.9."""
    today = today or datetime.now(timezone.utc).date()
    if (today.year, today.month) <= (2026, 12):
        day, month = 0.9, 14.0
    else:
        day, month = 4.0, 125.0
    day = float(os.environ.get("MINNAT_AI_DAY_USD") or day)
    month = float(os.environ.get("MINNAT_AI_MONTH_USD") or month)
    return day, month


def cost_of(message, model: str | None = None) -> float:
    u = getattr(message, "usage", None)
    if u is None:
        return 0.0
    model = model or getattr(message, "model", "") or ""
    pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    if model.startswith("claude-haiku-5") and (getattr(u, "input_tokens", 0) or 0) > 100_000:
        pin, pout = 0.50, 2.50
    inp = getattr(u, "input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    cr = getattr(u, "cache_read_input_tokens", 0) or 0
    cw = getattr(u, "cache_creation_input_tokens", 0) or 0
    stu = getattr(u, "server_tool_use", None)
    searches = (getattr(stu, "web_search_requests", 0) or 0) if stu is not None else 0
    return (inp * pin + cr * pin * cache_read_mult(model) + cw * pin * 1.25 + out * pout) / 1_000_000 + searches * WEB_SEARCH_USD


# ── 기능 찾기 ───────────────────────────────────────────────────────────────

def feature_of_stack() -> str:
    outer = None
    for fr in inspect.stack(context=0):
        name = os.path.splitext(os.path.basename(fr.filename))[0]
        if name in TIERS:
            outer = name          # 계속 올라가며 가장 바깥 것을 남긴다
    return outer or "other"


def tier_of(feature: str) -> int:
    return TIERS.get(feature, DEFAULT_TIER)


# ── 장부 ─────────────────────────────────────────────────────────────────────

class Ledger:
    """DB 의 오늘·이번 달 합계 + 이 실행에서 쓴 돈. DB 는 60초마다 다시 읽는다."""

    REFRESH_SEC = 60

    def __init__(self):
        self.db_day = 0.0
        self.db_month = 0.0
        self.local_unsynced = 0.0     # DB 에 못 쓴 이 실행의 지출
        self.read_at = 0.0
        self.db_ok = False
        self.day = None
        self.feature_day: dict[str, float] = {}   # 몫을 떼어 둔 기능의 오늘 지출 (DB + 이 실행)
        # 여러 스레드가 동시에 처음 읽을 때, 첫 스레드가 읽는 동안 나머지가 "아직 못 읽음"을
        # "합계를 모름"으로 보고 건너뛰던 문제(2026-12-18, 쉽게 보기 워커 6개) — 읽기를 한 줄로 세운다.
        self._lock = threading.Lock()

    # Supabase REST — supabase 패키지 없이 httpx 로. 환경변수가 없으면(테스트) DB 없이 돈다.
    def _rest(self):
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_SERVICE_KEY")
        if not url or not key:
            return None
        return url.rstrip("/"), {"apikey": key, "Authorization": f"Bearer {key}",
                                 "Content-Type": "application/json"}

    def refresh(self, force: bool = False) -> None:
        with self._lock:
            self._refresh(force)

    def _refresh(self, force: bool = False) -> None:
        today = datetime.now(timezone.utc).date()
        if self.day != today:
            self.day, self.read_at = today, 0.0
            self.feature_day = {}
        if not force and time.time() - self.read_at < self.REFRESH_SEC:
            return
        self.read_at = time.time()
        rest = self._rest()
        if rest is None:
            self.db_ok = False
            return
        base, headers = rest
        try:
            import httpx
            r = httpx.post(f"{base}/rest/v1/rpc/api_spend_totals", headers=headers,
                           json={"p_day": today.isoformat()}, timeout=10)
            r.raise_for_status()
            row = (r.json() or [{}])[0] if isinstance(r.json(), list) else (r.json() or {})
            self.db_day = float(row.get("day_usd") or 0)
            self.db_month = float(row.get("month_usd") or 0)
            self.db_ok = True
        except Exception as e:  # noqa: BLE001
            if self.db_ok or self.read_at:
                print(f"  [예산] 지출 합계를 못 읽었다 — 중요한 호출만 허용: {str(e)[:100]}")
            self.db_ok = False
            return
        for f, cap in default_reserves().items():
            try:
                import httpx
                fr = httpx.get(f"{base}/rest/v1/api_spend", headers=headers, timeout=10,
                               params={"day": f"eq.{today.isoformat()}", "feature": f"eq.{f}", "select": "cost_usd"})
                fr.raise_for_status()
                self.feature_day[f] = sum(float(x.get("cost_usd") or 0) for x in fr.json() or [])
            except Exception as e:  # noqa: BLE001
                # 몫을 얼마 썼는지 모르면 다 쓴 것으로 본다 (모르는 채로 더 쓰지 않는다)
                self.feature_day[f] = max(self.feature_day.get(f, 0.0), cap)
                print(f"  [예산] {f} 몫 지출을 못 읽었다 — 몫은 쓰지 않는다: {str(e)[:80]}")

    def spent(self) -> tuple[float, float]:
        return self.db_day + self.local_unsynced, self.db_month + self.local_unsynced

    def record(self, feature: str, model: str, message, cost: float) -> None:
        u = getattr(message, "usage", None)
        inp = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) \
            + (getattr(u, "cache_creation_input_tokens", 0) or 0) if u is not None else 0
        out = (getattr(u, "output_tokens", 0) or 0) if u is not None else 0
        rest = self._rest()
        ok = False
        if rest is not None:
            base, headers = rest
            try:
                import httpx
                r = httpx.post(f"{base}/rest/v1/rpc/add_api_spend", headers=headers, timeout=10, json={
                    "p_day": datetime.now(timezone.utc).date().isoformat(), "p_feature": feature,
                    "p_model": model, "p_input": inp, "p_output": out, "p_cost": round(cost, 6)})
                r.raise_for_status()
                ok = True
            except Exception as e:  # noqa: BLE001
                print(f"  [예산] 지출 기록 실패 — 이 실행 안에서만 센다: {str(e)[:100]}")
        if ok:
            self.db_day += cost
            self.db_month += cost
        else:
            self.local_unsynced += cost
        if feature in default_reserves():
            self.feature_day[feature] = self.feature_day.get(feature, 0.0) + cost

    def feature_spent(self, feature: str) -> float:
        return self.feature_day.get(feature, 0.0)


LEDGER = Ledger()


def check(feature: str) -> None:
    """이 기능이 지금 호출해도 되는지. 안 되면 BudgetExceeded."""
    LEDGER.refresh()
    day_lim, month_lim = default_limits()
    tier = tier_of(feature)
    share = SHARE[tier]
    if not LEDGER.db_ok and LEDGER._rest() is not None and tier > 2:
        # 합계를 모르면 덜 중요한 호출은 하지 않는다 — 모르는 채로 쓰는 게 더 비싸다
        raise BudgetExceeded(f"{feature}: 지출 합계를 몰라 건너뜀")
    day, month = LEDGER.spent()
    reserves = default_reserves()
    if feature in reserves and LEDGER.feature_spent(feature) < reserves[feature]:
        # 자기 몫 안에서는 우선순위 문을 거치지 않는다. 이번 달 전체 한도만 지킨다
        if month >= month_lim:
            raise BudgetExceeded(f"{feature}: 이번 달 ${month:.2f} / 한도 ${month_lim:.2f}")
        return
    # 떼어 둔 몫으로 쓴 돈은 다른 기능의 하루 계산에서 뺀다 (하루 한도가 몫만큼 늘어난 셈)
    day -= sum(min(LEDGER.feature_spent(f), r) for f, r in reserves.items())
    if day >= day_lim * share:
        raise BudgetExceeded(f"{feature}(우선순위 {tier}): 오늘 ${day:.2f} / 한도 ${day_lim * share:.2f}")
    if month >= month_lim * share:
        raise BudgetExceeded(f"{feature}(우선순위 {tier}): 이번 달 ${month:.2f} / 한도 ${month_lim * share:.2f}")


def after(feature: str, message, model: str | None = None) -> float:
    model = model or getattr(message, "model", "") or ""
    c = cost_of(message, model)
    if c > 0:
        LEDGER.record(feature, model, message, c)
    return c


# ── 다시 쓰기 하루 개수 ──────────────────────────────────────────────────────

def rewrite_cap(today: date | None = None) -> int:
    today = today or datetime.now(timezone.utc).date()
    default = 3 if (today.year, today.month) <= (2026, 12) else 12
    return int(os.environ.get("MINNAT_REWRITES_PER_DAY") or default)


def take_rewrite_slot() -> bool:
    """이미 있는 사안을 다시 써도 되는지. 오늘 다시 쓴 수가 상한이면 False.
    DB 가 없으면(테스트·로컬) 막지 않는다."""
    rest = LEDGER._rest()
    if rest is None:
        return True
    base, headers = rest
    try:
        import httpx
        r = httpx.post(f"{base}/rest/v1/rpc/take_rewrite_slot", headers=headers, timeout=10,
                       json={"p_day": datetime.now(timezone.utc).date().isoformat(), "p_cap": rewrite_cap()})
        r.raise_for_status()
        return bool(r.json())
    except Exception as e:  # noqa: BLE001
        print(f"  [예산] 다시 쓰기 상한을 못 읽었다 — 다시 쓰지 않는다: {str(e)[:100]}")
        return False


# ── 계정 잔액 부족 ───────────────────────────────────────────────────────────
#
# 2026-12-25 09:17 KST 실행: Anthropic 계정 잔액이 0이 되자 같은 400("credit balance is too low")
# 이 262번 났다. 호출부마다 실패를 삼키고 다음 항목으로 가니 Actions 는 success 로 끝나고,
# 로그를 열어야만 알 수 있었다. 잔액은 실행 중에 돌아오지 않으므로, 처음 한 번 만나면
# 그 실행의 남은 AI 호출을 네트워크에 가기 전에 BudgetExceeded 로 막고 경고를 한 줄 남긴다.

_account_empty = False


def is_credit_empty(err: BaseException) -> bool:
    return "credit balance is too low" in str(err).lower()


def mark_account_empty(err: BaseException) -> None:
    global _account_empty
    if _account_empty:
        return
    _account_empty = True
    # GitHub Actions 실행 요약에 노란 경고로 뜬다 (로컬에선 그냥 한 줄)
    print("::warning title=Anthropic 잔액 부족::계정 잔액이 바닥나 이번 실행의 남은 AI 호출을 건너뛴다 — 충전 필요")


def guard_account() -> None:
    if _account_empty:
        raise BudgetExceeded("Anthropic 계정 잔액 부족 — 이번 실행의 남은 AI 호출을 건너뜀")


# ── SDK 에 문 달기 ───────────────────────────────────────────────────────────

_installed = False


def install() -> None:
    """anthropic SDK 의 messages.create / messages.stream 앞에 예산 확인을, 뒤에 기록을 단다."""
    global _installed
    if _installed:
        return
    try:
        from anthropic.resources.messages import Messages
        from anthropic.lib.streaming import MessageStream
    except Exception:  # noqa: BLE001 — SDK 가 없거나 구조가 다르면 아무것도 안 한다
        return
    orig_create = Messages.create
    orig_stream = Messages.stream
    orig_final = MessageStream.get_final_message

    def create(self, *args, **kwargs):
        guard_account()
        feature = feature_of_stack()
        check(feature)
        try:
            resp = orig_create(self, *args, **kwargs)
        except Exception as e:  # noqa: BLE001
            if is_credit_empty(e):
                mark_account_empty(e)
                raise BudgetExceeded(f"{feature}: Anthropic 계정 잔액 부족") from e
            raise
        if not kwargs.get("stream"):
            after(feature, resp, kwargs.get("model"))
        return resp

    def stream(self, *args, **kwargs):
        guard_account()
        check(feature_of_stack())
        return orig_stream(self, *args, **kwargs)

    def get_final_message(self, *args, **kwargs):
        try:
            msg = orig_final(self, *args, **kwargs)
        except Exception as e:  # noqa: BLE001
            if is_credit_empty(e):
                mark_account_empty(e)
                raise BudgetExceeded("Anthropic 계정 잔액 부족") from e
            raise
        if not getattr(self, "_minnat_recorded", False):
            self._minnat_recorded = True
            after(feature_of_stack(), msg)
        return msg

    Messages.create = create
    Messages.stream = stream
    MessageStream.get_final_message = get_final_message
    _installed = True
