"""룰셋 자동 매칭(C2 6절 · 교학규정 별표1) · 검사 · 교육과정 표 파싱 · 기이수성적 표 파싱 · 별표1 표 읽기."""
import pytest

from conftest import FIXTURES, PROFILE_2021
from graduation import byltable, credits, curriculum, hakstd, rules


def prof(department, major=None, year=2023, college=None, **kw):
    """C2 matching_view 모양 — 별표1 은 학과·전공 '이름'으로 찾는다 (코드는 내 수정본·교육과정에만 쓴다)."""
    return {"collegeCode": "c", "college": college, "deptCode": "d:" + department, "department": department,
            "majorCode": ("m:" + major) if major else None, "major": major, "admissionYear": year, "track": "single", **kw}


def match(p, track=None, **kw):
    return rules.match(p["deptCode"], p["majorCode"], p["admissionYear"], track or p["track"], profile=p, **kw)


def areas(m):
    return {a["key"]: a["minCredits"] for a in m["ruleset"]["areas"]}


# ── 자동 매칭 — 학과·학번에 따라 기준이 바뀐다 (전역 G7) ─────────

def test_table_gives_every_department_its_own_numbers():
    """몇 곳을 골라 별표1 원문 값과 맞는지 — 단과대학·캠퍼스·학제가 다른 학과들."""
    want = {                                   # (학과, 전공, 입학년도) → (졸업학점, 교필, 교선, 전필, 전선, 전공심화)
        ("인공지능학부", "소프트웨어전공", 2023): (140, 18, 18, 15, 33, 21),
        ("경영학부", "회계학전공", 2023): (130, 5, 27, 24, 21, 21),
        ("간호학과", None, 2023): (130, 5, 24, 89, 12, 0),
        ("국어교육과", None, 2023): (150, 8, 24, 45, 27, 21),
        ("건축학부", "건축·도시설계전공", 2023): (160, 16, 14, 114, 12, 0),
        ("음악학과", "피아노전공", 2023): (130, 8, 22, 50, 20, 0),
        ("국제학부", "일본학전공", 2023): (130, 6, 24, 9, 30, 21),          # 여수캠퍼스 문화사회과학대학
        ("해양경찰학과", None, 2023): (130, 14, 16, 15, 33, 21),            # 여수캠퍼스 수산해양대학
        ("약학부", "약학전공", 2023): (225, 6, 26, 128, 65, 0),             # 6년제
    }
    for (dept, major, year), (total, ger, gee, mr, me, adv) in want.items():
        m = match(prof(dept, major, year))
        a = areas(m)
        assert m["level"] == "exact", (dept, major)
        assert m["ruleset"]["totalCredits"] == total, (dept, major)
        assert (a["ge_required"], a["ge_elective"], a["major_required"], a["major_elective"]) == (ger, gee, mr, me), (dept, major)
        assert a.get("major_advanced", 0) == adv, (dept, major)
        assert m["ruleset"]["minGpa"] == {"value": 1.75, "scale": 4.5}
        assert "별표 1" in m["ruleset"]["totalEvidence"] and str(year) in m["ruleset"]["totalEvidence"]


def test_admission_year_changes_the_numbers():
    by_year = {y: match(prof("통계학과", None, y)) for y in (2018, 2019, 2023)}
    assert [m["level"] for m in by_year.values()] == ["exact"] * 3
    assert areas(by_year[2018])["major_elective"] == 30 and areas(by_year[2023])["major_elective"] == 33
    assert by_year[2018]["ruleset"]["geCap"]["max"] == 42 and by_year[2023]["ruleset"]["geCap"]["max"] == 45
    assert by_year[2018]["ruleset"]["id"] != by_year[2019]["ruleset"]["id"]


def test_2024_table_comes_from_the_2024_revision():
    m = match(prof("인공지능학부", "인공지능전공", 2024))                 # 현행 별표1 에는 2024학년도 입학자용이 빠져 있다
    assert m["level"] == "exact" and m["ruleset"]["tableYear"] == 2024 and not m["warnings"]


