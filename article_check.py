"""생성 기사·사안 원고 검사 — 원문에 대어 보고 점수표를 낸다. **읽기만 한다.**

    # DB 의 최근 기사 50건 (issues ↔ raw_articles 를 source_url 로 잇는다)
    python article_check.py --db --limit 50

    # DB 의 사안 원고 (storylines + 장 + 장에 묶인 기사)
    python article_check.py --db-stories --limit 20

    # 파일 (JSON Lines). 한 줄에 하나:
    #   {"kind": "article", "id": "...", "source": "원문 제목 + 본문", "output": {"headline": "...", "summary": "..."}}
    #   {"kind": "storyline", "id": "...", "status": "closed", "chapters": [...뼈대...], "draft": {...원고...}}
    python article_check.py --file samples.jsonl

    --strict 를 주면 문제가 하나라도 있는 항목이 있을 때 종료 코드 1 (CI 용).

검사 항목
  근거      문장마다 원문과 겹치는 내용어가 있는가 (없는 문장 = 원문에 없는 말일 가능성)
  대조      이름(직함 앞)·숫자·따옴표 인용이 원문에 그대로 있는가
  문체      상투어 목록, 문장 첫머리 접속어 비율, 같은 끝말 세 번 연달아
  구조      (사안 원고만) storyline_structure.check_structure — 기승전결 역할·근거·다리·결말

⚠️ 원문은 RSS·네이버 **요약(티저, 중앙 125자)** 이다(raw_store.py 머리 참조). 그래서 '근거' 는
   요약에 없는 문장을 잡을 뿐, 기사 본문에는 있었을 수도 있다. 걸린 문장은 사람이 원문 링크로 확인한다.
   '대조' 에서 걸린 숫자·이름은 훨씬 강한 신호다 — 요약에도 없는 숫자를 썼다는 뜻이다.
"""
import argparse
import json
import sys

from storyline_structure import check_structure, lead_paragraphs
from text_checks import entity_mismatches, grounded, sentences, style_problems


def check_article(source: str, output: dict) -> dict:
    headline = output.get("headline") or output.get("title") or ""
    summary = output.get("summary") or ""
    text = f"{headline}\n{summary}"
    ungrounded = [s for s in [headline, *sentences(summary)] if s and not grounded(s, source)]
    return {
        "ungrounded": ungrounded,
        "mismatch": entity_mismatches(text, source),
        "style": style_problems(summary),
        "structure": [],
        "sentences": 1 + len(sentences(summary)),
    }


def check_storyline(chapters: list[dict], status: str, draft: dict) -> dict:
    source = " ".join(
        f"{e.get('title') or ''} {e.get('summary') or ''}" for ch in chapters for e in ch.get("events", [])
    )
    texts = [draft.get("blurb") or "", *lead_paragraphs(draft.get("lead"))]
    texts += [c.get("body") or "" for c in draft.get("chapters") or []]
    sents = [s for t in texts for s in sentences(t)]
    # DB 에서 읽은 원고는 lead 가 문단 배열이다 — 세 문단이면 발단·전개·지금으로 읽는다
    lead = draft.get("lead")
    if isinstance(lead, list) and len(lead) == 3:
        draft = {**draft, "lead": dict(zip(("origin", "development", "now"), lead))}
    return {
        "ungrounded": [s for s in sents if not grounded(s, source)],
        "mismatch": entity_mismatches(" ".join(texts), source),
        "style": sorted({p for t in texts for p in style_problems(t)}),
        "structure": check_structure(draft, chapters, status),
        "sentences": len(sents),
    }


def summarize(results: list[dict]) -> dict:
    n = len(results)
    sents = sum(r["sentences"] for r in results) or 1
    return {
        "items": n,
        "ungrounded_sentence_rate": round(sum(len(r["ungrounded"]) for r in results) / sents, 3),
        "items_with_mismatch": sum(1 for r in results if r["mismatch"]),
        "items_with_style_issue": sum(1 for r in results if r["style"]),
        "items_with_structure_issue": sum(1 for r in results if r["structure"]),
        "clean_items": sum(1 for r in results if not (r["ungrounded"] or r["mismatch"] or r["style"] or r["structure"])),
    }


