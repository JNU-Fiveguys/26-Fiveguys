"""홈페이지 주소 하나 → 그 사이트의 학사 공지 게시판 찾기 (원천 ③·④). K2Web Wizard 공통 구조.

전남대 단과대학·학부 홈페이지는 거의 모두 같은 CMS(K2Web Wizard)다 (2026-11-25 실측: 홈페이지 128곳 중 125곳.
나머지 3곳 — 의과대학·자율전공학부(1년)·건축디자인학과 — 은 sources/discover.py 가 다른 수집기로 보낸다).
  1. 첫 화면(/<site>/index.do)의 메뉴에서 '공지' 가 들어간 링크(/<site>/<메뉴번호>/subview.do)를 고른다.
     '학사공지' > '학부공지·학과공지·공지사항(학부)' > '공지사항' 순.
     **윗메뉴를 같이 본다** — 같은 '공지사항' 이라도 '대학원 > 공지사항'·'실험실 > ○○실험실 > 공지사항'·'학생활동 > 공지사항' 은
     학부 공지가 아니다(2026-11-25: 전자공학과·소프트웨어공학과·기계설계공학과 등이 대학원·실험실 게시판을 읽고 있었다).
  2. 그 메뉴 화면은 게시판을 서버에서 그려 넣어 /bbs/<site>/<게시판번호>/ 가 한 종류만 나온다 → 게시판 번호.
     게시판의 최신 글이 1년 넘게 오래됐으면 다음 후보를 더 보고 가장 새 글이 있는 게시판을 쓴다.
     메뉴에서 못 찾으면 첫 화면의 '더보기'(/bbs/<site>/<번호>/artclList.do) 중 첫째를 쓴다.
  3. 게시판 목록(artclList.do)의 말머리 탭 `jf_searchArtcl('bbsOpenWrdSeq', '236')` 중 '학사' 가 있으면 그것만 본다.
     단, 그 말머리의 최신 글이 게시판 전체보다 반년 넘게 뒤처지면(안 쓰는 말머리 — 경영학부 '학사일반' 최신 글 2024-03)
     말머리를 쓰지 않고 게시판 전체에서 제목으로 학사 글을 거른다(k2web.select → is_academic).
요청은 보통 3~4번(첫 화면 · 메뉴 화면 · 게시판 목록 · 말머리 목록), 후보를 더 볼 때 최대 9번. 찾은 게시판은 7일간 다시 쓴다.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Optional
from urllib.parse import urljoin, urlparse

from .. import config as C
from .base import FormatChanged, Http

_MENU = re.compile(r"/([\w-]+)/(\d+)/subview\.do")
_BOARD = re.compile(r"/bbs/([\w-]+)/(\d+)/")
_TAB = re.compile(r"jf_searchArtcl\(\s*'(bbsOpenWrdSeq|bbsClSeq)'\s*,\s*'(\d+)'\s*\)[^>]*>\s*([^<]{1,20}?)\s*<")
_EXCLUDE = re.compile(r"대학원|학생회|사업|BK|취업|입학|채용|장학|행사|세미나|뉴스|언론|보도|동문|연구실|자료실|갤러리|국제")
# 윗메뉴가 이것이면 학부 공지가 아니다
_PATH_EXCLUDE = re.compile(r"대학원|석사|박사|실험실|연구실|랩|Lab|동문|학생회|학생활동|동아리|사업단|BK|취업|입학|자료실", re.I)
_LIST_DATE = re.compile(r"td-date[^>]*>\s*(\d{4})[.\-](\d{2})[.\-](\d{2})")
MAX_CANDIDATES = 4


def _score(text: str, path: tuple[str, ...] = ()) -> Optional[int]:
    t = re.sub(r"\s+", "", text)
    # '인공지능' 에도 '공지' 가 들어 있다 ('인공지능학부' 메뉴를 공지로 오인하지 않게)
    if not re.search(r"(?<!인)공지", t) or len(t) > 16 or _EXCLUDE.search(t):
        return None
    if any(_PATH_EXCLUDE.search(p) for p in path):
        return None
    if "학사" in t:
        return 30
    if re.search(r"학부|학과|학생", t):
        return 20
    if any("학사" in p for p in path):          # '학사 > 공지사항'
        return 25
    if t in ("공지사항", "공지"):
        return 10
    return 5


def _menu_path(a) -> tuple[str, ...]:
    """링크의 윗메뉴 이름들 (가까운 것부터). K2Web 메뉴는 li > ul > li 로 겹쳐 있고 li 의 첫 링크가 그 메뉴 이름이다."""
    out = []
    cur = a
    while cur is not None and getattr(cur, "name", None) != "body":
        cur = cur.parent
        if cur is not None and cur.name == "li":
            first = cur.find("a")
            if first is not None and first is not a:
                out.append(re.sub(r"\s+", "", first.get_text(" ", strip=True))[:20])
    return tuple(out)


def menu_candidates(html: str, base: str) -> list[tuple[int, int, str, str]]:
    """첫 화면 → [(점수, 메뉴 순서, 링크 글, 메뉴 주소)] 점수 높은 순."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    host = urlparse(base).netloc
    out, seen = [], set()
    for i, a in enumerate(soup.select("a[href]")):
        url = urljoin(base, a["href"])
        if urlparse(url).netloc != host or not _MENU.search(url):
            continue
        s = _score(a.get_text(" ", strip=True), _menu_path(a))
        if s is None or url in seen:
            continue
        seen.add(url)
        out.append((s, i, a.get_text(" ", strip=True), url))
    return sorted(out, key=lambda x: (-x[0], x[1]))


