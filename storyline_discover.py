"""사안 발견 — 어떤 사건들이 하나의 사안인가.

임베딩으로 묶으려다 실패했다. 2026-09-19 실측:
    같은 사안  국정농단 ↔ 국정농단   0.342
               계엄 선포 ↔ 계엄 기소  0.335
    다른 사안  계엄 ↔ 국정농단        0.377   ← 같은 사안보다 높다
같은 사안 0.24~0.75 / 다른 사안 0.17~0.38 로 완전히 겹쳐 어떤 임계로도 갈리지 않는다.
사건 요약이 짧고 압축적이라 벡터가 표면 어휘에 지배되기 때문이다.

실제로 이 문서들을 가르는 신호는 **희소 고유명사**다("국정농단", "대장동", "화천대유",
"명태균"). 흔한 말(대통령·기소·혐의·의혹)은 거의 모든 사건에 나오므로 문서빈도로 걸러낸다.

묶는 방식은 두 번 갈아엎었다.
  1차: 고유명사를 하나라도 공유하면 union → 전이적으로 번져 95건 중 66건이 한 사안.
       윤석열↔박근혜↔이준석 처럼 **인물 이름이 서로 다른 사안을 이어버린다**.
  2차: 앵커 낱말 하나로 묶기 → 낱말 충돌이 남았다. "갈등"·"특혜"·"부재"·"2년" 같은
       흔한 말이 무관한 사건을 묶고("징역 2년" 때문에 드루킹과 조국이 한 사안),
       "박근혜" 앵커가 세월호·블랙리스트·개성공단·국정농단을 한 덩어리로 만들었다.
  3차(현재): **고리를 2개 이상 공유해야 잇는다.**
       진짜 사안은 여러 낱말을 함께 공유하고(12·3 + 비상계엄 + 내란수괴 + 헌재),
       우연한 충돌은 낱말 하나뿐이다. 인물 이름은 여전히 고리에서 뺀다.
"""
import re
from collections import defaultdict

# 고유명사 후보: 한글/숫자/·/가운뎃점이 섞인 2자 이상 덩어리
TOKEN_RE = re.compile(r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9·]{1,15}")

# 조사를 떼어내지 않으면 "대장동"과 "대장동의"가 다른 낱말이 된다
JOSA = (
    "으로써", "으로서", "에서는", "에게서", "으로", "에서", "에게", "까지", "부터",
    "이라는", "라는", "이라고", "라고", "와의", "과의", "의", "은", "는", "이", "가",
    "을", "를", "에", "와", "과", "로", "도", "만", "및",
)

# 정치 기사에 늘 나오는 말. 사안을 특정하지 못한다
STOPWORDS = {
    "대통령", "의원", "장관", "후보", "후보자", "대표", "위원장", "검찰", "법원", "국회",
    "혐의", "기소", "구속", "수사", "재판", "선고", "유죄", "무죄", "논란", "의혹",
    "특검", "발언", "비판", "요구", "촉구", "결정", "발표", "제기", "관련", "진행",
    "사건", "사퇴", "임명", "지명", "탄핵", "탄핵소추", "특별사면", "사면", "확정",
    "징역", "벌금", "위반", "개입", "공모", "지시", "정부", "여당", "야당", "민주당",
    "국민의힘", "청와대", "대법원", "헌법재판소", "1심", "2심", "항소심",
    # 2026-12-13 추가 — 말뭉치가 95건에서 1,333건으로 커지자 의정 활동·서술어 명사가
    # 사안 이름이 됐다("발의" 267건 한 덩어리, "지적"·"개최"·"처리"·"반박").
    # 무엇을 했는지는 말하지만 **어떤 일인지**는 말하지 않는 낱말들이다.
    "발의", "법안", "개정안", "대표발의", "법률안", "국감", "국감서", "국정감사",
    "지적", "개최", "처리", "반박", "방문", "선언", "증가", "감소", "확대", "축소",
    "추진", "주장", "가능성", "예고", "질의", "답변", "비공개", "공개", "투자",
    "공공기관", "연내", "재산", "인력", "강조", "언급", "밝혀", "밝혔다", "설명",
    "참석", "회의", "회동", "면담", "간담회", "기자회견", "입장", "우려", "검토",
    "계획", "예정", "협의", "논의", "합의", "통과", "의결", "가결", "부결", "상정",
    "본회의", "상임위", "위원회", "정기국회", "임시국회", "결의안", "출마", "당선",
    "선거", "지방선거", "총선", "대선", "여야", "정치권", "당국", "관계자", "시민",
    "필요", "없다", "있다", "없어", "예외", "제안", "재개", "부처", "사의", "자진",
    "중단", "시행", "도입", "마련", "지원", "대응", "조치", "문제", "상황", "가운데",
    # 2026-12-13: 정당 약칭과 다툼을 뜻하는 말. "국힘" 59건·"공방" 36건
    "국힘", "민주", "혁신당", "조국혁신당", "개혁신당", "진보당", "공방", "충돌", "설전",
    # 같은 날 추가 — 한 낱말 공유로 잇는 규칙(ANCHOR)이 생기자 드러난 서술 명사
    "개선", "확보", "표명", "계류", "의지", "사과", "유감", "수상", "강화", "완화",
}

