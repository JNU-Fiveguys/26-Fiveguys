"""데스크톱 앱 사이드카 — Tauri 창이 띄우는 로컬 서버. PyInstaller 로 묶으면 univus-backend 실행 파일 하나가 된다.

    desktop.py [--data-root DIR] [--port N] [--log FILE] [--exit-with-stdin] [--no-browser-install] [--dev] [--frontend-url URL]
        앱 데이터 폴더를 잡고(C0 osenv.appdata), 빈 포트에서 서버를 띄운 뒤 준비되면 표준출력에 한 줄을 쓴다:
            UNIVUS_READY {"port": 51234, "launchUrl": "http://127.0.0.1:51234/desktop/launch?code=…", "dataRoot": "…"}
        Tauri 는 이 줄을 읽어 창을 launchUrl 로 연다 → 서버가 한 번 쓰는 코드를 세션 쿠키로 바꿔 준다(app/main.py).
        --exit-with-stdin: 표준입력이 닫히면(앱이 끝나거나 죽으면) 서버도 끝낸다 — 고아 프로세스 방지.
        Playwright Chromium 이 없거나 앱에 든 Playwright 와 판이 다르면(처음 실행 · 앱을 올린 뒤) 앱 데이터 폴더에
        백그라운드로 받는다(logs/browsers.log).

    desktop.py --self-check
        기능 폴더의 모든 모듈·백엔드가 import 되는지 점검 (build.py 가 묶은 실행 파일로 부른다 — PyInstaller 가 놓친 모듈 찾기).

    desktop.py --run-module <모듈> [인자…]
        `python -m <모듈>` 과 같다(현재 폴더를 import 경로 맨 앞에). 기능별 .venv 가 없어서
        수집기·로그인 창·예약 실행이 이 실행 파일을 다시 부른다 (osenv.module_cmd · register-task.ps1 -Command · launchd).

개발 모드(`desktop/` 에서 npm run dev = tauri dev)는 Tauri 디버그 빌드가 이 파일을 desktop/sidecar/.venv 의 python 으로
    desktop.py --dev --data-root desktop/.dev-data --port 8020 --frontend-url http://127.0.0.1:3000
처럼 띄운다 — 화면은 next dev(즉시 반영), 예약 실행은 꺼짐, 데이터는 설치된 앱과 따로 (desktop/README.md).
묶인 앱의 파일 배치는 저장소와 같은 모양이다 — <번들>/univus/{C0…F6 기능 폴더, univ_us_local/backend/app, …/frontend/out}
(desktop/sidecar/univus-backend.spec). 그래서 기능 config 의 PROJECT_ROOT 기본값이 그대로 맞는다.
"""
from __future__ import annotations

import argparse
import faulthandler
import hashlib
import json
import os
import runpy
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

FROZEN = bool(getattr(sys, "frozen", False))
# 저장소(개발) = 이 파일에서 두 단계 위 / 묶인 앱 = PyInstaller 압축 해제 폴더 안의 univus/
BUNDLE = Path(getattr(sys, "_MEIPASS", "")) / "univus" if FROZEN else Path(__file__).resolve().parents[2]
BACKEND_DIR = BUNDLE / "univ_us_local" / "backend"
C0_DIR = BUNDLE / "C0_Platform_agent"
READY_PREFIX = "UNIVUS_READY "

if str(C0_DIR) not in sys.path:
    sys.path.append(str(C0_DIR))
import osenv  # noqa: E402
from osenv import INSTALLING_MARK, appdata, chromium_state, module_cmd  # noqa: E402


def run_module(module: str, args: list[str]) -> int:
    """`python -m module args` 흉내. 예약 실행은 환경변수 없이 오므로 묶인 앱이면 앱 데이터 폴더를 스스로 잡는다."""
    if FROZEN:
        appdata.apply(appdata.default_root())
    sys.path.insert(0, os.getcwd())
    sys.argv = [module, *args]
    try:
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    except SystemExit as e:                              # 모듈이 sys.exit(n) 으로 끝내는 것이 보통이다
        return e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    return 0


