"""내장 모델 — 이 PC 에서 llama-server(llama.cpp)로 F9 모델(GGUF)을 돌린다. 표준 라이브러리만.

언제 쓰이나
    바깥 서버 설정(F9_LLM_BASE_URL · F9_LLM_API_KEY · F9_LLM_MODEL 또는 LLM_MAIN_*)이 없으면 이 길이다 — config.llm_mode() == "local".
    바깥 서버 설정이 있으면 이 모듈은 아무것도 하지 않는다.

하는 일
    1. 내려받기 — 처음 한 번, 사용자가 대화 화면에서 [모델 내려받기]를 눌렀을 때만 (start_download).
         llama-server 묶음(약 25MB · llama.cpp 공식 릴리스) → 모델 파일(약 2.7GB · Hugging Face)
         받을 주소·크기·sha256 은 local_llm.json 에 적혀 있다. 크기나 sha256 이 다르면 쓰지 않는다. 끊기면 이어서 받는다.
    2. 서버 띄우기 — 대화를 처음 보낼 때 (ensure_running). 127.0.0.1 의 빈 포트 · 띄울 때마다 새로 만든 키.
         한동안 쓰지 않으면 llama-server 가 모델을 메모리에서 내리고(--sleep-idle-seconds), 다음 질문 때 다시 올린다.
    3. 끄기 — 앱(사이드카)이 끝날 때 (stop · atexit). Windows 는 Job Object 로 묶어 사이드카가 강제로 끝나도 같이 끝난다.

**llama-server 옵션 가운데 답에 영향을 주는 것은 `--reasoning off` 하나다** — 프롬프트 끝에 빈 생각 블록이 붙어 학습 때와 같아진다.
    AI 저장소의 재채점(scripts/eval_gguf.sh)도 같은 옵션으로 쟀다. 이 옵션을 빼면 정확도가 달라진다.

파일 — 전부 DATA_DIR/llm 아래 (설치본: %LOCALAPPDATA%\\kr.univus.desktop\\data\\F9_Chat_agent\\data\\llm)
    model/<파일>.gguf (+ <파일>.gguf.ok)   server/<버전>/…(+ .ok)   server.log   server.pid

개발·시험용 덮어쓰기 (.env 또는 환경변수 — config.setting)
    F9_MODEL_FILE=<gguf 경로>             내려받지 않고 이 파일을 쓴다 (지문은 보지 않는다)
    F9_LLAMA_SERVER=<llama-server 경로>   내려받지 않고 이 실행 파일을 쓴다
    F9_MODEL_URL=<주소>                   local_llm.json 의 model.url 대신 (크기·sha256 은 그대로 본다)
    F9_LLAMA_THREADS · F9_LLAMA_CTX(기본 8192) · F9_LLAMA_IDLE(초, 기본 600 — 0 이면 내리지 않는다)
"""
from __future__ import annotations

import atexit
import errno
import hashlib
import http.client
import json
import os
import platform
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from . import config as C

MANIFEST_FILE = Path(__file__).resolve().parent / "local_llm.json"
CHUNK = 1 << 20
FREE_MARGIN = 300 * 1024 * 1024            # 내려받은 뒤에도 남겨 둘 디스크 여유
START_TIMEOUT = 180.0                      # 모델을 메모리에 올릴 때까지 기다리는 최대 시간(초) — 느린 디스크 대비
USER_AGENT = "UnivUs-desktop"

TEXT = {
    "absent": "대화 모델이 아직 없습니다 — 대화 화면에서 모델을 내려받으세요",
    "downloading": "대화 모델을 내려받는 중입니다 — 끝나면 바로 쓸 수 있습니다",
    "no_build": "이 PC 에서는 내장 모델을 아직 쓸 수 없습니다 (지원: Windows 64비트)",
    "no_url": "내려받을 모델 주소가 아직 정해지지 않았습니다",
    "disk": "디스크 공간이 부족합니다",
    "cut": "내려받기가 중간에 끊겼습니다 — 다시 누르면 이어서 받습니다",
    "size": "내려받은 파일의 크기가 다릅니다 — 다시 시도하세요",
    "hash": "내려받은 파일이 원본과 다릅니다 — 다시 시도하세요",
    "net": "내려받지 못했습니다 — 인터넷 연결을 확인하고 다시 시도하세요",
    "archive": "llama-server 묶음을 풀지 못했습니다",
    "start": "대화 모델을 시작하지 못했습니다",
}


