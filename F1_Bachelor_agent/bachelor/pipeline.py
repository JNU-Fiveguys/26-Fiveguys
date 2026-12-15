"""수집 한 번 — 원천마다 받기 → 추출 → 등록, 결과를 sources 표에 기록 (F1-R01~R06).

- 원천은 서로 독립이다. 하나가 실패해도 나머지는 진행하고, 실패한 원천만 빨갛게 보인다 (F1-S12, 9절).
- 중복 실행 방지: 도는 동안 state/sync.lock(pid). 대시보드 버튼·예약 작업·수동 실행이 겹치면 뒤의 것이 exit 3.
- 끝나면 state/sync.last.json 에 결과를 남긴다 (대시보드가 예약 실행의 결과도 볼 수 있게).
- DB 트랜잭션은 원천·글 단위로 짧게 잡는다 — 수집 중에도 대시보드가 읽고 쓸 수 있어야 한다.

원천 4곳: ① 학교 학사일정 표 ② 학교 공지 › 학사안내 ③ 내 단과대학 공지 ④ 내 학부 공지 (③·④ 는 프로필 소속으로 찾는다)
종료 코드: 0 전부 성공 · 1 일부 원천 실패 · 3 다른 실행이 진행 중 · 4 전부 실패
(프로필에 소속이 없어 ③·④ 를 건너뛴 것은 실패로 세지 않는다)
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from typing import Optional

from . import config as C
from . import extract, homepages, llm, store
from .classify import classify_audience
from .models import Audience
from .profile import load_local_profile
from .register import add_notification, register, retire_source_items, settle_placeholders, snapshot_window
from .sources import BOARD_KINDS, calendar_table, discover, xmboard
from .sources.base import FormatChanged, Http, NeedsProfile, NotListed, SameAsDept, SourceError
from .textutil import parse_board_url, short_hash


# ── 잠금 (F6_Eclass_agent/eclass/runs.py 와 같은 방식) ─────────────────

pid_alive = C.pid_alive          # C0 osenv (Windows tasklist · 그 외 os.kill)


def read_lock() -> dict:
    try:
        info = json.loads(C.LOCK_FILE.read_text(encoding="utf-8"))
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def acquire_lock(args: list[str], by: str = "manual") -> bool:
    C.STATE_DIR.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        try:
            fd = os.open(C.LOCK_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            info = read_lock()
            pid = info.get("pid")
            if isinstance(pid, int) and pid_alive(pid):
                print(f"이미 수집 중입니다 (pid {pid}, {info.get('started_at', '?')} 시작) — 이번 실행은 건너뜁니다.")
                return False
            if not info:
                time.sleep(1)
            C.LOCK_FILE.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "started_at": datetime.now().isoformat(timespec="seconds"), "args": args,
                       "by": by}, f)
        return True
    return False


def release_lock(exit_code: int, results: dict) -> None:
    info = read_lock()
    if info.get("pid") != os.getpid():
        return
    C.LAST_RUN_FILE.write_text(json.dumps({**info, "finished_at": datetime.now().isoformat(timespec="seconds"),
                                           "exit_code": exit_code, "sources": results}, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    C.LOCK_FILE.unlink(missing_ok=True)


# ── 첨부·이미지 글자 ─────────────────────────────────────────
# 공지의 일정은 본문이 아니라 붙임 공고문(PDF·HWP)이나 본문에 붙인 이미지 안에 있을 때가 많다.
#   첨부      PDF 는 pypdf, HWP·HWPX·DOCX 는 F11 의 읽기 모듈(scholarship.attachments — F12 도 같은 것을 쓴다). 서식·지침·명단은 건너뛴다
#   이미지    OS 내장 OCR (C0 osenv.ocr — Windows.Media.Ocr · macOS Vision, 모델을 묶지 않는다). 본문·첨부에서 날짜를 못 찾았을 때만
# OCR 로 읽은 날짜는 요일이 달력과 맞을 때만 자동 등록한다(extract.OCR_CAP) — 나머지는 날짜가 채워진 '확인 필요'.

_SKIP_ATTACH = re.compile(r"양식|서식|신청서|동의서|확인서|지침|규정|내규|명단|매뉴얼|메뉴얼|설명서|현황|환산|목록|요람|포스터")
_WANT_ATTACH = re.compile(r"안내|공고|계획|일정|요강|알림")
_DOC_EXT = (".pdf", ".hwp", ".hwpx", ".docx")
_IMG_EXT = (".jpg", ".jpeg", ".png", ".gif", ".bmp")


def _f11_attachments():
    """F11 의 첨부 읽기 모듈 — HWP·HWPX·DOCX 와 OCR 글자 다듬기. 없으면(단독 실행) None → PDF 만 읽는다."""
    d = str(C.F11_AGENT_DIR)
    if d not in sys.path:
        sys.path.append(d)
    try:
        from scholarship import attachments        # type: ignore[import-not-found]
        return attachments
    except Exception:                               # noqa: BLE001
        return None


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:20])
    except Exception:
        return ""


def _ext(name: str, url: str = "") -> str:
    for s in (name or "", url or ""):
        m = re.search(r"\.(pdf|hwpx|hwp|docx|jpg|jpeg|png|gif|bmp)(?:$|[?#\s)])", s.lower())
        if m:
            return "." + m.group(1)
    return ""


def ocr_engine():
    """이 컴퓨터에서 한국어 OCR 을 쓸 수 있으면 osenv.ocr 모듈, 아니면 None — 수집 한 번에 한 번 부른다."""
    try:
        from osenv import ocr                       # C0 — config 가 C0 폴더를 sys.path 에 붙여 둔다
        st = ocr.available()
    except Exception:                               # noqa: BLE001
        return None
    return ocr if st.get("ok") and st.get("korean") else None


def attachment_texts(post, http: Http) -> list[tuple[str, str]]:
    """붙임 공고문의 글자 [(origin 'attachment', 글자)] — 이름이 공고문 같은 것부터 MAX_ATTACH_READ 개."""
    docs = [a for a in post.attachments if _ext(a["name"], a["url"]) in _DOC_EXT and not _SKIP_ATTACH.search(a["name"])]
    docs.sort(key=lambda a: 0 if _WANT_ATTACH.search(a["name"]) else 1)
    f11 = _f11_attachments()
    out: list[tuple[str, str]] = []
    for a in docs[:C.MAX_ATTACH_READ]:
        ext = _ext(a["name"], a["url"])
        data = http.download(a["url"])
        if not data:
            continue
        text = _pdf_text(data) if ext == ".pdf" else ((f11.read_text(data, ext) if f11 else "") or "")
        if text.strip():
            out.append(("attachment", text))
    return out


def ocr_texts(post, http: Http, ocr) -> list[tuple[str, str]]:
    """본문 이미지(+ 이미지 첨부)를 OCR 한 글자 [(origin 'ocr', 글자)]."""
    if ocr is None:
        return []
    urls = list(post.images) + [a["url"] for a in post.attachments if _ext(a["name"], a["url"]) in _IMG_EXT]
    datas = []
    for u in urls[:C.MAX_OCR_IMAGES]:
        if u.startswith("data:"):
            head, _, b64 = u.partition(",")
            try:
                datas.append(base64.b64decode(b64) if head.startswith("data:image/") and ";base64" in head else None)
            except ValueError:
                datas.append(None)
        else:
            datas.append(http.download(u))
    if not any(datas):
        return []
    try:
        texts = ocr.image_texts(datas)
    except Exception:                               # noqa: BLE001 — OCR 이 죽어도 수집은 계속한다
        return []
    out = []
    for t in texts:
        if t and len(t.strip()) > 20:
            out.append(("ocr", _clean_ocr(t)))
    return out


_OCR_FIX = re.compile(r"신정(?=\s*(?:기간|기한|방법|서류|자격|마감|대상))")      # Windows OCR 이 '청' 을 '정' 으로 읽는 일이 잦다


def _clean_ocr(text: str) -> str:
    """OCR 글자 다듬기 — 장식·기호를 잘못 읽은 한 글자 줄을 버리고 흔한 오독만 고친다.
    F11 의 clean_ocr 처럼 이름표 줄과 다음 줄을 잇지는 않는다 — 표 이미지는 칸 단위로 읽혀 줄 순서가 섞이고,
    잘못 이은 이름표로 일정이 자동 등록되면 안 된다(F1 은 같은 줄에 이름표와 날짜가 있을 때만 읽는다)."""
    return "\n".join(ln.rstrip() for ln in _OCR_FIX.sub("신청", text or "").splitlines() if len(ln.strip()) > 1)


def read_post(post, cfg: dict, http: Http, ocr) -> tuple[list, list[tuple[str, str]]]:
    """공지 하나 → (일정 후보, 더 읽은 글자). 본문 → 붙임 공고문 → 이미지 OCR 순으로 필요한 만큼만 읽는다."""
    cands = extract.from_post(post, cfg)
    dated = any(c.start for c in cands)
    extra: list[tuple[str, str]] = []
    # 본문에 날짜가 있어도 이미지가 붙어 있거나 '붙임 참조' 라고 했으면 공고문에 일정이 더 있다 (운영 계획의 일정표 등)
    if post.attachments and (not dated or post.images or re.search(r"붙임|첨부|별첨", post.body or "")):
        extra += attachment_texts(post, http)
        if extra:
            cands = extract.from_post(post, cfg, extra=extra)
            dated = any(c.start for c in cands)
    if not dated and (post.images or any(_ext(a["name"], a["url"]) in _IMG_EXT for a in post.attachments)):
        more = ocr_texts(post, http, ocr)
        if more:
            extra += more
            cands = extract.from_post(post, cfg, extra=extra)
    return cands, extra


def run_table(cfg: dict, http: Http, dry_run: bool) -> dict:
    rows, meta = calendar_table.fetch(cfg, http)
    cands = extract.from_table(rows, cfg)
    print(f"  표 {meta['rows']}행 → 가져온 일정 {len(cands)}건 (최근 {C.TABLE_KEEP_MONTHS}개월부터)")
    if dry_run:
        for c in cands[:15]:
            print(f"    {c.start} {c.end or '':10} {c.type:12} {c.title}")
        return {"count": len(cands)}
    with store.connect() as con:
        stats = register(con, cfg["key"], cands, snapshot_since=snapshot_window())
        store.touch(con)
    return {"count": len(cands), **stats}


def run_board(cfg: dict, http: Http, dry_run: bool, pages: int, ocr=None) -> dict:
    mod = BOARD_KINDS[cfg["kind"]]
    posts = mod.list_posts(cfg, http, pages)
    picked = mod.select(posts, cfg)
    print(f"  글 {len(posts)}건 중 학사 글 {len(picked)}건")
    recent_cut = (date.today() - timedelta(days=C.RECHECK_DAYS)).isoformat()
    stats = {"count": 0, "new": 0, "changed": 0, "same": 0, "removed": 0, "posts": 0, "skipped": 0}
    rechecks = 0
    for p in picked:
        with store.connect() as con:
            known = con.execute("SELECT * FROM posts WHERE source_key = ? AND post_id = ?",
                                (cfg["key"], p.post_id)).fetchone()
        outdated = known is not None and known["version"] != C.EXTRACT_VERSION     # 추출 규칙이 바뀜 → 다시 읽는다
        if known and not outdated:
            recent = (known["posted_at"] or p.posted_at or "") >= recent_cut
            if not recent or rechecks >= C.RECHECK_MAX:
                stats["skipped"] += 1
                continue
            rechecks += 1
        mod.fetch_detail(p, http, cfg)
        h = short_hash(p.title, p.body, *(a["url"] for a in p.attachments), *(u[:200] for u in p.images), n=16)
        if known and not outdated and known["content_hash"] == h:
            stats["skipped"] += 1
            continue
        cands, extra = read_post(p, cfg, http, ocr)
        if llm.available():
            cands = llm.refine(p, "\n".join([p.body, *(t for _, t in extra)]), cands)
        flags = sorted({f for c in cands for f in c.flags} | ({"image_only"} if p.image_only else set())
                       | ({"ocr_read"} if any(o == "ocr" for o, _ in extra) else set()))
        print(f"    [{p.post_id}] {p.title[:50]} → {len(cands)}건" + (f" {flags}" if flags else ""))
        if dry_run:
            for c in cands:
                print(f"        {c.start} {c.start_time or ''} ~ {c.end or ''} {c.end_time or ''} {c.confidence} {c.title}")
            continue
        with store.connect() as con:
            st = register(con, cfg["key"], cands, post_id=p.post_id)
            con.execute(
                "INSERT INTO posts(source_key, post_id, title, url, posted_at, writer, content_hash, fetched_at, relevant, "
                "n_items, flags, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?) ON CONFLICT(source_key, post_id) "
                "DO UPDATE SET title = excluded.title, content_hash = excluded.content_hash, fetched_at = excluded.fetched_at, "
                "n_items = excluded.n_items, flags = excluded.flags, version = excluded.version",
                (cfg["key"], p.post_id, p.title, p.url, p.posted_at, p.writer, h, store.now_iso(), len(cands),
                 store.dumps(flags), C.EXTRACT_VERSION))
            store.touch(con)
        stats["posts"] += 1
        for k in ("new", "changed", "same", "removed"):
            stats[k] += st[k]
    with store.connect() as con:
        stats["count"] = con.execute(
            "SELECT COUNT(*) FROM items WHERE source_key = ? AND removed_at IS NULL", (cfg["key"],)).fetchone()[0]
    return stats


_BOARD_KEYS = ("kind", "base", "site", "board", "table", "path", "mn", "calendar", "boardLabel", "boardUrl", "category",
               "categoryParam", "categoryLabel", "discoveredAt", "via")
# 게시판 찾는 방법의 판 — 올리면 찾아 둔 게시판(7일 재사용)을 버리고 다시 찾는다.
#   2 (2026-11-25): 윗메뉴를 보고 대학원·실험실 공지를 거름 · 오래된 게시판·안 쓰는 말머리 피하기 · K2Web 이 아닌 사이트 3종
FINDER_VERSION = 2


def _identity(board: dict) -> str:
    """읽는 게시판이 바뀌었는지 가리는 키. K2Web 은 예전 형식 그대로 둔다 — 판을 올려도 같은 게시판이면 일정을 정리하지 않게."""
    if (board.get("kind") or "k2web") == "k2web":
        return f"{board['base']}|{board['site']}|{board['board']}|{board.get('category') or ''}"
    return discover.identity(board)


def _fresh(rt: dict, homepage: str) -> bool:
    """찾아 둔 게시판을 그대로 써도 되나 — 같은 홈페이지이고, 지금 판의 방법으로 7일 안에 찾은 것."""
    if (rt.get("via") != "auto" or rt.get("homepage") != homepage or not rt.get("boardUrl")
            or rt.get("finder") != FINDER_VERSION):
        return False
    try:
        return datetime.now() - datetime.fromisoformat(rt["discoveredAt"]) < timedelta(days=C.DISCOVERY_MAX_AGE_DAYS)
    except (KeyError, ValueError):
        return False


def _calendar_audience(title: str, college: Optional[str]) -> Audience:
    """의과대학 학사일정 달력의 대상 — 제목에 '의예과'·'의학과' 가 한쪽만 있으면 그 학과, 아니면 단과대학 전체."""
    has = [d for d in ("의예과", "의학과") if d in title.replace(" ", "")]
    if len(has) == 1:
        return Audience(departments=has)
    return Audience(colleges=[college]) if college else Audience()


def run_board_calendar(bcfg: dict, http: Http, dry_run: bool, college: Optional[str]) -> dict:
    """의과대학처럼 사이트에 자체 학사일정 달력이 있으면 그것도 읽는다 — 학교 학사일정 표와 같은 방식(행 하나 = 일정 하나)."""
    rows = xmboard.calendar_rows(bcfg, http)
    cands = extract.from_table(rows, {"url": xmboard.calendar_url(bcfg)})
    for c in cands:
        own = classify_audience(c.title)
        c.audience = own.merged(_calendar_audience(c.title, college)) if not (own.roles or []) else own
    print(f"  학사일정 달력 {len(rows)}행 → 가져온 일정 {len(cands)}건")
    if dry_run:
        for c in cands[-12:]:
            print(f"    {c.start} {c.end or '':10} {c.type:12} {c.title}")
        return {"new": 0, "changed": 0, "same": 0, "removed": 0}
    with store.connect() as con:
        st = register(con, bcfg["key"], cands, post_id="@calendar")
        store.touch(con)
    return st


def run_profile_board(cfg: dict, http: Http, dry_run: bool, pages: int, ocr=None) -> dict:
    """③ 내 단과대학 · ④ 내 학부 — 프로필(C2) 소속 → 홈페이지(homepages) → 학사 공지 게시판(sources.discover) → 그 사이트 종류의 수집기.

    사용자가 게시판 주소를 직접 지정했으면(user.overrideUrl) 그것을 쓴다. 읽는 게시판이 바뀌면(소속 변경 등)
    이전 게시판에서 온 항목을 정리한다 — 새 소속과 상관없는 공지가 남지 않게.
    """
    scope = cfg["scope"]
    profile = load_local_profile()
    res = homepages.resolve(scope, profile)
    override = (cfg.get("user") or {}).get("overrideUrl")
    rt = dict(cfg.get("runtime") or {})
    if override:
        parsed = parse_board_url(override)
        if not parsed:
            raise SourceError(f"직접 지정한 주소가 학과·단과대학 게시판 주소가 아닙니다: {override}")
        homepage = parsed["base"]
        board = {**parsed, "categoryLabel": "직접 지정한 말머리" if parsed.get("category") else None,
                 "boardLabel": "직접 지정", "boardUrl": override, "discoveredAt": store.now_iso(), "via": "manual"}
    else:
        if res["status"] == "needs_profile":
            raise NeedsProfile("설정 › 내 프로필에서 " + ("단과대학(학과)을" if scope == "college" else "학과를")
                               + " 고르면 그 홈페이지 공지를 받습니다")
        if res["status"] == "not_found":
            raise NotListed(f"'{res['target']}' 홈페이지를 학교 목록에서 찾지 못했습니다 — 게시판 주소를 직접 지정해 주세요")
        if res["status"] == "same_as_dept":
            # 단과대학 홈페이지가 곧 학부 홈페이지(또는 단과대학에 속하지 않는 학부) — ④ 가 읽는다. 예전에 ③ 으로 받아 둔 것은 정리한다
            if not dry_run and rt.get("identity"):
                with store.connect() as con:
                    n = retire_source_items(con, cfg["key"])
                    store.set_runtime(con, cfg["key"], {})
                    store.touch(con)
                print(f"  '내 학부 공지'와 같은 게시판이라 이 원천으로 받아 둔 일정 {n}건을 정리했습니다")
            raise SameAsDept(f"{res['target']} — 학부(과) 홈페이지({res['homepage']})의 게시판을 '내 학부 공지'가 읽습니다")
        homepage = res["homepage"]
        if _fresh(rt, homepage):
            board = {k: rt.get(k) for k in _BOARD_KEYS}
        else:
            print(f"  {res['target']} 홈페이지에서 학사 공지 게시판 찾는 중: {homepage}")
            board = {**discover.discover(homepage, http), "via": "auto"}
    board.setdefault("kind", "k2web")
    board["kind"] = board["kind"] or "k2web"
    identity = _identity(board)
    target = res["target"] or board["boardLabel"]
    print(f"  {target} → {board['boardUrl']} ({board['boardLabel']}"
          + (f" · 말머리 '{board['categoryLabel']}'" if board.get("category") else " · 말머리 없음 → 제목으로 학사 글만") + ")")
    if not dry_run:
        with store.connect() as con:
            if rt.get("identity") and rt["identity"] != identity:
                n = retire_source_items(con, cfg["key"])
                print(f"  읽는 게시판이 바뀌어 이전 게시판의 일정 {n}건을 정리했습니다")
            store.set_runtime(con, cfg["key"], {**board, "homepage": homepage, "target": target, "scope": scope,
                                                "identity": identity, "listedAs": res.get("listedAs"),
                                                "finder": FINDER_VERSION})
    # 이 게시판의 일정은 그 소속 학생 대상 — 프로필 소속이 바뀌면 '해당 없음'이 된다
    p = profile or {}
    audience: Optional[dict] = None
    if scope == "college" and p.get("college"):
        audience = {"colleges": [p["college"]]}
    elif scope == "dept" and p.get("department"):
        audience = {"departments": [p["department"]]}
    bcfg = {**cfg, **{k: board.get(k) for k in _BOARD_KEYS}, "audience": audience}
    stats = run_board(bcfg, http, dry_run, pages, ocr)
    if board["kind"] == "xmboard" and board.get("calendar"):
        st = run_board_calendar(bcfg, http, dry_run, p.get("college"))
        for k in ("new", "changed", "same", "removed"):
            stats[k] = stats.get(k, 0) + st[k]
        if not dry_run:
            with store.connect() as con:
                stats["count"] = con.execute(
                    "SELECT COUNT(*) FROM items WHERE source_key = ? AND removed_at IS NULL", (cfg["key"],)).fetchone()[0]
    return stats


def run(keys: Optional[list[str]] = None, pages: int = C.LIST_PAGES, dry_run: bool = False, by: str = "manual") -> int:
    """by = 누가 띄웠나 (button 대시보드 · manual 명령줄 · schedule/catchup/retry 예약) — sync.last.json 에 남는다."""
    C.ensure_dirs()
    args = sys.argv[1:]
    if not dry_run and not acquire_lock(args, by):
        return 3
    results: dict[str, dict] = {}
    code = 0
    prev_run: Optional[str] = None
    try:
        with store.connect() as con:
            rows = store.list_sources(con)
            if not dry_run:           # 이 시각 뒤에 처음 본 일정 = 이번 수집의 '신규' (대시보드 '신규 일정 N건')
                prev_run = store.get_meta(con, "last_run_started")
                store.set_meta(con, "last_run_started", store.now_iso())
        targets = [store.source_config(r) for r in rows
                   if (keys and r["key"] in keys) or (not keys and r["enabled"])]
        if keys and not targets:
            print(f"그런 원천이 없습니다: {keys}")
            return 1
        http = Http()
        ocr = ocr_engine()         # 이미지뿐인 공지를 읽을 OS 내장 OCR (없으면 None — 그런 공지는 '날짜 미확인'으로 남는다)
        print(f"OCR: {'사용' if ocr else '없음'}")
        for cfg in targets:
            print(f"■ {cfg['name']} ({cfg['key']})")
            t0 = time.time()
            try:
                if cfg["kind"] == "calendar_table":
                    res = run_table(cfg, http, dry_run)
                elif cfg["kind"] == "profile_board":
                    res = run_profile_board(cfg, http, dry_run, pages, ocr)
                elif cfg["kind"] in BOARD_KINDS:
                    res = run_board(cfg, http, dry_run, pages, ocr)
                else:
                    raise SourceError(f"알 수 없는 수집기 kind: {cfg['kind']}")
                results[cfg["key"]] = {"result": "ok", **res, "seconds": round(time.time() - t0, 1)}
                if not dry_run:
                    with store.connect() as con:
                        store.record_source_run(con, cfg["key"], "ok", res.get("count"), None)
                        store.touch(con)
                print(f"  완료 {res}")
            except (SourceError, OSError, ValueError) as e:
                kind = getattr(e, "result", None) or ("format_changed" if isinstance(e, FormatChanged) else "failed")
                reason = getattr(e, "reason", "오류")
                results[cfg["key"]] = {"result": kind, "error": f"{reason}: {e}"}
                print(f"  {'대기' if kind == 'needs_profile' else '건너뜀' if kind == 'same_as_dept' else '실패'} — {reason}: {e}")
                if not dry_run:
                    with store.connect() as con:
                        store.record_source_run(con, cfg["key"], kind, None, f"{reason}: {str(e)[:200]}")
                        if kind == "format_changed":     # 형식이 바뀌면 알림 1건 (하루 한 번)
                            add_notification(con, f"sys:{cfg['key']}:{date.today():%Y%m%d}", "system", None,
                                             f"{cfg['name']} 형식이 바뀐 것 같습니다",
                                             "자동 등록을 멈췄습니다. 수집 원천 화면에서 확인하세요.", "/settings/sources")
                        store.touch(con)
        if not dry_run:
            # 날짜를 못 읽은 이미지 공지가 같은 수집의 다른 글(나중에 읽은 옛 공고문 · 다른 원천)에서 날짜를 얻었으면 그 일정으로
            with store.connect() as con:
                moved = settle_placeholders(con)
                if moved:
                    store.touch(con)
                    print(f"날짜 미확인 {moved}건 → 날짜를 아는 같은 일정에 붙였습니다")
        # 프로필에 소속이 아직 없는 것('대기')과 ④ 가 대신 읽는 ③('건너뜀')은 실패로 세지 않는다
        failed = [k for k, v in results.items() if v["result"] not in ("ok", "needs_profile", "same_as_dept")]
        code = 0 if not failed else (4 if len(failed) == len(results) else 1)
        return code
    except Exception as e:                  # 예상 못 한 오류도 잠금은 풀고 결과를 남긴다
        print(f"수집 중 오류: {type(e).__name__}: {e}")
        code = 4
        return code
    finally:
        if not dry_run:
            if code == 4:             # 하나도 못 받았으면 지난번 '신규'를 그대로 둔다 (네트워크 오류로 신규가 0 이 되지 않게)
                with store.connect() as con:
                    store.set_meta(con, "last_run_started", prev_run)
            release_lock(code, results)
