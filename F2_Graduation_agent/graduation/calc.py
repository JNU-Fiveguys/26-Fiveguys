"""졸업요건 계산기 — 순수 함수 하나 (요구사항정의서 F2 5절). 표준 라이브러리만, LLM 없음 (F2-R29).

    calculate(courses, ruleset, certs, gpa, assumptions=None) → GraduationStatus

입력
  courses     [{id, year, semester, code, name, credits, grade, rawCategory, geArea, status, retake, source,
                areaOverride(사용자가 고른 영역|None), excludedByUser(bool), keepByUser(bool)}]
  ruleset     rules.resolve() 로 펼친 룰셋 (없으면 None — 학점 합계만 낸다)
  certs       {key: {state: done|todo|unknown, memo}}  사용자 체크 (F2-R41)
  gpa         {value, scale} — 학사시스템 평점 그대로 (⑧ 임의 환산 금지)
  assumptions {areas: {영역키: 학점}, courses: [학수번호 …]}  가정 계산 (F2-R50·R51) — 가짜 과목으로 더해 같은 계산을 한 번 더

단계 (5절 표)
  ① 수강 기록   사용자가 뺀 과목 · 포기·취소·철회·W(수강하지 않은 것) · 성적이 아직 없는 과목을 먼저 뺀다
  ② 재수강      같은 과목(학수번호, 없으면 과목명+학점)을 여러 번 들었으면 **마지막 수강분만** 인정한다 —
                「교학규정」: 재수강하면 재수강 성적과 상관없이 원래 취득한 학점은 무효. 마지막이 F 면 0학점이다.
                둘 다 인정되는 과목(같은 번호로 반복 이수)이면 사용자가 '넣기'(keepByUser)로 살린다.
  ③ 취득 여부   F·NP·U 는 취득하지 못한 것
  ④ 영역 배정   사용자 지정 > 교과구분 매핑. 못 하면 미분류 (F2-R23)
  ⑤ 합산·이월   영역별 합. 기준을 넘긴 학점은 overflowTo 로 **이어서** 넘긴다 (교필→교선→일선, 전필→전선→전공심화→일선) —
                지침 제10조①6·제14조⑥ '기준학점을 초과한 경우 일반선택 학점으로 인정'
  ⑥ 부족        max(0, 기준 − 취득). 과목 목록이 있는 영역은 남은 과목도 (F2-R25)
  ⑦ 총계        유효 과목 학점 합 − 교양 인정 상한을 넘은 교양 학점. '더 들어야 하는 학점' = max(총 부족, 영역 부족 합)
  ⑧ 평점        비교만. 척도가 다르면 비교하지 않는다
  ⑨ 인증        사용자 체크 그대로. required 인데 '모름'이면 확인 필요
  ⑩ 판정        기준 자체가 불확실(인접 연도·전공 미정·미분류·과목 목록 없음) → 확인 필요 / 부족이 있으면 부족 /
                모르는 것(인증·평점·세부 요건·대체 과목)이 남으면 확인 필요 / 전부 채우면 충족
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from . import config as C

SEM_ORDER = {"1": 1, "여름": 2, "2": 3, "겨울": 4}
UNCERTAIN_LEVELS = ("nearest", "track", "approx")


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[\s·ㆍ\-_()\[\]]", "", (s or "")).upper()


def _grade(g: Optional[str]) -> str:
    return (g or "").strip().upper().replace(" ", "")


def course_key(c: dict) -> str:
    """재수강·중복을 가리는 열쇠 — 학수번호, 없으면 과목명+학점 (5절 ②)."""
    code = _norm(c.get("code"))
    return f"code:{code}" if code else f"name:{_norm(c.get('name'))}:{float(c.get('credits') or 0):g}"


def _when(c: dict) -> tuple:
    return (int(c.get("year") or 0), SEM_ORDER.get(str(c.get("semester") or ""), 0))


def not_taken(c: dict) -> Optional[str]:
    """① 수강 기록으로 치지 않는 이유(재수강 판단에도 끼지 않는다). 없으면 None."""
    if c.get("excludedByUser"):
        return "직접 제외함"
    st = c.get("status") or ""
    for w in C.DROP_WORDS:
        if w in st:
            return f"교과목상태 '{st}'"
    g = _grade(c.get("grade"))
    if g in C.WITHDRAW_GRADES:
        return f"수강하지 않은 것으로 처리된 성적({g})"
    if c.get("source") == "hakstd" and (not g or g in C.PENDING_GRADES) and not c.get("keepByUser"):
        return "성적이 아직 없음 — 취득한 과목이면 '넣기'"
    return None


def exclusion(c: dict) -> Optional[str]:
    """①·③ 계산에서 빠지는 이유(재수강 제외). 없으면 None."""
    why = not_taken(c)
    if why:
        return why
    g = _grade(c.get("grade"))
    if g in C.FAIL_GRADES:
        return f"취득하지 못한 성적({g})"
    return None


def _map_area(c: dict, cmap: dict, keys: set) -> tuple[Optional[str], str]:
    """④ 영역과 그 출처(user|map|none)."""
    ov = c.get("areaOverride")
    if ov and ov in keys:
        return ov, "user"
    raw = (c.get("rawCategory") or "").strip()
    if raw:
        a = cmap.get(raw) or cmap.get(raw.replace(" ", ""))
        if a in keys:
            return a, "map"
    return None, "none"


def _synthetic(assumptions: Optional[dict], ruleset: Optional[dict]) -> list[dict]:
    """가정 계산 — 영역별 가정 학점 · 남은 과목 체크를 가짜 과목으로 만든다 (저장하지 않는다).
    가짜 과목은 ② 재수강·중복 정리에 넣지 않는다 — '교양선택 +6'과 '전공선택 +6'이 같은 과목으로 묶여 한쪽이 빠지던 버그(2026-11-27)."""
    if not assumptions or not ruleset:
        return []
    out: list[dict] = []
    area_keys = {a["key"] for a in ruleset.get("areas", [])}
    for key, cr in (assumptions.get("areas") or {}).items():
        try:
            cr = float(cr)
        except (TypeError, ValueError):
            continue
        if key in area_keys and cr > 0:
            out.append({"id": f"wi:area:{key}", "name": f"가정 +{cr:g}학점", "credits": cr, "grade": "P", "code": None,
                        "year": 9999, "semester": "1", "areaOverride": key, "source": "whatif", "whatif": "area"})
    wanted = {_norm(x) for x in (assumptions.get("courses") or [])}
    seen: set[str] = set()
    for a in ruleset.get("areas", []):
        for rc in a.get("courses") or []:
            k = _norm(rc.get("code")) or _norm(rc.get("name"))
            if k in seen or not (_norm(rc.get("code")) in wanted or _norm(rc.get("name")) in wanted):
                continue
            seen.add(k)                                   # 같은 과목이 두 영역 목록에 있어도 한 번만
            out.append({"id": f"wi:course:{rc.get('code') or rc.get('name')}", "name": rc.get("name"),
                        "code": rc.get("code"), "credits": rc.get("credits") or 0, "grade": "P", "year": 9999,
                        "semester": "1", "areaOverride": a["key"], "source": "whatif", "whatif": "course"})
    return out


def _flow_order(areas_def: list[dict], keys: set) -> list[str]:
    """초과분을 넘기는 순서 — 넘겨주는 영역이 넘겨받는 영역보다 먼저 (돌아오는 고리는 validate 가 막지만, 있어도 멈추지 않게)."""
    nxt = {a["key"]: a.get("overflowTo") for a in areas_def if a.get("overflowTo") in keys}
    indeg = {k: 0 for k in keys}
    for t in nxt.values():
        indeg[t] += 1
    order, ready = [], [a["key"] for a in areas_def if indeg[a["key"]] == 0]
    while ready:
        k = ready.pop(0)
        order.append(k)
        t = nxt.get(k)
        if t is not None:
            indeg[t] -= 1
            if indeg[t] == 0:
                ready.append(t)
    return order + [a["key"] for a in areas_def if a["key"] not in order]


def calculate(courses: list[dict], ruleset: Optional[dict], certs: Optional[dict] = None,
              gpa: Optional[dict] = None, assumptions: Optional[dict] = None, level: str = "exact") -> dict:
    certs = certs or {}
    rs = ruleset or {}
    areas_def = rs.get("areas") or []
    keys = {a["key"] for a in areas_def}
    cmap = rs.get("categoryMap") or {}
    real = [dict(c) for c in courses]
    fake = _synthetic(assumptions, ruleset)
    rows = real + fake

    for c in rows:
        c["credits"] = float(c.get("credits") or 0)
        c["excludedReason"] = None
        c["excluded"] = False
    # ① 수강 기록이 아닌 것
    for c in real:
        why = not_taken(c)
        if why:
            c["excluded"], c["excludedReason"] = True, why
    # ② 재수강 — 마지막 수강분만 인정 (원취득 학점 무효). 사용자가 '넣기'로 살린 과목은 겨루지 않는다
    groups: dict[str, list[dict]] = {}
    for c in real:
        if not c["excluded"] and not c.get("keepByUser"):
            groups.setdefault(course_key(c), []).append(c)
    for grp in groups.values():
        if len(grp) < 2:
            continue
        last = max(grp, key=lambda c: (_when(c), c.get("source") != "manual", C.GRADE_RANK.get(_grade(c.get("grade")), 1)))
        for c in grp:
            if c is last:
                continue
            c["excluded"] = True
            if _when(c) == _when(last) or not c.get("year") or not last.get("year"):
                c["excludedReason"] = "같은 과목이 두 번 들어 있음"
            else:
                c["excludedReason"] = f"재수강 — {last.get('year')}-{last.get('semester')} 수강분만 인정(원래 학점은 무효)"
    # 학수번호가 바뀐 과목의 재수강 — 학사시스템 '재이수' 칸(머리글 '재이수학년도/학기/교과목')에 원래 과목이 적혀 있으면 그 과목을 무효로
    for c in real:
        if c["excluded"] or c.get("keepByUser") or len(str(c.get("retake") or "")) < 2:
            continue
        named = {_norm(x) for x in re.split(r"[/|,·]", str(c["retake"])) if x.strip()}
        for o in real:
            if o is c or o["excluded"] or o.get("keepByUser") or _when(o) >= _when(c):
                continue
            if (o.get("code") and _norm(o["code"]) in named) or (_norm(o.get("name")) and _norm(o.get("name")) in named):
                o["excluded"] = True
                o["excludedReason"] = f"재수강 — {c.get('year')}-{c.get('semester')} 수강분만 인정(원래 학점은 무효)"
    # ③ 취득하지 못한 성적
    for c in real:
        if not c["excluded"]:
            g = _grade(c.get("grade"))
            if g in C.FAIL_GRADES:
                c["excluded"], c["excludedReason"] = True, f"취득하지 못한 성적({g})"
    valid_real = [c for c in real if not c["excluded"]]
    taken = {_norm(c.get("code")) for c in valid_real if c.get("code")} | {_norm(c.get("name")) for c in valid_real}
    for c in fake:                                         # 이미 이수한 과목을 '들으면'으로 또 더하지 않는다
        if c.get("whatif") == "course" and ((c.get("code") and _norm(c["code"]) in taken) or _norm(c.get("name")) in taken):
            c["excluded"], c["excludedReason"] = True, "이미 이수한 과목"
    valid = [c for c in rows if not c["excluded"]]
    taken |= {_norm(c.get("code")) for c in valid if c.get("code")} | {_norm(c.get("name")) for c in valid}

    # ④ 영역 배정
    for c in rows:
        c["area"], c["areaSetBy"] = _map_area(c, cmap, keys) if ruleset else (None, "none")
    unmapped = [c for c in valid if c["area"] is None and c.get("source") != "whatif"]

    # ⑤ 합산 · 초과 이월(이어서)
    own = {k: 0.0 for k in keys}
    for c in valid:
        if c["area"]:
            own[c["area"]] += c["credits"]
    need = {a["key"]: float(a.get("minCredits") or 0) for a in areas_def}
    group = {a["key"]: (a.get("group") or "") for a in areas_def}
    target = {a["key"]: a.get("overflowTo") for a in areas_def if a.get("overflowTo") in keys}
    outflow = {k: 0.0 for k in keys}
    inflow = {k: 0.0 for k in keys}
    # 교양 인정 상한 — 넘은 교양 학점은 졸업소요학점으로 인정하지 않는다 (지침 제10조①). 교양 밖으로 넘어가는 초과분에서 뺀다
    cap = (rs.get("geCap") or {}).get("max")
    ge_own = sum(own[k] for k in keys if group[k] == "ge")
    ge_over = max(0.0, ge_own - float(cap)) if cap is not None else 0.0
    cut_left = ge_over
    for k in _flow_order(areas_def, keys):
        t = target.get(k)
        if t is None:
            continue
        extra = max(0.0, own[k] + inflow[k] - need[k])
        if extra <= 0:
            continue
        outflow[k] = extra
        if group[k] == "ge" and group[t] != "ge" and cut_left > 0:      # 상한을 넘은 만큼은 어디에도 넘어가지 않는다
            cut = min(extra, cut_left)
            cut_left -= cut
            extra -= cut
        inflow[t] += extra

    # ⑥ 부족
    areas = []
    for a in areas_def:
        k = a["key"]
        earned = own[k] - outflow[k] + inflow[k]
        req_courses = a.get("courses") or []
        missing = [rc for rc in req_courses
                   if not ((rc.get("code") and _norm(rc["code"]) in taken) or _norm(rc.get("name")) in taken)]
        short = max(0.0, need[k] - earned)
        listed = sum(float(rc.get("credits") or 0) for rc in req_courses)
        areas.append({
            "key": k, "label": a.get("label") or k, "group": group[k], "derived": bool(a.get("derived")),
            "required": need[k], "own": own[k], "earned": earned,
            "outflow": outflow[k], "inflow": inflow[k], "overflowTo": a.get("overflowTo"), "short": short,
            "courses": [_brief(c) for c in valid if c["area"] == k],
            "requiredCourses": [dict(rc, done=rc not in missing) for rc in req_courses],
            "missingCourses": missing,
            "coursesSource": a.get("coursesSource"),
            "coursesApprox": bool(a.get("coursesApprox")),      # 내 입학년도 교육과정이 아니라 가장 가까운 해의 목록
            "listExceeds": bool(req_courses) and listed > need[k] > 0,   # 목록 학점이 기준보다 많다 — 그중 골라 듣는 학과
            # 교육과정을 아직 받지 않아 과목 목록을 모름 (받았는데 그 구분의 과목이 없는 학과는 학점으로만 본다)
            "listUnknown": bool(a.get("coursesFrom")) and not req_courses and not a.get("listEmpty"),
            "ok": short == 0 and (not missing or listed > need[k] > 0),
            "evidence": a.get("evidence") or "",
        })

    # ⑦ 총계
    total_earned = sum(c["credits"] for c in valid) - ge_over
    total_req = rs.get("totalCredits")
    total_short = max(0.0, float(total_req) - total_earned) if total_req is not None else None
    area_short = sum(a["short"] for a in areas)
    remaining = max(total_short or 0.0, area_short) if total_req is not None else (area_short or None)

    # 세부 요건 (대학 공통 교양 영역 조건 등)
    checks = []
    ge_like = [c for c in valid if group.get(c.get("area") or "") == "ge" and c.get("source") != "whatif"]
    for ch in rs.get("checks") or []:
        field = ch.get("field") or "geArea"
        words = [w for w in ch.get("match") or [] if w]
        hit = [c for c in valid if any(w in (c.get(field) or "") for w in words)]
        earned = sum(c["credits"] for c in hit)
        req = float(ch.get("minCredits") or 0)
        known = any((c.get(field) or "").strip() for c in ge_like) if field == "geArea" else True
        short = max(0.0, req - earned)
        if short > 0 and known and not ch.get("seriesUnknown"):
            state = "short"
        elif short > 0:
            state = "unknown"                      # 교양영역을 못 읽었거나 내 계열의 의무인지 모른다 — 모자란 건지 모른다
        elif ch.get("approximate"):
            state = "unknown"                      # 넉넉히 센 조건이라 채웠다고 단정하지 않는다
        else:
            state = "ok"
        checks.append({"key": ch["key"], "label": ch.get("label") or ch["key"], "required": req, "earned": earned,
                       "short": short, "state": state, "approximate": bool(ch.get("approximate")),
                       "seriesUnknown": bool(ch.get("seriesUnknown")), "known": known,
                       "courses": [_brief(c) for c in hit], "evidence": ch.get("evidence") or "",
                       "common": ch.get("common")})

    # ⑧ 평점
    g_req = rs.get("minGpa")
    g_ok: Optional[bool] = None
    g_note = ""
    if g_req and gpa:
        if float(g_req.get("scale") or 0) != float(gpa.get("scale") or 0):
            g_note = "만점 척도가 달라 비교하지 않았습니다"
        else:
            g_ok = float(gpa["value"]) >= float(g_req["value"])
    elif g_req and not gpa:
        g_note = "평점이 없습니다 — 프로필에서 학사정보시스템 가져오기"
    elif not g_req:
        g_note = "이 기준에는 최저 평점이 없습니다"
    gpa_out = {"required": g_req, "current": gpa, "ok": g_ok, "note": g_note}

    # ⑨ 인증
    valid_names = {_norm(c.get("name")) for c in valid if c.get("source") != "whatif"}
    certs_out = []
    for cd in rs.get("certifications") or []:
        u = certs.get(cd["key"]) or {}
        state = u.get("state") if u.get("state") in ("done", "todo", "unknown") else "unknown"
        hints = [h for h in cd.get("hintCourses") or [] if _norm(h) in valid_names]
        certs_out.append({"key": cd["key"], "label": cd.get("label") or cd["key"], "detail": cd.get("detail") or "",
                          "required": bool(cd.get("required", True)), "state": state, "memo": u.get("memo") or "",
                          "updatedAt": u.get("updatedAt"), "evidence": cd.get("evidence") or "", "hintFound": hints})

    # ⑩ 판정 — 이유를 같이 남긴다 (F2-R28 투명성)
    doubts, shorts, unknowns, notes = [], [], [], []
    if not ruleset:
        doubts.append("졸업요건 기준이 없습니다")
    if level in UNCERTAIN_LEVELS:
        doubts.append("정확한 입학년도·전공 기준이 아닙니다")
    if unmapped:
        doubts.append(f"분류하지 못한 과목 {len(unmapped)}건")
    if any(a["listUnknown"] for a in areas):
        doubts.append("과목 목록(교육과정)을 아직 받지 않았습니다")
    if total_short:
        shorts.append(f"총 {total_short:g}학점")
    for a in areas:
        if a["short"] > 0:
            shorts.append(f"{a['label']} {a['short']:g}학점")
            if a["missingCourses"] and not a["coursesApprox"] and not a["listExceeds"]:
                shorts.append(f"{a['label']} {len(a['missingCourses'])}과목")
        elif a["missingCourses"] and not a["listExceeds"]:
            # 학점은 채웠는데 목록의 과목이 안 보인다 — 대체 과목·교과구분 변경·골라 듣는 목록일 수 있다 (교학규정 제18조③)
            unknowns.append(f"{a['label']} 목록의 {len(a['missingCourses'])}과목 확인(학점은 채움 — 대체 과목인지)")
    for ch in checks:
        if ch["state"] == "short":
            shorts.append(f"{ch['label']} {ch['short']:g}학점")
        elif ch["state"] == "unknown":
            unknowns.append(f"{ch['label']} 확인")
    if g_ok is False:
        shorts.append("평점 미달")
    elif g_req and g_ok is None:
        unknowns.append("평점 확인")
    for ce in certs_out:
        if not ce["required"]:
            continue
        if ce["state"] == "todo":
            shorts.append(f"{ce['label']} 미충족")
        elif ce["state"] == "unknown":
            unknowns.append(f"{ce['label']} 확인")
    if ge_over > 0:
        notes.append(f"교양 {ge_own:g}학점 중 인정 상한 {float(cap):g}학점을 넘은 {ge_over:g}학점은 졸업학점에 넣지 않았습니다")
    if doubts:
        verdict = "확인 필요"
    elif shorts:
        verdict = "부족"
    elif unknowns:
        verdict = "확인 필요"
    else:
        verdict = "충족"

    return {
        "verdict": verdict,
        "reasons": {"doubts": doubts, "shorts": shorts, "unknowns": unknowns, "notes": notes},
        "total": {"required": total_req, "earned": total_earned, "short": total_short, "remaining": remaining,
                  "areaShort": area_short, "geEarned": ge_own, "geCap": cap, "geOver": ge_over},
        "gpa": gpa_out,
        "areas": areas,
        "checks": checks,
        "certifications": certs_out,
        "unmapped": [_brief(c) for c in unmapped],
        "courses": [_row(c) for c in real],
        "headline": headline(areas, checks, certs_out, total_short),
        "computedAt": datetime.now().isoformat(timespec="seconds"),
    }


def headline(areas: list[dict], checks: list[dict], certs: list[dict], total_short: Optional[float]) -> str:
    """'전공필수 2과목 · 교양선택 3학점' — 요약·타일 한 줄 (F2-S01·S09)."""
    parts = []
    for a in areas:
        if a["short"] > 0 and a["missingCourses"] and not a["coursesApprox"] and not a["listExceeds"]:
            parts.append(f"{a['label']} {len(a['missingCourses'])}과목")
        elif a["short"] > 0:
            parts.append(f"{a['label']} {a['short']:g}학점")
    for ch in checks:
        if ch["state"] == "short":
            parts.append(f"{ch['label']} {ch['short']:g}학점")
    todo = [c for c in certs if c["required"] and c["state"] == "todo"]
    if todo:
        parts.append(f"인증 {len(todo)}건")
    if not parts and total_short:
        parts.append("영역은 채움 · 총 학점만 남음")
    return " · ".join(parts[:3]) + (" 외" if len(parts) > 3 else "")


def _brief(c: dict) -> dict:
    return {"id": c.get("id"), "name": c.get("name"), "code": c.get("code"), "credits": c.get("credits"),
            "grade": c.get("grade"), "year": c.get("year"), "semester": c.get("semester"), "source": c.get("source")}


def _row(c: dict) -> dict:
    """이수 과목 탭 한 줄 — 원천 값 + 계산 결과(영역·제외 이유)."""
    keys = ("id", "year", "semester", "code", "name", "credits", "grade", "rawCategory", "geArea", "status", "retake",
            "source", "memo", "area", "areaSetBy", "excluded", "excludedReason", "excludedByUser", "keepByUser", "areaOverride")
    return {k: c.get(k) for k in keys}


def compare(current: dict, assumed: dict) -> dict:
    """가정 계산 — 현재와 가정 후를 나란히 (F2-R52)."""
    def pick(s: dict) -> dict:
        return {"verdict": s["verdict"], "total": s["total"], "headline": s["headline"],
                "areas": [{k: a[k] for k in ("key", "label", "required", "earned", "short", "ok")}
                          | {"missing": [m.get("name") for m in a["missingCourses"]]} for a in s["areas"]]}
    return {"current": pick(current), "assumed": pick(assumed)}
