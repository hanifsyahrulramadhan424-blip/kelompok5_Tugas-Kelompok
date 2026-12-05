r"""Auto-sync perubahan folder proyek ke GitHub secara otomatis tanpa pop-up.

Cara menjalankan (background tanpa jendela):
    .\.venv\Scripts\pythonw.exe scripts\auto_sync_github.py
Log aktivitas tersimpan di: debug_dumps/auto_sync.log (diabaikan oleh .gitignore).
"""

from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import time

REPO_DIR = Path(__file__).resolve().parent.parent
LOG_FILE = REPO_DIR / "debug_dumps" / "auto_sync.log"
INTERVAL_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 30

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GIT_ENV = {
    **os.environ,
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
}


def log(msg: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now}] {msg}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if sys.stdout:
        try:
            print(line, flush=True)
        except Exception:
            pass


def run_git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_DIR,
        env=GIT_ENV,
        capture_output=True,
        text=True,
        creationflags=NO_WINDOW,
    )


def sync_once() -> None:
    status = run_git("status", "--porcelain")
    if status.returncode != 0:
        log(f"ERROR git status: {status.stderr.strip()}")
        return

    if not status.stdout.strip():
        # Tetap tarik update terbaru dari anggota lain secara diam-diam
        run_git("-c", "core.editor=true", "pull", "--rebase", "origin", "main")
        return

    log("Perubahan terdeteksi, sinkronisasi ke GitHub...")
    run_git("add", ".")
    now_short = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    commit = run_git("commit", "-m", f"Auto-sync ({now_short})")
    if commit.returncode != 0:
        log(f"INFO commit dilewati: {(commit.stdout or commit.stderr).strip()}")
        return

    pull = run_git("pull", "--rebase", "origin", "main")
    if pull.returncode != 0:
        log(f"PERINGATAN pull --rebase gagal: {pull.stderr.strip()}")
        # Batalkan rebase yang tertahan agar repo tidak macet
        run_git("rebase", "--abort")
        return

    push = run_git("push", "origin", "main")
    if push.returncode == 0:
        log("SUKSES: perubahan otomatis ter-push ke GitHub.")
    else:
        log(f"GAGAL push: {push.stderr.strip()}")


def main() -> None:
    log(f"Auto-Sync GitHub dimulai (interval {INTERVAL_SECONDS}s) pada {REPO_DIR}")
    try:
        while True:
            sync_once()
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        log("Auto-Sync dihentikan.")


if __name__ == "__main__":
    main()
