"""계산기 회귀 테스트 — 요구사항정의서 F2 5절 ①~⑩, 9절 '모의 이수 내역으로 영역별 결과를 고정'.

기준: 교학규정 [별표 1] 2021학년도 입학자용 · 인공지능학부 인공지능전공 · 단일전공
      졸업 140 · 교필 18 · 교선 18 · 전필 15 · 전선 33 · 전공심화 21 (일선 35) + 2019~2022 교양 영역 조건(이공계열)
      과목 목록은 교육과정 스냅숏(학부 30001265 + 인공지능전공 30001267, 2021학년도 — 전필 5과목 · 교필 6과목).
"""
import time

import pytest

from conftest import PROFILE_2021, course
from graduation import calc, rules


def ruleset_for(profile, level_expected=None):
    m = rules.match(profile["deptCode"], profile.get("majorCode"), profile["admissionYear"], profile.get("track", "single"),
                    profile=profile)
    if level_expected:
        assert m["level"] == level_expected
    return rules.resolve(m["ruleset"], profile), m["level"]


@pytest.fixture(scope="module")
def rs():
    return ruleset_for(PROFILE_2021, "exact")[0]


def area(res, key):
    return next(a for a in res["areas"] if a["key"] == key)


def required_courses(rs, key):
    return next(a for a in rs["areas"] if a["key"] == key)["courses"]


GE_AREAS = ["역량교양 /창의", "역량교양 /감성", "역량교양 /공동체", "균형교양 /표현과소통", "균형교양 /진로와창업", "균형교양 /인간과사회"]


def graduate(rs):
    """140학점을 영역별로 다 채운 모의 이수 내역 (교양 36 · 전공 15 + 54 · 일선 35)."""
    out = [course(c["name"], c["credits"], "교필", code=c["code"], year=2021, geArea="기초교양 /기초과학")
           for c in required_courses(rs, "ge_required")]
    out += [course(c["name"], c["credits"], "전필", code=c["code"], year=2022) for c in required_courses(rs, "major_required")]
    out += [course(f"교양선택{i}", 3, "교선", code=f"GE{i:03d}", year=2021, sem="2", geArea=GE_AREAS[i]) for i in range(6)]
    out += [course(f"전공선택{i}", 3, "전선", code=f"MJ{i:03d}", year=2023) for i in range(18)]         # 33 + 전공심화 21
    out += [course(f"일반선택{i}", 3, "일선", code=f"FR{i:03d}", year=2024) for i in range(11)]
    out += [course("일반선택 2학점", 2, "일선", code="FR999", year=2024)]
    return out


DONE = {"thesis": {"state": "done"}, "foreign_language": {"state": "done"}}
GPA = {"value": 3.42, "scale": 4.5}


# ① ~ ⑩ 모의 이수 내역 10건 ──────────────────────────────────

def test_1_empty_freshman(rs):
    res = calc.calculate([], rs, {}, GPA)
    t = res["total"]
    assert (t["required"], t["earned"], t["short"], t["remaining"], t["areaShort"]) == (140, 0, 140, 140, 105)
    assert len(area(res, "major_required")["missingCourses"]) == 5          # 학부 전필 4 + 인공지능캡스톤디자인
    assert len(area(res, "ge_required")["missingCourses"]) == 6
    assert area(res, "major_advanced")["required"] == 21                      # 단일전공은 전공심화 21학점 (지침 제14조)
    assert res["verdict"] == "부족"


def test_2_fail_np_w_and_dropped_excluded(rs):
    cs = [course("자료구조", 3, "전필", "F", code="CIS3001"), course("대학글쓰기", 2, "교선", "NP"),
          course("알고리즘", 3, "전필", "W", code="CIS3016"), course("데이터마이닝", 3, "전선", "A0", status="수강포기"),
          course("딥러닝", 3, "전선", "B+")]
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 3
    reasons = {c["name"]: c["excludedReason"] for c in res["courses"] if c["excluded"]}
    assert set(reasons) == {"자료구조", "대학글쓰기", "알고리즘", "데이터마이닝"}
    assert "F" in reasons["자료구조"] and "포기" in reasons["데이터마이닝"]
    assert any(m["code"] == "CIS3001" for m in area(res, "major_required")["missingCourses"])   # F 는 이수로 안 친다


