"""날짜 찾기 — 2026-09 전남대 공지에서 실제로 본 표기들."""
from datetime import date

from bachelor.textutil import clean_post_title, find_spans, is_grounded, normalize_title, parse_board_url

CTX = date(2026, 9, 14)


def one(text):
    spans = find_spans(text, CTX)
    assert spans, text
    return spans[0]


def test_period_with_end_time():
    s = one("1. 기 간 : 2026. 10. 1.(목) ~ 10. 2.(금) 16:00 [2일간]")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 10, 1), None, date(2026, 10, 2), "16:00")
    assert s.year_explicit


def test_period_with_times_and_table_cell():
    s = one("분할납부 2회차 등록기간 | 2026. 9. 21.(화) 9:00 ~ 9. 23.(수) 16:00")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 9, 21), "09:00", date(2026, 9, 23), "16:00")


def test_no_space_before_time_and_two_digit_year():
    assert one("폐강과목수강정정 기간: 2026. 9. 15.(화) 10:00 ~ 9. 16.(수)18:00").end_time == "18:00"
    s = one("- 기간: '26. 9. 2.(수) 09:00 ~ 9. 9.(수) 18:00")
    assert s.start == date(2026, 9, 2) and s.year_explicit


def test_spaced_weekday_and_classes_fraction_is_not_a_date():
    s = one("일반휴학 ( 등록 ) : 2026. 8. 18.( 화 ) ~ 수업일수 1/2 선인 10. 28.( 수 ) 까지 신청가능")
    assert (s.start, s.end) == (date(2026, 8, 18), date(2026, 10, 28))


def test_day_without_trailing_dot():
    assert one("교과구분 정정 신청 기간: 2026. 9. 21.(월) ~ 9.30(수)").end == date(2026, 9, 30)


def test_grade_split_and_day_only_continuation():
    spans = find_spans("8.7.(4학년), 8.10.(3학년), 8.11.(2학년), 8.12.(1학년), 8.13~14(전학년 공통)", date(2026, 8, 7))
    assert [s.start.day for s in spans] == [7, 10, 11, 12, 13]
    assert spans[-1].end == date(2026, 8, 14)


def test_time_only_continuation():
    s = one("2026. 9. 1. 10:00 ~ 17:00 설명회")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 9, 1), "10:00", date(2026, 9, 1), "17:00")


def test_year_rollover_in_korean_format():
    s = one("휴·복학 신청은 12월 28일부터 1월 8일까지 받습니다")
    assert (s.start, s.end) == (date(2026, 12, 28), date(2027, 1, 8))


def test_deadline_marker():
    s = one("행정고시반 신규 실원 모집(~10.14.)")
    assert s.deadline and s.start == date(2026, 10, 14)


def test_not_dates():
    assert find_spans("성적 3.5/4.5 이상, 문의 062-530-1084, 수업일수 1/4선, 2일간", CTX) == []


def test_titles():
    assert clean_post_title("[학사안내]2026학년도 제2학기 최종 등록 공고") == "제2학기 최종 등록"
    assert clean_post_title("[학사안내]2026학년도 동계 계절학기 개설교과목 수요조사 실시 안내") == "동계 계절학기 개설교과목 수요조사"
    assert normalize_title("2026학년도 제2학기 최종 등록 공고") == normalize_title("제2학기 최종 등록")
    assert normalize_title("제74회 후기('26년 8월) 학위수여식") == normalize_title("제74회 후기(2026년 8월) 학위수여식")
    assert normalize_title("수강신청 (4학년)") != normalize_title("수강신청 (3학년)")


def test_grounding():
    src = "1. 기 간 : 2026. 10. 1.(목) ~ 10. 2.(금) 16:00 [2일간]"
    assert is_grounded("기간: 2026.10.1.(목) ~ 10.2.(금) 16:00", src)
    assert not is_grounded("2026. 10. 5. ~ 10. 9.", src)


def test_board_url():
    assert parse_board_url("https://aisw.jnu.ac.kr/bbs/aisw/64/artclList.do?bbsOpenWrdSeq=236") == {
        "kind": "k2web", "base": "https://aisw.jnu.ac.kr", "site": "aisw", "board": "64", "category": "236",
        "categoryParam": "bbsOpenWrdSeq"}
    assert parse_board_url("https://cvg.jnu.ac.kr/bbs/cvg/1234/artclList.do?bbsClSeq=7&page=2")["categoryParam"] == "bbsClSeq"
    assert parse_board_url("https://cvg.jnu.ac.kr/cvg/3303/subview.do") is None
    assert parse_board_url("https://www.jnu.ac.kr/WebApp/web/HOM/COM/Board/board.aspx") is None
    # K2Web 이 아닌 학과 사이트 3종 (2026-11-25)
    g = parse_board_url("https://adcnu.jnu.ac.kr/bbs/board.php?bo_table=notice")
    assert (g["kind"], g["table"]) == ("gnuboard", "notice")
    c = parse_board_url("https://ile.jnu.ac.kr/ko/division/notice")
    assert (c["kind"], c["path"]) == ("coursemos", "/ko/division/notice")
    x = parse_board_url("https://medicine.jnu.ac.kr/board/?board=xm_22&site=medicine_jnu&mn=343")
    assert (x["kind"], x["site"], x["board"], x["mn"]) == ("xmboard", "medicine_jnu", "xm_22", "343")


