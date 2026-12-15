"""기말고사 범위 = 중간고사 뒤에 올라온 자료 (F5-R16, 2026-11-28 사용자 요청).

  "기말고사의 공부 자료 범위가 중간고사 범위도 포함되어 있어. F4 기능에서 강의 자료에 시간 정보도 추가했어.
   이를 기준으로 중간고사 이전의 강의는 공부 범위에서 제외하고 측정하도록 해줘." · "계획 만들기의 범위 주차도 …"

  - 범위를 따로 정하지 않은 기말고사는 **그 과목의 중간고사 날짜부터 e클래스에 올라온 자료**만 센다
  - 중간고사는 그 날짜 전까지 올라온 자료만 (지난 중간고사의 범위가 불어나지 않게)
  - 계획 만들기의 '범위 주차' 칩도 그 범위 안 자료의 주차만 나온다
  - 주차·자료를 직접 고른 범위, 중간고사가 없는 과목, '중간고사 범위도 포함'을 켠 시험은 자르지 않는다

conftest 의 `timeline` = 소프트웨어공학론(74261) — 2026-11-28 실측을 줄인 것
    중간고사(10/22) 전: 1주 30쪽 · 2주 40쪽 · 7주 50쪽 (120쪽)   뒤: 9주 60쪽 · 10주 70쪽 (130쪽)
"""
from datetime import date

import pytest

from exams import scope, service, store

from conftest import _m, add_exam, courses, make_eclass, make_f1  # noqa: E402

NOV = date(2026, 11, 28)
SE = "74261"


def mid_and_final(con, mid="2026-10-22", fin="2026-12-15"):
    return (add_exam(con, when=mid, etype="midterm", course=SE),
            add_exam(con, when=fin, etype="final", course=SE))


def ids(materials):
    return [m["id"] for m in materials]


# ---------------------------------------------------------------- 올라온 시각으로 자르기 (scope)

def test_since_keeps_only_what_came_after(db, timeline):
    out = scope.measure(SE, since="2026-10-22", since_label="중간고사(10/22)")
    assert ids(out["materials"]) == ["mt:9", "mt:10"]
    assert (out["pages"], out["files"], out["weeks"]) == (130, 2, [9, 10])
    assert out["basis"] == "since" and out["label"] == "중간고사(10/22) 이후 자료"
    assert (out["cutFiles"], out["cutPages"], out["since"]) == (3, 120, "2026-10-22")
    assert out["note"] == "자료 2개 130쪽 · 중간고사(10/22) 전 자료 3개는 범위 밖"       # 왜 이 숫자인지 같이 말한다
    assert out["materials"][0]["timeAt"] == "2026-10-27T14:56:00"                     # 자른 기준을 화면이 보여 준다


def test_until_keeps_only_what_came_before(db, timeline):
    out = scope.measure(SE, until="2026-10-22")
    assert ids(out["materials"]) == ["mt:1", "mt:2", "mt:7"]
    assert out["basis"] == "until" and out["label"] == "시험 전까지 올라온 자료"
    assert "시험 뒤에 올라온 2개는 범위 밖" in out["note"]
    # 아직 잘린 것이 없으면(다가오는 중간고사) 지금까지 올라온 것이 전부다 — '전체'라고 한다
    early = scope.measure(SE, until="2026-12-31")
    assert (early["basis"], early["label"], early["files"]) == ("all", "e클래스 강의자료 전체", 5)


def test_upload_on_the_exam_day_belongs_to_the_later_range(db, timeline):
    """날짜 단위로 본다 — 시험 당일 아침에 올라온 자료는 시험 범위가 아니라 그 뒤 범위다."""
    timeline.append(_m("mt:8", "8-1_시험 당일 올라온 자료.pdf", week=8, pages=10, at="2026-10-22T09:00:00"))
    assert "mt:8" in ids(scope.measure(SE, since="2026-10-22")["materials"])
    assert "mt:8" not in ids(scope.measure(SE, until="2026-10-22")["materials"])