def test_3_retake_counts_last_attempt_only(rs):
    cs = [course("자료구조", 3, "전필", "C+", code="CIS3001", year=2022, sem="1"),
          course("자료구조", 3, "전필", "A0", code="CIS3001", year=2023, sem="1", id="retake")]
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 3
    assert [c["id"] for c in res["courses"] if not c["excluded"]] == ["retake"]
    assert next(c for c in res["courses"] if c["excluded"])["excludedReason"].startswith("재수강")


def test_3b_failed_retake_voids_the_original_credit(rs):
    """교학규정: 재수강하면 재수강 성적과 상관없이 원래 취득한 학점은 무효 — 예전처럼 '높은 성적'을 남기면 3학점을 잘못 더한다."""
    cs = [course("자료구조", 3, "전필", "C+", code="CIS3001", year=2022, sem="1", id="first"),
          course("자료구조", 3, "전필", "F", code="CIS3001", year=2023, sem="1", id="again")]
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 0
    why = {c["id"]: c["excludedReason"] for c in res["courses"]}
    assert why["first"].startswith("재수강") and "F" in why["again"]
    assert any(m["code"] == "CIS3001" for m in area(res, "major_required")["missingCourses"])


def test_3c_withdrawn_later_term_does_not_void_earlier_credit(rs):
    cs = [course("자료구조", 3, "전필", "B0", code="CIS3001", year=2022, sem="1"),
          course("자료구조", 3, "전필", "W", code="CIS3001", year=2023, sem="1"),
          course("알고리즘", 3, "전필", "A0", code="CIS3016", year=2022, sem="2"),
          course("알고리즘", 3, "전필", "A0", code="CIS3016", year=2023, sem="2", status="수강취소")]
    assert calc.calculate(cs, rs)["total"]["earned"] == 6                     # W·취소는 수강한 것이 아니다


def test_3d_keep_by_user_counts_repeatable_course_twice(rs):
    cs = [course("현장실습", 3, "일선", "P", code="UNV0001", year=2023, sem="여름", id="a"),
          course("현장실습", 3, "일선", "P", code="UNV0001", year=2024, sem="여름", id="b")]
    assert calc.calculate(cs, rs)["total"]["earned"] == 3                     # 기본은 한 번만 (보수적으로)
    cs[0]["keepByUser"] = True                                                # '넣기' — 같은 번호로 반복 이수가 인정되는 과목
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 6 and not any(c["excluded"] for c in res["courses"])


def test_3e_retake_under_a_new_course_code_uses_the_retake_column(rs):
    """학수번호가 바뀐 뒤 다시 들은 과목 — 번호로는 다른 과목이지만 학사시스템 '재이수' 칸이 원래 과목을 가리킨다."""
    cs = [course("자료구조론", 3, "전필", "C0", code="OLD1001", year=2022, sem="1", id="old"),
          course("자료구조", 3, "전필", "A0", code="CIS3001", year=2024, sem="1", id="new", retake="2022/1/자료구조론"),
          course("알고리즘", 3, "전필", "B0", code="CIS3016", year=2023, sem="2", id="other", retake="Y")]   # 표시만 있는 칸은 건드리지 않는다
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 6
    why = {c["id"]: c["excludedReason"] for c in res["courses"]}
    assert why["old"].startswith("재수강") and why["new"] is None and why["other"] is None


def test_4_same_term_manual_duplicate_counts_once(rs):
    cs = [course("인공지능", 3, "전필", "A+", code="CIS3003"),
          course("인공지능", 3, None, "A+", code="CIS3003", source="manual", id="m1", areaOverride="major_required")]
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 3
    dup = next(c for c in res["courses"] if c["excluded"])
    assert dup["id"] == "m1" and "두 번" in dup["excludedReason"]           # 학사시스템 것이 남는다


def test_5_unknown_category_goes_unmapped_and_lowers_verdict(rs):
    cs = graduate(rs) + [course("교직실무", 2, "교직", "A0", code="EDU0001")]
    res = calc.calculate(cs, rs, DONE, GPA)
    assert [c["name"] for c in res["unmapped"]] == ["교직실무"]
    assert res["total"]["earned"] == 142                                     # 미분류도 총 학점에는 들어간다 (⑦)
    assert res["verdict"] == "확인 필요"
    assert any("분류하지 못한" in d for d in res["reasons"]["doubts"])