def test_track_changes_what_is_required():
    p = prof("인공지능학부", "소프트웨어전공", 2023)
    single, double, minor = match(p, "single"), match(p, "double"), match(p, "minor")
    assert "major_advanced" in areas(single)                                  # 단일전공: 전공심화 21
    assert "major_advanced" not in areas(double) and "major_advanced" not in areas(minor)
    key = lambda m: [c["key"] for c in m["ruleset"]["certifications"]]        # noqa: E731
    assert "second_major" not in key(single)
    assert next(c for c in double["ruleset"]["certifications"] if c["key"] == "second_major")["label"] == "복수전공 이수"
    assert next(c for c in minor["ruleset"]["certifications"] if c["key"] == "second_major")["label"] == "부전공 이수"
    assert double["level"] == "exact" and not double["warnings"]
    major_el = next(a for a in double["ruleset"]["areas"] if a["key"] == "major_elective")
    assert major_el["overflowTo"] == "free"


def test_variant_for_engineering_accreditation():
    p = prof("전자공학과", None, 2023)
    m = match(p)
    assert [v["key"] for v in m["variants"]] == ["", "공학인증"] and m["variant"] is None
    assert areas(m)["major_advanced"] == 21 and m["ruleset"]["geCap"]["max"] == 45
    abeek = match(p, variant="공학인증")
    assert abeek["variant"] == "공학인증" and "major_advanced" not in areas(abeek)   # 인증 과정은 전공 77, 심화 없음
    assert areas(abeek)["major_elective"] == 27 and abeek["ruleset"]["geCap"]["max"] == 54
    assert match(prof("통계학과"))["variants"] == []


def test_department_without_major_chosen():
    same = match(prof("인공지능학부", None, 2023))                         # 전공 배정 전 — 전공들의 기준이 같다
    assert same["level"] == "dept" and same["ruleset"]["totalCredits"] == 140 and not same["warnings"]
    differ = match(prof("경영학부", None, 2023))                           # 경영학전공 18+27 / 회계학전공 24+21
    assert differ["level"] == "approx" and "전공에 따라" in differ["warnings"][0]


def test_nearest_year_when_table_has_no_such_year():
    m = match(prof("통계학과", None, 2031))
    assert m["level"] == "nearest" and m["ruleset"]["tableYear"] == max(credits.years()) and "2031" in m["warnings"][0]
    assert m["ruleset"]["admissionYear"] == 2031


def test_unknown_department_is_none_and_profile_missing_warns():
    assert match(prof("없는학과"))["level"] == "none"
    m = rules.match(None, None, None)
    assert m["level"] == "none" and m["warnings"]


def test_alias_pattern_for_free_major_tracks():
    m = match(prof("자율전공학부", "자율전공학부(경제와사회)", 2023))
    assert m["level"] == "exact" and m["ruleset"]["totalCredits"] == 130


def test_supplement_gives_department_certifications():
    m = match(dict(PROFILE_2021, admissionYear=2023))                      # 인공지능학부 — 학과 졸업안내로 확인한 인증
    certs = {c["key"]: c for c in m["ruleset"]["certifications"]}
    assert set(certs) == {"thesis", "foreign_language"} and certs["foreign_language"]["hintCourses"] == ["생활영어1", "생활영어2"]
    generic = {c["key"] for c in match(prof("통계학과"))["ruleset"]["certifications"]}
    assert generic == {"major_area", "foreign_language"}                    # 교학규정 제60조 — 전공영역·외국어영역


def test_pre_2019_gets_manual_ge_area_item():
    certs = [c["key"] for c in match(prof("통계학과", None, 2017))["ruleset"]["certifications"]]
    assert "ge_area_rule" in certs                                           # 핵심교양 기준은 자동으로 세지 않는다 — 사용자가 표시


def test_user_ruleset_wins_but_official_is_still_reported():
    p = prof("통계학과")
    mine = {"id": "user:x", "areas": []}
    m = match(p, user=mine)
    assert m["ruleset"] is mine and m["level"] == "user" and m["warnings"] == []
    assert m["official"]["ruleset"]["totalCredits"] == 130                   # '공식 기준이 바뀌었다'를 알리는 데 쓴다


def test_by_id_and_listing_for_copy():
    m = match(prof("통계학과"))
    again = rules.by_id(m["ruleset"]["id"])
    assert again["totalCredits"] == 130 and again["id"] == m["ruleset"]["id"]
    assert rules.by_id("nope") is None
    items = rules.listing(2023)
    assert len(items) > 150 and any(i["department"] == "인공지능학부" and i["major"] == "소프트웨어전공" for i in items)


