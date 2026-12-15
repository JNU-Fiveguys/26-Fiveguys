"""「전남대학교 교학규정」[별표 1] 학과(부)·융합전공별 졸업소요학점 구성표 → credits/jnu-credits.json. 표준 라이브러리만.

**계산·화면이 쓰는 코드가 아니다 — 해마다 한 번, 별표1 이 개정됐을 때 개발자가 돌리는 도구다** (요구사항정의서 C2 2절 '나').
계산은 이 도구가 만들어 저장소에 넣어 둔 credits/jnu-credits.json 만 읽는다(credits.py).

원천 (2026-11-27 실측)
  국가법령정보센터 › 학칙공단 › 전남대학교 교학규정 › [별표 1]  https://www.law.go.kr/학칙공단/전남대학교교학규정
  별표는 HWP 이고, 사이트의 문서 뷰어가 쪽마다 '글자 + 좌표' XML 을 준다:
      <뷰어 SKIN 주소>/status/<flSeq>.js          {"pageNum": 103, …}
      <뷰어 SKIN 주소>/thumbnailxml/<쪽>.xml      <text l t w h>글자</text> …
  현행본 별표1(103쪽)에 2006~2023·2025·2026학년도 입학자용 표가 다 들어 있다. **2024학년도 입학자용만 빠져 있어**
  2024. 2. 1. 개정본(제2006호)의 별표1(98쪽 중 91~97쪽)에서 따로 읽는다.
  뷰어 주소는 개정 때마다 바뀐다 — 규정 화면에서 [별표 1]을 열면 뜨는 iframe 의 contextPath 가 그것이다.

표 모양 (입학년도에 따라 열이 다르다)
  2019~      교필 교선 소계 | 전필 전선 소계 | 전공심화 | 계 | 일선 | 부필 부선 소계 | 졸업학점 | 비고      (숫자 13열, 빈칸은 0)
  2011~2018  교필 교선 소계 | 전필 전선 전공 소계 | 심화 | 계 | 일선 | 부필 부전 부선 소계 | 졸업학점 | 비고   (숫자 15열)
  2006~2010  교필 교선 소계 | 전필 전선 소계 | 심화 | 계 | 일선 | 졸업학점 | 부필 부선 소계                   (숫자 13열, 빈칸 많음)
  같은 전공이 두 줄이면 둘째 줄은 비고 '공학인증'(공학교육인증 프로그램 이수자 기준)이다.
읽은 줄은 **덧셈으로 검사**한다: 교필+교선=교양 소계 · 전필+전선(+전공)=전공기본 · 전공기본+심화=전공 계 · 교양+전공+일선=졸업학점.
안 맞는 줄은 ok=false 로 남기고 계산에는 쓰지 않는다.

    python -m graduation.byltable fetch <뷰어 SKIN 주소> <쪽 수> <저장 폴더> [시작 쪽]
    python -m graduation.byltable build <현행본 폴더> [--y2024 <2024 개정본 폴더>] [--out credits/jnu-credits.json]
    python -m graduation.byltable show  <폴더> <쪽>                     복원한 줄 보기 (점검용)
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Optional

TEXT = re.compile(r"<text l='([\d.\-]+)' t='([\d.\-]+)' w='([\d.\-]+)' h='([\d.\-]+)' >(.*?)</text>", re.S)
YEAR = re.compile(r"\((\d{4})학년도\s*입학자용\)")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/128.0.0.0 Safari/537.36")
REQUEST_INTERVAL = 1.5

PAGE_W = 794.0                            # 좌표 기준 쪽 너비 (A4 · 96dpi)
COLLEGE_X, DEPT_X = 105.0, 155.0          # 글자 시작 x 가 이보다 왼쪽이면 대학 칸 / 학과(부) 칸, 오른쪽이면 전공(이름) 칸
LINE_TOL = 4.0                            # 같은 줄로 보는 y 차이
LABEL_JOIN = 10.5                         # 숫자 줄 위·아래 이 안에 있는 이름 조각은 그 줄의 이름(두세 줄로 접힌 긴 이름)

# 숫자 열 이름 — 왼쪽부터
COLS_13 = ("geRequired", "geElective", "ge", "majorRequired", "majorElective", "majorBase", "advanced", "major", "free",
           "minorRequired", "minorElective", "minor", "total")
COLS_15 = ("geRequired", "geElective", "ge", "majorRequired", "majorElective", "majorOther", "majorBase", "advanced", "major",
           "free", "minorRequired", "minorOther", "minorElective", "minor", "total")
COLS_2006 = ("geRequired", "geElective", "ge", "majorRequired", "majorElective", "majorBase", "advanced", "major", "free",
             "total", "minorRequired", "minorElective", "minor")


# ── 받기 ────────────────────────────────────────────────────

def fetch_pages(viewer: str, pages: int, out: Path, start: int = 0, log=print) -> int:
    """쪽 XML 을 out/<쪽>.xml 로 (이미 있으면 건너뛴다). 요청 사이 1.5초, 동시성 1."""
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    out.mkdir(parents=True, exist_ok=True)
    got = 0
    for p in range(start, pages):
        f = out / f"{p}.xml"
        if f.exists() and f.stat().st_size > 200:
            got += 1
            continue
        req = urllib.request.Request(f"{viewer.rstrip('/')}/thumbnailxml/{p}.xml", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=40) as r:
            f.write_bytes(r.read())
        got += 1
        time.sleep(REQUEST_INTERVAL)
        if p % 10 == 0:
            log(f"  {p}/{pages}")
    return got


# ── 글자 → 줄 → 조각 ─────────────────────────────────────────

def _unesc(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&"))


def page_lines(xml: str) -> list[list[tuple]]:
    """쪽의 글자를 줄로 묶는다 → [[(x, y, w, 글자) …] …] (위에서 아래, 왼쪽에서 오른쪽)."""
    m = re.search(r"<page w=[\"']([\d.]+)[\"']", xml)
    k = PAGE_W / float(m.group(1)) if m and float(m.group(1)) > 0 else 1.0      # 개정본마다 변환 해상도(96·150dpi)가 달라 좌표를 맞춘다
    cs = sorted(((float(l) * k, float(t) * k, float(w) * k, _unesc(c)) for l, t, w, _h, c in TEXT.findall(xml)),
                key=lambda c: (c[1], c[0]))
    out: list[list[tuple]] = []
    for c in cs:
        if out and abs(out[-1][0][1] - c[1]) <= LINE_TOL:
            out[-1].append(c)
        else:
            out.append([c])
    return [sorted(ln, key=lambda c: c[0]) for ln in out]


def tokens(ln: list[tuple]) -> list[dict]:
    """한 줄을 조각으로 — 글자 사이가 벌어지거나(>2.5) 숫자↔글자가 바뀌면 끊는다.
    옛 표는 칸이 좁아 이웃 숫자가 3~4px 까지 붙고, 긴 이름은 바로 옆 숫자와 붙어 있다 → 간격만으로는 못 끊는다."""
    out: list[dict] = []
    cur: Optional[dict] = None
    for x, _y, w, ch in ln:
        digit = ch.isdigit()
        if cur is not None and (x - cur["r"] > 2.5 or (digit != cur["digit"] and ch.strip() and cur["text"].strip())):
            out.append(cur)
            cur = None
        if cur is None:
            cur = {"x": x, "r": x + w, "text": ch, "digit": digit}
        else:
            cur["text"] += ch
            cur["r"] = x + w
            cur["digit"] = cur["digit"] and (digit or not ch.strip()) if cur["text"].strip() else digit
    if cur is not None:
        out.append(cur)
    res = []
    for t in out:
        s = t["text"].strip()
        if s:
            res.append({"x": t["x"], "r": t["r"], "c": (t["x"] + t["r"]) / 2, "text": s, "digit": s.isdigit()})
    return res


# ── 한 해의 표 ──────────────────────────────────────────────

def _columns(rows: list[list[dict]], first_x: float) -> list[float]:
    """숫자 조각의 가운데 x 를 묶어 열 자리를 찾는다 (한 해의 표는 쪽이 넘어가도 열 자리가 같다)."""
    xs = sorted(t["c"] for r in rows for t in r if t["digit"] and t["x"] >= first_x)
    groups: list[list[float]] = []
    for x in xs:
        if groups and x - groups[-1][-1] <= 7.5:
            groups[-1].append(x)
        else:
            groups.append([x])
    need = max(3, len(rows) * 0.04)                     # 이름에 든 숫자('(4년)')가 만든 작은 무리는 버린다
    return [sum(g) / len(g) for g in groups if len(g) >= need]


def _first_numeric_x(lines: list[list[dict]]) -> float:
    """숫자 칸이 시작되는 x — 숫자 조각이 8개 넘는 줄들의 첫 숫자 자리 중 가장 흔한 값에서 조금 왼쪽."""
    firsts = []
    for ln in lines:
        nums = [t for t in ln if t["digit"]]
        if len(nums) >= 8:
            firsts.append(round(nums[0]["x"] / 4) * 4)
    if not firsts:
        return 230.0
    return Counter(firsts).most_common(1)[0][0] - 14.0


def parse_year(pages_xml: list[tuple[int, str]], year: int) -> tuple[list[dict], dict]:
    """한 입학년도 표의 쪽들 → (줄 목록, 진단)."""
    all_lines: list[tuple[int, float, list[dict]]] = []          # (쪽, y, 조각들)
    for pno, xml in pages_xml:
        for ln in page_lines(xml):
            toks = tokens(ln)
            if toks:
                all_lines.append((pno, ln[0][1], toks))
    first_x = _first_numeric_x([t for _p, _y, t in all_lines])
    data = [t for _p, _y, t in all_lines if sum(1 for k in t if k["digit"] and k["x"] >= first_x) >= 3]
    cols = _columns(data, first_x)
    names = COLS_15 if len(cols) == 15 else COLS_2006 if year <= 2010 else COLS_13
    diag = {"year": year, "columns": len(cols), "firstX": round(first_x, 1), "lines": len(all_lines)}
    if len(cols) != len(names):
        diag["error"] = f"숫자 열이 {len(cols)}개 — {len(names)}개여야 한다"
        return [], diag

    def col_of(c: float) -> Optional[int]:
        i = min(range(len(cols)), key=lambda k: abs(cols[k] - c))
        return i if abs(cols[i] - c) <= 9.0 else None

    # 줄마다: 대학 조각 · 학과(부) 조각 · 이름 조각 · 숫자 · 비고
    recs = []
    for pno, y, toks in all_lines:
        rec = {"page": pno, "y": y, "college": "", "dept": "", "label": "", "nums": {}, "note": ""}
        note_x = next((t["x"] for t in toks if "이수할" in t["text"] or "표시함" in t["text"]), None)
        for t in toks:
            if t["x"] < first_x and not (t["digit"] and t["x"] >= first_x - 2):
                key = "college" if t["x"] < COLLEGE_X else "dept" if (t["x"] < DEPT_X and year >= 2011) else "label"
                rec[key] += t["text"]
            elif note_x is not None and t["x"] >= note_x - 12:
                rec["note"] += t["text"]
            elif t["digit"]:
                i = col_of(t["c"])
                if i is not None and i not in rec["nums"]:
                    rec["nums"][i] = int(t["text"])
                else:
                    rec["note"] += t["text"]
            else:
                rec["note"] += t["text"]
        recs.append(rec)

    head_end = next((i for i, r in enumerate(recs) if len(r["nums"]) >= 3), 0)
    rows: list[dict] = []
    header: Optional[str] = None
    used: set[int] = set()
    for i, r in enumerate(recs):
        if i < head_end or _is_table_head(r):
            continue
        if not r["nums"]:
            continue
        label = r["label"]
        # 두세 줄로 접힌 이름 — 숫자 줄 바로 위·아래의 이름만 있는 줄을 붙인다
        above = [j for j in range(max(0, i - 2), i) if _label_only(recs[j]) and recs[j]["page"] == r["page"]
                 and r["y"] - recs[j]["y"] <= LABEL_JOIN and j not in used and not _is_table_head(recs[j])]
        below = [j for j in range(i + 1, min(len(recs), i + 3)) if _label_only(recs[j]) and recs[j]["page"] == r["page"]
                 and recs[j]["y"] - r["y"] <= LABEL_JOIN and j not in used]
        if above or below:
            label = "".join(recs[j]["label"] for j in above) + label + "".join(recs[j]["label"] for j in below)
            used.update(above + below)
        # 이 줄 앞의 '이름만 있는 줄' 중 아직 안 쓴 마지막 것이 학부 머리줄이다
        for j in range(i - 1, -1, -1):
            if recs[j]["nums"]:
                break
            if _is_table_head(recs[j]):
                continue                                 # 쪽 맨 위에 되풀이되는 표 머리글 — 학부 머리줄이 앞 쪽 끝에 있을 수 있다
            if _label_only(recs[j]) and j not in used:
                header = recs[j]["label"]
                used.add(j)
                break
        row = _row(year, r, label, names)
        if row["name"]:
            major_like = row["name"].endswith("전공") or year <= 2010
            row["dept"] = header if (header and major_like and header != row["name"]) else None
            if not major_like:
                header = None
            rows.append(row)
    diag.update(rows=len(rows), ok=sum(1 for r in rows if r["ok"]), partial=sum(1 for r in rows if r.get("partial")),
                mismatch=sum(1 for r in rows if r.get("sumMismatch")))
    return rows, diag


def _is_table_head(r: dict) -> bool:
    s = r["college"] + r["dept"] + r["label"] + r["note"]
    return bool(re.search(r"^(대학)?(학과|전공|교양|교필|부전공|일선|일반|졸업|심화|과정|계|소계|필수|선택|학점|비고|교과목|최소전공|\(부계열\))", s)
                and not r["nums"]) or "구성표" in s or "입학자용" in s or s.startswith("※")


def _label_only(r: dict) -> bool:
    return bool(r["label"]) and not r["nums"] and not r["note"]


def _clean(s: str) -> str:
    return re.sub(r"\s+", "", s).replace("‧", "·").replace("ㆍ", "·").replace("･", "·")


def _row(year: int, r: dict, label: str, names: tuple) -> dict:
    v = {names[i]: n for i, n in r["nums"].items()}
    note = _clean(r["note"])
    partial = "이수할" in note or "표시함" in note
    variant = "공학인증" if "공학인증" in note else None
    g = v.get
    blank0 = lambda k: g(k) or 0                                   # noqa: E731 — 옛 표는 0 대신 빈칸
    # 영역 안의 덧셈(교양 · 전공기본 · 전공 계)이 맞아야 쓴다. 전체 합(교양+전공+일선=졸업학점)만 안 맞는 줄은 원문이 그런 것이라
    # (예: 2024~2026 생물공학과 37+69+30≠140) 값은 쓰되 sumMismatch 로 표시한다 — 일선은 최소 기준으로 쓰지 않는다.
    have = all(g(k) is not None for k in ("ge", "majorBase", "major", "total"))
    ok = (not partial and have
          and blank0("geRequired") + blank0("geElective") == g("ge")
          and blank0("majorRequired") + blank0("majorElective") + blank0("majorOther") == g("majorBase")
          and g("majorBase") + blank0("advanced") == g("major"))
    out = {"name": _clean(label), "dept": None, "variant": variant, "page": r["page"], "ok": ok}
    if ok and g("ge") + g("major") + blank0("free") != g("total"):
        out["sumMismatch"] = True
    for k in ("geRequired", "geElective", "ge", "majorRequired", "majorElective", "majorOther", "majorBase", "advanced", "major",
              "free", "total", "minorRequired", "minorOther", "minorElective", "minor"):
        if k in v:
            out[k] = v[k]
    if partial:
        out["partial"] = True
    if note and not variant and not partial:
        out["note"] = note
    return out


# ── 문서 전체 ───────────────────────────────────────────────

def split_years(folder: Path) -> dict[int, list[int]]:
    """쪽 번호를 입학년도별로 — '(2023학년도 입학자용)' 이 나온 쪽부터 다음 표 앞까지."""
    pages = sorted(int(p.stem) for p in folder.glob("*.xml"))
    starts: dict[int, int] = {}
    for p in pages:
        head = "".join("".join(c[3] for c in ln) for ln in page_lines((folder / f"{p}.xml").read_text(encoding="utf-8"))[:6])
        m = YEAR.search(head.replace(" ", ""))
        if m:
            starts[p] = int(m.group(1))
    out: dict[int, list[int]] = {}
    cur = None
    for p in pages:
        if p in starts:
            cur = starts[p]
        if cur is not None:
            out.setdefault(cur, []).append(p)
    return out


def parse_folder(folder: Path, only: Optional[set[int]] = None) -> tuple[dict[int, list[dict]], list[dict]]:
    years, diags = {}, []
    for year, pages in sorted(split_years(folder).items()):
        if only and year not in only:
            continue
        rows, diag = parse_year([(p, (folder / f"{p}.xml").read_text(encoding="utf-8")) for p in pages], year)
        diag["pages"] = f"{pages[0]}~{pages[-1]}"
        years[year] = rows
        diags.append(diag)
    return years, diags


def build(current: Path, y2024: Optional[Path], out: Path, source: dict) -> dict:
    years, diags = parse_folder(current)
    if y2024 is not None:
        extra, d2 = parse_folder(y2024, only={2024})
        years.update(extra)
        diags += [dict(d, source="2024 개정본") for d in d2]
    years = {y: rows for y, rows in years.items() if rows and sum(r["ok"] for r in rows) >= len(rows) * 0.9}   # 2006 은 열 모양이 달라 뺀다
    doc = {
        "id": "jnu:credits", "university": "전남대학교", "builtAt": date.today().isoformat(), "source": source,
        # 파일을 줄이려고 기본값(dept·variant 없음, ok=true)은 적지 않는다 — credits.py 가 .get 으로 읽는다
        "years": {str(y): [{k: v for k, v in r.items() if k != "page" and v is not None and not (k == "ok" and v)} for r in rows]
                  for y, rows in sorted(years.items())},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).replace('},{"name"', '},\n{"name"'), encoding="utf-8")
    return {"years": sorted(years), "diags": sorted(diags, key=lambda d: d["year"])}


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        print(__doc__)
        return 2
    if a[0] == "fetch":
        n = fetch_pages(a[1], int(a[2]), Path(a[3]), int(a[4]) if len(a) > 4 else 0)
        print(f"받음: {n}쪽 → {a[3]}")
        return 0
    if a[0] == "show":
        xml = (Path(a[1]) / f"{a[2]}.xml").read_text(encoding="utf-8")
        for ln in page_lines(xml):
            print(f"y={ln[0][1]:7.1f}  " + "  |  ".join(f"{t['x']:5.0f}:{t['text']}" for t in tokens(ln)))
        return 0
    if a[0] == "build":
        from . import config as C
        cur = Path(a[1])
        y24 = Path(a[a.index("--y2024") + 1]) if "--y2024" in a else None
        out = Path(a[a.index("--out") + 1]) if "--out" in a else C.BUNDLED_CREDITS
        res = build(cur, y24, out, {
            "docName": "전남대학교 교학규정 [별표 1] 학과(부)·융합전공별 졸업소요학점 구성표",
            "url": "https://www.law.go.kr/학칙공단/전남대학교교학규정",
            "revision": "현행 제2225호(2026. 7. 1. 시행, 별표 1 개정 2026. 2. 1.) · 2024학년도 입학자용은 제2006호(2024. 2. 1.)",
            "checkedAt": date.today().isoformat(),
        })
        for d in res["diags"]:
            print(f"  {d['year']}  쪽 {d.get('pages', ''):<8} 열 {d['columns']:<3} 줄 {d.get('rows', 0):<4} 검산 통과 {d.get('ok', 0):<4} "
                  f"(전체 합만 안 맞음 {d.get('mismatch', 0)}) 1학년만 {d.get('partial', 0)}  {d.get('error', '')}"
                  f"{'' if d['year'] in res['years'] else '  → 뺌'}")
        print(f"→ {out}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
