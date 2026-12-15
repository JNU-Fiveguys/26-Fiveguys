"""학과 마스터 점검(master_audit) — 별표1 이름 맞추기 · 교육과정검색 실측 · 줄마다 '마지막으로 신입생을 받은 해' 판정.
학교에 접속하지 않는다(표·교과목 유무는 흉내 낸 것). 모양은 2026-11-27 전 학과 실측에서 본 그대로다."""
import json

from student import master_audit as A
from student.master_crawl import SourceError


def line(code, college, department, major=None, dept_code=None, single=False):
    """master.entries() 한 줄 모양. 전공 줄이면 code = 전공 코드, single 이면 '전공 하나뿐(이름 같음)' 줄."""
    is_major = major is not None or single
    return {"code": code, "collegeCode": "c-" + college, "college": college, "deptCode": dept_code or code,
            "department": department, "majorCode": code if is_major else None, "major": major}


def table(units=(), majors=()):
    ms = {(A.norm(d), A.norm(m)) for d, m in majors}
    return {"units": {A.norm(u) for u in units}, "majors": ms, "parents": {d for d, _ in ms}}


def with_anchor(es, tables, cur, before=()):
    """줄인 번호(10·382 …)를 쓰는 테스트용 — 그 줄들이 '올해 새로 만든 번호'로 보이지 않게, 작년 표에도 있고 작년 교과목도 있던
    큰 번호 한 줄('닻학과' 99999)을 끼운다. 실제로는 이 자리에 3000136x 가 온다(그보다 뒤의 번호만 새 코드다).
    classify 의 인자 넷(entries, tables, cur, before)을 돌려준다."""
    latest = max(tables)
    tables = {y: {**t, "units": t["units"] | {A.norm("닻학과")}} for y, t in tables.items()}
    tables.setdefault(latest - 1, table(units=["닻학과"]))
    return es + [line("99999", "닻대학", "닻학과")], tables, {**cur, "99999": latest}, set(before) | {"99999"}


def test_load_tables_reads_names_only(tmp_path):
    p = tmp_path / "credits.json"
    p.write_text(json.dumps({"years": {
        "2010": [{"name": "깨진이름깨진이름"}],
        "2026": [{"name": "자율전공학부(1년)", "ok": False, "partial": True},          # 1학년분만 적힌 줄도 '신입생을 받는 곳'
                 {"name": "건축·도시설계전공", "dept": "건축학부"}, {"name": "건축․도시설계전공", "dept": "건축학부", "variant": "공학인증"},
                 {"name": "행정학과"}]}}, ensure_ascii=False), encoding="utf-8")
    t = A.load_tables(p)
    assert list(t) == [2026]                                                         # 2010 이전 표는 쓰지 않는다
    assert t[2026]["units"] == {"자율전공학부1년", "행정학과"}
    assert t[2026]["majors"] == {("건축학부", "건축도시설계전공")} and t[2026]["parents"] == {"건축학부"}


def test_place_in_the_table():
    assert A.place(line("1", "사회과학대학", "행정학과")) == ("", "행정학과")
    assert A.place(line("2", "공과대학", "건축학부", "건축·도시설계전공", "1")) == ("건축학부", "건축도시설계전공")
    assert A.place(line("3", "연계전공", "연계전공", "국제통상연계전공", "1")) == ("", "국제통상연계전공")      # 묶음 아래는 학과처럼 적힌다
    assert A.place(line("4", "직할학부", "자율전공학부", "자율전공학부(4년)", "1")) == ("", "자율전공학부4년")
    assert A.place(line("5", "AI융합대학", "로봇공학융합전공", dept_code="4", single=True)) == ("", "로봇공학융합전공")


def test_strict_names_keep_old_departments_out():
    """전공 이름이 같아도 학부 이름이 다르면 그 전공 줄이 아니다 — 옛 학부의 전공이 지금 것으로 보이지 않게."""
    es = [line("100", "사범대학", "특수교육학부"), line("101", "사범대학", "특수교육학부", "유아특수교육전공", "100"),
          line("90", "사범대학", "교육학부"), line("91", "사범대학", "교육학부", "유아특수교육전공", "90")]
    tables = {2025: table(majors=[("특수교육학부", "유아특수교육전공")]), 2026: table(majors=[("특수교육학부", "유아특수교육전공")])}
    f = A.classify(es, tables, {"100": 2026}, before={"100"})                        # 교과목은 학부 코드에만 편성돼 있다
    assert f["100"]["last"] == 2026 and f["101"] == {"last": 2026, "table": [2025, 2026]}
    assert f["90"] == {"last": None, "why": "none"} and f["91"] == {"last": None, "why": "none"}