class LocalError(Exception):
    """내장 모델을 쓸 수 없는 이유 — str(e) 가 사용자에게 보일 문장. kind: not_ready(503) | failed(502)."""

    def __init__(self, text: str, kind: str = "failed"):
        super().__init__(text)
        self.kind = kind


class _Canceled(Exception):
    pass


# ---------------------------------------------------------------- 무엇을 받을지 (local_llm.json)

@lru_cache(maxsize=1)
def manifest() -> dict:
    return json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))


def platform_key() -> str:
    arch = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(arch, arch)
    return f"{sys.platform}-{arch}"


def _build() -> Optional[dict]:
    return ((manifest().get("server") or {}).get("builds") or {}).get(platform_key())


def base_dir() -> Path:
    return C.DATA_DIR / "llm"


def model_path() -> Optional[Path]:
    over = C.setting("F9_MODEL_FILE")
    if over:
        return Path(over)
    name = (manifest().get("model") or {}).get("file")
    return base_dir() / "model" / name if name else None


def server_exe() -> Optional[Path]:
    over = C.setting("F9_LLAMA_SERVER")
    if over:
        return Path(over)
    b = _build()
    if not b:
        return None
    return base_dir() / "server" / str(manifest()["server"]["version"]) / b["exe"]


def _model_url() -> str:
    return C.setting("F9_MODEL_URL") or str((manifest().get("model") or {}).get("url") or "")


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ok_mark(p: Path) -> Path:
    return p.with_name(p.name + ".ok")


def _model_ready() -> bool:
    p = model_path()
    if p is None or not p.is_file():
        return False
    if C.setting("F9_MODEL_FILE"):
        return True
    m = manifest()["model"]
    ok = _read_json(_ok_mark(p))               # 지문은 받을 때 한 번 본다 — 2GB 를 켤 때마다 다시 읽지 않는다
    return ok.get("sha256") == m.get("sha256") and ok.get("bytes") == m.get("bytes") == p.stat().st_size


def _server_ready() -> bool:
    exe = server_exe()
    if exe is None or not exe.is_file():
        return False
    return bool(C.setting("F9_LLAMA_SERVER")) or (exe.parent / ".ok").is_file() or _find_ok(exe)


def _find_ok(exe: Path) -> bool:
    """실행 파일이 묶음 안 하위 폴더에 있는 경우(맥 tar) — 버전 폴더의 .ok 를 본다."""
    root = base_dir() / "server" / str(manifest()["server"]["version"])
    return (root / ".ok").is_file() and root in exe.parents


def usable() -> bool:
    """모델 파일과 llama-server 가 둘 다 준비됐는가 (서버가 떠 있는지는 보지 않는다)."""
    try:
        return _model_ready() and _server_ready()
    except Exception:                          # noqa: BLE001 — 깨진 local_llm.json 등: 대화만 잠그고 앱은 살린다
        return False


def blocker() -> Optional[str]:
    """내려받기를 시작할 수 없는 이유. 없으면 None."""
    if not _server_ready() and _build() is None:
        return TEXT["no_build"]
    if not _model_ready() and not _model_url():
        return TEXT["no_url"]
    return None


# ---------------------------------------------------------------- 상태

_lock = threading.RLock()
_dl: dict[str, Any] = {"thread": None, "cancel": threading.Event(), "what": None, "done": 0, "total": 0, "error": None}
_srv: dict[str, Any] = {"proc": None, "port": None, "key": None, "starting": False, "error": None, "job": None, "log": None}
_start_lock = threading.Lock()


def _downloading() -> bool:
    t = _dl["thread"]
    return t is not None and t.is_alive()


def status() -> dict:
    """화면이 그릴 상태 — state: unsupported | absent | downloading | ready | starting | running
    progress(내려받는 중): {what: server|model|verify, done, total} · error: 마지막 실패 문장"""
    m = manifest().get("model") or {}
    out: dict[str, Any] = {"model": {"name": m.get("name"), "bytes": m.get("bytes")}}
    with _lock:
        if _downloading():
            out["state"] = "downloading"
            out["progress"] = {"what": _dl["what"], "done": int(_dl["done"]), "total": int(_dl["total"])}
            return out
        err = _dl["error"] or _srv["error"]
        if usable():
            p = _srv["proc"]
            out["state"] = "starting" if _srv["starting"] else ("running" if p is not None and p.poll() is None else "ready")
        else:
            why = blocker()
            out["state"] = "unsupported" if why else "absent"
            if why:
                out["message"] = why
        if err:
            out["error"] = err
    return out


