"""사안 원고의 기승전결을 **검사**한다 — 프롬프트로 부탁만 하던 것을 실패하는 규칙으로.

2026-12-13 사용자 지적: "기승전결 순서 확인한다 했는데 제대로 하는 게 없다."
원인은 세 가지였다.
  1) 화면의 발단·전개·결말 표지는 장 **순서**로만 붙었다(lib/story-arc.ts arcStage).
     글이 그 역할을 하는지와 상관없이 첫 장이면 "발단" 이었다.
  2) 프롬프트에 기승전결을 적어 뒀지만 출력 형식에 자리가 없었고, 아무도 검사하지 않았다.
  3) 원고는 사안 구성이 바뀔 때만 다시 쓰여(--rewrite 선택), 프롬프트를 고쳐도 기존 원고는 그대로였다.

여기서는 역할을 장마다 미리 정해 프롬프트에 넣고(chapter_stage), 출력 형식이 역할을 갖게 하고,
원고가 역할대로 쓰였는지 검사한다(check_structure). 검사에 걸리면 storyline_author 가 문제를
알려 주고 한 번 다시 쓰게 하며, 그래도 걸리면 원고를 버린다 — 틀린 흐름보다 없는 게 낫다.

장 역할 규칙은 lib/story-arc.ts 의 arcStage 와 같아야 한다. 한쪽만 고치면 화면과 원고가
다른 말을 한다 — 같은 표를 양쪽 테스트에 둔다(tests/test_storyline_structure.py,
src/lib/__tests__/story-arc.test.ts).
"""
from text_checks import grounded, overlap, style_problems

STAGES = ("발단", "전개", "전환", "지금", "결말")

# 장 역할마다 글이 해야 하는 일 — 프롬프트에 그대로 넣는다
STAGE_GUIDE = {
    "발단": "무엇이 처음 드러났나. 누가, 무엇을 처음 문제 삼았는지만. 뒷일을 미리 말하지 않는다.",
    "전개": "앞 장에서 무엇이 달라졌나(단계·주체가 바뀐 것). 새로 등장한 기관·절차를 쓴다.",
    "전환": "흐름이 바뀐 장. 무엇이 갈림길이었는지, 그 전과 무엇이 달라졌는지 쓴다.",
    "지금": "마지막 기록 기준의 상태. 아직 정해지지 않은 것을 적되 전망하지 않는다.",
    "결말": "어떻게 끝났나. 판결·결정·사과처럼 기록에 있는 결말만 쓴다.",
}


def chapter_stage(index: int, total: int, status: str) -> str:
    """index 는 0 부터. lib/story-arc.ts arcStage 와 같은 규칙."""
    last = total - 1
    if index == last:
        return "결말" if status == "closed" else "지금"
    if index == 0:
        return "발단"
    if total >= 4 and index == last - 1:
        return "전환"
    return "전개"


def _events_text(ch: dict) -> str:
    return " ".join(
        f"{e.get('summary') or ''} {e.get('title') or ''} {e.get('actor_name') or ''}" for e in ch.get("events", [])
    )


def _first_sentence(text: str) -> str:
    for sep in (". ", "다. ", "\n"):
        if sep in (text or ""):
            return text.split(sep, 1)[0]
    return text or ""


