"""e클래스 수집기 — 저장된 SSO 세션으로 본인 수강 과목의 자료·공지·과제·마감 일정을 모은다. (F6-R01~R07)

**playwright · bs4 가 있는 python 으로 돈다** (앱 실행 파일 / 개발 venv). 직접 부르지 말고 runner(`python -m eclass sync`)를 거친다
— 잠금·실행 이력·재시도·원장 반영(reconcile)이 거기 있다.

- 브라우저를 띄우지 않고 HTTP 요청만 사용 (서버 부하 최소화)
- 요청 간격 config.REQUEST_INTERVAL, 동시성 1
- 다운로드 전에 확장자를 검사해 동영상 등은 요청 자체를 하지 않음
- 동영상(vod)은 재생 화면을 열지 않는다 — 과목 화면의 출석인정 마감 + 진도 현황의 진도율(시청 완료)만, 학생 글이 올라오는 게시판은 건드리지 않음
- 퀴즈는 마감 일시만 (문제·응시 여부는 저장하지 않는다, F6-R07)
- 세션이 만료되면 C3 의 reauthenticate(쿠키 복구 → 저장된 자격증명 무인 로그인)를 1회, 그래도 안 되면 EXIT_LOGIN
- 학생이 e클래스를 어느 언어로 쓰든 같은 결과 (F6-R08, 2026-12-03) — 수집 세션은 한국어(config.LANG), 제출·채점은 Moodle 상태
  클래스로(assignment_state), 완료 판정 done 은 여기서 정해 JSON 에 적는다(원장은 그것을 믿는다)

결과물 (data/ 아래):
  <과목>/<활동>/<파일>              강의자료 파일
  <과목>/게시판/<게시판>/<날짜>_<제목>.md   공지·자료실 글 (+첨부)
  <과목>/과제/<과제>.md              과제 설명·첨부·마감·제출상태
  deadlines.md / deadlines.json     마감 일정 (캘린더 + 과제 + 퀴즈, 날짜순)
  assignments.json                  과제 전체
  courses.json                      과목·활동 목록 (동영상 제목 포함)
  manifest.json                     내려받은 파일·글 목록
"""
from __future__ import annotations

import json
import hashlib
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from bs4 import BeautifulSoup, Comment

from . import config as C
from .atomic import write_text as atomic_write_text

MOD_RE = re.compile(r"/mod/([a-z0-9_]+)/view\.php\?id=(\d+)")
UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
# 날짜 — 수집 화면은 한국어로 고정하지만(config.LANG), 과목이 언어를 정해 두면 그 과목 화면은 그 언어로 온다.
# 2026-12-03 실측: 일 '2026年 12月 2日(水曜日) 16:00' · 중 '2026年12月2日 星期三 16:00' · 영 캘린더 'Monday, 30 November, 00:00'(해 없음)
KDATE = re.compile(r"(?:(\d{4})\s*[년年]\s*)?(\d{1,2})\s*[월月]\s*(\d{1,2})\s*[일日]"
                   r"(?:\s*\([^)]*\)|\s*(?:星期|周)[一二三四五六日天])?\s*,?\s*"
                   r"(?:(오전|오후|午前|午後|上午|下午)\s*)?(\d{1,2}):(\d{2})")
ISODATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})")     # 과제 화면은 '2026-10-5 00:00' 처럼 0 을 안 붙인다
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_HM = r"(\d{1,2}):(\d{2})\s*([ap]\.?m\.?)?"
EN_DMY = re.compile(rf"\b(\d{{1,2}})\s+{_MON}\s*,?\s*(?:(\d{{4}})\s*,?\s*)?{_HM}", re.I)     # 7 December 2026, 11:59 PM
EN_MDY = re.compile(rf"\b{_MON}\s+(\d{{1,2}})\s*,?\s*(?:(\d{{4}})\s*,?\s*)?{_HM}", re.I)     # December 7, 2026, 11:59 PM
RELDATE = re.compile(r"(오늘|내일|모레|어제|today|tomorrow|yesterday|今日|明日|昨日|今天|明天|昨天)\s*,?\s*(\d{1,2}):(\d{2})", re.I)
REL_DAYS = {"오늘": 0, "내일": 1, "모레": 2, "어제": -1, "today": 0, "tomorrow": 1, "yesterday": -1,
            "今日": 0, "明日": 1, "昨日": -1, "今天": 0, "明天": 1, "昨天": -1}
DUE_FMT = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")
ALL_PARTS = ("files", "boards", "assign", "deadlines")
QUIZ_CLOSE_WORDS = ("종료", "마감", "닫", "close", "終了", "締め切", "关闭", "结束", "截止")

# 네트워크 문제로 볼 오류 문구 (Playwright/Node 소켓 오류 · Chromium net:: 오류)
NETWORK_HINTS = ("ENOTFOUND", "EAI_AGAIN", "ECONNREFUSED", "ECONNRESET", "ETIMEDOUT", "ENETUNREACH", "EHOSTUNREACH",
                 "ERR_INTERNET_DISCONNECTED", "ERR_NAME_NOT_RESOLVED", "ERR_CONNECTION", "ERR_NETWORK", "ERR_TIMED_OUT",
                 "ERR_ADDRESS_UNREACHABLE", "socket hang up", "Timeout", "timed out", "getaddrinfo")


class SessionExpired(Exception):
    pass


class NetworkError(Exception):
    pass


class SkippedAttachment(Exception):
    """미디어/허용 용량 초과 등 다시 요청해도 내려받지 않을 파일."""


def is_network_error(e: BaseException) -> bool:
    msg = f"{type(e).__name__}: {e}"
    return isinstance(e, (NetworkError, ConnectionError, TimeoutError)) or any(h.lower() in msg.lower() for h in NETWORK_HINTS)


def network_error_kind(e: BaseException) -> str:
    """오류 원문에는 요청 URL이 포함될 수 있으므로 UI에는 종류만 전달한다."""
    msg = f"{type(e).__name__}: {e}".lower()
    return "timeout" if any(x in msg for x in ("timeout", "timed out", "etimedout", "err_timed_out")) else "network"


def attachment_error_reason(e: BaseException) -> str:
    if is_network_error(e):
        return network_error_kind(e)
    return "unavailable"


# ---------------------------------------------------------------- 유틸

def sanitize(name: str, limit: int = 80) -> str:
    name = UNSAFE_CHARS.sub("_", name).strip(" ._")
    return (name or "unnamed")[:limit]


def text_of(el, sep: str = " ") -> str:
    return el.get_text(sep, strip=True) if el else ""


def file_key(url: str) -> str:
    """파일을 식별하는 경로. Moodle 은 /pluginfile.php/ctx/.../이름.ext 형식과
    /pluginfile.php?file=/ctx/.../이름.ext 형식(유비온)을 둘 다 쓴다."""
    p = urlparse(url)
    q = parse_qs(p.query)
    if q.get("file"):
        return unquote(q["file"][0])
    return unquote(p.path)


def ext_of(url: str) -> str:
    return Path(file_key(url)).suffix.lower()


def filename_of(url: str) -> str:
    return sanitize(Path(file_key(url)).name)


def rel_path(p: Path) -> str:
    """manifest·assignments 에 적는 경로 — data 폴더의 부모 기준 ('data\\<과목>\\…')."""
    return str(p.resolve().relative_to(C.DATA_DIR.resolve().parent))


def abs_path(rel: str) -> Path:
    return C.DATA_DIR.parent / str(rel).replace("\\", "/")


def cmid_of(url: str) -> str:
    """활동 링크(/mod/<mod>/view.php?id=N) → N. 아니면 ''."""
    m = MOD_RE.search(url or "")
    return m.group(2) if m else ""


def mod_of(url: str) -> str:
    m = MOD_RE.search(url or "")
    return m.group(1) if m else ""


def _year_near(mo: int, d: int, today: date) -> int:
    """해를 안 적은 날짜(영어·중국어 캘린더 '30 November') — 오늘에서 가장 가까운 해."""
    best, gap = today.year, None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            g = abs((date(y, mo, d) - today).days)
        except ValueError:
            continue
        if gap is None or g < gap:
            best, gap = y, g
    return best


def _hour(h: int, ampm: str | None) -> int:
    w = (ampm or "").lower()
    if w and (w in ("오후", "午後", "下午") or w.startswith("p")) and h < 12:
        return h + 12
    if w and (w in ("오전", "午前", "上午") or w.startswith("a")) and h == 12:
        return 0
    return h


