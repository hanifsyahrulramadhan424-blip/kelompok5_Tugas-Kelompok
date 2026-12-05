"""Auto-sync perubahan folder proyek ke GitHub secara otomatis di latar belakang.

Fitur:
- Memantau perubahan file lokal setiap beberapa detik (dengan debounce singkat).
- Menarik (pull) update terbaru dari GitHub secara berkala maupun sebelum push.
- Aman untuk dijalankan di background lewat Windows Task Scheduler (`pythonw.exe`)
  tanpa memunculkan jendela terminal yang berkedip.
- Log tersimpan di `debug_dumps\\auto_sync.log` (diabaikan oleh `.gitignore`) agar tidak memicu commit berulang.

Cara menjalankan manual:
    .\\.venv\\Scripts\\python.exe scripts\\auto_sync_github.py
Tekan Ctrl + C untuk menghentikan.
"""

from __future__ import annotations

import ctypes
from datetime import datetime
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

REPO_DIR = Path(__file__).resolve().parent.parent
CHECK_INTERVAL_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
REMOTE_FETCH_INTERVAL_SECONDS = 60
DEBOUNCE_SECONDS = 4
REMOTE_NAME = "origin"
MAX_LOG_BYTES = 1_000_000

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_HOSTNAME = socket.gethostname()
_MUTEX_HANDLE = None


<<<<<<< HEAD
def get_log_path() -> Path:
    log_dir = REPO_DIR / "debug_dumps"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "auto_sync.log"
=======
def run_git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_DIR,
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
>>>>>>> f5562a7 (Auto-sync (2026-12-05 19:52:34))


LOG_FILE = get_log_path()


def log(message: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now}] {message}"
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except OSError:
            pass
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_BYTES:
            backup = LOG_FILE.with_suffix(".log.old")
            if backup.exists():
                backup.unlink()
            LOG_FILE.rename(backup)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def acquire_single_instance_lock() -> bool:
    """Pastikan hanya satu instance auto-sync berjalan untuk repositori ini."""
    global _MUTEX_HANDLE
    if os.name != "nt":
        return True
    safe_name = REPO_DIR.name.replace("\\", "_").replace(" ", "_")
    mutex_name = f"Local\\AutoSyncGitHub_{safe_name}"
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, mutex_name)
    if not handle:
        return True
    last_error = kernel32.GetLastError()
    _MUTEX_HANDLE = handle
    ERROR_ALREADY_EXISTS = 183
    return last_error != ERROR_ALREADY_EXISTS