def test_unknown_upload_time_is_not_cut(db, timeline):
    """시각을 모르는 자료를 빼면 분량이 조용히 줄어든다 — 모르면 넣는다."""
    timeline.append(_m("mt:x", "시각을 모르는 자료.pdf", week=None, pages=5))
    assert "mt:x" in ids(scope.measure(SE, since="2026-10-22")["materials"])
    assert "mt:x" in ids(scope.measure(SE, until="2026-10-22")["materials"])


def test_picked_weeks_and_ids_are_taken_as_they_are(db, timeline):
    """공지가 '1~13주차'라고 했으면 그대로 센다 — 직접 고른 범위에는 올라온 시각을 적용하지 않는다."""
    out = scope.measure(SE, scope_weeks=[1, 9], since="2026-10-22")
    assert ids(out["materials"]) == ["mt:1", "mt:9"] and out["basis"] == "weeks"
    assert out["cutFiles"] == 0 and out["since"] is None
    out = scope.measure(SE, material_ids=["mt:2"], since="2026-10-22")
    assert (out["pages"], out["basis"]) == (40, "ids")


def test_weeks_and_materials_follow_the_window(db, timeline):
    assert scope.weeks(SE) == [1, 2, 7, 9, 10]
    assert scope.weeks(SE, since="2026-10-22") == [9, 10]
    assert ids(scope.materials(SE, until="2026-10-22")) == ["mt:1", "mt:2", "mt:7"]


def test_nothing_after_the_midterm_yet(db, timeline):
    out = scope.measure(SE, since="2026-11-10", since_label="중간고사(11/10)")
    assert (out["files"], out["pages"], out["cutFiles"]) == (0, 0, 5)
    assert out["note"].startswith("중간고사(11/10) 뒤에 올라온 자료가 아직 없습니다")


def test_materials_come_in_upload_order(db, timeline):
    """먼저 올라온 것이 위 — F4 화면의 '시간순'과 같다."""
    timeline.reverse()
    assert ids(scope.measure(SE)["materials"]) == ["mt:1", "mt:2", "mt:7", "mt:9", "mt:10"]


# ---------------------------------------------------------------- 시험 카드 (1번)

def test_final_counts_only_what_came_after_the_midterm(db, timeline):
    mid, fin = mid_and_final(db)
    o = service.overview(db, courses, today=NOV)
    card = {e["id"]: e for e in o["exams"] + o["past"]}
    f = card[fin["id"]]["scope"]
    assert f["label"] == "중간고사(10/22) 이후 자료" and f["basis"] == "since"
    assert (f["files"], f["scopePages"], f["pages"], f["cutFiles"]) == (2, 130, 130, 3)
    assert f["since"] == "2026-10-22" and f["includeMidterm"] is False
    assert (f["boundary"]["date"], f["boundary"]["basis"], f["boundary"]["examId"]) == ("2026-10-22", "exam", mid["id"])
    assert card[fin["id"]]["study"]["total"] == 130                   # 공부 진도 그래프의 분모도 같은 범위
    m = card[mid["id"]]["scope"]
    assert m["label"] == "시험 전까지 올라온 자료" and (m["files"], m["scopePages"]) == (3, 120)
    assert m["boundary"] is None                                       # 경계는 기말고사에만 있다


def test_boundary_follows_the_midterm_date(db, timeline):
    """중간고사 날짜가 바뀌면 기말 범위도 따라온다 — 10/27 에 올라온 자료는 10/29 중간고사의 범위다."""
    mid, fin = mid_and_final(db)
    service.patch_exam(db, mid["id"], {"date": "2026-10-29"}, courses, NOV)
    sc = service.detail(db, fin["id"], courses, NOV)["scope"]
    assert (sc["scopePages"], sc["label"]) == (70, "중간고사(10/29) 이후 자료")