def parse_kdate(text: str, today: date) -> str:
    """'2026년 9월 15일(화요일), 23:59' / '2026년 9월 15일 오후 11:59' / '내일, 23:59' / '2026-10-5 00:00' → 'YYYY-MM-DD HH:MM'.
    과목이 언어를 정해 둔 화면의 '2026年 12月 2日(水曜日) 16:00' · '2026年12月2日 星期三 16:00' · 'Monday, 7 December 2026, 11:59 PM'
    도 읽는다(해가 빠졌으면 오늘에서 가까운 해). 못 읽으면 원문."""
    text = text or ""
    m = KDATE.search(text)
    if m:
        mo, d = int(m.group(2)), int(m.group(3))
        y = int(m.group(1)) if m.group(1) else _year_near(mo, d, today)
        return f"{y:04d}-{mo:02d}-{d:02d} {_hour(int(m.group(5)), m.group(4)):02d}:{int(m.group(6)):02d}"
    m = ISODATE.search(text)
    if m:
        y, mo, d, h, mi = map(int, m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}"
    for rx, day_first in ((EN_DMY, True), (EN_MDY, False)):
        m = rx.search(text)
        if m:
            d, mon = (int(m.group(1)), m.group(2)) if day_first else (int(m.group(2)), m.group(1))
            mo = MONTHS.index(mon.lower()[:3]) + 1
            y = int(m.group(3)) if m.group(3) else _year_near(mo, d, today)
            return f"{y:04d}-{mo:02d}-{d:02d} {_hour(int(m.group(4)), m.group(6)):02d}:{int(m.group(5)):02d}"
    m = RELDATE.search(text)
    if m:
        d = today + timedelta(days=REL_DAYS[m.group(1).lower()])
        return f"{d.isoformat()} {int(m.group(2)):02d}:{m.group(3)}"
    return text.strip()


def quiz_close(soup: BeautifulSoup, today: date) -> str:
    """퀴즈 첫 화면에서 종료(마감) 일시만 읽는다 — 'YYYY-MM-DD HH:MM' 또는 ''. 문제·응시 기록은 보지 않는다(F6-R07).
    Moodle 은 '.quizinfo' 에 '이 퀴즈는 2026년 9월 28일(월요일), 23:59에 종료됩니다' / '종료 일시: …' 식으로 적는다."""
    box = soup.select_one(".quizinfo") or soup.select_one("#region-main") or soup
    for line in box.get_text("\n", strip=True).splitlines():
        if any(w in line.lower() for w in QUIZ_CLOSE_WORDS):
            v = parse_kdate(line, today)
            if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", v):
                return v
    return ""


def parse_assignment_status(soup: BeautifulSoup) -> dict[str, str]:
    """과제 화면의 제출 상태 표 → {제출 여부, 채점 상황, 종료 일시, …} (화면 글자 그대로 — 기록·설명용).
    제출했는지·마감은 언어와 무관하게 assignment_state 로 읽는다."""
    status: dict[str, str] = {}
    for tr in soup.select("table.generaltable tr"):
        cells = tr.select("th, td")
        if len(cells) >= 2:
            k, v = text_of(cells[0]), text_of(cells[1])
            if k and "___" not in v:          # 템플릿 잔여물 제외
                status[k] = v
    return status


# 제출 상태 표의 칸 이름 — e클래스가 고를 수 있는 네 언어(한·영·일·중) 그대로 (2026-12-03 실측. 과목이 언어를 정해 두면 그 언어로 온다)
ASSIGN_LABELS = {
    "status": ("제출 여부", "submission status", "提出ステータス", "作业状态", "提交状态"),
    "grading": ("채점 상황", "grading status", "評定ステータス", "评分状态"),
    "due": ("종료 일시", "due date", "終了日時", "到期日期", "截止日期", "截止时间"),
    "remaining": ("마감까지 남은 기한", "time remaining", "残り時間", "剩余时间"),
}
EXTENSION_WORDS = ("연장", "extension", "延長", "延期")              # 학생 한 명에게 준 연장 기한 — 있으면 그것이 마감이다
SUBMITTED_TIME_CLASSES = ("earlysubmission", "latesubmission")     # '과제 제출이 … 빨랐습니다/늦었습니다' — 냈다는 뜻
# 화면에 보일 제출 상태 (원장 status). 완료(done)는 글자가 아니라 assignment_done 으로 정한다
STATE_LABELS = {"submitted": "제출 완료", "draft": "임시 저장 (미제출)", "reopened": "재제출 요청", "new": "제출 안 함"}
GRADED_LABEL = "채점 완료"
_DRAFT_WORDS = ("임시", "초안", "draft", "下書き", "草稿")
_REOPEN_WORDS = ("재개", "다시 열", "재제출", "reopened", "再開", "重新打开")


def _row_label(cell) -> str:
    return re.sub(r"\s+", " ", text_of(cell)).strip().lower()


def _state_from_text(value: str) -> str:
    """제출 여부 칸에 상태 클래스가 없을 때만 — 글자로 짐작한다."""
    from .reconcile import is_submitted
    v = (value or "").lower()
    if any(w in v for w in _DRAFT_WORDS):
        return "draft"
    if any(w in v for w in _REOPEN_WORDS):
        return "reopened"
    return "submitted" if is_submitted(value) else "new"


def _graded_from_text(value: str) -> bool:
    v = (value or "").replace(" ", "").lower()
    if any(w in v for w in ("되지않", "않음", "notgraded", "未評定", "未评分")):
        return False
    return any(w in v for w in ("채점됨", "채점완료", "graded", "評定済", "已评分"))


def assignment_state(soup: BeautifulSoup, today: date) -> dict:
    """과제 화면 → 언어와 무관한 제출 상태 {state, graded, due, remaining, teacher}.

    Moodle 은 제출 상태 표의 값 칸에 **상태 클래스**를 붙인다 — 화면 언어가 바뀌어도 같다(2026-12-03 한·영·일·중 실측).
    예전에는 '제출 여부'·'종료 일시' 같은 한국어 글자만 읽어, e클래스를 영어·일본어·중국어로 쓰는 학생은 낸 과제가 모두 미제출이었다.
      제출 여부  submissionstatus<submitted|draft|reopened|new>   ('제출 안 함'(시도 없음)은 클래스가 없다)
      채점 상황  submissiongraded / submissionnotgraded
      남은 기한  earlysubmission · latesubmission (냈다) / overdue (안 냈는데 지났다)
    글자(제출 완료 · Submitted for grading · 評定のために提出済み · 已提交请评分)는 클래스가 없을 때만 본다.
    종료 일시는 네 언어의 칸 이름으로 찾고, 학생에게 준 연장 기한이 있으면 그것이 마감이다.
    teacher: 제출 상태 표 없이 '채점 요약'만 있는 화면 — 그 과목의 조교·교수라 내 할 일이 아니다."""
    box = soup.select_one(".submissionstatustable")
    teacher = box is None and soup.select_one(".gradingsummary, .gradingsummarytable") is not None
    state, graded, due, ext, remaining, hint = "", None, "", "", "", False
    for tr in (box or soup).select("table.generaltable tr"):
        cells = tr.select("th, td")
        if len(cells) < 2:
            continue
        label, cell = _row_label(cells[0]), cells[1]
        cls = cell.get("class") or []
        value = text_of(cell)
        st = next((c[len("submissionstatus"):] for c in cls if c.startswith("submissionstatus")), None)
        if st is not None:
            state = st or "new"
        elif label in ASSIGN_LABELS["status"] and not state:
            state = _state_from_text(value)
        if "submissiongraded" in cls or "submissionnotgraded" in cls:
            graded = "submissiongraded" in cls
        elif label in ASSIGN_LABELS["grading"] and graded is None:
            graded = _graded_from_text(value)
        if any(c in cls for c in (*SUBMITTED_TIME_CLASSES, "overdue")) or label in ASSIGN_LABELS["remaining"]:
            remaining = value
            hint = hint or any(c in cls for c in SUBMITTED_TIME_CLASSES)
        if label in ASSIGN_LABELS["due"] or any(w in label for w in EXTENSION_WORDS):
            when = parse_kdate(value, today)
            if DUE_FMT.fullmatch(when):
                if label in ASSIGN_LABELS["due"]:
                    due = when
                else:
                    ext = when
    if not state:
        state = "submitted" if hint else "new"
    return {"state": state, "graded": bool(graded), "due": ext or due, "remaining": remaining, "teacher": teacher}


def assignment_done(state: str, graded: bool) -> bool:
    """e클래스 기준으로 끝난 과제인가. 제출 완료, 또는 **채점된 과제**(성적 공지용 과제 · 종이·발표로 내 오프라인 채점 —
    e클래스에 제출물이 없어도 할 일이 아니다, F6-R25 '채점 완료'). 단 교수가 다시 열어 준 시도(재제출 요청)는 아직 할 일이다.
    임시 저장(제출 버튼을 안 누름)은 미제출이다 — 교수에게 제출로 보이지 않는다."""
    return state == "submitted" or (graded and state != "reopened")