def test_6_overflow_flows_on_to_the_next_area(rs):
    """기준을 넘긴 학점은 이어서 넘어간다 — 교필 → 교선 → 일선 (지침 제10조①6 '초과한 경우 일반선택 학점으로 인정')."""
    cs = [course(f"교필{i}", 3, "교필", code=f"G{i}") for i in range(8)]          # 교필 24 → 초과 6 을 교선으로
    cs += [course(f"교선{i}", 3, "교선", code=f"S{i}") for i in range(6)]         # 교선 18 + 6 → 초과 6 을 일선으로
    res = calc.calculate(cs, rs)
    ger, gee, free = area(res, "ge_required"), area(res, "ge_elective"), area(res, "free")
    assert (ger["own"], ger["outflow"], ger["earned"]) == (24, 6, 18)
    assert (gee["own"], gee["inflow"], gee["outflow"], gee["earned"]) == (18, 6, 6, 18)
    assert free["inflow"] == 6 and free["earned"] == 6
    assert res["total"]["earned"] == 42                                       # 넘겨도 총 학점은 그대로


def test_6b_major_overflow_fills_advanced_then_free(rs):
    cs = [course(f"전선{i}", 3, "전선", code=f"M{i}") for i in range(20)]         # 60 = 전선 33 + 심화 21 + 일선 6
    res = calc.calculate(cs, rs)
    assert area(res, "major_elective")["earned"] == 33
    adv = area(res, "major_advanced")
    assert (adv["own"], adv["inflow"], adv["earned"], adv["short"], adv["derived"]) == (0, 27, 21, 0, True)
    assert area(res, "free")["earned"] == 6


def test_7_total_short_even_when_areas_full(rs):
    cs = graduate(rs)[:-10]                                                  # 일반선택 29학점 빼기
    res = calc.calculate(cs, rs, DONE, GPA)
    assert all(a["ok"] for a in res["areas"])
    assert res["total"]["short"] == 29 and res["total"]["remaining"] == 29   # 111/140
    assert res["verdict"] == "부족"
    assert res["headline"] == "영역은 채움 · 총 학점만 남음"


def test_8_user_area_override_beats_category_map(rs):
    cs = [course("창의적사고", 3, "교선", code="X1", areaOverride="free")]
    res = calc.calculate(cs, rs)
    c = res["courses"][0]
    assert (c["area"], c["areaSetBy"]) == ("free", "user")
    assert area(res, "ge_elective")["own"] == 0


def test_9_zero_credit_course_listed_not_summed(rs):
    cs = [course("신입생세미나", 0, "교선", "P", code="Z0"), course("수학1", 3, "교필", "B0", code="CLT0082")]
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 3
    assert [c["name"] for c in area(res, "ge_elective")["courses"]] == ["신입생세미나"]


def test_10_full_graduate_verdicts(rs):
    cs = graduate(rs)
    res = calc.calculate(cs, rs, DONE, GPA)
    assert res["total"]["earned"] == 140 and res["reasons"]["shorts"] == [] and res["reasons"]["unknowns"] == []
    assert res["verdict"] == "충족"
    res = calc.calculate(cs, rs, {"thesis": {"state": "done"}}, GPA)          # 외국어 영역 모름
    assert res["verdict"] == "확인 필요" and "외국어 영역 확인" in res["reasons"]["unknowns"]
    res = calc.calculate(cs, rs, {**DONE, "thesis": {"state": "todo"}}, GPA)
    assert res["verdict"] == "부족"                                           # 학점을 다 채워도 인증 미충족이면 '졸업 가능' 아님 (F2-R43)


# 그 밖의 규칙 ────────────────────────────────────────────────

def test_major_required_checked_by_course_even_under_other_category(rs):
    cs = [course("알고리즘", 3, "전선", code="CIS3016")]                        # 전필 과목을 전선으로 들었다
    res = calc.calculate(cs, rs)
    assert all(m["code"] != "CIS3016" for m in area(res, "major_required")["missingCourses"])
    assert area(res, "major_elective")["own"] == 3


def test_credits_met_but_listed_course_unmatched_is_unknown_not_short(rs):
    """학점은 채웠는데 목록의 과목이 안 보이면 대체 과목일 수 있다(교학규정 제18조③) — '부족'이라 단정하지 않는다."""
    cs = graduate(rs)
    cs = [c for c in cs if c["code"] != "CIS3016"] + [course("알고리즘설계", 3, "전필", code="CIS9999", year=2023)]
    res = calc.calculate(cs, rs, DONE, GPA)
    req = area(res, "major_required")
    assert req["short"] == 0 and [m["code"] for m in req["missingCourses"]] == ["CIS3016"] and not req["ok"]
    assert res["verdict"] == "확인 필요" and not res["reasons"]["shorts"]
    assert any("대체 과목" in u for u in res["reasons"]["unknowns"])