def test_course_without_midterm_has_no_cut(db, timeline):
    """중간고사가 없는 과목의 기말고사는 처음부터 전부 본다."""
    store.set_course_setting(db, SE, midterm=False)
    fin = add_exam(db, when="2026-12-15", etype="final", course=SE)
    sc = service.detail(db, fin["id"], courses, NOV)["scope"]
    assert (sc["label"], sc["scopePages"], sc["boundary"]) == ("e클래스 강의자료 전체", 250, None)


def test_no_midterm_row_falls_back_to_the_academic_calendar(db, timeline):
    """중간고사 기간이 지난 뒤에 쓰기 시작한 사용자는 중간고사 줄이 없다 — 학사일정의 중간고사 주간 첫날부터 센다."""
    make_f1()
    fin = add_exam(db, when="2026-12-15", etype="final", course=SE)
    sc = service.detail(db, fin["id"], courses, NOV)["scope"]
    assert sc["since"] == "2026-10-19" and sc["label"] == "중간고사 주간(10/19~10/23) 이후 자료"
    assert (sc["boundary"]["basis"], sc["boundary"]["examId"], sc["scopePages"]) == ("calendar", None, 130)


def test_no_midterm_and_no_calendar_means_everything(db, timeline):
    """경계를 알 길이 없으면 자르지 않는다 — 날짜를 지어내지 않는다."""
    fin = add_exam(db, when="2026-12-15", etype="final", course=SE)
    assert service.detail(db, fin["id"], courses, NOV)["scope"]["scopePages"] == 250


def test_quiz_is_not_cut(db, timeline):
    mid_and_final(db)
    quiz = add_exam(db, when="2026-11-30", etype="quiz", course=SE)
    assert service.detail(db, quiz["id"], courses, NOV)["scope"]["scopePages"] == 250


def test_checks_before_the_midterm_do_not_count_for_the_final(db, timeline):
    mid, fin = mid_and_final(db)
    service.set_study_materials(db, mid["id"], {"ids": ["mt:1", "mt:2"], "done": True}, courses, NOV)
    out = service.study_materials(db, fin["id"], courses, NOV)
    assert (out["exam"]["study"]["total"], out["exam"]["study"]["checked"]) == (130, 0)
    # 범위 밖 = 중간고사 전에 올라온 자료 — 체크는 과목에 남아 있다
    assert ids(out["others"]) == ["mt:1", "mt:2", "mt:7"]
    assert out["others"][0]["done"] is True and out["others"][0]["timeAt"] == "2026-09-01T12:17:57"


# ---------------------------------------------------------------- 계획 만들기 (3번)

def test_plan_options_for_a_final_use_the_same_range(db, timeline):
    _, fin = mid_and_final(db)
    d = service.detail(db, fin["id"], courses, NOV)
    assert d["scopeChoices"]["weeks"] == [9, 10]                       # 범위 주차 칩 — 중간고사 뒤 자료의 주차만
    assert ids(d["scopeChoices"]["materials"]) == ["mt:9", "mt:10"]
    assert d["options"]["totalPages"] == 130
    prev = service.preview(db, fin["id"], {"totalPages": 0}, NOV, courses)
    assert prev["totalPages"] == 130 and prev["scope"]["basis"] == "since"
    # 칩을 누르면 그 주차만
    one = service.preview(db, fin["id"], {"totalPages": 0, "scopeWeeks": [10]}, NOV, courses)
    assert one["totalPages"] == 70 and one["scope"]["label"] == "10주차"
    # 등록한 계획도 같은 숫자 · 그날 볼 자료도 같은 범위
    made = service.create_plan(db, fin["id"], {"totalPages": 0, "studyDays": 3}, NOV, courses)
    assert (made["plan"]["totalPages"], made["plan"]["sourcePages"]) == (130, 130)
    assert ids(service.plan_detail(db, made["plan"]["planId"], NOV, courses)["materials"]) == ["mt:9", "mt:10"]


