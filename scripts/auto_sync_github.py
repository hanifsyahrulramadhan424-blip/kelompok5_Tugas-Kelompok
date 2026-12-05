r"""Auto-sync dua arah proyek ke GitHub secara otomatis tanpa pop-up.

Fitur:
- Mengecek perubahan lokal & update dari GitHub setiap 5 detik (default).
- Memakai `git ls-remote` ringan untuk mendeteksi commit baru di GitHub sebelum `pull`.
- Aman di background (`pythonw.exe` + CREATE_NO_WINDOW + GCM_INTERACTIVE=never).
- Single-instance mutex di Windows agar tidak ada proses ganda yang bentrok.
- Log tersimpan di `debug_dumps/auto_sync.log` (diabaikan oleh `.gitignore`).

Cara menjalankan manual:
    .\.venv\Scripts\python.exe scripts\auto_sync_github.py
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
LOG_FILE = REPO_DIR / "debug_dumps" / "auto_sync.log"
INTERVAL_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
DEBOUNCE_SECONDS = 2
REMOTE_NAME = "origin"
MAX_LOG_BYTES = 1_000_000

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOSTNAME = socket.gethostname()
GIT_ENV = {
    **os.environ,
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
}
_MUTEX_HANDLE = None


def log(msg: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now}] {msg}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > MAX_LOG_BYTES:
            backup = LOG_FILE.with_suffix(".log.old")
            if backup.exists():
                backup.unlink()
            LOG_FILE.rename(backup)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except OSError:
            pass


def acquire_single_instance_lock() -> bool:
    """Pastikan hanya ada satu proses auto-sync yang berjalan untuk repo ini."""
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
    return last_error != 183  # ERROR_ALREADY_EXISTS


def run_git(*args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=REPO_DIR,
            env=GIT_ENV,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            args=["git", *args],
            returncode=124,
            stdout="",
            stderr=f"Perintah git timeout setelah {timeout} detik.",
        )


def is_git_busy() -> str | None:
    git_dir = REPO_DIR / ".git"
    if (git_dir / "index.lock").exists():
        return "index.lock aktif"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return "rebase sedang berlangsung/konflik"
    if (git_dir / "MERGE_HEAD").exists():
        return "merge sedang berlangsung/konflik"
    return None


def get_current_branch() -> str | None:
    res = run_git("rev-parse", "--abbrev-ref", "HEAD")
    if res.returncode != 0:
        return None
    branch = res.stdout.strip()
    return None if not branch or branch == "HEAD" else branch


def get_head_sha() -> str | None:
    res = run_git("rev-parse", "HEAD")
    return res.stdout.strip() if res.returncode == 0 else None


def get_remote_sha(branch: str) -> str | None:
    res = run_git("ls-remote", REMOTE_NAME, f"refs/heads/{branch}", timeout=15)
    if res.returncode != 0 or not res.stdout.strip():
        return None
    return res.stdout.strip().split()[0]


def get_ahead_count(branch: str) -> int:
    res = run_git("rev-list", "--count", f"{REMOTE_NAME}/{branch}..HEAD")
    if res.returncode != 0:
        return 0
    try:
        return int(res.stdout.strip())
    except ValueError:
        return 0


def abort_rebase_if_active() -> None:
    git_dir = REPO_DIR / ".git"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        run_git("rebase", "--abort")


def pull_rebase(branch: str) -> bool:
    pull = run_git("-c", "core.editor=true", "pull", "--rebase", REMOTE_NAME, branch)
    if pull.returncode != 0:
        err = (pull.stderr or pull.stdout).strip()
        abort_rebase_if_active()
        log(f"PERINGATAN pull --rebase gagal (akan dicoba lagi nanti): {err}")
        return False
    log(f"PULL: perubahan terbaru dari {REMOTE_NAME}/{branch} berhasil ditarik.")
    return True


def push_if_ahead(branch: str) -> None:
    ahead = get_ahead_count(branch)
    if ahead <= 0:
        return
    push = run_git("push", REMOTE_NAME, branch)
    if push.returncode == 0:
        log(f"SUKSES: {ahead} commit otomatis ter-push ke {REMOTE_NAME}/{branch}.")
    else:
        log(f"GAGAL push: {(push.stderr or push.stdout).strip()}")


def sync_once() -> None:
    busy = is_git_busy()
    if busy:
        log(f"LEWATI: repositori sedang {busy}.")
        return

    branch = get_current_branch()
    if not branch:
        log("LEWATI: HEAD detached atau branch tidak ditemukan.")
        return

    status = run_git("status", "--porcelain")
    if status.returncode != 0:
        log(f"ERROR git status: {status.stderr.strip()}")
        return

    if status.stdout.strip():
        snapshot = status.stdout
        time.sleep(DEBOUNCE_SECONDS)
        status2 = run_git("status", "--porcelain")
        if status2.returncode == 0 and status2.stdout != snapshot and status2.stdout.strip():
            time.sleep(DEBOUNCE_SECONDS)

        log("Perubahan lokal terdeteksi, sinkronisasi ke GitHub...")
        add_res = run_git("add", "-A")
        if add_res.returncode != 0:
            log(f"ERROR git add: {add_res.stderr.strip()}")
            return

        if run_git("diff", "--cached", "--quiet").returncode == 1:
            now_short = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            commit = run_git("commit", "-m", f"Auto-sync ({now_short}) [{HOSTNAME}]")
            if commit.returncode != 0:
                log(f"INFO commit dilewati: {(commit.stdout or commit.stderr).strip()}")
                return
            log("COMMIT: perubahan lokal berhasil di-commit.")

        if pull_rebase(branch):
            push_if_ahead(branch)
        return

    # Tidak ada perubahan lokal: cek cepat apakah commit di GitHub berbeda dengan lokal
    local_sha = get_head_sha()
    remote_sha = get_remote_sha(branch)
    if remote_sha and local_sha and remote_sha != local_sha:
        if pull_rebase(branch):
            push_if_ahead(branch)


def main() -> None:
    if not acquire_single_instance_lock():
        return

    log(f"Auto-Sync GitHub dimulai (interval {INTERVAL_SECONDS}s) pada {REPO_DIR}")
    try:
        while True:
            sync_once()
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        log("Auto-Sync dihentikan.")


if __name__ == "__main__":
    main()
