"""사안을 만들고 갱신한다 — 사람 손 없이.

  storyline_discover  어떤 사건이 한 사안인가   (규칙)
  storyline_shape     장을 어디서 자르나, 등급  (규칙)
  storyline_author    제목·본문·요지            (LLM)
  storyline_builder   ← 위를 엮어 DB 에 쓴다

사안은 매번 통째로 다시 만든다. 사건이 늘면 장 경계가 바뀌므로 증분 갱신이 오히려
어긋나기 쉽다. 사안 수가 수십 개 규모라 다시 쓰는 편이 싸고 정확하다.
원고를 다시 쓰는 건 사건 구성이 바뀌었을 때뿐이다(LLM 비용).

사용:
    python storyline_builder.py            # 드라이런
    python storyline_builder.py --apply
    python storyline_builder.py --apply --rewrite   # 구성이 같아도 원고를 전부 다시 쓴다
                                                    # (모델·프롬프트를 바꾼 뒤 한 번)
"""
import hashlib
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

from db import fetch_all, get_client, get_politicians, load_politician_positions
from decisive import is_decisive
from storyline_author import author
from storyline_discover import group_events, group_keywords
from storyline_flow import has_flow_column, write_flow
from slug_drift import slug_drifted
from storyline_shape import (
    chapter_grade, event_grade, split_chapters, story_status, when_label,
)

# 사안 slug 후보를 만들 때 쓰는 로마자 표기 (한글 slug 는 URL 에서 깨진다)
SLUG_FALLBACK = "story"

# ── 구성이 그대로여도 원고를 다시 쓰는 경우 ──
# 2026-12-14: 한준호 장관 임명안이 재가됐는데 사안 제목이 '후보자', 요지가 '청문보고서
# 채택은 아직' 그대로였다. 지문이 **사건** 구성이라, 새 기사가 이미 있는 사건에 붙으면
# 지문이 안 바뀌고 원고도 안 바뀌었다. 기사 연결도 안 바뀌어 새 기사가 화면에 안 나왔다.
#   - 확정 소식(재가·가결·선고·사퇴…)이 원고 뒤에 들어왔으면 다시 쓴다.
#   - 확정 소식이 없어도 새 기사가 많이 쌓였고 원고가 하루 넘게 묵었으면 다시 쓴다.
#   - 둘 다 아니면 원고는 두고 기사 연결만 새로 붙인다(LLM 없음).
# 실행당 상한을 둔다. 3시간마다 사안 전부를 다시 쓰던 옛 비용으로 돌아가지 않게.
REFRESH_CAP = 4          # 한 실행에서 다시 쓰는 사안 수. 한 편에 수 분이 걸린다 (2026-12-14 실측)
GROWTH_MIN_NEW = 5
GROWTH_MIN_AGE = timedelta(hours=24)


def make_slug(label: str, seed: str) -> str:
    """URL 에 쓸 slug. 한글은 안전한 해시로 대체한다."""
    ascii_part = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower()).strip("-")
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
    return f"{ascii_part or SLUG_FALLBACK}-{digest}"


def _camp_of(events: list[dict]) -> str:
    camps = {e.get("camp") for e in events if e.get("camp")}
    if camps == {"blue"}:
        return "blue"
    if camps == {"red"}:
        return "red"
    return "both"


def _status_label(events: list[dict], status: str) -> str:
    """상태 한 줄. 최신 형사 단계를 그대로 옮긴다 — 해석을 넣지 않는다."""
    from storyline_shape import event_date, parse_date
    labels = {
        "investigation": "수사 중", "indicted": "기소", "suspended_indictment": "기소유예",
        "guilty_1st": "1심 유죄", "guilty_2nd": "2심 유죄", "confirmed": "대법 확정",
        "not_guilty": "무죄", "no_charges": "혐의없음", "dismissed": "각하", "pardoned": "특별사면",
    }
    dated = sorted((e for e in events if parse_date(event_date(e))),
                   key=lambda e: parse_date(event_date(e)))
    for e in reversed(dated):
        if e.get("criminal_stage") in labels:
            return labels[e["criminal_stage"]]
    return "종결" if status == "closed" else "진행 중"


def _fingerprint(events: list[dict]) -> str:
    """사건 구성 지문. 바뀌지 않았으면 원고를 다시 쓰지 않는다 (LLM 비용)."""
    return hashlib.sha1(",".join(sorted(e["id"] for e in events)).encode()).hexdigest()


def group_key(label: str) -> str:
    """구(舊) 신원 — label 기반. **새로 쓰지 않는다. 조회용으로만 남긴다.**

    label 은 "그룹에서 가장 많이 공유되는 낱말"(storyline_discover.group_events)이라
    사건 하나만 들어와도 바뀐다. 그때마다 신원이 달라져 새 사안이 생기고 옛 것이
    고아가 됐다 — 정리 후에도 실행당 2~4건씩 늘던 원인이다.
    """
    return hashlib.sha1(label.encode("utf-8")).hexdigest()[:16]