def test_same_name_goes_to_the_code_with_courses():
    """같은 자리를 여러 코드가 차지하면 교과목이 있는 코드가 주인 — 행정학과(법과대학·문화사회과학대학·사회과학대학)."""
    es = [line("382", "법과대학", "행정학과"), line("943", "문화사회과학대학", "행정학과"), line("657", "사회과학대학", "행정학과")]
    tables = {y: table(units=["행정학과"]) for y in (2025, 2026)}
    f = A.classify(*with_anchor(es, tables, {"657": 2026}))
    assert f["657"] == {"last": 2026, "table": [2025, 2026], "cur": 2026}
    assert f["382"] == {"last": None, "table": [2025, 2026], "why": "dup"} and f["943"]["why"] == "dup"


def test_same_name_without_evidence_keeps_both():
    """어느 코드에도 교과목이 없으면 가릴 수 없다 — 둘 다 표의 해를 받는다(둘 다 2013학년도까지 모집한 건축학과)."""
    es = [line("151", "공과대학", "건축학과"), line("869", "공학대학", "건축학과")]
    tables = {2013: table(units=["건축학과"]), 2026: table()}
    f = A.classify(es, tables, {})
    assert f["151"]["last"] == f["869"]["last"] == 2013


def test_same_name_each_keeps_its_own_years():
    """둘 다 교과목이 있었으면 — 먼저 끊긴 쪽은 제 교과목이 있던 해까지, 표의 뒤 해는 가장 늦게까지 살아 있던 코드의 것이다."""
    es = [line("1", "가대학", "기계학과"), line("2", "나대학", "기계학과")]
    tables = {y: table(units=["기계학과"]) for y in range(2021, 2027)}
    f = A.classify(es, tables, {"1": 2026, "2": 2022})
    assert f["1"]["last"] == 2026 and f["2"]["last"] == 2022


def test_the_place_owner_keeps_table_years_ahead_of_courses():
    """별표1 이 교육과정보다 한 해 앞서 나오거나(개정 직후) 그 코드의 올해분만 아직 안 올라왔을 때 —
    같은 이름의 옛 코드가 있다는 이유로 자리의 주인이 '예전'으로 밀리면 안 된다(혼자 있는 줄과 똑같이 표의 마지막 해를 받는다)."""
    es = [line("1", "가대학", "기계학과"), line("2", "나대학", "기계학과"), line("3", "다대학", "혼자학과")]
    tables = {y: table(units=["기계학과", "혼자학과"]) for y in range(2021, 2028)}       # 표는 2027학년도까지
    f = A.classify(es, tables, {"1": 2026, "2": 2022, "3": 2026})                         # 교과목은 2026학년도분까지만 올라와 있다
    assert f["1"]["last"] == f["3"]["last"] == 2027 and f["2"]["last"] == 2022
    # 전공 줄 둘 — 학부 코드의 교과목이 2024·2023 에서 끊겼고 표에는 그 전공이 올해 있다: 늦게까지 살아 있던 쪽이 주인이다(둘 다 숨지 않는다)
    es = [line("10", "가대학", "새학부"), line("11", "가대학", "새학부", "가전공", "10"),
          line("20", "나대학", "새학부"), line("21", "나대학", "새학부", "가전공", "20")]
    f = A.classify(*with_anchor(es, {2026: table(majors=[("새학부", "가전공")])}, {"10": 2024, "20": 2023}))
    assert f["11"]["last"] == 2026 and f["21"] == {"last": None, "table": [2026, 2026], "why": "dup"}


def test_a_line_gone_from_the_list_does_not_hold_its_place():
    """목록에서 사라진 줄(retired)은 자리를 다투지 않는다 — 운영 중인 학과의 번호가 바뀌어 옛 번호가 목록에서 빠졌을 때,
    남은 같은 이름 줄이 '옛 코드'로 숨으면 그 자리에 보이는 줄이 하나도 없게 된다."""
    gone = {**line("657", "사회과학대학", "행정학과"), "why": "gone"}                  # 교과목이 있던 번호가 목록에서 사라졌다
    es = [gone, line("382", "법과대학", "행정학과")]
    f = A.classify(*with_anchor(es, {y: table(units=["행정학과"]) for y in (2025, 2026)}, {"657": 2026}))
    assert f["382"] == {"last": 2026, "table": [2025, 2026]}                            # 표에 있는 자리를 차지하는 줄은 이것뿐이다
    assert f["657"]["last"] == 2026                                                     # 제 근거는 그대로 적어 둔다(화면은 gone 으로 숨긴다)