# ── 2026-11-25 실측으로 더한 표기 ─────────────────────────────

def test_open_quote_two_digit_year():
    # 여는 따옴표(‘)로 쓴 연도 — 예전엔 앞 날짜를 놓치고 뒤 날짜만 시작일로 읽었다
    s = one("- 기간: ‘26.11.23.(월) 10:00 ~ 11.27.(금) 17:00")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 11, 23), "10:00", date(2026, 11, 27), "17:00")
    assert s.year_explicit and s.weekday_ok is True
    s = one("수업 기간 ‘26.12.28.(월) ~ ’27.1.22.(금)")
    assert (s.start, s.end) == (date(2026, 12, 28), date(2027, 1, 22))


def test_bare_two_digit_year_and_deadline_only():
    s = one("제출 ~26.11.28")
    assert s.start == date(2026, 11, 28) and s.deadline and s.year_explicit and s.end is None
    assert one("26년 11월 28일까지 제출").deadline
    assert find_spans("버전 20.11.23, 30.9.1.", CTX) == []                       # 창 밖의 두 자리 수는 연도가 아니다
    assert one("11. 12. 10:00 ~ 11. 13. 18:00").start == date(2026, 11, 12)      # '월.일 시각' 을 '연.월.일' 로 읽지 않는다


def test_colon_right_before_date():
    s = one("※수강신청 및 수강료 납부기간 :2026.11.9. 10:00 - 11.18. 18:00")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 11, 9), "10:00", date(2026, 11, 18), "18:00")
    assert one("나. 학과(부) 확인 및 정정 기간:2027. 1. 8.(금)").year_explicit
    assert find_spans("10:11.30", CTX) == []


def test_daily_time_window_after_period():
    s = one("◎ 수강료 납부 : 2026.12.01.(화) ~ 12.02.(수) 09:00 ~ 16:00 (평일 중 은행 근무시간 내)")
    assert (s.start, s.start_time, s.end, s.end_time) == (date(2026, 12, 1), "09:00", date(2026, 12, 2), "16:00")


def test_weekday_check():
    [s] = find_spans("1 학생증 사진 등록 | 3.3.( 화 ) ∼ 3.10.( 화 ) |", date(2026, 3, 10))
    assert s.weekday_ok is True and not s.year_explicit                          # 연도를 추정했어도 요일이 맞는다
    assert one("○ 1차 수강신청: 2026. 11. 2.(수) 10:00 ~ 11. 6.(금) 18:00까지").weekday_ok is False   # 11/2 는 월요일
    assert one("신청기간: 2026. 9. 21. ~ 9. 30.").weekday_ok is None


def test_explicit_year_typo_fixed_by_weekday():
    # 12월에 올린 글의 '2025. 1. 6.(화)' — 2025-01-06 은 월요일, 2026-01-06 이 화요일이고 게시일에 가깝다
    [s] = find_spans("지원서 접수 | 2025. 1. 6.(화) ~ 2025. 1. 9.(금) | 지원자", date(2025, 12, 23))
    assert (s.start, s.end, s.year_fixed, s.weekday_ok) == (date(2026, 1, 6), date(2026, 1, 9), True, True)
    # 요일만 틀린 흔한 오타는 연도를 건드리지 않는다
    [s] = find_spans("2026. 11. 2.(수) 10:00", date(2026, 10, 13))
    assert s.start == date(2026, 11, 2) and not s.year_fixed


def test_document_reference_and_open_ended():
    assert find_spans("타 대학 교필 이수과목은 전남대 교선으로만 인정함. (붙임2.7.성적인정 방법 참조)", CTX) == []
    assert one("- 발표 : 2026.11.6.(금 ) 이후 예정").from_only
    assert one("나. 고지서출력 : 2026.12.01.(화)부터 가능").from_only
    assert one("개강전 취소 ~ ‘26.12.24.(목) 18:00 전액 환불").deadline


def test_title_cleaning_2026_11():
    assert clean_post_title("[학사안내]2026학년도 동계 계절학기 대체교과목 신청 안내") == "동계 계절학기 대체교과목 신청"
    assert clean_post_title("2026학년도 전기(2027년 2월) 학부 졸업(수료) 예비사정 실시[~11.10.(화)]") == \
        "전기(2027년 2월) 학부 졸업(수료) 예비사정"
    assert clean_post_title("[[공지]] 2026학년도 2학기 2~3학년 등록금 납부 안내") == "2학기 2~3학년 등록금 납부"
    assert clean_post_title("★ [필독] (24.1.25.자 변경) 건축학부 전공별 교과목 이수 주의사항 ★").startswith("건축학부")