def _bound_socket(port: int = 0) -> socket.socket:
    """미리 bind 한 소켓을 uvicorn 에 그대로 넘긴다 — 빈 포트를 고른 뒤 닫았다 다시 여는 사이 남이 가로채지 못하게."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", port))
    return s


LOG_MAX_BYTES = 5 * 1024 * 1024


def _rotate(log: Path, limit: int = LOG_MAX_BYTES) -> None:
    """시작할 때 limit 를 넘었으면 log → log.1 (하나만 남긴다) — 로그가 끝없이 커지지 않게."""
    try:
        if log.stat().st_size > limit:
            os.replace(log, log.with_name(log.name + ".1"))
    except OSError:
        pass


def _wait_for(url: str, timeout: float = 120.0) -> None:
    """개발 모드: next dev 가 포트를 열 때까지 기다린다 (그동안 앱 창은 시작 화면)."""
    u = urlsplit(url)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            with socket.create_connection((u.hostname or "127.0.0.1", u.port or 80), timeout=1):
                return
        except OSError:
            time.sleep(0.3)
    print(f"desktop: {url} 이(가) {timeout:.0f}초 안에 열리지 않았습니다 — 그대로 엽니다", file=sys.stderr, flush=True)


def _announce(server, port: int, code: str, root: Path, frontend: str | None = None) -> None:
    """서버가 소켓을 열면 Tauri 에 준비 줄을 알린다. frontend(개발 모드 next dev)가 있으면 창을 그쪽으로 보낸다 —
    next.config 의 rewrites 가 /desktop/launch·/api 를 이 서버로 넘기므로 세션 쿠키는 next dev 주소에 붙는다."""
    while not server.started and not server.should_exit:
        time.sleep(0.05)
    if server.started:
        base = frontend.rstrip("/") if frontend else f"http://127.0.0.1:{port}"
        if frontend:
            _wait_for(base)
        msg = {"port": port, "launchUrl": f"{base}/desktop/launch?code={code}", "dataRoot": str(root)}
        print(READY_PREFIX + json.dumps(msg, ensure_ascii=False), flush=True)


def _detach_stdin():
    """Tauri 가 붙인 표준입력 파이프를 이 프로세스만 갖고, 자식 프로세스에는 NUL 을 물려준다 — 복제한 파이프를 돌려준다.
    Windows 에서는 한 스레드가 동기 파이프를 읽고 있는 동안 그 핸들을 물려받은 자식 python 이 시작하며 핸들을 건드리면
    (GetFileType) 멈춘다 — 수집기·가져오기·Chromium 내려받기가 시작하자마자 멈추던 원인 (2026-10-08).
    subprocess 는 stdin 을 안 주면 GetStdHandle 을 물려주므로, fd 0 과 표준 핸들을 둘 다 NUL 로 바꾼다."""
    pipe = os.fdopen(os.dup(0), "rb", buffering=0)      # os.dup 은 상속되지 않는 핸들 (PEP 446)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    if sys.platform == "win32":
        import ctypes
        import msvcrt
        ctypes.windll.kernel32.SetStdHandle(-10, msvcrt.get_osfhandle(0))   # STD_INPUT_HANDLE
    return pipe


def _say(msg: str) -> None:
    """서버 로그 한 줄 (설치본은 앱 데이터 폴더/logs/backend.log) — 시각을 붙인다: 언제 끝났는지 알 수 있게 (2026-11-11)."""
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} desktop: {msg}", file=sys.stderr, flush=True)


_stop_reason: list[str] = []                             # 서버가 끝나는 이유 — 먼저 적힌 것이 원인


def _exit_with_stdin(server, pipe) -> None:
    try:
        while pipe.read(1):
            pass
        _stop_reason.append("앱과 이어진 표준입력이 닫힘 (앱 종료)")
    except Exception as e:                               # noqa: BLE001
        _stop_reason.append(f"앱과 이어진 표준입력을 읽지 못함 ({e!r})")
    kill = getattr(osenv, "kill_children", None)         # 수집기·로그인 자식이 앱 종료 뒤에 남지 않게 (없는 osenv 면 건너뜀)
    if kill:
        try:
            kill()
        except Exception as e:                           # noqa: BLE001 — 정리 실패로 서버 종료가 막히면 안 된다
            _stop_reason.append(f"자식 정리 실패 ({e!r})")
    server.should_exit = True


_CTRL_EVENTS = {0: "CTRL_C", 1: "CTRL_BREAK", 2: "CTRL_CLOSE(콘솔 닫힘)", 5: "CTRL_LOGOFF(로그오프)", 6: "CTRL_SHUTDOWN(시스템 종료)"}
_ctrl_handler = None                                     # ctypes 콜백은 살아 있어야 한다


def _log_console_events() -> None:
    """Windows 콘솔 제어 이벤트를 로그에 남긴다 — CTRL_CLOSE·LOGOFF·SHUTDOWN 은 파이썬 코드 없이 바로 끝나
    (종료 코드 0xC000013A) 아무 흔적이 없다. 적기만 하고 False 를 돌려 원래 처리(종료·KeyboardInterrupt)는 그대로 둔다."""
    global _ctrl_handler
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    def handler(event):
        name = _CTRL_EVENTS.get(event, f"이벤트 {event}")
        _stop_reason.append(f"Windows 콘솔 제어 이벤트 {name}")
        _say(f"Windows 콘솔 제어 이벤트를 받음: {name}")
        return False

    _ctrl_handler = handler
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)


BROWSERS_STAMP = ".univus-browsers"                      # pw-browsers 안 — 그 브라우저를 어느 판 목록(_browsers_key)에 맞춰 받았는지


def _browsers_key() -> str:
    """앱에 든 Playwright 가 찾는 브라우저 판 목록(드라이버의 browsers.json)의 해시 — 못 읽으면 ''.
    Playwright 는 판마다 정해진 Chromium 만 띄운다 (폴더 이름 끝의 번호 — chromium-1255 · chromium_headless_shell-1255).
    판 번호를 읽어 폴더와 직접 맞춰 보지 않고 파일 해시로 가르는 이유: OS 별 예외(revisionOverrides)·폴더 이름 규칙 같은
    Playwright 안쪽 사정을 따라 하지 않아도 되고, Chromium 과 같이 받는 것(ffmpeg …)이 바뀐 것도 같이 잡힌다."""
    try:
        import playwright                                # Playwright 가 드라이버를 찾는 방법 그대로 — 패키지 폴더 기준 (묶인 앱에서도 같다)
        spec = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
        return hashlib.sha256(spec.read_bytes()).hexdigest()[:16]
    except Exception:                                    # noqa: BLE001 — 모르면 아래에서 실행할 때마다 확인한다
        return ""


def _ensure_browsers(root: Path) -> None:
    """Chromium 이 없거나 **앱에 든 Playwright 와 판이 맞지 않으면** 받는다 — 그동안 C3·C2·F2·F6 는 '내려받는 중'이라고 답한다.
    폴더가 있는지만 보면 안 된다 (2026-11-30): 앱을 올리면 Playwright 가 찾는 판이 바뀌는데(0.2.x chromium-1248 → 0.3.0 1255),
    예전 판 폴더를 보고 '이미 받았다'고 넘어가서 앱을 올린 사람은 수집·로그인이 전부 "Executable doesn't exist" 로 실패했다.
    그래서 받기에 성공하면 그때의 판 목록 해시를 BROWSERS_STAMP 에 적어 두고, 다음 실행 때 지금 것과 같을 때만 건너뛴다.
    적어 둔 것이 없는 예전 설치는 한 번 확인한다 — 맞는 판이 이미 있으면 `playwright install` 은 받지 않고 곧 끝난다.
    쓰지 않게 된 옛 판 폴더는 그때 Playwright 가 지운다."""
    target = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
    stamp = target / BROWSERS_STAMP
    key = _browsers_key()
    try:
        noted = stamp.read_text(encoding="utf-8").strip()
    except OSError:
        noted = ""
    have = target.is_dir() and any(p.name.startswith("chromium") for p in target.iterdir())
    # 표시가 남아 있으면 지난 실행이 받다가 끊긴 것 — 다시 받는다
    if have and key and noted == key and chromium_state(target) != "installing":
        return
    target.mkdir(parents=True, exist_ok=True)
    mark = target / INSTALLING_MARK
    mark.write_text(str(os.getpid()), encoding="utf-8")
    log = root / "logs" / "browsers.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(log, "a", encoding="utf-8") as f:
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} Chromium 확인·내려받기 — 앱의 판 목록 {key or '모름'} · 적어 둔 것 {noted or '없음'}",
                  file=f, flush=True)
            code = subprocess.run(module_cmd("playwright", "install", "chromium"), stdout=f, stderr=subprocess.STDOUT,
                                  cwd=str(root), timeout=30 * 60,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
            if code != 0:
                print(f"Chromium 내려받기 실패 (종료 코드 {code}) — 앱을 다시 실행하면 다시 받습니다", file=f)
        if code == 0 and key:
            stamp.write_text(key, encoding="utf-8")      # 성공했을 때만 적는다 — 실패했으면 다음 실행 때 다시 받는다
    except Exception as e:                               # noqa: BLE001
        with open(log, "a", encoding="utf-8") as f:
            print(f"Chromium 내려받기 실패: {e}", file=f)
    finally:
        mark.unlink(missing_ok=True)


def self_check() -> int:
    """묶인 실행 파일 점검 — 기능 폴더의 모든 파이썬 모듈과 백엔드(app)가 import 되는가 (build.py·CI 가 부른다).
    PyInstaller 가 놓친 모듈(2026-10-08 osenv.creds)은 그 기능을 실제로 쓸 때에야 터지므로 빌드 때 한 번 다 불러 본다.
    데이터는 임시 폴더, 예약 실행은 끈다."""
    import importlib
    import tempfile
    import traceback
    os.environ.update(F1_TASKS="off", F6_TASKS="off", F2_AUTOSYNC="off", F11_AUTOSYNC="off", F12_AUTOSYNC="off",
                      UNIVUS_NO_BROWSER_INSTALL="1")
    appdata.apply(Path(tempfile.mkdtemp(prefix="univus-check-")))
    roots = [d for d in sorted(BUNDLE.iterdir()) if d.is_dir() and (d.name[:1] in "CF") and d.name.endswith("_agent")]
    roots.extend(d for d in sorted((BUNDLE / "campus").glob("CA*_agent")) if d.is_dir())
    roots.append(BACKEND_DIR)
    names: list[str] = []
    for root in roots:
        if str(root) not in sys.path:
            sys.path.append(str(root))
        for pkg in sorted(p for p in root.iterdir() if (p / "__init__.py").exists()):
            names += [f"{pkg.name}.{f.stem}" if f.stem != "__init__" else pkg.name
                      for f in sorted(pkg.rglob("*.py")) if f.parent == pkg and f.stem != "__main__"]
    failed = []
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:                                # noqa: BLE001 — 하나라도 실패하면 모아서 알린다
            failed.append((name, traceback.format_exc(limit=1).strip().splitlines()[-1]))
    # Importing ssl alone does not read its certificate policy data. Exercise
    # context creation so a missing frozen-runtime PEM fails the build check.
    try:
        import ssl
        tls = ssl.create_default_context()
        if tls.verify_mode != ssl.CERT_REQUIRED or not tls.check_hostname:
            raise RuntimeError("HTTPS certificate verification must remain enabled")
    except Exception:
        failed.append(("ssl.create_default_context", traceback.format_exc(limit=1).strip().splitlines()[-1]))
    if not _browsers_key():                              # 묶음에 이 파일이 빠지면 앱을 올린 뒤 Chromium 판이 바뀐 것을 가리지 못한다
        failed.append(("playwright", "드라이버의 browsers.json 을 읽지 못했습니다 (_browsers_key)"))
    for name, err in failed:
        print(f"self-check 실패: {name}: {err}", file=sys.stderr)
    print(f"self-check: 모듈 {len(names)}개 · 실패 {len(failed)}", file=sys.stderr, flush=True)
    return 1 if failed else 0


def serve(a: argparse.Namespace) -> int:
    # 재시도한 첨부 경로는 resolve()를 거친다. 모든 기능에 같은 정규 경로를 전달한다.
    root = (Path(a.data_root) if a.data_root else appdata.default_root()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if a.dev:
        # 개발 모드는 설치된 앱과 같은 작업 이름(UnivUs-F1-…·UnivUs-F6-…)을 쓰므로 예약 실행을 건드리지 않는다
        os.environ.setdefault("F1_TASKS", "off")
        os.environ.setdefault("F6_TASKS", "off")
        os.environ.setdefault("F11_AUTOSYNC", "off")     # 장학 06·18시 자동 수집도 개발 모드에서는 끈다 ('지금 수집'은 된다)
        os.environ.setdefault("F12_AUTOSYNC", "off")     # 대외활동도 같다
        os.environ.setdefault("F2_AUTOSYNC", "off")      # 졸업요건의 교육과정 자동 받기도 끈다 ('교육과정 받기' 버튼은 된다)
    # 묶인 앱은 Tauri 가 stderr 를 버리므로 기본으로 앱 데이터 폴더/logs/backend.log 에 쓴다
    log = Path(a.log) if a.log else (root / "logs" / "backend.log" if FROZEN else None)
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        _rotate(log)
        sys.stderr = open(log, "a", encoding="utf-8", buffering=1)        # noqa: SIM115 — 프로세스 끝까지 쓴다
        faulthandler.enable(sys.stderr)                  # 파이썬 밖(네이티브)에서 죽어도 그때의 스택을 남긴다
    # 개발 모드는 Chromium 을 데이터 폴더가 아니라 venv(desktop/sidecar/.venv/pw-browsers)에 둔다 — .dev-data 를 지워도 다시 받지 않게
    if not FROZEN:
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(sys.prefix) / "pw-browsers"))
    appdata.apply(root)

    sock = _bound_socket(a.port)
    port = sock.getsockname()[1]
    code = secrets.token_urlsafe(18)
    os.environ.update(UNIVUS_PORT=str(port), UNIVUS_SESSION_TOKEN=secrets.token_urlsafe(32), UNIVUS_LAUNCH_CODE=code)
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    import uvicorn
    from app import main as app_main                     # config 가 세션 값을 읽고 환경변수에서 지운다

    server = uvicorn.Server(uvicorn.Config(app_main.app, host="127.0.0.1", port=port, log_level="warning",
                                           access_log=False, timeout_graceful_shutdown=3))   # Tauri 가 stdin 을 닫고 5초 뒤 SIGKILL — 그 안에 끝나게
    threading.Thread(target=_announce, args=(server, port, code, root, a.frontend_url), daemon=True).start()
    if a.exit_with_stdin:                                # 자식 프로세스를 띄우기 전에 — 아래 Chromium 내려받기도 자식이다
        threading.Thread(target=_exit_with_stdin, args=(server, _detach_stdin()), daemon=True).start()
    if not (a.no_browser_install or os.environ.get("UNIVUS_NO_BROWSER_INSTALL") == "1"):   # 환경변수: CI·시험 실행용
        threading.Thread(target=_ensure_browsers, args=(root,), daemon=True).start()
    _log_console_events()
    note = os.environ.pop("UNIVUS_RESTART_NOTE", "")    # 앱(main.rs)이 뜻밖에 끝난 서버를 다시 띄울 때 붙인다
    if note:
        _say(f"다시 시작 — {note}")
    _say(f"서버 시작 127.0.0.1:{port} · 데이터 {root} · pid {os.getpid()}")
    try:
        server.run(sockets=[sock])
    finally:
        # 정상 종료(앱 종료)도 남긴다 — 다음에 서버가 사라지면 이 줄이 있는지로 '스스로 끝남'과 '밖에서 끝냄'을 가른다
        _say(f"서버 끝 — {_stop_reason[0] if _stop_reason else '이유 모름 (신호 또는 예외)'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--run-module"]:
        if len(argv) < 2:
            print("사용법: --run-module <모듈> [인자…]", file=sys.stderr)
            return 2
        return run_module(argv[1], argv[2:])
    if argv[:1] == ["--self-check"]:
        return self_check()
    ap = argparse.ArgumentParser(prog="univus-backend", description="유니버스 데스크톱 앱 로컬 서버")
    ap.add_argument("--data-root", help="앱 데이터 폴더 (기본: OS 별 위치)")
    ap.add_argument("--port", type=int, default=0, help="포트 (기본: 빈 포트)")
    ap.add_argument("--log", help="서버 로그 파일")
    ap.add_argument("--exit-with-stdin", action="store_true", help="표준입력이 닫히면 끝낸다 (Tauri 가 붙인다)")
    ap.add_argument("--no-browser-install", action="store_true", help="Chromium 자동 내려받기를 하지 않는다")
    ap.add_argument("--dev", action="store_true", help="개발 모드 — 예약 실행(작업 스케줄러·launchd)을 끈다 (tauri dev 가 붙인다)")
    ap.add_argument("--frontend-url", help="앱 창이 열 화면 주소 (개발 모드: next dev, 예 http://127.0.0.1:3000)")
    return serve(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
