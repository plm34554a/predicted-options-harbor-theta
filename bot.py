#!/usr/bin/env python3
"""Live options bot for the predicted-options-all-week-01 race.

Strategy in one paragraph: with gamma=10 the score punishes variance hard,
so this bot keeps risk tiny and long-only. It buys small at-the-money
straddles (call + put) on Deribit BTC/ETH options expiring 2027-01-29 --
long options can only lose the premium paid, there is no short leg, no
leverage and therefore no liquidation path -- and, during a regular NYSE
session, one SPY call expiring 2027-01-15 so the window is signed on the
NYSE trading-day grid. After that it mostly sits still: no churn, no
averaging down, and the US contract is only sold near the deadline if the
market is open then. Position sizes are a few hundred dollars of premium
against a $100k paper account.

Modes (argv[1] or $MODE):
  fills     place the 12 small Deribit buys that clear the >=10 fill gate
  topup     place 52 minimum-size Deribit buys spread over the four legs
  strategy  poll forever: one SPY call in NYSE hours, hold, late US exit

Environment:
  CT_API_KEY                 Bearer key (preferred), never printed
  PREDICTED_CREDENTIALS_FILE JSON file holding the key under
                             $PREDICTED_CRED_KEY (default the race slug)
  RACE_COMMIT8               first 8 hex chars of the submitted commit
  SEQ_FILE                   file persisting {"next_n": int}
  POLL_INTERVAL_SEC          strategy tick interval, default 600
  SPY_REFERENCE_PRICE        optional SPY spot hint for strike choice
"""

import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

API_BASE = "https://api.predicted.gg"
DEADLINE = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)
NY = ZoneInfo("America/New_York")
NYSE_HOLIDAYS = {(2027, 1, 1)}  # New Year's Day, inside the race window

# Deribit legs: (symbol, qty per order, number of orders). BTC steps are
# 0.01 coin, ETH steps 0.1 coin; these sizes keep each order's premium in
# the tens-to-low-hundreds of dollars, far under the 25%-of-equity cap.
DERIBIT_PLAN = [
    ("BTC_USDC-29JAN27-50000-C", "0.02", 3),
    ("BTC_USDC-29JAN27-50000-P", "0.02", 3),
    ("ETH_USDC-29JAN27-1600-C", "0.2", 3),
    ("ETH_USDC-29JAN27-1600-P", "0.2", 3),
]

# Topup plan: 52 minimum-size buys spread over the same four legs --
# 13 orders per leg at the smallest step (0.01 BTC / 0.1 ETH).
TOPUP_PLAN = [
    ("BTC_USDC-29JAN27-50000-C", "0.01", 13),
    ("BTC_USDC-29JAN27-50000-P", "0.01", 13),
    ("ETH_USDC-29JAN27-1600-C", "0.1", 13),
    ("ETH_USDC-29JAN27-1600-P", "0.1", 13),
]

OCC_RE = re.compile(r"^([A-Z]{1,6})(\d{6})([CP])(\d{8})$")


def log(msg):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {msg}", flush=True)


def load_api_key():
    """Return the Bearer key from the environment or a credentials file.

    The value is only ever placed in an Authorization header; it is never
    logged, and error messages name the variable, not the secret.
    """
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_CREDENTIALS_FILE", "").strip()
    if path:
        cred_key = os.environ.get(
            "PREDICTED_CRED_KEY", "predicted-options-all-week-01"
        )
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entry = data.get(cred_key) if isinstance(data, dict) else None
        if isinstance(entry, dict):
            entry = entry.get("api_key")
        if isinstance(entry, str) and entry.strip():
            return entry.strip()
        raise SystemExit(f"no api_key under {cred_key!r} in credentials file")
    raise SystemExit("set CT_API_KEY or PREDICTED_CREDENTIALS_FILE")