# 문서빈도 상한 — 이 비율을 넘게 나오면 흔한 말로 본다.
#
# 0.15 로 뒀다가 문제가 났다: "김승원"이 95건 중 18건(19%)에 나와 상한을 넘어 버려졌는데,
# 정작 그 사안을 특정하는 **유일한** 낱말이었다. 한 뉴스 사이클이 말뭉치를 지배하면
# 정당한 고유명사가 흔한 말로 오인된다.
#
# 0.35 로 올려도 안전한 이유: 이제 고리를 **2개 이상** 공유해야 잇기 때문에 흔한 말
# 하나만으로는 사안이 만들어지지 않는다. 진짜 일반명사는 STOPWORDS 가 막는다.
MAX_DOC_RATIO = 0.35
# 비율과 별개로 **절대 상한**. 말뭉치가 커지면 비율 상한도 커져(1,333 × 0.35 = 466)
# "발의" 같은 말이 고리로 남는다. 아래 group_events 가 40 건 넘게 나오는 낱말로는
# 쌍을 만들지 않는데, 공유 개수를 셀 때는 여전히 세고 있었다 — 두 기준을 맞춘다.
MAX_DOC_COUNT = 80
# 최소 이만큼의 사건에 함께 나와야 사안을 잇는 고리로 인정한다
MIN_DOC_COUNT = 2
# 사건이 이보다 적으면 사안이 아니라 그냥 사건이다.
# 2 로 두는 이유: 현재 DB 는 한 주제당 사건이 1~3건뿐이라 3 으로 두면 대장동·국정농단·
# 다스 같은 명백한 사안이 전부 탈락한다. 사안은 2건에서 시작해 자라는 것이기도 하다.
MIN_EVENTS = 2

# 사안 안에서 이만큼 시간이 비면 다른 사안으로 본다.
# 세월호(2014)와 이태원(2022)이 "대응·부재·참사"를 공유해 한 사안이 됐다 —
# 재난 대응 기사는 어휘가 비슷해서 낱말만으로는 갈리지 않는다. 진짜 사안은 중간을
# 잇는 사건이 있다. 8년이 통째로 비어 있으면 서로 다른 일이다.
MAX_SAGA_GAP_DAYS = 3 * 365


def normalize(token: str) -> str:
    """조사를 떼어낸다. 가장 긴 것부터 떼야 '에서는'이 '는'으로 잘리지 않는다."""
    for josa in JOSA:
        if len(token) > len(josa) + 1 and token.endswith(josa):
            return token[: -len(josa)]
    return token


