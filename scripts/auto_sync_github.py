"""Auto-sync perubahan folder proyek ke GitHub secara otomatis setiap N detik.

Cara menjalankan:
    .\.venv\Scripts\python.exe scripts\auto_sync_github.py
Tekan Ctrl + C untuk menghentikan.
"""

from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time

REPO_DIR = Path(__file__).resolve().parent.parent
INTERVAL_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 30


def run_git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_DIR,
        capture_output=True,
        text=True,
    )


def sync_once() -> None:
    status = run_git("status", "--porcelain")
    if status.returncode != 0:
        print(f"[ERROR] git status gagal: {status.stderr.strip()}")
        return

    if not status.stdout.strip():
        return

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] Perubahan terdeteksi, melakukan auto-sync ke GitHub...")

    run_git("add", ".")
    commit = run_git("commit", "-m", f"Auto-sync ({now})")
    if commit.returncode != 0:
        print(f"  [INFO] Commit dilewati: {commit.stdout.strip() or commit.stderr.strip()}")
        return

    pull = run_git("pull", "--rebase", "origin", "main")
    if pull.returncode != 0:
        print(f"  [PERINGATAN] git pull --rebase konflik/gagal:\n{pull.stderr.strip()}")
        return

    push = run_git("push", "origin", "main")
    if push.returncode == 0:
        print(f"  [SUKSES] Perubahan otomatis ter-push ke GitHub!")
    else:
        print(f"  [GAGAL] git push gagal:\n{push.stderr.strip()}")


def main() -> None:
    print(f"Auto-Sync GitHub aktif pada: {REPO_DIR}")
    print(f"Memantau perubahan setiap {INTERVAL_SECONDS} detik... (Tekan Ctrl + C untuk berhenti)\n")
    try:
        while True:
            sync_once()
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\nAuto-Sync dihentikan.")


if __name__ == "__main__":
    main()