def not_ready_text() -> str:
    if _downloading():
        return TEXT["downloading"]
    return blocker() or TEXT["absent"]


# ---------------------------------------------------------------- 내려받기

def _ssl_context() -> ssl.SSLContext:
    """OS 신뢰 저장소(Windows 인증서 저장소 · 맥 키체인)를 쓴다 — 다른 기능과 같은 처리. truststore 가 없으면 기본값."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:                          # noqa: BLE001
        return ssl.create_default_context()


def _check_url(url: str) -> None:
    u = urlsplit(url)
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        return
    raise LocalError(TEXT["no_url"], "not_ready")


def _sha256(path: Path, total: int) -> str:
    h = hashlib.sha256()
    with _lock:
        _dl.update(what="verify", done=0, total=total)
    with open(path, "rb") as f:
        while True:
            if _dl["cancel"].is_set():
                raise _Canceled()
            chunk = f.read(CHUNK * 4)
            if not chunk:
                break
            h.update(chunk)
            _dl["done"] += len(chunk)
    return h.hexdigest()


def _fetch(url: str, part: Path, size: int, sha256: str, what: str) -> None:
    """url → part. 이미 받은 만큼은 Range 로 이어 받고, 다 받으면 크기와 sha256 을 본다. 틀리면 part 를 지우고 실패."""
    _check_url(url)
    part.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    with _lock:
        _dl.update(what=what, done=have, total=size)
    if have < size:
        if shutil.disk_usage(part.parent).free < (size - have) + FREE_MARGIN:
            need = (size - have + FREE_MARGIN) / 1e9
            raise LocalError(f"{TEXT['disk']} (약 {need:.1f}GB 필요)")
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60, context=_ssl_context()) as r:
                if have and getattr(r, "status", 200) != 206:
                    have = 0                               # 서버가 Range 를 무시했다 — 처음부터 다시 쓴다
                    _dl["done"] = 0
                with open(part, "ab" if have else "wb") as f:
                    while True:
                        if _dl["cancel"].is_set():
                            raise _Canceled()
                        chunk = r.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        _dl["done"] = have
                        if have > size:
                            break
        except urllib.error.HTTPError as e:
            if e.code == 416:                              # 범위를 벗어남 — 받아 둔 조각이 맞지 않는다
                part.unlink(missing_ok=True)
            raise LocalError(f"{TEXT['net']} (HTTP {e.code})") from e
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError, ssl.SSLError, http.client.HTTPException) as e:
            raise LocalError(TEXT["net"]) from e                # 받은 만큼(part)은 남는다 — 다음에 이어 받는다
    got = part.stat().st_size
    if got < size:
        raise LocalError(TEXT["cut"])                      # part 는 남긴다 — 다음에 이어 받는다
    if got > size:
        part.unlink(missing_ok=True)
        raise LocalError(TEXT["size"])
    if _sha256(part, size) != sha256.lower():
        part.unlink(missing_ok=True)
        raise LocalError(TEXT["hash"])


def _extract(archive: Path, dest: Path) -> None:
    """zip · tar.gz 를 dest 에 푼다 — 임시 폴더에 푼 뒤 한 번에 바꾼다. 밖으로 나가는 경로가 있으면 풀지 않는다."""
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    root = tmp.resolve()
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    target = (tmp / info.filename).resolve()
                    if target != root and root not in target.parents:
                        raise LocalError(TEXT["archive"])
                z.extractall(tmp)
        else:
            with tarfile.open(archive) as t:
                t.extractall(tmp, filter="data")           # 밖으로 나가는 경로·특수 파일을 막는다 (Python 3.12)
    except (OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise LocalError(TEXT["archive"]) from e
    except LocalError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    shutil.rmtree(dest, ignore_errors=True)
    os.replace(tmp, dest)


def _prune(folder: Path, keep: set[str]) -> None:
    """folder 안에서 keep 에 없는 것을 지운다 — 모델·llama-server 를 새 버전으로 바꾼 뒤 옛 파일(수 GB)이 남지 않게."""
    try:
        for p in folder.iterdir():
            if p.name in keep:
                continue
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
    except OSError:
        pass


def _get_server() -> None:
    b = _build()
    if b is None:
        raise LocalError(TEXT["no_build"], "not_ready")
    version = str(manifest()["server"]["version"])
    dest = base_dir() / "server" / version
    part = base_dir() / "server" / f"{version}.download.part"
    _fetch(b["url"], part, int(b["bytes"]), b["sha256"], "server")
    _extract(part, dest)
    if not (dest / b["exe"]).is_file():
        shutil.rmtree(dest, ignore_errors=True)
        raise LocalError(TEXT["archive"])
    if sys.platform != "win32":
        os.chmod(dest / b["exe"], 0o755)
    (dest / ".ok").write_text(json.dumps({"sha256": b["sha256"], "bytes": b["bytes"]}), encoding="utf-8")
    part.unlink(missing_ok=True)
    _prune(dest.parent, {dest.name})                       # 옛 버전 폴더·받다 만 조각


def _get_model() -> None:
    m = manifest()["model"]
    final = base_dir() / "model" / m["file"]
    part = final.with_name(final.name + ".part")
    url = _model_url()
    if not url:
        raise LocalError(TEXT["no_url"], "not_ready")
    _fetch(url, part, int(m["bytes"]), m["sha256"], "model")
    os.replace(part, final)
    _ok_mark(final).write_text(json.dumps({"sha256": m["sha256"], "bytes": m["bytes"]}), encoding="utf-8")
    _prune(final.parent, {final.name, _ok_mark(final).name})   # 옛 모델 파일


def _download_all() -> None:
    try:
        if not _server_ready():
            _get_server()
        if not _model_ready():
            _get_model()
    except _Canceled:
        pass
    except LocalError as e:
        with _lock:
            _dl["error"] = str(e)
    except OSError as e:
        with _lock:
            _dl["error"] = TEXT["disk"] if e.errno == errno.ENOSPC else f"파일을 쓰지 못했습니다 ({e.strerror or type(e).__name__})"
    except Exception as e:                                 # noqa: BLE001 — 스레드가 조용히 죽지 않게 문장으로 남긴다
        with _lock:
            _dl["error"] = f"{TEXT['net']} ({type(e).__name__})"


def start_download() -> dict:
    """llama-server 와 모델을 받기 시작한다(이미 받는 중·다 받았으면 그대로). 진행은 status() 로 본다."""
    with _lock:
        if not usable() and not _downloading():
            why = blocker()
            if why:
                raise LocalError(why, "not_ready")
            _dl.update(cancel=threading.Event(), what="server", done=0, total=0, error=None)
            t = threading.Thread(target=_download_all, name="f9-llm-download", daemon=True)
            _dl["thread"] = t
            t.start()
    return status()


def cancel_download() -> dict:
    """받던 것을 멈춘다 — 받아 둔 조각(.part)은 남겨 다음에 이어 받는다."""
    t = _dl["thread"]
    _dl["cancel"].set()
    if t is not None and t.is_alive():
        t.join(timeout=10)
    return status()


# ---------------------------------------------------------------- 서버 (llama-server)

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _int_setting(name: str, default: int) -> int:
    try:
        return int(C.setting(name) or default)
    except ValueError:
        return default


def server_args(exe: Path, model: Path, port: int) -> list[str]:
    """llama-server 명령 — 키는 명령줄이 아니라 환경변수(LLAMA_API_KEY)로 준다(프로세스 목록에 보이지 않게)."""
    args = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), *map(str, manifest().get("args") or [])]
    args += ["-c", str(_int_setting("F9_LLAMA_CTX", 8192))]
    idle = _int_setting("F9_LLAMA_IDLE", 600)
    if idle > 0:
        args += ["--sleep-idle-seconds", str(idle)]
    threads = _int_setting("F9_LLAMA_THREADS", 0)
    if threads > 0:
        args += ["-t", str(threads)]
    return args


def _health(port: int, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:                                      # noqa: BLE001 — 아직 올리는 중(503)·연결 거부
        return False


def _log_tail(n: int = 3) -> str:
    try:
        lines = (base_dir() / "server.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return " / ".join(x.strip()[-160:] for x in lines[-n:] if x.strip())


def _kill_job_on_close(proc: subprocess.Popen) -> Any:
    """Windows — 자식을 '핸들이 닫히면 끝나는' Job 에 넣는다. 사이드카가 강제로 끝나도 llama-server 가 남지 않는다."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _Io(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000     # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))   # 9 = ExtendedLimitInformation
        ok = ok and k32.AssignProcessToJobObject(job, int(proc._handle))                    # noqa: SLF001
        if not ok:
            k32.CloseHandle(job)
            return None
        return job                                         # 이 핸들을 쥐고 있는 동안만 자식이 산다
    except Exception:                                      # noqa: BLE001 — 못 묶어도 atexit 의 stop() 이 끈다
        return None