def group_key_of(members: list[dict]) -> str:
    """사안의 **신원**. 그룹의 최초 사건으로 정한다.

    사안은 사건이 쌓이며 자라는데, **자라도 시작점은 안 바뀐다.**
    새 사건이 붙어도 최초 사건은 그대로이므로 신원이 유지된다.

    두 사안이 합쳐지면 둘 중 이른 쪽이 신원을 가져간다 — 한쪽이 고아가 되지만
    그건 실제로 합쳐진 것이라 맞는 동작이다. label 처럼 **아무것도 안 합쳐졌는데**
    흔들리는 일은 없어진다.

    정렬은 (최초보도일, id) 다. 날짜가 같아도 순서가 결정론적이어야 한다.
    """
    if not members:
        return ""
    first = min(members, key=lambda e: (e.get("first_reported_at") or "", e["id"]))
    return hashlib.sha1(f"event:{first['id']}".encode("utf-8")).hexdigest()[:16]


def _load_existing(client) -> tuple[dict, bool]:
    """기존 사안을 group_key 로 인덱싱한다.

    030 미적용 환경에서도 돌아야 한다. 그때는 slug 를 신원으로 쓰되
    **결정론적 slug**(label 기반)로만 찾는다 — 중복 방지는 작동하고
    지문 비교와 읽을 수 있는 slug 만 못 쓴다.
    """
    try:
        rows = fetch_all(lambda a, b: client.table("storylines").select(
            "id, slug, title, authored_at, updated_at, fingerprint, group_key, hidden").order("id").range(a, b).execute().data)
        # group_key 가 아직 안 채워진 기존 행은 slug 로 남겨둔다 (한 번 돌면 채워진다)
        idx = {}
        for r in rows:
            idx[r.get("group_key") or f"slug:{r['slug']}"] = r
        idx["__slugs__"] = {r["slug"] for r in rows}
        idx["__all__"] = rows
        return idx, True
    except Exception:
        rows = client.table("storylines").select("id, slug, authored_at").execute().data
        print("  [storyline] group_key·fingerprint 컬럼 없음 — 원고를 매번 다시 쓴다 "
              "(supabase/030-storyline-fingerprint.sql 적용 시 꺼진다)")
        idx = {f"slug:{r['slug']}": r for r in rows}
        idx["__slugs__"] = {r["slug"] for r in rows}
        return idx, False


def _tables_ready(client) -> bool:
    """027 미적용 환경을 먼저 걸러낸다.

    확인 없이 진행하면 LLM 을 부른 **뒤에** 저장에서 터져 호출 비용만 버린다.
    """
    try:
        client.table("storylines").select("id").limit(1).execute()
        return True
    except Exception as e:
        print(f"  [storyline] 저장소가 없습니다 — supabase/027-storylines-auto.sql 을 먼저 적용하세요")
        print(f"              ({e})")
        return False


