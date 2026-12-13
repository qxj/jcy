import atexit
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import ctypes
from ctypes import wintypes


def human_size(num_bytes: int) -> str:
    """将字节数格式化为可读字符串，例如 1536000 -> '1.46 MB'"""
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(num_bytes)
    idx = 0
    while size >= 1024 and idx < len(units) - 1:
        size /= 1024
        idx += 1
    return f"{size:.2f} {units[idx]}"

def check_file_md5(file_path, expect_md5):
    """MD5检查"""
    if not os.path.exists(file_path): return False
    md5 = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""): md5.update(chunk)
    return md5.hexdigest().upper() == (expect_md5 or "").upper()

def ok_result(message):
    return {"ok": True, "message": message }

def err_result(message):
    return {"ok": False, "message": message }


def safe_get(collection, idx, default=0):
    try:
        return collection[idx]
    except:
        return default
    

def parse_numeric(val_str):
    val_str = str(val_str).strip()
    # 如果包含小数点，严格尊重用户的意志，转为 float (保持 .0)
    if '.' in val_str:
        return float(val_str)
    # 如果没有小数点，严格转为纯 int
    return int(val_str)

# 用户在 UAC 对话框点了“否”
ERROR_CANCELLED = 1223
STILL_ACTIVE = 259
SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_HIDE = 0
SW_SHOWNORMAL = 1

_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


_shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
_shell32.ShellExecuteExW.restype = wintypes.BOOL
_shell32.IsUserAnAdmin.restype = wintypes.BOOL
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_kernel32.GetExitCodeProcess.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE

_session = None
_session_guard = threading.Lock()


def is_admin() -> bool:
    try:
        return bool(_shell32.IsUserAnAdmin())
    except Exception:
        return False


def can_write_dir(path) -> bool:
    """探测目录是否能新建文件。os.access 在 Windows 上不可靠。"""
    try:
        fd, name = tempfile.mkstemp(prefix="jcyw_", dir=os.fspath(path))
    except OSError:
        return False
    try:
        os.close(fd)
    finally:
        try:
            os.remove(name)
        except OSError:
            pass
    return True


def is_elevation_error(text: str, winerror: int | None = None) -> bool:
    if winerror in (5, 1314, 740):
        return True
    if not text:
        return False
    lowered = text.lower()
    markers = (
        "privilege",
        "access is denied",
        "elevation",
        "requires administrative",
        "权限",
        "特权",
        "拒绝访问",
    )
    return any(marker in lowered or marker in text for marker in markers)


def program_command(extra_args) -> tuple:
    """返回 (可执行文件, 参数字符串)，用于重新拉起当前程序。"""
    args = [str(item) for item in extra_args]
    if getattr(sys, "frozen", False):
        return sys.executable, subprocess.list2cmdline(args)
    script = os.path.abspath(sys.argv[0])
    return sys.executable, subprocess.list2cmdline([script, *args])


def run_elevated(file: str, params: str = "", show: int = SW_HIDE, wait: bool = True, cwd: str | None = None):
    """以管理员启动程序。

    返回 (ok, code, process_handle)。
    用户拒绝或启动失败时 ok 为 False，code 为 Win32 错误码。
    wait 为 True 时会等到进程结束，code 为退出码，句柄已关闭。
    wait 为 False 时句柄交给调用方关闭。
    """
    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = file
    sei.lpParameters = params or None
    sei.lpDirectory = cwd
    sei.nShow = show
    if not _shell32.ShellExecuteExW(ctypes.byref(sei)):
        return False, ctypes.get_last_error(), None
    if not wait:
        return True, None, sei.hProcess or None
    exit_code = 0
    if sei.hProcess:
        _kernel32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        if _kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code)):
            exit_code = int(code.value)
        _kernel32.CloseHandle(sei.hProcess)
    return True, exit_code, None


def _pid_alive(pid: int) -> bool:
    handle = _kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return int(code.value) == STILL_ACTIVE
    finally:
        _kernel32.CloseHandle(handle)


def _atomic_write(path, text: str):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8-sig")
    os.replace(tmp, path)


def _powershell_exe() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