def assignment_label(state: str, graded: bool) -> str:
    if state != "submitted" and assignment_done(state, graded):
        return GRADED_LABEL
    return STATE_LABELS.get(state, STATE_LABELS["new"])


def parse_calendar(soup: BeautifulSoup, today: date) -> list[dict]:
    """캘린더 '다가오는 일정' → [{name, url, type, course, start, end, cmid, mod}]."""
    events: list[dict] = []
    for div in soup.select("div.event"):
        a = div.select_one("h3.referer a") or div.select_one("h3 a")
        if a is None:
            continue
        icon = div.select_one("img.icon")
        parts = [x.strip() for x in text_of(div.select_one(".date")).split("»")]
        url = urljoin(C.BASE_URL, a.get("href", ""))
        ev = {
            "name": text_of(a), "url": url,
            "type": (icon.get("title") or icon.get("alt") or "") if icon is not None else "",
            "course": text_of(div.select_one(".course a")),
            "start": parse_kdate(parts[0], today) if len(parts) > 1 else "",
            "end": parse_kdate(parts[-1], today),
            "cmid": cmid_of(url), "mod": mod_of(url),
        }
        if ev not in events:
            events.append(ev)
    return events


class Client:
    """레이트리밋 + 세션 만료 감지가 붙은 얇은 HTTP 클라이언트."""

    def __init__(self, req):
        self.req = req
        self._last = 0.0
        self.requests = 0

    def _throttle(self):
        wait = C.REQUEST_INTERVAL - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        self.requests += 1

    @staticmethod
    def _check_session(url: str):
        if "sso.jnu.ac.kr" in url or "idpm.jnu.ac.kr" in url or "/login/" in url:
            raise SessionExpired(url)

    def get(self, url: str):
        self._throttle()
        r = self.req.get(url)
        self._check_session(r.url)
        return r

    def head(self, url: str) -> dict:
        """본문 없이 응답 머리만 (파일 올린 시각용)."""
        self._throttle()
        r = self.req.fetch(url, method="HEAD")
        self._check_session(r.url)
        if r.status >= 400:
            raise RuntimeError("첨부파일 정보 요청 실패")
        return dict(r.headers)

    def resolve(self, url: str, hops: int = 5):
        """리다이렉트를 한 단계씩 따라가되, 목적지가 파일(pluginfile.php)이면
        내려받지 않고 ("file", url, None) 을 돌려준다. 확장자 검사를 다운로드
        전에 하기 위함. 일반 페이지면 ("page", url, response)."""
        for _ in range(hops):
            self._throttle()
            r = self.req.get(url, max_redirects=0)
            if 300 <= r.status < 400:
                loc = urljoin(url, r.headers.get("location", ""))
                self._check_session(loc)
                if "pluginfile.php" in loc:
                    return "file", loc, None
                url = loc
                continue
            self._check_session(r.url)
            return "page", url, r
        raise RuntimeError(f"리다이렉트 과다: {url}")

    def page(self, url: str) -> BeautifulSoup | None:
        kind, _, r = self.resolve(url)
        return BeautifulSoup(r.text(), "html.parser") if kind == "page" else None


# ---------------------------------------------------------------- 탐색

def parse_course_list(soup: BeautifulSoup) -> list[dict] | None:
    """과목 목록 화면 → [{id, name, url}]. '나의 강의실' 표(div.course_lists)는 있는데 과목이 없으면 [] — 수강 과목이 없는 학기
    (휴학 · 방학 중 학기가 바뀐 때)는 오류가 아니다(2026-12-03 G7 점검 — 예전엔 '화면 구조 변경 의심'으로 수집이 계속 실패했다).
    표도 과목도 없으면 None (화면 구조가 바뀐 것). 표가 있으면 그 안의 링크만 센다 — 머리글 메뉴의 다른 학기 과목이 섞이지 않게."""
    boxes = soup.select("div.course_lists") or soup.select("tbody.my-course-lists")
    courses: dict[str, dict] = {}
    for box in boxes or [soup]:
        for a in box.select('a[href*="course/view.php?id="]'):
            href = urljoin(C.BASE_URL, a.get("href", ""))
            cid = parse_qs(urlparse(href).query).get("id", [""])[0]
            if not cid.isdigit() or cid == "1":  # id=1 은 사이트 홈
                continue
            name = text_of(a)
            cur = courses.get(cid)
            if cur is None or len(name) > len(cur["name"]):
                courses[cid] = {"id": cid, "name": name, "url": f"{C.BASE_URL}/course/view.php?id={cid}"}
    for v in courses.values():
        v["name"] = v["name"] or f"course_{v['id']}"
    if courses:
        return list(courses.values())
    return [] if boxes else None


def find_courses(c: Client) -> list[dict] | None:
    """수강 과목. [] = 이번 학기 수강 과목 없음(정상), None = 과목 목록 화면을 알아보지 못함(오류)."""
    for list_url in C.COURSE_LIST_URLS:
        soup = c.page(list_url)
        if soup is None:
            continue
        courses = parse_course_list(soup)
        if courses is None:
            continue
        sem = text_of(soup.select_one(".course_semester .current_year"))
        print(f"[과목 목록] {list_url} -> {len(courses)}개" + (f" ({sem})" if sem else ""))
        return courses
    return None


SECTION_ID = re.compile(r"^section-(\d+)$")


def activity_title(a) -> str:
    """활동 링크 → 활동 이름. Moodle 은 이름에 모듈 이름이 안 들어 있으면 화면 낭독용 꼬리(.accesshide)를 붙인다 —
    'os13-filesystem02 동영상' · '레포트 1 과제' · '공지사항 게시판' (영어 화면은 ' VOD' · ' Assignment' · ' Board', 2026-12-03 실측).
    진도 현황·캘린더는 꼬리 없이 적는다 → 동영상 짝짓기와 과제·동영상·퀴즈 이름은 이것으로 한다."""
    inst = a.select_one(".instancename")
    if inst is not None:
        hidden = {id(h) for h in inst.select(".accesshide")}
        words = [str(s) for s in inst.find_all(string=True)
                 if not isinstance(s, Comment) and not any(id(p) in hidden for p in s.parents)]
        title = " ".join(" ".join(words).split())
        if title:
            return title
    return " ".join(text_of(a).split())


def section_of(el) -> int | None:
    """활동이 든 섹션 번호 (li#section-N) — 진도 현황 표의 '주' 칸과 같은 번호다(2026-12-03 실측: 14 = '14주차', 15 = '보강')."""
    li = el.find_parent("li", id=SECTION_ID)
    return int(SECTION_ID.match(li["id"]).group(1)) if li is not None else None


def parse_activities(soup: BeautifulSoup) -> dict[str, dict]:
    """과목 화면 → 모든 활동 (cmid → {mod, cmid, name, title, section, url[, vodStart, vodEnd, length]}). 사이트 공용 게시판은 제외.
    name 은 링크 글자 전체(예전 그대로 — 자료·글·과제 설명을 받아 두는 폴더·파일 이름이라 바꾸지 않는다), title 은 꼬리를 뗀 이름.
    과목 화면 위쪽의 '이번 주' 상자(course_box_current)는 그 주 섹션을 한 번 더 보여 준다(2026-12-03 실측) — 활동 순서가
    섹션 순서와 같도록 전체 섹션 목록을 먼저 읽는다 (예전엔 이번 주 동영상이 맨 앞에 와 같은 이름의 동영상 진도가 한 주씩 밀렸다)."""
    anchors = sorted(soup.select('a[href*="/mod/"]'), key=lambda a: a.find_parent(class_="course_box_current") is not None)
    acts: dict[str, dict] = {}
    for a in anchors:
        href = urljoin(C.BASE_URL, a.get("href", ""))
        m = MOD_RE.search(href)
        if not m:
            continue
        mod, cmid = m.groups()
        if mod == "ubboard" and int(cmid) < 100:   # 이용안내/Q&A/FAQ (사이트 공용)
            continue
        name = " ".join(text_of(a).split())
        cur = acts.get(cmid)
        if cur is None or len(name) > len(cur["name"]):
            section = section_of(a)
            acts[cmid] = {"mod": mod, "cmid": cmid, "name": name or f"{mod}_{cmid}",
                          "title": activity_title(a) or name or f"{mod}_{cmid}",
                          "section": section if section is not None else (cur or {}).get("section"),
                          "url": f"{C.BASE_URL}/mod/{mod}/view.php?id={cmid}"}
            if mod in C.VIDEO_MODULES:
                li = a.find_parent("li")
                acts[cmid].update(vod_period(text_of(li.select_one(".displayoptions")) if li else ""))
    return acts


def find_activities(c: Client, course: dict) -> dict[str, dict]:
    """과목 페이지의 모든 활동 — parse_activities."""
    soup = c.page(course["url"])
    return parse_activities(soup) if soup is not None else {}