def build(apply: bool, rewrite: bool = False, relink: bool = False,
          refresh_cap: int = REFRESH_CAP, fresh_since: datetime | None = None,
          only: set[str] | None = None) -> int:
    """fresh_since 를 주면 그 뒤에 들어온 기사가 있는 사안만 다시 쓴다 (빠른 수집용).
    only 를 주면 그 slug 의 사안만 지금 다시 쓴다 (큰 소식이 들어왔는데 수집을 기다릴 수 없을 때).
    """
    client = get_client()
    if apply and not _tables_ready(client):
        return 0

    events = [e for e in _all_clusters(client) if e.get("summary")]
    people_names = {p["name"] for p in get_politicians()}
    groups = group_events(events, people_names)
    print(f"사건 {len(events)}건 → 사안 후보 {len(groups)}개")

    # slug 로 찾는다. 단 그 slug 는 **LLM 이 준 것이 아니라** label 에서 결정론적으로
    # 만든 값이다 (아래 참조). 예전에는 LLM 이 매번 새 로마자를 줘서 조회가 빗나갔고,
    # 빗나가면 UPDATE 가 아니라 INSERT 가 돼 같은 사안이 여러 벌 생겼다.
    # 실측(2026-09-25): 사안 106건 중 김건희 8벌·조국 6벌·박근혜 6벌.
    existing, _has_fp = _load_existing(client) if apply else ({}, False)

    db_slugs: set[str] = existing.pop("__slugs__", set()) if apply else set()
    all_rows: list[dict] = existing.pop("__all__", []) if apply else []
    # 이번 실행에서 살아 있는 사안. 여기 없는 행은 사건 묶음이 바뀌어 주인을 잃은
    # 옛 사안이다 — 루프가 끝나면 내린다 (_hide_orphans)
    kept_ids: set[str] = set()
    positions = load_politician_positions()
    # 033 미적용이면 흐름을 쓰지 않는다 (없는 컬럼에 쓰면 사안 저장이 통째로 실패한다)
    _has_flow = apply and has_flow_column(client)

    made = skipped = failed = migrated = relinked = refreshed = 0
    used_slugs: set[str] = set()
    # 이번 실행에서 신원으로 바로 찾힐 사안은 다른 묶음이 이어받으면 안 된다
    run_keys = {group_key_of(m) for _, m in groups}
    by_id = {r["id"]: r for r in all_rows}
    claimed: set[str] = {r["id"] for r in all_rows if r.get("group_key") in run_keys}
    for label, members in groups:
        # 장은 **기사 단위**로 자른다.
        # 클러스터 단위로 자르면 first_reported_at(최초 보도일) 하나로 눌려
        # 17개월짜리 사안이 한 국면이 된다 — 실제로 비상계엄이 그랬다.
        articles = _articles_of(client, members)
        basis = articles or members
        status, ended = story_status(basis)
        chunks = split_chapters(basis)
        if not chunks:
            continue
        chapters = [
            {"position": i, "when": when_label(ch), "grade": chapter_grade(ch), "events": ch}
            for i, ch in enumerate(chunks, 1)
        ]

        if not apply:
            print(f"  [dry] [{label}] 사건 {len(members):2d}건 · 장 {len(chapters)}개 · {status}")
            made += 1
            continue

        # 신원은 group_key 다. slug 로 찾으면 안 된다 — LLM 이 준 로마자가
        # 실행마다 흔들려(lee-jae-myung- 과 leejaemyung- 이 공존했다)
        # 기존 사안을 못 찾고 새로 만든다. 사안 106건 중 김건희 8벌·조국 6벌.
        gkey = group_key_of(members)
        # 구 신원(label 기반)과 그보다 더 오래된 slug 기반도 같이 찾는다.
        # 못 찾으면 새로 만들어 버리고, 그게 중복의 원인이었다.
        legacy = existing.get(group_key(label)) or existing.get(f"slug:{make_slug(label, label)}")
        prior = existing.get(gkey) or legacy
        if not prior and apply and _has_fp and articles:
            try:
                shared, totals = _story_overlap(client, [a.get("id") for a in articles])
                sid = pick_successor({a.get("id") for a in articles}, shared, totals, claimed,
                                     {r["id"] for r in all_rows if r.get("hidden")})
            except Exception as e:
                print(f"  [storyline] 이어받을 사안 찾기 실패 ({label}): {str(e)[:80]}")
                sid = None
            if sid and sid in by_id:
                prior = by_id[sid]
                print(f"  [storyline] [{label}] 새 묶음이 옛 사안을 이어받음 → {prior['slug']} "
                      f"(겹침 {shared[sid]}/{totals.get(sid)}, 묶음 기사 {len(articles)})")
        if prior:
            claimed.add(prior["id"])
            # 점검(structure_audit)이 이 사안과 관계없다고 본 기사는 빼고 쓴다 — 섞인 사건 묶음이
            # 끌고 온 기사(예: 장관 임명 사안의 순방 일정·지지율 조사)가 다시 붙지 않게
            off_ids = offtopic_ids(client, prior["id"])
            if off_ids and any(a.get("id") in off_ids for a in articles):
                articles = [a for a in articles if a.get("id") not in off_ids]
                basis = articles or members
                status, ended = story_status(basis)
                chunks = split_chapters(basis)
                if not chunks:
                    continue
                chapters = [
                    {"position": i, "when": when_label(ch), "grade": chapter_grade(ch), "events": ch}
                    for i, ch in enumerate(chunks, 1)
                ]
        if only is not None:
            if not prior or prior.get("slug") not in only:
                continue
        fp = _fingerprint(members)
        if prior:
            # 원고 실패·저장 실패여도 옛 원고를 남긴다. 아무것도 없는 것보다 낫다
            kept_ids.add(prior["id"])

        # 구 신원으로 찾았으면 신원부터 옮긴다. 지문이 같아 아래에서 건너뛰면
        # 영영 안 옮겨지고, 다음 실행에서 label 이 또 흔들리면 중복이 난다.
        if apply and _has_fp and prior and prior.get("group_key") != gkey:
            try:
                client.table("storylines").update({"group_key": gkey}).eq("id", prior["id"]).execute()
                prior["group_key"] = gkey
                migrated += 1
            except Exception as e:
                print(f"  [storyline] 신원 이관 실패 ({prior['slug']}): {str(e)[:80]}")

        # 구성이 그대로면 원고를 다시 쓰지 않는다.
        # 예전에는 이 비교가 아예 없어서 3시간마다 사안 전부를 다시 썼다
        # (실측: 사안 후보 25개 × 하루 8회 = 200회). 비용도 비용이지만 제목과
        # 요약이 매번 바뀌어 같은 사안이 읽을 때마다 다른 글이었다.
        if prior and _has_fp and prior.get("fingerprint") == fp and not rewrite and only is None:
            if prior.get("hidden"):
                # 묶음이 돌아왔다 — 고아로 내렸던 사안을 다시 올린다
                client.table("storylines").update({"hidden": False}).eq("id", prior["id"]).execute()
            why = refresh_reason(prior, articles)
            if not why and (relink or links_changed(client, prior["id"], chapters)):
                # 새 기사가 이미 있는 사건에 붙었다 — 연결만 새로 깐다 (LLM 없음).
                # 장 수가 달라 못 붙이면 장 경계가 바뀐 것이라 원고를 다시 써야 한다.
                if _relink_articles(client, prior["id"], chapters):
                    relinked += 1
                else:
                    why = "장 경계가 바뀜"
            if why and fresh_since and not any(
                    (_ts(a.get("created_at")) or fresh_since) > fresh_since for a in articles):
                why = None   # 이번에 들어온 기사와 무관한 사안 — 정규 수집에 맡긴다
            if not why or refreshed >= refresh_cap:
                skipped += 1
                continue
            refreshed += 1
            print(f"  [storyline] 다시 씀 ({prior['slug']}) — {why}")

        # 이미 있는 사안을 다시 쓰는 건 하루 개수 상한 안에서만 (2026-12-16 예산).
        # 새 사안의 첫 원고는 막지 않는다 — 그건 돈 한도(api_budget)만 따른다.
        if prior and apply:
            import api_budget
            if not api_budget.take_rewrite_slot():
                print(f"  [storyline] 오늘 다시 쓰기 상한({api_budget.rewrite_cap()}) — 미룸 ({prior['slug']})")
                skipped += 1
                continue

        draft = author(chapters, status, positions=positions)
        if not draft:
            failed += 1
            if not prior:
                # 새 묶음의 원고가 실패했다. 이 사건들을 덮던 옛 사안을 내리면
                # 사건이 어느 사안에도 안 보이게 된다 — 옛 사안을 남긴다
                # (2026-12-14: 강훈식 비서실장 사의 24건이 그렇게 사라졌다)
                kept_ids |= covering_story_ids(client, [a.get("id") for a in articles])
            continue

        # slug 는 검색 유입의 주소다. **한 번 정하면 안 바꾼다.**
        # 기존 사안이면 그 주소를 그대로 쓴다 — 바꾸면 들어오던 링크가 죽는다.
        # 단, 사안이 다른 일로 옮겨 가 읽을 수 있는 옛 주소가 엉뚱한 일을 말하게 되면 새 주소를 내주고
        # 옛 주소는 별칭으로 남긴다 — 사이트가 옛 주소를 새 주소로 넘긴다 (slug_drift.py, minnat 054).
        moved_from = None
        if prior:
            slug = prior["slug"]
            if _has_fp and slug_drifted(slug, prior.get("title"), draft.get("title")):
                moved_from = slug
                slug = draft.get("slug") or make_slug(label, label)
                if slug == moved_from:
                    slug = make_slug(label, label)
                print(f"  [storyline] 제목이 바뀌어 주소를 새로 냄: {moved_from} → {slug} "
                      f"({prior.get('title')!r} → {draft.get('title')!r})")
        elif _has_fp:
            # group_key 로 신원을 잡으므로 slug 는 읽을 수 있는 쪽을 쓴다
            slug = draft.get("slug") or make_slug(label, label)
        else:
            # 030 미적용 — 신원이 slug 뿐이다. LLM 이 준 로마자를 쓰면 다음 실행에서
            # 못 찾아 또 INSERT 가 된다(그게 중복 106건의 원인이었다).
            # 주소 가독성을 포기하고 결정론을 택한다. 030 을 적용하면 읽을 수 있는
            # slug 로 돌아온다.
            slug = make_slug(label, label)

        # 충돌은 두 곳에서 난다 — 이번 실행 안(used_slugs)과 **DB 에 이미 있는 것**.
        # 뒤엣것을 안 보면 storylines_slug_key 유일 인덱스에 걸려 INSERT 가 터진다
        # (2026-09-25 실측: yoon-martial-law 가 이미 있어 사안 재구성이 중단됐다).
        taken = used_slugs | {x for x in db_slugs if not prior or x != prior["slug"]}
        if slug in taken:
            for n in range(1, 20):
                candidate = make_slug(label, f"{label}#{n}")
                if candidate not in taken:
                    print(f"  [storyline] slug 충돌 회피: {slug} → {candidate}")
                    slug = candidate
                    break
        used_slugs.add(slug)

        payload = {
            "slug": slug,
            "title": draft["title"],
            "blurb": draft.get("blurb") or "",
            "lead": draft.get("lead") or [],
            "camp": _camp_of(members),
            "status": status,
            "status_label": _status_label(basis, status),
            "started_at": _first_date(basis),
            "ended_at": ended,
            "outcome": draft.get("outcome"),
            "figures": draft.get("figures") or [],
            "people": draft.get("people") or [],
            "match_keywords": group_keywords(members, events),
            "authored_at": datetime.now(timezone.utc).isoformat(),
            # 목록 정렬·사이트맵 lastmod·dateModified 가 이 칸을 본다. 다시 써도 안 바뀌면
            # 12월 기사로 다시 쓴 사안이 10월 사안으로 보인다
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "hidden": False,
        }
        if _has_fp:
            payload["fingerprint"] = fp
            payload["group_key"] = gkey
        if _has_flow:
            # 날짜순 흐름. 실패하면 키를 넣지 않아 옛 흐름이 남는다
            flow = write_flow(draft["title"], articles, positions)
            if flow:
                payload["flow"] = flow
        # 한 사안이 터져도 나머지는 계속 만든다. 예전에는 예외가 build() 밖으로
        # 나가 **그 뒤 사안이 전부 생성되지 않았다** (2026-09-25: slug 충돌 1건에
        # 30개 중 3개만 만들어지고 중단).
        try:
            story_id = _upsert_story(client, prior, payload)
            kept_ids.add(story_id)
            _replace_chapters(client, story_id, chapters, draft)
        except Exception as e:
            failed += 1
            print(f"  [storyline] 저장 실패 ({slug}): {str(e)[:110]}")
            if not prior:
                kept_ids |= covering_story_ids(client, [a.get("id") for a in articles])
            continue
        db_slugs.add(slug)
        if moved_from and moved_from != slug:
            _alias_old_slug(client, story_id, moved_from, slug)
        made += 1
        print(f"  [ok] {slug:28s} {draft['title'][:36]}")

    hidden_n = 0
    if apply and _has_fp and groups and only is None:  # 한 사안만 쓸 때는 나머지를 고아로 보면 안 된다
        hidden_n = _hide_orphans(client, all_rows, kept_ids, len(groups))

    verb = "만들 예정" if not apply else "생성"
    line = f"\n{verb} {made}개 · 건너뜀 {skipped} · 실패 {failed}"
    if migrated:
        line += f" · 신원 이관 {migrated}"
    if hidden_n:
        line += f" · 고아 사안 내림 {hidden_n}"
    if relinked:
        line += f" · 기사 다시 붙임 {relinked}"
    if refreshed:
        line += f" · 새 소식으로 다시 씀 {refreshed}"
    print(line)
    if not apply:
        print("실제로 만들려면: python storyline_builder.py --apply")
    return failed