# ── 펼치기 ──────────────────────────────────────────────────

def test_resolve_fills_courses_from_curriculum_and_user_map():
    m = match(PROFILE_2021)
    r = rules.resolve(m["ruleset"], PROFILE_2021, {"교직": "free", "전선": None})
    req = next(a for a in r["areas"] if a["key"] == "major_required")
    assert {c["code"] for c in req["courses"]} == {"CIS3001", "STT3019", "CIS3003", "CIS3016", "SAI0008"}
    assert sum(c["credits"] for c in req["courses"]) == 15                  # 별표1 전필 15학점과 맞는다
    assert r["categoryMap"]["교직"] == "free" and "전선" not in r["categoryMap"]
    assert [s["code"] for s in r["curriculum"]["sources"]] == ["30001265", "30001267"]
    assert r["series"] == "science" and not r["curriculum"]["approx"]


def test_resolve_missing_curriculum_is_reported():
    p = dict(PROFILE_2021, majorCode="39999999")
    r = rules.resolve(match(p)["ruleset"], p)
    assert r["curriculum"]["missing"] == ["39999999"]


def test_resolve_before_2021_uses_nearest_curriculum_and_marks_it():
    p = dict(PROFILE_2021, admissionYear=2019, major="IoT인공지능융합전공", department="IoT인공지능융합전공")
    r = rules.resolve(match(p)["ruleset"], p)
    assert r["curriculum"]["year"] == curriculum.FIRST_YEAR and r["curriculum"]["approx"]   # 교육과정검색은 2021학년도부터


def test_skip_common_and_exempt_departments():
    p = prof("통계학과", college="자연과학대학")
    base = match(p)["ruleset"]
    assert rules.resolve(base, p)["checks"]
    assert rules.resolve(dict(base, skipCommon=True), p)["checks"] == []     # 편입학자 — 영역별 이수 기준 미적용
    med = prof("의예과", college="의과대학")
    assert rules.resolve(match(med)["ruleset"], med)["checks"] == []         # 지침 제10조② 단서


def test_template_has_jnu_defaults():
    t = rules.template({"deptCode": "1", "admissionYear": 2024})
    assert [a["key"] for a in t["areas"]] == ["ge_required", "ge_elective", "major_required", "major_elective", "free"]
    assert t["categoryMap"]["전필"] == "major_required" and t["totalCredits"] is None
    assert t["minGpa"] == {"value": 1.75, "scale": 4.5} and t["geCap"]["max"] == 45


# ── 검사 ────────────────────────────────────────────────────

def test_validate_roundtrip_generated_ruleset():
    doc = match(dict(PROFILE_2021, admissionYear=2023))["ruleset"]
    v = rules.validate(doc)
    assert v["totalCredits"] == 140 and len(v["areas"]) == 6 and v["geCap"]["max"] == 45
    assert next(a for a in v["areas"] if a["key"] == "major_required")["coursesFrom"] == "전필"
    assert next(a for a in v["areas"] if a["key"] == "major_advanced")["derived"] is True
    assert next(c for c in v["certifications"] if c["key"] == "foreign_language")["hintCourses"] == ["생활영어1", "생활영어2"]


@pytest.mark.parametrize("bad, msg", [
    ({"areas": []}, "1~20"),
    ({"areas": [{"key": "A", "label": "x"}]}, "key"),
    ({"areas": [{"key": "a", "minCredits": -1}]}, "0~300"),
    ({"areas": [{"key": "a", "overflowTo": "b"}]}, "넘길 영역"),
    ({"areas": [{"key": "a", "overflowTo": "b"}, {"key": "b", "overflowTo": "a"}]}, "돌아옵니다"),
    ({"areas": [{"key": "a"}], "categoryMap": {"전필": "zz"}}, "없는 영역"),
    ({"areas": [{"key": "a"}], "minGpa": {"value": 5, "scale": 4.5}}, "최저 평점"),
    ({"areas": [{"key": "a"}], "totalCredits": 0}, "졸업 학점"),
    ({"areas": [{"key": "a"}], "geCap": {"max": 0}}, "교양 인정 상한"),
])
def test_validate_rejects(bad, msg):
    with pytest.raises(rules.Invalid, match=msg):
        rules.validate(bad)


