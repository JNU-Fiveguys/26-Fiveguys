"""coursemos 게시판 — 교육혁신본부 사이트(ile.jnu.ac.kr)의 '학부 공지사항' = 자율전공학부(1년) 공지 (2026-11-25 실측).

대표 홈페이지 '대학·학부(과)' 안내가 자율전공학부(1년)의 홈페이지로 이 사이트를 가리킨다. K2Web 이 아니다.
  목록  GET <base><path>?p=N → ul[data-role=table] li.tbody → span.title a[href=<path>/view/<번호>] · time[datetime]
        li.tbody.notice = 상단 고정. 제목에 '[학사]' 말머리를 직접 단다 → is_academic 이 말머리로 고른다
  상세  GET <path>/view/<번호> → <title> '제목 - 전남대학교 교육혁신본부' · time[datetime] · article(본문) · a[href*=/attachment/download]
(F11_Scholarship_agent/scholarship/sources/coursemos.py 와 같은 구조 — F1 은 자기 Post·Http 를 쓰므로 따로 둔다.)
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional
from urllib.parse import urljoin, urlparse

from .base import FormatChanged, Http, Post, finish, recent
from .jnu_board import is_academic

_NOTICE = re.compile(r"""href=["']([^"']*?(/[a-z]{2}/[\w/-]*?notice))["'][^>]*>\s*([^<]{1,20}?)\s*<""")


def _ymd(text: Optional[str]) -> Optional[str]:
    m = re.search(r"(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})", text or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def discover(first, http: Http) -> Optional[dict]:
    """첫 화면의 '…/notice' 링크 중 '학부 공지' > '공지사항'. 목록이 coursemos 모양(ul[data-role=table])이어야 한다."""
    links = [(path, label) for _u, path, label in _NOTICE.findall(first.text) if "공지" in label]
    if not links:
        return None
    links.sort(key=lambda x: (0 if re.search(r"학부|학과|학사", x[1]) else 1))
    base = f"{urlparse(first.url).scheme}://{urlparse(first.url).netloc}"
    for path, label in dict.fromkeys(links):
        if http.soup(f"{base}{path}").select_one("ul[data-role=table]") is not None:
            return {"kind": "coursemos", "base": base, "path": path, "boardLabel": re.sub(r"\s+", " ", label),
                    "boardUrl": f"{base}{path}", "category": None, "categoryParam": None, "categoryLabel": None,
                    "discoveredAt": datetime.now().isoformat(timespec="seconds")}
        break                                    # 첫 후보만 확인한다 (요청을 늘리지 않는다)
    return None


def list_posts(cfg: dict, http: Http, pages: int) -> list[Post]:
    posts: dict[str, Post] = {}
    path = cfg["path"]
    for page in range(1, pages + 1):
        soup = http.soup(f"{cfg['base']}{path}?p={page}")
        if page == 1 and not soup.select_one("ul[data-role=table]"):
            raise FormatChanged(f"게시판 목록(ul[data-role=table])을 찾지 못했습니다: {path}")
        found = 0
        for li in soup.select("ul[data-role=table] li.tbody"):
            a = li.select_one("span.title a[href]") or li.select_one("a[href*='/view/']")
            m = re.search(r"/view/(\d+)", a["href"]) if a else None
            if not m:
                continue
            t = li.select_one("time[datetime]")
            w = li.select_one("span.name")
            posts.setdefault(m.group(1), Post(
                post_id=m.group(1), title=re.sub(r"\s+", " ", a.get_text(" ", strip=True)),
                url=urljoin(cfg["base"], re.sub(r"\?.*$", "", a["href"])),
                posted_at=_ymd(t.get("datetime") if t else li.get_text(" ", strip=True)),
                writer=w.get_text(" ", strip=True) if w else None, pinned="notice" in (li.get("class") or [])))
            found += 1
        if found == 0:
            break
    return list(posts.values())


def fetch_detail(post: Post, http: Http, cfg: Optional[dict] = None) -> Post:
    soup = http.soup(post.url)
    body = soup.select_one("article") or soup.select_one(".content")
    if soup.title:
        t = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True)).rsplit(" - ", 1)[0].strip()
        if t and t not in ("공지사항", "학부 공지사항", "공지", "게시판"):
            post.title = t
    tm = soup.select_one("time[datetime]")
    post.posted_at = _ymd(tm.get("datetime") if tm else None) or post.posted_at
    post.attachments = [{"name": a.get_text(" ", strip=True) or "첨부", "url": urljoin(post.url, a["href"])}
                        for a in soup.select("a[href*='/attachment/download']")]
    return finish(post, body)


def select(posts: list[Post], cfg: Optional[dict] = None) -> list[Post]:
    return [p for p in recent(posts) if is_academic(p.title, None)]
