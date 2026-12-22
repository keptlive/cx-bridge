"""Locks and process checks that survive a killed owner (stdlib only)."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl

# Lock one byte far past the file's content, so Windows can still read the content.
_LOCK_OFFSET = 1 << 30
# Set in every provider's environment to the job's ID.
TAG_VARIABLE = "CX_BRIDGE_JOB"


class FileLock:
    """Exclusive lock owned by an open file. The OS drops it when the owner dies.

    The file itself is never removed: its presence means nothing, and unlinking
    it would let two owners lock two different files at one path.
    """

    def __init__(self, path):
        self.path = Path(path)
        self._fd = None

    def acquire(self, timeout=0.0):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                return True
            except (BlockingIOError, PermissionError):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    os.close(fd)
                    return False
                time.sleep(min(0.02, remaining))
            except BaseException:
                os.close(fd)
                raise

    def write(self, text):
        """Describe the owner. Only valid while the lock is held."""
        os.lseek(self._fd, 0, os.SEEK_SET)
        os.ftruncate(self._fd, 0)
        os.write(self._fd, text.encode("utf-8"))

    def release(self):
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            if os.name == "nt":
                os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def _start_marker(pid):
    """Something that differs between two processes that reuse one PID, or None."""
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        except OSError:
            return None
        fields = stat.rsplit(")", 1)[1].split()
        return None if fields[0] in ("Z", "X") else f"{boot}:{fields[19]}"
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
                return None
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return None
            return f"{times[0].dwHighDateTime}:{times[0].dwLowDateTime}"
        finally:
            kernel.CloseHandle(handle)
    result = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True)
    state, _, started = result.stdout.strip().partition(" ")
    return None if not started or state.startswith("Z") else started.strip()


def identify(pid, tag=None):
    return {"pid": pid, "start": _start_marker(pid), "platform": sys.platform, "tag": tag}


def _tagged_groups(tag):
    """Process groups with a live member started for this job, found by TAG_VARIABLE (Linux only)."""
    if not tag or not sys.platform.startswith("linux"):
        return set()
    groups, wanted = set(), f"{TAG_VARIABLE}={tag}".encode()
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            if wanted not in Path(entry.path, "environ").read_bytes().split(b"\0"):
                continue
            fields = Path(entry.path, "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if fields[0] not in ("Z", "X"):
            groups.add(int(fields[2]))
    return groups


def find_tagged(tag):
    """A provider whose runner died before it could record the PID."""
    groups = _tagged_groups(tag)
    return {"pid": min(groups), "start": None, "platform": sys.platform, "tag": tag} if groups else None


def is_alive(identity):
    """True while the recorded process, or children it left behind, still exist."""
    if not isinstance(identity, dict) or type(identity.get("pid")) is not int or identity.get("platform") != sys.platform:
        return False
    current = _start_marker(identity["pid"])
    if current is not None and current == identity.get("start"):
        return True
    # The leader is gone and its number may have been reused. Only the tag proves a group is ours.
    return bool(_tagged_groups(identity.get("tag")))


def kill_tree(identity):
    """Kill a recorded provider and its children; never a process that reused its PID."""
    if not is_alive(identity):
        return False
    groups = _tagged_groups(identity.get("tag"))  # children may have started groups of their own
    if _start_marker(identity["pid"]) == identity.get("start") is not None:
        groups.add(identity["pid"])
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(identity["pid"]), "/T", "/F"], capture_output=True)
    else:
        for group in groups:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return True