def _close_job(job: Any) -> None:
    if job and sys.platform == "win32":
        try:
            import ctypes
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(job))
        except Exception:                                  # noqa: BLE001
            pass


def _kill_stale() -> None:
    """맥·리눅스 — 지난 실행이 강제로 끝나며 남긴 llama-server 가 있으면 끈다 (Windows 는 Job 이 막는다)."""
    pidfile = base_dir() / "server.pid"
    if sys.platform != "win32" and pidfile.is_file():
        try:
            pid = int(pidfile.read_text(encoding="utf-8").strip())
            name = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=5).stdout
            if "llama-server" in name:
                os.kill(pid, 15)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    pidfile.unlink(missing_ok=True)


def _spawn() -> None:
    exe, model = server_exe(), model_path()
    assert exe is not None and model is not None
    _kill_stale()
    base_dir().mkdir(parents=True, exist_ok=True)
    log_path = base_dir() / "server.log"
    try:
        if log_path.stat().st_size > 5 * 1024 * 1024:
            os.replace(log_path, log_path.with_name("server.log.1"))
    except OSError:
        pass
    port, key = _free_port(), secrets.token_urlsafe(24)
    log = open(log_path, "ab")                             # noqa: SIM115 — 서버가 사는 동안 쓴다
    env = dict(os.environ, LLAMA_API_KEY=key)
    kw: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": subprocess.STDOUT, "cwd": str(exe.parent), "env": env}
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(server_args(exe, model, port), **kw)
    except OSError as e:
        log.close()
        raise LocalError(f"{TEXT['start']} ({e.__class__.__name__})") from e
    with _lock:
        _srv.update(proc=proc, port=port, key=key, log=log, job=_kill_job_on_close(proc), error=None)
    try:
        (base_dir() / "server.pid").write_text(str(proc.pid), encoding="utf-8")
    except OSError:
        pass
    end = time.monotonic() + START_TIMEOUT
    while time.monotonic() < end:
        if proc.poll() is not None:
            tail = _log_tail()
            stop()
            raise LocalError(f"{TEXT['start']}" + (f" — {tail}" if tail else ""))
        if _health(port):
            return
        time.sleep(0.3)
    stop()
    raise LocalError(f"{TEXT['start']} (준비되지 않음)")