PERIOD_RE = re.compile(r"(\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{2})(?::\d{2})?\s*~\s*(\d{4}-\d{1,2}-\d{1,2} \d{1,2}:\d{2})(?::\d{2})?")
CLOCK_RE = re.compile(r"\b(\d{1,3}:\d{2}(?::\d{2})?)\b\s*$")


def vod_period(text: str) -> dict:
    """과목 화면 동영상 옆 표시 '2026-09-01 00:00:00 ~ 2026-09-15 23:59:00, 13:40' → 출석인정 기간·길이.
    처음 나오는 기간이 출석인정 기간이다(진도 현황의 data-sterm/eterm 과 같다, 2026-10-02 실측). 뒤에 지각 기간이 붙어도 쓰지 않는다."""
    out = {"vodStart": "", "vodEnd": "", "length": ""}
    m = PERIOD_RE.search(text or "")
    if m:
        out["vodStart"] = parse_kdate(m.group(1), date.today())
        out["vodEnd"] = parse_kdate(m.group(2), date.today())
    lm = CLOCK_RE.search((text or "").replace(",", " "))
    if lm and (not m or lm.start() > m.end() - 1):
        out["length"] = lm.group(1)
    return out


def _clock_seconds(s: str) -> int:
    parts = [int(x) for x in (s or "").split(":") if x.isdigit()]
    if not parts:
        return 0
    while len(parts) < 3:
        parts.insert(0, 0)
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


# 진도 현황 표의 칸 — 강의 자료(이름) 칸에서 몇 칸 뒤인지를 머리글로 찾는다. 머리글을 못 읽으면 2026-10-02 실측 순서
# (콘텐츠 길이 · 출석인정 요구시간 · 최대 학습위치 · 진도율)
# 영어 화면 머리글은 'Week · Resources · Contens time · Required · 최대 학습위치 · Progress'(2026-12-03 실측, 오타 그대로)
PROGRESS_HEADS = {"name": ("강의자료", "학습자료", "콘텐츠명", "자료명", "resources", "resource"),
                  "length": ("콘텐츠길이", "동영상길이", "길이", "contenstime", "contentstime", "contenttime", "length"),
                  "required": ("출석인정요구시간", "인정요구시간", "요구시간", "required", "requiredtime"),
                  "progress": ("진도율", "진행률", "progress"),
                  "attend": ("출석", "출석여부", "출석인정", "인정여부", "attendance")}
PROGRESS_FALLBACK = {"length": 1, "required": 2, "progress": 4}
ATTEND_OK = ("O", "○", "◯", "출석", "인정", "완료")


def _progress_offsets(table) -> dict[str, int]:
    heads = [re.sub(r"\s+", "", th.get_text(" ", strip=True)).lower() for th in table.find_all("th")]
    pos = {}
    for key, names in PROGRESS_HEADS.items():
        i = next((i for i, h in enumerate(heads) if h in names), None)
        if i is not None:
            pos[key] = i
    if "name" not in pos or "progress" not in pos:
        return dict(PROGRESS_FALLBACK)
    return {k: i - pos["name"] for k, i in pos.items() if k != "name" and i > pos["name"]}


def vod_key(name: str) -> str:
    """이름 대조용 — 공백·문장부호·말줄임을 지운다 (진도 현황이 긴 이름을 '…' 로 줄이거나 띄어쓰기가 달라도 맞게)."""
    return re.sub(r"[\W_]+", "", re.sub(r"(\.\.\.|…)\s*$", "", name or "")).lower()


def _progress_mod(name_td, cells) -> str:
    """진도 현황 행의 모듈 — 이름 칸 아이콘 주소의 component(vod) · 상세보기 단추의 data-modname."""
    img = name_td.find("img", src=True)
    if img is not None:
        comp = parse_qs(urlparse(img["src"]).query).get("component", [""])[0]
        if comp:
            return comp.removeprefix("mod_")
    btn = next((b for td in cells for b in td.find_all("button", attrs={"data-modname": True})), None)
    return btn["data-modname"] if btn is not None else ""


def _progress_period(cells) -> tuple[str, str] | None:
    """상세보기 단추 title '이름 (2026-09-01 00:00:00 ~ 2026-09-15 23:59:00)' → 출석인정 기간. 한 번도 안 본 동영상엔 단추가 없다."""
    for td in cells:
        for b in td.find_all("button", title=True):
            m = PERIOD_RE.search(b["title"])
            if m:
                return parse_kdate(m.group(1), date.today()), parse_kdate(m.group(2), date.today())
    return None


def parse_vod_progress(soup: BeautifulSoup) -> list[dict]:
    """진도 현황(report/ubcompletion/user_progress.php)의 동영상 표 → 표 순서대로
    [{name, section, mod, period, length, required, progress, watched}]. 짝짓기는 match_vod_progress.
    section 은 첫 칸 '주'의 번호(한 주에 여럿이면 rowspan 으로 묶여 다음 줄엔 칸이 없다 — 앞 줄 것), mod 는 아이콘의 모듈,
    period 는 상세보기 단추의 출석인정 기간 (2026-12-03 실측. 화면 HTML 은 묶인 줄의 </tr> 을 빠뜨려 줄이 겹쳐 있다 — 칸은 바로 아래 td 만 본다).
    이 화면 위쪽의 학번·이름·전화 표는 읽지 않는다 — 'user_progress' 표만 본다.
    출석 인정 = 학습 인정 시간 ≥ 출석인정 요구시간(콘텐츠 길이의 90% 안팎) → 진도율이 요구시간/길이 이상이면 시청 완료로 본다.
    표에 출석(O/X) 칸이 있으면 그것이 우선이다."""
    out: list[dict] = []
    table = soup.select_one("table.user_progress")
    if table is None:
        return out
    off = _progress_offsets(table)
    section: int | None = None
    for tr in table.find_all("tr"):
        cells = tr.find_all("td", recursive=False)
        week = next((d for td in cells if (d := td.find("div", class_="sectiontitle")) is not None), None)
        if week is not None:
            wm = re.search(r"\d+", text_of(week))
            section = int(wm.group()) if wm else None
        name_td = next((td for td in cells if "text-left" in (td.get("class") or [])), None)
        if name_td is None:
            continue
        i = cells.index(name_td)

        def cell(key: str) -> str:
            j = i + off.get(key, 0)
            return text_of(cells[j]) if key in off and j < len(cells) else ""

        if "progress" not in off or i + off["progress"] >= len(cells):
            continue
        name = " ".join(name_td.get_text(" ", strip=True).split())
        length, required = cell("length"), cell("required")
        pm = re.search(r"(\d+(?:\.\d+)?)\s*%", cell("progress"))
        progress = float(pm.group(1)) if pm else 0.0
        total = _clock_seconds(length)
        need = 100.0 * _clock_seconds(required) / total if total and _clock_seconds(required) else C.VOD_DONE_PERCENT
        watched = progress >= min(int(need), 100)       # 화면의 진도율은 반올림돼 있다 → 요구 비율은 내림
        attend = cell("attend").strip()
        if attend:
            watched = watched or any(attend.startswith(w) for w in ATTEND_OK)
        out.append({"name": name, "section": section, "mod": _progress_mod(name_td, cells), "period": _progress_period(cells),
                    "length": length, "required": required, "progress": progress, "watched": watched})
    return out