def test_gpa_minimum_1_75_from_regulation(rs):
    assert rs["minGpa"] == {"value": 1.75, "scale": 4.5}                     # 교학규정 제57조②3
    assert calc.calculate(graduate(rs), rs, DONE, {"value": 1.7, "scale": 4.5})["gpa"]["ok"] is False
    res = calc.calculate(graduate(rs), rs, DONE, {"value": 3.0, "scale": 4.3})
    assert res["gpa"]["ok"] is None and "척도" in res["gpa"]["note"] and res["verdict"] == "확인 필요"
    res = calc.calculate(graduate(rs), rs, DONE, None)
    assert res["gpa"]["ok"] is None and res["verdict"] == "확인 필요"         # 평점을 모르면 충족이라 하지 않는다
    assert calc.calculate(graduate(rs), dict(rs, minGpa=None), DONE, None)["verdict"] == "충족"   # 기준이 없으면 걸지 않는다


def test_ge_cap_excess_not_counted_toward_graduation(rs):
    """교양 인정 상한(2015~2022 입학 42학점)을 넘은 교양 학점은 졸업학점에 넣지 않는다 (지침 제10조①)."""
    assert rs["geCap"]["max"] == 42
    cs = [course(f"교선{i}", 3, "교선", code=f"S{i}") for i in range(16)]         # 교양 48
    res = calc.calculate(cs, rs)
    t = res["total"]
    assert (t["geEarned"], t["geCap"], t["geOver"], t["earned"]) == (48, 42, 6, 42)
    assert area(res, "free")["inflow"] == 24                                  # 48 − 교선 18 − 상한 초과 6
    assert any("인정 상한" in n for n in res["reasons"]["notes"])


def test_pending_grade_not_counted_until_kept(rs):
    cs = [course("운영체제", 3, "전선", "", code="CIS2001", id="p")]            # 학사시스템 줄인데 성적이 비어 있다
    res = calc.calculate(cs, rs)
    assert res["total"]["earned"] == 0 and "성적이 아직 없음" in res["courses"][0]["excludedReason"]
    cs[0]["keepByUser"] = True
    assert calc.calculate(cs, rs)["total"]["earned"] == 3
    manual = [course("편입 인정 학점", 30, None, None, source="manual", areaOverride="free")]
    assert calc.calculate(manual, rs)["total"]["earned"] == 30               # 직접 입력은 성적이 없어도 센다


# 가정 계산 ───────────────────────────────────────────────────

def test_whatif_same_credits_in_two_areas_both_count(rs):
    """2026-11-27 버그: '교양선택 +6'과 '전공선택 +6'이 같은 가짜 과목(이름·학점 같음)으로 묶여 한쪽이 빠졌다."""
    now = calc.calculate([], rs)
    after = calc.calculate([], rs, assumptions={"areas": {"ge_elective": 6, "major_elective": 6}})
    assert after["total"]["earned"] == now["total"]["earned"] + 12
    assert area(after, "ge_elective")["own"] == 6 and area(after, "major_elective")["own"] == 6
    three = calc.calculate([], rs, assumptions={"areas": {"ge_elective": 3, "major_elective": 3, "free": 3}})
    assert three["total"]["earned"] == 9


def test_whatif_adds_assumed_credits_and_courses(rs):
    cs = graduate(rs)
    cs = [c for c in cs if c["code"] not in ("CIS3016", "SAI0008")]           # 알고리즘·캡스톤 안 들음 → 전필 2과목
    now = calc.calculate(cs, rs, DONE, GPA)
    assert len(area(now, "major_required")["missingCourses"]) == 2
    after = calc.calculate(cs, rs, DONE, GPA, {"courses": ["CIS3016", "SAI0008"]})
    assert area(after, "major_required")["missingCourses"] == []
    assert after["total"]["earned"] == now["total"]["earned"] + 6
    assert all(c["source"] != "whatif" for c in after["courses"])            # 가정 과목은 이수 과목 목록에 섞이지 않는다
    cmp = calc.compare(now, after)
    assert cmp["current"]["total"]["remaining"] > cmp["assumed"]["total"]["remaining"]


