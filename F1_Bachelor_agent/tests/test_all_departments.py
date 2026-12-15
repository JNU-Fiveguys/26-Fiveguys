"""전 학과 범용(요구사항정의서 전역 G7) — K2Web 이 아닌 학과 사이트 3종의 수집기, 홈페이지 목록 보충, 프로필 이름 ↔ 목록 이름 맞추기.
화면 모양은 2026-11-25 실측(홈페이지 136곳) 그대로, 내용은 줄였다."""
import json
from datetime import date

import pytest
from bs4 import BeautifulSoup

from bachelor import config as C
from bachelor import homepages, pipeline, service, sources_admin, store
from bachelor.sources import BOARD_KINDS, coursemos, directory_crawl, discover, gnuboard, xmboard
from bachelor.sources.base import FormatChanged, Post, SourceError, recent

from test_register_notify import P3

TODAY = date(2026, 11, 25)


class _Resp:
    def __init__(self, url, text):
        self.url, self.text = url, text


class Fake:
    """주소 → 화면. 값이 Exception 이면 던진다(로그인 게시판)."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url, **kw):
        self.calls.append(url)
        if url not in self.pages:
            raise AssertionError(f"예상 못 한 요청: {url}")
        v = self.pages[url]
        if isinstance(v, Exception):
            raise v
        return _Resp(url, v)

    def soup(self, url):
        return BeautifulSoup(self.get(url).text, "lxml")


# ── 그누보드 (건축디자인학과) ─────────────────────────────────

GNU_HOME = '<a href="https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=portfolio">more +</a>' \
           '<a href="https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice">+</a><a href="/notice">공지사항</a>'
GNU_LIST = """<div id="bo_list" class="notice"><table><tbody>
<tr class="bo_notice"><td class="td_subject"><div class="bo_tit"><a href="https://adcnu.jnu.ac.kr/notice/90">[필독] 졸업 설계 제출 안내</a></div></td>
    <td class="td_datetime">26-11-02</td></tr>
<tr class=" "><td class="td_subject"><div class="bo_tit"><a href="https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice&wr_id=103">
    2027학년도 전기 일반대학원 신입생 모집을 위한 자료 등재</a></div></td><td class="td_datetime">26-10-22</td></tr>
<tr class=" "><td class="td_subject"><div class="bo_tit"><a href="https://adcnu.jnu.ac.kr/notice/73">2026학년도 1학기 수강신청(신입생 기준)</a></div></td>
    <td class="td_datetime">26-01-30</td></tr>
</tbody></table></div>"""
GNU_VIEW = """<article id="bo_v"><h2 id="bo_v_title"><span class="bo_v_tit">[필독] 졸업 설계 제출 안내</span></h2>
<section id="bo_v_info"><strong class="if_date">26-11-02 09:10</strong></section>
<section id="bo_v_file"><a href="https://adcnu.jnu.ac.kr/bbs/download.php?bo_table=notice&wr_id=90&no=0">제출 양식.hwp</a></section>
<div id="bo_v_con"><p>제출 기한: 2026. 12. 4.(금) 17:00까지</p></div></article>"""


def test_gnuboard():
    first = _Resp("https://adcnu.jnu.ac.kr/", GNU_HOME)
    b = gnuboard.discover(first, None)
    assert (b["kind"], b["table"], b["boardUrl"]) == ("gnuboard", "notice", "https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice")
    http = Fake({"https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice&page=1": GNU_LIST, "https://adcnu.jnu.ac.kr/notice/90": GNU_VIEW})
    posts = gnuboard.list_posts(b, http, 1)
    assert [(p.post_id, p.posted_at, p.pinned) for p in posts] == [("90", "2026-11-02", True), ("103", "2026-10-22", False),
                                                                   ("73", "2026-01-30", False)]
    picked = gnuboard.select(posts, b)
    assert [p.post_id for p in recent(picked, today=TODAY)] == ["90"]          # 대학원 모집은 학사 글이 아니고, 1월 글은 오래됐다
    p = gnuboard.fetch_detail(posts[0], http, b)
    assert p.posted_at == "2026-11-02" and "제출 기한" in p.body and p.attachments[0]["name"] == "제출 양식.hwp"
    assert gnuboard.discover(_Resp("https://x.jnu.ac.kr/", "<p>게시판 없음</p>"), None) is None


# ── coursemos (자율전공학부(1년) = 교육혁신본부 사이트의 학부 공지) ───────────

CM_HOME = '<a href="https://ile.jnu.ac.kr/ko/community/notice">공지사항</a><a href="https://ile.jnu.ac.kr/ko/division/notice">학부 공지사항</a>'
CM_LIST = """<ul data-role="table" class="black">
<li class="tbody notice"><span class="title"><a href="/ko/division/notice/view/10402?p=1">[학사] 출석인정(공결) 신청 안내</a></span>
    <span class="name">홍길동</span><time datetime="2026-03-13T10:00:00+09:00">2026-03-13</time></li>