def _all_clusters(client) -> list[dict]:
    """사건 전부. **잘리면 안 된다.**

    2026-12-13 실측: 클러스터 1,333 건인데 1,000 건만 읽고 있었다. 어느 333 건이
    빠지는지는 매번 달라서, 사안 묶음과 대표 낱말이 실행마다 흔들렸다 — 묶음이
    바뀌면 group_key 가 바뀌어 같은 사안이 새로 하나 더 생긴다(중복의 한 원인).
    id 순으로 정렬해 페이지 경계도 고정한다.
    """
    cols = ("id, actor_name, category, camp, summary, criminal_stage, source_tier, "
            "verified, first_reported_at, representative_issue_id, is_active")
    return fetch_all(lambda a, b: client.table("issue_clusters").select(cols)
                     .order("id").range(a, b).execute().data)


def covering_story_ids(client, issue_ids: list) -> set[str]:
    """이 기사들을 근거로 단 사안들."""
    ids = [i for i in dict.fromkeys(issue_ids) if i]
    out: set[str] = set()
    for i in range(0, len(ids), 50):
        rows = (client.table("storyline_articles").select("storyline_id")
                .in_("issue_id", ids[i:i + 50]).execute().data) or []
        out |= {r["storyline_id"] for r in rows if r.get("storyline_id")}
    return out