_WORKER_PS1 = r"""
param(
    [Parameter(Mandatory=$true)][string]$WorkDir,
    [Parameter(Mandatory=$true)][int]$ParentPid
)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText((Join-Path $WorkDir 'worker.pid'), "$PID", $utf8)

function Write-Result($id, $ok, $message) {
    $json = (@{ ok = [bool]$ok; message = [string]$message } | ConvertTo-Json -Compress)
    [System.IO.File]::WriteAllText((Join-Path $WorkDir ("result-" + $id + ".json")), $json, $utf8)
}

while ($true) {
    if (Test-Path -LiteralPath (Join-Path $WorkDir 'stop')) { exit 0 }
    $parent = Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    if (-not $parent) { exit 0 }
    $reqPath = Join-Path $WorkDir 'request.json'
    if (-not (Test-Path -LiteralPath $reqPath)) {
        Start-Sleep -Milliseconds 50
        continue
    }
    try {
        $raw = [System.IO.File]::ReadAllText($reqPath)
        Remove-Item -LiteralPath $reqPath -Force
        $req = $raw | ConvertFrom-Json
        $id = [string]$req.id
        if ($req.op -eq 'mklink') {
            if (-not (Test-Path -LiteralPath ([string]$req.parent))) {
                New-Item -ItemType Directory -Path ([string]$req.parent) -Force | Out-Null
            }
            $cmd = 'mklink /d "' + [string]$req.target + '" "' + [string]$req.source + '"'
            $output = & cmd.exe /c $cmd 2>&1 | Out-String
            Write-Result $id ($LASTEXITCODE -eq 0) $output
        } elseif ($req.op -eq 'mutex') {
            $exe = [string]$req.handle
            $listed = & $exe -a 'Check For Other Instances' -nobanner 2>&1 | Out-String
            foreach ($line in ($listed -split '\r?\n')) {
                $parts = @($line.Split(@(' ', "`t"), [System.StringSplitOptions]::RemoveEmptyEntries))
                if ($parts.Length -ge 6) {
                    & $exe -p $parts[2] -c $parts[5] -y | Out-Null
                }
            }
            Write-Result $id $true '释放互斥体成功'
        } else {
            Write-Result $id $false '未知操作'
        }
    } catch {
        $fallback = 'unknown'
        try { $fallback = [string]$req.id } catch {}
        Write-Result $fallback $false ([string]$_.Exception.Message)
    }
}
"""


class _ElevatedSession:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="jcy-elev-"))
        self._lock = threading.Lock()
        self._last_error = None
        script = self.dir / "worker.ps1"
        script.write_text(_WORKER_PS1, encoding="utf-8-sig")
        self._script = script

    def _alive(self) -> bool:
        pid_file = self.dir / "worker.pid"
        try:
            pid = int(pid_file.read_text(encoding="utf-8-sig").strip())
        except (OSError, ValueError):
            return False
        return _pid_alive(pid)

    def _ensure(self) -> bool:
        if self._alive():
            return True
        params = subprocess.list2cmdline([
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-WindowStyle", "Hidden",
            "-File", str(self._script),
            "-WorkDir", str(self.dir),
            "-ParentPid", str(os.getpid()),
        ])
        ok, code, handle = run_elevated(_powershell_exe(), params, show=SW_HIDE, wait=False)
        if not ok:
            self._last_error = code
            return False
        deadline = time.time() + 90
        try:
            while time.time() < deadline:
                if self._alive():
                    return True
                if handle:
                    exit_code = wintypes.DWORD()
                    if _kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) and int(exit_code.value) != STILL_ACTIVE:
                        self._last_error = int(exit_code.value)
                        return False
                time.sleep(0.1)
        finally:
            if handle:
                _kernel32.CloseHandle(handle)
        self._last_error = self._last_error or 1
        return False

    def call(self, op: dict, timeout: float = 60) -> dict:
        with self._lock:
            if not self._ensure():
                if self._last_error == ERROR_CANCELLED:
                    return {"ok": False, "cancelled": True, "message": "未授予管理员权限"}
                return {"ok": False, "message": f"提权失败（{self._last_error}）"}
            req_id = uuid.uuid4().hex
            payload = dict(op)
            payload["id"] = req_id
            result_path = self.dir / f"result-{req_id}.json"
            _atomic_write(self.dir / "request.json", json.dumps(payload, ensure_ascii=False))
            deadline = time.time() + timeout
            while time.time() < deadline:
                if result_path.exists():
                    data = json.loads(result_path.read_text(encoding="utf-8-sig"))
                    try:
                        result_path.unlink()
                    except OSError:
                        pass
                    return data
                if not self._alive():
                    return {"ok": False, "message": "提权进程已退出"}
                time.sleep(0.05)
            return {"ok": False, "message": "提权操作超时"}

    def stop(self):
        try:
            (self.dir / "stop").write_text("1", encoding="ascii")
        except OSError:
            pass


