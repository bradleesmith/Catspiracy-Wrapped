#!/usr/bin/env python3
"""
Clan chat receiver for the RuneLite "Chat Logger" plugin (Remote Submission).
Server version: runs in Docker, saves to data/clan_chat.db.

Settings come from environment variables (set in docker-compose.yml):
    CLAN_NAME   only messages from this clan chat are saved (guest chats dropped)
    PORT        port to listen on inside the container (default 8787)
    DATA_DIR    where clan_chat.db lives (default /app/data)
Passwords live in keys.json: {"password": "who it belongs to", ...}
keys.json is re-read on every request, so you can add or remove keys
without restarting.
"""

import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CLAN_NAME = os.environ.get("CLAN_NAME", "")
PORT = int(os.environ.get("PORT", "8787"))
DATA_DIR = Path(os.environ.get("DATA_DIR", Path(__file__).with_name("data")))
KEYS_PATH = Path(os.environ.get("KEYS_PATH", Path(__file__).with_name("keys.json")))
MAX_BODY = 1_000_000          # the plugin sends at most 30 messages at a time
# Several members send the same message, and each client gives it a different
# id. A message from the same sender with the same text in the same chat that
# arrived within this many seconds is treated as a copy and not saved again.
DUPLICATE_SECONDS = 10

DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "clan_chat.db"
LOCK = threading.Lock()


def key(name):
    return re.sub(r"[\s_\-\u00a0]+", " ", (name or "").lower()).strip()


def init_db():
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")       # safe to back up / read while running
    con.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            row_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            msg_id       INTEGER,
            timestamp    TEXT,
            chat_type    TEXT,
            chat_name    TEXT,
            sender       TEXT,
            rank         INTEGER,
            message      TEXT,
            received_at  TEXT,
            submitted_by TEXT,
            -- Broadcasts reuse the id of the previous chat message, so the id
            -- alone isn't unique: dedupe on id + sender + message.
            UNIQUE (msg_id, sender, message)
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_dupe ON messages (sender, message, received_at)")
    con.commit()
    return con


CON = init_db()
STATS = {"received": 0, "saved": 0, "duplicates": 0, "guest_dropped": 0, "bad_auth": 0}


def load_keys():
    try:
        return json.loads(KEYS_PATH.read_text())
    except Exception as e:
        print(f"Can't read {KEYS_PATH.name}: {e}", flush=True)
        return {}


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def _reply(self, code, text=""):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        who = load_keys().get(self.headers.get("Authorization", ""))
        if not who:
            STATS["bad_auth"] += 1
            return self._reply(401, "bad auth")

        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            return self._reply(413, "too big")
        try:
            entries = json.loads(self.rfile.read(length))
            assert isinstance(entries, list)
        except Exception:
            return self._reply(400, "expected a JSON list")

        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        cutoff = (now_dt - timedelta(seconds=DUPLICATE_SECONDS)).isoformat()
        saved = guest = dupes = 0
        with LOCK:
            for e in entries:
                if not isinstance(e, dict):
                    continue
                if CLAN_NAME and key(e.get("chatName")) != key(CLAN_NAME):
                    guest += 1
                    continue
                if CON.execute(
                    "SELECT 1 FROM messages WHERE sender = ? AND message = ? AND chat_name = ? "
                    "AND received_at >= ? LIMIT 1",
                    (e.get("sender"), e.get("message"), e.get("chatName"), cutoff),
                ).fetchone():
                    dupes += 1
                    continue
                cur = CON.execute(
                    "INSERT OR IGNORE INTO messages (msg_id, timestamp, chat_type, chat_name, "
                    "sender, rank, message, received_at, submitted_by) VALUES (?,?,?,?,?,?,?,?,?)",
                    (e.get("id"), e.get("timestamp"), e.get("chatType"), e.get("chatName"),
                     e.get("sender"), e.get("rank"), e.get("message"), now, who),
                )
                saved += cur.rowcount
            CON.commit()
        STATS["received"] += len(entries)
        STATS["saved"] += saved
        STATS["guest_dropped"] += guest
        STATS["duplicates"] += dupes
        self._reply(200, "ok")

    def _status_allowed(self):
        # https://your-address/status?key=YOURPASSWORD shows who is submitting
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        k = parse_qs(u.query).get("key", [""])[0]
        return u.path == "/status" and k in load_keys()

    def do_GET(self):
        # Health page: https://your-address/  (no password needed, shows counts only)
        with LOCK:
            total = CON.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            last = CON.execute("SELECT MAX(received_at) FROM messages").fetchone()[0]
            senders = CON.execute(
                "SELECT submitted_by, COUNT(*), MAX(received_at) FROM messages "
                "WHERE received_at > strftime('%Y-%m-%dT%H:%M:%S', 'now', '-1 day') GROUP BY submitted_by"
            ).fetchall() if self._status_allowed() else []
        text = (f"receiver running\nmessages stored: {total:,}\nlast message: {last}\n"
                f"since restart: {STATS}\n")
        if senders:
            text += "\nsubmitting in the last 24h (key owner, new messages, last seen):\n"
            text += "".join(f"  {w}: {n:,}  {t}\n" for w, n, t in senders)
        self._reply(200, text)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Listening on port {PORT}, clan '{CLAN_NAME or 'ANY'}', db {DB_PATH}", flush=True)
    if not load_keys():
        print("WARNING: no keys in keys.json - every submission will be refused", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
