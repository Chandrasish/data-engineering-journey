# Billion Dollar XI

A local-first browser investment game powered by a **pure-Python game engine** and hardened local web server. Every participant gets **$500 million** in 2016/17 to invest in an 11-player football portfolio (4-3-3), built up one season at a time. The most valuable portfolio at the final valuation in summer 2026 wins.

---

## How to Run & Play

No third-party Python packages are required — the server and game engine use only the Python standard library.

### Option 1: Windows Quick Launch
Double-click **`Play_Game.bat`**. It automatically detects the repository `.venv` (or falls back to `python` / `py`), starts the local server, and opens the game in your default browser.

### Option 2: Command Line (Windows / macOS / Linux)
```powershell
cd "python\Billion Dollar XI"
python app.py
```
This binds a local server on `http://localhost:8000/` (or the next available port up to `8049`) and opens your default browser automatically.

> **Auto-shutdown:** Closing the browser tab (or 90 seconds of inactivity) safely shuts down the background Python server.

---

## Players
2–4 participants, in any mix of **humans and bots** (easy, normal, or hard). With several humans on one device, it plays as **pass-and-play**:
- Before each private turn (a signing or a transfer window), a "pass the device to X" screen appears.
- Each squad is visible only to its owner. In season reviews, every player has a "view privately" button.
- The log and participant list only show generic entries like *"Alice signed a Defender"*.
- Signings go in rounds: one signing each per round, and the first pick rotates every round (e.g. `A B | B A | A B…` for 2 players; `A B C | B C A | C A B…` for 3). The rotation carries into transfer windows.

---

## Online Play (Friends in Other Places)
1. **Host:** Open the game, choose **Host an online game**, enter your name, and click **Create room**. You'll get a 5-character room code.
2. Add bots if you like, and share the room code with your friends.
3. **Friends:** Open the game, choose **Join an online game**, enter their name, and enter the code.
4. Once everyone is in, the host clicks **Start the game**.

How it works:
- **The host's Python server runs the game.** Each friend's browser receives only that player's own rendered state, so nobody can inspect another player's squad.
- **Connections are peer-to-peer** via self-hosted `peerjs.min.js` ([PeerJS](https://peerjs.com)). Its public signaling server only introduces browsers to each other; everyone playing online needs an internet connection, while local pass-and-play works offline.
- **Reconnecting:** If a friend disconnects, they can rejoin with the same code to reclaim their seat, or the host can hand the seat to a bot.
- **Season reviews:** Everyone clicks "Ready" (the host can continue without an away player).
- **Host tab:** The host must keep their browser tab open; closing it ends the game for everyone.
- *Note:* Strict office/school networks may block WebRTC peer-to-peer connections; home Wi-Fi and mobile data normally work.

---

## Game Modes
Pick a mode on the home screen (or in the online room, as host) before starting:

- **⏱ Timer mode** *(default)*: You have **30 seconds** for each signing. If time runs out, the first affordable player in the pool is signed automatically (or the turn is skipped if you cannot afford any).
- **🔭 Scout mode**: No timer. On the signing screen, each prospect's **league, age, and avg rating are locked**. Unlock any of them by paying from your spendable cash (excluding cash reserved for remaining open slots). Prices rise with total unlocks made over the game:

  | Unlock # | 1–5 | 6–10 | 11 | 12 | 13 | … |
  |---|---|---|---|---|---|---|
  | Cost | $10m | $15m | $17m | $19m | $21m | +$2m each |

  Scouting fees are tracked in your panel and final results and reduce your remaining cash. Only the player who paid sees an unlocked stat. Pricing logic lives in `scout_price()` in `game.py`.

---

## Rules
1. **Sign players every season:** 2 in 2016/17, then 1 per season through 2025/26 (`PICK_SCHEDULE = [2, 1, 1, 1, 1, 1, 1, 1, 1, 1]`), building an 11-player 4-3-3 squad. Each **position** is picked at random from your open slots. You may skip a signing to keep cash; the slot carries over.
2. **Hidden prospects:** Each signing offers **5 hidden players**. You see their age, league, season stats (apps, goals, assists, clean sheets, average rating), and price (market value) — never their name, nationality, or club.
3. 🔒 **Everything stays sealed:** Signed players appear as `"Signing #n"` until the end. Bot squads remain hidden.
4. **Transfer windows (`2019/20`, `2023/24`, `2025/26`):** Sell up to 2 players blind (current market value is revealed only after the sale), then sign a replacement for each open slot or keep the cash.
5. **Final valuation (summer 2026):** Every player, value, and season-by-season history is revealed. **Portfolio = cash + squad value**. Highest portfolio wins.

---

## Architecture & Security (`app.py`)
- Binds strictly to loopback (`127.0.0.1`) so the server is never exposed to the local network.
- Enforces `Origin` / `Referer` / `Sec-Fetch-Site` checks on state-modifying `POST` requests.
- Serves a strict route whitelist (`/`, `/index.html`, `/styles.css`, `/peerjs.min.js`, `/api/state`, `/api/action`, `/api/new_game`, `/api/ping`, `/api/shutdown`) to prevent directory traversal or source disclosure.
- Enforces a 64 KB request payload limit and defensive headers (`CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`).

---

## Files

| File | Purpose |
|---|---|
| `app.py` | Hardened local Python HTTP server, API endpoints, and browser launcher |
| `game.py` | Core game engine: state, rules, bot AI, transfer windows, scouting, private HTML rendering |
| `data.py` | Player dataset (121 players × 10 seasons + 2026 final value) and 33 league codes |
| `index.html` | Frontend shell and PeerJS multiplayer UI |
| `styles.css` | Application styling |
| `peerjs.min.js` | Self-hosted PeerJS library for WebRTC online multiplayer |
| `Play_Game.bat` | Windows one-click launcher |

---

## Data (`data.py`)
`data.py` holds approximate Transfermarkt market values (€m, shown 1:1 as $m) and season stats across 121 players. To edit or add players, follow the `P(...)` format:

```python
P("Name", "Country", "GK|DEF|MID|FWD", birthYear, finalValue2026, [
  # one row per season 2016/17..2025/26, or None if not yet a senior regular
  ["Club", "LEAGUE_CODE", marketValue, apps, goals, assists, cleanSheets, avgRating],
  ...
])
```

A good source of real historical data is the open [transfermarkt-datasets](https://github.com/dcaribou/transfermarkt-datasets) project.