# 신원(group_key)으로 못 찾은 새 묶음이 옛 사안의 기사를 이만큼 덮으면 그 사안을 이어받는다.
# 묶음 규칙이 바뀌거나 큰 소식이 들어와 가장 이른 사건이 달라지면 신원이 바뀐다.
# 그때마다 새 사안을 만들면 같은 이야기가 여러 벌이 된다
# (2026-12-14: 한준호 행안부 장관 사안이 세 벌).
ADOPT_MIN_SHARE = 0.5


def pick_successor(group_issue_ids: set, shared_by_story: dict, totals: dict,
                   excluded: set, hidden: set | None = None) -> str | None:
    """이 묶음이 이어받을 옛 사안. 겹치는 기사가 가장 많은 것.

    겹친 기사가 묶음의 절반 이상이거나 옛 사안 기사의 절반 이상이어야 한다.
    내려간 사안은 **양쪽 모두** 절반 이상 겹칠 때만 이어받는다 — 여러 사안을 쓸어 담았던
    잡동사니 사안이 작은 새 묶음을 집어삼키지 않게 (2026-12-14: 김지용 → "9~10월 정치 현안").
    """
    hidden = hidden or set()
    need_group = ADOPT_MIN_SHARE * max(1, len(group_issue_ids))
    best, best_n = None, 0
    for sid, n in shared_by_story.items():
        if sid in excluded or n <= best_n or n < 2:
            continue
        total = totals.get(sid) or n
        half_group, half_story = n >= need_group, n >= ADOPT_MIN_SHARE * total
        ok = (half_group and half_story) if sid in hidden else (half_group or half_story)
        if ok:
            best, best_n = sid, n
    return best