def match_vod_progress(vods: list[dict], rows: list[dict]) -> dict[str, dict]:
    """과목 화면의 동영상 ↔ 진도 현황 행 → {cmid: 행}. 진도 표에는 활동 번호가 없어 아래 순서로 짝짓는다 (먼저 맞은 것이 이긴다).
    ① 같은 주(섹션 번호) + 같은 이름 — 같은 주 안에 같은 이름이 또 있으면 순서대로
    ② 같은 출석인정 기간(상세보기 단추 — 한 번이라도 본 동영상) + 비슷한 이름
    ③ 같은 이름 — 주를 모를 때. 과목 화면의 주 순서대로 하나씩 (주차마다 '강의 동영상' 처럼 같은 이름이 반복돼도)
    ④ 공백·문장부호를 뺀 이름이 같거나, 진도 표 쪽이 줄인 이름(앞부분, 6자 이상)
    이름은 꼬리(' 동영상')를 뗀 title 로 견준다 — 예전엔 '1주차 동영상' 처럼 꼬리가 붙은 짧은 이름이 진도 표의 '1주차'와 안 맞아
    '시청 확인 불가'로 남았고, 과목 화면 위쪽 '이번 주' 상자 때문에 같은 이름의 동영상 진도가 한 주씩 밀렸다(2026-12-03).
    진도 표에 동영상이 아닌 모듈 행이 있으면 짝짓지 않는다."""
    order = sorted(vods, key=lambda v: (v.get("section") is None, v.get("section") or 0))   # 정렬은 안정적 — 같은 주는 화면 순서
    left = [j for j, r in enumerate(rows) if not r.get("mod") or r["mod"] in C.VIDEO_MODULES]
    out: dict[str, dict] = {}

    def title(v: dict) -> str:
        return " ".join((v.get("title") or v.get("name") or "").split())

    def loose(v: dict, r: dict, min_len: int) -> bool:
        rk = vod_key(r["name"])
        for cand in (v.get("title"), v.get("name")):
            key = vod_key(cand or "")
            if rk and key and (rk == key or (len(rk) >= min_len and key.startswith(rk))):
                return True
        return False

    rules = (
        lambda v, r: v.get("section") is not None and r.get("section") == v["section"] and r["name"] == title(v),
        lambda v, r: bool(r.get("period")) and tuple(r["period"]) == (v.get("vodStart"), v.get("vodEnd")) and loose(v, r, 1),
        lambda v, r: r["name"] == title(v),
        lambda v, r: loose(v, r, 6),
    )
    for rule in rules:
        for v in order:
            if v["cmid"] in out:
                continue
            j = next((j for j in left if rule(v, rows[j])), None)
            if j is not None:
                out[v["cmid"]] = rows[j]
                left.remove(j)
    return out


def extract_pluginfiles(root) -> list[str]:
    seen: dict[str, str] = {}
    for tag, attr in (("a", "href"), ("iframe", "src"), ("object", "data"), ("embed", "src"), ("source", "src")):
        for el in root.select(f'{tag}[{attr}*="pluginfile.php"]'):
            u = urljoin(C.BASE_URL, el.get(attr, ""))
            seen.setdefault(file_key(u), u)
    return list(seen.values())


def file_urls_for(c: Client, act: dict) -> list[str]:
    """자료 활동 → 내려받을 pluginfile URL 목록 (아직 아무것도 내려받지 않은 상태)."""
    url = act["url"]
    if act["mod"] == "resource":
        url += "&redirect=1"          # Moodle: 표시 방식과 무관하게 파일로 리다이렉트
    kind, target, r = c.resolve(url)
    if kind == "file":
        return [target]
    return extract_pluginfiles(BeautifulSoup(r.text(), "html.parser"))


# ---------------------------------------------------------------- 저장

def load_manifest() -> dict:
    m = {"files": {}, "posts": {}}
    if C.MANIFEST_FILE.exists():
        m.update(json.loads(C.MANIFEST_FILE.read_text(encoding="utf-8")))
    m.setdefault("files", {})
    m.setdefault("posts", {})
    m.setdefault("pending_files", {})
    return m


def save_json(path: Path, obj):
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def uploaded_at(headers: dict) -> str | None:
    """파일 응답의 Last-Modified → e클래스에 올린(고친) 시각, 로컬 'YYYY-MM-DDTHH:MM:SS'. 없으면 None.
    Moodle 은 pluginfile 응답에 파일의 timemodified 를 Last-Modified 로 준다(2026-10-03 실측: week 5.ppt 10/1 13:15 KST,
    받은 시각은 16:31). 과목 화면·자료 목록에는 올린 시각이 없다."""
    raw = {k.lower(): v for k, v in (headers or {}).items()}.get("last-modified")
    if not raw:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(raw).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return None


def download(c: Client, url: str, dest: Path) -> tuple[int, str | None]:
    """파일을 받는다 → (크기, 올린 시각)."""
    r = c.get(url)
    if r.status >= 400:
        raise RuntimeError("첨부파일 응답 오류")
    ct = r.headers.get("content-type", "")
    if ct.startswith("text/html"):
        raise RuntimeError("HTML 응답 (파일 아님)")
    if ct.startswith(("video/", "audio/")):
        raise SkippedAttachment("미디어 응답")
    limit = C.MAX_FILE_MB * 1024 * 1024
    cl = r.headers.get("content-length")
    if cl and int(cl) > limit:
        raise SkippedAttachment("허용 용량 초과")
    body = r.body()
    if len(body) > limit:
        raise SkippedAttachment("허용 용량 초과")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    return len(body), uploaded_at(r.headers)