def test_validate_zero_gpa_means_no_minimum():
    assert rules.validate({"areas": [{"key": "a"}], "minGpa": {"value": 0, "scale": 4.5}})["minGpa"] is None


def test_validate_explicit_course_list_replaces_courses_from():
    v = rules.validate({"areas": [{"key": "major_required", "coursesFrom": "전필",
                                   "courses": [{"code": "ab1", "name": "과목", "credits": 3}]}]})
    a = v["areas"][0]
    assert a["courses"] == [{"code": "AB1", "name": "과목", "credits": 3}] and "coursesFrom" not in a


# ── 교학규정 [별표 1] 데이터 ─────────────────────────────────

def test_credits_table_is_arithmetically_consistent():
    """별표1 에서 읽은 줄은 덧셈이 맞아야 한다 — 표 읽기가 어긋나면 여기서 걸린다."""
    assert credits.years()[0] <= 2015 and credits.years()[-1] >= 2026 and 2024 in credits.years()
    for y in credits.years():
        rows = credits.rows(y)
        assert len(rows) >= 150, y
        for r in rows:
            g = lambda k: r.get(k) or 0                                       # noqa: E731
            assert g("geRequired") + g("geElective") == r["ge"], (y, r["name"])
            assert g("majorRequired") + g("majorElective") + g("majorOther") == r["majorBase"], (y, r["name"])
            assert r["majorBase"] + g("advanced") == r["major"], (y, r["name"])
            if not r.get("sumMismatch"):
                assert r["ge"] + r["major"] + g("free") == r["total"], (y, r["name"])


def _page(rows):
    """뷰어 쪽 XML 흉내 — [(x, y, 글자들)] 를 글자 하나씩(너비 8.7) 놓는다."""
    out = ["<document><page w=\"794\" h=\"1123\">"]
    for x, y, text in rows:
        for i, ch in enumerate(text):
            out.append(f"<text l='{x + i * 8.7:.1f}' t='{y:.1f}' w='8.7' h='17' >{ch}</text>")
    return "\n".join(out) + "</page></document>"


def test_byltable_reads_rows_by_column_position():
    nums = [(301, "18"), (329, "18"), (358, "36"), (386, "15"), (415, "33"), (443, "48"), (471, "21"), (500, "69"),
            (529, "35"), (557, "12"), (585, "15"), (614, "27"), (640, "140")]
    abeek = [(301, "16"), (329, "18"), (358, "34"), (386, "50"), (415, "27"), (443, "77"), (475, "0"), (500, "77"),
             (529, "29"), (557, "15"), (589, "9"), (614, "24"), (640, "140"), (668, "공학인증")]
    plain = [(301, "16"), (329, "18"), (358, "34"), (386, "50"), (418, "0"), (443, "50"), (471, "21"), (500, "71"),
             (529, "35"), (557, "15"), (589, "9"), (614, "24"), (640, "140")]
    lines = [(221, 113, "학과(부)·융합전공별 졸업소요학점 구성표"), (595, 154, "(2099학년도 입학자용)"),
             (85, 252, "대학"), (125, 252, "학과(부)"), (223, 252, "전공"),
             (200, 441, "인공지능학부"), (122, 451, "인공지능"), (193, 457, "소프트웨어전공"), (134, 463, "학부"),
             (199, 473, "인공지능전공"), (119, 600, "전자공학과"), (207, 608, "전자공학과"), (207, 624, "전자공학과")]
    lines += [(x, 457, s) for x, s in nums] + [(x, 473, s) for x, s in nums]
    lines += [(x, 608, s) for x, s in plain] + [(x, 624, s) for x, s in abeek]
    lines += [(x, 700 + i * 16, s) for i in range(6) for x, s in nums] + [(200, 700 + i * 16, f"채움{'가나다라마바'[i]}학과") for i in range(6)]
    rows, diag = byltable.parse_year([(0, _page(lines))], 2099)
    assert diag["columns"] == 13
    by = {(r["dept"], r["name"], r["variant"]): r for r in rows}
    sw = by[("인공지능학부", "소프트웨어전공", None)]
    assert sw["ok"] and (sw["total"], sw["geRequired"], sw["majorElective"], sw["advanced"], sw["minor"]) == (140, 18, 33, 21, 27)
    assert ("인공지능학부", "인공지능전공", None) in by
    assert by[(None, "전자공학과", "공학인증")]["major"] == 77 and by[(None, "전자공학과", None)]["advanced"] == 21


