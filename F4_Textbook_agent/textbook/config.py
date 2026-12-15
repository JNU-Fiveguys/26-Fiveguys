"""F4 강의자료 — 설정 (경로 · 자료 원천 · 허용 확장자 · 용량 · 상태 문구).

요구사항: 요구사항정의서.md F4 절 / 화면: Frontend-Route.md 9절.

F4 = **e클래스 강의자료를 저절로 모아 보관하고, 앱 안에서 열어 보고 내려받는 것**이 전부다.
요약·예상 문제·질문(RAG)은 만들지 않는다 — 2026-11-28 정의에서 폐기(2026-11-18 F9 모델을 정하며
'강의자료 요약 AI 는 만들지 않는다'고 범위에서 뺀 것을 F4 에 반영). 그래서 **외부로 나가는 요청이 하나도 없다.**

설치할 것이 없다
  - **표준 라이브러리 + fastapi** 만 쓴다(쪽수도 zipfile·zlib 로 직접 읽는다). 대시보드 백엔드가 그대로 import 한다.
  - 파일을 새로 내려받지 않는다. e클래스 수집은 **F6_Eclass_agent** 가 하고(로그인은 C3), 여기서는 그 결과를 가져와 보관한다.

보관 (2026-09-30 변경 — 사용자 요청: "강의자료 데이터를 F4 폴더에 저장")
  - 수집된 파일을 `data/materials/<과목>/<활동>/<파일>` 로 들여놓고, **그 뒤로는 F4 가 자료의 주인**이다.
    화면이 여는 파일도, 내려받는 파일도 전부 여기 것이다.
  - 들여놓는 방법은 **하드링크 우선, 안 되면 복사**(`catalog.place`). 같은 드라이브면 하드링크라 디스크를 더 쓰지 않고,
    F6 가 같은 파일을 다시 내려받아도(같은 자리에 덮어쓴다) 내용이 그대로 따라온다.
  - F6 의 `data/` 는 **수집 캐시**로 남는다 — 지워도 F4 보관본은 살아 있고, F6 는 다음 수집 때 다시 받아 올 뿐이다.

다른 폴더에서 읽는 것 (읽기만 한다)
  - F6_Eclass_agent/data/manifest.json   내려받은 파일·글 목록 (F4-R01) — 파일마다 **e클래스에 올라온 시각**
                                         (`uploaded_at`, 파일 응답의 Last-Modified)과 게시글 작성일(`posts[].date`)
  - F6_Eclass_agent/data/courses.json    과목·활동 목록 — 활동 번호(cmid)로 자료의 종류를 가른다
  - F6_Eclass_agent/data/<과목>/…         수집 캐시 — 여기서 보관함으로 들여놓는다

지키는 선 (학교 공지 「저작권 유의사항 안내」 · F4-R40~R42)
  - 원본 파일은 이 PC 를 떠나지 않는다. 밖으로 내보내는 기능(공유·업로드)을 만들지 않는다.
  - 파일을 넘겨주는 상대는 127.0.0.1 의 내 대시보드 하나뿐이다 (백엔드가 Host·Origin 을 막는다).
  - 외부 API 호출이 아예 없다 — 자료 본문을 어디로도 보내지 않는다.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent            # F4_Textbook_agent/
PROJECT_ROOT = ROOT.parent

DATA_DIR = Path(os.environ.get("F4_DATA_DIR") or ROOT / "data")
LIBRARY_DIR = DATA_DIR / "materials"                     # 강의자료 보관함 — 여기가 자료의 주인이다 (아래 '보관' 참고)
UPLOAD_DIR = DATA_DIR / "uploads"                        # 직접 추가한 파일 (과목 폴더별, F4-R02)
DB_PATH = DATA_DIR / "textbook.db"                       # 자료 목록 (쪽수·해시·상태)

# ── F6 e클래스 수집 결과 (읽기 전용) ──
F6_AGENT_DIR = Path(os.environ.get("F6_AGENT_DIR") or PROJECT_ROOT / "F6_Eclass_agent")
ECLASS_DATA_DIR = Path(os.environ.get("F6_DATA_DIR") or F6_AGENT_DIR / "data")
ECLASS_ROOT = ECLASS_DATA_DIR.parent                     # manifest 의 'data\<과목>\…' 이 이 폴더 기준
ECLASS_MANIFEST = ECLASS_DATA_DIR / "manifest.json"
ECLASS_COURSES = ECLASS_DATA_DIR / "courses.json"

# ── 자료로 받아들이는 확장자 ──
# F6 가 내려받는 것과 같은 목록(F6 config.ALLOWED_EXT) + 직접 추가도 같은 기준으로 받는다.
ALLOWED_EXT = {
    ".pdf", ".pptx", ".ppt", ".docx", ".doc", ".hwp", ".hwpx",
    ".xlsx", ".xls", ".csv", ".txt", ".md", ".zip",
    ".c", ".cpp", ".h", ".py", ".java", ".ipynb",
}
# 쪽수를 셀 수 있는 확장자 (docmeta.py). 나머지는 '—' 로 둔다.
PAGED_EXT = {".pdf", ".pptx", ".docx"}

MAX_FILE_MB = 100                                        # 업로드 상한 — 수집기(F6)와 같은 기준 (F4 8절)
MAX_SCAN_MB = 100                                        # 이보다 큰 파일은 쪽수·해시를 읽지 않는다 (시간)

# 활동 모듈 → 자료 종류. courses.json 의 활동 번호(cmid)로 찾는다.
RESOURCE_MODULES = {"resource", "folder", "ubfile"}      # 강의자료
BOARD_MODULES = {"ubboard"}                              # 게시판(공지·자료실) 첨부
ASSIGN_MODULES = {"assign", "ubassign"}                  # 과제 첨부

KIND_LABEL = {
    "lecture": "강의자료",
    "board": "게시판 첨부",
    "assignment": "과제 첨부",
    "upload": "직접 추가",
}

# 자료 상태 → 화면 문구 (F4-R04 · S02). 손볼 것이 없으면 `ok` — 화면은 배지를 그리지 않는다.
# 2026-11-28: 분석(인덱싱) 상태(분석 대기·분석 중·준비됨·분석 실패·텍스트 없는 PDF·분석 제외)는 요약·문제·질문과 함께 없앴다.
STATE_LABEL = {
    "ok": "",
    "missing": "파일 없음",                # 보관본도 원본도 없다 — 동기화하면 다시 들여온다
    "detached": "e클래스에서 내려감",       # e클래스 목록에서는 빠졌지만 보관본이 남아 있다 (이때만 지울 수 있다)
    "locked": "암호",                      # 암호가 걸린 파일 — 열 때 암호를 물을 수 있다
    "duplicate": "중복",                   # 같은 내용의 자료가 이미 있다
}


# 과목 색 — 대시보드가 과목 목록을 넘겨주면 그 색을 쓴다. 명령줄에서 직접 읽을 때만 이 표를 쓴다 (순서는 F6 와 같다).
COURSE_PALETTE = [  # 흙빛 팔레트 (디자인 v3 "Paper & Pine" — DESIGN.md)
    "#3d6b8c", "#a0522d", "#7a4f8a", "#2f7a73", "#9a6a14",
    "#a63d52", "#4c5fa6", "#8a6a4c", "#55753a", "#b05a7a",
]


def ensure_dirs() -> None:
    for d in (DATA_DIR, LIBRARY_DIR, UPLOAD_DIR):
        d.mkdir(parents=True, exist_ok=True)