def _story_overlap(client, issue_ids: list) -> tuple[dict, dict]:
    """기사별로 그 기사를 단 사안을 세고, 그 사안들의 전체 기사 수를 돌려준다."""
    ids = [i for i in dict.fromkeys(issue_ids) if i]
    shared: dict[str, int] = {}
    for i in range(0, len(ids), 50):
        rows = (client.table("storyline_articles").select("storyline_id, issue_id")
                .in_("issue_id", ids[i:i + 50]).execute().data) or []
        seen = {(r["storyline_id"], r["issue_id"]) for r in rows if r.get("storyline_id")}
        for sid, _ in seen:
            shared[sid] = shared.get(sid, 0) + 1
    totals: dict[str, int] = {}
    for sid in shared:
        rows = (client.table("storyline_articles").select("issue_id")
                .eq("storyline_id", sid).execute().data) or []
        totals[sid] = len({r["issue_id"] for r in rows})
    return shared, totals


def orphan_ids(rows: list[dict], kept_ids: set[str]) -> list[str]:
    """이번 실행의 어느 사안 묶음에도 해당하지 않는, 아직 보이는 사안."""
    return [r["id"] for r in rows if r["id"] not in kept_ids and not r.get("hidden")]


# 이번 실행이 묶음의 이 비율도 사안으로 남기지 못했으면 뭔가 잘못된 것이다
# (원고 호출이 줄줄이 실패했다든가). 그때는 옛 사안을 내리지 않는다.
# 내리는 **수**로 막지 않는 이유: 묶음 규칙을 고치면 거의 모든 사안의 신원이
# 바뀌는 게 정상이고, 그때 옛 사안을 못 내리면 중복이 통째로 두 벌이 된다.
_ORPHAN_MIN_KEPT_RATIO = 0.5


def should_hide_orphans(kept: int, groups: int) -> bool:
    return groups > 0 and kept >= max(1, int(groups * _ORPHAN_MIN_KEPT_RATIO))


def _hide_orphans(client, rows: list[dict], kept_ids: set[str], groups: int) -> int:
    """주인을 잃은 옛 사안을 내린다(지우지 않는다).

    사안의 신원은 사건 묶음이다(group_key). 묶음이 바뀌면 — 사건이 합쳐지거나
    갈라지거나, label 기반 옛 신원에서 넘어오면 — 새 행이 생기고 옛 행은
    아무도 갱신하지 않은 채 그대로 보였다. 2026-12-13 실측: 사안 177건 중
    group_key 없는 옛 행 59건, 청년정책·호르무즈가 각각 열 벌 가까이 떠 있었다.
    """
    ids = orphan_ids(rows, kept_ids)
    if not ids:
        return 0
    if not should_hide_orphans(len(kept_ids), groups):
        print(f"  [storyline] 이번에 남긴 사안 {len(kept_ids)}/{groups} — 너무 적어 옛 사안 {len(ids)}개를 내리지 않는다")
        return 0
    links = fetch_all(lambda a, b: client.table("storyline_articles")
                      .select("storyline_id, issue_id").range(a, b).execute().data)
    keep = set(ids) - set(superseded(ids, links, kept_ids))
    if keep:
        print(f"  [storyline] 새 사안이 덮지 못한 옛 사안 {len(keep)}개는 남긴다")
    ids = [i for i in ids if i not in keep]
    for i in range(0, len(ids), 50):
        client.table("storylines").update({"hidden": True}).in_("id", ids[i:i + 50]).execute()
    return len(ids)


# 옛 사안의 기사 중 이 비율 이상을 새 사안이 이어받았으면 옛 사안을 내린다
SUPERSEDED_SHARE = 0.5


def superseded(orphans: list[str], links: list[dict], kept_ids: set[str]) -> list[str]:
    """주인을 잃은 사안 중 **새 사안이 이어받은** 것만.

    묶음 규칙이 바뀌면 어떤 사건들은 어느 묶음에도 들지 않게 된다. 그 사건들을
    덮던 옛 사안까지 내리면 사건이 사이트 어디에서도 사안으로 안 보인다
    (2026-12-14: 강훈식 비서실장 사의 24건, 신천지 관련 14건이 그렇게 사라졌다).
    """
    covered = {l["issue_id"] for l in links if l.get("storyline_id") in kept_ids}
    mine: dict[str, set] = {}
    for l in links:
        if l.get("storyline_id") in orphans:
            mine.setdefault(l["storyline_id"], set()).add(l["issue_id"])
    out = []
    for sid in orphans:
        issues = mine.get(sid, set())
        # 기사가 하나도 안 붙은 옛 사안은 보일 이유가 없다
        if not issues or len(issues & covered) / len(issues) >= SUPERSEDED_SHARE:
            out.append(sid)
    return out