def test_major_lines_compare_by_their_departments():
    """전공 코드에는 교과목이 없고 학부 코드에만 편성된 전공 — 전공 줄끼리는 학부 코드의 교과목으로 가린다."""
    es = [line("10", "자연과학대학", "생명과학기술학부"), line("11", "자연과학대학", "생명과학기술학부", "생명과학전공", "10"),
          line("20", "직할학부", "생명과학기술학부"), line("21", "직할학부", "생명과학기술학부", "생명과학전공", "20")]
    tables = {2026: table(majors=[("생명과학기술학부", "생명과학전공")])}
    f = A.classify(*with_anchor(es, tables, {"10": 2026}))
    assert f["11"]["last"] == 2026 and f["21"] == {"last": None, "table": [2026, 2026], "why": "dup"}
    assert f["10"]["last"] == 2026 and f["20"]["why"] == "dup"


def test_dup_means_someone_else_holds_the_place_now():
    """'같은 이름의 지금 학과가 따로 있다'(dup)는 그 자리의 주인이 올해도 있을 때만 — 주인도 오래전에 끝났으면 그냥 예전 줄이다."""
    es = [line("10", "가대학", "건축학부"), line("11", "가대학", "건축학부", "건축학전공", "10"),
          line("20", "나대학", "건축학부"), line("21", "나대학", "건축학부", "건축학전공", "20")]
    tables = {2013: table(majors=[("건축학부", "건축학전공")]), 2026: table(majors=[("건축학부", "건축설계전공")])}
    f = A.classify(*with_anchor(es, tables, {"10": 2026}))         # 가대학 건축학부는 지금도 있지만 '건축학전공'은 2013학년도까지
    assert f["11"] == {"last": 2013, "table": [2013, 2013]}
    assert f["21"] == {"last": None, "table": [2013, 2013], "why": "none"}      # 자리를 내줬지만 그 자리도 끝났다
    assert f["20"]["why"] == "dup"                                 # '건축학부'라는 자리는 가대학 것이 지금도 있다


def test_department_line_and_major_line_cannot_be_compared():
    """'자율전공학부 › 자율전공학부(1년)'(전공 줄, 학부에 교과목 있음)과 '자율전공학부(1년)'(학과 줄, 교과목 없음) —
    학부의 교과목은 다른 전공 것일 수 있어 근거가 못 된다. 둘 다 남긴다."""
    es = [line("13", "직할학부", "자율전공학부"), line("125", "직할학부", "자율전공학부", "자율전공학부(1년)", "13"),
          line("365", "직할학부", "자율전공학부(1년)")]
    tables = {2026: table(units=["자율전공학부(1년)", "자율전공학부(4년)"])}
    f = A.classify(es, tables, {"13": 2026})
    assert f["125"]["last"] == 2026 and f["365"]["last"] == 2026


def _first_year_program(own_until, extra=None):
    """자율전공학부(1년) 모양 — 옛 코드(전공 줄)의 교과목이 own_until 에서 끊기고, 같은 이름의 새 코드(학과 줄)는 교과목이 없다."""
    es = [line("30001013", "직할학부", "자율전공학부"),
          line("30001125", "직할학부", "자율전공학부", "자율전공학부(1년)", "30001013"),
          line("30001228", "공과대학", "전자공학과"),                     # 2023학년도까지 교과목이 있던 다른 학과 — 그때 이미 있던 번호
          line("30001365", "직할학부", "자율전공학부(1년)")] + (extra or [])
    tables = {y: table(units=["자율전공학부(1년)", "전자공학과"] if y <= 2023 else ["자율전공학부(1년)"]) for y in range(2021, 2027)}
    cur = {"30001013": 2026, "30001125": own_until, "30001228": 2023}
    return es, tables, cur


def test_newer_code_takes_over_when_the_old_ones_courses_stopped():
    """옛 코드의 교과목이 두 해 넘게 끊겼는데 표에는 그 자리가 계속 있고, 교과목 없는 줄이 그 뒤에 만들어진 번호면 —
    그 줄이 뒤를 이은 코드다(숨기면 올해 신입생의 소속이 '예전 학과'가 된다). 옛 코드는 제 교과목이 있던 해까지."""
    es, tables, cur = _first_year_program(2023)
    f = A.classify(es, tables, cur, before={"30001013"})
    assert f["30001365"] == {"last": 2026, "table": [2021, 2026]}
    assert f["30001125"] == {"last": 2023, "table": [2021, 2026], "cur": 2023}


