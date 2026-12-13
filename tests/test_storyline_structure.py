"""기승전결을 '부탁'이 아니라 '검사'로 — 틀린 흐름이면 실패해야 한다.

2026-12-13 사용자 지적: "기승전결 순서 확인한다 했는데 제대로 하는 게 없다."
화면 표지는 장 순서로만 붙었고, 원고는 아무 검사도 받지 않았다. 여기 테스트는
**나쁜 원고가 실제로 걸리는지**를 먼저 본다.
"""
import copy
import json
from types import SimpleNamespace

import pytest

import storyline_author
from storyline_structure import chapter_stage, check_structure, lead_paragraphs

# lib/story-arc.ts arcStage 와 같은 표 — 양쪽 테스트에 그대로 있다. 한쪽만 고치면 깨진다.
STAGE_TABLE = [
    (0, 1, "open", "지금"), (0, 1, "closed", "결말"),
    (0, 2, "open", "발단"), (1, 2, "open", "지금"), (1, 2, "closed", "결말"),
    (0, 3, "open", "발단"), (1, 3, "open", "전개"), (2, 3, "closed", "결말"),
    (0, 4, "open", "발단"), (1, 4, "open", "전개"), (2, 4, "open", "전환"), (3, 4, "open", "지금"),
    (0, 5, "closed", "발단"), (1, 5, "closed", "전개"), (2, 5, "closed", "전개"),
    (3, 5, "closed", "전환"), (4, 5, "closed", "결말"),
]


@pytest.mark.parametrize("index,total,status,want", STAGE_TABLE)
def test_장_역할은_화면과_같은_규칙(index, total, status, want):
    assert chapter_stage(index, total, status) == want


CHAPTERS = [
    {"position": 1, "when": "2025년 봄", "grade": "B", "events": [
        {"summary": "시민단체가 대장동 개발 특혜 의혹을 제기하고 검찰에 고발장을 냈다", "actor_name": "김갑동"}]},
    {"position": 2, "when": "2025년 가을", "grade": "A", "events": [
        {"summary": "검찰이 전담수사팀을 꾸려 성남시청을 압수수색했다", "actor_name": "김갑동"}]},
    {"position": 3, "when": "2026년", "grade": "A", "events": [
        {"summary": "검찰이 배임 혐의로 김갑동을 기소했고 1심 재판이 시작됐다", "actor_name": "김갑동"}]},
]

GOOD = {
    "title": "대장동 개발 특혜 의혹", "slug": "daejangdong", "blurb": "고발에서 시작한 의혹이 재판으로 넘어갔다.",
    "lead": {
        "origin": "시민단체가 대장동 개발 특혜 의혹으로 고발장을 냈다.",
        "development": "검찰은 전담수사팀을 꾸리고 성남시청을 압수수색했다.",
        "now": "검찰이 배임 혐의로 기소해 1심 재판이 진행 중이다.",
    },
    "figures": [], "people": [],
    "chapters": [
        {"position": 1, "stage": "발단", "title": "시민단체가 고발장을 냈다",
         "body": "시민단체가 대장동 개발 특혜 의혹을 제기했다. 고발장은 검찰로 갔다.",
         "link": "반년 뒤, 검찰이 움직였다.", "causal": False},
        {"position": 2, "stage": "전개", "title": "검찰이 전담수사팀을 꾸렸다",
         "body": "검찰이 성남시청을 압수수색했다. 고발 단계에서 수사 단계로 넘어갔다.",
         "link": "이듬해, 사건은 법원으로 향했다.", "causal": False},
        {"position": 3, "stage": "지금", "title": "배임 혐의 재판이 시작됐다",
         "body": "검찰이 배임 혐의로 기소했다. 1심 재판이 열리고 있다.", "link": "", "causal": False},
    ],
    "outcome": None,
}


def bad(**edit):
    d = copy.deepcopy(GOOD)
    for path, value in edit.items():
        cur = d
        keys = path.split("__")
        for k in keys[:-1]:
            cur = cur[int(k)] if k.isdigit() else cur[k]
        last = keys[-1]
        cur[int(last) if last.isdigit() else last] = value
    return d


