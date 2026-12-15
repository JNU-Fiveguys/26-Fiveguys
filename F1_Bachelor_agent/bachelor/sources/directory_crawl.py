"""단과대학·학부(과) 홈페이지 목록 수집 — 전남대 대표 홈페이지의 '대학·학부' 안내 (2026-09-29 실측).

  www.jnu.ac.kr 첫 화면
    · 아래쪽 '대학 / 대학원 › 대학·학부' 링크 모음: 단과대학 이름 → 홈페이지 (https://cvg.jnu.ac.kr/ …)
    · 메뉴 '대학·대학원 › 대학·학부(과)': 단과대학마다 /MainUniversity/University/Uni_<이름> 안내 페이지
  단과대학 안내 페이지 (/MainUniversity/University/Uni_Convergence …)
    <table><caption>학부(과)</caption> 대학 | 학부(과) | 전화번호 | 홈페이지('홈페이지 바로가기' 링크)
요청은 단과대학 수 + 1번(약 20번, 1.5초 간격). 결과는 directory/homepages.json — 저장소에 넣어 둔다.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable
from urllib.parse import urljoin

from .base import FormatChanged, Http

MAIN = "https://www.jnu.ac.kr/"
_UNI = re.compile(r"/MainUniversity/University/Uni_\w+$")
_ROOT_HOST = re.compile(r"^https?://[\w.-]+\.jnu\.ac\.kr", re.I)


def _root(url: str) -> str:
    """'http://aisw.jnu.ac.kr/' → 'https://aisw.jnu.ac.kr' (학교 하위 사이트는 모두 https 로 넘어간다)."""
    m = _ROOT_HOST.match(url.strip())
    return re.sub(r"^http://", "https://", m.group(0).lower()) if m else url.strip()


def parse_main(html: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """첫 화면 → ({단과대학 이름: 홈페이지}, [(단과대학 이름, 안내 페이지 주소)])."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    homes: dict[str, str] = {}
    box = soup.select_one("#site_link_01_con") or soup
    for a in box.select("a[href]"):
        name, href = a.get_text(" ", strip=True), a["href"]
        if _ROOT_HOST.match(href) and re.search(r"(대학|학부)(\(\d+년\))?$", name) and "대학원" not in name:
            homes.setdefault(name, _root(href))
    pages: list[tuple[str, str]] = []
    seen = set()
    for a in soup.select("a[href]"):
        href, name = a["href"], a.get_text(" ", strip=True)
        if _UNI.search(href) and not href.endswith("Uni_Total") and re.search(r"(대학|학부)(\(\w+\))?$", name):
            if href not in seen:
                seen.add(href)
                pages.append((name, urljoin(MAIN, href)))
    return homes, pages


