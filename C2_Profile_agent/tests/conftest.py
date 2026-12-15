"""테스트 공통 — 임시 data/·state/ 와 작은 학과 마스터 (저장소의 스냅숏·내 프로필을 건드리지 않는다)."""
import json
import os
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="c2test_"))
os.environ["C2_DATA_DIR"] = str(_TMP / "data")
os.environ["C2_STATE_DIR"] = str(_TMP / "state")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from student import config as _C  # noqa: E402

REAL_STATUS = _C.BUNDLED_STATUS                 # 저장소의 점검 결과 — 실제 파일을 보는 test_master_data.py 만 쓴다
_C.BUNDLED_STATUS = _TMP / "status.json"        # 그 밖의 테스트는 점검 결과 없이(모든 줄이 보인다) 또는 status 로 써 넣은 것으로

MASTER = {
    "updatedAt": "2026-09-28T00:00:00", "year": 2026,
    "colleges": [
        {"code": "30001229", "name": "AI융합대학", "departments": [
            {"code": "30001265", "name": "인공지능학부", "majors": [
                {"code": "30001266", "name": "소프트웨어전공"}, {"code": "30001267", "name": "인공지능전공"}]},
            {"code": "30001230", "name": "로봇공학융합전공", "majors": [{"code": "30001231", "name": "로봇공학융합전공"}]},
        ]},
        {"code": "30000088", "name": "공과대학", "departments": [
            {"code": "30000150", "name": "컴퓨터공학과", "majors": []},
        ]},
    ],
}


def _forget() -> None:
    """읽어 둔 것을 버린다 — 테스트는 같은 파일을 한순간에 여러 번 고쳐 써서 '고친 시각'만으로는 바뀐 줄 모를 수 있다."""
    from student import master
    master._cache.update(mtime=None, entries=None, key=None)
    master._status.update(sig=None)


def write_master(doc: dict) -> None:
    from student import config as C
    C.LOCAL_MASTER.parent.mkdir(parents=True, exist_ok=True)
    C.LOCAL_MASTER.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    _forget()


@pytest.fixture()
def db():
    from student import config as C, store
    write_master(MASTER)
    for p in C.DB_PATH.parent.glob("profile.db*"):
        p.unlink()
    store._initialized.clear()
    with store.connect() as con:
        yield con


@pytest.fixture()
def set_status(monkeypatch):
    """점검 결과(master/status.json)를 써 넣는 함수 — 올해는 2026학년도로 고정한다. 테스트가 끝나면 지운다."""
    from student import config as C
    monkeypatch.setattr(C, "current_year", lambda: 2026)

    def write(codes: dict, latest: int = 2026) -> None:
        C.BUNDLED_STATUS.write_text(json.dumps({"builtAt": "2026-11-27", "latest": latest, "codes": codes}), encoding="utf-8")
        _forget()
    yield write
    C.BUNDLED_STATUS.unlink(missing_ok=True)
    _forget()