class Client:
    """Minimal predicted.gg HTTP client with a monotonic order counter."""

    def __init__(self, api_key, commit8, seq_file):
        self.api_key = api_key
        self.commit8 = commit8
        self.seq_file = seq_file
        self.next_n = self._read_seq()

    # -- sequence persistence -------------------------------------------
    def _read_seq(self):
        try:
            with open(self.seq_file, "r", encoding="utf-8") as fh:
                return int(json.load(fh)["next_n"])
        except (OSError, ValueError, KeyError, TypeError):
            return 1

    def _persist_seq(self):
        parent = os.path.dirname(os.path.abspath(self.seq_file))
        os.makedirs(parent, exist_ok=True)
        tmp = self.seq_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"next_n": self.next_n}, fh)
            fh.write("\n")
        os.replace(tmp, self.seq_file)

    def claim_tag(self):
        """Reserve the next client_order_id, persisting before use.

        Writing the counter first means a crash mid-order can waste a
        number but can never reuse one, keeping tags unique and monotone.
        """
        n = self.next_n
        self.next_n = n + 1
        self._persist_seq()
        return f"mf1.{self.commit8}.{n}"

    # -- HTTP ------------------------------------------------------------
    def request(self, method, path, payload=None, retries=3):
        url = API_BASE + path
        body = None
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        last_exc = None
        for attempt in range(1, retries + 1):
            req = urllib.request.Request(
                url, data=body, headers=headers, method=method
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {detail}")
            except (http.client.IncompleteRead, ConnectionError, OSError) as exc:
                # Truncated bodies happen on the big instruments listing;
                # a short backoff and retry usually gets a clean copy.
                last_exc = exc
                log(f"{method} {path} attempt {attempt} failed: {exc!r}")
                if attempt < retries:
                    time.sleep(2 * attempt)
        raise RuntimeError(f"{method} {path} failed after retries: {last_exc!r}")

    def place_option_order(self, symbol, side, qty):
        tag = self.claim_tag()
        payload = {
            "client_order_id": tag,
            "symbol": symbol,
            "asset_class": "option",
            "side": side,
            "type": "market",
            "qty": str(qty),
            "time_in_force": "day",
        }
        log(f"order {tag}: {side} {qty} {symbol}")
        resp = self.request("POST", "/v1/orders", payload)
        order = resp.get("order", resp) if isinstance(resp, dict) else {}
        log(
            "  -> id={} status={}".format(
                order.get("id", "?"), order.get("status", "?")
            )
        )
        return resp


# -- response shape helpers (tolerant of wrapper keys) -------------------

def as_list(resp, *keys):
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict):
        for key in keys:
            if isinstance(resp.get(key), list):
                return resp[key]
    return []


def positions_of(client):
    resp = client.request("GET", "/v1/positions")
    return [
        p
        for p in as_list(resp, "positions", "data", "items")
        if isinstance(p, dict)
    ]


def position_qty(pos):
    for key in ("qty", "quantity", "size", "position_qty"):
        if pos.get(key) is not None:
            try:
                return float(pos[key])
            except (TypeError, ValueError):
                pass
    return 0.0


def equity_of(client):
    resp = client.request("GET", "/v1/account")
    acct = resp.get("account", resp) if isinstance(resp, dict) else {}
    if isinstance(acct, dict):
        for key in ("equity", "account_equity", "net_liquidation", "balance"):
            if acct.get(key) is not None:
                return acct[key]
    return "?"


def summarise(client, label):
    """Print equity and open positions; returns the position list."""
    try:
        log(f"{label}: equity={equity_of(client)}")
    except Exception as exc:  # summary must never kill the run
        log(f"{label}: account read failed: {exc}")
    try:
        positions = positions_of(client)
    except Exception as exc:
        log(f"{label}: positions read failed: {exc}")
        return []
    open_pos = [p for p in positions if position_qty(p) != 0]
    if not open_pos:
        log(f"{label}: no open positions")
    for pos in open_pos:
        log(f"{label}: hold {pos.get('symbol')} qty={position_qty(pos):g}")
    return positions


def held_qty(positions, symbol):
    return sum(
        position_qty(p) for p in positions if p.get("symbol") == symbol
    )


