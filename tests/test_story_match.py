"""같은 소식 합치기 — 분석 전에 같은 소식 기사를 묶는 규칙의 회귀 테스트.

표본은 2026-12-17~19 운영 원문 제목이다. 묶여야 하는 쌍과, 같은 사람이 나와도
다른 소식이라 묶이면 안 되는 쌍을 같이 둔다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import story_match as sm
from trust_gate import evaluate_trust, judge


def _same(a: str, b: str, body_a: str = "", body_b: str = "") -> bool:
    return sm.is_same(*sm.similarity(sm.bigrams(a), sm.bigrams(body_a), sm.bigrams(b), sm.bigrams(body_b)))


def test_같은_소식의_다른_매체_제목은_묶인다():
    base = "李대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가"
    for other in [
        "이 대통령, 강금실 국정원장·홍익표 통일부 장관 임명안 재가",
        "李, 강금실 국정원장-홍익표 통일장관 임명안 재가",
        "‘美 순방’ 이 대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가",
        "강금실 국정원장·홍익표 통일장관 임명안 재가",
    ]:
        assert _same(base, other), other


def test_꼬리표와_한자_약칭은_무시한다():
    assert sm.norm("李대통령 지지율 31%로 최저치[한국갤럽](종합)") == sm.norm("이 지지율 31%로 최저치")


def test_같은_일의_다른_소식은_묶지_않는다():
    # 임명 재가 자체와, 그에 대한 다른 사람의 반응은 다른 소식이다
    assert not _same("이 대통령, 임웅순 외교장관 임명안 재가", "한병도 \"李, 외교장관 임명안 재가 '결단 존중'\"")
    assert not _same("이 대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가",
                     "李 강금실·홍익표 임명 강행에 국힘 \"국민 비판 듣지도 않아\"")
    assert not _same("장동혁, 대법원장 탄핵 기각 청년 행진 참석", "정성호 \"탄핵 기각되면 김민석 정치적 책임질 수밖에\"")


def test_제목이_조금_달라도_티저가_같으면_묶인다():
    a = "외교장관 없는 한미정상회담 피했다... 이 대통령, 임웅순 임명안 재가"
    b = "李, 임웅순 외교장관 임명 재가⋯\"한미 정상회담 참석\""
    body = "이재명 대통령이 17일 임웅순 외교부 장관 임명안을 재가했다. 한미 정상회담에 외교장관이 참석할 수 있게 됐다"
    assert not _same(a, b)          # 제목만으로는 기준 아래
    assert _same(a, b, body, body)  # 티저가 같으면 같은 소식


def test_색인은_36시간_밖의_기사와_묶지_않는다():
    idx = sm.StoryIndex()
    idx.add("i1", "갤럽", "이 대통령 지지율 31%, 3주새 10%P 하락", "", "2026-12-18T11:00:00+09:00")
    assert idx.find("李대통령 지지율 31%, 3주새 10%P 하락", "", "2026-12-18T15:00:00+09:00").issue_id == "i1"
    assert idx.find("李대통령 지지율 31%, 3주새 10%P 하락", "", "2026-12-25T11:00:00+09:00") is None


def test_색인은_가장_비슷한_이슈를_고른다():
    idx = sm.StoryIndex()
    idx.add("a", "연합뉴스", "이 대통령, 임웅순 외교장관 임명안 재가", "", None)
    idx.add("b", "뉴시스", "이 대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가", "", None)
    assert idx.find("李대통령, 강금실 국정원장·홍익표 통일부 장관 임명안 재가", "", None).issue_id == "b"
    assert idx.find("국힘 대구·경북 지방의원, 360㎞ 도보 행진 시작", "", None) is None


def test_교차검증은_AI_요약이_달라도_원문_제목으로_다른_매체를_찾는다():
    issue = {
        "title": "李대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가",
        "summary": "이재명 대통령이 순방 중 국정원장과 통일부 장관 임명안을 재가했다.",  # AI 가 쓴 요약
        "body": "",
        "source_name": "연합뉴스",
        "camp": "blue",
        "source_tier": 3,
    }
    others = [
        {"source": "조선일보", "title": "李 대통령, 강금실 국정원장·홍익표 통일부장관 임명안 재가", "summary": "티저"},
        {"source": "경향신문", "title": "이 대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가", "summary": "티저"},
        {"source": "경향신문", "title": "이 대통령, 강금실 국정원장·홍익표 통일장관 임명안 재가(종합)", "summary": "티저"},
        {"source": "SBS", "title": "국힘 대구·경북 지방의원, 360㎞ 도보 행진 시작", "summary": "티저"},
    ]
    t = evaluate_trust(issue, others)
    names = [s["name"] for s in t["matched_sources"]]
    assert names == ["조선일보", "경향신문"]  # 같은 매체는 한 번만 센다
    assert "단독" not in t["note"]
    assert t["signals"].count("COSTLY_SIGNAL:경향신문") == 1


def test_다른_매체가_있으면_검증_대기여도_단독이라_적지_않는다():
    issue = {"title": "x", "summary": "", "source_name": "A매체", "camp": "red", "source_tier": 3}
    t = judge(issue, [{"name": "B매체", "lean": "unknown"}])
    assert not t["verified"]
    assert t["note"] == "검증 대기: 2개 매체"
    t0 = judge(issue, [])
    assert t0["note"] == "검증 대기: A매체 단독"