def extract_terms(text: str) -> set[str]:
    out = set()
    for raw in TOKEN_RE.findall(text or ""):
        term = normalize(raw)
        if len(term) < 2 or term in STOPWORDS:
            continue
        if term.isdigit():
            continue
        out.add(term)
    return out


def distinctive_terms(events: list[dict]) -> dict[str, set[str]]:
    """사건 id → 그 사건의 희소 고유명사 집합."""
    per_event = {e["id"]: extract_terms(f"{e.get('summary') or ''} {e.get('actor_name') or ''}")
                 for e in events}

    df: dict[str, int] = defaultdict(int)
    for terms in per_event.values():
        for t in terms:
            df[t] += 1

    cap = max(MIN_DOC_COUNT, min(int(len(events) * MAX_DOC_RATIO), MAX_DOC_COUNT))
    keep = {t for t, n in df.items() if MIN_DOC_COUNT <= n <= cap}
    return {eid: terms & keep for eid, terms in per_event.items()}


# 두 사건을 잇는 데 필요한 공유 고리 수
MIN_SHARED_TERMS = 2

# 고리가 하나뿐이어도 잇는 "강한 낱말": 긴 고유명사(법안·기금 이름)이고, 드물고,
# 두 사건이 가깝다. "미래대응기금 국감서 여야 공방" / "162조 미래대응기금" 처럼
# 같은 사안이 그 이름 하나만 공유하는 일이 흔하다.
STRONG_TERM_MIN_LEN = 5
STRONG_TERM_MAX_DOCS = 15
STRONG_TERM_MAX_GAP_DAYS = 30
# 길어도 사안 이름이 아닌 꼴 — 청문회·협의회는 매번 다른 자리다
STRONG_TERM_GENERIC_ENDINGS = ("청문회", "협의회", "간담회", "위원장", "병원", "회의")


def _is_strong_term(term: str) -> bool:
    return (len(term) >= STRONG_TERM_MIN_LEN
            and not any(c.isdigit() or c in "·," for c in term)
            and not term.endswith(STRONG_TERM_GENERIC_ENDINGS))


def group_events(events: list[dict], person_names: set[str] | None = None) -> list[tuple[str, list[dict]]]:
    """사안 후보 목록. (대표 낱말, 사건들).

    두 사건이 희소 고유명사를 MIN_SHARED_TERMS 개 이상 공유하면 같은 사안으로 잇는다.
    하나만 공유하는 연결은 대개 낱말 충돌이다("징역 2년", "갈등", "특혜").
    """
    people = {p.strip() for p in (person_names or set()) if p and p.strip()}
    raw = distinctive_terms(events)
    # 인물 이름은 고리에서 뺀다 — 같은 정치인이 여러 사안에 등장하므로 잇는 근거가 못 된다
    terms_by_event = {eid: {t for t in terms if t not in people} for eid, terms in raw.items()}

    by_id = {e["id"]: e for e in events}
    parent: dict[str, str] = {e["id"]: e["id"] for e in events}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # 낱말을 공유하는 쌍만 후보로 본다 (전수 비교를 피한다)
    by_term: dict[str, list[str]] = defaultdict(list)
    for eid, terms in terms_by_event.items():
        for t in terms:
            by_term[t].append(eid)

    pairs: set[tuple[str, str]] = set()
    for ids in by_term.values():
        if len(ids) > MAX_DOC_COUNT:   # 그래도 흔한 말이면 쌍을 만들지 않는다
            continue
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                pairs.add((a, b) if a < b else (b, a))

    def strong_link(shared: set[str], a: str, b: str) -> bool:
        if not any(_is_strong_term(t) and len(by_term[t]) <= STRONG_TERM_MAX_DOCS for t in shared):
            return False
        wa, wb = _when(by_id[a]), _when(by_id[b])
        return wa is not None and wb is not None and abs((wa - wb).days) <= STRONG_TERM_MAX_GAP_DAYS

    for a, b in pairs:
        shared = terms_by_event[a] & terms_by_event[b]
        if len(shared) >= MIN_SHARED_TERMS or (shared and strong_link(shared, a, b)):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

    groups: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        groups[find(e["id"])].append(e)

    out: list[tuple[str, list[dict]]] = []
    for members in groups.values():
        for members in _split_on_time_gap(members):
            if len(members) < MIN_EVENTS:
                continue
            # 대표 낱말 = 그룹 안에서 가장 많이 공유되는 것
            counts: dict[str, int] = defaultdict(int)
            for m in members:
                for t in terms_by_event[m["id"]]:
                    counts[t] += 1
            # 같은 횟수면 **드문 낱말**이 이름이다 — "군공항" 이 "추진" 보다 그 사안을 말한다
            label = max(counts.items(),
                        key=lambda kv: (kv[1], -len(by_term.get(kv[0], ())), len(kv[0])))[0] if counts else "?"
            out.append((label, members))

    out = _merge_overlapping(out, raw, people)
    out = _regroup_personnel(out, events, people)
    out.sort(key=lambda kv: -len(kv[1]))
    return out


