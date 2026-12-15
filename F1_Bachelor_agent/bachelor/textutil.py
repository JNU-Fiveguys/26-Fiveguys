"""텍스트·날짜 유틸 — 한국식 날짜·기간 찾기, 제목 정규화, 해시, 근거 검증.

표준 라이브러리만 쓴다 (백엔드가 import 해도 추가 설치가 필요 없게).

학교 공지에서 실제로 보이는 표기 (2026-09 실측):
    2026. 10. 1.(목) ~ 10. 2.(금) 16:00         2026. 9. 15.(화) 10:00 ~ 9. 16.(수)18:00
    2026. 8. 18.( 화 ) ~ 10. 28.( 수 )           '26. 9. 2.(수) 09:00 ~ 9. 9.(수) 18:00
    2026. 9. 21.(월) ~ 9.30(수)                  8.7.(4학년), 8.10.(3학년), 8.13~14(전학년 공통)
    (~10.14.)                                    2026년 9월 30일(수) 오후 6시
2026-11 실측으로 더한 것 (전 학과 게시판 · 학사안내 첨부 PDF):
    ‘26.11.23.(월) 10:00 ~ 11.27.(금) 17:00      여는 따옴표(‘)로 쓴 두 자리 연도 — 예전엔 앞 날짜를 통째로 놓쳤다
    26.11.28. · 26년 11월 28일                   따옴표 없는 두 자리 연도 (20~39 로 시작하고 뒤에 월·일이 이어질 때만)
    기간:2026. 1. 9.(금)                         쌍점 바로 뒤의 날짜
    12.01.(화) ~ 12.02.(수) 09:00 ~ 16:00        기간 뒤의 하루 시간대 → 시작 09:00 · 끝 16:00
    3.3.(화) ∼ 3.10.(화)                         연도가 없어도 요일이 달력과 맞으면 연도를 확인한 것으로 본다
걸러야 하는 것: '수업일수 1/4' · '평점 3.5/4.5' · 전화번호 · '2일간' · '붙임2.7.' 같은 문서 번호.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

# ── 문자열 ──────────────────────────────────────────────────

WS = re.compile(r"[ \t 　]+")

# 눈에 안 보이는 글자 — 폭 없는 공백(U+200B, 게시판 편집기가 줄 앞에 넣는다)·폭 없는 이음/끊음·단어 이음·BOM·부드러운 하이픈.
# 이름표 앞에 끼면 번호·글머리를 못 뗀다 ('​ 4. 신청 기한' 이 그대로 일정 이름이 됐다).
_HIDDEN = re.compile("[" + "".join(map(chr, (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD))) + "]")


def nfkc(s: str) -> str:
    return _HIDDEN.sub("", unicodedata.normalize("NFKC", s or ""))


def squash(s: str) -> str:
    """공백·기호를 뺀 소문자 — 근거 인용 비교용."""
    return re.sub(r"[\s\W_]+", "", nfkc(s)).lower()


def short_hash(*parts: str, n: int = 10) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update((p or "").encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:n]


def tidy(s: str) -> str:
    """괄호 안쪽 공백 '( 미등록 )' → '(미등록)', 연속 공백 한 칸."""
    s = WS.sub(" ", nfkc(s)).strip()
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    return s


# 제목 앞의 말머리 — '[학사안내]' '【학사】' '<공지>' '(필독)' '★' … 학과 게시판마다 쓰는 모양이 다르다
_TAGS = re.compile(
    r"^\s*(?:(?:\[[^\]]*\]|【[^】]*】|<[^>]{1,12}>"
    r"|\(\s*(?:필독|중요|긴급|재공지|재안내|재공고|수정|변경|추가|연장|공지|안내|학사|학부|대학원|전체)[^)]{0,8}\)"
    r"|[★☆■□▶▷◆◇※●○◎♥♡✔‼❗!]+)\s*)+")
# 제목 끝의 알림 말 — '신청 안내' 를 통째로 떼면 '수강신청 안내' 가 '수강' 이 된다 → '안내' 만 뗀다
_TAIL_WORDS = re.compile(r"\s*(?:실시\s*안내|시행\s*안내|안내|공고|공지|알림|실시|알려드립니다)\s*$")
_TITLE_DATE = re.compile(r"\(\s*[~∼]?\s*[\d.\s~∼/]+\s*\)")   # 제목 끝의 '(~10.14.)' · '(9.4.~ 9.6.)'
# 제목에 덧붙인 날짜 꼬리 — '(~11.10까지 사전신청)' '[~11.10.(화)]' '(11월 20일)' '(24.1.25.자 변경)'. '(2027년 2월)' 처럼 일(日)이 없는 것은 남긴다
_TITLE_DATE_NOTE = re.compile(r"[\[(]\s*[~∼]?\s*(?:20\d{2}\s*[.년]\s*)?\d{1,2}\s*[./월]\s*\d{1,2}[^\[\]()]{0,16}[\])]")


def clean_post_title(title: str) -> str:
    """공지 제목 → 일정 이름. '[학사안내] 2026학년도 제2학기 최종 등록 공고' → '제2학기 최종 등록'."""
    t = re.sub(r"\[{2,}", "[", re.sub(r"\]{2,}", "]", tidy(title)))      # '[[공지]]' 처럼 겹친 말머리
    t = _TAGS.sub("", t)
    t = _TITLE_DATE.sub("", t)
    t = _TITLE_DATE_NOTE.sub("", re.sub(r"\(\s*[월화수목금토일]\s*\)", "", t))
    t = re.sub(r"^20\d{2}\s*학년도\s*", "", t)
    t = re.sub(r"\(홈페이지\s*게시용\)", "", t)
    for _ in range(3):
        t2 = _TAIL_WORDS.sub("", t)
        if t2 == t:
            break
        t = t2
    return t.strip(" -·:") or tidy(title)


def normalize_title(title: str) -> str:
    """같은 일정인지 비교하는 키. 말머리·학년도·공백·기호·'기간/안내' 같은 꼬리말을 뺀다. (4학년) 같은 괄호 안 글자는 남긴다."""
    t = nfkc(title).lower()
    t = _TAGS.sub("", t)
    t = re.sub(r"\[[^\]]*\]", "", t)
    t = re.sub(r"20\d{2}\s*학년도", "", t)
    t = re.sub(r"['’‘](\d{2})\s*년", r"20\1년", t)            # "('26년 8월)" = "(2026년 8월)"
    t = re.sub(r"제\s*(\d)\s*학기", r"\1학기", t)
    t = re.sub(r"\(\s*[월화수목금토일]\s*\)", "", t)
    t = re.sub(r"[^0-9a-z가-힣]+", "", t)
    for _ in range(2):
        t = re.sub(r"(안내|공고|실시|알림|기간|일정)$", "", t)
    return t


# ── 날짜 찾기 ───────────────────────────────────────────────

_WD = r"[월화수목금토일]"
_WD_INDEX = {c: i for i, c in enumerate("월화수목금토일")}          # date.weekday() 와 같은 순서
_YEAR_MARK = "['’‘" + chr(0x60) + chr(0xB4) + chr(0x2032) + "]"     # 두 자리 연도 앞의 따옴표 — ' ’ ‘ ` ´ ′ (여는 따옴표로 쓰는 문서가 많다)
_PAREN = rf"\(\s*(?:(?P<wd>{_WD})(?:요일)?|\d\s*학년|전\s*학년[^)]{{0,12}})\s*\)"
_TIME = (r"(?:(?P<ampm>오전|오후)\s*)?(?P<h>[01]?\d|2[0-3])\s*"
         r"(?::\s*(?P<mi>[0-5]\d)|시(?:\s*(?P<mi2>[0-5]?\d)\s*분)?)")
_MD_AHEAD = r"(?:1[0-2]|0?[1-9])\s*[.월]\s*(?:3[01]|[12]\d|0?[1-9])(?!\d)"

DATE_RE = re.compile(
    r"(?<![\d./])(?<!\d:)"                                           # '기간:2026. 1. 9.' 는 읽고 '10:11.30' 같은 시각 뒤는 읽지 않는다
    rf"(?:(?P<y>20\d{{2}}|{_YEAR_MARK}\s?\d{{2}})\s*(?:[.\-/]|년)\s*"
    rf"|(?P<y2>[23]\d)\s*(?:\.|년)\s*(?={_MD_AHEAD}))?"              # '26.11.28.' — 20~39 는 월이 될 수 없으니 연도다
    r"(?P<m>1[0-2]|0?[1-9])\s*(?P<sep>[.\-/]|월)\s*"
    r"(?P<d>3[01]|[12]\d|0?[1-9])(?!\d)"
    r"(?P<tail>\s*일)?(?P<dot>\s*\.)?"
    rf"(?P<paren>\s*{_PAREN})?"
    rf"(?:\s*,?\s*{_TIME})?"
)
_RANGE_SEP = r"(?:~|∼|〜|-|–|—|‐|‑|−|―)"
DAY_ONLY_RE = re.compile(
    rf"^\s*{_RANGE_SEP}\s*(?P<d>3[01]|[12]\d|0?[1-9])(?!\d)(?!\s*[.\-/월]\s*\d)(?!\s*[:시])\s*일?\.?"
    rf"(?:\s*{_PAREN})?(?:\s*,?\s*{_TIME})?"
)
TIME_ONLY_RE = re.compile(rf"^\s*{_RANGE_SEP}\s*{_TIME}")
_SEP_BETWEEN = re.compile(rf"{_RANGE_SEP}|부터|에서")
# 날짜가 아니라 문서 번호 — '붙임2.7.' '별표 1.2.' '표 3.1.' ('발표 11.6.' 의 '표' 는 아니다)
_DOC_REF = re.compile(r"(?:붙임|별첨|별표|별지|(?<![가-힣])(?:표|그림|서식|양식))\s*$")
YEAR_WINDOW = 3                       # 따옴표 없는 두 자리 연도는 글이 쓰인 해에서 이만큼 안쪽일 때만 연도로 본다


@dataclass
class Span:
    """글 안에서 찾은 날짜 하나 또는 기간 하나."""
    start: date
    start_time: Optional[str]          # 'HH:MM'
    end: Optional[date]                # 마지막 날(포함). 하루짜리면 None
    end_time: Optional[str]
    pos: int                           # 원문에서 시작 위치
    pos_end: int
    year_explicit: bool                # 시작 날짜에 연도가 적혀 있었나
    deadline: bool = False             # '~까지' 처럼 끝만 있는 표기 — start 가 그 마감일이다
    from_only: bool = False            # '~부터' '이후' 처럼 시작만 있는 표기
    weekday_ok: Optional[bool] = None  # 적힌 요일이 달력과 맞나 (None = 요일이 안 적혔다)
    year_fixed: bool = False           # 적힌 연도가 요일과 안 맞아 앞뒤 해로 고쳐 읽었다 ('2025. 1. 6.(화)' → 2026)
    weekdays: int = 0                  # 요일이 적힌 날짜 수 (기간이면 0~2) — OCR 로 읽은 기간은 양쪽 다 요일로 확인돼야 믿는다

    @property
    def verified(self) -> bool:
        """날짜마다 요일이 적혀 있고 모두 달력과 맞는가 — 숫자를 잘못 읽었을 가능성이 거의 없다."""
        return self.weekday_ok is True and self.weekdays >= (2 if self.end is not None and self.end != self.start else 1)

    @property
    def is_period(self) -> bool:
        return self.end is not None and self.end > self.start

    @property
    def has_time(self) -> bool:
        return bool(self.start_time or self.end_time)


def _time_of(m: re.Match) -> Optional[str]:
    h = m.groupdict().get("h")
    if h is None:
        return None
    hh = int(h)
    mi = m.groupdict().get("mi") or m.groupdict().get("mi2") or "0"
    if m.groupdict().get("ampm") == "오후" and hh < 12:
        hh += 12
    return f"{hh:02d}:{int(mi):02d}"


def _year_of(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    raw = re.sub(r"\D", "", raw)
    return int(raw) if len(raw) == 4 else 2000 + int(raw)


def _guess_year(month: int, ctx_year: int, ctx_month: int) -> int:
    """연도 없는 날짜의 연도 — 글이 쓰인 달과 너무 멀면 앞뒤 해로 넘긴다 (12월 글의 '1. 5.' → 다음 해)."""
    diff = month - ctx_month
    if diff < -5:
        return ctx_year + 1
    if diff > 6:
        return ctx_year - 1
    return ctx_year


def _mkdate(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None          # 2월 30일 같은 없는 날짜


def _weekday_ok(d: Optional[date], wd: Optional[str]) -> Optional[bool]:
    if d is None or not wd:
        return None
    return d.weekday() == _WD_INDEX[wd]


def _accept(text: str, m: re.Match) -> bool:
    """연도 없는 'm.d' 가 정말 날짜인가 — 표지(끝 점·요일·월/일·범위 기호)가 하나는 있어야 한다."""
    before = text[max(0, m.start() - 8):m.start()]
    after = text[m.end():m.end() + 3]
    if m["sep"] == "/" and (re.match(r"\s*선", text[m.end("d"):m.end("d") + 3]) or "수업일수" in before):
        return False           # '수업일수 1/4선'
    if m["y"] or m["y2"]:
        return True
    if _DOC_REF.search(before):
        return False           # '붙임2.7.성적인정 방법 참조'
    if m["dot"] or m["paren"] or m["tail"] or m["sep"] == "월":
        return True
    if re.search(rf"{_RANGE_SEP}\s*$", before) or re.match(rf"\s*(?:{_RANGE_SEP}|까지|부터)", after):
        return True
    return False


def find_spans(text: str, ctx: date) -> list[Span]:
    """text 안의 날짜·기간을 순서대로. ctx 는 연도를 추정할 기준(공지 게시일 등).

    - 연도가 없으면 ctx(또는 같은 줄 앞쪽에 나온 연도)를 물려받는다.
    - 두 날짜 사이에 '~' '부터' 가 있으면(표 칸 경계 ' | ' 는 넘지 않음) 기간으로 묶는다.
    - '8.13~14' 처럼 뒤쪽이 일(日)만 있거나 '10:00 ~ 17:00' 처럼 시각만 있으면 앞 날짜의 연·월을 물려받는다.
    - '12.1.(화) ~ 12.2.(수) 09:00 ~ 16:00' 처럼 기간 뒤에 시간대가 오면 시작 09:00 · 끝 16:00 으로 읽는다.
    - 요일이 적혀 있으면 달력과 맞는지 본다(weekday_ok) — 연도를 추정했어도 맞으면 믿을 수 있고, 안 맞으면 어딘가 틀린 것이다.
    """
    text = nfkc(text)
    year_ctx, month_ctx = ctx.year, ctx.month
    hits: list[tuple[re.Match, date, bool]] = []
    for m in DATE_RE.finditer(text):
        if not _accept(text, m):
            continue
        y = _year_of(m["y"])
        if y is None and m["y2"]:
            y = 2000 + int(m["y2"])
            if abs(y - ctx.year) > YEAR_WINDOW:
                continue
        explicit = y is not None
        if y is None:
            y = _guess_year(int(m["m"]), year_ctx, month_ctx)
        d = _mkdate(y, int(m["m"]), int(m["d"]))
        if d is None:
            continue
        if explicit:
            year_ctx, month_ctx = d.year, d.month
        hits.append((m, d, explicit))

    spans: list[Span] = []
    i = 0
    while i < len(hits):
        m, d, explicit = hits[i]
        st = _time_of(m)
        end: Optional[date] = None
        et: Optional[str] = None
        pos_end = m.end()
        joined = False
        end_wd: Optional[str] = None
        if i + 1 < len(hits):
            m2, d2, _ = hits[i + 1]
            between = text[m.end():m2.start()]
            if "|" not in between and len(between) <= 40 and _SEP_BETWEEN.search(between):
                end, et, pos_end = d2, _time_of(m2), m2.end()
                if end < d:                       # '12. 28. ~ 1. 8.' — 해가 넘어간다
                    end = _mkdate(end.year + 1, end.month, end.day) or end
                end_wd = m2["wd"]
                joined = True
                tw = TIME_ONLY_RE.match(text[pos_end:])
                if tw and st is None and et is not None:      # 기간 뒤의 하루 시간대 '… 09:00 ~ 16:00'
                    st, et, pos_end = et, _time_of(tw), pos_end + tw.end()
        if not joined:
            rest = text[m.end():]
            dm = DAY_ONLY_RE.match(rest)
            tm = TIME_ONLY_RE.match(rest)
            if dm:
                end = _mkdate(d.year, d.month, int(dm["d"]))
                if end and end < d:               # '1. 30. ~ 2.' 같은 달 넘김은 없다고 본다 → 다음 달
                    nm = d.month % 12 + 1
                    end = _mkdate(d.year + (d.month == 12), nm, int(dm["d"]))
                et = _time_of(dm)
                end_wd = dm["wd"]
                pos_end = m.end() + dm.end()
            elif tm and st:
                end, et, pos_end = d, _time_of(tm), m.end() + tm.end()

        # 요일 확인 — 적힌 요일이 하나라도 달력과 다르면 False
        checks = [c for c in (_weekday_ok(d, m["wd"]), _weekday_ok(end, end_wd)) if c is not None]
        wd_ok: Optional[bool] = all(checks) if checks else None
        fixed = False
        if wd_ok is False and explicit:
            # 적힌 연도가 틀린 경우 ('2025. 1. 6.(화) ~ 2025. 1. 9.(금)' — 12월에 쓴 글의 다음 해 1월). 앞뒤 해에서 요일이
            # 모두 맞고 그쪽이 글 쓴 날에 훨씬 가까울 때만 고쳐 읽는다 — 요일 쪽이 틀린 흔한 오타는 건드리지 않는다.
            for delta in (1, -1):
                d2 = _mkdate(d.year + delta, d.month, d.day)
                e2 = _mkdate(end.year + delta, end.month, end.day) if end else None
                alt = [c for c in (_weekday_ok(d2, m["wd"]), _weekday_ok(e2, end_wd)) if c is not None]
                if d2 and alt and all(alt) and abs((d2 - ctx).days) + 150 < abs((d - ctx).days):
                    d, end, wd_ok, fixed = d2, (e2 if end else None), True, True
                    break

        before = text[max(0, m.start() - 4):m.start()]
        after = text[pos_end:pos_end + 7]
        lead = bool(re.search(rf"{_RANGE_SEP}\s*$", before))
        deadline = end is None and (lead or bool(re.search(r"까지|마감|이전", after)))
        from_only = end is None and not deadline and bool(
            re.match(rf"\s*(?:부터|이후|{_RANGE_SEP}\s*(?![\d'’‘(]))", text[pos_end:pos_end + 6]))
        if end == d and et is None:
            end = None
        spans.append(Span(start=d, start_time=st, end=end, end_time=et, pos=m.start(), pos_end=pos_end,
                          year_explicit=explicit, deadline=deadline, from_only=from_only, weekday_ok=wd_ok,
                          year_fixed=fixed, weekdays=len(checks)))
        i += 2 if joined else 1
    return spans


def iso_date(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


def parse_iso_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def add_days(d: date, n: int) -> date:
    return d + timedelta(days=n)


# ── 게시판 주소 ─────────────────────────────────────────────

_BOARD_PATH = re.compile(r"/bbs/(?P<site>[\w-]+)/(?P<board>\d+)(?:/|$)")


def parse_board_url(url: str) -> Optional[dict]:
    """학과·단과대 홈페이지 게시판 주소 → 게시판 설명 {kind, base, …}. 읽을 줄 아는 형식이 아니면 None.

    K2Web      'https://aisw.jnu.ac.kr/bbs/aisw/64/artclList.do?bbsOpenWrdSeq=236' → aisw / 64 / 말머리 236
               (말머리는 사이트에 따라 bbsOpenWrdSeq 또는 bbsClSeq 로 온다)
    그누보드    'https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice'
    coursemos  'https://ile.jnu.ac.kr/ko/division/notice'
    의과대학    'https://medicine.jnu.ac.kr/board/?board=xm_22&site=medicine_jnu&mn=343'
    """
    from urllib.parse import parse_qs, urlparse
    u = urlparse((url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        return None
    base = f"{u.scheme}://{u.netloc}"
    q = parse_qs(u.query)
    m = _BOARD_PATH.search(u.path)
    if m:
        param = next((k for k in ("bbsOpenWrdSeq", "bbsClSeq") if q.get(k, [""])[0]), None)
        return {"kind": "k2web", "base": base, "site": m["site"], "board": m["board"],
                "category": q[param][0] if param else None, "categoryParam": param}
    none = {"category": None, "categoryParam": None}
    if u.path.endswith("/bbs/board.php") and q.get("bo_table", [""])[0]:
        return {"kind": "gnuboard", "base": base, "table": q["bo_table"][0], **none}
    if u.path.rstrip("/") == "/board" and q.get("board", [""])[0] and q.get("site", [""])[0] and q.get("mn", [""])[0]:
        return {"kind": "xmboard", "base": base, "site": q["site"][0], "board": q["board"][0], "mn": q["mn"][0], **none}
    if re.fullmatch(r"/[a-z]{2}/[\w/-]*notice/?", u.path):
        return {"kind": "coursemos", "base": base, "path": u.path.rstrip("/"), **none}
    return None


# ── 근거 검증 ───────────────────────────────────────────────

def is_grounded(quote: str, source_text: str, min_len: int = 6) -> bool:
    """근거 인용이 원문에 실제로 있는가 (공백·기호 차이만 무시). 없으면 모델이 지어낸 값일 수 있다 → 버린다 (F1-R12).

    날짜를 이 인용문에서 다시 읽으므로 '앞 절반만 맞으면 인정' 같은 느슨한 비교를 하지 않는다 — 날짜 부분이 다를 수 있다.
    """
    q, s = squash(quote), squash(source_text)
    return len(q) >= min_len and q in s
