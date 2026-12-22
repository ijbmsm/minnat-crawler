"""입법 단계 다시 매기기 (2026-12-22).

예전 analyzer 는 제목+본문 전체에서 입법 단계 말을 찾아 모델의 policy_record·bill_proposed 를 덮어썼다.
본문에 섞인 다른 법안·탄핵안의 "본회의 통과", 시행령의 "시행" 때문에 발의·상정·정책 발언 기사가
'본회의 가결'·'법률 시행'으로 올라갔다. 이제 analyzer 는 제목만 본다 (config.detect_legislative_stage).

이 스크립트는 그 덮어쓰기로 생긴 행만 고친다:
  - 모델 근거(category_rationale)에 지금 카테고리 이름이 없고 (= 모델이 고른 게 아니라 덮어쓴 값)
  - 제목 판정이 지금 카테고리와 다르면
  → 제목 판정 값으로, 제목에 단계가 없으면 모델 근거에 bill_proposed 가 있으면 bill_proposed, 아니면 policy_record.

기본은 미리보기. --apply 를 줘야 쓴다.
"""
from __future__ import annotations

import argparse

from config import detect_legislative_stage

STAGES = ("bill_committee", "bill_plenary", "bill_promulgated", "bill_enforced")


def reclassify(category: str, title: str, rationale: str) -> str | None:
    """고칠 카테고리, 고칠 게 없으면 None"""
    if category not in STAGES:
        return None
    rationale = rationale or ""
    if category in rationale:
        return None  # 모델이 직접 고른 단계 — 덮어쓰기 흔적이 아니다
    by_title = detect_legislative_stage(title)
    if by_title == category:
        return None
    if by_title:
        return by_title
    return "bill_proposed" if "bill_proposed" in rationale else "policy_record"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    from db import get_client  # 테스트에서 DB 를 안 부르게 여기서 import

    db = get_client()
    rows = (
        db.table("issues")
        .select("id, category, title, ai_analysis")
        .in_("category", list(STAGES))
        .execute()
        .data
        or []
    )
    changes = []
    for r in rows:
        rationale = (r.get("ai_analysis") or {}).get("category_rationale") or ""
        new = reclassify(r["category"], r.get("title") or "", rationale)
        if new:
            changes.append((r["id"], r["category"], new, r.get("title")))
    for cid, old, new, title in changes:
        print(f"{cid[:8]}  {old:>16} → {new:<16} {title}")
    print(f"고칠 행 {len(changes)} / {len(rows)}")
    if args.apply:
        for cid, _old, new, _t in changes:
            db.table("issues").update({"category": new}).eq("id", cid).execute()
        print("적용함")


if __name__ == "__main__":
    main()