# ── 인사 사안: 지명자 한 사람 = 사안 하나 ──────────────────────────────
# 인물 이름을 고리에서 빼다 보니 한 후보자의 내정·청문·임명 기사가 "채택"·"순방" 같은
# 곁다리 낱말로 남의 사안에 흩어졌다 (2026-12-14: 한준호 청문보고서 기사가 국감 증인
# 사안에, 임명 재가 기사가 부동산 투기 사안에 붙어 같은 이야기가 세 벌이 됐다).
# 인사 사건은 낱말이 아니라 **지명자**로 묶는다.
_ACT = r"청문|임명|재가(?!동)|내정(?!간섭)|지명(?!수배|도)|낙마"
PERSONNEL_ACT_RE = re.compile(_ACT)
# 이름 바로 뒤(쉼표 전까지)에 이 말이 오면 그 사람이 인사 대상이다.
# "장동혁, 한준호 장관 임명" — 장동혁 뒤는 쉼표라 대상이 아니다.
_PERSONNEL_AFTER_NAME_RE = re.compile(
    r"^[^,，\"“”'‘’]{0,20}?(?:후보자|내정자|장관|위원장|총리|" + _ACT + ")")
# 정치인 명단에 없는 지명자 (외부 인사)
_NOMINEE_FALLBACK_RE = re.compile(r"(?<![가-힣])([가-힣]{2,4}) (?:[가-힣·]{1,10} )?(?:후보자|내정자|후보(?= )|청문회)")
# "이용철 법무장관 임명안 재가" — 이름 + 직함 + 인사 행위
_NOMINEE_TITLED_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,4}) [가-힣·]{0,8}(?:장관|청장|총리|대법관|실장|위원장|재판관)(?: 후보자?)? (?:임명|지명|내정)")
_TITLE_END_RE = re.compile(r"(?:장관|청장|총리|실장|위원|의원|후보|대표|원장)$")
_NOT_A_NAME = {"장관", "총리", "대통령", "위원장", "후보자", "행안부", "문체부", "법무부", "국방부",
               "민주당", "국민의힘", "청와대", "대법관", "재판관", "여야", "야당", "여당"}
# 지명자 본인이 말한 사건도 그 기간이면 같은 이야기다 ("청와대, 한준호 문자 상대는…")
PERSONNEL_ACTOR_BEFORE_DAYS = 3
PERSONNEL_ACTOR_AFTER_DAYS = 14
# 같은 사람이 몇 해 뒤 다른 자리에 지명되면 다른 사안이다
PERSONNEL_MAX_GAP_DAYS = 60


def _split_personnel(evs: list[dict]) -> list[list[dict]]:
    dated = sorted((m for m in evs if _when(m)), key=_when)
    parts: list[list[dict]] = []
    for m in dated:
        if parts and (_when(m) - _when(parts[-1][-1])).days <= PERSONNEL_MAX_GAP_DAYS:
            parts[-1].append(m)
        else:
            parts.append([m])
    return parts


