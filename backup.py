#!/usr/bin/env python3
"""
Nightly backup of the clan chat database. Safe to run while the receiver is running.
Run by cron:  0 4 * * * /usr/bin/python3 /home/brad/clan-wrapped/backup.py

Keeps the last 30 daily copies plus the copy from the 1st of every month.
"""
import sqlite3
import sys
from datetime import date
from pathlib import Path

SOURCE = Path(__file__).with_name("data") / "clan_chat.db"
BACKUP_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "/mnt/extdrive1/backups/clan-wrapped")
KEEP_DAILY = 30

BACKUP_DIR.mkdir(parents=True, exist_ok=True)
target = BACKUP_DIR / f"clan_chat_{date.today():%Y-%m-%d}.db"

src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
dst = sqlite3.connect(target)
with dst:
    src.backup(dst)          # consistent copy even while messages are arriving
n = dst.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
src.close(); dst.close()
print(f"Backed up {n:,} messages to {target}")

copies = sorted(BACKUP_DIR.glob("clan_chat_*.db"))
for old in copies[:-KEEP_DAILY]:
    if not old.stem.endswith("-01"):      # keep monthly copies forever
        old.unlink()
