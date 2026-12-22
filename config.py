"""민낯 크롤러 설정 v1.1"""
import os
import re
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

# 공공데이터포털 API 키
DATA_GO_KR_API_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")

# 열린국회정보 인증키 (open.assembly.go.kr — 공공데이터포털 키와 별개)
# 없으면 sample key로 동작하며 pSize가 5건으로 고정된다
ASSEMBLY_API_KEY = os.environ.get("ASSEMBLY_API_KEY", "")

# 네이버 검색 API
NAVER_CLIENT_ID = os.environ.get("NAVER_CLIENT_ID", "")
NAVER_CLIENT_SECRET = os.environ.get("NAVER_CLIENT_SECRET", "")

# 임베딩 — 로컬 모델(fastembed). 2026-12-14 OpenAI text-embedding-3-small 에서 교체.
# 옛 OpenAI 벡터는 issue_clusters.embedding 에 그대로 남아 있고, 새 벡터는
# embedding_local 에 쓴다. 두 벡터는 서로 비교할 수 없다 — 섞어 쓰지 않는다.
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
EMBEDDING_PREFIX = ""
EMBEDDING_DIMENSIONS = 768
EMBEDDING_COLUMN = "embedding_local"

# Event 매칭 임계값
# 2026-09-19 실측으로 0.85 → 0.78. 한국어 요약은 거의 같은 문장도 0.77 대에 머문다:
#   "김승원 법무장관 후보자 자진 사퇴" ↔ "김승원 법무부 장관 후보자 자진 사퇴"  0.774
#   "대장동 개발 특혜 배임 기소"      ↔ "성남 대장동 도시개발사업 특혜 배임 기소" 0.707
# 0.85 에서는 이런 것들이 회색지대로 떨어져 Stage 3(LLM) 비용을 쓰고, 그마저 실패하면
# 중복 사건이 된다. 실제로 사안 발견 단계에서 "2건짜리 사안"의 상당수가 서로 중복이었다.
# 국면을 잇는 일은 사안(storyline) 계층이 하므로, 사건 단위는 더 과감히 합쳐도 된다.
# 2026-12-14: 임베딩을 OpenAI 에서 로컬 mpnet(768차원)으로 바꾸며 다시 쟀다.
# 기존 사건 쌍 표본 (embedding_eval.py, 실행 49221144717):
#   어려운 쌍 300 (같은 사건 49)  AUC 0.942 (OpenAI 0.887) · 정밀도 0.95 지점 0.888
#   무작위 쌍 400 (같은 사건 17)  AUC 0.976 · 정밀도 0.95 지점 0.866
#   같은 사건 최저 0.582, 다른 사건 p50 0.44~0.52 · p95 0.67~0.78
# mpnet 은 바닥 유사도가 OpenAI 보다 훨씬 높아서 예전 숫자를 그대로 쓰면 다 합쳐진다.
EVENT_MATCH_THRESHOLD = 0.88    # 이상이면 같은 사건 확정 (mpnet 기준)
#
# 2026-09-25: 임베딩 기준을 LLM 요약에서 **원문**으로 바꾸면서 다시 실측했다.
# 기사 90건·쌍 2,509개.
#
#                  평균     중앙     p90     p99
#   요약 기준      0.334   0.321   0.458   0.739
#   원문 기준      0.377   0.368   0.512   0.733
#
# 원문에는 매체 상투어(기자명·지역 표기·"…라고 말했다")가 섞여 바닥 유사도가
# 통째로 +0.043 올라간다. MATCH 는 같은 병합률을 내는 지점이 0.786 이라 0.78 을
# 그대로 두고, REJECT 만 올린다. 안 올리면 "다른 사건 확정"이 줄어 회색지대가
# 넓어지고 Stage 3(LLM) 호출이 는다.
#
# 순위 상관 0.827, 판정이 뒤집히는 쌍은 2,509 중 10건(0.40%)이다. 그중 5건은
# 원문 쪽이 **현행의 오분리를 고친 것**이다 — 같은 트럼프 회담을 0.555 로,
# 같은 멕시코 순방을 0.690 으로 갈라놓고 있었다.
EVENT_REJECT_THRESHOLD = 0.55   # 이하이면 다른 사건 확정 (mpnet 기준 — 같은 사건 최저 0.582 아래)
EVENT_ACTIVE_DAYS = 7           # active event 윈도우
EVENT_HIGH_IMPACT_COVERAGE = 10  # 이상이면 Sonnet 사용