# ── 입력 ─────────────────────────────────────────────────────────────

def from_file(path: str) -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("kind") == "storyline":
                res = check_storyline(row["chapters"], row.get("status", "ongoing"), row["draft"])
            else:
                res = check_article(row.get("source", ""), row.get("output", {}))
            out.append({"id": row.get("id"), **res})
    return out


def from_db_articles(limit: int) -> list[dict]:
    from db import get_client  # 파일 모드는 DB 설정 없이 돌아야 한다

    client = get_client()
    issues = (
        client.table("issues").select("id, title, summary, source_url")
        .order("published_at", desc=True).limit(limit).execute().data or []
    )
    urls = [i["source_url"] for i in issues if i.get("source_url")]
    raws = {}
    for k in range(0, len(urls), 50):
        rows = client.table("raw_articles").select("source_url, title, content").in_("source_url", urls[k:k + 50]).execute().data or []
        for r in rows:
            raws[r["source_url"]] = f"{r.get('title') or ''}\n{r.get('content') or ''}"
    out = []
    for i in issues:
        src = raws.get(i.get("source_url") or "")
        if not src:
            continue  # 원문이 없으면 대어 볼 수 없다 — 건수에서 뺀다
        out.append({"id": i["id"], **check_article(src, {"headline": i["title"], "summary": i.get("summary")})})
    return out


def from_db_stories(limit: int) -> list[dict]:
    from db import get_client

    client = get_client()
    stories = (
        client.table("storylines").select("id, slug, status, blurb, lead, outcome")
        .order("authored_at", desc=True).limit(limit).execute().data or []
    )
    out = []
    for st in stories:
        chs = (
            client.table("storyline_chapters").select("id, position, title, body, link")
            .eq("storyline_id", st["id"]).order("position").execute().data or []
        )
        arts = (
            client.table("storyline_articles").select("chapter_id, issue:issues(title, summary, actor_name)")
            .eq("storyline_id", st["id"]).execute().data or []
        )
        by_ch: dict[str, list] = {}
        for a in arts:
            if a.get("issue"):
                by_ch.setdefault(a["chapter_id"], []).append(a["issue"])
        status = "closed" if st.get("status") == "closed" else "ongoing"
        # 저장된 원고에는 장 역할(stage) 칸이 없다 — 화면과 같은 규칙으로 채워 역할 일치는 검사에서 빼고,
        # 역할대로 **쓰였는지**(근거·다리·결말·문체)만 본다
        from storyline_structure import chapter_stage
        n = len(chs)
        draft = {
            "blurb": st.get("blurb"), "lead": st.get("lead") or [], "outcome": st.get("outcome"),
            "chapters": [
                {**c, "stage": chapter_stage(i, n, status)} for i, c in enumerate(chs)
            ],
        }
        skeleton = [{"position": c["position"], "events": by_ch.get(c["id"], [])} for c in chs]
        out.append({"id": st["slug"], **check_storyline(skeleton, status, draft)})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--file")
    g.add_argument("--db", action="store_true")
    g.add_argument("--db-stories", action="store_true")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--show", type=int, default=10, help="문제 항목을 몇 개까지 자세히 보일지")
    a = ap.parse_args(argv)

    if a.file:
        results = from_file(a.file)
    elif a.db:
        results = from_db_articles(a.limit)
    else:
        results = from_db_stories(a.limit)

    s = summarize(results)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    shown = 0
    for r in results:
        if shown >= a.show:
            break
        probs = r["mismatch"] + r["style"] + r["structure"] + [f"근거 없음: {x}" for x in r["ungrounded"]]
        if probs:
            shown += 1
            print(f"\n[{r['id']}]")
            for p in probs[:8]:
                print(f"  - {p}")
    if a.strict and s["clean_items"] < s["items"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
