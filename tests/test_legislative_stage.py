"""입법 단계 판정 — 제목만 본다 (2026-12-22, 발의·상정 기사가 '본회의 가결'·'법률 시행'으로 올라간 일)."""
import pytest

from config import detect_legislative_stage


@pytest.mark.parametrize("title,stage", [
    # 30일치 실제 제목
    ("법사위, 헌재법 개정안 상정…국힘 불참", "bill_proposed"),
    ("민주유공자법 본회의 통과, 178명 전원 찬성", "bill_plenary"),
    ("이정헌 대표발의 우정사업 특례법 개정안 본회의 통과", "bill_plenary"),
    ("철도 유휴부지 활용 특별법 국회 본회의 통과", "bill_plenary"),
    ("반도체 지원법, 국회 본회의 통과", "bill_plenary"),
    ("영화상영법 개정안 국회 통과", "bill_plenary"),
    ("조작기소 특검법 공포, 즉시 시행", "bill_enforced"),
    ("국립의학전문대학원법 국회 통과·공포", "bill_promulgated"),
    ("조국, 사면법 개정안 본회의 의결 촉구", "bill_proposed"),  # 촉구는 아직 안 된 일
    ("가상자산 과세 시행 2029년 유예 법안 발의", "bill_proposed"),
    ("국군사관학교법 대표발의, 2028년 시행 목표", "bill_proposed"),
    ("조작기소특검법 국회 본회의 상정", None),
    ("무효심결 예고제 특허법 개정안 연내 처리 추진", "bill_proposed"),
    ("약국 명칭 제한 약사법 개정안 23일 시행", "bill_enforced"),
    ("윤상현, 청년 소득공제 신설 개정안 발의", "bill_proposed"),
    ("김은혜, 대통령 재직 중 재판 속행 법안 발의", "bill_proposed"),
    ("환자안전사고 의무보고 확대법 발의", "bill_proposed"),
    ("무효심결 예고제 특허법 개정안 연내 처리 추진", "bill_proposed"),
    ("원폭 피해자 2세 지원 특별법 개정안 소위 통과", "bill_committee"),
    ("사법경찰직무법 개정안 법안소위 통과", "bill_committee"),
    ("간호법 개정안 법안소위 원안 의결", "bill_committee"),
    ("청해부대 파병 연장 동의안 국방위 통과", "bill_committee"),
    ("전남광주통합특별시법 개정안 행안위 통과", "bill_committee"),
    ("건설기술진흥법 개정안 국토소위 통과", "bill_committee"),
])
def test_real_titles(title, stage):
    assert detect_legislative_stage(title) == stage


@pytest.mark.parametrize("title", [
    "한병도, 22·29일 본회의서 주택공급 3법 처리 밝혀",  # 처리 예고 — 단계 말 없음
    "이 대통령, 불법 부동산 투기 전담기구 설치",
    "李 대통령, 부동산 불법 투기 전수조사 지시",
    "한준호 임명 거론, 중수청 독립성 우려",
    "행정수도특별법 전략설명회 개최",
    "李 대통령, 국무회의서 민생대책 주문",
    "생명안전기본법 12월 시행 앞두고 점검 지시",
    "이 대통령 \"제도공백이 피해자 공포 방치 못해\"",  # '공포'가 두려움이다 — 법 표시가 없다
    "정부, 부동산 대책 시행령 개정 착수",  # 시행령은 법률 시행이 아니다
    "장동혁, 대법원장 탄핵안 본회의 통과에 반발",  # 탄핵안은 법안이 아니다
    "",
])
def test_not_a_bill_stage(title):
    assert detect_legislative_stage(title) is None


def test_body_text_is_not_read():
    # 예전에는 본문의 '탄핵소추안 본회의 통과'를 보고 본회의 가결로 올렸다
    assert detect_legislative_stage("법사위, 헌재법 개정안 상정") == "bill_proposed"


from backfill_bill_stage import reclassify  # noqa: E402


def test_backfill_fixes_only_overwritten_rows():
    # 모델은 bill_proposed 라고 했는데 본문 덮어쓰기로 본회의 가결이 된 행
    assert reclassify("bill_plenary", "법사위, 헌재법 개정안 상정…국힘 불참", "… bill_proposed(점수 없음)") == "bill_proposed"
    # 정책 발언이 '법률 시행'이 된 행
    assert reclassify("bill_enforced", "李, 반도체 52시간 특례 시행령 검토 지시", "… policy_record 에 해당") == "policy_record"
    # 모델이 직접 고른 단계는 건드리지 않는다
    assert reclassify("bill_enforced", "조작기소 특검법 공포, 즉시 시행", "… bill_enforced(시행)에 해당") is None
    assert reclassify("bill_plenary", "대구경북 통합특별법 법사위 계류 중", "bill_plenary(본회의 의결)나 …") is None
    # 제목 판정이 지금 값과 같으면 그대로
    assert reclassify("bill_plenary", "간호사 배치 공개 의무화 법안 본회의 통과", "") is None
    # 입법 단계가 아닌 카테고리는 대상이 아니다
    assert reclassify("policy_record", "아무 제목", "") is None