# ── 카테고리 v1.1 ──

# 점수 카테고리 (공식 처분만)
SCORED_CATEGORIES = [
    "criminal_conviction",  # 형사 유죄 (단계별)
    "civil_judgment",       # 민사 패소
    "ethics_violation",     # 윤리위·선관위 처분
    "factcheck_false",      # IFCN false 판정
    "self_admission",       # 본인 시인·사과
    "official_misconduct",  # 감사원·국정감사 적발
]

# Archive 카테고리 (점수 X)
ARCHIVE_CATEGORIES = [
    "controversial_statement",  # 막말·논란 발언
    "policy_record",            # 정책 기록
    "attendance_record",        # 출석 기록
    "media_coverage",           # 보도 모음
    "politician_sns",           # 본인 SNS
    "social_controversy",       # 사회 이슈 → 정치권 확산
]

# 입법 기록 (점수 X)
BILL_CATEGORIES = [
    "bill_proposed", "bill_committee", "bill_plenary",
    "bill_promulgated", "bill_enforced",
]

ALL_CATEGORIES = SCORED_CATEGORIES + ARCHIVE_CATEGORIES + BILL_CATEGORIES

# ── 형사 단계 가중치 ──
# ── 제도적 결정 단계 ──
# criminal_stage 는 형사 절차만 담는다. 국회 탄핵소추·헌재 인용은 형사 절차가 아니라
# 담을 어휘가 없었고, 분류기가 억지로 형사 단계를 골라 "헌재 전원일치 파면"이
# criminal_stage=indicted 로 저장됐다(= 확정된 결정이 '혐의'로 표시됐다).
INSTITUTIONAL_STAGES = [
    "impeachment_proposed",   # 탄핵소추안 발의
    "impeachment_passed",     # 국회 가결 → 직무정지
    "impeachment_upheld",     # 헌재 인용 → 파면 (종국)
    "impeachment_rejected",   # 헌재 기각·각하 (종국)
    "censure_passed",         # 해임건의안 가결
    "inquiry_launched",       # 국정조사·특검 발동
]

CRIMINAL_STAGE_WEIGHT = {
    "investigation": 0,
    "indicted": 2,
    "suspended_indictment": 1.5,
    "guilty_1st": 4,
    "guilty_2nd": 6,
    "confirmed": 10,
    "pardoned": 10,
    "not_guilty": 0,
    "no_charges": 0,
    "dismissed": 0,
}

# ── 직책 가중치 ──
# sync_politicians.GOVERNMENT_OFFICIALS 가 넣는 직책 문자열이 전부 여기 있어야 한다.
# 빠지면 조용히 기본값 0.8 로 떨어져, 전직 대통령과 초선 의원이 같은 무게가 된다.
# 현직 대통령. 기사가 "이 대통령"·"李대통령" 처럼 성으로만 부를 때 모델이 이 이름으로
# 풀도록 프롬프트에 넣는다. 정권이 바뀌면 여기와 politicians.position 을 같이 고친다.
CURRENT_PRESIDENT = "이재명"

POSITION_WEIGHT = {
    "대통령": 1.2,
    "총리": 1.0,
    "대표": 1.0,
    "원내대표": 1.0,
    "전 대통령": 0.9,
    "전 총리": 0.9,
    "전 대표": 0.9,
    "장관": 0.8,
    "의원": 0.8,
    "시장": 0.8,
    "서울시장": 0.8,
    "대구시장": 0.8,
    "도지사": 0.8,
    "후보": 0.5,
    "당직자": 0.5,
}

# ── 매체 진영 매핑 ──
MEDIA_LEAN = {
    "한겨레": "progressive",
    "경향신문": "progressive",
    "오마이뉴스": "progressive",
    "프레시안": "progressive",
    "민중의소리": "progressive",
    "KBS": "center",
    "MBC": "center",
    "SBS": "center",
    "연합뉴스": "center",
    "JTBC": "center",
    "YTN": "center",
    "뉴시스": "center",
    "한국일보": "center",
    "조선일보": "conservative",
    "중앙일보": "conservative",
    "동아일보": "conservative",
    "채널A": "conservative",
    "TV조선": "conservative",
    "문화일보": "conservative",
    "세계일보": "conservative",
}

