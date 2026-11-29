"""
Billion Dollar XI — Game Engine (Pure Python)

Handles state, rules, bot AI, multi-human turn progression,
transfer windows, scouting mode, and per-player private HTML rendering.
"""

import math
import random
import html
from data import PLAYERS, LEAGUES

# ================= CONFIG =================
SEASONS = ["2016/17", "2017/18", "2018/19", "2019/20", "2020/21", "2021/22", "2022/23", "2023/24", "2024/25", "2025/26"]
START_YEAR = 2016
WINDOWS = [3, 7, 9]                      # transfer windows: 2019/20, 2023/24, 2025/26
FINAL = len(SEASONS)                   # pseudo-season index for the final valuation (10)
FINAL_LABEL = "Final valuation (summer 2026)"
FORMATION = {"GK": 1, "DEF": 4, "MID": 3, "FWD": 3}   # 4-3-3
POS_ORDER = ["GK", "DEF", "MID", "FWD"]
POS_NAME = {"GK": "Goalkeeper", "DEF": "Defender", "MID": "Midfielder", "FWD": "Forward"}
BUDGET = 500                           # $500 million
PICK_SCHEDULE = [2, 1, 1, 1, 1, 1, 1, 1, 1, 1]
SQUAD_SIZE = 11
POOL_SIZE = 5
MAX_SALES = 2
RESERVE_PER_SLOT = 5                   # $m held back for each open slot
LETTERS = ["A", "B", "C", "D", "E"]
BOT_NAMES = ["Robo Capital", "Algo Athletic", "Silicon Rovers", "Quant United"]

BY_ID = {p["id"]: p for p in PLAYERS}

def scout_price(n):
    return 10 if n < 5 else 15 if n < 10 else 15 + 2 * (n - 9)

SCOUT_STATS = {"league": "League", "age": "Age", "rating": "Avg rating"}

# ================= HELPERS =================
def fmt(m):
    if abs(m) >= 1000:
        return f"${m / 1000:.2f}bn"
    return f"${round(m * 10) / 10}m"

def fmt_delta(d):
    return ("+" if d >= 0 else "−") + fmt(abs(d))

def pct(now, base):
    if not base:
        return "—"
    sign = "+" if now >= base else "−"
    return f"{sign}{abs(round(((now - base) / base) * 100))}%"

def cls(d):
    return "up" if d > 0 else "down" if d < 0 else ""

def esc(s):
    return html.escape(str(s if s is not None else ""))

def season_label(s):
    return "Summer 2026" if s >= FINAL else SEASONS[s]

def row(pid, s):
    p = BY_ID[pid]
    si = min(s, FINAL - 1)
    r = p["s"][si]
    if not r:
        return None
    club, lg, val, apps, g, a, cs, rating = r
    val_out = p["now"] if s >= FINAL else val
    return {
        "club": club,
        "league": LEAGUES.get(lg, lg),
        "value": val_out,
        "apps": apps,
        "g": g,
        "a": a,
        "cs": cs,
        "rating": rating
    }

def age(pid, s):
    return START_YEAR + s - BY_ID[pid]["born"]

def value(pid, s):
    r = row(pid, s)
    return r["value"] if r else 0

def short_name(n):
    parts = n.split(" ")
    return parts[-1] if len(parts) > 1 and len(n) > 12 else n