# ── 교육과정검색 표 (2026-09-28 실측 HTML 일부) ─────────────────

def test_parse_curriculum_rows_and_last_page():
    html = (FIXTURES / "curriculum_30001267_2024_p1.html").read_text(encoding="utf-8")
    rows = curriculum.parse_rows(html)
    assert len(rows) == 10
    assert rows[0] == {"grade": 3, "term": "1", "category": "전선", "name": "인공지능설계프로젝트", "code": "AIC0012",
                       "credits": 3.0}
    assert curriculum.last_page(html) == 3


def test_courses_for_merges_dept_and_major_without_duplicates():
    lst, meta = curriculum.courses_for("30001265", "30001267", 2021, "전필")
    assert len(lst) == 5 and meta["missing"] == []


class _Pages:
    """교육과정검색 흉내 — 코드마다 줄 html 을 돌려준다 (네트워크 없음)."""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def get(self, url):
        code = url.split("aDept=")[1].split("&")[0]
        self.asked.append(code)
        return self.pages[code]


FORM = '<select id="x_ddl_sch_DEPT"><option selected="selected" value="1">학과</option></select>'
GRID = (FORM + '<table id="x_grvwList"><tr><td>1</td><td>1</td><td>1</td><td>전필</td><td>기초과목</td><td>ABC1001</td>'
        "<td>3.0</td><td>3.0</td><td>0.0</td></tr></table>")


def test_crawl_no_grid_means_no_courses_not_format_change():
    """교과목이 없는 코드는 결과 표가 통째로 없다 — 형식 변경으로 보고 실패하면 학부 것까지 못 받는다 (2026-11-27 전 학과 실측)."""
    empty = curriculum.crawl("c", "m1", 2026, http=_Pages({"m1": FORM}), log=lambda s: None)
    assert empty["courses"] == [] and empty["empty"] is True
    full = curriculum.crawl("c", "d1", 2026, http=_Pages({"d1": GRID}), log=lambda s: None)
    assert [c["code"] for c in full["courses"]] == ["ABC1001"]
    with pytest.raises(curriculum.SourceError):
        curriculum.crawl("c", "x", 2026, http=_Pages({"x": "<html>점검 중</html>"}), log=lambda s: None)


def test_pick_falls_back_to_same_name_entry_when_my_code_is_empty():
    """학과 마스터에 옛 조직 코드가 같은 이름으로 남아 있다 — 그 줄을 고른 프로필도 과목 목록을 받는다."""
    old = {"collegeCode": "30000394", "deptCode": "30000889", "majorCode": "30000891", "department": "교육학부",
           "major": "유아특수교육전공"}
    assert curriculum.siblings(old) == [("30000394", ["30000968", "30000969"])]          # 특수교육학부 › 유아특수교육전공
    year = 2026
    plan = curriculum.pick(old, year)
    assert plan["missing"] == ["30000889", "30000891"] and not plan["alt"]              # 내 코드부터 받는다
    try:
        for code in plan["codes"]:
            curriculum.save_local({"code": code, "year": year, "courses": [], "fetchedAt": curriculum.datetime.now().isoformat()})
        plan = curriculum.pick(old, year)
        assert plan["alt"] and plan["missing"] == ["30000968", "30000969"]              # 비어 있으니 같은 이름의 줄을 받는다
        curriculum.save_local({"code": "30000968", "year": year, "fetchedAt": "2026-11-27T10:00:00",
                               "courses": [{"category": "전필", "name": "특수교육학개론", "code": "SPE1001", "credits": 3}]})
        curriculum.save_local({"code": "30000969", "year": year, "courses": [], "fetchedAt": curriculum.datetime.now().isoformat()})
        lst, meta = curriculum.courses_for_profile(old, year, "전필")
        assert [c["code"] for c in lst] == ["SPE1001"] and meta["alt"] and not meta["missing"] and not meta["empty"]
        stale = {"code": "30000969", "year": year, "courses": [], "fetchedAt": "2026-01-01T00:00:00"}
        curriculum.save_local(stale)
        assert curriculum.load("30000969", year) is None                                  # '없음'으로 받은 지 오래면 다시 받게 한다
    finally:
        for code in ("30000889", "30000891", "30000968", "30000969"):
            (curriculum.C.LOCAL_CURRICULUM / code / f"{year}.json").unlink(missing_ok=True)
    assert curriculum.siblings({"deptCode": "30001265", "majorCode": "30001267", "department": "인공지능학부", "major": "인공지능전공"}) == []