# ── 매체 계열 (소유 관계) ──
#
# 같은 계열 매체는 **독립된 출처가 아니다.** 조선일보와 TV조선이 같은 사건을
# 보도했다고 두 곳이 확인한 게 아니다.
#
# ⚠️ 이건 **정치 판단이 아니라 공개된 소유 사실**이다. 진영 분류(MEDIA_LEAN)와
#    성격이 다르다 — 진영은 우리가 "정하는" 것이고 계열은 "확인하는" 것이다.
#    2026-09-30 결정으로 점수에서 진영을 빼고 이것으로 독립성을 잰다.
#
# 목록에 없는 매체는 각자 독립으로 본다. 모르면 나누지 않는 쪽이 안전하다 —
# 잘못 묶으면 실제 교차검증을 깎아내린다.
MEDIA_GROUPS = {
    "조선일보": "조선", "TV조선": "조선",
    "중앙일보": "중앙", "JTBC": "중앙",
    "동아일보": "동아", "채널A": "동아",
    "연합뉴스": "연합", "연합뉴스TV": "연합",
    "매일경제": "매경", "MBN": "매경",
    "한국경제": "한경", "한국경제TV": "한경",
}


# ── 매체 도메인 → 매체명 ──
#
# 네이버 검색 API 는 원문 링크만 주고 매체명을 안 준다. 예전에는 도메인을 그대로
# source_name 에 넣었고(`www.ytn.co.kr`), MEDIA_LEAN 이 한글 매체명으로 조회하니
# **절대 안 맞았다.** 2026-09-30 실측: 진영 미상 168건 중 120건이 이 때문이다.
#
# 더 나쁜 건 중복이다. 경향·오마이·조선처럼 RSS 로도 받는 매체가 도메인으로 또
# 들어와 같은 매체를 둘로 세었다 — coverage_count 가 부풀고 교차검증이 왜곡된다.
#
# ⚠️ 여기 있는데 MEDIA_LEAN 에 없는 매체는 **진영이 unknown 으로 남는다.**
#    이름을 읽는 것과 진영을 정하는 것은 다른 일이다. 진영 분류는 편집 판단이라
#    사람이 정해야 한다 — 아래 "진영 미정" 묶음 참고.
MEDIA_DOMAINS = {
    # MEDIA_LEAN 에 등록된 매체
    "hani.co.kr": "한겨레",
    "khan.co.kr": "경향신문",
    "ohmynews.com": "오마이뉴스",
    "pressian.com": "프레시안",
    "vop.co.kr": "민중의소리",
    "kbs.co.kr": "KBS",
    "imbc.com": "MBC",
    "mbc.co.kr": "MBC",
    "sbs.co.kr": "SBS",
    "yna.co.kr": "연합뉴스",
    "yonhapnews.co.kr": "연합뉴스",
    "jtbc.co.kr": "JTBC",
    "jtbc.joins.com": "JTBC",
    "ytn.co.kr": "YTN",
    "newsis.com": "뉴시스",
    "hankookilbo.com": "한국일보",
    "chosun.com": "조선일보",
    "joongang.co.kr": "중앙일보",
    "joins.com": "중앙일보",
    "donga.com": "동아일보",
    "ichannela.com": "채널A",
    "tvchosun.com": "TV조선",
    "munhwa.com": "문화일보",
    "segye.com": "세계일보",

    # ── 진영 미정 ──
    # 이름은 읽되 MEDIA_LEAN 에 없어 진영은 unknown 이다. 다양도 계산에서 빠진다.
    # 넣을지는 편집 판단이므로 비워 둔다. 넣으려면 MEDIA_LEAN 에 추가한다.
    "news1.kr": "뉴스1",
    "newsis.co.kr": "뉴시스",
    "mt.co.kr": "머니투데이",
    "sedaily.com": "서울경제",
    "hankyung.com": "한국경제",
    "mk.co.kr": "매일경제",
    "sisain.co.kr": "시사IN",
    "nocutnews.co.kr": "노컷뉴스",
    "imaeil.com": "매일신문",
    "kookje.co.kr": "국제신문",
    "newdaily.co.kr": "뉴데일리",
    "breaknews.com": "브레이크뉴스",
    "pennmike.com": "펜앤드마이크",
    "wikitree.co.kr": "위키트리",
    "ikbc.co.kr": "kbc광주방송",
    "edaily.co.kr": "이데일리",
    "asiae.co.kr": "아시아경제",
    "fnnews.com": "파이낸셜뉴스",
    "seoul.co.kr": "서울신문",
    "kmib.co.kr": "국민일보",
    "hani.com": "한겨레",
}