def _articles_of(client, clusters: list[dict]) -> list[dict]:
    """사안을 이루는 클러스터에 묶인 기사 전부.

    사안의 시간축은 여기서 나온다. 클러스터는 "같은 사건"의 묶음일 뿐이고,
    국면이 바뀌는 지점(기소 → 탄핵소추 → 파면 → 재판)은 기사 날짜에 있다.
    """
    ids = [c["id"] for c in clusters]
    if not ids:
        return []
    issue_ids: list[str] = []
    for i in range(0, len(ids), 50):
        rows = client.table("cluster_issues").select("issue_id").in_("cluster_id", ids[i:i + 50]).execute().data
        issue_ids += [r["issue_id"] for r in rows]
    # event_id 로만 연결된 기사도 있다
    for i in range(0, len(ids), 50):
        rows = client.table("issues").select("id").in_("event_id", ids[i:i + 50]).execute().data
        issue_ids += [r["id"] for r in rows]

    issue_ids = list(dict.fromkeys(issue_ids))
    out: list[dict] = []
    for i in range(0, len(issue_ids), 50):
        out += client.table("issues").select(
            "id, title, summary, published_at, category, criminal_stage, "
            # 등급 판정에 institutional_stage 가 쓰인다. 빠뜨리면 헌재 파면이
            # '혐의'로 표시된다 — 실제로 그랬다
            "institutional_stage, source_tier, verified, actor_name, camp, event_id, "
            # 사안 흐름(storyline_flow)이 '누가·어디서 보도' 를 쓴다
            "source_name, actor_party, "
            # 원고 뒤에 들어온 확정 소식을 찾는다 (refresh_reason)
            "created_at, source_title:ai_analysis->>source_title"
        ).in_("id", issue_ids[i:i + 50]).execute().data
    return out


def _first_date(events: list[dict]) -> str | None:
    from storyline_shape import event_date, parse_date
    dates = sorted(d for d in (parse_date(event_date(e)) for e in events) if d)
    return dates[0].date().isoformat() if dates else None


def _alias_old_slug(client, story_id: str, old: str, new: str) -> None:
    """옛 주소를 별칭으로 남기고, 옛 주소를 들고 있는 게시판 반응·후보 행을 새 주소로 옮긴다.
    별칭 표(minnat 054)가 없으면 옛 주소가 404 가 되므로 크게 알린다."""
    try:
        client.table("storyline_slug_aliases").upsert(
            {"alias": old, "storyline_id": story_id}, on_conflict="alias").execute()
    except Exception as e:
        print(f"  [storyline] ⚠ 옛 주소 별칭 저장 실패 ({old} → {new}): {str(e)[:100]}")
        return
    for table in ("community_posts", "community_reactions", "storyline_candidates"):
        try:
            client.table(table).update({"storyline_slug": new}).eq("storyline_slug", old).execute()
        except Exception as e:
            print(f"  [storyline] {table} 주소 옮기기 실패 ({old}): {str(e)[:80]}")


def _upsert_story(client, existing: dict | None, payload: dict) -> str:
    # authored_at 은 예전에 "now()" 문자열이라 걸러 버렸다 — 그래서 늘 비어 있었고
    # '원고가 언제 쓰였나'를 알 수 없었다. 이제 ISO 시각을 넣는다.
    if not existing and payload.get("group_key"):
        # 대량 다시 쓰기(split-events)는 정기 수집과 따로 돈다. 그사이 다른 실행이
        # 같은 묶음을 먼저 만들었으면 새로 넣지 않고 그 행을 갱신한다 — 중복 사안 방지
        found = (client.table("storylines").select("id").eq("group_key", payload["group_key"])
                 .eq("hidden", False).execute().data)
        if found:
            existing = found[0]
    if existing:
        client.table("storylines").update(payload).eq("id", existing["id"]).execute()
        return existing["id"]
    row = client.table("storylines").insert(payload).execute().data[0]
    return row["id"]


def _replace_chapters(client, story_id: str, chapters: list[dict], draft: dict) -> None:
    """장과 기사를 통째로 다시 깐다. 장 경계가 바뀌면 부분 갱신이 더 위험하다.

    **기사 연결도 같이 지운다.** 예전에는 장만 지웠다. chapter_id 가 ON DELETE SET NULL
    이라 옛 기사 연결은 장을 잃은 채 남고, 새로 넣는 같은 기사는 (storyline_id, issue_id)
    유일 제약에 걸려 조용히 버려졌다. 원고를 다시 쓸 때마다 기사가 화면에서 사라졌다
    (2026-12-13 실측: 보이는 사안 96개 중 32개가 '근거 기사 0건', 연결 1,747건이 장 없음).
    """
    client.table("storyline_articles").delete().eq("storyline_id", story_id).execute()
    client.table("storyline_chapters").delete().eq("storyline_id", story_id).execute()
    by_pos = {c.get("position"): c for c in draft.get("chapters", [])}

    for ch in chapters:
        written = by_pos.get(ch["position"], {})
        is_last = ch["position"] == len(chapters)
        row = client.table("storyline_chapters").insert({
            "storyline_id": story_id,
            "position": ch["position"],
            "when_label": ch["when"],
            "title": written.get("title") or f"{ch['when']} 국면",
            "body": written.get("body") or "",
            # 마지막 장에는 다음으로 잇는 줄을 두지 않는다
            "link": "" if is_last else (written.get("link") or ""),
            "link_is_causal": bool(written.get("causal")) and not is_last,
            "grade": ch["grade"],
        }).execute().data[0]
        _insert_articles(client, story_id, row["id"], ch)