def test_one_missing_year_is_not_a_takeover():
    """교과목이 한 해만 비었으면 올해분이 아직 안 올라온 것일 수 있다 — 자리는 여전히 그 코드의 것이고,
    교과목 없는 옛 번호는 같은 이름의 옛 코드다. (그 뒤에 만들어진 번호는 '새로 생긴 줄'이라 따로 남는다.)"""
    old = line("30000943", "문화사회과학대학", "자율전공학부(1년)")
    es, tables, cur = _first_year_program(2025, [old])
    f = A.classify(es, tables, cur, before={"30001013", "30001125"})
    assert f["30001125"]["last"] == 2026
    assert f["30000943"] == {"last": None, "table": [2021, 2026], "why": "dup"}
    assert f["30001365"] == {"last": None, "table": [2021, 2026], "new": True}


def test_newly_listed_line_is_new_whatever_its_number():
    """학과 목록에 새로 올라온 줄(since)은 번호가 예전 것이어도 새로 생긴 줄이다 — 2027학년도 공학대학 컴퓨터공학과는
    예전 번호(30000861)를 다시 쓴다. 같은 이름의 줄이 지금 운영 중이어도 '옛 코드'로 숨기지 않는다."""
    es = [line("30001364", "AI융합대학", "국제개발협력학융합전공"),
          line("30000150", "공과대학", "컴퓨터공학과"),                           # 옛 조직 — 근거 없음
          {**line("30000861", "공학대학", "컴퓨터공학과"), "since": "2026-11-27"},  # 오늘 목록에 처음 올라왔다
          line("30000827", "간호대학", "간호학과"),
          {**line("30000900", "새대학", "간호학과"), "since": "2026-11-27"},        # 지금 운영 중인 학과와 이름이 같은 새 줄
          {**line("30000701", "새대학", "작년에올라온학과"), "since": "2025-12-01"},  # 작년에 올라왔다 — 한 해는 더 봐준다
          {**line("30000700", "옛대학", "옛학과"), "since": "2024-03-02"}]          # 올라온 지 두 해 — 근거가 쌓일 시간이 있었다
    tables = {y: table(units=["국제개발협력학융합전공", "간호학과"]) for y in (2025, 2026)}
    f = A.classify(es, tables, {"30001364": 2026, "30000827": 2026}, before={"30001364", "30000827"})
    assert f["30000861"] == {"last": None, "new": True} and f["30000150"] == {"last": None, "why": "none"}
    assert f["30000900"] == {"last": None, "table": [2025, 2026], "new": True}
    assert f["30000701"] == {"last": None, "new": True} and f["30000700"] == {"last": None, "why": "none"}
    # 다음 학년도 신설은 전해에 목록에 오른다 — 표가 그 학년도(2027)로 넘어간 뒤에도, 교과목이 올라오기 전까지 숨기지 않는다
    tables[2027] = table(units=["국제개발협력학융합전공", "간호학과"])
    assert A.classify(es, tables, {"30001364": 2026, "30000827": 2026}, before={"30001364", "30000827"})["30000861"] == {"last": None, "new": True}


def test_a_code_that_already_existed_cannot_take_over():
    """교과목이 끊긴 해에 이미 있던 번호(옛 조직의 코드)는 뒤를 이은 코드가 아니다."""
    old = line("30000943", "문화사회과학대학", "자율전공학부(1년)")          # 30001228 보다 앞 번호 — 2023학년도에 이미 있었다
    es, tables, cur = _first_year_program(2023, [old])
    f = A.classify(es, tables, cur, before={"30001013"})
    assert f["30001365"]["last"] == 2026 and f["30000943"]["last"] is None
    assert f["30000943"]["why"] == "dup"                                  # 그 자리는 새 코드가 지금 차지하고 있다


def test_table_and_courses_fill_each_other():
    es = [line("1", "의과대학", "의학과"), line("2", "의과대학", "의학과(6년제)"), line("3", "공학대학", "기계설계공학부")]
    tables = {2022: table(units=["의학과", "기계설계공학부"]), 2026: table(units=["의학과"])}
    f = A.classify(es, tables, {"2": 2026, "3": 2022})
    assert f["1"] == {"last": 2026, "table": [2022, 2026]}                 # 표에만 있다(교육과정검색에 편성이 없는 곳)
    assert f["2"] == {"last": 2026, "cur": 2026}                           # 교육과정에만 있다(표에는 다른 이름으로)
    assert f["3"] == {"last": 2022, "table": [2022, 2022], "cur": 2022}    # 2022학년도까지 모집


