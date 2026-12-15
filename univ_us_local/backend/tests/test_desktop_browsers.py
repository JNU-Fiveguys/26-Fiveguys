"""desktop.py 의 Chromium 받기 — 폴더가 있어도 앱에 든 Playwright 와 판이 다르면 다시 받는다.

2026-11-30: 0.2.x(chromium-1248)를 쓰다 0.3.0(1255)으로 올린 PC 에서, 예전 판 폴더를 보고 '이미 받았다'고 넘어가
수집·로그인이 전부 "Executable doesn't exist" 로 실패했다. 여기서는 실제로 내려받지 않는다 — `playwright install` 을 흉내 낸다.
"""
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import desktop  # noqa: E402


class FakeInstall:
    """`playwright install chromium` 흉내 — 부른 명령을 모으고, 정한 종료 코드로 끝난다 (0 이면 새 판 폴더를 만든다)."""

    def __init__(self, target: Path, code: int = 0):
        self.target, self.code, self.calls = target, code, []

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        assert (self.target / desktop.INSTALLING_MARK).exists()       # 받는 동안은 '내려받는 중' 표시가 있어야 한다
        kw["stdout"].write("(playwright install 출력)\n")
        if self.code == 0:
            (self.target / "chromium-1255").mkdir(exist_ok=True)
            (self.target / "chromium_headless_shell-1255").mkdir(exist_ok=True)
        return subprocess.CompletedProcess(cmd, self.code)


@pytest.fixture
def browsers(tmp_path, monkeypatch):
    """(pw-browsers 폴더, 흉내 낸 install) — 앱에 든 Playwright 의 판 목록은 'key-1255'."""
    target = tmp_path / "pw-browsers"
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(target))
    monkeypatch.setattr(desktop, "_browsers_key", lambda: "key-1255")
    install = FakeInstall(target)
    monkeypatch.setattr(desktop.subprocess, "run", install)
    return target, install


def _stamp(target: Path) -> str:
    return (target / desktop.BROWSERS_STAMP).read_text(encoding="utf-8")


def test_first_run_downloads_and_notes_the_key(tmp_path, browsers):
    target, install = browsers
    desktop._ensure_browsers(tmp_path)
    assert install.calls == [desktop.module_cmd("playwright", "install", "chromium")]
    assert _stamp(target) == "key-1255"
    assert not (target / desktop.INSTALLING_MARK).exists() and desktop.chromium_state(target) == "ready"
    desktop._ensure_browsers(tmp_path)                    # 다음 실행 — 판이 같으면 다시 부르지 않는다
    assert len(install.calls) == 1


def test_old_revision_folder_is_not_enough(tmp_path, browsers):
    """앱을 올린 PC — 예전 판 폴더만 있고 적어 둔 것이 없다 (고치기 전 버전이 받아 둔 것). 이 경우가 2026-11-30 의 버그."""
    target, install = browsers
    (target / "chromium-1248").mkdir(parents=True)
    (target / "chromium_headless_shell-1248").mkdir()
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 1 and _stamp(target) == "key-1255"
    assert "적어 둔 것 없음" in (tmp_path / "logs" / "browsers.log").read_text(encoding="utf-8")


def test_playwright_changed_since_last_download(tmp_path, browsers, monkeypatch):
    target, install = browsers
    desktop._ensure_browsers(tmp_path)
    monkeypatch.setattr(desktop, "_browsers_key", lambda: "key-1260")   # 앱을 올려 Playwright 판이 바뀌었다
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 2 and _stamp(target) == "key-1260"
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 2


def test_failed_download_is_retried_next_start(tmp_path, browsers):
    target, install = browsers
    (target / "chromium-1248").mkdir(parents=True)
    install.code = 1                                      # 네트워크가 끊겼다
    desktop._ensure_browsers(tmp_path)
    assert not (target / desktop.BROWSERS_STAMP).exists() and not (target / desktop.INSTALLING_MARK).exists()
    assert "실패 (종료 코드 1)" in (tmp_path / "logs" / "browsers.log").read_text(encoding="utf-8")
    install.code = 0
    desktop._ensure_browsers(tmp_path)                    # 다음 실행
    assert len(install.calls) == 2 and _stamp(target) == "key-1255"