def parse_college_page(html: str) -> tuple[str | None, list[dict]]:
    """단과대학 안내 페이지 → (단과대학 홈페이지, [{name, homepage}]). '학부(과)' 표를 읽는다."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    table = None
    for t in soup.select("table"):
        cap = t.select_one("caption")
        heads = [th.get_text(strip=True) for th in t.select("thead th")]
        if (cap and "학부" in cap.get_text()) or "학부(과)" in heads:
            table = t
            break
    if table is None:
        return None, []
    heads = [th.get_text(strip=True) for th in table.select("thead th")]
    depts: list[dict] = []
    for tr in table.select("tbody tr"):
        tds = tr.select("td")
        # 첫 행은 '대학' 칸(rowspan)이 앞에 붙어 칸이 하나 더 많다
        if len(tds) == len(heads):
            tds = tds[1:]
        if not tds:
            continue
        name = tds[0].get_text(" ", strip=True)
        link = next((a["href"] for a in tr.select("a[href]") if _ROOT_HOST.match(a["href"])), None)
        if name:
            depts.append({"name": name, "homepage": _root(link) if link else None})
    college_home = next((_root(a["href"]) for a in soup.select("#content a[href], .content a[href]")
                         if _ROOT_HOST.match(a["href"]) and a.get_text(strip=True).startswith("http")), None)
    return college_home, depts


def _key(s: str) -> str:
    return re.sub(r"\(.*?\)|[\s·・.]+", "", s or "")


def _host(url: str) -> str:
    m = re.match(r"^https?://([\w.-]+)", url or "")
    return m.group(1).lower() if m else ""


def _alive(homepage: str, http: Http) -> bool:
    """운영 중인 학과 사이트인가 — 메뉴(…/<번호>/subview.do)가 몇 개는 있거나 다른 종류의 게시판 링크가 있다."""
    try:
        html = http.get(homepage).text
    except Exception:                                # noqa: BLE001
        return False
    return len(set(re.findall(r"/[\w-]+/\d+/subview\.do", html))) >= 3 \
        or bool(re.search(r"bo_table=|/board/\?board=|/notice[\"'/?]", html))


def supplement(colleges: list[dict], http: Http, log: Callable[[str], None] = print) -> int:
    """대표 홈페이지 안내 표에 홈페이지 칸이 비어 있는 학부(과)를 **단과대학 홈페이지**에서 찾아 채운다 (2026-11-25).

    안내 표 122곳 중 5곳(문헌정보학과·해양토목공학과·일본학전공·중국학전공·전자상거래전공)은 '홈페이지 바로가기' 가 없다.
    단과대학 홈페이지에는 있다 — (가) 학과 이름 링크가 바로 그 학과 사이트로 가거나(문화사회과학대학 '· 일본학전공' → japan.jnu.ac.kr)
    (나) 학과 소개 화면에 '홈페이지 바로가기' 가 있다(사회과학대학 문헌정보학과 → list.jnu.ac.kr).
    (가)의 링크 중 안내 표에 아예 없는 학부·전공(국제학부·영어학전공 …)도 덧붙인다 — 프로필의 학과 이름과 맞출 후보가 는다.
    요청은 빈 칸이 있는 단과대학마다 1번 + 소개 화면마다 1번. 반환 = 채운 수.
    """
    from bs4 import BeautifulSoup
    filled = 0
    for c in colleges:
        depts = c.get("departments", [])
        missing = [d for d in depts if not d.get("homepage")]
        if not c.get("homepage") or not missing:
            continue
        try:
            first = http.get(c["homepage"])
        except Exception as e:                       # noqa: BLE001 — 보충은 실패해도 목록 수집은 계속한다
            log(f"  {c['name']}: 단과대학 홈페이지를 열지 못해 빈 칸을 못 채웠습니다 ({e})")
            continue
        here = _host(first.url)
        links = []
        for a in BeautifulSoup(first.text, "lxml").select("a[href]"):
            t = _key(a.get_text(" ", strip=True))
            if t and len(t) <= 20:
                links.append((t, urljoin(first.url, a["href"])))
        for d in missing:
            want = _key(d["name"])
            site = next((u for t, u in links if t == want and _host(u) != here and _ROOT_HOST.match(u)), None)
            if not site:
                intro = next((u for t, u in links if t == want and _host(u) == here), None)
                if intro:
                    try:
                        page = BeautifulSoup(http.get(intro).text, "lxml")
                    except Exception:                # noqa: BLE001
                        page = None
                    box = (page.select_one("#contents, .contents, #content, main, article") or page) if page else None
                    for a in (box.select("a[href]") if box else []):
                        if _ROOT_HOST.match(a["href"]) and _host(a["href"]) != here \
                                and re.search(r"홈페이지|바로가기|https?://", a.get_text(" ", strip=True)):
                            site = a["href"]
                            break
            if site and not _alive(_root(site), http):
                # 링크는 있는데 사이트가 닫혀 있다(2026-11-25 해양토목공학과 oce.jnu.ac.kr — '관리모드' 화면뿐). 넣으면 날마다 '형식 변경'으로 실패한다
                log(f"  {c['name']} › {d['name']}: {_root(site)} 는 운영하지 않는 사이트라 넣지 않았습니다")
                d["closed"] = _root(site)
                site = None
            if site:
                d["homepage"], d["via"] = _root(site), "college-site"
                filled += 1
                log(f"  {c['name']} › {d['name']}: {d['homepage']} (단과대학 홈페이지에서 찾음)")
        known = {_key(d["name"]) for d in depts}
        for t, u in links:
            if (t not in known and len(t) >= 4 and re.search(r"(학과|학부|전공)$", t) and "대학원" not in t and _host(u) != here
                    and _ROOT_HOST.match(u) and not re.match(r"^https?://(?:www|portal|admission)\.", u)):
                known.add(t)
                depts.append({"name": t, "homepage": _root(u), "via": "college-site"})
    return filled


def crawl(http: Http, log: Callable[[str], None] = print) -> dict:
    homes, pages = parse_main(http.get(MAIN).text)
    if not pages:
        raise FormatChanged("대표 홈페이지에서 단과대학 안내 페이지를 찾지 못했습니다")
    colleges = []
    for name, url in pages:
        college_home, depts = parse_college_page(http.get(url).text)
        base = re.sub(r"\(.*?\)$", "", name)
        # 표 첫 칸에 단과대학 자체(소개 영상 링크 등)가 섞여 나오는 곳이 있다 — '○○대학…' 행은 뺀다
        if base.endswith("대학"):
            depts = [x for x in depts if not x["name"].startswith(base)]
        home = homes.get(name) or homes.get(base) or next((v for k, v in homes.items() if k.startswith(base)), None)
        colleges.append({"name": name, "homepage": home or college_home, "page": url, "departments": depts})
        log(f"  {name}: 홈페이지 {home or college_home or '없음'} · 학부(과) {len(depts)}")
    supplement(colleges, http, log)
    return {"updatedAt": datetime.now().isoformat(timespec="seconds"), "source": MAIN, "colleges": colleges}