def test_whatif_course_already_taken_is_not_added_again(rs):
    cs = [course("알고리즘", 3, "전필", "A0", code="CIS3016")]
    after = calc.calculate(cs, rs, assumptions={"courses": ["CIS3016"]})
    assert after["total"]["earned"] == 3
    assert [c["id"] for c in after["courses"] if not c["excluded"]] == [cs[0]["id"]]   # 실제 과목이 밀려나지 않는다


def test_whatif_ignores_unknown_area_keys(rs):
    res = calc.calculate([], rs, assumptions={"areas": {"nope": 9, "major_elective": 6}})
    assert res["total"]["earned"] == 6


def test_no_ruleset_still_sums():
    res = calc.calculate([course("자료구조", 3, "전필", code="CIS3001")], None)
    assert res["total"]["earned"] == 3 and res["total"]["required"] is None
    assert res["verdict"] == "확인 필요"


def test_200_courses_under_100ms(rs):
    cs = [course(f"과목{i}", 3, "전선", code=f"C{i:04d}", year=2020 + i % 6) for i in range(200)]
    t = time.perf_counter()
    calc.calculate(cs, rs, DONE, GPA)
    assert time.perf_counter() - t < 0.1


# 교양 영역 조건 (대학 공통) ────────────────────────────────────

@pytest.fixture(scope="module")
def rs2024():
    return ruleset_for(dict(PROFILE_2021, admissionYear=2024), "exact")[0]


def test_ge_checks_count_by_ge_area(rs2024):
    keys = [c["key"] for c in rs2024["checks"]]
    assert "ge_basic_sw" in keys and "ge_humanities" in keys
    assert "ge_series_human" in keys and "ge_series_nature" not in keys      # AI융합대학 = 이공계열 → 인간과사회·기초과학
    cs = [course("글쓰기", 3, "교선", geArea="균형교양 /표현과소통"), course("코딩기초", 3, "교선", geArea="기초교양 /기초SW"),
          course("창의설계", 3, "교선", geArea="역량교양 /창의")]
    res = calc.calculate(cs, rs2024)
    st = {c["key"]: c for c in res["checks"]}
    assert st["ge_expression"]["state"] == "ok" and st["ge_basic_sw"]["state"] == "ok"
    assert st["ge_emotion"]["state"] == "short" and st["ge_emotion"]["short"] == 3
    assert st["ge_humanities"]["earned"] == 6 and st["ge_humanities"]["state"] == "short"
    assert st["ge_series_basic_science"]["state"] == "short"


def test_ge_checks_unknown_without_ge_area(rs2024):
    res = calc.calculate([course("글쓰기", 3, "교선")], rs2024)
    assert {c["state"] for c in res["checks"]} == {"unknown"}               # 교양영역 칸을 못 읽으면 모자란지 모른다


def test_humanities_counts_recognised_areas_exactly(rs2024):
    cs = [course(f"인문{i}", 3, "교선", geArea="역량교양 /감성") for i in range(3)]
    st = {c["key"]: c for c in calc.calculate(cs, rs2024)["checks"]}
    assert st["ge_humanities"]["earned"] == 9 and st["ge_humanities"]["state"] == "ok"   # 인정 영역 과목 = 인문학 관련 교양


def test_2021_gets_2019_common_checks_without_basic_sw(rs):
    keys = [c["key"] for c in rs["checks"]]
    assert "ge_creative" in keys and "ge_basic_sw" not in keys               # 기초SW 는 2023학년도 입학자부터


def test_series_unknown_college_keeps_both_duties_as_unknown():
    p = {"collegeCode": "30000394", "college": "사범대학", "deptCode": "x", "department": "국어교육과", "admissionYear": 2023,
         "track": "single"}
    r, level = ruleset_for(p, "exact")
    by = {c["key"]: c for c in r["checks"]}
    assert by["ge_series_nature"]["seriesUnknown"] and by["ge_series_human"]["seriesUnknown"]
    res = calc.calculate([course("글쓰기", 3, "교선", geArea="균형교양 /표현과소통")], r)
    st = {c["key"]: c["state"] for c in res["checks"]}
    assert st["ge_series_nature"] == "unknown" and st["ge_creative"] == "short"   # 계열을 모르면 부족이라 하지 않는다


def test_foreign_language_hint_from_courses(rs):
    res = calc.calculate([course("생활영어1", 2, "교선")], rs)
    fl = next(c for c in res["certifications"] if c["key"] == "foreign_language")
    assert fl["hintFound"] == ["생활영어1"] and fl["state"] == "unknown"    # 힌트만 준다 — 체크는 사용자가