def media_from_url(url: str) -> str:
    """원문 URL 에서 매체명을 읽는다. 모르면 도메인을 그대로 돌려준다.

    모르는 도메인을 버리지 않는다 — 버리면 무엇이 빠졌는지 알 수 없다.
    도메인이 그대로 남아 있으면 목록에 추가할 후보가 로그·DB 에 보인다.
    """
    if not url:
        return ""
    host = url.split("/")[2].lower() if "//" in url else url.lower()
    host = host.removeprefix("www.")
    for domain, name in MEDIA_DOMAINS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return host


# ── 입법 단계 키워드 ──
# 제목에서만 찾는다. 본문에는 다른 법안·탄핵안의 "본회의 통과", 시행령의 "시행" 같은 말이 섞여
# 발의·상정 기사가 '본회의 가결'·'법률 시행'으로 올라갔다 (2026-12-22 확인: 30일 bill_* 23건 중 11건).
LEGISLATIVE_STAGE_KEYWORDS = {
    "bill_enforced": ["시행", "발효", "효력 발생"],
    "bill_promulgated": ["공포", "관보 게재"],
    "bill_plenary": ["본회의 가결", "본회의 통과", "본회의 의결", "본회의서 가결", "본회의서 통과", "본회의서 의결",
                     "국회 통과", "국회 의결", "국회서 통과", "국회 가결"],
    "bill_committee": [],  # 아래 _COMMITTEE_RE 로 본다 (행안위·국토소위처럼 위원회 이름이 여러 가지다)
    "bill_proposed": ["발의", "법안 마련", "개정안", "제정안"],
}
# "행안위 통과", "법안소위 원안 의결" 처럼 위원회 이름 + (한 단어) + 통과·의결·가결
_COMMITTEE_RE = re.compile(r"(?:상임위|위원회|소위|[가-힣]{1,3}위)\s(?:[가-힣]{1,4}\s)?(?:통과|의결|가결)")
# 아직 안 된 일이라는 말 — 있으면 통과·공포·시행 단계로 올리지 않는다 ("본회의 의결 촉구", "시행 앞두고", "시행 유예")
_NOT_YET = ("촉구", "추진", "요구", "예정", "앞두고", "목표", "계획", "검토", "유예", "상정", "계류", "무산", "부결", "처리 밝혀", "반대", "반발")
# "시행" 이 법률 시행이 아닌 말 — 지우고 찾는다
_NOT_ENFORCED = ("시행령", "시행규칙", "시행세칙", "시행착오", "시행사", "시행 예정", "시행키로", "시행 방침")
# 법안 이야기라는 표시 — 없으면 단계 말이 있어도 법안 기사로 보지 않는다.
# "OO법"·"3법"은 잡고, 불법·위법·방법·법사위 같은 말은 잡지 않는다
_BILL_MARKER_RE = re.compile(r"개정안|제정안|법안|법률|조례|동의안|(?<![불위합편방탈적])법(?=[\s,·…'\"」』)]|$|이|을|은|도|과|와)")

# ── 금지 표현 (expression filter) ──
BANNED_EXPRESSIONS = [
    "부패한", "무능한", "악의적", "비열한", "사악한", "매국",
    "뇌물꾼", "거짓말쟁이", "범죄자", "악당",
]

# ── 신뢰도 게이트 HIGH 신호 키워드 ──
EVIDENCE_KEYWORDS = [
    "영상이 공개", "녹취록", "CCTV", "동영상", "영상 확인",
    "녹음 파일", "문자 메시지", "카톡", "SNS 캡처",
]


def detect_legislative_stage(title: str) -> str | None:
    """기사 제목에서 입법 단계를 결정론적으로 판정한다. 본문은 보지 않는다."""
    t = title or ""
    for w in _NOT_ENFORCED:
        t = t.replace(w, " ")
    if not _BILL_MARKER_RE.search(t):
        return None
    not_yet = any(w in t for w in _NOT_YET)
    for stage, keywords in LEGISLATIVE_STAGE_KEYWORDS.items():
        if not_yet and stage != "bill_proposed":
            continue
        if any(kw in t for kw in keywords) or (stage == "bill_committee" and _COMMITTEE_RE.search(t)):
            return stage
    return None