<li class="tbody"><span class="title"><a href="/ko/division/notice/view/11011?p=1">[학사] 2026학년도 2학기 2차 폐강 교과목 및 수강정정 안내</a></span>
    <span class="name">홍길동</span><time datetime="2026-09-15T10:00:00+09:00">2026-09-15</time></li>
<li class="tbody"><span class="title"><a href="/ko/division/notice/view/11020?p=1">[비교과] 글쓰기 특강 안내</a></span>
    <time datetime="2026-09-20T10:00:00+09:00">2026-09-20</time></li></ul>"""


def test_coursemos():
    first = _Resp("https://ile.jnu.ac.kr/", CM_HOME)
    http = Fake({"https://ile.jnu.ac.kr/ko/division/notice": CM_LIST, "https://ile.jnu.ac.kr/ko/division/notice?p=1": CM_LIST})
    b = coursemos.discover(first, http)                                    # '학부 공지' 가 일반 '공지사항' 보다 먼저
    assert (b["kind"], b["path"], b["boardLabel"]) == ("coursemos", "/ko/division/notice", "학부 공지사항")
    posts = coursemos.list_posts(b, http, 1)
    assert [(p.post_id, p.posted_at, p.pinned) for p in posts][:2] == [("10402", "2026-03-13", True), ("11011", "2026-09-15", False)]
    assert posts[1].url == "https://ile.jnu.ac.kr/ko/division/notice/view/11011"
    assert [p.post_id for p in recent(coursemos.select(posts, b), today=TODAY)] == ["11011"]    # '[학사]' 말머리로 고르고, 3월 글은 오래됐다


# ── 의과대학 (자체 CMS — 목록은 스크립트가 불러온다) ────────────────

XM_HOME = """<ul><li><a href="/page/?mn=1">대학소식</a><ul><li><a href="/page/?mn=2">공지사항</a><ul>
<li><a href="/board/?board=xm_21&site=medicine_jnu&mn=342">학생</a></li>
<li><a href="/board/?board=xm_22&site=medicine_jnu&mn=343">대학일반</a></li>
<li><a href="/board/?board=xm_16&site=medicine_jnu&mn=344">대학원</a></li></ul></li></ul></li>
<li><a href="/page/?mn=3">대학</a><ul><li><a href="/board/?board=xm_12&site=medicine_jnu&mn=254">학사일정</a></li></ul></li></ul>"""
XM_LIST = """<table><tbody><tr><td class="t_num">20</td><td class="txt_l t_title">
<a href="/board/?board=xm_22&site=medicine_jnu&mn=343&page=1&type=view&post_idx=23897">2026학년도 2학기 의학과 수강신청 안내</a></td>
<td class="t_user">학생담당</td><td class="t_date">2026-11-03</td></tr></tbody></table>"""
XM_CAL = """<textarea class="schedule_calendar_data" hidden>[
{"date":"2026-12-15","title":"(~12. 21.) 2026학년도 제2학기 6년제 1·2학년 기말시험","href":"/board/?board=xm_12"},
{"date":"2026-12-28","title":"(~1. 8.) 동계 임상실습","href":"/x"},
{"date":"2026-11-26","title":"2026학년도 2차 임상의학종합평가","href":"/x"}]</textarea>"""


def test_xmboard_discover_skips_login_board_and_reads_calendar():
    base = "https://medicine.jnu.ac.kr"
    q = lambda b, mn: f"board={b}&site=medicine_jnu&mn={mn}"           # noqa: E731
    http = Fake({
        f"{base}/board/?{q('xm_21', 342)}": "<div id='board_wrap'></div>",
        f"{base}/board/lists/?{q('xm_21', 342)}": SourceError("게시판 접근권한이 존재하지 않습니다."),      # 로그인해야 열리는 '학생' 게시판
        f"{base}/board/?{q('xm_22', 343)}": "<div id='board_wrap'></div>",
        f"{base}/board/lists/?{q('xm_22', 343)}": XM_LIST,
        f"{base}/board/lists/?{q('xm_22', 343)}&page=1": XM_LIST,
        f"{base}/board/?{q('xm_12', 254)}": "<div id='board_wrap'></div>",
        f"{base}/board/lists/?{q('xm_12', 254)}": XM_CAL,
    })
    b = xmboard.discover(_Resp(f"{base}/", XM_HOME), http)
    assert (b["kind"], b["board"], b["boardLabel"], b["calendar"]) == ("xmboard", "xm_22", "공지사항 › 대학일반",
                                                                      {"board": "xm_12", "mn": "254"})
    [p] = xmboard.list_posts(b, http, 1)
    assert (p.post_id, p.posted_at, p.writer) == ("23897", "2026-11-03", "학생담당") and "type=view&post_idx=23897" in p.url
    rows = xmboard.calendar_rows(b, http)
    assert rows == [{"start": "2026-12-15", "end": "2026-12-21", "title": "2026학년도 제2학기 6년제 1·2학년 기말시험"},
                    {"start": "2026-12-28", "end": "2027-01-08", "title": "동계 임상실습"},              # 해를 넘긴다
                    {"start": "2026-11-26", "end": "2026-11-26", "title": "2026학년도 2차 임상의학종합평가"}]
    # 화면의 '접근 권한 없음' 조각은 SourceError
    with pytest.raises(SourceError):
        xmboard._fragment(b, Fake({f"{base}/board/lists/?{q('xm_22', 343)}":
                                   "<html><head><title>Message</title></head><script>alert('잘못된 접근입니다.');</script>"}), "lists")


def test_calendar_rows_become_events(db, monkeypatch):
    rows = [{"start": "2026-12-15", "end": "2026-12-21", "title": "2026학년도 제2학기 6년제 1·2학년 기말시험"},
            {"start": "2026-12-07", "end": "2026-12-10", "title": "2026학년도 제2학기 의학과2학년 기말시험"}]
    monkeypatch.setattr(pipeline.xmboard, "calendar_rows", lambda cfg, http: rows)
    cfg = {"key": "my_college", "base": "https://medicine.jnu.ac.kr", "site": "medicine_jnu", "board": "xm_22", "mn": "343",
           "calendar": {"board": "xm_12", "mn": "254"}}
    st = pipeline.run_board_calendar(cfg, None, False, "의과대학")
    assert st["new"] == 2
    med2 = {"grade": 2, "enrollment": "재학", "college": "의과대학", "department": "의학과"}
    got = {e["title"]: e for e in service.list_events(db, med2)}
    a, b = got["2026학년도 제2학기 6년제 1·2학년 기말시험"], got["2026학년도 제2학기 의학과2학년 기말시험"]
    assert a["type"] == "exam" and a["audience"]["grades"] == [1, 2] and a["audience"]["colleges"] == ["의과대학"]
    assert b["audience"]["departments"] == ["의학과"] and b["appliesToMe"] is True and b["status"] == "auto"
    assert all(e["appliesToMe"] is False for e in service.list_events(db, P3))        # 다른 단과대학 학생에게는 해당 없음
    assert pipeline.run_board_calendar(cfg, None, False, "의과대학")["same"] == 2     # 다시 받아도 같은 일정


# ── 사이트 종류 가리기 ─────────────────────────────────────

def test_discover_dispatches_by_site_kind():
    assert set(BOARD_KINDS) == {"jnu_board", "k2web", "gnuboard", "coursemos", "xmboard"}
    assert discover.discover("https://adcnu.jnu.ac.kr", Fake({"https://adcnu.jnu.ac.kr": GNU_HOME}))["kind"] == "gnuboard"
    with pytest.raises(FormatChanged):
        discover.discover("https://oce.jnu.ac.kr", Fake({"https://oce.jnu.ac.kr": "<title>관리모드</title><p>알림메세지</p>"}))
    k2 = {"kind": "k2web", "base": "https://a.jnu.ac.kr", "site": "a", "board": "64", "category": "236", "boardUrl": "u"}
    assert pipeline._identity(k2) == "https://a.jnu.ac.kr|a|64|236"       # 예전 형식 그대로 — 판을 올려도 같은 게시판이면 일정을 정리하지 않는다
    assert pipeline._identity({"kind": "gnuboard", "boardUrl": "https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice"}) \
        == "gnuboard|https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice|"
    old = {"via": "auto", "homepage": "h", "boardUrl": "u", "discoveredAt": "2099-01-01T00:00:00"}
    assert pipeline._fresh(old, "h") is False and pipeline._fresh({**old, "finder": pipeline.FINDER_VERSION}, "h") is True


def test_recent_drops_old_pinned_posts():
    posts = [Post("1", "2020학년도 졸업자격 기준", "u", posted_at="2020-02-04", pinned=True),
             Post("2", "수강신청 안내", "u", posted_at="2026-11-01"), Post("3", "게시일 모름", "u")]
    assert [p.post_id for p in recent(posts, today=TODAY)] == ["2", "3"]


# ── 홈페이지 목록 보충 ─────────────────────────────────────

COLLEGE_HOME = """<nav><a href="/yc/10/subview.do">대학소개</a><a href="/yc/11/subview.do">학사안내</a><a href="/yc/12/subview.do">공지</a>
<a href="https://japan.jnu.ac.kr/japan/index.do">· 일본학전공</a>
<a href="https://inter.jnu.ac.kr/inter/index.do">국제학부</a>
<a href="/yc/2200/subview.do">해양토목공학과</a><a href="/yc/8824/subview.do">문헌정보학과</a>
<a href="https://www.jnu.ac.kr/">전남대학교</a></nav>"""
ALIVE = '<a href="/s/1/subview.do">소개</a><a href="/s/2/subview.do">교육</a><a href="/s/3/subview.do">공지</a>'


def test_directory_supplement_from_college_site():
    colleges = [{"name": "문화사회과학대학(여수)", "homepage": "https://yc.jnu.ac.kr", "departments": [
        {"name": "일본학전공", "homepage": None}, {"name": "해양토목공학과", "homepage": None},
        {"name": "문헌정보학과", "homepage": None}, {"name": "물류교통학과", "homepage": "https://logistics.jnu.ac.kr"}]}]
    http = Fake({
        "https://yc.jnu.ac.kr": COLLEGE_HOME,
        "https://japan.jnu.ac.kr": ALIVE,
        "https://yc.jnu.ac.kr/yc/2200/subview.do": '<div class="contents"><a href="http://oce.jnu.ac.kr/">홈페이지 바로가기</a></div>',
        "https://oce.jnu.ac.kr": "<title>관리모드</title><p>알림메세지</p>",                    # 닫힌 사이트
        "https://yc.jnu.ac.kr/yc/8824/subview.do": '<div class="contents"><a href="https://list.jnu.ac.kr/sites/list/index.do">홈페이지 바로가기</a></div>',
        "https://list.jnu.ac.kr": ALIVE,
    })
    assert directory_crawl.supplement(colleges, http, log=lambda s: None) == 2
    d = {x["name"]: x for x in colleges[0]["departments"]}
    assert d["일본학전공"]["homepage"] == "https://japan.jnu.ac.kr" and d["일본학전공"]["via"] == "college-site"
    assert d["문헌정보학과"]["homepage"] == "https://list.jnu.ac.kr"
    assert d["해양토목공학과"]["homepage"] is None and d["해양토목공학과"]["closed"] == "https://oce.jnu.ac.kr"
    assert d["국제학부"]["homepage"] == "https://inter.jnu.ac.kr"                  # 안내 표에 없던 학부도 덧붙인다
    assert "전남대학교" not in d


def test_bundled_directory_covers_every_listed_department():
    """넣어 둔 목록(2026-11-25 갱신) — 단과대학 19곳 전부, 학부(과)는 사이트가 닫힌 1곳만 빼고 홈페이지가 있다."""
    d = json.loads(C.BUNDLED_DIRECTORY.read_text(encoding="utf-8"))
    assert len(d["colleges"]) == 19 and all(c.get("homepage") for c in d["colleges"])
    missing = [(c["name"], x["name"]) for c in d["colleges"] for x in c["departments"] if not x.get("homepage")]
    assert missing == [("공학대학(여수)", "해양토목공학과")]
    assert sum(len(c["departments"]) for c in d["colleges"]) >= 126


# ── 프로필 이름 ↔ 목록 이름 ─────────────────────────────────

DIRECTORY = {"updatedAt": "2026-11-25T10:00:00", "colleges": [
    {"name": "공학대학(여수)", "homepage": "https://engc.jnu.ac.kr", "departments": [
        {"name": "전기컴퓨터공학부", "homepage": "https://eec.jnu.ac.kr"},
        {"name": "의공학부", "homepage": "https://bme.jnu.ac.kr"},
        {"name": "조기취업형 계약학과", "homepage": "https://smartplant.jnu.ac.kr"}]},
    {"name": "AI융합대학", "homepage": "https://cvg.jnu.ac.kr", "departments": [
        {"name": "융합전공", "homepage": "https://cvg.jnu.ac.kr"},
        {"name": "미래모빌리티학과", "homepage": "https://mobility.jnu.ac.kr"}]},
    {"name": "사회과학대학", "homepage": "https://socsci.jnu.ac.kr", "departments": [
        {"name": "행정학과", "homepage": "https://jnupa.jnu.ac.kr"}]},
    {"name": "간호대학", "homepage": "https://nursing.jnu.ac.kr", "departments": [
        {"name": "간호학과", "homepage": "https://nursing.jnu.ac.kr"}]},
    {"name": "자율전공학부", "homepage": "https://ile.jnu.ac.kr", "departments": [
        {"name": "자율전공학부(1년)", "homepage": "https://ile.jnu.ac.kr"},
        {"name": "자율전공학부(4년)", "homepage": "https://sdis.jnu.ac.kr"}]},
    {"name": "창의융합학부(여수)", "homepage": "https://fcc.jnu.ac.kr", "departments": []},
    {"name": "문화사회과학대학(여수)", "homepage": "https://yculture.jnu.ac.kr", "departments": [
        {"name": "국제학부", "homepage": "https://inter.jnu.ac.kr"},
        {"name": "일본학전공", "homepage": "https://japan.jnu.ac.kr"}]},
]}
MASTER = {"colleges": [{"name": "공학대학", "departments": [
    {"name": "전기컴퓨터공학부", "majors": [{"name": "전기및반도체공학전공"}, {"name": "컴퓨터공학전공"}]},
    {"name": "전기및반도체공학과", "majors": []},
    {"name": "의공학부", "majors": [{"name": "디지털헬스케어전공"}, {"name": "바이오헬스케어전공"}]},
    {"name": "헬스케어메디컬공학부", "majors": [{"name": "디지털헬스케어전공"}, {"name": "바이오헬스케어전공"}]},
    {"name": "냉동공학과", "majors": []}]}]}


@pytest.fixture()
def directory(tmp_path, monkeypatch):
    C.LOCAL_DIRECTORY.parent.mkdir(parents=True, exist_ok=True)
    C.LOCAL_DIRECTORY.write_text(json.dumps(DIRECTORY, ensure_ascii=False), encoding="utf-8")
    master = tmp_path / "c2" / "master"
    master.mkdir(parents=True)
    (master / "departments.json").write_text(json.dumps(MASTER, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(homepages, "C2_DIR", tmp_path / "c2")
    monkeypatch.setenv("C2_DATA_DIR", str(tmp_path / "no-data"))
    homepages._cache.update(path=None, mtime=None, data=None)
    homepages._side.clear()
    yield
    C.LOCAL_DIRECTORY.unlink(missing_ok=True)
    homepages._cache.update(path=None, mtime=None, data=None)
    homepages._side.clear()


def test_names_that_differ_from_the_directory(directory):
    def dept(college, department, major=None):
        r = homepages.resolve("dept", {"college": college, "department": department, "major": major})
        return r["listedAs"] if r["status"] == "ok" else r["status"]

    # 학과 마스터를 다리로 — 내 학과 이름이 목록에 있는 학부의 전공 이름과 같다
    assert dept("공학대학", "전기및반도체공학과") == "전기컴퓨터공학부"
    # 이름이 바뀐 학부 — 딸린 전공이 같다
    assert dept("공학대학", "헬스케어메디컬공학부", "디지털헬스케어전공") == "의공학부"
    # 한 사이트를 같이 쓰는 학과 (directory/aliases.json)
    assert dept("공학대학", "스마트ICT융합공학과") == "조기취업형 계약학과"
    assert dept("AI융합대학", "지능형모빌리티융합학과") == "미래모빌리티학과"
    # ○○융합전공 → 그 단과대학의 '융합전공', 그 줄이 없으면 단과대학 홈페이지
    assert dept("AI융합대학", "IoT인공지능융합전공") == "융합전공"
    assert homepages.resolve("dept", {"college": "사회과학대학", "department": "미래공공인재융합전공"})["homepage"] == "https://socsci.jnu.ac.kr"
    # 없어진 학과는 억지로 맞추지 않는다 → 화면에서 게시판을 직접 지정
    assert dept("공학대학", "냉동공학과") == "not_found"
    # 다른 단과대학의 융합전공으로 보내지 않는다
    assert dept("광주전남지역혁신", "해상풍력융합전공") == "not_found"


def test_major_with_its_own_homepage_and_self_designed_division(directory):
    def home(college, department, major=None):
        return homepages.resolve("dept", {"college": college, "department": department, "major": major})["homepage"]

    # 전공이 홈페이지를 따로 가진 곳 — 학부 사이트(국제학부)보다 전공 사이트가 내 공지다. 전공이 목록에 없으면 학부로
    assert home("문화사회과학대학", "국제학부", "일본학전공") == "https://japan.jnu.ac.kr"
    assert home("문화사회과학대학", "국제학부", "한중문화학전공") == "https://inter.jnu.ac.kr"
    assert home("문화사회과학대학", "국제학부") == "https://inter.jnu.ac.kr"
    # 자율전공학부 — 괄호까지 같은 이름이 먼저(1년 과정), 그냥 '자율전공학부'(자기설계전공)는 4년 과정 사이트
    assert home("직할학부", "자율전공학부(1년)") == "https://ile.jnu.ac.kr"
    assert home("직할학부", "자율전공학부", "자율전공학부(1년)") == "https://ile.jnu.ac.kr"
    assert home("직할학부", "자율전공학부", "자율전공학부(4년)") == "https://sdis.jnu.ac.kr"
    assert home("직할학부", "자율전공학부", "자율전공학부(문화와경영)") == "https://sdis.jnu.ac.kr"
    assert home("자율전공학부", "자율전공학부") == "https://sdis.jnu.ac.kr"


def test_college_source_is_skipped_when_it_is_the_department_site(directory):
    def college(c, d=None, major=None):
        r = homepages.resolve("college", {"college": c, "department": d, "major": major})
        return r["status"], r["homepage"]

    # 단과대학 홈페이지가 곧 학부 홈페이지 — ④ 가 읽으므로 ③ 은 읽지 않는다(같은 글을 두 번 받지 않게)
    assert college("간호대학", "간호학과") == ("same_as_dept", "https://nursing.jnu.ac.kr")
    assert college("AI융합대학", "IoT인공지능융합전공") == ("same_as_dept", "https://cvg.jnu.ac.kr")
    # 단과대학에 속하지 않는 학부 — '홈페이지 못 찾음'이 아니다
    assert college("직할학부", "창의융합학부") == ("same_as_dept", "https://fcc.jnu.ac.kr")
    assert college("직할학부", "자율전공학부", "자율전공학부(문화와경영)") == ("same_as_dept", "https://sdis.jnu.ac.kr")
    # 보통은 단과대학과 학부가 다른 사이트 · 학과를 아직 안 골랐거나 학과를 못 찾아도 단과대학은 읽는다
    assert college("AI융합대학", "미래모빌리티학과") == ("ok", "https://cvg.jnu.ac.kr")
    assert college("간호대학") == ("ok", "https://nursing.jnu.ac.kr")
    assert college("공학대학", "냉동공학과") == ("ok", "https://engc.jnu.ac.kr")
    assert college("직할학부", "없는학부") == ("not_found", None)


def test_same_site_college_source_retires_its_old_items(db, directory, monkeypatch):
    nurse = {"grade": 2, "enrollment": "재학", "college": "간호대학", "department": "간호학과"}
    monkeypatch.setattr(pipeline, "load_local_profile", lambda: nurse)
    from bachelor.register import register
    from bachelor.sources.base import SameAsDept
    from test_register_notify import cand
    # 예전 판은 ③·④ 가 같은 게시판을 따로 읽었다 — 이미지 공지 하나가 '날짜 미확인' 두 장이 됐다
    for key in ("my_college", "my_dept"):
        ph = cand("2학기 임상실습 안내", None, conf=0.2, post="77")
        ph.posted_at, ph.flags = "2026-11-20", ["needs_ocr"]
        register(db, key, [ph], post_id="77")
    store.set_runtime(db, "my_college", {"identity": "https://nursing.jnu.ac.kr|nursing|10|", "homepage": "https://nursing.jnu.ac.kr",
                                         "boardUrl": "https://nursing.jnu.ac.kr/bbs/nursing/10/artclList.do", "via": "auto"})
    db.commit()
    assert service.review_count(service.list_events(db, nurse), TODAY) == 2
    cfg = store.source_config(store.get_source(db, "my_college"))
    with pytest.raises(SameAsDept):
        pipeline.run_profile_board(cfg, None, False, 1)
    events = service.list_events(db, nurse)
    assert [s["key"] for e in events for s in e["sources"]] == ["my_dept"] and service.review_count(events, TODAY) == 1
    row = sources_admin.get_row(db, "my_college", nurse)
    assert row["resolve"] == "same_as_dept" and row["board"] is None and row["stale"] is False
    assert SameAsDept.result == "same_as_dept"            # pipeline.run 은 이 결과를 실패로 세지 않는다