def board_ref(html: str) -> Optional[tuple[str, str]]:
    """메뉴 화면 → (site, 게시판 번호). 여러 개면 가장 많이 나온 것."""
    refs = Counter(_BOARD.findall(html))
    return refs.most_common(1)[0][0] if refs else None


def more_links(html: str) -> list[tuple[str, str]]:
    """첫 화면의 '더보기' 게시판 (site, 번호) — 메뉴에서 못 찾았을 때."""
    return list(dict.fromkeys(re.findall(r"/bbs/([\w-]+)/(\d+)/artclList\.do", html)))


def categories(html: str) -> list[dict]:
    """게시판 목록 → 말머리 탭 [{param, value, label}]."""
    return [{"param": p, "value": v, "label": re.sub(r"\s+", " ", lab).strip()} for p, v, lab in _TAB.findall(html)]


def pick_category(tabs: list[dict]) -> Optional[dict]:
    exact = [t for t in tabs if t["label"] == "학사"]
    loose = [t for t in tabs if "학사" in t["label"] and not re.search(r"대학원|석사|박사", t["label"])]
    return (exact or loose or [None])[0]


def newest_post(list_html: str) -> Optional[str]:
    """게시판 목록 화면의 가장 최근 게시일(YYYY-MM-DD). 고정 공지가 섞여 있어 최댓값을 쓴다."""
    dates = [f"{y}-{m}-{d}" for y, m, d in _LIST_DATE.findall(list_html)]
    return max(dates) if dates else None


def _days_old(day: Optional[str], today: date) -> int:
    try:
        return (today - date.fromisoformat(day)).days if day else 10 ** 6
    except ValueError:
        return 10 ** 6


def is_k2web(html: str) -> bool:
    return bool(_MENU.search(html) or re.search(r"/bbs/[\w-]+/\d+/artclList\.do", html))


def discover(homepage: str, http: Http, today: Optional[date] = None, first=None) -> dict:
    """홈페이지 → {kind, base, site, board, boardLabel, boardUrl, category, categoryParam, categoryLabel, discoveredAt}.
    first = 이미 받아 둔 첫 화면 응답(sources/discover.py 가 사이트 종류를 가릴 때 받은 것) — 두 번 받지 않는다."""
    today = today or date.today()
    r = first if first is not None else http.get(homepage)
    base = f"{urlparse(r.url).scheme}://{urlparse(r.url).netloc}"

    def look(site: str, board: str) -> tuple[str, str]:
        url = f"{base}/bbs/{site}/{board}/artclList.do"
        return url, http.get(url).text

    # 후보를 점수 순으로 보다가 최근 글이 있는 게시판을 만나면 그것을 쓴다. 전부 오래됐으면 그중 가장 새 글이 있는 곳
    tried: list[tuple[int, str, tuple[str, str], str, str]] = []        # (며칠 전, 이름, (site, board), 목록 주소, 목록 화면)
    seen_refs: set[tuple[str, str]] = set()
    for _s, _i, text, url in menu_candidates(r.text, r.url)[:MAX_CANDIDATES]:
        ref = board_ref(http.get(url).text)
        if not ref or ref in seen_refs:
            continue
        seen_refs.add(ref)
        list_url, html = look(*ref)
        age = _days_old(newest_post(html), today)
        tried.append((age, text, ref, list_url, html))
        if age <= C.BOARD_STALE_DAYS:
            break
    if not tried:
        more = more_links(r.text)
        if not more:
            raise FormatChanged(f"{base} 에서 공지 게시판을 찾지 못했습니다 — 주소를 직접 지정해 주세요")
        list_url, html = look(*more[0])
        tried.append((_days_old(newest_post(html), today), "첫 화면 공지", more[0], list_url, html))
    age, label, (site, board), list_url, html = min(tried, key=lambda t: t[0]) if tried[-1][0] > C.BOARD_STALE_DAYS else tried[-1]

    cat = pick_category(categories(html))
    if cat:                                        # 말머리 '학사' 가 살아 있는지 — 최신 글이 게시판 전체보다 한참 뒤처지면 쓰지 않는다
        cat_html = http.get(f"{list_url}?{cat['param']}={cat['value']}").text
        cat_new, all_new = newest_post(cat_html), newest_post(html)
        if all_new and (not cat_new or (date.fromisoformat(all_new) - date.fromisoformat(cat_new))
                        > timedelta(days=C.CATEGORY_STALE_DAYS)):
            cat = None
    return {
        "kind": "k2web", "base": base, "site": site, "board": board, "boardLabel": label, "boardUrl": list_url,
        "category": cat["value"] if cat else None, "categoryParam": cat["param"] if cat else None,
        "categoryLabel": cat["label"] if cat else None,
        "discoveredAt": datetime.now().isoformat(timespec="seconds"),
    }