def article_rows(story_id: str, chapter_id: str, chapter: dict) -> list[dict]:
    """한 장에 딸린 기사 연결 행. 같은 기사는 한 번만."""
    out, seen = [], set()
    for e in chapter["events"]:
        # 기사 단위로 잘랐으므로 e 는 issue 다. 클러스터로 떨어진 경우만 대표 기사를 쓴다
        issue_id = e.get("id") if "published_at" in e else e.get("representative_issue_id")
        if not issue_id or issue_id in seen:
            continue
        seen.add(issue_id)
        out.append({
            "storyline_id": story_id,
            "chapter_id": chapter_id,
            "issue_id": issue_id,
            "event_id": e.get("event_id") or e.get("id"),
            "score": 1.0,
            "stage": "rule",
            "reason": f"{chapter['when']} 국면",
        })
    return out


def _insert_articles(client, story_id: str, chapter_id: str, chapter: dict) -> None:
    for row in article_rows(story_id, chapter_id, chapter):
        try:
            client.table("storyline_articles").insert(row).execute()
        except Exception as err:
            if "duplicate" not in str(err).lower() and "unique" not in str(err).lower():
                raise


def _ts(value) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def refresh_reason(prior: dict, articles: list[dict], now: datetime | None = None) -> str | None:
    """구성이 같은 사안을 그래도 다시 써야 하는 이유. 없으면 None.

    기준 시각은 원고를 쓴 때(authored_at). 예전 행은 비어 있어 updated_at 으로 대신한다.
    """
    since = _ts(prior.get("authored_at")) or _ts(prior.get("updated_at"))
    if not since:
        return None
    now = now or datetime.now(timezone.utc)
    new = [a for a in articles
           if (_ts(a.get("created_at")) or _ts(a.get("published_at")) or since) > since]
    decisive = [a for a in new if is_decisive(a.get("source_title") or a.get("title") or "")]
    if decisive:
        head = decisive[-1].get("source_title") or decisive[-1].get("title") or ""
        return f"확정 소식 {len(decisive)}건 — {head[:40]}"
    if len(new) >= GROWTH_MIN_NEW and now - since >= GROWTH_MIN_AGE:
        return f"새 기사 {len(new)}건, 원고 {int((now - since).total_seconds() // 3600)}시간 전"
    return None


def offtopic_ids(client, story_id: str) -> set[str]:
    """점검이 이 사안과 관계없다고 본 기사 (storyline_offtopic, 041). 표가 없으면 빈 집합."""
    try:
        rows = fetch_all(lambda a, b: client.table("storyline_offtopic").select("issue_id")
                         .eq("storyline_id", story_id).order("issue_id").range(a, b).execute().data)
    except Exception:
        return set()
    return {r["issue_id"] for r in rows}


def links_changed(client, story_id: str, chapters: list[dict]) -> bool:
    """화면에 붙은 기사와 지금 묶음의 기사가 다른가 (내린 기사는 화면에 없으니 빼고 본다)."""
    want = {r["issue_id"] for ch in chapters for r in article_rows(story_id, "", ch)}
    have = {r["issue_id"] for r in fetch_all(lambda a, b: client.table("storyline_articles")
            .select("issue_id").eq("storyline_id", story_id).eq("hidden", False).order("issue_id")
            .range(a, b).execute().data)}
    return want != have


def _relink_articles(client, story_id: str, chapters: list[dict]) -> bool:
    """원고는 그대로 두고 기사만 장에 다시 붙인다 (LLM 호출 없음).

    장 수가 DB 와 다르면 장 경계가 바뀐 것이라 손대지 않는다 — 그건 원고를 다시 써야 한다.
    """
    rows = client.table("storyline_chapters").select("id, position") \
        .eq("storyline_id", story_id).execute().data
    by_pos = {r["position"]: r["id"] for r in rows}
    if sorted(by_pos) != [ch["position"] for ch in chapters]:
        return False
    client.table("storyline_articles").delete().eq("storyline_id", story_id).execute()
    for ch in chapters:
        _insert_articles(client, story_id, by_pos[ch["position"]], ch)
    return True


if __name__ == "__main__":
    _only = next(({x.strip() for x in a.split("=", 1)[1].split(",") if x.strip()}
                  for a in sys.argv if a.startswith("--only=")), None)
    sys.exit(build(apply="--apply" in sys.argv, rewrite="--rewrite" in sys.argv,
                   relink="--relink" in sys.argv, only=_only))