def test_plan_options_for_a_midterm(db, timeline):
    """다가오는 중간고사는 지금까지 올라온 것이 전부다 — 칩도 전부."""
    mid = add_exam(db, when="2026-12-01", etype="midterm", course=SE)
    d = service.detail(db, mid["id"], courses, NOV)
    assert d["scopeChoices"]["weeks"] == [1, 2, 7, 9, 10] and d["options"]["totalPages"] == 250


def test_weeks_written_on_the_exam_stay_as_chips(db, timeline):
    """'1~10주차'라고 적힌 기말고사 — 그 주차는 기본 범위 밖이어도 칩으로 보이고(끌 수 있게) 그대로 센다."""
    add_exam(db, when="2026-10-22", etype="midterm", course=SE)
    fin = add_exam(db, when="2026-12-15", etype="final", course=SE, scopeWeeks=[1, 2, 7, 9, 10])
    d = service.detail(db, fin["id"], courses, NOV)
    assert d["scopeChoices"]["weeks"] == [1, 2, 7, 9, 10] and d["options"]["totalPages"] == 250
    assert d["scope"]["basis"] == "weeks" and d["scope"]["since"] is None


# ---------------------------------------------------------------- 전 범위 기말고사 — '중간고사 범위도 포함'

def test_include_midterm_range(db, timeline):
    _, fin = mid_and_final(db)
    out = service.patch_exam(db, fin["id"], {"includeMidterm": True}, courses, NOV)
    sc = out["scope"]
    assert (sc["includeMidterm"], sc["scopePages"], sc["label"], sc["since"]) == (True, 250, "e클래스 강의자료 전체", None)
    assert sc["boundary"]["date"] == "2026-10-22"                      # 다시 끌 수 있게 경계는 계속 알려 준다
    d = service.detail(db, fin["id"], courses, NOV)
    assert d["scopeChoices"]["weeks"] == [1, 2, 7, 9, 10] and d["options"]["totalPages"] == 250
    back = service.patch_exam(db, fin["id"], {"includeMidterm": False}, courses, NOV)
    assert back["scope"]["scopePages"] == 130
    with pytest.raises(service.Invalid):
        service.patch_exam(db, fin["id"], {"includeMidterm": "yes"}, courses, NOV)


def test_include_midterm_does_not_freeze_a_notice_exam(db, timeline):
    """범위만 넓혔다 — 날짜를 고친 것이 아니라서 `edited` 가 서지 않고, 공지가 날짜를 바꾸면 그대로 따라온다."""
    add_exam(db, when="2026-10-22", etype="midterm", course=SE)
    first = (SE, "2026-11-20 10:00", "기말고사 안내", "기말고사 일정: 12월 15일 화요일 오후 3시")
    make_eclass([first])
    service.sync_notices(db, NOV, None, courses)
    eid = service.exam_id(SE, "final", "")
    service.patch_exam(db, eid, {"includeMidterm": True}, courses, NOV)
    assert store.exam(db, eid)["edited"] == 0
    make_eclass([first, (SE, "2026-11-27 09:00", "기말고사 일정 변경", "기말고사 일정: 12월 17일 목요일 오후 3시")])
    out = service.sync_notices(db, NOV, None, courses)
    row = store.exam(db, eid)
    assert (row["date"], row["scope_all"]) == ("2026-12-17", 1) and out["postponed"]


def test_plan_goes_stale_when_the_range_changes(db, timeline):
    """등록한 계획은 저절로 바뀌지 않는다 — 범위가 달라졌다고 알리고 다시 만들기를 권한다 (F5 8절)."""
    _, fin = mid_and_final(db)
    service.patch_exam(db, fin["id"], {"includeMidterm": True}, courses, NOV)
    service.create_plan(db, fin["id"], {"totalPages": 0, "studyDays": 3}, NOV, courses)
    out = service.patch_exam(db, fin["id"], {"includeMidterm": False}, courses, NOV)
    assert out["planStale"] and "250쪽 → 130쪽" in out["planStale"]["message"]
    assert store.active_plan(db, fin["id"])["total_pages"] == 250