# ================= GAME ENGINE CLASS =================
class BillionDollarGame:
    def __init__(self):
        self.started = False
        self.game_mode = "timer"  # 'timer' or 'scout'
        self.season = 0
        self.phase = ""          # 'pick', 'deal', 'sell', 'report', 'end'
        self.mode = "signing"     # 'signing' or 'window'
        self.round_no = 0
        self.order = []
        self.turn_idx = 0
        self.actor = 0
        self.pool = []
        self.pick_pos = None
        self.last_deal = None
        self.sales = 0
        self.last_sale = None
        self.sell_queue = []
        self.ready_set = set()   # Tracks which humans are ready in report phase
        self.history = []
        self.log = []
        self.teams = []
        self.setup_rows = [
            {"name": "Player 1", "type": "human", "diff": "normal"},
            {"name": BOT_NAMES[0], "type": "bot", "diff": "normal"}
        ]

    def add_log(self, msg):
        self.log.insert(0, {"yr": season_label(self.season), "msg": msg})

    def new_game(self, entries, game_mode="timer"):
        self.started = True
        self.game_mode = game_mode if game_mode in ("timer", "scout") else "timer"
        self.season = 0
        self.phase = ""
        self.mode = "signing"
        self.round_no = 0
        self.order = []
        self.turn_idx = 0
        self.actor = 0
        self.pool = []
        self.pick_pos = None
        self.last_deal = None
        self.sales = 0
        self.last_sale = None
        self.sell_queue = []
        self.ready_set = set()
        self.history = []
        self.log = []

        if not isinstance(entries, list) or len(entries) < 2:
            entries = self.setup_rows
        entries = entries[:4]

        self.teams = []
        for i, e in enumerate(entries):
            if not isinstance(e, dict):
                e = {}
            raw_name = str(e.get("name", f"Player {i+1}")).strip()
            clean_name = raw_name[:20] if raw_name else f"Player {i+1}"
            p_type = "bot" if e.get("type") == "bot" else "human"
            p_diff = e.get("diff", "normal")
            if p_diff not in ("easy", "normal", "hard"):
                p_diff = "normal"

            self.teams.append({
                "id": i,
                "name": clean_name,
                "type": p_type,
                "diff": p_diff,
                "budget": BUDGET,
                "squad": [],
                "sold": [],
                "signings": 0,
                "quota": 0,
                "scout_bills": 0,
                "scout_count": 0,
                "scouted": {}
            })

        mode_label = "⏱ Timer mode" if self.game_mode == "timer" else "🔭 Scout mode"
        names_str = ", ".join(f"{t['name']} ({'Human' if t['type']=='human' else 'Bot · ' + t['diff']})" for t in self.teams)
        self.add_log(f"New game ({mode_label}): {names_str}. Everyone starts with {fmt(BUDGET)}.")
        self.start_season_signings()

    def get_team(self, tid):
        if 0 <= tid < len(self.teams):
            return self.teams[tid]
        return self.teams[0]

    def humans(self):
        return [t for t in self.teams if t["type"] == "human"]

    def owned_set(self):
        return {x["pid"] for t in self.teams for x in t["squad"]}

    def count_pos(self, team, pos):
        return sum(1 for x in team["squad"] if BY_ID[x["pid"]]["pos"] == pos)

    def open_slots(self, team):
        return SQUAD_SIZE - len(team["squad"])

    def squad_value(self, team):
        return sum(value(x["pid"], self.season) for x in team["squad"])

    def net_worth(self, team):
        return team["budget"] + self.squad_value(team)

    def max_spend(self, team):
        return team["budget"] - RESERVE_PER_SLOT * max(0, self.open_slots(team) - 1)

    def random_open_pos(self, team):
        slots = []
        for p in POS_ORDER:
            for _ in range(self.count_pos(team, p), FORMATION[p]):
                slots.append(p)
        return random.choice(slots) if slots else None

    def target_size(self, s):
        return min(SQUAD_SIZE, sum(PICK_SCHEDULE[:s + 1]))

    def set_quotas(self):
        for t in self.teams:
            t["quota"] = max(0, self.target_size(self.season) - len(t["squad"]))

    def draw_pool(self, pos, team):
        owned = self.owned_set()
        avail = [p for p in PLAYERS if p["pos"] == pos and p["s"][self.season] is not None and p["id"] not in owned]
        random.shuffle(avail)
        pool = [p["id"] for p in avail[:POOL_SIZE]]
        mx = self.max_spend(team)
        if pool and not any(value(pid, self.season) <= mx for pid in pool):
            cheap = [p["id"] for p in avail[POOL_SIZE:] if value(p["id"], self.season) <= mx]
            if cheap:
                pool[-1] = random.choice(cheap)
        return pool

    def buy(self, team, pid):
        price = value(pid, self.season)
        team["budget"] -= price
        team["signings"] += 1
        tag = f"#{team['signings']}"
        team["squad"].append({"pid": pid, "paid": price, "season": self.season, "tag": tag})
        p = BY_ID[pid]
        self.add_log(f"{team['name']} signed a {POS_NAME[p['pos']]}.")

    def sell(self, team, pid):
        x = next((q for q in team["squad"] if q["pid"] == pid), None)
        if not x:
            return 0
        price = value(pid, self.season)
        team["budget"] += price
        team["squad"] = [q for q in team["squad"] if q["pid"] != pid]
        team["sold"].append({**x, "sold_for": price, "sold_season": self.season})
        p = BY_ID[pid]
        self.add_log(f"{team['name']} sold a {POS_NAME[p['pos']]}.")
        return price

    def record_history(self):
        self.history.append({
            "label": season_label(self.season),
            "worth": [self.net_worth(t) for t in self.teams]
        })

    # ================= BOT AI =================
    def growth_score(self, pid):
        r = row(pid, self.season)
        a = age(pid, self.season)
        age_f = 20 if a <= 20 else 12 if a <= 23 else 4 if a <= 26 else -6 if a <= 29 else -16
        return age_f + (r["rating"] - 6.9) * 25 + min(r["apps"], 30) / 3

    def bot_choose(self, team, pool):
        mx = self.max_spend(team)
        aff = [pid for pid in pool if value(pid, self.season) <= mx]
        if not aff:
            return None
        if team["diff"] == "easy" and random.random() < 0.5:
            return random.choice(aff)
        target = team["budget"] / max(1, self.open_slots(team))
        w = 1.3 if team["diff"] == "hard" else 1.0

        def score(pid):
            price = value(pid, self.season)
            sc = self.growth_score(pid) * w
            if price > target * 1.3:
                sc -= ((price - target) / target) * 10
            return sc + random.random() * 4

        return max(aff, key=score)

    def bot_sell(self, team):
        if team["diff"] == "easy":
            return
        threshold = 8 if team["diff"] == "hard" else 9
        candidates = []
        for x in team["squad"]:
            a = age(x["pid"], self.season)
            v = value(x["pid"], self.season)
            gain = (v - x["paid"]) / x["paid"] if x["paid"] else 0
            r = row(x["pid"], self.season)
            rating = r["rating"] if r else 6.8
            s = (10 if a >= 31 else 5 if a >= 29 else 0) + (5 if gain >= 0.5 else 0) + (4 if rating < 6.8 else 0) + (4 if gain <= -0.4 and a >= 27 else 0)
            if s >= threshold:
                candidates.append((x["pid"], s))
        candidates.sort(key=lambda o: o[1], reverse=True)
        for pid, _ in candidates[:MAX_SALES]:
            self.sell(team, pid)

    def bot_turn(self, team, pos):
        team["quota"] -= 1
        pool = self.draw_pool(pos, team)
        pid = self.bot_choose(team, pool)
        if pid:
            self.buy(team, pid)
        else:
            self.add_log(f"{team['name']} couldn't sign a {POS_NAME[pos]} and skipped.")

    # ================= TURNS & PHASES =================
    def start_season_signings(self):
        self.mode = "signing"
        self.set_quotas()
        self.add_log(f"— {SEASONS[self.season]} signings: {PICK_SCHEDULE[self.season]} each (squads grow to {self.target_size(self.season)}). —")
        self.next_round()

    def has_pick(self, t):
        return t["quota"] > 0 and self.random_open_pos(t) is not None

    def next_round(self):
        for t in self.teams:
            if not self.has_pick(t):
                t["quota"] = 0
        if not any(self.has_pick(t) for t in self.teams):
            return self.end_signing_stage()
        n = len(self.teams)
        start = self.round_no % n
        self.round_no += 1
        self.order = [(start + i) % n for i in range(n)]
        self.turn_idx = 0
        self.next_turn()

    def next_turn(self):
        while self.turn_idx < len(self.order):
            team = self.teams[self.order[self.turn_idx]]
            self.turn_idx += 1
            pos = self.random_open_pos(team) if team["quota"] > 0 else None
            if not pos:
                team["quota"] = 0
                continue
            if team["type"] == "bot":
                self.bot_turn(team, pos)
                continue
            # Human turn
            self.actor = team["id"]
            self.pick_pos = pos
            self.pool = self.draw_pool(pos, team)
            self.phase = "pick"
            return
        self.next_round()

    def human_pick(self, pid, reason="invest"):
        t = self.get_team(self.actor)
        t["quota"] -= 1
        if pid:
            self.buy(t, pid)
            self.last_deal = {"pid": pid}
        else:
            self.last_deal = {"skipped": reason}
            act_text = "kept the cash instead of signing" if reason == "pass" else "couldn't sign anyone and skipped"
            self.add_log(f"{t['name']} {act_text} a {POS_NAME[self.pick_pos]}.")
        self.phase = "deal"

    def scout(self, team, pid, stat):
        key = f"{pid}:{self.season}"
        team["scouted"].setdefault(key, []).append(stat)
        cost = scout_price(team["scout_count"])
        team["budget"] -= cost
        team["scout_bills"] += cost
        team["scout_count"] += 1
        self.add_log(f"Scouted a prospect's {SCOUT_STATS.get(stat, stat).lower()}.")

    def end_signing_stage(self):
        self.actor = None
        if self.season == 0:
            self.record_history()
        if self.season == FINAL - 1:
            self.finish()
        else:
            self.advance_season()

    def advance_season(self):
        self.season += 1
        self.record_history()
        self.add_log(f"— {SEASONS[self.season]} season played. —")
        self.actor = None
        self.ready_set.clear()
        self.phase = "report"

    def after_report(self):
        self.ready_set.clear()
        if self.season in WINDOWS:
            self.open_window()
        else:
            self.start_season_signings()

    def open_window(self):
        self.mode = "window"
        self.add_log(f"— Transfer window {SEASONS[self.season]} opens. —")
        for t in self.teams:
            if t["type"] == "bot":
                self.bot_sell(t)
        self.sell_queue = [t["id"] for t in self.humans()]
        self.next_seller()

    def next_seller(self):
        if not self.sell_queue:
            self.set_quotas()
            return self.start_season_signings()
        self.sales = 0
        self.last_sale = None
        self.actor = self.sell_queue[0]
        self.phase = "sell"

    def done_selling(self):
        if self.sell_queue:
            self.sell_queue.pop(0)
        self.next_seller()

    def finish(self):
        self.season = FINAL
        self.actor = None
        self.record_history()
        self.add_log(f"— {FINAL_LABEL}. —")
        self.phase = "end"

    # ================= DISPATCH ACTIONS =================
    def handle_action(self, act, arg, seat=0):
        if not self.started:
            if act == "new_game" and seat == 0:
                mode = arg.get("mode", "timer") if isinstance(arg, dict) else "timer"
                rows = arg.get("rows", self.setup_rows) if isinstance(arg, dict) else self.setup_rows
                self.new_game(rows, mode)
            return

        is_actor = (seat == self.actor)
        actor_team = self.get_team(self.actor) if (self.actor is not None and 0 <= self.actor < len(self.teams)) else None

        if act == "rescueSkip" and seat == 0:
            if self.phase == "pick":
                self.human_pick(None, "pass")
            elif self.phase == "deal":
                self.next_turn()
            elif self.phase == "sell":
                self.last_sale = None
                self.done_selling()
            elif self.phase == "report":
                for h in self.humans():
                    self.ready_set.add(h["id"])
                self.after_report()
            return

        if act == "invest" and self.phase == "pick" and is_actor and actor_team:
            try:
                pid = int(arg)
            except (ValueError, TypeError):
                return
            if pid in self.pool and pid in BY_ID and value(pid, self.season) <= self.max_spend(actor_team):
                self.human_pick(pid, "invest")

        elif act == "pass" and self.phase == "pick" and is_actor:
            self.human_pick(None, "pass")

        elif act == "scout" and self.phase == "pick" and self.game_mode == "scout" and is_actor and actor_team:
            try:
                parts = str(arg).split(":")
                if len(parts) != 2:
                    return
                pid_str, stat = parts
                pid = int(pid_str)
            except (ValueError, TypeError):
                return
            cost = scout_price(actor_team["scout_count"])
            if stat in SCOUT_STATS and pid in self.pool and pid in BY_ID and self.max_spend(actor_team) >= cost:
                key = f"{pid}:{self.season}"
                if stat not in actor_team["scouted"].get(key, []):
                    self.scout(actor_team, pid, stat)

        elif act == "dealContinue" and self.phase == "deal" and is_actor:
            self.next_turn()

        elif act == "sell" and self.phase == "sell" and is_actor and actor_team:
            if self.sales < MAX_SALES:
                try:
                    pid = int(arg)
                except (ValueError, TypeError):
                    return
                x = next((q for q in actor_team["squad"] if q["pid"] == pid), None)
                if x:
                    price = self.sell(actor_team, pid)
                    self.last_sale = {"tag": x["tag"], "paid": x["paid"], "price": price}
                    self.sales += 1

        elif act == "doneSelling" and self.phase == "sell" and is_actor:
            self.last_sale = None
            self.done_selling()

        elif act == "reportContinue" and self.phase == "report":
            self.ready_set.add(seat)
            human_ids = {t["id"] for t in self.humans()}
            if human_ids.issubset(self.ready_set):
                self.after_report()

        elif act == "playAgain" and seat == 0:
            self.started = False

    # ================= RENDER TO HTML =================
    def render_state(self, me=0):
        if not self.started:
            return {
                "started": False,
                "info": "Setup",
                "timeline": "",
                "left": "<h2>Your portfolio</h2><p class='note'>Set up participants to start.</p>",
                "right": "<h2>Participants</h2><p class='note'>2–4 participants, humans or bots.</p>",
                "history": "<p class='note'>Portfolio totals appear here at the end of the game.</p>",
                "log": "",
                "stage": ""
            }

        return {
            "started": True,
            "info": self.render_header_html(),
            "timeline": self.render_timeline_html(),
            "left": self.render_left_panel_html(me),
            "right": self.render_right_panel_html(me),
            "history": self.render_history_html(),
            "log": self.render_log_html(),
            "stage": self.render_stage_html(me)
        }

    def render_all_states(self):
        if not self.started:
            st = self.render_state(0)
            return {0: st}
        return {t["id"]: self.render_state(t["id"]) for t in self.teams}

    def render_header_html(self):
        what = FINAL_LABEL if self.phase == "end" else "Season review" if self.phase == "report" else "Transfer window" if self.phase == "sell" or self.mode == "window" else "Signings"
        mode_label = "⏱ Timer mode" if self.game_mode == "timer" else "🔭 Scout mode"
        return f"<b>{season_label(self.season)}</b> · {what} · {mode_label}"

    def render_timeline_html(self):
        chips = []
        for i, s in enumerate(SEASONS):
            state = "done" if i < self.season else "now" if i == self.season else ""
            tag = f"+{PICK_SCHEDULE[i]} · Window" if i in WINDOWS else f"+{PICK_SCHEDULE[i]} signing{'s' if PICK_SCHEDULE[i]>1 else ''}"
            chips.append(f"<div class='chip {state}'><span>{s}</span><small>{tag}</small></div>")
        chips.append(f"<div class='chip final {'now' if self.season >= FINAL else ''}'><span>2026</span><small>Final</small></div>")
        return "".join(chips)

    def render_pitch_html(self, team, open_mode=False, hi_pos=None):
        rows_html = []
        for pos in ["FWD", "MID", "DEF", "GK"]:
            players = [x for x in team["squad"] if BY_ID[x["pid"]]["pos"] == pos]
            cells = []
            for i in range(FORMATION[pos]):
                if i < len(players):
                    x = players[i]
                    p = BY_ID[x["pid"]]
                    rr = row(x["pid"], self.season)
                    if open_mode:
                        v = rr["value"] if rr else 0
                        cells.append(f"<div class='slot'><span class='pos'>{pos}</span><span class='nm'>{esc(short_name(p['name']))}</span><span class='val'>{fmt(v)}</span><span class='d {cls(v - x['paid'])}'>{pct(v, x['paid'])}</span></div>")
                    else:
                        cells.append(f"<div class='slot'><span class='pos'>{pos}</span><span class='nm'>{x['tag']}</span><span class='val'>age {age(x['pid'], self.season)}</span><span class='val'>paid {fmt(x['paid'])}</span></div>")
                else:
                    hl = "highlight" if hi_pos == pos else ""
                    cells.append(f"<div class='slot empty {hl}'><span class='pos'>{pos}</span><span>open</span></div>")
            rows_html.append(f"<div class='row'>{''.join(cells)}</div>")
        return f"<div class='pitch'>{''.join(rows_html)}</div>"

    def render_left_panel_html(self, me):
        if self.phase == "end":
            w = max(self.teams, key=lambda t: self.net_worth(t))
            nw = self.net_worth(w)
            return f"<h2>🏆 {esc(w['name'])}</h2><div class='kv'><span>Portfolio total</span><b>{fmt(nw)}</b><span>Return</span><b class='{cls(nw - BUDGET)}'>{pct(nw, BUDGET)}</b></div>{self.render_pitch_html(w, True)}"

        t = self.get_team(me)
        invested = sum(x["paid"] for x in t["squad"])
        hi_pos = self.pick_pos if self.phase == "pick" and self.actor == me else None
        scout_html = f"<span>Scouting bills</span><b>{fmt(t['scout_bills'])}</b>" if self.game_mode == "scout" else ""
        return f"""
        <h2>{esc(t['name'])}</h2>
        <div class="kv">
          <span>Cash</span><b>{fmt(t['budget'])}</b>
          <span>Paid for squad</span><b>{fmt(invested)}</b>
          {scout_html}
          <span>Squad value</span><b>sealed</b>
          <span>Players</span><b>{len(t['squad'])}/11</b>
        </div>
        {self.render_pitch_html(t, False, hi_pos)}"""

    def render_right_panel_html(self, me):
        end = self.phase == "end"
        teams_sorted = sorted(self.teams, key=lambda t: self.net_worth(t), reverse=True) if end else self.teams
        cards = []
        for i, t in enumerate(teams_sorted):
            active = "active" if self.actor == t["id"] and self.phase in ["pick", "deal", "sell"] else ""
            t_label = "Human" if t["type"] == "human" else f"Bot · {t['diff']}"
            you_tag = " (you)" if t["id"] == me else ""
            ready_tag = " ✓" if self.phase == "report" and t["id"] in self.ready_set else " …" if self.phase == "report" and t["type"] == "human" else ""
            nw = self.net_worth(t)
            pos_breakdown = " · ".join(f"{p} {self.count_pos(t, p)}/{FORMATION[p]}" for p in POS_ORDER)
            end_kv = f"<div class='kv'><span>Portfolio</span><b>{fmt(nw)}</b><span>Return</span><b class='{cls(nw - BUDGET)}'>{pct(nw, BUDGET)}</b></div>" if end else ""
            cards.append(f"""
            <div class="pcard {active}">
              <div class="hdr"><b>{'#' + str(i+1) + '. ' if end else ''}{esc(t['name'])}{you_tag}{ready_tag}</b><span class="tag">{t_label}</span></div>
              <div class="note">{pos_breakdown}</div>
              {end_kv}
            </div>""")
        return f"<h2>Participants</h2>{''.join(cards)}" + ("" if end else "<p class='note'>🔒 Squads, cash and values are private until the final valuation.</p>")

    def render_history_html(self):
        if not self.history or self.phase != "end":
            return "<p class='note'>🔒 Portfolio values stay sealed until the final valuation in summer 2026, when the full season-by-season history is revealed.</p>"
        ths = "".join(f"<th class='num'>{esc(t['name'])}</th>" for t in self.teams)
        trs = []
        for h in self.history:
            best = max(h["worth"])
            tds = "".join(f"<td class='num'>{'<b>' + fmt(w) + '</b>' if w == best else fmt(w)}</td>" for w in h["worth"])
            trs.append(f"<tr><td>{h['label']}</td>{tds}</tr>")
        return f"<div class='scroll-x'><table><tr><th>When</th>{ths}</tr>{''.join(trs)}</table></div>"

    def render_log_html(self):
        return "".join(f"<li><span class='yr'>{l['yr']}</span>{esc(l['msg'])}</li>" for l in self.log[:60])

    def render_stage_html(self, me):
        if self.phase == "pick":
            return self.render_pick_html() if me == self.actor else self.render_waiting_html(me)
        if self.phase == "deal":
            return self.render_deal_html() if me == self.actor else self.render_waiting_html(me)
        if self.phase == "sell":
            return self.render_sell_html() if me == self.actor else self.render_waiting_html(me)
        if self.phase == "report":
            return self.render_report_html(me)
        if self.phase == "end":
            return self.render_end_html(me)
        return ""

    def render_waiting_html(self, me):
        actor_t = self.get_team(self.actor)
        doing = f"using the {SEASONS[self.season]} transfer window" if self.phase == "sell" else f"making a {SEASONS[self.season]} signing"
        rescue_btn = f"""<div style="margin-top:16px;">
          <button class="btn ghost small" onclick="sendAction('rescueSkip', '')" title="Skip turn if player disconnected or is inactive">⏩ Skip inactive/disconnected player</button>
        </div>""" if me == 0 else ""
        return f"""
        <div class="handoff">
          <div class="big-emoji">⏳</div>
          <h2>Waiting for {esc(actor_t['name'])}…</h2>
          <p class="sub">{esc(actor_t['name'])} is {doing}. Your squad and cash are on the left.</p>
          {rescue_btn}
        </div>"""

    def render_pick_html(self):
        t = self.get_team(self.actor)
        mx = self.max_spend(t)
        cost = scout_price(t["scout_count"])
        can_scout = mx >= cost
        cards = []
        for i, pid in enumerate(self.pool):
            r = row(pid, self.season)
            over = r["value"] > mx
            # Scout mode unlocks
            key = f"{pid}:{self.season}"
            unlocked = t["scouted"].get(key, []) if self.game_mode == "scout" else ["league", "age", "rating"]

            if "league" in unlocked:
                lg_html = esc(r["league"])
            else:
                lg_html = f"<button class='btn ghost small scout' onclick='sendAction(\"scout\", \"{pid}:league\")' {'disabled' if not can_scout else ''}>🔒 {fmt(cost)}</button>"

            age_val = age(pid, self.season) if "age" in unlocked else f"<button class='btn ghost small scout' onclick='sendAction(\"scout\", \"{pid}:age\")' {'disabled' if not can_scout else ''}>🔒 {fmt(cost)}</button>"
            rtg_val = f"{r['rating']:.1f}" if "rating" in unlocked else f"<button class='btn ghost small scout' onclick='sendAction(\"scout\", \"{pid}:rating\")' {'disabled' if not can_scout else ''}>🔒 {fmt(cost)}</button>"

            stats_items = [("Age", age_val), ("Apps", r["apps"]), ("Goals", r["g"]), ("Assists", r["a"])]
            if self.pick_pos in ("GK", "DEF"):
                stats_items.append(("Clean sheets", r["cs"]))
            stats_items.append(("Avg rating", rtg_val))
            stats_str = "".join(f"<span>{k}</span><b>{v}</b>" for k, v in stats_items)

            btn_disabled = "disabled" if over else ""
            btn_text = "Over budget" if over else "Invest"
            cards.append(f"""
            <div class="prospect {'over' if over else ''}">
              <div class="hdr"><span class="letter">Player {LETTERS[i]}</span><span class="tag">{self.pick_pos}</span></div>
              <div class="league">🏟 {lg_html} · {SEASONS[self.season]}</div>
              <div class="stats">{stats_str}</div>
              <div class="price">{fmt(r['value'])}</div>
              <button class="btn" onclick="sendAction('invest', '{pid}')" {btn_disabled}>{btn_text}</button>
            </div>""")

        title = f"{SEASONS[self.season]} signing (player {len(t['squad']) + 1} of {SQUAD_SIZE}): {POS_NAME[self.pick_pos]}"
        scout_info = f"<p class='note'>🔭 Unlocks cost {fmt(scout_price(t['scout_count']))}. Only you see what you unlock. Bills: <b>{fmt(t['scout_bills'])}</b></p>" if self.game_mode == "scout" else ""
        timer_badge = "<div class='countdown' style='margin-bottom:12px;'><span class='secs' id='pick-timer'>30</span>s remaining</div>" if self.game_mode == "timer" else ""
        return f"""
        <h2>{esc(t['name'])}: {title}</h2>
        <p class="sub">Cash {fmt(t['budget'])} · Spend limit: <b>{fmt(max(0, mx))}</b> ({fmt(RESERVE_PER_SLOT)} reserved per open slot) · {self.open_slots(t)} slot(s) open</p>
        {timer_badge}
        {scout_info}
        <div class="pool">{''.join(cards)}</div>
        <div class="actions">
          <button class="btn ghost" onclick="sendAction('pass', '')">Keep the cash (sign next season instead)</button>
        </div>"""

    def render_deal_html(self):
        t = self.get_team(self.actor)
        d = self.last_deal
        if d and d.get("pid"):
            pid = d["pid"]
            p = BY_ID[pid]
            r = row(pid, self.season)
            x = next((q for q in t["squad"] if q["pid"] == pid), None)
            tag = x["tag"] if x else "#"
            box = f"""<div class="box you"><div class="note">{esc(t['name'])} invested in</div>
              <div class="big">🔒 Signing {tag}</div>
              <div>{POS_NAME[p['pos']]} · {esc(r['league'])} · age {age(pid, self.season)}</div>
              <div class="note">{r['apps']} apps · {r['g']}G {r['a']}A · rating {r['rating']:.1f}</div>
              <div class="price" style="margin-top:6px">{fmt(r['value'])}</div>
              <div class="note">Name, club and future value stay sealed until 2026.</div></div>"""
        else:
            box = f"""<div class="box you"><div class="note">{esc(t['name'])}</div><div class="big">—</div><div>Kept the cash instead of signing.</div></div>"""
        return f"""
        <h2>Deal done</h2>
        <p class="sub">Identities stay sealed until the final valuation.</p>
        <div class="reveal" style="grid-template-columns:1fr">{box}</div>
        <div class="actions"><button class="btn" onclick="sendAction('dealContinue', '')">Continue →</button></div>"""

    def render_sell_html(self):
        t = self.get_team(self.actor)
        left = MAX_SALES - self.sales
        last_sale_str = f"<p class='up'><b>Sold {self.last_sale['tag']} for {fmt(self.last_sale['price'])}</b> ({fmt_delta(self.last_sale['price'] - self.last_sale['paid'])}, {pct(self.last_sale['price'], self.last_sale['paid'])} vs paid).</p>" if self.last_sale else ""

        rows_html = []
        for x in sorted(t["squad"], key=lambda q: POS_ORDER.index(BY_ID[q["pid"]]["pos"])):
            p = BY_ID[x["pid"]]
            r = row(x["pid"], self.season) or {"league": "—", "apps": 0, "g": 0, "a": 0, "cs": 0, "rating": 0.0}
            cs = r["cs"] if p["pos"] in ("GK", "DEF") else "–"
            sell_btn = f"<button class='btn danger small' onclick='sendAction(\"sell\", \"{x['pid']}\")' {'disabled' if left <= 0 else ''}>Sell</button>"
            rows_html.append(f"""<tr>
              <td><b>{x['tag']}</b></td><td>{p['pos']}</td><td class="num">{age(x['pid'], self.season)}</td>
              <td>{esc(r['league'])}</td><td class="num">{r['apps']}</td><td class="num">{r['g']}</td>
              <td class="num">{r['a']}</td><td class="num">{cs}</td><td class="num">{r['rating']:.1f}</td>
              <td class="num">{fmt(x['paid'])}</td><td>{sell_btn}</td>
            </tr>""")

        return f"""
        <h2>Transfer window {SEASONS[self.season]}</h2>
        <p class="sub">Sell up to {MAX_SALES} players ({left} sale(s) left). 🔒 You sell blind: the price is revealed only after selling.</p>
        <div class="kv" style="max-width:320px"><span>Cash</span><b>{fmt(t['budget'])}</b></div>
        {last_sale_str}
        <div class="scroll-x"><table>
          <tr><th>Signing</th><th>Pos</th><th class="num">Age</th><th>League</th><th class="num">Apps</th><th class="num">G</th><th class="num">A</th><th class="num">CS</th><th class="num">Rating</th><th class="num">Paid</th><th></th></tr>
          {''.join(rows_html) or '<tr><td colspan="11" class="note">No players.</td></tr>'}
        </table></div>
        <div class="actions"><button class="btn" onclick="sendAction('doneSelling', '')">Done with sales →</button></div>"""

    def render_report_html(self, me):
        t = self.get_team(me)
        rows_html = []
        for x in sorted(t["squad"], key=lambda q: POS_ORDER.index(BY_ID[q["pid"]]["pos"])):
            p = BY_ID[x["pid"]]
            r = row(x["pid"], self.season) or {"league": "—", "apps": 0, "g": 0, "a": 0, "cs": 0, "rating": 0.0}
            cs = r["cs"] if p["pos"] in ("GK", "DEF") else "–"
            rows_html.append(f"""<tr>
              <td><b>{x['tag']}</b></td><td>{p['pos']}</td><td class="num">{age(x['pid'], self.season)}</td>
              <td>{esc(r['league'])}</td><td class="num">{r['apps']}</td><td class="num">{r['g']}</td>
              <td class="num">{r['a']}</td><td class="num">{cs}</td><td class="num">{r['rating']:.1f}</td>
              <td class="num">{fmt(x['paid'])}</td>
            </tr>""")

        is_ready = (me in self.ready_set)
        waiting_on = [h["name"] for h in self.humans() if h["id"] not in self.ready_set]
        next_btn_label = f"the {SEASONS[self.season]} transfer window 🔁" if self.season in WINDOWS else f"{SEASONS[self.season]} signings →"

        if is_ready:
            action_btn = f"<span class='note'>✓ You're ready. Waiting for {', '.join(esc(n) for n in waiting_on)}…</span>"
        else:
            action_btn = f"<button class='btn' onclick='sendAction(\"reportContinue\", \"\")'>Ready: Go to {next_btn_label}</button>"

        return f"""
        <h2>Season review: {SEASONS[self.season]}</h2>
        <p class="sub">How your signings played this season. 🔒 Names and market values stay sealed until 2026.</p>
        <div class="kv" style="max-width:320px"><span>Cash</span><b>{fmt(t['budget'])}</b><span>Players</span><b>{len(t['squad'])}/11</b></div>
        <div class="scroll-x"><table>
          <tr><th>Signing</th><th>Pos</th><th class="num">Age</th><th>League</th><th class="num">Apps</th><th class="num">G</th><th class="num">A</th><th class="num">CS</th><th class="num">Rating</th><th class="num">Paid</th></tr>
          {''.join(rows_html) or '<tr><td colspan="10" class="note">No players.</td></tr>'}
        </table></div>
        <div class="actions">{action_btn}</div>"""

    def render_end_html(self, me=0):
        ranked = sorted(self.teams, key=lambda t: self.net_worth(t), reverse=True)
        winner = ranked[0]
        trs = []
        for i, t in enumerate(ranked):
            nw = self.net_worth(t)
            trs.append(f"""<tr>
              <td>{i+1}</td><td><b>{esc(t['name'])}</b></td>
              <td class="num">{fmt(t['budget'])}</td><td class="num">{fmt(self.squad_value(t))}</td>
              <td class="num"><b>{fmt(nw)}</b></td><td class="num {cls(nw - BUDGET)}">{pct(nw, BUDGET)}</td>
            </tr>""")

        boxes = []
        for t in ranked:
            p_rows = []
            for x in sorted(t["squad"], key=lambda q: POS_ORDER.index(BY_ID[q["pid"]]["pos"])):
                p = BY_ID[x["pid"]]
                v = value(x["pid"], FINAL)
                final_row = row(x["pid"], FINAL)
                club_name = final_row["club"] if final_row else "—"
                p_rows.append(f"""<tr>
                  <td><span class="note">{x['tag']}</span> <b>{esc(p['name'])}</b><div class="note">{p['pos']} · {esc(p['nat'])} · {esc(club_name)}</div></td>
                  <td class="num">{fmt(x['paid'])}</td><td class="num">{fmt(v)}</td><td class="num {cls(v - x['paid'])}">{pct(v, x['paid'])}</td>
                </tr>""")
            for x in t["sold"]:
                p = BY_ID[x["pid"]]
                p_rows.append(f"""<tr class="sold">
                  <td><span class="note">{x['tag']}</span> {esc(p['name'])} <span class="tag">sold</span></td>
                  <td class="num">{fmt(x['paid'])}</td><td class="num">{fmt(x['sold_for'])}</td><td class="num {cls(x['sold_for'] - x['paid'])}">{pct(x['sold_for'], x['paid'])}</td>
                </tr>""")

            boxes.append(f"""
            <div class="card" style="margin-top:14px">
              <h3>{esc(t['name'])}'s Revealed Portfolio</h3>
              <table><tr><th>Player</th><th class="num">Paid</th><th class="num">Final</th><th class="num">Return</th></tr>{''.join(p_rows)}</table>
            </div>""")

        action_btn = '<button class="btn" onclick="sendAction(\'playAgain\', \'\')">Play again</button>' if me == 0 else '<span class="note" style="font-size:14px;padding:8px 16px;background:var(--panel-2);border-radius:8px;border:1px solid var(--line);">⏳ Waiting for host to start a new game…</span>'
        return f"""
        <div class="banner">🏆 {esc(winner['name'])} wins with {fmt(self.net_worth(winner))}!</div>
        <p class="sub" style="text-align:center">🔓 All player identities, clubs, and values revealed.</p>
        <div class="scroll-x"><table>
          <tr><th>#</th><th>Participant</th><th class="num">Cash</th><th class="num">Squad (summer 2026)</th><th class="num">Portfolio</th><th class="num">Return</th></tr>
          {''.join(trs)}
        </table></div>
        {''.join(boxes)}
        <div class="actions" style="justify-content:center;margin-top:20px">
          {action_btn}
        </div>"""