class Sync:
    def __init__(self, c: Client, manifest: dict, dry: bool):
        self.c = c
        self.manifest = manifest
        self.dry = dry
        self.stats: Counter = Counter()
        self.assignments: list[dict] = []
        self.quizzes: list[dict] = []
        self.videos: list[dict] = []
        self.courses_index: list[dict] = []
        self.manifest.setdefault("pending_files", {})
        self._attachment_attempts: set[tuple[str, str]] = set()
        self._active_course_ids: set[str] | None = None
        self._selected_parts: set[str] = set(ALL_PARTS)

    def save_manifest(self):
        save_json(C.MANIFEST_FILE, self.manifest)

    def _soft(self, what: str, e: Exception):
        """활동 하나가 실패해도 나머지는 계속 — 단 세션 만료·네트워크 오류는 위로 올린다."""
        if isinstance(e, SessionExpired) or is_network_error(e):
            raise e
        print(f"   ! {what}: {e}")
        self.stats["error"] += 1

    def _defer_file(self, url: str, dest: Path, meta: dict, operation: str, reason: str) -> None:
        """재시도 정보는 기존 비공개 manifest에만 보관하고 URL·파일명은 로그에 쓰지 않는다."""
        key = file_key(url)
        previous = self.manifest["pending_files"].get(key, {})
        self.manifest["pending_files"][key] = {
            "url": url, "path": rel_path(dest), "meta": meta, "operation": operation,
            "reason": reason, "attempts": previous.get("attempts", 0) + (reason != "deferred"),
        }
        self.save_manifest()

    def _attachment_failed(self, url: str, dest: Path, meta: dict, operation: str, e: Exception) -> None:
        if isinstance(e, SessionExpired):
            raise e
        if isinstance(e, SkippedAttachment):
            self.stats["attachment_skipped"] += 1
            self.manifest["pending_files"].pop(file_key(url), None)
            # 정책상 받지 않는 파일은 완료한 파일처럼 다음 실행에서 다시 요청하지 않는다.
            self.manifest.setdefault("skipped_files", {})[file_key(url)] = {"reason": "unsupported"}
            self.save_manifest()
            return
        self.stats["attachment_failed"] += 1
        reason = attachment_error_reason(e)
        self._defer_file(url, dest, meta, operation, reason)
        label = {"timeout": "요청 시간 초과", "network": "서버 연결 오류", "unavailable": "파일 요청 실패"}[reason]
        print(f"   ! 첨부파일 {label} — 다음 동기화에서 다시 시도합니다.")

    def _may_attempt_file(self, url: str, dest: Path, meta: dict, operation: str) -> bool:
        attempt = (file_key(url), operation)
        if attempt in self._attachment_attempts:
            return False
        self._attachment_attempts.add(attempt)
        # 같은 실행에서 첨부 서버의 반복 실패가 핵심 정보 저장을 오래 막지 않게 한다.
        if self.stats["attachment_failed"] >= C.ATTACHMENT_FAILURE_LIMIT:
            self._defer_file(url, dest, meta, operation, "deferred")
            return False
        return True

    def retry_pending_files(self, courses: list[dict], only: set[str]) -> None:
        """이미 저장되어 건너뛴 게시글의 첨부도 다음 수집 때 다시 받는다."""
        if self.dry:
            return
        course_ids = {c["id"] for c in courses}
        self._active_course_ids, self._selected_parts = course_ids, only
        for pending in sorted(list(self.manifest["pending_files"].values()), key=lambda p: p.get("attempts", 0)):
            meta = pending["meta"]
            if meta.get("course_id") not in course_ids:
                continue
            part = meta.get("part", "boards" if "post" in meta else "files")
            if part not in only:
                continue
            # manifest의 상대경로도 수집 data/ 밖으로 나갈 수 없도록 검증한다.
            dest = abs_path(pending["path"]).resolve()
            if not dest.is_relative_to(C.DATA_DIR.resolve()):
                continue
            self.fetch_file(pending["url"], dest, meta)
        self._refresh_post_attachments()

    def _refresh_post_attachments(self) -> None:
        """재시도 성공한 첨부 경로를 기존 글에도 연결한다 (글 본문 재요청 없음)."""
        changed = False
        for post in self.manifest["posts"].values():
            keys = post.get("attachment_keys")
            if not keys:
                continue
            attached = [self.manifest["files"][key]["path"] for key in keys
                        if key in self.manifest["files"] and abs_path(self.manifest["files"][key]["path"]).exists()]
            if attached == post.get("attachments", []):
                continue
            md_path = abs_path(post["path"]).resolve()
            if not md_path.is_relative_to(C.DATA_DIR.resolve()) or not md_path.exists():
                continue
            text = md_path.read_text(encoding="utf-8")
            before, marker, body = text.partition("## 본문\n")
            if marker:
                before = before.partition("## 첨부\n")[0].rstrip()
                section = "\n\n## 첨부\n" + "\n".join(f"- {Path(p).name}  (`{p}`)" for p in attached) if attached else ""
                md_path.write_text(before + section + "\n\n" + marker + body, encoding="utf-8")
            post["attachments"] = attached
            changed = True
        if changed:
            self.save_manifest()

    # -- 파일 하나 ------------------------------------------------------
    def fetch_file(self, url: str, dest: Path, meta: dict) -> str | None:
        """허용 확장자면 내려받고 data 부모 기준 상대경로를 돌려준다. 이미 있으면 그 경로."""
        if ext_of(url) not in C.ALLOWED_EXT:
            self.stats["skip_ext"] += 1
            return None
        key = file_key(url)
        if key in self.manifest.get("skipped_files", {}):
            self.stats["attachment_skipped"] += 1
            return None
        entry = self.manifest["files"].get(key)
        if entry and abs_path(entry["path"]).exists():
            self.stats["exists"] += 1
            if "uploaded_at" not in entry and not self.dry:
                self._backfill_uploaded(entry)
            elif not self.dry and self.manifest["pending_files"].pop(key, None) is not None:
                self.save_manifest()
            return entry["path"]
        # 서로 다른 파일 URL이 같은 파일명을 써도 앞서 받은 파일을 덮어쓰지 않는다.
        dest = dest.resolve()
        occupied = any(k != key and e.get("path") and abs_path(e["path"]).resolve() == dest
                       for group in ("files", "pending_files") for k, e in self.manifest[group].items())
        if occupied:
            suffix = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
            dest = dest.with_name(f"{dest.stem}_{suffix}{dest.suffix}")
        rel = dest.relative_to(C.DATA_DIR.resolve())
        if self.dry:
            print(f"   + {rel}")
            self.stats["planned"] += 1
            return None
        if not self._may_attempt_file(url, dest, meta, "download"):
            return None
        try:
            size, uploaded = download(self.c, url, dest)
        except Exception as e:
            self._attachment_failed(url, dest, meta, "download", e)
            return None
        self.manifest["files"][key] = {
            "url": url, "path": rel_path(dest), "size": size,
            "downloaded_at": datetime.now().isoformat(timespec="seconds"), "uploaded_at": uploaded, **meta,
        }
        self.manifest["pending_files"].pop(key, None)
        self.save_manifest()
        self.stats["downloaded"] += 1
        print(f"   v {rel} ({size // 1024} KB)")
        return self.manifest["files"][key]["path"]

    def _backfill_uploaded(self, entry: dict) -> None:
        """올린 시각을 모르는 예전에 받은 파일 — 본문 없이 머리(HEAD)만 한 번 물어 Last-Modified 를 적는다(파일마다 한 번)."""
        url, dest = entry["url"], abs_path(entry["path"])
        meta = {k: v for k, v in entry.items() if k not in {"url", "path", "size", "downloaded_at", "uploaded_at"}}
        if not self._may_attempt_file(url, dest, meta, "metadata"):
            return
        try:
            entry["uploaded_at"] = uploaded_at(self.c.head(entry["url"]))
        except Exception as e:
            self._attachment_failed(url, dest, meta, "metadata", e)
            return
        self.manifest["pending_files"].pop(file_key(url), None)
        self.save_manifest()
        self.stats["uploaded_backfill"] += 1

    # -- 자료 활동 -------------------------------------------------------
    def collect_files(self, course: dict, act: dict):
        try:
            urls = file_urls_for(self.c, act)
        except Exception as e:
            self._soft(act["name"], e)
            return
        cdir = C.DATA_DIR / sanitize(course["name"]) / sanitize(act["name"])
        meta = {"course_id": course["id"], "course": course["name"], "cmid": act["cmid"], "activity": act["name"], "part": "files"}
        for u in urls:
            self.fetch_file(u, cdir / filename_of(u), meta)

    # -- 게시판 ---------------------------------------------------------
    def collect_board(self, course: dict, act: dict):
        soup = self.c.page(act["url"])
        if soup is None:
            return
        rows = [tr for tr in soup.select("table tr") if tr.select_one('a[href*="article.php"]')]
        bdir = C.DATA_DIR / sanitize(course["name"]) / "게시판" / sanitize(act["name"])
        for tr in rows[: C.BOARD_MAX_POSTS]:
            a = tr.select_one('a[href*="article.php"]')
            href = urljoin(C.BASE_URL, a["href"])
            bwid = parse_qs(urlparse(href).query).get("bwid", [""])[0]
            cells = [text_of(td) for td in tr.select("td")]
            title = text_of(a) or f"post_{bwid}"
            posted = next((x for x in cells if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)), "")
            key = f"{act['cmid']}:{bwid}"
            entry = self.manifest["posts"].get(key)
            if entry and abs_path(entry["path"]).exists():
                self.stats["post_exists"] += 1
                continue
            if self.dry:
                print(f"   + [글] {act['name']} / {posted} {title}")
                self.stats["post_planned"] += 1
                continue
            asoup = self.c.page(href)
            if asoup is None:
                continue
            post = self.parse_article(asoup)
            md_path = bdir / f"{posted or 'nodate'}_{sanitize(title, 60)}.md"
            meta = {"course_id": course["id"], "course": course["name"], "cmid": act["cmid"],
                    "activity": act["name"], "post": title, "part": "boards"}
            attached = [p for u in post["attachments"] if (p := self.fetch_file(u, bdir / filename_of(u), meta))]
            lines = [f"# {post['title'] or title}", "",
                     f"- 과목: {course['name']}", f"- 게시판: {act['name']}",
                     f"- 작성자: {post['writer']}", f"- 작성일: {post['date'] or posted}", f"- 링크: {href}", ""]
            if attached:
                lines += ["## 첨부", *[f"- {Path(p).name}  (`{p}`)" for p in attached], ""]
            lines += ["## 본문", "", post["body"], ""]
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text("\n".join(lines), encoding="utf-8")
            self.manifest["posts"][key] = {
                "url": href, "path": rel_path(md_path), "title": title, "date": post["date"] or posted,
                "attachments": attached, "fetched_at": datetime.now().isoformat(timespec="seconds"), **meta,
                "attachment_keys": [file_key(u) for u in post["attachments"] if ext_of(u) in C.ALLOWED_EXT],
            }
            self.save_manifest()
            self.stats["post_saved"] += 1
            print(f"   v [글] {md_path.relative_to(C.DATA_DIR)}")

    @staticmethod
    def parse_article(soup) -> dict:
        view = soup.select_one(".ubboard_view") or soup

        def info(cls: str) -> str:
            el = view.select_one(f".info .{cls}")
            if el is None:
                return ""
            label = el.select_one("span.title")
            if label is not None:
                label.extract()
            return text_of(el)

        content = view.select_one(".content")
        return {
            "title": text_of(view.select_one(".subject h3") or view.select_one(".subject")),
            "writer": info("writer"),
            "date": info("date"),
            "body": content.get_text("\n", strip=True) if content else "",
            "attachments": extract_pluginfiles(view),
        }

    # -- 과제 -----------------------------------------------------------
    def collect_assignment(self, course: dict, act: dict):
        soup = self.c.page(act["url"])
        if soup is None:
            return
        title = act.get("title") or act["name"]
        st = assignment_state(soup, date.today())
        if st["teacher"]:
            # 이 과목의 조교·교수 — 제출 상태 대신 채점 요약이 보인다. 남의 제출을 내 할 일로 올리지 않는다
            print(f"   - [과제] {title} — 채점 화면(이 과목의 조교·교수)이라 내 할 일에서 뺌")
            self.stats["assign_teacher"] += 1
            return
        intro = soup.select_one("#intro")
        status = parse_assignment_status(soup)
        adir = C.DATA_DIR / sanitize(course["name"]) / "과제"
        meta = {"course_id": course["id"], "course": course["name"], "cmid": act["cmid"], "activity": act["name"], "part": "assign"}
        attached = []
        if intro is not None:
            attached = [p for u in extract_pluginfiles(intro) if (p := self.fetch_file(u, adir / filename_of(u), meta))]
        done = assignment_done(st["state"], st["graded"])
        label = assignment_label(st["state"], st["graded"])
        info = {
            "course_id": course["id"], "course": course["name"], "cmid": act["cmid"],
            "name": title, "url": act["url"],
            "due": st["due"],
            "remaining": st["remaining"] or status.get("마감까지 남은 기한", ""),
            # 화면 글자(한국어 화면이면 e클래스 문구 그대로) — 완료 판정은 state·graded 로 한 done, 화면 표시는 label
            "submitted": status.get("제출 여부") or STATE_LABELS.get(st["state"], ""),
            "graded": status.get("채점 상황") or ("채점됨" if st["graded"] else "채점되지 않음"),
            "state": st["state"], "done": done, "label": label,
            "status": status, "description": intro.get_text("\n", strip=True) if intro else "",
            "attachments": attached, "fetched_at": datetime.now().isoformat(timespec="seconds"),
        }
        self.assignments.append(info)
        self.stats["assign"] += 1
        print(f"   * [과제] {title} — 마감 {info['due'] or '?'} / {label}")
        if self.dry:
            return
        lines = [f"# {title}", "", f"- 과목: {course['name']}",
                 f"- 마감: {info['due'] or '?'}  (남은 기한: {info['remaining'] or '?'})",
                 f"- 제출 여부: {label} / 채점: {info['graded'] or '?'}",
                 f"- 링크: {act['url']}", f"- 확인 시각: {info['fetched_at']}", ""]
        if attached:
            lines += ["## 첨부", *[f"- {Path(p).name}  (`{p}`)" for p in attached], ""]
        lines += ["## 설명", "", info["description"] or "(없음)", ""]
        adir.mkdir(parents=True, exist_ok=True)
        (adir / f"{sanitize(act['name'])}.md").write_text("\n".join(lines), encoding="utf-8")

    # -- 퀴즈 (마감 일시만, F6-R07 · 미결 Q1) ------------------------------
    def collect_quiz(self, course: dict, act: dict):
        """퀴즈 첫 화면에서 종료 일시만 읽는다. 캘린더 '다가오는 일정'이 빠뜨리는 퀴즈(기간이 먼 것·캘린더 비공개)도 잡는다."""
        try:
            soup = self.c.page(act["url"])
        except Exception as e:
            self._soft(act["name"], e)
            return
        if soup is None:
            return
        due = quiz_close(soup, date.today())
        title = act.get("title") or act["name"]
        self.quizzes.append({"course_id": course["id"], "course": course["name"], "cmid": act["cmid"],
                             "name": title, "url": act["url"], "due": due})
        self.stats["quiz"] += 1
        print(f"   * [퀴즈] {title} — 마감 {due or '?'}")

    # -- 동영상 (출석인정 마감 + 시청 여부) ---------------------------------
    def collect_videos(self, course: dict, acts: list[dict]):
        """동영상의 출석인정 마감(과목 화면에서 이미 읽음)과 시청 여부(진도 현황 한 번)를 모은다. 재생 화면은 열지 않는다.
        마감은 기간 전체가 아니라 **출석인정 기간의 끝**만 쓴다(사용자 요청 2026-10-02)."""
        vods = [a for a in acts if a["mod"] in C.VIDEO_MODULES]
        if not vods:
            return
        rows: list[dict] = []
        try:
            soup = self.c.page(C.VOD_PROGRESS_URL.format(course_id=course["id"]))
            if soup is not None:
                rows = parse_vod_progress(soup)
        except Exception as e:
            self._soft(f"{course['name']} 진도 현황", e)
        progress = match_vod_progress(vods, rows)
        for a in vods:
            p = progress.get(a["cmid"])
            title = a.get("title") or a["name"]
            if p:
                status = "시청 완료" if p["watched"] else f"미시청 · 진도율 {p['progress']:g}%"
                desc = f"출석인정 요구시간 {p['required']} / 콘텐츠 길이 {p['length']} · 진도율 {p['progress']:g}%"
            else:
                # 진도 현황에서 이 동영상을 못 찾았다 — '미시청'이라고 단정하지 않는다 (이름이 달라 짝을 못 지은 경우가 있었다)
                status = "시청 확인 불가"
                desc = f"콘텐츠 길이 {a.get('length') or '?'}" + (" · 진도 현황에서 이 동영상을 찾지 못했습니다" if rows
                                                                  else " · 진도 현황을 읽지 못했습니다")
            if a.get("vodStart"):
                desc += f"\n출석인정 기간 {a['vodStart']} ~ {a['vodEnd']} (마감만 캘린더에 올린다)"
            self.videos.append({"course_id": course["id"], "course": course["name"], "cmid": a["cmid"], "name": title,
                                "url": a["url"], "due": a.get("vodEnd", ""), "status": status, "description": desc,
                                "done": p["watched"] if p else None})
            self.stats["vod"] += 1
            print(f"   * [동영상] {title} — 출석인정 마감 {a.get('vodEnd') or '?'} / {status or '?'}")

    # -- 캘린더 ---------------------------------------------------------
    def collect_calendar(self) -> list[dict]:
        soup = self.c.page(C.CALENDAR_URL)
        if soup is None:
            return []
        events = parse_calendar(soup, date.today())
        self.stats["calendar_events"] = len(events)
        return events

    # -- 마감 일정 통합 --------------------------------------------------
    def write_deadlines(self, events: list[dict]):
        items = merge_deadlines(events, self.assignments, self.quizzes, self.courses_index, self.videos)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        save_json(C.DEADLINES_FILE, {"updated_at": now, "items": items})
        lines = [f"# 마감 일정  (갱신: {now})", "", "| 마감 | 과목 | 종류 | 항목 | 상태 |", "|---|---|---|---|---|"]
        for i in items:
            flag = "(지남) " if i["due"] < now else ""
            lines.append(f"| {flag}{i['due']} | {i['course']} | {i['type']} | [{i['name']}]({i['url']}) | {i['status']} |")
        (C.DATA_DIR / "deadlines.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return items


def resolve_course(name: str, courses: list[dict]) -> dict | None:
    """캘린더가 적은 과목 이름 → 과목. 캘린더는 '소프트웨어공학론' 처럼 분반·학수번호를 떼고 적는다(2026-09-30 실측)."""
    name = (name or "").strip()
    if not name:
        return None
    for c in courses:
        if c.get("name") == name:
            return c
    short = [c for c in courses if re.sub(r"\s*\[\d+\]\s*\([A-Za-z0-9]+\)\s*$", "", c.get("name", "")).strip() == name]
    return short[0] if len(short) == 1 else None


def _status_of(a: dict) -> str:
    """과제의 화면 상태 — label(제출 완료 · 채점 완료 · 임시 저장 (미제출) …), 예전 모양이면 e클래스 글자."""
    return a.get("label") or a.get("submitted", "") or ""


def _done_of(x: dict) -> dict:
    """{'done': bool} — 모르면 빈 dict (원장이 글자로 짐작한다)."""
    return {"done": bool(x["done"])} if x.get("done") is not None else {}


def merge_deadlines(events: list[dict], assignments: list[dict], quizzes: list[dict], courses: list[dict],
                    videos: list[dict] | None = None) -> list[dict]:
    """캘린더 일정 + 과제 + 퀴즈 + 동영상 → 마감 목록. 같은 활동(cmid)은 한 줄 — 과제 화면의 마감·상태가 캘린더보다 우선하고,
    동영상은 과목 화면의 출석인정 마감이 캘린더(시청 기간 전체)보다 우선한다.
    status 는 화면에 보일 상태(과제는 label), done 은 끝났는가(과제: 제출·채점 / 동영상: 시청, 모르면 없음) — 원장이 이것을 믿는다."""
    by_url = {a["url"]: a for a in assignments}
    vids = {v["url"]: v for v in videos or []}
    items = []
    for v in videos or []:
        if v["due"]:
            items.append({"due": v["due"], "start": "", "course": v["course"], "course_id": v["course_id"], "type": "동영상",
                          "name": v["name"], "url": v["url"], "cmid": v["cmid"], "status": v["status"], "source": "vod",
                          "description": v.get("description", ""), **_done_of(v)})
    vod_urls = {i["url"] for i in items}
    for e in events:
        if e["url"] in vod_urls:
            continue
        a = by_url.get(e["url"]) or {}
        v = vids.get(e["url"]) or {}            # 출석인정 기간을 못 읽은 동영상 — 캘린더 일정에 시청 여부를 얹는다
        c = resolve_course(e["course"], courses)
        items.append({"due": a.get("due") or e["end"], "start": e["start"],
                      "course": a.get("course") or (c or {}).get("name") or e["course"],
                      "course_id": a.get("course_id") or (c or {}).get("id", ""),
                      "type": e["type"], "name": e["name"], "url": e["url"], "cmid": e.get("cmid") or cmid_of(e["url"]),
                      "status": _status_of(a) or v.get("status", ""), "source": "calendar", **_done_of(a or v)})
    seen = {i["url"] for i in items}
    for a in assignments:
        if a["url"] in seen or not a["due"]:
            continue
        items.append({"due": a["due"], "start": "", "course": a["course"], "course_id": a["course_id"], "type": "과제",
                      "name": a["name"], "url": a["url"], "cmid": a["cmid"], "status": _status_of(a), "source": "assign",
                      **_done_of(a)})
        seen.add(a["url"])
    for q in quizzes:
        if q["url"] in seen or not q["due"]:
            continue
        items.append({"due": q["due"], "start": "", "course": q["course"], "course_id": q["course_id"], "type": "퀴즈",
                      "name": q["name"], "url": q["url"], "cmid": q["cmid"], "status": "", "source": "quiz"})
        seen.add(q["url"])
    items.sort(key=lambda i: i["due"])
    return items


# ---------------------------------------------------------------- 실행

@dataclass
class Result:
    code: int
    counts: dict = field(default_factory=dict)
    error: str | None = None
    full: bool = False              # 전체 과목·과제·마감을 봤다 → 원장이 '사라진 과제'를 판정해도 된다 (F6-R23)
    partial: bool = False
    warnings: list[str] = field(default_factory=list)
    error_kind: str | None = None


def _c3_login():
    """C3_Login_agent 의 login 패키지 (세션 파일 · reauthenticate · session_ok)."""
    if not (C.C3_AGENT_DIR / "login" / "__init__.py").exists():
        raise RuntimeError(f"C3_Login_agent 가 없습니다: {C.C3_AGENT_DIR}")
    if str(C.C3_AGENT_DIR) not in sys.path:
        sys.path.insert(0, str(C.C3_AGENT_DIR))
    import login                    # type: ignore[import-not-found]
    return login


def _probe(p) -> None:
    """e클래스에 닿는지 먼저 본다 — 인터넷이 없을 때 '세션 만료'로 잘못 알리지 않게."""
    req = p.request.new_context(user_agent=C.USER_AGENT, timeout=20_000)
    try:
        req.get(C.BASE_URL, max_redirects=0)
    except Exception as e:
        raise NetworkError(str(e)[:200]) from e
    finally:
        req.dispose()


def run(dry_run: bool = False, courses_only: list[str] | None = None, only: set[str] | None = None) -> Result:
    """수집 한 번. 잠금·기록은 runner 몫이고 여기서는 결과(code·건수)만 돌려준다."""
    only = set(only or ALL_PARTS)
    login = _c3_login()
    login.config.use_browsers()     # C3 의 Chromium — Playwright 드라이버가 뜨기 전에 정해야 자식 프로세스가 물려받는다
    from playwright.sync_api import sync_playwright

    if not login.STATE_FILE.exists() and not login.CRED_FILE.exists():
        print("학교 로그인 기록이 없습니다. 화면의 '로그인 창 열기'로 먼저 로그인하세요.")
        return Result(C.EXIT_LOGIN, error="로그인 기록 없음")
    C.ensure_dirs()
    s = None
    c = None
    try:
        with sync_playwright() as p:
            _probe(p)

            def new_req():
                kw = {"user_agent": C.USER_AGENT, "timeout": 60_000}
                if login.STATE_FILE.exists():
                    kw["storage_state"] = str(login.STATE_FILE)
                return p.request.new_context(**kw)

            req = new_req()
            if not login.session_ok(req):
                req.dispose()
                print("e클래스 세션 만료 → 재인증 시도 (C3_Login_agent)...")
                if not login.reauthenticate(p):
                    _probe(p)        # 재인증 도중 네트워크가 끊긴 것이면 로그인 문제로 알리지 않는다
                    print("자동 재인증 실패. '로그인 창 열기'로 한 번 로그인하세요.")
                    return Result(C.EXIT_LOGIN, error="세션 만료 — 자동 재인증 실패 (로그인 필요)")
                req = new_req()
            c = Client(req)
            s = Sync(c, load_manifest(), dry_run)

            courses = find_courses(c)
            if courses is None:
                print("과목 목록 화면을 알아보지 못했습니다. config.COURSE_LIST_URLS 를 확인하세요 (e클래스 화면 구조가 바뀌었을 수 있습니다).")
                return Result(C.EXIT_ERROR, error="과목 목록을 찾지 못했습니다 — 화면 구조 변경 의심")
            if not courses:
                # 휴학 · 방학 중 학기 전환처럼 이번 학기 수강 과목이 없는 학생 — 오류로 알리지 않고 빈 목록으로 끝낸다 (G7)
                print("이번 학기 수강 과목이 없습니다 — 과제·자료 없이 캘린더 일정만 봅니다.")
            if courses_only:
                courses = [x for x in courses if x["id"] in courses_only]

            # 이전 실패 중 시도 횟수가 적은 파일부터 처리해 특정 파일이 뒤의 대기를 독점하지 않게 한다.
            s.retry_pending_files(courses, only)

            for course in courses:
                print(f"\n== [{course['id']}] {course['name']}")
                acts = find_activities(c, course)
                counts = Counter(a["mod"] for a in acts.values())
                print("   활동:", ", ".join(f"{k}x{v}" for k, v in counts.most_common()) or "없음")
                s.courses_index.append({**course, "activities": list(acts.values())})
                for act in acts.values():
                    mod = act["mod"]
                    if mod in C.RESOURCE_MODULES and "files" in only:
                        s.collect_files(course, act)
                    elif mod == "ubboard" and "boards" in only:
                        if any(k in act["name"].lower() for k in C.BOARD_INCLUDE):
                            try:
                                s.collect_board(course, act)
                            except Exception as e:
                                s._soft(act["name"], e)
                        else:
                            s.stats["board_excluded"] += 1
                    elif mod == "assign" and "assign" in only:
                        try:
                            s.collect_assignment(course, act)
                        except Exception as e:
                            s._soft(act["name"], e)
                    elif mod == "quiz" and "assign" in only:
                        s.collect_quiz(course, act)
                if "assign" in only:
                    s.collect_videos(course, list(acts.values()))

            events = s.collect_calendar() if "deadlines" in only else []
            if not courses_only:
                save_json(C.COURSES_FILE, s.courses_index)
            # 메타데이터 JSON 은 --dry-run 에서도 갱신한다 (파일·글만 안 받는다). 과목을 골라 돌렸으면 전체 목록을 덮어쓰지 않는다.
            items = []
            if "assign" in only and not courses_only:
                save_json(C.ASSIGNMENTS_FILE, s.assignments)
            if "deadlines" in only and not courses_only:
                items = s.write_deadlines(events)
                print(f"\n== 마감 일정 {len(items)}건 -> data/deadlines.md")
                for i in items[:10]:
                    print(f"   {i['due']}  {i['course'][:18]:18s} {i['type']:6s} {i['name'][:40]}  {i['status']}")
            s.retry_pending_files(courses, only)
            req.dispose()
    except SessionExpired:
        print("\n수집 도중 세션이 만료되었습니다. 다음 실행에서 자동 재인증을 시도합니다.")
        return Result(C.EXIT_LOGIN, _counts(s, c), error="수집 도중 세션 만료")
    except Exception as e:                                  # noqa: BLE001
        if is_network_error(e):
            kind = network_error_kind(e)
            message = "e클래스 요청 시간이 초과되었습니다." if kind == "timeout" else "e클래스 서버 연결 요청에 실패했습니다."
            print(f"\n{message}")
            return Result(C.EXIT_NETWORK, _counts(s, c), error=message, error_kind=kind)
        raise

    counts = _counts(s, c)
    counts["deadlines"] = len(items)
    print("\n완료:", ", ".join(f"{k}={v}" for k, v in sorted(s.stats.items())) or "변경 없음", f"(요청 {c.requests}회)")
    full = not courses_only and {"assign", "deadlines"} <= only and not s.stats["error"]
    pending = counts["attachmentPending"]
    warnings = [f"과목·과제 정보는 저장했습니다. 첨부파일 {pending}건은 다음 동기화에서 다시 시도합니다."] if pending else []
    return Result(C.EXIT_OK, counts, full=full, partial=bool(pending), warnings=warnings)


def _counts(s: Sync | None, c: Client | None) -> dict:
    if s is None:
        return {}
    return {"courses": len(s.courses_index), "assignments": len(s.assignments), "quizzes": len(s.quizzes),
            "videos": len(s.videos),
            "files": s.stats.get("downloaded", 0), "posts": s.stats.get("post_saved", 0),
            "errors": s.stats.get("error", 0), "requests": c.requests if c else 0,
            "attachmentFailures": s.stats.get("attachment_failed", 0),
            "attachmentPending": sum(1 for p in s.manifest["pending_files"].values()
                                     if (s._active_course_ids is None or p["meta"].get("course_id") in s._active_course_ids)
                                     and p["meta"].get("part", "boards" if "post" in p["meta"] else "files") in s._selected_parts),
            "attachmentSkipped": s.stats.get("attachment_skipped", 0)}
