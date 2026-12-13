"""수집 텍스트 정리 — 지우기만 하고 내용은 건드리지 않는다."""
from text_clean import clean_text, clean_title, normalize_url


def test_html_태그와_엔티티를_지운다():
    raw = '<p>국회가&nbsp;법안을 <b>통과</b>시켰다.</p><img src="x.jpg">'
    assert clean_text(raw) == "국회가 법안을 통과시켰다."


def test_이중_인코딩도_푼다():
    assert clean_text("A&amp;nbsp;B") == "A B"


def test_기자_이메일과_저작권_꼬리를_지운다():
    raw = "검찰이 기소했다. 홍길동 기자 hong@example.com ⓒ 한겨레 무단 전재 및 재배포 금지"
    out = clean_text(raw)
    assert "@" not in out
    assert "무단" not in out
    assert out.startswith("검찰이 기소했다.")


def test_통신사_머리를_지운다():
    assert clean_text("(서울=연합뉴스) 홍길동 기자 = 국회가 열렸다.") == "국회가 열렸다."


def test_빈_값():
    assert clean_text(None) == ""
    assert clean_title("") == ""


def test_제목_머리표():
    assert clean_title("[속보] 법원, 영장 발부") == "법원, 영장 발부"
    assert clean_title("[종합2보] 탄핵안 가결") == "탄핵안 가결"
    # [단독] 은 정보라 남긴다
    assert clean_title("[단독] 감사원 보고서 입수") == "[단독] 감사원 보고서 입수"


def test_url_추적_쿼리만_뗀다():
    url = "https://news.example.com/a?id=12&utm_source=rss&utm_medium=feed#top"
    assert normalize_url(url) == "https://news.example.com/a?id=12"
    assert normalize_url("https://x.kr/n/1") == "https://x.kr/n/1"
    assert normalize_url("") == ""