def ensure_running() -> tuple[str, str]:
    """(base_url, api_key) — 떠 있지 않으면 띄우고 준비될 때까지 기다린다. 못 쓰면 LocalError."""
    with _start_lock:                                      # 동시에 온 요청은 한 서버를 같이 기다린다
        with _lock:
            p, port, key = _srv["proc"], _srv["port"], _srv["key"]
        if p is not None and p.poll() is None and port and key:
            return f"http://127.0.0.1:{port}/v1", key
        if p is not None:
            stop()                                         # 죽은 서버의 흔적을 치우고 다시 띄운다
        if not usable():
            raise LocalError(not_ready_text(), "not_ready")
        with _lock:
            _srv["starting"] = True
        try:
            _spawn()
        except LocalError as e:
            with _lock:
                _srv["error"] = str(e)
            raise
        finally:
            with _lock:
                _srv["starting"] = False
        return f"http://127.0.0.1:{_srv['port']}/v1", _srv["key"]


def stop() -> None:
    """llama-server 를 끈다. 여러 번 불러도 되고 예외를 내지 않는다 (atexit · 서버가 응답하지 않을 때)."""
    with _lock:
        proc, log, job = _srv["proc"], _srv["log"], _srv["job"]
        _srv.update(proc=None, port=None, key=None, log=None, job=None)
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:                                  # noqa: BLE001
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:                              # noqa: BLE001
                pass
    _close_job(job)
    if log is not None:
        try:
            log.close()
        except OSError:
            pass
    try:
        (base_dir() / "server.pid").unlink(missing_ok=True)
    except OSError:
        pass


atexit.register(stop)