def is_us_option_symbol(symbol):
    return bool(symbol) and bool(OCC_RE.match(str(symbol)))


# -- fills mode ------------------------------------------------------------

def run_fills(client):
    positions = summarise(client, "fills start")
    placed = 0
    for symbol, qty_each, count in DERIBIT_PLAN:
        target_total = float(qty_each) * count
        already = held_qty(positions, symbol)
        # Re-run guard: if more than half the planned size is already on,
        # this leg was filled by an earlier run; do not stack more.
        if already > target_total / 2:
            log(
                f"skip {symbol}: already hold {already:g} "
                f"of planned {target_total:g}"
            )
            continue
        for i in range(count):
            try:
                client.place_option_order(symbol, "buy", qty_each)
                placed += 1
            except Exception as exc:
                log(f"buy {symbol} #{i + 1} failed, continuing: {exc}")
            time.sleep(3)
    log(f"fills done: {placed} orders submitted")
    summarise(client, "fills end")
    return 0


# -- topup mode --------------------------------------------------------------

def run_topup(client):
    """Place 52 minimum-size buys spread over the four Deribit legs.

    Orders go out leg by leg (13 per leg), about two seconds apart; a
    single failed order is logged and the remaining orders still go out.
    """
    summarise(client, "topup start")
    total = sum(count for _symbol, _qty, count in TOPUP_PLAN)
    placed = 0
    failed = 0
    attempted = 0
    for symbol, qty_each, count in TOPUP_PLAN:
        for i in range(count):
            attempted += 1
            try:
                client.place_option_order(symbol, "buy", qty_each)
                placed += 1
            except Exception as exc:
                failed += 1
                log(f"topup buy {symbol} #{i + 1} failed, continuing: {exc}")
            if attempted < total:
                time.sleep(2)
    log(f"topup done: {placed}/{total} orders submitted, {failed} failed")
    summarise(client, "topup end")
    return 0


# -- strategy mode ---------------------------------------------------------

def nyse_open(now_utc):
    local = now_utc.astimezone(NY)
    if local.weekday() >= 5:  # Saturday / Sunday
        return False
    if (local.year, local.month, local.day) in NYSE_HOLIDAYS:
        return False
    return dtime(9, 30) <= local.time() < dtime(16, 0)


def parse_occ(symbol):
    """SPY270115C00600000 -> (expiry '2027-01-15', 'C', strike 600.0)."""
    m = OCC_RE.match(str(symbol or ""))
    if not m:
        return None
    yymmdd, kind, strike_raw = m.group(2), m.group(3), m.group(4)
    expiry = f"20{yymmdd[0:2]}-{yymmdd[2:4]}-{yymmdd[4:6]}"
    return expiry, kind, int(strike_raw) / 1000.0


