"""시험이 없는 과목의 공지 날짜는 발표다 (F5-R07a, 2026-11-28 사용자 요청).

  "과목별 시험에서 중간고사 or 기말고사 시험이 없다고 설정한 과목들에 대해
   공지사항으로 관련 날짜가 올라오면 전부 발표로 잡아줘."

  - 과목 설정에서 꺼 둔 시험(중간·기말)을 공지가 말하면 그 날짜는 발표로 들어온다 — 날짜가 여럿이면 전부
  - 이미 그 시험으로 들어와 있던 공지 추출분은 설정을 끄는 순간 발표로 옮기고, 다시 켜면 되돌린다
  - 직접 넣은 시험 · 사용자가 지운 줄 · 사용자가 고친 값은 지킨다
  - 어느 시험이라고 했는지는 남긴다(said_type) — 화면이 '공지는 기말고사라고 적었지만 …'을 보여 준다

실측(2026-10-28 산학협력프로젝트 — 중간·기말 없음): '기말고사 기간 중인 12월 16일에 발표를 예정하고 있으니'
를 기말고사로 읽어 '확인 필요' 카드가 생겼고, 사용자가 직접 지웠다.
"""
from datetime import date

from exams import service, store

from conftest import add_exam, courses, make_eclass  # noqa: E402
from test_notices import CAPSTONE_FINAL  # noqa: E402

NOV = date(2026, 11, 28)
OS, SE = "74245", "74261"
FINAL = (SE, "2026-11-27 10:00", "기말고사 안내", "기말고사 일정: 12월 15일 화요일 오후 3시-4시15분")


def rows(con, cid=SE):
    return [(r["type"], r["date"], r["title"], r["said_type"]) for r in store.exam_rows(con) if r["course_id"] == cid]


def final_row(con, cid=SE):
    return store.exam(con, service.exam_id(cid, "final", ""))


# ---------------------------------------------------------------- 공지 → 발표

def test_notice_of_a_turned_off_exam_becomes_a_presentation(db):
    store.set_course_setting(db, SE, final=False)
    make_eclass([FINAL])
    out = service.sync_notices(db, NOV, None, courses)
    assert out["new"] == 1 and rows(db) == [("presentation", "2026-12-15", "기말 발표", "final")]
    assert final_row(db) is None
    card = service.overview(db, courses, today=NOV)["exams"][0]
    assert (card["typeLabel"], card["title"], card["prepOnly"]) == ("발표", "기말 발표", True)
    assert (card["time"], card["endTime"]) == ("15:00", "16:15")
    # 왜 발표인지 — 근거 없이 유형이 바뀌어 보이지 않게
    assert (card["saidType"], card["saidTypeLabel"]) == ("final", "기말고사")
    assert card["note"] == "공지는 기말고사라고 적었지만, 이 과목은 기말고사가 없다고 해 두어 발표로 잡았습니다"
    assert "plan" in card and card["plan"] is None and "study" not in card      # 발표는 계획·진도가 없다


def test_real_capstone_notice_makes_no_final(db):
    """실측 — 중간·기말이 없는 과목: 기말고사 카드가 생기지 않고, '고려하지 않는' 12/23 도 들어오지 않는다."""
    store.set_course_setting(db, OS, midterm=False, final=False)
    make_eclass([(OS, "2026-10-28 20:30", "향후 발표 일정 공지", CAPSTONE_FINAL),
                 (OS, "2026-11-23 11:13", "최종 발표회 공지", "12/16일 최종발표에 대해 공지드립니다.")])
    service.sync_notices(db, NOV, None, courses)
    assert rows(db, OS) == [("presentation", "2026-10-28", "중간 발표", ""),
                            ("presentation", "2026-11-18", "발표", ""),
                            ("presentation", "2026-12-16", "최종 발표", "")]      # 원래 발표라고 한 날짜 — 표시를 달지 않는다


def test_same_notice_in_a_course_with_a_final_is_read_as_before(db):
    make_eclass([(OS, "2026-10-28 20:30", "향후 발표 일정 공지", CAPSTONE_FINAL)])
    service.sync_notices(db, NOV, None, courses)
    assert ("final", "2026-12-16", "기말고사", "") in rows(db, OS)


def test_every_date_becomes_a_presentation(db):
    """중간·기말은 과목마다 하나라 후보 중 하나만 남기지만, 발표는 날짜마다 전부 남긴다."""
    store.set_course_setting(db, SE, final=False)
    make_eclass([(SE, "2026-11-27 10:00", "기말고사 안내",
                  "기말고사는 텀프로젝트 발표로 대체합니다.\n일시: 12월 10일, 12월 17일 수업시간 (팀별 10분)\n장소: 공7-219")])
    service.sync_notices(db, NOV, None, courses)
    assert rows(db) == [("presentation", "2026-12-10", "기말 발표", "final"),
                        ("presentation", "2026-12-17", "기말 발표", "final")]
    view = service.course_settings_view(db, service.course_map(courses), NOV)
    se = next(c for c in view if c["courseId"] == SE)
    assert [x["date"] for x in se["finalAsPresentation"]] == ["2026-12-10", "2026-12-17"] and se["midtermAsPresentation"] == []


def test_only_the_turned_off_exam_is_moved(db):
    """기말만 끈 과목의 중간고사 공지는 그대로 중간고사다."""
    store.set_course_setting(db, SE, final=False)
    make_eclass([FINAL, (SE, "2026-10-10 09:00", "중간고사 안내", "일시: 10월 22일 목요일 오후 3시")])
    service.sync_notices(db, NOV, None, courses)
    assert rows(db) == [("midterm", "2026-10-22", "중간고사", ""), ("presentation", "2026-12-15", "기말 발표", "final")]