def run_git(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.run(
            ["git", *args],
            cwd=REPO_DIR,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            args=["git", *args],
            returncode=124,
            stdout="",
            stderr=f"Perintah git timeout setelah {timeout} detik.",
        )


def is_git_busy_or_conflicted() -> str | None:
    git_dir = REPO_DIR / ".git"
    if (git_dir / "index.lock").exists():
        return "index.lock aktif (git lain sedang berjalan)"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return "proses rebase sedang berlangsung/konflik"
    if (git_dir / "MERGE_HEAD").exists():
        return "proses merge sedang berlangsung/konflik"
    return None


def get_current_branch() -> str | None:
    res = run_git("rev-parse", "--abbrev-ref", "HEAD")
    if res.returncode != 0:
        return None
    branch = res.stdout.strip()
    return None if not branch or branch == "HEAD" else branch


def get_ahead_behind(branch: str) -> tuple[int, int] | None:
    res = run_git("rev-list", "--left-right", "--count", f"{REMOTE_NAME}/{branch}...HEAD")
    if res.returncode != 0:
        return None
    parts = res.stdout.strip().split()
    if len(parts) != 2:
        return None
    try:
        behind = int(parts[0])
        ahead = int(parts[1])
        return ahead, behind
    except ValueError:
        return None


def abort_rebase_if_active() -> None:
    git_dir = REPO_DIR / ".git"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        run_git("rebase", "--abort")


def pull_if_behind(branch: str, *, use_rebase: bool) -> bool:
    fetch = run_git("fetch", REMOTE_NAME, branch)
    if fetch.returncode != 0:
        log(f"[PERINGATAN] git fetch gagal: {fetch.stderr.strip()}")
        return False

    counts = get_ahead_behind(branch)
    if counts is None:
        return True
    _, behind = counts
    if behind == 0:
        return True

    args = ["pull", "--rebase" if use_rebase else "--ff-only", REMOTE_NAME, branch]
    pull = run_git(*args)
    if pull.returncode != 0:
        err = pull.stderr.strip() or pull.stdout.strip()
        if use_rebase:
            abort_rebase_if_active()
        log(f"[PERINGATAN] git pull gagal/konflik (akan dicoba lagi nanti): {err}")
        return False

    log(f"[PULL] Berhasil menarik {behind} commit terbaru dari {REMOTE_NAME}/{branch}.")
    return True


def push_if_ahead(branch: str) -> None:
    counts = get_ahead_behind(branch)
    if counts is None:
        return
    ahead, _ = counts
    if ahead == 0:
        return

    push = run_git("push", REMOTE_NAME, branch)
    if push.returncode == 0:
        log(f"[SUKSES] {ahead} commit otomatis ter-push ke {REMOTE_NAME}/{branch}.")
    else:
        err = push.stderr.strip() or push.stdout.strip()
        log(f"[GAGAL] git push gagal: {err}")


def sync_once(last_fetch_at: float) -> float:
    busy_reason = is_git_busy_or_conflicted()
    if busy_reason:
        log(f"[LEWATI] Repositori sibuk/konflik: {busy_reason}")
        return last_fetch_at

    branch = get_current_branch()
    if not branch:
        log("[LEWATI] HEAD sedang detached atau branch tidak ditemukan.")
        return last_fetch_at

    status = run_git("status", "--porcelain")
    if status.returncode != 0:
        log(f"[ERROR] git status gagal: {status.stderr.strip()}")
        return last_fetch_at

    if status.stdout.strip():
        # Debounce singkat agar edit cepat/multi-file terkumpul dalam satu commit
        snapshot = status.stdout
        time.sleep(DEBOUNCE_SECONDS)
        status2 = run_git("status", "--porcelain")
        if status2.returncode == 0 and status2.stdout != snapshot and status2.stdout.strip():
            time.sleep(DEBOUNCE_SECONDS)

        log("Perubahan lokal terdeteksi, melakukan auto-commit & sync...")
        add_res = run_git("add", "-A")
        if add_res.returncode != 0:
            log(f"[ERROR] git add gagal: {add_res.stderr.strip()}")
            return last_fetch_at

        staged = run_git("diff", "--cached", "--quiet")
        if staged.returncode == 1:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            commit = run_git("commit", "-m", f"Auto-sync ({now}) [{_HOSTNAME}]")
            if commit.returncode != 0:
                msg = commit.stderr.strip() or commit.stdout.strip()
                log(f"[INFO] Commit dilewati: {msg}")
                return last_fetch_at
            log("[COMMIT] Perubahan lokal berhasil di-commit.")

        if pull_if_behind(branch, use_rebase=True):
            push_if_ahead(branch)
        return time.monotonic()

    # Tidak ada perubahan lokal: cek apakah ada commit tertunda untuk di-push atau update dari GitHub
    now_mono = time.monotonic()
    if now_mono - last_fetch_at >= REMOTE_FETCH_INTERVAL_SECONDS:
        if pull_if_behind(branch, use_rebase=True):
            push_if_ahead(branch)
        return now_mono

    return last_fetch_at


def main() -> None:
    if not acquire_single_instance_lock():
        log("Instance auto-sync lain sudah berjalan. Keluar.")
        return

    log(f"Auto-Sync GitHub aktif pada: {REPO_DIR}")
    log(
        f"Interval cek lokal: {CHECK_INTERVAL_SECONDS}s | "
        f"Cek remote: {REMOTE_FETCH_INTERVAL_SECONDS}s | Log: {LOG_FILE}"
    )

    last_fetch_at = 0.0
    try:
        while True:
            last_fetch_at = sync_once(last_fetch_at)
            time.sleep(CHECK_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        log("Auto-Sync dihentikan.")


if __name__ == "__main__":
    main()