def test_next_year_courses_do_not_move_the_horizon():
    """새 학년도 교과목이 교육과정검색에 먼저 올라와도(3월 전후) '지금'의 기준은 별표1 의 마지막 해 —
    아직 안 올라온 학과들이 한꺼번에 '예전'으로 밀리지 않는다."""
    es = [line("1", "가대학", "먼저올린학과"), line("2", "가대학", "아직안올린학과"), line("3", "가대학", "작년에끝난학과")]
    tables = {2025: table(units=["먼저올린학과", "아직안올린학과", "작년에끝난학과"]), 2026: table(units=["먼저올린학과", "아직안올린학과"])}
    cur = {"1": 2027, "2": 2026, "3": 2025}
    assert A.horizon(tables, cur) == 2026
    doc = A.build(es, tables, cur, [], {})
    assert doc["latest"] == 2026 and doc["curriculumYears"] == [2021, 2027]
    from student import master
    assert [master.tier(doc, c, now=2027)[0] for c in "123"] == ["current", "current", "past"]


def test_lines_without_evidence():
    es = [line("30001364", "AI융합대학", "국제개발협력학융합전공"),         # 작년 표에도 있고 작년 교과목도 있던 가장 늦은 코드
          line("30001373", "공학대학", "디지털융합정보학과"),               # 올해 처음 교과목이 생긴 코드
          line("30001375", "인문사회융합인재양성대학", "디지털경제융합전공"),  # 올해 생겼는데 작년분 교과목까지 함께 편성된 융합전공
          line("30000142", "공과대학", "공업화학과"),                       # 옛 조직
          line("30001331", "광주전남지역혁신", "해상풍력융합전공"),         # 만든 지 여러 해인데 근거가 없다 → 쓰이지 않는 코드
          line("30001367", "공학대학", "융합산업학과"),                     # 올해 만들어진 코드 — 근거가 쌓일 시간이 없었다
          line("30001388", "공과대학", "에너지공학부"),                     # 다음 학년도 신설
          line("30000476", "의과대학", "의학과"), line("30001378", "의과대학", "의학과", "미생물학및면역학교실", "30000476"),
          line("30000490", "의과대학", "의학과", "내분비대사내과", "30000476"),
          line("40000114", "의과대학", "의학도서관"),                       # 다른 번호 체계 — 숫자가 커도 새 코드가 아니다
          line("30900269", "자연과학대학", "분자생명과학계열", "화학과", "30000836"),
          line("30000594", "연계전공", "연계전공"), line("30000595", "연계전공", "연계전공", "국제통상연계전공", "30000594")]
    tables = {2025: table(units=["국제개발협력학융합전공", "의학과", "국제통상연계전공"]),
              2026: table(units=["국제개발협력학융합전공", "디지털융합정보학과", "디지털경제융합전공", "의학과", "국제통상연계전공"])}
    cur = {"30001364": 2026, "30001373": 2026, "30001375": 2026, "30000595": 2026}
    before = {"30001364", "30001375", "30000595"}
    f = A.classify(es, tables, cur, before)
    # '작년에 이미 있던 코드'는 두 근거가 다 있어야 한다 — 30001375 는 작년분 교과목은 있지만 작년 표에는 없어 치지 않는다.
    # 그것까지 치면 그 앞 번호인 융합산업학과(30001367)가 '만든 지 오래됐는데 근거 없는 코드'로 숨는다
    assert A.settled_code(es, tables, cur, before) == 30001364
    assert f["30000142"] == {"last": None, "why": "none"} and f["30001331"] == {"last": None, "why": "none"}
    assert f["30001367"] == {"last": None, "new": True} and f["30001388"] == {"last": None, "new": True}
    assert f["30001378"] == {"last": None, "why": "org"} and f["30000490"]["why"] == "org"      # 새 코드여도 교실은 조직
    assert f["40000114"]["why"] == "org" and f["30900269"] == {"last": None, "why": "none"}
    assert f["30000594"] == {"last": None, "why": "org"}                   # 묶음 줄은 고를 곳이 아니다(아래 전공에 교과목이 있어도)
    assert f["30000595"]["last"] == 2026
    # 교과목 실측이 하나도 없으면 '근거가 없다'는 이유로는 숨기지 않는다
    assert A.classify(es, tables, {})["30000142"] == {"last": None, "new": True}


class FakeHttp:
    """코드·학년도 → 교과목이 있으면 결과 표가 있는 화면, 없으면 검색 칸만 있는 화면."""

    def __init__(self, has, broken=()):
        self.has, self.broken, self.calls = has, set(broken), []

    def get(self, url):
        q = dict(kv.split("=") for kv in url.split("?", 1)[1].split("&"))
        key = (q["aDept"], int(q["aYear"]))
        self.calls.append(key)
        if key in self.broken:
            raise SourceError("접속 실패")
        form = '<select id="x_ddl_sch_DEPT"></select>'
        return form + ('<table id="x_grvwList"></table>' if key in self.has else "")