def check_structure(draft: dict, chapters: list[dict], status: str) -> list[str]:
    """원고가 기승전결대로 쓰였는지. 문제를 사람이 읽는 말로 돌려준다 — 빈 목록이면 통과.

    draft 는 storyline_author 의 출력(lead 가 {origin, development, now} 인 형태).
    chapters 는 storyline_shape 가 만든 뼈대(장마다 events).
    """
    probs: list[str] = []
    n = len(chapters)
    got = draft.get("chapters") or []

    # 1) 장 수·순서·역할
    if len(got) != n:
        probs.append(f"장이 {n}개여야 하는데 {len(got)}개다")
        return probs
    for i, ch in enumerate(got):
        want = chapter_stage(i, n, status)
        if ch.get("position") != i + 1:
            probs.append(f"{i + 1}장의 position 이 {ch.get('position')} 이다")
        if ch.get("stage") != want:
            probs.append(f"{i + 1}장 역할은 '{want}' 인데 '{ch.get('stage')}' 로 썼다")

    first_src, last_src = _events_text(chapters[0]), _events_text(chapters[-1])
    middle_src = " ".join(_events_text(c) for c in chapters[1:-1]) or " ".join(_events_text(c) for c in chapters)

    # 2) 요지 세 문단이 각자 제자리 이야기를 하는가
    lead = draft.get("lead") or {}
    if not isinstance(lead, dict):
        probs.append("lead 가 발단·전개·지금 세 칸으로 나뉘지 않았다")
    else:
        origin, dev, now = ((lead.get(k) or "").strip() for k in ("origin", "development", "now"))
        if not origin or not dev or not now:
            probs.append("요지에 발단·전개·지금 중 빈 칸이 있다")
        else:
            if not grounded(origin, first_src):
                probs.append("요지 발단 문단이 첫 장 기록과 겹치는 말이 없다")
            # 발단 문단이 첫 장보다 마지막 장 이야기를 더 하면 순서가 뒤집힌 것이다
            if n >= 3 and len(overlap(origin, last_src)) > len(overlap(origin, first_src)) + 1:
                probs.append("요지 발단 문단이 처음이 아니라 마지막 일을 말한다")
            if not grounded(dev, middle_src):
                probs.append("요지 전개 문단이 가운데 장 기록과 겹치는 말이 없다")
            if not grounded(now, last_src):
                probs.append("요지 마지막 문단이 마지막 장 기록과 겹치는 말이 없다")
            if origin == now:
                probs.append("요지 발단과 마지막 문단이 같다")

    # 3) 장마다 본문 첫 문장은 그 장에서 새로 일어난 일 — 그 장 기록에 근거해야 한다
    for i, (ch, src) in enumerate(zip(got, chapters)):
        body = ch.get("body") or ""
        if not body.strip():
            probs.append(f"{i + 1}장 본문이 비었다")
            continue
        if not grounded(_first_sentence(body), _events_text(src)):
            probs.append(f"{i + 1}장 본문 첫 문장이 그 장 기록과 겹치는 말이 없다")
        link = (ch.get("link") or "").strip()
        if i == n - 1 and link:
            probs.append("마지막 장 link 는 비어야 한다")
        if i < n - 1 and not link:
            probs.append(f"{i + 1}장에서 다음 장으로 잇는 문장이 없다")
        if len(link) > 80:
            probs.append(f"{i + 1}장 link 가 길다 — 결과를 미리 말하지 말고 다리만 놓는다")

    # 4) 결말 칸
    outcome = draft.get("outcome")
    if status == "closed" and not (isinstance(outcome, dict) and (outcome.get("label") or "").strip()):
        probs.append("끝난 사안인데 결말이 없다")
    if status != "closed" and outcome:
        probs.append("진행 중인 사안에 결말을 썼다")

    # 5) 사람이 쓴 글처럼 — 상투어·접속어 반복·같은 끝말 반복
    texts = [draft.get("blurb") or ""]
    if isinstance(lead, dict):
        texts += [lead.get(k) or "" for k in ("origin", "development", "now")]
    texts += [c.get("body") or "" for c in got]
    for p in sorted({p for t in texts for p in style_problems(t)}):
        probs.append(p)
    return probs


def lead_paragraphs(lead) -> list[str]:
    """저장 형식(문단 배열)으로 바꾼다. 화면·DB 는 예전처럼 배열을 받는다."""
    if isinstance(lead, dict):
        return [p.strip() for p in (lead.get("origin"), lead.get("development"), lead.get("now")) if p and p.strip()]
    if isinstance(lead, list):
        return [p for p in lead if isinstance(p, str) and p.strip()]
    return []