# ---------------------------------------------------------------- 설정을 바꾸면

def test_turning_an_exam_off_moves_the_notice_exam_and_on_brings_it_back(db):
    make_eclass([FINAL])
    service.sync_notices(db, NOV, None, courses)
    fin = final_row(db)
    assert fin["type"] == "final"
    service.create_plan(db, fin["id"], {"totalPages": 60}, NOV, courses)

    out = service.set_course_exams(db, SE, {"final": False}, courses, NOV)
    assert [(m["from"], m["to"], m["date"], m["title"]) for m in out["moved"]] == [
        ("final", "presentation", "2026-12-15", "기말 발표")]
    assert rows(db) == [("presentation", "2026-12-15", "기말 발표", "final")]
    assert store.plan_rows(db) == []                               # 발표는 공부 계획이 없다 — 함께 지운다
    assert out["course"]["final"] is False and out["course"]["finalExam"] is None
    assert [x["date"] for x in out["course"]["finalAsPresentation"]] == ["2026-12-15"]
    pres = store.exam_rows(db)[0]
    assert (pres["time"], pres["end_time"], pres["notice_key"]) == ("15:00", "16:15", fin["notice_key"])

    out = service.set_course_exams(db, SE, {"final": True}, courses, NOV)
    assert [(m["from"], m["to"]) for m in out["moved"]] == [("presentation", "final")]
    assert rows(db) == [("final", "2026-12-15", "기말고사", "")]


def test_user_edits_survive_the_move_both_ways(db):
    """사용자가 날짜를 고친 줄 — 고친 값을 지닌 채 옮겨 가고, 공지 날짜로 발표가 하나 더 생기지 않는다."""
    make_eclass([FINAL])
    service.sync_notices(db, NOV, None, courses)
    service.patch_exam(db, final_row(db)["id"], {"date": "2026-12-17", "time": "16:00", "place": "공7-219"}, courses, NOV)

    service.set_course_exams(db, SE, {"final": False}, courses, NOV)
    assert rows(db) == [("presentation", "2026-12-17", "기말 발표", "final")]
    r = store.exam_rows(db)[0]
    assert (r["time"], r["place"], r["edited"]) == ("16:00", "공7-219", 1)
    service.sync_notices(db, NOV, None, courses)                   # 다시 읽어도 그대로
    assert rows(db) == [("presentation", "2026-12-17", "기말 발표", "final")]

    service.set_course_exams(db, SE, {"final": True}, courses, NOV)
    f = final_row(db)
    assert rows(db) == [("final", "2026-12-17", "기말고사", "")]
    assert (f["time"], f["place"], f["edited"]) == ("16:00", "공7-219", 1)


def test_manual_exam_stays_when_turned_off(db):
    """직접 넣은 시험은 진짜 정보다 — 끄더라도 발표로 바꾸지 않는다."""
    add_exam(db, when="2026-12-15", etype="final", course=SE)
    out = service.set_course_exams(db, SE, {"final": False}, courses, NOV)
    assert out["moved"] == [] and rows(db) == [("final", "2026-12-15", "기말고사", "")]


def test_deleted_presentation_is_not_resurrected(db):
    store.set_course_setting(db, SE, final=False)
    make_eclass([FINAL])
    service.sync_notices(db, NOV, None, courses)
    service.delete_exam(db, store.exam_rows(db)[0]["id"])
    make_eclass([FINAL, (SE, "2026-11-28 08:00", "강의실 변경", "발표 순서는 추후 공지합니다")])
    service.sync_notices(db, NOV, None, courses)
    assert rows(db) == []


def test_existing_presentation_on_that_day_absorbs_the_exam(db):
    """그 날짜에 발표가 이미 있으면 시험 줄만 치운다 — 같은 날 발표가 둘이 되지 않는다."""
    make_eclass([(OS, "2026-10-28 20:30", "향후 발표 일정 공지", CAPSTONE_FINAL)])
    service.sync_notices(db, NOV, None, courses)
    assert ("final", "2026-12-16", "기말고사", "") in rows(db, OS)
    service.set_course_exams(db, OS, {"final": False}, courses, NOV)
    assert [x for x in rows(db, OS) if x[1] == "2026-12-16"] == [("presentation", "2026-12-16", "최종 발표", "")]


def test_settings_change_is_picked_up_without_new_notices(db):
    """공지는 그대로인데 읽는 방법(과목 설정)이 바뀌었다 — 다음에 목록을 부를 때 저절로 맞춘다."""
    make_eclass([FINAL])
    assert [e["type"] for e in service.overview(db, courses, today=NOV)["exams"]] == ["final"]
    store.set_course_setting(db, SE, final=False)                  # 화면을 거치지 않고 설정만 바뀌어도
    assert [e["type"] for e in service.overview(db, courses, today=NOV)["exams"]] == ["presentation"]
    assert service.ensure_sync(db, NOV, get_courses=courses) is None        # 맞춘 뒤에는 다시 읽지 않는다


def test_rule_version_change_rereads_the_same_notices(db, monkeypatch):
    """추출 규칙을 고치면 같은 공지라도 한 번 다시 읽는다 (notices.RULES_VERSION)."""
    from exams import notices
    make_eclass([FINAL])
    assert service.ensure_sync(db, NOV, get_courses=courses)["new"] == 1
    assert service.ensure_sync(db, NOV, get_courses=courses) is None
    monkeypatch.setattr(notices, "RULES_VERSION", notices.RULES_VERSION + 1)
    assert service.ensure_sync(db, NOV, get_courses=courses) is not None
    assert service.ensure_sync(db, NOV, get_courses=courses) is None