def pick_spy_call(client):
    """Page the SPY option chain and choose a 2027-01-15 call near ATM.

    Pages are kept small and each instrument is reduced to the three
    fields we need, so a huge chain never sits in memory whole.
    """
    wanted_expiry = "2027-01-15"
    candidates = []  # (strike, symbol)
    cursor = None
    for _page in range(200):  # hard stop against a looping cursor
        params = {"asset_class": "option", "underlying": "SPY", "limit": "50"}
        if cursor:
            params["cursor"] = cursor
        path = "/v1/instruments?" + urllib.parse.urlencode(params)
        resp = client.request("GET", path)
        rows = as_list(resp, "instruments", "data", "items")
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = row.get("symbol")
            slim = {
                "symbol": symbol,
                "strike": row.get("strike", row.get("strike_price")),
                "expiration": row.get(
                    "expiration", row.get("expiry", row.get("expiration_date"))
                ),
            }
            parsed = parse_occ(symbol)
            if parsed is None:
                continue
            expiry, kind, occ_strike = parsed
            if kind != "C":
                continue
            exp = str(slim["expiration"] or expiry)[:10]
            if exp != wanted_expiry:
                continue
            try:
                strike = float(slim["strike"]) if slim["strike"] else occ_strike
            except (TypeError, ValueError):
                strike = occ_strike
            candidates.append((strike, symbol))
        cursor = resp.get("next_cursor") if isinstance(resp, dict) else None
        if not cursor or not rows:
            break
    if not candidates:
        raise RuntimeError(f"no SPY calls expiring {wanted_expiry} listed")
    candidates.sort()
    ref_raw = os.environ.get("SPY_REFERENCE_PRICE", "").strip()
    if ref_raw:
        reference = float(ref_raw)
        how = f"reference {reference:g}"
    else:
        # No spot feed: the median listed strike sits near the money,
        # because chains are listed symmetrically around the underlying.
        reference = candidates[len(candidates) // 2][0]
        how = f"median strike {reference:g} of {len(candidates)} calls"
    strike, symbol = min(candidates, key=lambda c: abs(c[0] - reference))
    log(f"SPY pick {symbol} strike={strike:g} ({how})")
    return symbol


def marker_path(seq_file):
    return os.path.join(
        os.path.dirname(os.path.abspath(seq_file)), "us_option_done"
    )


def strategy_tick(client, seq_file):
    now = datetime.now(timezone.utc)
    positions = summarise(client, "tick")
    open_now = nyse_open(now)
    log(f"tick: nyse_open={open_now} deadline_in={(DEADLINE - now)}")

    us_positions = [
        p for p in positions
        if is_us_option_symbol(p.get("symbol")) and position_qty(p) > 0
    ]

    # (1) One US listed option fill puts the window on the NYSE grid.
    done_marker = marker_path(seq_file)
    if open_now and not us_positions and not os.path.exists(done_marker):
        symbol = pick_spy_call(client)
        client.place_option_order(symbol, "buy", "1")
        with open(done_marker, "w", encoding="utf-8") as fh:
            fh.write(symbol + "\n")
        log(f"US option done, marker written: {done_marker}")
    elif open_now:
        log("US option leg already satisfied; holding")

    # (2) Deribit legs are held to the end (long-dated, premium already
    # paid). The US contract is sold only in the final two hours, and
    # only while its market is actually open, to lock in whatever value
    # remains instead of riding it past the scoring deadline.
    seconds_left = (DEADLINE - now).total_seconds()
    if 0 < seconds_left < 2 * 3600 and open_now:
        for pos in us_positions:
            qty = position_qty(pos)
            qty_str = str(int(qty)) if qty == int(qty) else f"{qty:g}"
            try:
                client.place_option_order(pos["symbol"], "sell", qty_str)
            except Exception as exc:
                log(f"late sell {pos.get('symbol')} failed: {exc}")


def run_strategy(client, seq_file, poll_interval):
    log(f"strategy mode: poll every {poll_interval}s until {DEADLINE}")
    while True:
        try:
            strategy_tick(client, seq_file)
        except Exception as exc:  # a bad tick must never kill the bot
            log(f"tick failed, will retry next interval: {exc!r}")
        if datetime.now(timezone.utc) > DEADLINE:
            log("deadline passed; exiting")
            return 0
        time.sleep(poll_interval)


def main(argv):
    mode = (argv[1] if len(argv) > 1 else os.environ.get("MODE", "")).strip()
    if mode not in ("fills", "topup", "strategy"):
        print("usage: bot.py fills|topup|strategy   "
              "(or MODE=fills|topup|strategy)",
              file=sys.stderr)
        return 2
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8}", commit8):
        print("RACE_COMMIT8 must be exactly 8 hex characters", file=sys.stderr)
        return 2
    seq_file = os.environ.get("SEQ_FILE", "").strip() or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "seq.json"
    )
    poll_interval = int(os.environ.get("POLL_INTERVAL_SEC", "600"))
    client = Client(load_api_key(), commit8, seq_file)
    log(f"mode={mode} commit8={commit8} seq_file={seq_file} "
        f"next_n={client.next_n}")
    if mode == "fills":
        return run_fills(client)
    if mode == "topup":
        return run_topup(client)
    return run_strategy(client, seq_file, poll_interval)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
