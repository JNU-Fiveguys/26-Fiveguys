"""졸업요건 룰셋 — 읽기·만들기·검사·자동 매칭·펼치기 (F2-R10~R17, C2 6절). 표준 라이브러리만.

룰셋은 손으로 학과마다 적지 않는다 — **전 학과·전 입학년도**를 덮어야 하기 때문이다(전역 G7).
  학점 기준   credits/jnu-credits.json — 「교학규정」[별표 1] 학과(부)·융합전공별 졸업소요학점 구성표 (2007~2026학년도 입학자용).
              프로필의 학과·전공 이름 + 입학년도 + 이수유형으로 그 줄을 찾아 룰셋을 **그 자리에서 만든다** (from_table).
  대학 공통   rulesets/jnu-university.json (kind="university") — 최저 평점 · 졸업자격인정 영역 · 전공심화 21학점 · 교양 인정 상한 · 계열
              rulesets/jnu-common-ge-*.json (kind="common") — 입학년도 구간별 교양 영역 이수 조건. 학과 룰셋에 **덧붙인다**
  학과 보충   rulesets/jnu-supp-<학과코드>.json (kind="supplement") — 그 학과가 정한 졸업자격인정 기준·메모(확인한 학과만)
  손으로 쓴 것 rulesets/*.json (kind="department") — 표와 다르게 확인된 학과가 생기면 여기에. 있으면 표보다 먼저 쓴다
영역의 과목 목록은 손으로 적지 않고 `coursesFrom: "전필"` 로 두면 교육과정검색 스냅숏에서 채운다 (F2-R16).

이수유형에 따라 달라지는 것 (교육과정 편성 및 운영 지침 제14조·제16조·제17조)
  single  전공심화과정 시행 학과면 전공기본 + **전공심화 21학점** (전공선택 초과분으로 채운다)
  double  전공심화 없음 + '복수전공 이수' 확인 항목 (복수전공 학과 학점은 이 앱이 세지 않는다 — 사용자가 표시)
  minor   전공심화 없음 + '부전공 이수' 확인 항목

자동 매칭 순서 (C2 6절) — level
  user     내 수정본 (그 학과·전공·입학년도·이수유형에 한해 우선, F2-R13)
  exact    그 해 표의 그 전공(또는 학과) 줄
  dept     학부 공통 — 전공을 아직 안 골랐는데 그 학부 전공들의 기준이 모두 같다 / 전공을 골랐지만 표에는 학과 줄만 있다
  approx   전공을 아직 안 골랐고 전공마다 기준이 다르다 → 첫 전공 기준 + 경고 + 판정 '확인 필요'
  nearest  그 해 표에 없어 가장 가까운 해의 줄을 씀 → 경고 + '확인 필요' (F2-R17)
  none     어느 해 표에도 없음 → 빈 템플릿 + '직접 입력하기' / '다른 학과에서 복사' (F2-R14, F2-S11)
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Optional

from . import config as C
from . import credits, curriculum

TRACKS = ("single", "double", "minor")
TRACK_LABEL = {"single": "단일전공", "double": "복수전공", "minor": "부전공"}
GPA_SCALES = (4.5, 4.3, 4.0)
CERT_STATES = ("done", "todo", "unknown")
GROUPS = ("ge", "major", "free")

# 전남대 교과구분 → 영역. 교육과정검색·학사정보시스템은 줄임말(전필)을 쓴다(2026-11-27 실측). 풀어 쓴 말도 받는다.
# 여기에 없는 구분은 '미분류'로 모아 사용자에게 묻는다 (F2-R23).
DEFAULT_CATEGORY_MAP = {
    "교필": "ge_required", "교양필수": "ge_required",
    "교선": "ge_elective", "교양선택": "ge_elective", "교양": "ge_elective",
    "전필": "major_required", "전공필수": "major_required",
    "전선": "major_elective", "전공선택": "major_elective",
    "일선": "free", "일반선택": "free",
}

TEMPLATE_AREAS = [
    {"key": "ge_required", "label": "교양필수", "group": "ge", "minCredits": 0, "overflowTo": "ge_elective", "evidence": ""},
    {"key": "ge_elective", "label": "교양선택", "group": "ge", "minCredits": 0, "overflowTo": "free", "evidence": ""},
    {"key": "major_required", "label": "전공필수", "group": "major", "minCredits": 0, "overflowTo": "major_elective", "evidence": ""},
    {"key": "major_elective", "label": "전공선택", "group": "major", "minCredits": 0, "overflowTo": "free", "evidence": ""},
    {"key": "free", "label": "일반선택", "group": "free", "minCredits": 0, "evidence": "졸업학점에서 다른 영역을 뺀 나머지"},
]

LEVEL_LABEL = {"user": "내 수정본", "exact": "정확", "dept": "학부 공통", "approx": "전공 미정", "nearest": "인접 연도",
               "track": "단일전공 기준", "none": "없음"}
UNCERTAIN_LEVELS = ("nearest", "track", "approx")
VARIANT_LABEL = {"": "일반 과정", "공학인증": "공학교육인증"}


class Invalid(ValueError):
    pass


# ── 파일 읽기 ───────────────────────────────────────────────

_cache: dict[str, Any] = {"sig": None, "items": []}


def _bundled() -> list[dict]:
    """저장소의 룰셋 조각 전부 (파일이 바뀌면 다시 읽는다)."""
    files = sorted(C.BUNDLED_RULESETS.glob("*.json")) if C.BUNDLED_RULESETS.exists() else []
    sig = tuple((str(p), p.stat().st_mtime) for p in files)
    if sig != _cache["sig"]:
        items = []
        for p in files:
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            doc.setdefault("kind", "department")
            doc["_file"] = p.name
            items.append(doc)
        _cache.update(sig=sig, items=items)
    return _cache["items"]


def departments() -> list[dict]:
    return [r for r in _bundled() if r.get("kind") == "department"]


def commons() -> list[dict]:
    return [r for r in _bundled() if r.get("kind") == "common"]


def university() -> dict:
    return next((r for r in _bundled() if r.get("kind") == "university"), {})


def supplement(dept: Optional[str], major: Optional[str], year: Optional[int]) -> Optional[dict]:
    """그 학과(전공)·입학년도에 맞는 학과 보충 — 전공 것이 학부 것보다 먼저."""
    best = None
    for s in _bundled():
        if s.get("kind") != "supplement":
            continue
        lo, hi = s.get("appliesFrom") or 0, s.get("appliesTo") or 9999
        if year and not lo <= year <= hi:
            continue
        if major and s.get("majorCode") == major:
            return s
        if dept and s.get("deptCode") == dept and not s.get("majorCode"):
            best = s
    return best


# ── 표시 ────────────────────────────────────────────────────

def year_label(r: dict) -> str:
    a, b = r.get("admissionYear"), r.get("admissionYearTo")
    if a and b and b != a:
        return f"{a}~{b}"
    return f"{a}" if a else "연도 미상"


def basis_label(r: Optional[dict]) -> str:
    """'2023 입학 · 소프트웨어전공 기준' (C2 6절 화면 표시)"""
    if not r:
        return "기준 없음"
    who = r.get("major") or r.get("department") or "학과"
    v = f" · {VARIANT_LABEL.get(r['variant'], r['variant'])}" if r.get("variant") else ""
    return f"{year_label(r)} 입학 · {who}{v} 기준"


def target_key(dept: Optional[str], major: Optional[str], year: Optional[int], track: str) -> str:
    return f"{dept or ''}|{major or ''}|{year or ''}|{track}"


# ── 대학 공통 값 ────────────────────────────────────────────

def series_of(college: Optional[str]) -> Optional[str]:
    """계열(humanities·science·arts) — 단과대학 이름으로. 학과마다 다른 단과대학은 None('계열 확인 필요')."""
    n = credits.norm(college)
    if not n:
        return None
    for key in ("humanities", "science", "arts"):
        if any(credits.norm(c) == n for c in (university().get("series") or {}).get(key, [])):
            return key
    return None


def ge_cap(year: Optional[int], name: Optional[str] = None, variant: Optional[str] = None) -> Optional[dict]:
    """교양 인정 상한 — 입학년도 구간 + 예외(공학인증 54 · 간호 42 · 의·수의·약 미적용)."""
    uni = university()
    cap = next((c for c in uni.get("geCap") or [] if year and (c.get("from") or 0) <= year <= (c.get("to") or 9999)), None)
    if cap is None:
        return None
    out = {"min": cap.get("min"), "max": cap.get("max"), "evidence": uni.get("geCapEvidence") or ""}
    for ex in uni.get("geCapExceptions") or []:
        if (ex.get("variant") and ex["variant"] == variant) or \
                (name and any(credits.norm(n) == credits.norm(name) for n in ex.get("names") or [])):
            out["max"] = ex.get("max")
            out["evidence"] = f"{out['evidence']} — {ex.get('why', '')}".strip(" —")
            break
    return out if out["max"] is not None else None


def _certifications(dept: Optional[str], major: Optional[str], year: Optional[int], track: str) -> tuple[list[dict], Optional[dict]]:
    uni = university()
    sup = supplement(dept, major, year)
    certs = copy.deepcopy((sup or {}).get("certifications") or uni.get("certifications") or [])
    item = (uni.get("trackItems") or {}).get(track)
    if item:
        certs.append(copy.deepcopy(item))
    for m in uni.get("geAreaManual") or []:
        if year and (m.get("from") or 0) <= year <= (m.get("to") or 9999):
            certs.append({"key": m["key"], "label": m["label"], "detail": m["detail"], "required": True,
                          "evidence": uni.get("geAreaEvidence") or ""})
    return certs, sup


# ── 별표1 한 줄 → 룰셋 ───────────────────────────────────────

def table_id(year: int, row: dict, track: str) -> str:
    return f"jnu:table:{year}:{row.get('dept') or ''}:{row['name']}:{row.get('variant') or ''}:{track}"


def from_table(row: dict, table_year: int, track: str = "single", profile: Optional[dict] = None,
               year: Optional[int] = None) -> dict:
    """교학규정 [별표 1] 의 한 줄 → 계산에 쓰는 룰셋. year = 이 사람의 입학년도(표의 해와 다르면 인접 연도로 쓴 것)."""
    p = profile or {}
    uni = university()
    src = credits.source()
    year = year or table_year
    variant = row.get("variant")
    who = " ".join(x for x in (row.get("dept"), row["name"]) if x)
    tag = f"교학규정 [별표 1] {table_year}학년도 입학자용 · {who}{' (공학인증)' if variant else ''}"
    n = lambda k: int(row.get(k) or 0)                                   # noqa: E731
    adv = n("advanced")
    need_adv = adv > 0 and track == "single"
    elective = n("majorElective") + n("majorOther")
    areas = [
        {"key": "ge_required", "label": "교양필수", "group": "ge", "minCredits": n("geRequired"), "overflowTo": "ge_elective",
         "evidence": f"{tag} — 교양필수 {n('geRequired')}"},
        {"key": "ge_elective", "label": "교양선택", "group": "ge", "minCredits": n("geElective"), "overflowTo": "free",
         "evidence": f"{tag} — 교양선택 {n('geElective')} (교양 소계 {n('ge')})"},
        {"key": "major_required", "label": "전공필수", "group": "major", "minCredits": n("majorRequired"),
         "overflowTo": "major_elective", "evidence": f"{tag} — 전공필수 {n('majorRequired')}"},
        {"key": "major_elective", "label": "전공선택", "group": "major", "minCredits": elective,
         "overflowTo": "major_advanced" if need_adv else "free",
         "evidence": f"{tag} — 전공선택 {elective} (전공기본과정 소계 {n('majorBase')})"},
    ]
    if n("geRequired") > 0:
        areas[0]["coursesFrom"] = "교필"                 # 과목 목록은 교육과정검색에서 (F2-R16)
    if n("majorRequired") > 0:
        areas[2]["coursesFrom"] = "전필"
    if need_adv:
        areas.append({"key": "major_advanced", "label": "전공심화", "group": "major", "derived": True, "minCredits": adv,
                      "overflowTo": "free",
                      "evidence": f"{tag} — 전공심화과정 {adv}. {(uni.get('advanced') or {}).get('evidence', '')} "
                                  "전공심화 교과목은 따로 없다 — 전공기본과정을 넘긴 전공 학점으로 채운다"})
    areas.append({"key": "free", "label": "일반선택", "group": "free", "minCredits": 0,
                  "evidence": f"졸업학점에서 교양·전공을 뺀 나머지 (표의 일반선택 {n('free')}). 교양·전공 기준을 넘긴 학점도 일반선택으로 인정된다"})
    certs, sup = _certifications(p.get("deptCode"), p.get("majorCode"), year, track)
    notes = []
    if adv > 0 and track != "single":
        notes.append(f"{TRACK_LABEL[track]}을 이수하면 전공심화과정({adv}학점)은 필요 없다 — 중도에 포기하면 전공심화과정 학점을 취득해야 한다 (지침 제14조)")
    if adv == 0 and not variant:
        notes.append("전공심화과정을 시행하지 않는 학과다 — 단일전공도 표의 전공 학점만 채우면 된다")
    if variant == "공학인증":
        notes.append("공학교육인증 프로그램 이수자 기준이다 — 인증 프로그램의 교과목 이수 조건(설계 학점 등)은 단과대학 공학교육인증과정 운영지침을 따른다 (교학규정 제57조제2항제6호)")
    if row.get("sumMismatch"):
        notes.append(f"별표1 원문의 합이 맞지 않는다(교양 {n('ge')} + 전공 {n('major')} + 일선 {n('free')} ≠ 졸업학점 {n('total')}) — 졸업학점과 교양·전공 기준은 표 그대로 쓰고 일선은 쓰지 않는다")
    if n("minor"):
        notes.append(f"이 학과를 부전공하는 학생의 기준: 부전공 {n('minor')}학점 (표의 부전공 소계)")
    notes += (sup or {}).get("notes") or []
    notes += uni.get("notes") or []
    source = {"docName": f"{src.get('docName', '교학규정 [별표 1]')} ({table_year}학년도 입학자용)", "url": src.get("url", ""),
              "checkedAt": src.get("checkedAt"), "related": [x for x in ((sup or {}).get("source"), uni.get("source")) if x]}
    built = str(src.get("builtAt") or "").replace("-", "")
    return {
        "id": table_id(table_year, row, track), "kind": "department", "university": "전남대학교",
        "collegeCode": p.get("collegeCode"), "college": p.get("college"),
        "deptCode": p.get("deptCode"), "department": p.get("department") or row.get("dept") or row["name"],
        "majorCode": p.get("majorCode"), "major": p.get("major") if p.get("department") else (row["name"] if row.get("dept") else None),
        "admissionYear": year, "admissionYearTo": year, "tableYear": table_year, "track": track, "variant": variant,
        "totalCredits": n("total"), "totalEvidence": f"{tag} — 졸업학점 {n('total')}",
        "minGpa": copy.deepcopy(uni.get("minGpa")), "minGpaEvidence": uni.get("minGpaEvidence") or "",
        "geCap": ge_cap(table_year, row["name"], variant),
        "areas": areas, "checks": [], "certifications": certs, "categoryMap": dict(DEFAULT_CATEGORY_MAP),
        "notes": notes, "source": source, "tableRow": {k: row[k] for k in credits.NUMS if k in row},
        "version": int(built) if built.isdigit() else 1, "verified": True,
    }


def by_id(rid: Optional[str]) -> Optional[dict]:
    """룰셋 하나 — 손으로 쓴 것의 id, 또는 표에서 만든 것의 id('jnu:table:<해>:<학부>:<이름>:<과정>:<이수유형>')."""
    if not rid:
        return None
    hand = next((copy.deepcopy(r) for r in departments() if r.get("id") == rid), None)
    if hand is not None:
        return hand
    m = re.fullmatch(r"jnu:table:(\d{4}):([^:]*):([^:]+):([^:]*):(\w+)", rid)
    if not m:
        return None
    year, dept, name, variant, track = int(m.group(1)), m.group(2) or None, m.group(3), m.group(4) or None, m.group(5)
    row = next((r for r in credits.rows(year) if r["name"] == name and (r.get("dept") or None) == dept
                and (r.get("variant") or None) == variant), None)
    return from_table(row, year, track if track in TRACKS else "single") if row else None


def listing(year: Optional[int] = None) -> list[dict]:
    """'다른 학과에서 복사'용 목록 — 그 해 별표1 의 모든 줄(없으면 가장 최근 해)."""
    ys = credits.years()
    if not ys:
        return []
    y = year if year in ys else max((v for v in ys if not year or v <= year), default=ys[-1])
    out = [{"id": r["id"], "department": r.get("department"), "major": r.get("major"), "deptCode": r.get("deptCode"),
            "majorCode": r.get("majorCode"), "admissionYear": r.get("admissionYear"), "admissionYearTo": r.get("admissionYearTo"),
            "track": r.get("track", "single"), "totalCredits": r.get("totalCredits"), "label": year_label(r)} for r in departments()]
    for r in credits.rows(y):
        out.append({"id": table_id(y, r, "single"), "department": r.get("dept") or r["name"],
                    "major": (r["name"] if r.get("dept") else None), "deptCode": None, "majorCode": None,
                    "admissionYear": y, "admissionYearTo": y, "track": "single", "totalCredits": r.get("total"),
                    "label": f"{y}" + (" · 공학인증" if r.get("variant") else "")})
    return out


# ── 자동 매칭 (C2 6절) ──────────────────────────────────────

def _in_range(r: dict, year: int) -> bool:
    a = r.get("admissionYear")
    b = r.get("admissionYearTo") or a
    return bool(a) and a <= year <= b


def _hand_written(dept: str, major: Optional[str], year: int, track: str) -> tuple[Optional[dict], str]:
    rs = [r for r in departments() if r.get("track", "single") == track]
    for r in rs:
        if major and r.get("majorCode") == major and _in_range(r, year):
            return copy.deepcopy(r), "exact"
    for r in rs:
        if r.get("deptCode") == dept and not r.get("majorCode") and _in_range(r, year):
            return copy.deepcopy(r), ("exact" if not major else "dept")
    return None, "none"


def official(dept: Optional[str], major: Optional[str], year: Optional[int], track: str = "single",
             profile: Optional[dict] = None, variant: Optional[str] = None) -> dict:
    """내 수정본을 빼고 찾은 기준. 반환 {ruleset, level, warnings[], variants[], variant}."""
    track = track if track in TRACKS else "single"
    none = {"ruleset": None, "level": "none", "warnings": [], "variants": [], "variant": None}
    if not dept or not year:
        return {**none, "warnings": ["프로필에 학과·입학년도가 없어 기준을 고를 수 없습니다"]}
    r, level = _hand_written(dept, major, year, track)
    if r is not None:
        return {**none, "ruleset": r, "level": level}
    p = profile or {}
    f = credits.lookup(year, p.get("department"), p.get("major"))
    if f is None:
        return none
    variants = [{"key": k or "", "label": VARIANT_LABEL.get(k or "", k)} for k in f["rows"]] if len(f["rows"]) > 1 else []
    use = variant if variant in f["rows"] else None
    row = f["rows"][use]
    warnings: list[str] = []
    who = " ".join(x for x in (row.get("dept"), row["name"]) if x)
    if not f["exact"]:
        level = "nearest"
        warnings.append(f"{year}학년도 입학자용 표에 이 학과가 없어 가장 가까운 {f['year']}학년도({who}) 기준으로 계산 중입니다 — "
                        "기준 보기에서 확인하고 저장하면 이 경고가 사라집니다")
    elif f["how"] == "majors_differ":
        level = "approx"
        warnings.append(f"전공에 따라 기준이 다릅니다 — 지금은 {row['name']} 기준입니다. 프로필에서 전공을 고르면 정확해집니다")
    elif f["how"] == "majors" or (f["how"] == "dept" and p.get("major") and credits.norm(p.get("major")) != credits.norm(row["name"])):
        level = "dept"
    else:
        level = "exact"
    return {"ruleset": from_table(row, f["year"], track, p, year), "level": level, "warnings": warnings,
            "variants": variants, "variant": use}


def match(dept: Optional[str], major: Optional[str], year: Optional[int], track: str = "single",
          user: Optional[dict] = None, profile: Optional[dict] = None, variant: Optional[str] = None) -> dict:
    """반환 {ruleset, level, warnings[], variants[], variant, official}. user = 이 대상에 저장된 내 수정본.
    official = 내 수정본을 빼고 찾은 기준(내 수정본을 쓰는 중에도 '공식 기준이 바뀌었다'를 알리려고)."""
    off = official(dept, major, year, track, profile, variant)
    if user is not None:
        return {"ruleset": user, "level": "user", "warnings": [], "variants": off["variants"], "variant": off["variant"],
                "official": off if off["ruleset"] else None}
    return {**off, "official": off if off["ruleset"] else None}


def template(profile: Optional[dict] = None, track: str = "single") -> dict:
    """룰셋 없음 → 빈 템플릿 (F2-R14). 전남대 공통 값(최저 평점·졸업자격인정·교양 상한·교과구분 매핑)과 영역 틀만 채워 둔다."""
    p = profile or {}
    uni = university()
    certs, _ = _certifications(p.get("deptCode"), p.get("majorCode"), p.get("admissionYear"), track)
    return {
        "id": None, "kind": "department", "university": "전남대학교",
        "collegeCode": p.get("collegeCode"), "college": p.get("college"),
        "deptCode": p.get("deptCode"), "department": p.get("department"),
        "majorCode": p.get("majorCode"), "major": p.get("major"),
        "admissionYear": p.get("admissionYear"), "admissionYearTo": p.get("admissionYear"), "track": track, "variant": None,
        "totalCredits": None, "totalEvidence": "", "minGpa": copy.deepcopy(uni.get("minGpa")),
        "minGpaEvidence": uni.get("minGpaEvidence") or "", "geCap": ge_cap(p.get("admissionYear")),
        "areas": copy.deepcopy(TEMPLATE_AREAS), "checks": [], "certifications": certs,
        "categoryMap": dict(DEFAULT_CATEGORY_MAP), "notes": [],
        "source": {"docName": "직접 입력", "url": "", "checkedAt": None}, "version": 0, "verified": False,
    }


# ── 펼치기 — 계산에 쓰는 최종 룰셋 ───────────────────────────

def resolve(ruleset: Optional[dict], profile: Optional[dict], user_map: Optional[dict] = None) -> Optional[dict]:
    """과목 목록(coursesFrom → 교육과정 스냅숏) · 대학 공통 교양 조건(계열에 맞는 것) · 교과구분 매핑(내가 지정한 것 우선)을 붙인다."""
    if ruleset is None:
        return None
    r = copy.deepcopy(ruleset)
    p = profile or {}
    year = p.get("admissionYear") or r.get("admissionYear")
    dept, major = p.get("deptCode") or r.get("deptCode"), p.get("majorCode") or r.get("majorCode")
    cur_year = curriculum.usable_year(year)
    cur_meta = {"sources": [], "missing": [], "year": cur_year, "approx": bool(year and cur_year and cur_year != year),
                "alt": False, "empty": False}
    who = {"collegeCode": p.get("collegeCode") or r.get("collegeCode"), "deptCode": dept, "majorCode": major,
           "department": p.get("department") or r.get("department"), "major": p.get("major") or r.get("major")}
    for a in r.get("areas", []):
        a.setdefault("group", _group_of(a["key"]))
        if a.get("courses") is None and a.get("coursesFrom"):
            lst, meta = curriculum.courses_for_profile(who, cur_year, a["coursesFrom"])
            a["courses"] = [{"code": c["code"], "name": c["name"], "credits": c["credits"], "grade": c.get("grade"),
                             "term": c.get("term")} for c in lst]
            a["coursesSource"] = "curriculum"
            a["coursesApprox"] = cur_meta["approx"]
            a["listEmpty"] = not lst and not meta["missing"]       # 다 받았는데 그 구분의 과목이 없다 — '아직 안 받음'과 다르다
            cur_meta["sources"] = meta["sources"] or cur_meta["sources"]
            cur_meta["missing"] = sorted(set(cur_meta["missing"]) | set(meta["missing"]))
            cur_meta["alt"] = cur_meta["alt"] or meta["alt"]
            cur_meta["empty"] = cur_meta["empty"] or meta["empty"]
        elif a.get("courses") is not None:
            a["coursesSource"] = a.get("coursesSource") or "ruleset"
    r["curriculum"] = cur_meta
    if r.get("minGpa") and not (r["minGpa"] or {}).get("value"):
        r["minGpa"] = None                               # 예전 수정본에 남은 '최저 평점 0' — 기준이 없는 것과 같다
    checks = list(r.get("checks") or [])
    notes = list(r.get("notes") or [])
    uni = university()
    exempt = (uni.get("commonExempt") or {})
    names = {credits.norm(x) for x in (p.get("department"), p.get("major"), r.get("department"), r.get("major")) if x}
    skip = bool(r.get("skipCommon")) or bool(names & {credits.norm(x) for x in exempt.get("names") or []})
    series = r.get("series") or series_of(p.get("college") or r.get("college"))
    r["series"] = series
    for c in commons():
        if skip:
            break
        if c.get("university") and r.get("university") and c["university"] != r["university"]:
            continue
        lo, hi = c.get("appliesFrom") or 0, c.get("appliesTo") or 9999
        if year and lo <= year <= hi:
            have = {x["key"] for x in checks}
            for x in c.get("checks", []):
                if x["key"] in have:
                    continue
                want = x.get("series")
                if want and series and series not in want:
                    continue                                   # 내 계열의 의무가 아니다
                checks.append({**x, "common": c.get("id"), "seriesUnknown": bool(want and not series)})
            notes += c.get("notes", [])
            r.setdefault("commonSources", []).append({"id": c.get("id"), **(c.get("source") or {})})
    r["checks"] = checks
    r["notes"] = notes
    cmap = dict(r.get("categoryMap") or DEFAULT_CATEGORY_MAP)
    for k, v in (user_map or {}).items():
        if v is None:
            cmap.pop(k, None)
        else:
            cmap[k] = v
    r["categoryMap"] = cmap
    return r


def _group_of(key: str) -> str:
    return "ge" if key.startswith("ge_") else "major" if key.startswith("major_") else "free" if key == "free" else ""


# ── 검사 (PUT 으로 받은 내 수정본) ─────────────────────────────

_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


def _num(v: Any, lo: float, hi: float, what: str, allow_none: bool = False) -> Optional[float]:
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise Invalid(f"{what}: 숫자여야 합니다")
    if not lo <= v <= hi:
        raise Invalid(f"{what}: {lo}~{hi} 사이여야 합니다")
    return int(v) if float(v).is_integer() else float(v)


def _text(v: Any, n: int, what: str) -> str:
    if v is None:
        return ""
    if not isinstance(v, str):
        raise Invalid(f"{what}: 글자여야 합니다")
    v = v.strip()
    if len(v) > n:
        raise Invalid(f"{what}: {n}자 이내로 적어 주세요")
    return v


def _courses(v: Any, what: str) -> Optional[list]:
    if v is None:
        return None
    if not isinstance(v, list) or len(v) > 200:
        raise Invalid(f"{what}: 과목 목록은 200개 이내입니다")
    out = []
    for c in v:
        if not isinstance(c, dict) or not (c.get("name") or c.get("code")):
            raise Invalid(f"{what}: 과목마다 이름이나 학수번호가 있어야 합니다")
        out.append({"code": (_text(c.get("code"), 20, "학수번호") or None) and str(c["code"]).strip().upper(),
                    "name": _text(c.get("name"), 80, "과목명") or str(c.get("code")),
                    "credits": _num(c.get("credits", 0) or 0, 0, 30, "과목 학점")})
    return out


def validate(doc: Any) -> dict:
    """내 수정본으로 저장할 룰셋을 검사하고 깨끗한 모양으로 돌려준다. 틀리면 Invalid."""
    if not isinstance(doc, dict):
        raise Invalid("룰셋은 JSON 객체입니다")
    areas_in = doc.get("areas")
    if not isinstance(areas_in, list) or not 1 <= len(areas_in) <= 20:
        raise Invalid("영역(areas)은 1~20개입니다")
    areas, keys = [], set()
    for a in areas_in:
        if not isinstance(a, dict) or not _KEY.match(str(a.get("key", ""))):
            raise Invalid("영역 key 는 영문 소문자·숫자·_ 입니다 (예: major_required)")
        if a["key"] in keys:
            raise Invalid(f"영역 key 가 겹칩니다: {a['key']}")
        keys.add(a["key"])
        label = _text(a.get("label"), 20, "영역 이름") or a["key"]
        item = {"key": a["key"], "label": label,
                "group": a.get("group") if a.get("group") in GROUPS else _group_of(a["key"]),
                "minCredits": _num(a.get("minCredits", 0) or 0, 0, 300, f"{label} 최소 학점"),
                "evidence": _text(a.get("evidence"), 400, f"{label} 근거")}
        if a.get("derived"):
            item["derived"] = True
        if a.get("overflowTo"):
            item["overflowTo"] = str(a["overflowTo"])
        if a.get("coursesFrom"):
            item["coursesFrom"] = _text(a.get("coursesFrom"), 10, "교과구분")
        courses = _courses(a.get("courses"), f"{label} 과목") if a.get("coursesSource") != "curriculum" else None
        if courses is not None:
            item["courses"] = courses
            item.pop("coursesFrom", None)
        areas.append(item)
    nxt = {a["key"]: a.get("overflowTo") for a in areas}
    for a in areas:
        if a.get("overflowTo") and (a["overflowTo"] not in keys or a["overflowTo"] == a["key"]):
            raise Invalid(f"{a['label']}: 초과분을 넘길 영역이 없습니다 ({a['overflowTo']})")
        seen, k = {a["key"]}, nxt.get(a["key"])
        while k:                                           # 초과분이 돌아오면 계산이 끝나지 않는다
            if k in seen:
                raise Invalid(f"{a['label']}: 초과분을 넘기는 순서가 돌아옵니다")
            seen.add(k)
            k = nxt.get(k)
    certs, ckeys = [], set()
    for c in doc.get("certifications") or []:
        if not isinstance(c, dict) or not _KEY.match(str(c.get("key", ""))):
            raise Invalid("졸업인증 key 는 영문 소문자·숫자·_ 입니다")
        if c["key"] in ckeys:
            raise Invalid(f"졸업인증 key 가 겹칩니다: {c['key']}")
        ckeys.add(c["key"])
        certs.append({"key": c["key"], "label": _text(c.get("label"), 30, "인증 이름") or c["key"],
                      "detail": _text(c.get("detail"), 400, "인증 설명"), "required": bool(c.get("required", True)),
                      "evidence": _text(c.get("evidence"), 300, "인증 근거"),
                      "hintCourses": [str(x)[:40] for x in (c.get("hintCourses") or [])][:10]})
    if len(certs) > 20:
        raise Invalid("졸업인증은 20개 이내입니다")
    checks = []
    for c in doc.get("checks") or []:
        if c.get("common"):
            continue                           # 대학 공통 조건은 펼칠 때 다시 붙는다 — 저장하지 않는다
        if not isinstance(c, dict) or not _KEY.match(str(c.get("key", ""))):
            raise Invalid("세부 요건 key 는 영문 소문자·숫자·_ 입니다")
        match_ = [str(x).strip()[:30] for x in (c.get("match") or []) if str(x).strip()]
        if not match_:
            raise Invalid(f"세부 요건 {c['key']}: 찾을 말(match)이 없습니다")
        checks.append({"key": c["key"], "label": _text(c.get("label"), 30, "세부 요건 이름") or c["key"],
                       "minCredits": _num(c.get("minCredits", 0) or 0, 0, 200, "세부 요건 학점"),
                       "field": c.get("field") if c.get("field") in ("geArea", "rawCategory", "name") else "geArea",
                       "match": match_, "approximate": bool(c.get("approximate")),
                       "evidence": _text(c.get("evidence"), 300, "세부 요건 근거")})
    cmap = {}
    for k, v in (doc.get("categoryMap") or {}).items():
        if v not in keys:
            raise Invalid(f"교과구분 '{k}' 을(를) 없는 영역({v})에 연결했습니다")
        cmap[_text(k, 20, "교과구분")] = v
    g = doc.get("minGpa")
    if g is not None:
        if not isinstance(g, dict) or float(g.get("scale") or 0) not in GPA_SCALES:
            raise Invalid("최저 평점은 {value, scale(4.5·4.3·4.0)} 입니다")
        g = {"value": _num(g.get("value"), 0, float(g["scale"]), "최저 평점"), "scale": float(g["scale"])}
        if not g["value"]:
            g = None                           # 0 은 '기준 없음'과 같다 — 비교할 것이 없다
    cap = doc.get("geCap")
    if cap is not None:
        if not isinstance(cap, dict):
            raise Invalid("교양 인정 상한은 {max} 입니다")
        mx = _num(cap.get("max"), 1, 300, "교양 인정 상한", allow_none=True)
        cap = {"min": _num(cap.get("min"), 0, 300, "교양 최소", allow_none=True), "max": mx,
               "evidence": _text(cap.get("evidence"), 400, "교양 인정 상한 근거")} if mx is not None else None
    track = doc.get("track") if doc.get("track") in TRACKS else "single"
    return {
        "id": doc.get("id"), "kind": "department", "university": _text(doc.get("university"), 40, "대학") or "전남대학교",
        "collegeCode": doc.get("collegeCode"), "college": doc.get("college"),
        "deptCode": doc.get("deptCode"), "department": doc.get("department"),
        "majorCode": doc.get("majorCode"), "major": doc.get("major"),
        "admissionYear": doc.get("admissionYear"), "admissionYearTo": doc.get("admissionYearTo"), "track": track,
        "variant": doc.get("variant") if isinstance(doc.get("variant"), str) else None,
        "totalCredits": _num(doc.get("totalCredits"), 1, 300, "졸업 학점", allow_none=True),
        "totalEvidence": _text(doc.get("totalEvidence"), 400, "졸업 학점 근거"),
        "minGpa": g, "minGpaEvidence": _text(doc.get("minGpaEvidence"), 300, "최저 평점 근거"),
        "geCap": cap, "skipCommon": bool(doc.get("skipCommon")),
        "areas": areas, "checks": checks, "certifications": certs, "categoryMap": cmap,
        "notes": [str(x)[:400] for x in (doc.get("notes") or [])][:30],
        "source": doc.get("source") if isinstance(doc.get("source"), dict) else {},
        "version": doc.get("version") or 0, "verified": bool(doc.get("verified")),
    }