def personnel_subject(summary: str, people: set[str]) -> str | None:
    """인사 사건이면 그 대상(지명자) 이름. 아니면 None."""
    if not summary or not PERSONNEL_ACT_RE.search(summary):
        return None
    hits = []
    for name in people:
        if len(name) < 2:
            continue
        start = 0
        while (i := summary.find(name, start)) >= 0:
            hits.append((i, name))
            start = i + len(name)
    for i, name in sorted(hits):
        # "한준호 의원, 행안부 장관 내정" — 호칭 뒤 쉼표는 같은 사람 이야기다
        rest = re.sub(r"^\s*(?:전\s*)?(?:의원|씨)\s*,", "", summary[i + len(name):])
        if rest.lstrip().startswith("대통령"):
            continue
        if _PERSONNEL_AFTER_NAME_RE.search(rest):
            return name
    for m in [*_NOMINEE_FALLBACK_RE.finditer(summary), *_NOMINEE_TITLED_RE.finditer(summary)]:
        name = m.group(1)
        if name not in _NOT_A_NAME and not _TITLE_END_RE.search(name):
            return name
    return None


_POST_RE = re.compile(r"(?:장관|청장|총리|위원장|처장)")
_POST_STOP = {"순방", "대통령", "임명", "재가", "후보", "신임", "차기", "공석", "공백"}
UNNAMED_ATTACH_DAYS = 2


def _post_tokens(summary: str) -> set[str]:
    """직함 앞의 부처 줄임말. "순방 중 행안·문체장관 임명 재가" → {행안, 문체}."""
    out: set[str] = set()
    for m in _POST_RE.finditer(summary):
        window = summary[max(0, m.start() - 8):m.start()]
        for t in re.findall(r"[가-힣]{2,}", window):
            t = t[:-1] if t.endswith("부") and len(t) > 2 else t
            if t not in _POST_STOP:
                out.add(t)
    return out


def _attach_unnamed(personnel_groups: list, events: list[dict], claimed: dict, people: set[str]) -> None:
    """이름 없이 직함만 쓴 인사 사건("행안·문체장관 임명 재가")을 그 무렵 같은 자리의 지명자 사안에 붙인다."""
    for e in events:
        summary = e.get("summary") or ""
        if e["id"] in claimed or not PERSONNEL_ACT_RE.search(summary) or personnel_subject(summary, people):
            continue
        tokens, w = _post_tokens(summary), _when(e)
        if not tokens or not w:
            continue
        best, best_n = None, 0
        for who, members in personnel_groups:
            near = [m for m in members if _when(m) and abs((_when(m) - w).days) <= UNNAMED_ATTACH_DAYS]
            if near and any(t in (m.get("summary") or "") for m in members for t in tokens) and len(near) > best_n:
                best, best_n = members, len(near)
        if best is not None:
            best.append(e)
            claimed[e["id"]] = "?"


def _regroup_personnel(groups: list[tuple[str, list[dict]]], events: list[dict],
                       people: set[str]) -> list[tuple[str, list[dict]]]:
    from datetime import timedelta
    by_subject: dict[str, list[dict]] = defaultdict(list)
    for e in events:
        who = personnel_subject(e.get("summary") or "", people)
        if who:
            by_subject[who].append(e)
    if not by_subject:
        return groups

    claimed: dict[str, str] = {}
    personnel_groups: list[tuple[str, list[dict]]] = []
    for who, evs in by_subject.items():
        for part in _split_personnel(evs):
            if len(part) < MIN_EVENTS:
                continue
            dates = [d for d in (_when(m) for m in part) if d]
            members = list(part)
            if dates:
                lo = min(dates) - timedelta(days=PERSONNEL_ACTOR_BEFORE_DAYS)
                hi = max(dates) + timedelta(days=PERSONNEL_ACTOR_AFTER_DAYS)
                ids = {m["id"] for m in members}
                for e in events:
                    w = _when(e)
                    if (e["id"] not in ids and e.get("actor_name") == who and w and lo <= w <= hi
                            and personnel_subject(e.get("summary") or "", people) in (None, who)):
                        members.append(e)
                        ids.add(e["id"])
            fresh = [m for m in members if m["id"] not in claimed]
            if len(fresh) < MIN_EVENTS:
                continue
            for m in fresh:
                claimed[m["id"]] = who
            personnel_groups.append((who, fresh))
    if not personnel_groups:
        return groups
    _attach_unnamed(personnel_groups, events, claimed, people)

    out: list[tuple[str, list[dict]]] = []
    for label, members in groups:
        rest = [m for m in members if m["id"] not in claimed]
        if len(rest) >= MIN_EVENTS:
            out.append((label, rest))
    return out + personnel_groups


