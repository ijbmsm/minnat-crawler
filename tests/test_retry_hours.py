from datetime import datetime, timezone

import main


def at(y, m, d, h=0):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def test_평소에는_30시간():
    assert main.retry_hours(at(2026, 12, 15, 9)) == 30


def test_새_달_첫날은_지난달_끝_4일치까지():
    # 1월 1일 09시(UTC) → 12월 28일 00시부터 = 105시간
    assert main.retry_hours(at(2027, 1, 1, 9)) == 105


def test_사흘째까지만_늘린다():
    assert main.retry_hours(at(2027, 1, 3, 23)) == 4 * 24 + 2 * 24 + 23
    assert main.retry_hours(at(2027, 1, 4, 0)) == 30


def test_월초엔_한_번에_더_많이_다시_본다():
    assert main.retry_limit(at(2027, 1, 2, 9)) == 150
    assert main.retry_limit(at(2027, 1, 3, 23)) == 150
    assert main.retry_limit(at(2027, 1, 4, 0)) == 60
    assert main.retry_limit(at(2026, 12, 15, 9)) == 60