def test_failed_download_keeps_the_old_note(tmp_path, browsers, monkeypatch):
    """판이 바뀐 뒤 받기에 실패하면 예전에 적어 둔 값이 그대로 — 다음 실행 때도 '다르다'로 보고 다시 받는다."""
    target, install = browsers
    desktop._ensure_browsers(tmp_path)
    monkeypatch.setattr(desktop, "_browsers_key", lambda: "key-1260")
    install.code = 1
    desktop._ensure_browsers(tmp_path)
    assert _stamp(target) == "key-1255"
    install.code = 0
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 3 and _stamp(target) == "key-1260"


def test_interrupted_download_is_checked_again(tmp_path, browsers):
    """받다가 앱이 꺼지면 표시가 남는다 — 판이 맞게 적혀 있어도 다시 확인한다."""
    target, install = browsers
    desktop._ensure_browsers(tmp_path)
    (target / desktop.INSTALLING_MARK).write_text("1234", encoding="utf-8")
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 2 and not (target / desktop.INSTALLING_MARK).exists()


def test_removed_browser_folders_are_downloaded_again(tmp_path, browsers):
    """적어 둔 값은 맞는데 브라우저 폴더가 없다 (누가 지웠다)."""
    target, install = browsers
    desktop._ensure_browsers(tmp_path)
    (target / "chromium-1255").rmdir()
    (target / "chromium_headless_shell-1255").rmdir()
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 2


def test_unknown_key_checks_every_start(tmp_path, browsers, monkeypatch):
    """판 목록을 못 읽으면 건너뛰지 않는다 — 맞는 판이 있으면 install 은 받지 않고 끝나므로 매번 확인해도 된다."""
    target, install = browsers
    monkeypatch.setattr(desktop, "_browsers_key", lambda: "")
    desktop._ensure_browsers(tmp_path)
    desktop._ensure_browsers(tmp_path)
    assert len(install.calls) == 2 and not (target / desktop.BROWSERS_STAMP).exists()


def test_install_that_cannot_start_leaves_no_mark(tmp_path, browsers, monkeypatch):
    target, _ = browsers

    def boom(cmd, **kw):
        raise OSError("실행하지 못함")

    monkeypatch.setattr(desktop.subprocess, "run", boom)
    desktop._ensure_browsers(tmp_path)
    assert not (target / desktop.INSTALLING_MARK).exists() and not (target / desktop.BROWSERS_STAMP).exists()
    assert "실행하지 못함" in (tmp_path / "logs" / "browsers.log").read_text(encoding="utf-8")


def test_browsers_key_reads_the_installed_playwright():
    """설치된 Playwright 의 browsers.json 을 실제로 읽는다 — Playwright 를 올려 패키지 모양이 바뀌면 여기서 걸린다."""
    key = desktop._browsers_key()
    assert len(key) == 16 and key == desktop._browsers_key()


def test_browsers_key_follows_the_revision_list(tmp_path, monkeypatch):
    pkg = tmp_path / "playwright"
    spec = pkg / "driver" / "package" / "browsers.json"
    spec.parent.mkdir(parents=True)
    fake = types.ModuleType("playwright")
    fake.__file__ = str(pkg / "__init__.py")
    monkeypatch.setitem(sys.modules, "playwright", fake)
    spec.write_text('{"browsers": [{"name": "chromium", "revision": "1248"}]}', encoding="utf-8")
    old = desktop._browsers_key()
    spec.write_text('{"browsers": [{"name": "chromium", "revision": "1255"}]}', encoding="utf-8")
    new = desktop._browsers_key()
    assert old and new and old != new
    spec.unlink()
    assert desktop._browsers_key() == ""                  # 못 읽으면 '모름'
