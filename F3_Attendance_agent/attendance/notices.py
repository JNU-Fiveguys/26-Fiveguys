"""e클래스 과목 공지에서 휴강·종강 찾기 — 표준 라이브러리만. F6 e클래스 수집이 모은 글을 읽기만 한다.

원천: F6_Eclass_agent/data/manifest.json 의 posts(과목 id · 게시판 · 작성일 · .md 경로)와 그 .md(제목 + 본문).
      F6 는 이름에 '공지'·'자료'가 들어간 게시판만 모은다(F6_Eclass_agent/eclass/config.py BOARD_INCLUDE).

① 휴강 (2026-09-29 수정 ③) — '휴강'이 들어간 줄마다 날짜를 찾는다 (2026-09-28 실제 공지 4건으로 맞춤)
    '9월 17일 목요일 휴강'              → 9/17
    '오늘 수업 휴강(9/16)'              → 9/16 (날짜가 있으면 그것, '오늘'은 작성일)
    '금일 수업은 휴강하겠습니다'         → 작성일
    '다음 주 화요일 휴강' · '이번 주 휴강' → 작성일 기준 그 요일 / 그 주 전체
    '9월 16일~18일 휴강'                → 기간 (14일까지)
    '10월 26일 / 28일 휴강' · '이번주 13, 15일은 휴강' → 10/26·10/28 · 그 주의 13·15일 (2026-11-27 점검 — 일만 이어 쓴 날)
    '09월 23일: 팀별 활동 (수업 없음)'   → 9/23 ('휴강' 말 없이 수업이 없다고 한 날, 날짜가 있을 때만 · 대면/온라인 바꿈은 아님)
    '휴강 없이 정상 수업' · '휴강 취소'   → 건너뛴다(부정)
    '9월 17일 휴강, 보강은 9월 24일'     → '보강…' 구절의 날짜는 빼고 9/17 만
  휴강 줄에 날짜가 없으면 같은 글 제목의 날짜를 쓴다. 그래도 없으면 '확인 필요'(hints)로 화면에 링크만 띄운다.
  찾은 날짜가 그 과목의 수업일이 아니면 sessions.build 가 버린다(수업일에만 휴강을 건다).

② 종강 (2026-11-27 추가) — 학사일정보다 일찍 끝나는 과목. **마지막 수업 날**을 찾고, 그 뒤 회차는 모두 휴강이 된다
   (sessions.build · service.early_end). 구절(문장)마다 날짜 표현을 자리표 ⟨n⟩ 으로 바꾼 뒤 '날짜 ↔ 종강 말' 짝을 찾는다.
    '12월 9일(수) 수업을 끝으로 종강합니다' · '12/9 종강'      → 12/9
    '종강일: 12월 9일' · '종강은 12/9' · '종강이 12월 16일로 연기' → 12/9 · 12/16
    '12월 15일 기말고사를 끝으로 종강'                        → 12/15
    '기말고사를 끝으로 종강합니다' + 다른 줄 '기말고사: 12월 15일' → 12/15 (같은 글의 기말 날짜)
    '12월 9일이 마지막 수업입니다' · '마지막 수업은 12월 9일'     → 12/9
    '수업은 12월 9일까지 진행합니다'                          → 12/9
    '기말고사(12/15) 이후 수업은 없습니다'                     → 12/15
    '12월 14일부터 수업이 없습니다' · '…부터 남은 수업은 모두 휴강' → 12/13 (그날부터 없음)
    '오늘 수업으로 종강' · '이번 주 수업을 끝으로' · '14주차 수업을 끝으로 종강' → 작성일 · 그 주 일요일 · 학기 14주차 일요일
    '종강했습니다' · '남은 수업은 모두 휴강합니다'(날짜 없이)       → 작성일
    '조기 종강은 취소되었습니다' · '종강하지 않습니다'            → 앞선 종강 공지를 무른다(cancel)
  건너뛰는 것: 종강파티·종강총회 · '지난 마지막 수업에서 말씀드린' · '종강 후 성적 공개는 12월 28일'(종강 뒤에 딸린 날짜) ·
              '이후 대면 수업은 없습니다'(대면·온라인 이야기) · '12월 9일부터 2주간 수업이 없습니다'(잠깐 쉬는 것)
  제목에 '종강'이 있는데 날짜를 못 찾으면 '확인 필요'(hints, kind=end)로 링크만 띄운다.
  학기 범위 · 주차 → 날짜 · 여러 공지 중 무엇을 쓸지 · '너무 이른 종강' 확인은 학기를 아는 service.early_end 가 한다.

결과는 manifest 가 바뀔 때만 다시 읽는다(수정 시각·크기로 캐시).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from . import config as C

_CANCEL = re.compile(r"휴\s*강")
_NEGATE = re.compile(r"휴\s*강\s*(?:을|은|는|이)?\s*(?:하지\s*않|안\s*[하합]|없|취소|아님|철회)|정상\s*(?:수업|진행)|휴강\s*없이")
_MAKEUP_CLAUSE = re.compile(r"보\s*강[^,.\n]*")
_KO_RANGE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:\s*\([월화수목금토일]\))?\s*[~\-–]\s*(?:(\d{1,2})\s*월\s*)?(\d{1,2})\s*일")
_KO_DATE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
# '10월 26일 / 28일' · '9월 16일, 17일' · '12월 8일(화)과 10일(목)' — 뒤에 일만 이어 쓴 날은 앞의 달 (2026-11-27 점검:
# 운영체제·컴퓨터네트워크 공지 '10월 26일 / 28일 수업은 제 출장으로 인해 휴강입니다'에서 28일을 놓쳤다)
_KO_LIST = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:\s*\([월화수목금토일]\))?"
                      r"((?:\s*(?:[/,·]|과|와|및|그리고)\s*(?:\d{1,2}\s*월\s*)?\d{1,2}\s*일(?:\s*\([월화수목금토일]\))?)+)")
_LIST_DAY = re.compile(r"(?:(\d{1,2})\s*월\s*)?(\d{1,2})\s*일")
# '이번주 13, 15일은 휴강' — 주를 말하고 일만 적은 날 (2026-11-27 점검: 오픈소스소프트웨어 공지. 예전엔 그 주 전체로 잡았다)
_WEEK_DAYS = re.compile(r"(이번\s*주|금주|다음\s*주|차주)\s*((?:\d{1,2}\s*일?\s*(?:\([월화수목금토일]\))?\s*(?:[,/·]|과|와|및)\s*)*\d{1,2})"
                        r"\s*일")
# '09월 23일: 팀별 활동 (수업 없음)' — '휴강'이라는 말 없이 수업이 없다고 한 날 (2026-11-27 점검: 산학협력프로젝트 공지).
# 대면·온라인 바꿈('대면 수업 없음 — 녹화 강의로 대체')과 '…부터/이후 수업 없음'(종강, ②)은 뺀다
_NO_CLASS = re.compile(r"(?<![가-힣])수업\s*(?:이|은|는)?\s*없(?:음|습니다|어요|다|으며|고)")
_NO_CLASS_SKIP = re.compile(r"대면|온라인|오프라인|실시간|녹화|동영상|원격|대체|이후|부터|없이")
_NUM_RANGE = re.compile(r"(?<![\d.:])(\d{1,2})\s*[/.]\s*(\d{1,2})\s*[~\-–]\s*(\d{1,2})\s*[/.]\s*(\d{1,2})(?![\d:])")
_NUM_DATE = re.compile(r"(?<![\d.:/])(\d{1,2})\s*[/.]\s*(\d{1,2})(?![\d.:/]|\s*(?:학점|점|%|시간|교시))")
_REL_DAY = {"오늘": 0, "금일": 0, "내일": 1, "명일": 1, "모레": 2}
_REL = re.compile(r"오늘|금일|내일|명일|모레")
_WEEKDAY = re.compile(r"(이번\s*주|금주|다음\s*주|차주)?\s*([월화수목금토일])\s*요일")
_WEEK = re.compile(r"(이번\s*주|금주|다음\s*주|차주)(?!\s*[월화수목금토일]\s*요일)")
_WEEKNUM = re.compile(r"(?<!\d)(\d{1,2})\s*주\s*차")
_WD = "월화수목금토일"
_POSTED = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?")

# ── ② 종강 ──
# '종강'(종강파티·총회·모임·회식은 아님) · 날짜 자리표(⟨n⟩ + 붙은 요일) · 수업/강의
_END_WORD = r"종\s*강(?!\s*(?:파티|총회|모임|회식|엠티|MT|기념|식))"
_D = r"⟨(\d+)⟩(?:\s*\(\s*[월화수목금토일](?:요일)?\s*\))?(?:\s*[월화수목금토일]\s*요일)?"
_CLS = r"(?:수업|강의)"
_NONE = r"(?:없|진행하지\s*않|진행되지\s*않|하지\s*않|안\s*[하합])"
# (정규식, 그날도 없음=True — '12월 14일부터 없음'이면 마지막 수업은 그 전날). 앞의 셋은 '종강'이라는 말에 기대는 것 —
# '종강하지 않고 12월 16일까지 수업합니다'처럼 부정된 구절에서는 뒤의 것(까지 수업 등)만 본다.
_END_DATED: list[tuple[re.Pattern, bool]] = [
    # '12월 9일 종강' · '12월 9일(수) 기말고사를 끝으로 종강합니다' · '오늘 수업으로 종강'
    (re.compile(_D + r"[^⟨\n]{0,30}?" + _END_WORD), False),
    # '종강일: 12월 9일' · '종강은 12/9' · '종강이 12월 16일로 연기'
    (re.compile(_END_WORD + r"\s*(?:일|날|일자|날짜|예정일)?\s*(?:은|는|이|:|-|=)?\s*(?:예정\s*)?" + _D), False),
    # '기말고사를 끝으로 종강합니다 (12월 15일)'
    (re.compile(_END_WORD + r"\s*(?:합니다|입니다|예정입니다|예정|하겠습니다|할\s*예정입니다)?\s*[(\[]\s*" + _D), False),
    # '12월 9일 수업을 끝으로 이번 학기 수업을 마칩니다'
    (re.compile(_D + r"[^⟨\n]{0,15}?(?:수업|강의|시험|고사|발표|평가)\s*(?:을|를|으로|로)?\s*(?:끝으로|마지막으로)"
                r"[^⟨\n]{0,25}?(?:마치|마칩|마쳤|마무리|종료|끝내|끝냅|끝마치|끝마칩)"), False),     # '마칩니다'의 '칩'은 '치'와 다른 글자
    # '12월 9일이 마지막 수업' · '12월 9일 수업이 마지막'
    (re.compile(_D + r"\s*" + _CLS + r"?\s*(?:이|가|은|는|의)?\s*마지막\s*(?:수업|강의|시간|날)"), False),
    (re.compile(_D + r"\s*" + _CLS + r"\s*(?:이|가|은|는)\s*마지막"), False),
    # '마지막 수업은 12월 9일' · '마지막 수업일: 12/9'
    (re.compile(r"마지막\s*" + _CLS + r"\s*(?:일|날|일자)?\s*(?:은|는|이|:|-)?\s*" + _D), False),
    # '수업은 12월 9일까지 진행합니다' · '12월 9일까지만 수업합니다'
    (re.compile(_CLS + r"\s*(?:은|는|이)?\s*" + _D + r"\s*까지\s*(?:만\s*)?(?:진행|하|합|있|이어|계속)"), False),
    (re.compile(_D + r"\s*까지\s*(?:만\s*)?" + _CLS + r"\s*(?:을|를|이|은|는)?\s*(?:진행|하|합|있)"), False),
    # '12월 15일 기말고사 이후 수업은 없습니다' · '기말고사는 12월 15일이며, 이후 수업은 없습니다'
    (re.compile(_D + r"[^⟨\n]{0,20}?(?:이후|후|뒤)\s*(?:로|에|에는|로는|부터|부터는|로부터)?\s*(?:는|은)?\s*(?:더\s*이상\s*)?"
                r"(?:남은\s*)?(?:정규\s*)?" + _CLS + r"\s*(?:은|는|이)?\s*(?:모두\s*|더\s*)?" + _NONE), False),
    # '12월 14일부터 수업이 없습니다' · '12월 9일부터 남은 수업은 모두 휴강' — 그날부터 없음
    (re.compile(_D + r"\s*부터\s*(?:는|은)?\s*(?:더\s*이상\s*)?(?:" + _CLS + r"\s*(?:은|는|이)?\s*(?:더\s*)?" + _NONE
                + r"|남은\s*" + _CLS + r"\s*(?:은|는|이)?\s*(?:모두\s*|전부\s*)?(?:휴\s*강|없))"), True),
]
# 날짜 없이 작성일을 마지막 수업 날로 — 지난 일로 말할 때만 ('종강합니다'는 언제인지 몰라 쓰지 않는다)
_END_POSTED = re.compile(
    _END_WORD + r"\s*(?:을|를|이)?\s*(?:했습니다|하였습니다|되었습니다|됐습니다|했어요|했으며|되었으며|했고)"
    r"|(?:이번|금번)\s*학기\s*" + _CLS + r"\s*(?:을|를|은|는|이)?\s*(?:모두\s*)?(?:마쳤|마무리했|마무리되었|종료되었|종료했|끝났)"
    r"|남은\s*" + _CLS + r"\s*(?:은|는|이)?\s*(?:모두\s*|전부\s*)?(?:휴\s*강|없)")
# 날짜 없이 '기말고사를 끝으로 종강' — 같은 글의 기말고사 날짜를 쓴다
_END_EXAM = re.compile(r"기말\s*(?:고사|시험|평가)[^⟨\n]{0,20}?(?:" + _END_WORD + r"|" + _CLS + r"\s*(?:은|는|이)?\s*(?:"
                       + _NONE + r"|마치|마칩|마무리))")
_END_NEG = re.compile(r"(?:조기\s*)?" + _END_WORD + r"\s*(?:은|는|이|을|를)?\s*(?:하지\s*않|안\s*[하합]|없|취소|철회|아니|않)")
_EXAM_AFTER = re.compile(r"기말\s*(?:고사|시험|평가)[^⟨\n]{0,20}?" + _D)
_EXAM_BEFORE = re.compile(_D + r"[^⟨\n]{0,10}?기말\s*(?:고사|시험|평가)")
_CHANGE = re.compile(r"⟨\d+⟩(?:\s*\([^)]{1,4}\))?\s*에서\s*(?=⟨\d+⟩)")      # 'A에서 B로 변경' → B 만 본다
_PAST_REF = re.compile(r"(?:지난|저번|직전|이전|앞선)\s*\S{0,6}$")
_PAST_TAIL = re.compile(r"^\s*(?:에서|때|시간에|시간\s*에)\s*(?:말씀|설명|안내|공지|언급|이야기|배운|다룬|했던|드린|한\s)")
_CLAUSE = re.compile(r"(?<!\d)[.!?。](?=\s|$)")

_cache: dict[str, Any] = {"key": None, "value": None}


def _mk(m: int, d: int, posted: date) -> Optional[date]:
    """연도가 없는 월·일 → 작성일에 가장 가까운 해 (12월에 쓴 '1월 5일'은 다음 해)."""
    try:
        cands = [date(y, m, d) for y in (posted.year - 1, posted.year, posted.year + 1)]
    except ValueError:
        return None
    return min(cands, key=lambda x: abs((x - posted).days))


def _expand(a: Optional[date], b: Optional[date]) -> list[date]:
    if not a or not b or b < a or (b - a).days > C.NOTICE_RANGE_MAX_DAYS:
        return [a] if a else []
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def _listed(m: re.Match, posted: date) -> list[date]:
    """_KO_LIST 한 덩어리 → 날짜들 ('10월 26일 / 28일' → 10/26, 10/28)."""
    mon = int(m.group(1))
    out = [_mk(mon, int(m.group(2)), posted)]
    for x in _LIST_DAY.finditer(m.group(3)):
        mon = int(x.group(1) or mon)
        out.append(_mk(mon, int(x.group(2)), posted))
    return [d for d in out if d]


def _week_days(m: re.Match, posted: date) -> list[date]:
    """_WEEK_DAYS 한 덩어리 → 그 주(월~일) 안에서 일이 맞는 날 ('이번주 13, 15일' → 10/13, 10/15). 그 주에 없는 일은 버린다."""
    monday = posted - timedelta(days=posted.weekday())
    if re.sub(r"\s", "", m.group(1)) in ("다음주", "차주"):
        monday += timedelta(days=7)
    week = [monday + timedelta(days=i) for i in range(7)]
    days = {int(x) for x in re.findall(r"\d{1,2}", re.sub(r"\([^)]*\)", "", m.group(2)))}
    return [d for d in week if d.day in days]


def dates_in(text: str, posted: date) -> list[date]:
    """한 구절에서 날짜들. 명시 날짜 > 상대 표현(오늘·다음 주 화요일·이번 주)."""
    out: list[date] = []
    used = [False] * len(text)

    def take(m: re.Match) -> None:
        for i in range(m.start(), m.end()):
            used[i] = True

    for m in _KO_RANGE.finditer(text):
        a = _mk(int(m.group(1)), int(m.group(2)), posted)
        b = _mk(int(m.group(3) or m.group(1)), int(m.group(4)), posted)
        out += _expand(a, b)
        take(m)
    for m in _NUM_RANGE.finditer(text):
        out += _expand(_mk(int(m.group(1)), int(m.group(2)), posted), _mk(int(m.group(3)), int(m.group(4)), posted))
        take(m)
    for m in _KO_LIST.finditer(text):
        if not any(used[m.start():m.end()]):
            out += _listed(m, posted)
            take(m)
    for m in _KO_DATE.finditer(text):
        if not any(used[m.start():m.end()]):
            if d := _mk(int(m.group(1)), int(m.group(2)), posted):
                out.append(d)
            take(m)
    for m in _WEEK_DAYS.finditer(text):
        if not any(used[m.start():m.end()]) and (ds := _week_days(m, posted)):
            out += ds
            take(m)
    for m in _NUM_DATE.finditer(text):
        if not any(used[m.start():m.end()]) and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31:
            if d := _mk(int(m.group(1)), int(m.group(2)), posted):
                out.append(d)
    if out:
        return sorted(set(out))
    for m in _REL.finditer(text):
        out.append(posted + timedelta(days=_REL_DAY[m.group(0)]))
    monday = posted - timedelta(days=posted.weekday())
    for m in _WEEKDAY.finditer(text):
        wd = _WD.index(m.group(2))
        which = re.sub(r"\s", "", m.group(1) or "")
        if which in ("다음주", "차주"):
            out.append(monday + timedelta(days=7 + wd))
        elif which in ("이번주", "금주"):
            out.append(monday + timedelta(days=wd))
        else:                                             # 그냥 '목요일' — 작성일 이후 첫 그 요일
            out.append(posted + timedelta(days=(wd - posted.weekday()) % 7))
    if not out:
        for m in _WEEK.finditer(text):
            base = monday + timedelta(days=7 if re.sub(r"\s", "", m.group(1)) in ("다음주", "차주") else 0)
            out += [base + timedelta(days=i) for i in range(7)]
    return sorted(set(out))


def _no_class(line: str) -> bool:
    """'휴강'이라는 말 없이 그날 수업이 없다고 한 줄 — '09월 23일: 팀별 활동 (수업 없음)'."""
    return bool(_NO_CLASS.search(line)) and not _NO_CLASS_SKIP.search(line)


def cancel_dates(title: str, body: str, posted: date) -> tuple[list[date], bool]:
    """글 하나 → (휴강 날짜들, 휴강을 말하는가). 날짜를 못 찾아도 휴강을 말하면 두 번째가 True(확인 필요).
    '(수업 없음)' 줄은 날짜가 있을 때만 쓴다 — 날짜 없는 '수업 없음'으로 '확인 필요'를 띄우지 않는다."""
    mentioned = False
    found: list[date] = []
    title_dates = dates_in(_MAKEUP_CLAUSE.sub(" ", title), posted)
    for line in [title, *body.splitlines()]:
        if _CANCEL.search(line):
            if _NEGATE.search(line):
                continue
            mentioned = True
        elif not _no_class(line):
            continue
        found += dates_in(_MAKEUP_CLAUSE.sub(" ", line), posted)
    if mentioned and not found and _CANCEL.search(title):
        found = title_dates
    if mentioned and not found:
        found = [d for d in title_dates if _CANCEL.search(body)]
    return sorted(set(found)), mentioned


# ── ② 종강 ────────────────────────────────────────────────────

def _mentions(text: str, posted: date) -> list[dict]:
    """한 구절의 날짜 표현 — [{start, end, dates, week}] (나온 순). 명시 날짜가 있으면 상대 표현(오늘·요일·이번 주)은 뺀다
    (dates_in 과 같은 우선 — '12월 9일 수요일'의 '수요일'을 따로 세지 않게). 'N주차'는 학기를 알아야 날짜가 되므로 week 로 둔다."""
    found: list[dict] = []
    used = [False] * len(text)

    def add(m: re.Match, dates: Optional[list[date]] = None, week: Optional[int] = None) -> None:
        if any(used[m.start():m.end()]):
            return
        for i in range(m.start(), m.end()):
            used[i] = True
        found.append({"start": m.start(), "end": m.end(), "dates": dates or [], "week": week})

    for m in _KO_RANGE.finditer(text):
        ds = _expand(_mk(int(m.group(1)), int(m.group(2)), posted), _mk(int(m.group(3) or m.group(1)), int(m.group(4)), posted))
        if ds:
            add(m, ds)
    for m in _NUM_RANGE.finditer(text):
        ds = _expand(_mk(int(m.group(1)), int(m.group(2)), posted), _mk(int(m.group(3)), int(m.group(4)), posted))
        if ds:
            add(m, ds)
    for m in _KO_LIST.finditer(text):
        if ds := _listed(m, posted):
            add(m, ds)
    for m in _KO_DATE.finditer(text):
        if d := _mk(int(m.group(1)), int(m.group(2)), posted):
            add(m, [d])
    for m in _WEEK_DAYS.finditer(text):
        if ds := _week_days(m, posted):
            add(m, ds)
    for m in _NUM_DATE.finditer(text):
        if 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31:
            if d := _mk(int(m.group(1)), int(m.group(2)), posted):
                add(m, [d])
    for m in _WEEKNUM.finditer(text):
        if 1 <= int(m.group(1)) <= 20:
            add(m, week=int(m.group(1)))
    if not any(f["dates"] for f in found):
        monday = posted - timedelta(days=posted.weekday())
        for m in _REL.finditer(text):
            add(m, [posted + timedelta(days=_REL_DAY[m.group(0)])])
        for m in _WEEKDAY.finditer(text):
            wd = _WD.index(m.group(2))
            which = re.sub(r"\s", "", m.group(1) or "")
            if which in ("다음주", "차주"):
                d = monday + timedelta(days=7 + wd)
            elif which in ("이번주", "금주"):
                d = monday + timedelta(days=wd)
            else:
                d = posted + timedelta(days=(wd - posted.weekday()) % 7)
            add(m, [d])
        for m in _WEEK.finditer(text):
            base = monday + timedelta(days=7 if re.sub(r"\s", "", m.group(1)) in ("다음주", "차주") else 0)
            add(m, [base + timedelta(days=i) for i in range(7)])
    return sorted(found, key=lambda f: f["start"])


def _marked(text: str, ms: list[dict]) -> str:
    """날짜 표현을 자리표 ⟨n⟩ 으로 — 정규식이 '날짜 하나'를 한 글자처럼 다룰 수 있게."""
    out, pos = [], 0
    for i, m in enumerate(ms):
        out += [text[pos:m["start"]], f"⟨{i}⟩"]
        pos = m["end"]
    out.append(text[pos:])
    return _CHANGE.sub("", "".join(out))


def _cand(m: dict, inclusive: bool, phrase: str) -> dict:
    """자리표 하나 → 마지막 수업 후보 {date | week, inclusive}. 기간·주는 '…까지'면 끝 날, '…부터 없음'이면 첫 날."""
    if m["week"]:
        return {"date": None, "week": m["week"], "inclusive": inclusive, "phrase": phrase}
    d = min(m["dates"]) if inclusive else max(m["dates"])
    return {"date": d.isoformat(), "week": None, "inclusive": inclusive, "phrase": phrase}


def _exam_date(clauses: list[tuple[str, list[dict]]]) -> Optional[dict]:
    """같은 글에 적힌 기말고사 날짜 ('기말고사: 12월 15일' · '12월 15일 기말고사')."""
    for marked, ms in clauses:
        for rx in (_EXAM_AFTER, _EXAM_BEFORE):
            for m in rx.finditer(marked):
                mm = ms[int(m.group(1))]
                if mm["dates"] or mm["week"]:
                    return mm
    return None


def end_statement(title: str, body: str, posted: date) -> dict:
    """글 하나 → {candidates: [{date|week, inclusive, phrase}], cancel, mentioned}.
    candidates 가 비었는데 mentioned 면 제목이 종강을 말하는데 날짜를 못 찾은 것(확인 필요)."""
    clauses: list[tuple[str, list[dict]]] = []
    n_title = 0
    for i, line in enumerate([title, *body.splitlines()]):
        for part in _CLAUSE.split(line):
            if part.strip():
                ms = _mentions(part, posted)
                clauses.append((_marked(part, ms), ms))
                n_title += i == 0
    cands: list[dict] = []
    cancel = False
    need_exam = False
    for marked, ms in clauses:
        negated = bool(_END_NEG.search(marked))
        cancel = cancel or negated
        hit = False
        for k, (rx, inclusive) in enumerate(_END_DATED):
            if negated and k < 3:
                continue
            for m in rx.finditer(marked):
                before, after = marked[:m.start()], marked[m.end():]
                if "마지막" in m.group(0) and (_PAST_REF.search(before) or _PAST_TAIL.search(after)):
                    continue                                   # '지난 마지막 수업에서 말씀드린' — 지난 수업 이야기
                mm = ms[int(m.group(1))]
                if mm["dates"] or mm["week"]:
                    cands.append(_cand(mm, inclusive, m.group(0)))
                    hit = True
        if hit or ms or negated:
            continue
        if _END_POSTED.search(marked):
            cands.append({"date": posted.isoformat(), "week": None, "inclusive": False, "phrase": marked.strip()[:40]})
        elif _END_EXAM.search(marked):
            need_exam = True
    if need_exam and not cands and (ex := _exam_date(clauses)):
        cands.append(_cand(ex, False, "기말고사 날짜"))
    titled = bool(re.search(_END_WORD, title)) and not _END_NEG.search(title)
    if titled and not cands and not cancel:
        if ex := _exam_date(clauses):                          # 제목 '종강 안내' + 본문 '기말고사 12월 15일'
            cands.append(_cand(ex, False, "기말고사 날짜"))
        else:
            ds = {d for _, ms in clauses[n_title:] for mm in ms for d in mm["dates"]}
            if len(ds) == 1:                                   # 본문에 날짜가 하나뿐이면 그날
                cands.append({"date": ds.pop().isoformat(), "week": None, "inclusive": False, "phrase": "본문의 날짜"})
    return {"candidates": cands, "cancel": cancel and not cands, "mentioned": titled}


def _body(md: str) -> tuple[str, str]:
    """F6 수집기가 쓴 .md → (제목, 본문). 머리 목록(과목·게시판·작성자·링크)과 첨부 목록은 뺀다."""
    lines = md.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else ""
    try:
        i = lines.index("## 본문")
        body = "\n".join(lines[i + 1:])
    except ValueError:
        body = "\n".join(l for l in lines[1:] if not l.startswith("- "))
    return title, body


def load(manifest: Optional[Path] = None, root: Optional[Path] = None) -> dict:
    """{available, stamp, byCourse: {과목 id: {cancels: {날짜: {reason, url, posted}}, hints: [...], ends: [...]}}}
    ends = 종강을 말한 공지들 [{key, reason, url, posted, postedAt, board, candidates, cancel}] (어느 것을 쓸지는 service)."""
    manifest = Path(manifest or C.ECLASS_MANIFEST)
    root = Path(root or C.ECLASS_ROOT)
    try:
        st = manifest.stat()
    except OSError:
        return {"available": False, "stamp": None, "byCourse": {}}
    key = (str(manifest), st.st_mtime_ns, st.st_size)
    if _cache["key"] == key:
        return _cache["value"]
    try:
        posts = (json.loads(manifest.read_text(encoding="utf-8")) or {}).get("posts") or {}
    except (OSError, ValueError):
        return {"available": False, "stamp": None, "byCourse": {}}
    by: dict[str, dict] = {}
    for p in posts.values():
        cid = str(p.get("course_id") or "")
        m = _POSTED.search(str(p.get("date") or "")) or _POSTED.search(Path(str(p.get("path") or "")).name)
        if not cid or not m:
            continue
        try:
            posted = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        posted_at = f"{posted.isoformat()}T{int(m.group(4)):02d}:{m.group(5)}" if m.group(4) else posted.isoformat()
        title = str(p.get("title") or "")
        body = ""
        path = root / str(p.get("path") or "").replace("\\", "/")
        try:
            title, body = _body(path.read_text(encoding="utf-8"))
        except OSError:
            pass
        src = {"reason": title, "url": p.get("url"), "posted": posted.isoformat(), "board": p.get("activity")}
        if _CANCEL.search(title + body) or _NO_CLASS.search(title + body):
            dates, mentioned = cancel_dates(title, body, posted)
            slot = by.setdefault(cid, {"cancels": {}, "hints": [], "ends": []})
            for d in dates:
                slot["cancels"].setdefault(d.isoformat(), src)
            if mentioned and not dates:
                slot["hints"].append({**src, "why": "휴강 공지인데 날짜를 찾지 못했습니다"})
        end = end_statement(title, body, posted)
        if end["candidates"] or end["cancel"] or end["mentioned"]:
            slot = by.setdefault(cid, {"cancels": {}, "hints": [], "ends": []})
            if end["candidates"] or end["cancel"]:
                slot["ends"].append({**src, "key": p.get("url") or f"{posted_at}|{title}", "postedAt": posted_at,
                                     "candidates": end["candidates"], "cancel": end["cancel"]})
            else:
                slot["hints"].append({**src, "kind": "end", "why": "종강 공지인데 마지막 수업 날짜를 찾지 못했습니다"})
    # 마이크로초까지 — 같은 밀리초 안에 두 번 쓰이면 도장이 같아 화면이 다시 부르지 않았다
    value = {"available": True, "stamp": datetime.fromtimestamp(st.st_mtime_ns / 1e9).isoformat(timespec="microseconds"),
             "byCourse": by}
    _cache.update(key=key, value=value)
    return value
