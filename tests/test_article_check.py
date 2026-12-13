"""기사 검사 — 원문에 없는 숫자·이름·인용, 근거 없는 문장, 상투어를 실제로 잡는가."""
import json

import article_check
from text_checks import entity_mismatches, grounded, repeated_endings, style_problems

SOURCE = "정청래 대표는 조희대 대법원장 탄핵소추안을 이번 주 발의하겠다고 밝혔다. 의원 170명이 서명했다."


def test_원문에_있는_숫자와_이름은_통과():
    assert entity_mismatches("정청래 대표, 의원 170명 서명 받아 탄핵소추안 발의", SOURCE) == []


def test_원문에_없는_숫자는_걸린다():
    assert "숫자 180" in entity_mismatches("의원 180명이 서명했다", SOURCE)


def test_원문에_없는_사람은_걸린다():
    assert "이름 한병도" in entity_mismatches("한병도 원내대표가 탄핵소추안을 냈다", SOURCE)


def test_원문에_없는_인용은_걸린다():
    assert any(x.startswith("인용") for x in entity_mismatches('정청래 대표는 "사법 쿠데타"라고 말했다', SOURCE))


def test_근거_없는_문장():
    assert grounded("조희대 대법원장 탄핵소추안이 발의된다", SOURCE)
    assert not grounded("국회는 내년도 예산안을 처리했다", SOURCE)


def test_상투어와_접속어_반복():
    text = "탄핵소추안이 발의됐다. 한편 야당은 반발했다. 한편 여당은 맞섰다. 귀추가 주목된다."
    probs = style_problems(text)
    assert any("귀추" in p for p in probs)
    assert any("접속어" in p for p in probs)


def test_같은_끝말_세_번():
    assert repeated_endings("검찰이 기소했다. 법원이 판단했다. 국회가 의결했다.") == ["했다"]
    assert repeated_endings("검찰이 기소했다. 재판이 열린다. 국회가 의결했다.") == []


def test_파일_모드_점수표(tmp_path, capsys):
    good = {"kind": "article", "id": "g", "source": SOURCE,
            "output": {"headline": "정청래, 조희대 탄핵소추안 발의 예고",
                       "summary": "정청래 대표가 조희대 대법원장 탄핵소추안을 이번 주 발의하겠다고 했다. 의원 170명이 서명했다."}}
    badrow = {"kind": "article", "id": "b", "source": SOURCE,
              "output": {"headline": "정청래, 조희대 탄핵 발의",
                         "summary": "의원 200명이 서명했다. 국회는 예산안을 처리했다. 귀추가 주목된다."}}
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (good, badrow)), encoding="utf-8")
    assert article_check.main(["--file", str(f), "--strict"]) == 1
    out = capsys.readouterr().out
    summary = json.loads(out[: out.index("}") + 1])
    assert summary["items"] == 2 and summary["clean_items"] == 1
    assert "[b]" in out and "[g]" not in out


def test_사안_원고도_구조까지_본다(tmp_path):
    from tests.test_storyline_structure import CHAPTERS, GOOD, bad
    rows = [
        {"kind": "storyline", "id": "ok", "status": "open", "chapters": CHAPTERS, "draft": GOOD},
        {"kind": "storyline", "id": "flip", "status": "open", "chapters": CHAPTERS,
         "draft": bad(lead__origin="검찰이 배임 혐의로 기소해 1심 재판이 시작됐다.")},
    ]
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    res = {r["id"]: r for r in article_check.from_file(str(f))}
    assert res["ok"]["structure"] == []
    assert res["flip"]["structure"]
