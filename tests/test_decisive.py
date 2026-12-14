"""확정 소식 판별 (2026-12-14 한준호 재가 사례)."""
from decisive import APPOINTMENT_RE, is_decisive


def test_real_headlines_decisive():
    for t in [
        "[속보] 이 대통령, 한준호 행안장관·강유정 문체장관 임명안 재가",
        "李대통령, G20 방미 중 '한준호·강유정' 임명안 재가",
        "국회 행안위, 한준호 인사청문보고서 여당 주도로 채택",
        "한준호 행안부 장관 후보자 청문보고서 통과…임명 결정 이재명 대통령",
        "이혜훈 기획예산처 장관 후보자 지명 철회",
        "강선우 여가부 장관 후보자 자진 사퇴",
        "특검법 국회 본회의 통과",
        "전 의원 징역 2년 선고",
    ]:
        assert is_decisive(t), t


def test_not_yet_is_not_decisive():
    for t in [
        "李대통령 손에 넘어온 한준호 운명…'임명 관측' 무게 속 고심",
        "靑 “한준호 임명 여부는 대통령이 판단할 부분”",
        "[전격시사] ‘논란의 한준호’, 대통령 임명 강행? (김형주)",
        "“임명 땐 李지지율 ‘2’자 추락”… 범여권, 한준호 사퇴 목소리 커져",
        "국힘, 한준호 사퇴 촉구",
        "이 대통령 지지율 33.2%, 취임 후 최저",
    ]:
        assert not is_decisive(t), t


def test_appointment_pattern():
    assert APPOINTMENT_RE.search("이 대통령, 한준호 임명안 재가")
    assert APPOINTMENT_RE.search("이진숙 교육장관 후보자 지명 철회")
    assert not APPOINTMENT_RE.search("특검법 본회의 통과")