def test_역할대로_쓴_원고는_통과한다():
    assert check_structure(GOOD, CHAPTERS, "open") == []


def test_장_역할을_틀리면_걸린다():
    p = check_structure(bad(chapters__2__stage="결말"), CHAPTERS, "open")
    assert any("3장 역할" in x for x in p)


def test_발단_문단이_마지막_일을_말하면_걸린다():
    # 실제로 흔했던 실패: 요지 첫 문단이 '지금' 이야기로 시작한다
    p = check_structure(bad(lead__origin="검찰이 배임 혐의로 기소해 1심 재판이 시작됐다."), CHAPTERS, "open")
    assert any("발단" in x for x in p)


def test_요지가_세_칸이_아니면_걸린다():
    p = check_structure(bad(lead=["한 문단짜리 요지다."]), CHAPTERS, "open")
    assert any("세 칸" in x for x in p)


def test_장_본문이_그_장_기록과_무관하면_걸린다():
    p = check_structure(bad(chapters__1__body="국회가 예산안을 처리했다. 여야가 합의했다."), CHAPTERS, "open")
    assert any("2장 본문 첫 문장" in x for x in p)


def test_마지막_장에_다리를_놓으면_걸린다():
    p = check_structure(bad(chapters__2__link="그 뒤 판결이 나왔다."), CHAPTERS, "open")
    assert any("마지막 장 link" in x for x in p)


def test_중간_장에_다리가_없으면_걸린다():
    p = check_structure(bad(chapters__0__link=""), CHAPTERS, "open")
    assert any("1장에서 다음 장으로" in x for x in p)


def test_장_수가_다르면_걸린다():
    d = bad()
    d["chapters"] = d["chapters"][:2]
    assert any("장이 3개" in x for x in check_structure(d, CHAPTERS, "open"))


def test_끝난_사안에_결말이_없으면_걸린다():
    d = bad(chapters__2__stage="결말")
    assert any("결말이 없다" in x for x in check_structure(d, CHAPTERS, "closed"))


def test_상투어는_걸린다():
    p = check_structure(bad(blurb="의혹은 재판으로 넘어가 귀추가 주목된다."), CHAPTERS, "open")
    assert any("상투어" in x for x in p)


def test_저장은_예전처럼_문단_배열():
    assert lead_paragraphs(GOOD["lead"]) == [
        GOOD["lead"]["origin"], GOOD["lead"]["development"], GOOD["lead"]["now"]]
    assert lead_paragraphs(["a", " ", "b"]) == ["a", "b"]


# ── author 가 검사 결과로 다시 쓰고, 그래도 틀리면 버리는가 ──

def _resp(payload: dict):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(payload, ensure_ascii=False))],
        stop_reason="end_turn", stop_details=None,
    )


def test_검사에_걸리면_문제를_알려주고_한_번_다시_쓴다(monkeypatch):
    calls = []

    def fake(model, chapters, status, max_tokens, feedback=None):
        calls.append(feedback)
        return _resp(bad(chapters__2__stage="결말") if len(calls) == 1 else GOOD)

    monkeypatch.setattr(storyline_author, "_request", fake)
    out = storyline_author.author(CHAPTERS, "open")
    assert out is not None
    assert calls[0] is None and any("3장 역할" in f for f in calls[1])
    assert isinstance(out["lead"], list) and len(out["lead"]) == 3


def test_다시_써도_틀리면_버린다(monkeypatch):
    monkeypatch.setattr(storyline_author, "_request",
                        lambda *a, **k: _resp(bad(lead__origin="검찰이 배임 혐의로 기소해 1심 재판이 시작됐다.")))
    assert storyline_author.author(CHAPTERS, "open") is None


def test_프롬프트에_장마다_역할이_들어간다():
    prompt = storyline_author.build_prompt(CHAPTERS, "open")
    assert "[1장]" in prompt and "역할 발단" in prompt
    assert "역할 지금" in prompt
    assert "고쳐" not in prompt
    assert "3장 역할" in storyline_author.build_prompt(CHAPTERS, "open", ["3장 역할은 '지금' 인데"])
