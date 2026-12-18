# Catspiracy Wrapped

Collects our OSRS clan chat all year so we can make a clan "Wrapped" in December.

Members run the RuneLite Plugin Hub plugin **Chat Logger** (by Hexagon, Sololegends),
which has a "Remote Submission" feature: every 5 seconds it POSTs batches of clan
chat messages (JSON) to an endpoint with an `Authorization` header.
Plugin source: https://github.com/hex-agon/chat-logger (Plugin Hub pins commit `26b6db5`).

## How it fits together

```
Members' RuneLite (Chat Logger plugin)
        │  HTTPS POST /chat, Authorization: <clan password>
        ▼
Cloudflare Tunnel  (clanchat.<domain> → http://localhost:8787)
        ▼
receiver.py in Docker on a home Ubuntu server → data/clan_chat.db (SQLite)
        ▼
stats.py  → the Wrapped stats       backup.py → nightly copy to another disk
```

## Files

- `receiver.py` – tiny HTTP server (Python standard library only). Checks the
  password against `keys.json`, keeps only messages from our clan chat, dedupes
  on (id, sender, message), saves to SQLite. `GET /` shows counts
  (received, saved, guest_dropped, bad_auth since restart).
- `docker-compose.yml` – runs it on `127.0.0.1:8787` (python:3.13-slim image).
- `keys.example.json` – copy to `keys.json` and set the password.
- `stats.py` – builds the stats (yappers, gz, pets, drops, collection log, etc.).
- `backup.py` – nightly SQLite backup, run by cron.

## Current problem

Only messages from **my own** RuneLite client are arriving.

- My client → works (status page `received`/`saved` go up).
- Beta testers' clients → nothing arrives. `bad_auth` stays at 0, so their
  requests aren't reaching the receiver at all (a wrong password would be counted).
- When I log out, "messages stored" stops going up even when testers are online
  and the clan is chatting.
- A tester's settings screenshot looks right: Remote Clan Chat ticked, Endpoint
  `https://clanchat.<domain>/chat`, Authorization filled in.
- Cloudflare dashboard → Security → Events, filtered to the clanchat host: nothing
  blocked or challenged.
- My client and the server are on the same home network; testers are elsewhere
  (US/EU/AU).

Ideas not yet ruled out: something on the testers' side (plugin not actually
sending), Cloudflare/DNS for testers, or something specific to how my own client
reaches the tunnel.