def test_presence_walks_back_until_courses_are_found(tmp_path):
    http = FakeHttp({("A", 2026), ("A", 2025), ("N", 2026), ("B", 2024)})
    p = A.Presence(tmp_path / "cache.json", http=http, log=lambda s: None)
    codes = {"A": "col", "N": "col", "B": "col", "C": "col"}
    cur, unknown, before = p.last_years(codes, range(2023, 2027))
    assert cur == {"A": 2026, "N": 2026, "B": 2024, "C": None} and unknown == []
    assert before == {"A", "B"}                                    # N 은 올해 처음 교과목이 생긴 코드
    # 올해 있는 코드에는 작년분만 한 번 더 묻고, 그 앞은 묻지 않는다
    assert [k for k in http.calls if k[0] == "A"] == [("A", 2026), ("A", 2025)]
    assert [k for k in http.calls if k[0] == "B"] == [("B", 2026), ("B", 2025), ("B", 2024)]
    assert [k for k in http.calls if k[0] == "C"] == [("C", 2026), ("C", 2025), ("C", 2024), ("C", 2023)]
    # 받아 둔 것은 다시 묻지 않는다 — 오프라인으로도 같은 답
    again = A.Presence(tmp_path / "cache.json", offline=True, log=lambda s: None)
    assert again.last_years(codes, range(2023, 2027)) == (cur, [], before)
    # 받아 둔 것이 없는 코드는 '없다'가 아니라 '모른다'
    assert again.last_years({"D": "col"}, range(2025, 2027)) == ({"D": None}, ["D"], set())


def test_presence_does_not_take_a_failed_request_for_no_courses(tmp_path):
    http = FakeHttp({("A", 2025)}, broken={("A", 2026)})
    p = A.Presence(tmp_path / "cache.json", http=http, log=lambda s: None)
    cur, unknown, before = p.last_years({"A": "col", "B": "col"}, [2025, 2026])
    # A 는 2025 에서 찾았지만 2026 요청이 실패했다 — 진짜 마지막 해가 2026 일 수 있으니 '확인하지 못함'으로 남긴다
    assert cur == {"A": 2025, "B": None} and unknown == ["A"] and p.errors == 1
    assert before == {"A"}
    p2 = A.Presence(tmp_path / "cache2.json", http=FakeHttp(set(), broken={("B", 2026)}), log=lambda s: None)
    assert p2.last_years({"B": "col"}, [2025, 2026]) == ({"B": None}, ["B"], set())     # 실패한 해가 있으면 '없다'고 단정하지 않는다
    # 올해 있는 코드의 작년분 요청이 실패해도 마찬가지 — '올해 처음 생긴 코드'로 단정하지 않는다
    p3 = A.Presence(tmp_path / "cache3.json", http=FakeHttp({("N", 2026)}, broken={("N", 2025)}), log=lambda s: None)
    assert p3.last_years({"N": "col"}, [2025, 2026]) == ({"N": 2026}, ["N"], set())