def shutdown_elevated_worker():
    global _session
    with _session_guard:
        session = _session
        _session = None
    if session is not None:
        session.stop()


def _safe_link_path(path: str) -> str:
    text = str(path)
    if any(char in text for char in '"\r\n%&|<>^'):
        raise ValueError(f"路径包含不支持的字符: {text}")
    return text


def _mklink_direct(parent_dir: str, target: str, source: str) -> dict:
    try:
        parent_dir = _safe_link_path(parent_dir)
        target = _safe_link_path(target)
        source = _safe_link_path(source)
        if not os.path.exists(parent_dir):
            os.makedirs(parent_dir)
        command = f'mklink /d "{target}" "{source}"'
        output = subprocess.check_output(command, shell=True, stderr=subprocess.STDOUT, text=True)
        return {"ok": True, "message": output}
    except PermissionError as exc:
        return {"ok": False, "needs_elevation": True, "message": str(exc)}
    except subprocess.CalledProcessError as exc:
        output = exc.output or str(exc)
        return {"ok": False, "needs_elevation": is_elevation_error(output), "message": output}
    except OSError as exc:
        text = str(exc)
        needs = is_elevation_error(text, getattr(exc, "winerror", None))
        return {"ok": False, "needs_elevation": needs, "message": text}
    except ValueError as exc:
        return {"ok": False, "needs_elevation": False, "message": str(exc)}


def call_elevated(op: dict) -> dict:
    """当前进程已是管理员时直接执行，否则交给一次性授权后常驻的提权进程。"""
    if is_admin():
        return _dispatch_local(op)
    global _session
    with _session_guard:
        if _session is None:
            _session = _ElevatedSession()
        session = _session
    return session.call(op)


def _dispatch_local(op: dict) -> dict:
    name = op.get("op")
    if name == "mklink":
        result = _mklink_direct(op["parent"], op["target"], op["source"])
        result.pop("needs_elevation", None)
        return result
    if name == "mutex":
        ok = release_game_mutex()
        return {"ok": ok, "message": "释放互斥体成功" if ok else "释放互斥体失败"}
    return {"ok": False, "message": f"未知操作: {name}"}


def make_directory_link(parent_dir: str, target: str, source: str) -> dict:
    """创建目录符号链接。普通权限能够成功时不弹 UAC。"""
    direct = _mklink_direct(parent_dir, target, source)
    if direct.get("ok") or is_admin() or not direct.get("needs_elevation"):
        direct.pop("needs_elevation", None)
        return direct
    elevated = call_elevated({
        "op": "mklink",
        "parent": parent_dir,
        "target": target,
        "source": source,
    })
    elevated.pop("needs_elevation", None)
    return elevated


def release_game_mutex() -> bool:
    """关闭 D2R 的单实例互斥体。调用方需要已具备管理员权限。"""
    from jcy_paths import HANDLE64_PATH
    try:
        cmd_list = [str(HANDLE64_PATH), "-a", "Check For Other Instances", "-nobanner"]
        print(f"执行命令: {' '.join(cmd_list)}")
        result = subprocess.run(
            cmd_list, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5,
        )
        output = result.stdout or ""
        for line in output.splitlines():
            parts = line.split()
            if len(parts) >= 6:
                pid, handle = parts[2], parts[5]
                subprocess.run(
                    [str(HANDLE64_PATH), "-p", pid, "-c", handle, "-y"],
                    stdout=subprocess.DEVNULL,
                    timeout=5,
                )
        return True
    except subprocess.TimeoutExpired:
        print("调用 handle64 超时")
        return False
    except Exception as exc:
        print(f"释放互斥体失败: {exc}")
        return False


atexit.register(shutdown_elevated_worker)


def run_release_mutex() -> bool:
    if is_admin():
        ok = release_game_mutex()
        print("释放互斥体成功" if ok else "释放互斥体失败")
        return ok
    from jcy_paths import HANDLE64_PATH
    result = call_elevated({"op": "mutex", "handle": str(HANDLE64_PATH)})
    if result.get("cancelled"):
        print("已取消管理员授权")
        return False
    print(result.get("message") or ("释放互斥体成功" if result.get("ok") else "释放互斥体失败"))
    return bool(result.get("ok"))


__all__ = [
    'human_size',
    'check_file_md5',
    'ok_result',
    'err_result',
    'safe_get',
    'parse_numeric',
    'is_admin',
    'can_write_dir',
    'is_elevation_error',
    'run_elevated',
    'program_command',
    'make_directory_link',
    'run_release_mutex',
    'shutdown_elevated_worker',
    'ERROR_CANCELLED',
]