# 이미 만들어진 사안끼리 합칠 때 필요한 공유 낱말 수 (인물 이름 포함)
MERGE_SHARED_TERMS = 2
# 두 사안의 기간이 이보다 벌어져 있으면 합치지 않는다.
# 낱말만 보면 "윤석열"을 공유한다는 이유로 이태원 참사(2022)와 비상계엄(2024)이
# 한 사안이 된다. 쪼개진 같은 사안은 늘 시간이 붙어 있다(김승원 조각들은 같은 달).
MERGE_MAX_GAP_DAYS = 180
# 공유 낱말이 하나뿐이어도 그 낱말이 양쪽 사건의 이 비율(%) 이상에 나오면 같은 사안의
# 조각으로 본다. 대신 기간이 더 붙어 있어야 한다.
ANCHOR_SHARE = 80
ANCHOR_MIN_LEN = 2
ANCHOR_MAX_GAP_DAYS = 60
# 그 낱말이 나오는 사건 중 이 비율 이상이 두 조각 안에 있어야 한다
ANCHOR_CONCENTRATION = 0.4


def _merge_overlapping(
    groups: list[tuple[str, list[dict]]],
    terms_by_event: dict[str, set[str]],
    people: set[str],
) -> list[tuple[str, list[dict]]]:
    """같은 사안이 쪼개진 것을 합친다.

    묶을 때는 인물 이름을 뺐지만(같은 정치인이 여러 사안에 나오므로), **이미 만들어진
    사안끼리 비교할 때는 넣는다.** 예: "김승원 법무부 자진" 과 "김승원 법무장관 자진" 은
    비인물 낱말을 하나만 공유해 따로 만들어졌는데, 김승원까지 보면 명백히 한 사안이다.
    이 단계는 전체 말뭉치로 번지지 않으므로 전이 폭발 위험이 없다.

    다만 조건이 둘 더 있다:
      - **인물 이름만으로는 합치지 않는다.** "이재명·이준석"을 공유한다는 이유로
        청년정책 전담조직과 중앙아시아 외교가 한 사안이 됐다.
      - **기간이 붙어 있어야 한다.** "윤석열"을 공유한다는 이유로 이태원 참사(2022)와
        비상계엄(2024)이 한 사안이 됐다. 쪼개진 같은 사안은 늘 시간이 붙어 있다.
    """
    def signature(members: list[dict]) -> set[str]:
        # 절반 이상의 사건에 나오는 낱말이 그 사안의 지문이다
        counts: dict[str, int] = defaultdict(int)
        for m in members:
            for t in terms_by_event.get(m["id"], ()):
                counts[t] += 1
        # 두 건짜리 조각에서 "한 건에만 나온 낱말"까지 지문으로 치면 "개선"·"사과" 하나로
        # 엉뚱한 조각이 붙는다. 최소 두 사건에 나와야 지문이다.
        need = max(2, len(members) // 2) if len(members) >= 2 else 1
        return {t for t, n in counts.items() if n >= need}

    def anchors(members: list[dict]) -> set[str]:
        # 거의 모든 사건(ANCHOR_SHARE 이상)에 나오는 비인물 낱말 = 그 사안의 이름
        counts: dict[str, int] = defaultdict(int)
        for m in members:
            for t in terms_by_event.get(m["id"], ()):
                counts[t] += 1
        need = max(2, -(-len(members) * ANCHOR_SHARE // 100))
        return {t for t, n in counts.items()
                if n >= need and t not in people and len(t) >= ANCHOR_MIN_LEN}

    df: dict[str, int] = defaultdict(int)
    for terms in terms_by_event.values():
        for t in terms:
            df[t] += 1

    def concentrated(term: str, a: list[dict], b: list[dict]) -> bool:
        # 그 낱말이 나오는 사건의 상당 부분이 이 두 조각 안에 있어야 한다.
        # "표명"·"개선"·"확보" 는 두 조각 모두에 나와도 말뭉치 곳곳에 흩어져 있다.
        inside = sum(1 for m in a + b if term in terms_by_event.get(m["id"], ()))
        return df[term] > 0 and inside / df[term] >= ANCHOR_CONCENTRATION

    def mergeable(a: list[dict], b: list[dict]) -> bool:
        gap = _time_gap_days(a, b)
        shared = signature(a) & signature(b)
        if len(shared) >= MERGE_SHARED_TERMS and (shared - people) and gap <= MERGE_MAX_GAP_DAYS:
            return True
        # 같은 이름을 단 사안 조각. "조희대" 한 낱말만 공유하지만 양쪽 사건 거의 전부에
        # 나온다 — 재제청·국감 출석·국정조사·탄핵이 한 사안의 국면들이다.
        if gap > ANCHOR_MAX_GAP_DAYS:
            return False
        return any(concentrated(t, a, b) for t in anchors(a) & anchors(b))

    items = [(label, list(members)) for label, members in groups]
    # 합친 결과가 또 다른 조각과 합쳐질 수 있으므로 더 합칠 것이 없을 때까지 돈다
    changed = True
    while changed:
        changed = False
        out: list[tuple[str, list[dict]]] = []
        for label, members in items:
            for i, (olabel, other) in enumerate(out):
                if mergeable(members, other):
                    out[i] = (olabel, other + members)
                    changed = True
                    break
            else:
                out.append((label, members))
        items = out
    return items


def _time_gap_days(a: list[dict], b: list[dict]) -> float:
    """두 사안의 기간 사이 거리. 겹치면 0."""
    da = sorted(d for d in (_when(m) for m in a) if d)
    db = sorted(d for d in (_when(m) for m in b) if d)
    if not da or not db:
        return 0.0
    if da[-1] >= db[0] and db[-1] >= da[0]:
        return 0.0
    return abs((db[0] - da[-1]).days if db[0] > da[-1] else (da[0] - db[-1]).days)


def _split_on_time_gap(members: list[dict]) -> list[list[dict]]:
    """시간이 크게 빈 지점에서 쪼갠다. 이어 주는 사건이 없으면 같은 사안이 아니다."""
    dated = [(_when(m), m) for m in members]
    dated = [(d, m) for d, m in dated if d]
    if len(dated) < 2:
        return [members]
    dated.sort(key=lambda dm: dm[0])

    chunks: list[list[dict]] = [[dated[0][1]]]
    for (prev_d, _), (cur_d, cur) in zip(dated, dated[1:]):
        if (cur_d - prev_d).days > MAX_SAGA_GAP_DAYS:
            chunks.append([cur])
        else:
            chunks[-1].append(cur)
    return chunks


def _when(event: dict):
    from datetime import datetime
    value = event.get("first_reported_at")
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def group_keywords(group: list[dict], events: list[dict], limit: int = 8) -> list[str]:
    """사안을 특정하는 키워드. 그룹 안에서 많이 겹치는 순."""
    terms_by_event = distinctive_terms(events)
    counts: dict[str, int] = defaultdict(int)
    for e in group:
        for t in terms_by_event.get(e["id"], ()):
            counts[t] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0])))
    return [t for t, n in ranked if n >= 2][:limit]