def test_presence_asks_again_when_no_courses_gets_old(tmp_path, monkeypatch):
    """올해·다음 학년도의 '교과목 없음'은 뒤늦게 편성될 수 있다 — 받은 지 한 달이 넘었으면 다시 묻는다. 지난 학년도분과 '있음'은 그대로 믿는다."""
    from datetime import date, timedelta

    from student import config as C
    monkeypatch.setattr(C, "current_year", lambda: 2026)
    old = (date.today() - timedelta(days=A.NEGATIVE_TTL_DAYS + 1)).isoformat()
    cache = {"A:2026": {"has": False, "pages": 0, "at": old},          # 낡은 '없음' — 그 뒤 편성됐다
             "A:2025": {"has": False, "pages": 0, "at": old},          # 지난 학년도 — 다시 묻지 않는다
             "B:2026": {"has": False, "pages": 0, "at": date.today().isoformat()},   # 방금 받은 '없음'
             "B:2025": {"has": False, "pages": 0},
             "C:2026": {"has": False, "pages": 0},                     # 받은 날이 안 적힌 예전 기록 — 낡은 것으로 본다
             "C:2025": {"has": True, "pages": 1}}
    (tmp_path / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
    http = FakeHttp({("A", 2026)})
    p = A.Presence(tmp_path / "cache.json", http=http, log=lambda s: None)
    cur, unknown, _ = p.last_years({"A": "col", "B": "col", "C": "col"}, [2025, 2026])
    assert cur == {"A": 2026, "B": None, "C": 2025} and unknown == []
    assert sorted(http.calls) == [("A", 2026), ("C", 2026)]                     # A·C 의 올해분만 다시 물었다
    saved = json.loads((tmp_path / "cache.json").read_text(encoding="utf-8"))
    assert saved["C:2026"] == {"has": False, "pages": 0, "at": date.today().isoformat()}   # 다시 받은 날을 적어 둔다
    # 오프라인은 받아 둔 것을 그대로 믿는다
    (tmp_path / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
    off = A.Presence(tmp_path / "cache.json", offline=True, log=lambda s: None)
    assert off.last_years({"A": "col"}, [2025, 2026])[0] == {"A": None}


def test_run_offline_then_reclassify(db, set_status, tmp_path, monkeypatch):
    """도구 전체 흐름 — 받아 둔 실측으로 판정해 결과 파일을 쓰고(--offline), 그 파일의 실측 원본만으로 같은 판정을 다시 만든다(--reclassify)."""
    from conftest import write_master
    from student import config as C, master
    from test_master import DUPLICATES
    write_master(DUPLICATES)
    credits = tmp_path / "credits.json"
    credits.write_text(json.dumps({"years": {
        "2023": [{"name": "행정학과"}, {"name": "신문방송학과"}, {"name": "의학과"}, {"name": "경제학부"}],
        "2026": [{"name": "행정학과"}, {"name": "미디어커뮤니케이션학과"}, {"name": "의학과"}, {"name": "경제학부"}]}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(A, "CREDITS", credits)
    codes = A.line_codes(master.entries())
    alive = {"30000657": 2026, "30000316": 2023, "30001337": 2026, "30000467": 2026}
    cache = {f"{c}:{y}": {"has": alive.get(c) == y, "pages": 1 if alive.get(c) == y else 0}
             for c in codes for y in range(2021, 2027) if not alive.get(c) or y >= alive[c]}
    cache["30000657:2025"] = {"has": True, "pages": 1}                 # 올해 있는 코드가 작년에도 있었는가
    cache["30001337:2025"] = cache["30000467:2025"] = {"has": True, "pages": 1}
    (tmp_path / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
    out = tmp_path / "status.json"
    log: list[str] = []
    s = A.run(offline=True, cache=tmp_path / "cache.json", out=out, log=log.append)
    doc = json.loads(out.read_text(encoding="utf-8"))
    # '작년에 이미 있던 코드' = 작년 표에도 이름이 있고 올해보다 앞선 해의 교과목도 있는 코드 (미디어커뮤니케이션학과는 2023 표에 없다)
    assert doc["unverified"] == [] and doc["latest"] == 2026 and doc["settledCode"] == "30000657"
    assert doc["codes"]["30000382"] == {"last": None, "table": [2023, 2026], "why": "dup"}
    assert doc["codes"]["30000316"] == {"last": 2023, "table": [2023, 2023], "cur": 2023}
    assert doc["codes"]["30001388"] == {"last": None, "new": True} and doc["codes"]["30000142"]["why"] == "none"
    assert (s["lines"], s["selectable"]) == (11, 6) and any("고를 수 있는 줄 6" in x for x in log)   # 경제학전공은 표에 없어 예전 줄
    monkeypatch.setattr(C, "BUNDLED_STATUS", out)                      # 그 결과 파일을 원본 삼아 판정만 다시
    again = tmp_path / "again.json"
    A.run(reclassify=True, out=again, log=lambda s: None)
    assert json.loads(again.read_text(encoding="utf-8"))["codes"] == doc["codes"]


def test_run_keeps_the_app_file_while_codes_are_unverified(db, set_status, tmp_path, monkeypatch):
    """확인하지 못한 코드가 남아 있으면 앱이 읽는 결과 파일을 바꾸지 않는다 — '모른다'가 '교과목 없음'으로 굳으면 살아 있는 줄이 숨는다.
    다른 파일로는 쓴다(살펴보는 용도 — 확인하지 못한 코드가 적혀 있다)."""
    import pytest

    from conftest import write_master
    from student import config as C, master
    from test_master import DUPLICATES, FACTS
    write_master(DUPLICATES)
    set_status(FACTS)
    kept = C.BUNDLED_STATUS.read_text(encoding="utf-8")
    credits = tmp_path / "credits.json"
    credits.write_text(json.dumps({"years": {"2025": [{"name": "행정학과"}], "2026": [{"name": "행정학과"}]}}, ensure_ascii=False),
                       encoding="utf-8")
    monkeypatch.setattr(A, "CREDITS", credits)
    codes = A.line_codes(master.entries())
    cache = {f"{c}:{y}": {"has": False, "pages": 0} for c in codes for y in range(2021, 2027)}
    del cache["30000657:2026"]                                         # 한 코드의 올해분을 받지 못했다
    (tmp_path / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
    with pytest.raises(A.Incomplete):
        A.run(offline=True, cache=tmp_path / "cache.json", log=lambda s: None)
    assert C.BUNDLED_STATUS.read_text(encoding="utf-8") == kept and not C.BUNDLED_STATUS.with_suffix(".tmp").exists()
    trial = tmp_path / "trial.json"
    A.run(offline=True, cache=tmp_path / "cache.json", out=trial, log=lambda s: None)
    assert json.loads(trial.read_text(encoding="utf-8"))["unverified"] == ["30000657"]
    # 명령줄도 실패로 끝난다(결과 파일은 그대로)
    from student import __main__ as cli
    assert cli.main(["master-audit", "--offline", "--cache", str(tmp_path / "cache.json")]) == 1
    assert C.BUNDLED_STATUS.read_text(encoding="utf-8") == kept
    # 결과 파일의 실측 원본에 없는 코드가 학과 목록에 생겼으면 --reclassify 로는 안 된다(실측을 돌려야 한다)
    cache["30000657:2026"] = {"has": True, "pages": 1}
    (tmp_path / "cache.json").write_text(json.dumps(cache), encoding="utf-8")
    A.run(offline=True, cache=tmp_path / "cache.json", log=lambda s: None)          # 다 확인됐으면 쓴다
    written = json.loads(C.BUNDLED_STATUS.read_text(encoding="utf-8"))
    assert written["unverified"] == [] and written["codes"]["30000657"]["last"] == 2026
    grown = json.loads(json.dumps(DUPLICATES))
    grown["colleges"][-1]["departments"].append({"code": "30001401", "name": "양자공학과", "majors": []})
    write_master(grown)
    with pytest.raises(A.Incomplete):
        A.run(reclassify=True, log=lambda s: None)
    assert json.loads(C.BUNDLED_STATUS.read_text(encoding="utf-8")) == written


def test_build_and_read_back(db, set_status, tmp_path):
    """build 가 만든 파일을 master 가 그대로 읽어 선택기 상태가 된다."""
    from conftest import write_master
    from student import config as C, master
    from test_master import DUPLICATES
    write_master(DUPLICATES)
    set_status({})
    es = master.entries()
    tables = {2019: table(units=["행정학과", "신문방송학과", "의학과"], majors=[("경제학부", "경제학전공")]),
              2023: table(units=["행정학과", "신문방송학과", "의학과", "경제학부"]),
              2026: table(units=["행정학과", "미디어커뮤니케이션학과", "의학과", "경제학부"])}
    alive = {"30000657": 2026, "30000316": 2023, "30001337": 2026, "30000467": 2026}
    cur = {c: alive.get(c) for c in A.line_codes(es)}                  # 실측한 코드 전부 — 교과목이 없던 코드는 None 으로 적힌다
    doc = A.build(es, tables, cur, [], master.load(), {"30000657"})
    assert doc["latest"] == 2026 and doc["tableYears"] == [2019, 2026] and doc["unverified"] == []
    # 실측 원본을 같이 적어 둔다 — 그것만으로 같은 판정을 다시 만들 수 있다(--reclassify)
    assert doc["courses"] == cur and doc["existedBefore"] == ["30000657"] and doc["settledCode"] == "30000657"
    back = A.evidence(doc, A.line_codes(es))
    assert back[0]["30000142"] is None and back[0]["30000657"] == 2026 and back[1] == []
    assert A.build(es, tables, *back[:2], master.load(), back[2])["codes"] == doc["codes"]
    # 실측한 적이 없는 코드(그 뒤 학과 목록에 새로 올라온 줄)는 '교과목 없음'이 아니라 '확인하지 못함'이다
    assert A.evidence(doc, list(A.line_codes(es)) + ["30009999"])[1] == ["30009999"]
    C.BUNDLED_STATUS.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    master._status.update(sig=None)
    by = {e["path"]: (e["status"], e["until"], e["why"]) for e in master.entries()}
    assert by == {
        "법과대학 › 행정학과": ("old", None, "dup"), "사회과학대학 › 행정학과": ("current", None, None),
        "사회과학대학 › 신문방송학과": ("past", 2023, None), "사회과학대학 › 미디어커뮤니케이션학과": ("current", None, None),
        "의과대학 › 의학과": ("current", None, None), "의과대학 › 의학과 › 내과학교실": ("old", None, "org"),
        "의과대학 › 의학도서관": ("old", None, "org"), "경영대학 › 경제학부": ("current", None, None),
        "경영대학 › 경제학부 › 경제학전공": ("past", 2019, None), "공과대학 › 공업화학과": ("old", None, "none"),
        "공과대학 › 에너지공학부": ("current", None, None)}
    out = []
    s = A.summarize(doc, master.entries(), out.append)
    assert (s["lines"], s["selectable"]) == (11, 7) and "고를 수 있는 줄 7" in out[0]