# ── 기이수성적 표 (구조: F11_Scholarship_agent/references/site-structure.md §4) ──

HEAD = ("<tr><th>년도</th><th>학기</th><th>교과구분</th><th>교과목번호</th><th>교과목명</th><th>성적</th><th>학점</th>"
        "<th>교과목상태</th><th>재이수학년도/학기/교과목</th><th>교양영역</th></tr>")
SUNG010 = f"""
<table id="ctl00_ContentPlaceHolder1_gvData">
 {HEAD}
 <tr><td>2023</td><td>1</td><td>교필</td><td>CLT0082</td><td>수학1</td><td>B+</td><td>3</td><td></td><td></td><td>기초교양 /기초과학</td></tr>
 <tr><td>2023</td><td>1</td><td>전선</td><td>cis9017</td><td>C프로그래밍및실습</td><td>A0</td><td>3.0</td><td></td><td></td><td></td></tr>
 <tr><td>학기 평점</td><td></td><td></td><td></td><td></td><td>3.75</td><td>6</td><td></td><td></td><td></td></tr>
 <tr><td>2023</td><td>하계 계절</td><td>교선</td><td>CLT1234</td><td>생활영어1</td><td>P</td><td>2</td><td></td><td></td><td>균형교양 /표현과소통</td></tr>
 <tr><td>2024</td><td>2</td><td>전필</td><td>CIS3001</td><td>자료구조</td><td>F</td><td>3</td><td>수강포기</td><td>Y</td><td></td></tr>
</table>"""


def test_parse_sung010_courses_skips_total_rows():
    cs = hakstd.parse_courses(SUNG010)
    assert [c["name"] for c in cs] == ["수학1", "C프로그래밍및실습", "생활영어1", "자료구조"]
    assert cs[1]["code"] == "CIS9017" and cs[1]["credits"] == 3.0
    assert cs[2]["semester"] == "하계 계절" and cs[2]["geArea"] == "균형교양 /표현과소통"
    assert cs[3] | {} == {**cs[3], "status": "수강포기", "retake": "Y", "grade": "F"}


def test_parse_sung010_states_for_every_kind_of_student():
    """모든 학생이 가져올 수 있어야 한다 — 과목이 없는 신입생, 년도 칸이 빈 편입·학점인정 줄, 표가 없는 화면, 머리글이 바뀐 표."""
    assert hakstd.parse_grid(SUNG010)["state"] == "ok"
    freshman = f'<table id="x_gvData">{HEAD}</table>'
    assert hakstd.parse_grid(freshman) == {"state": "empty", "courses": [], "skipped": 0}     # 실패가 아니다
    transfer = (f'<table id="x_gvData">{HEAD}'
                "<tr><td></td><td></td><td>일선</td><td>PUN0001</td><td>편입학점인정</td><td>P</td><td>65</td><td></td><td></td><td></td></tr>"
                "<tr><td>편입</td><td></td><td>교선</td><td></td><td>학점인정(교양)</td><td></td><td>12</td><td></td><td></td><td></td></tr>"
                "<tr><td>2025</td><td>1</td><td>전선</td><td>A1</td><td>성적미입력과목</td><td></td><td>-</td><td></td><td></td><td></td></tr>"
                "<tr><td>총 평점</td><td></td><td></td><td></td><td>누계</td><td>3.9</td><td>77</td><td></td><td></td><td></td></tr></table>")
    g = hakstd.parse_grid(transfer)
    assert [(c["name"], c["year"], c["credits"]) for c in g["courses"]] == [("편입학점인정", None, 65.0), ("학점인정(교양)", None, 12.0)]
    assert g["skipped"] == 1                                                  # 학점을 못 읽은 줄은 수만 남긴다
    assert hakstd.parse_grid("<html>로그인</html>")["state"] == "no_table"
    assert hakstd.parse_grid("<table id='x_gvData'><tr><th>년도</th><th>과목</th></tr></table>")["state"] == "bad_head"
    assert hakstd.parse_courses("<html>로그인</html>") == []
