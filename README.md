# predicted-options-harbor-theta

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/plm34554a/predicted-options-harbor-theta/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/plm34554a/predicted-options-harbor-theta/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

A conservative, long-only options bot for the make.fun
[predicted-options-all-week-01](https://make.fun/bounty/predicted-options-all-week-01)
race on predicted.gg (deadline 2027-01-04T21:30Z). Scoring is the
annualized manipulation-proof performance measure at gamma = 10, which
penalizes variance heavily, so the design goal is small, defined-risk
exposure rather than directional bets.

## Strategy

- **Deribit straddles (24/7):** small at-the-money call + put pairs on
  BTC (`BTC_USDC-29JAN27-50000-C/P`, 3 orders of 0.02 coin per leg) and
  ETH (`ETH_USDC-29JAN27-1600-C/P`, 3 orders of 0.2 coin per leg),
  expiring 2027-01-29. Twelve fills clear the minimum-fill gate with
  room to spare. Long options only: the most that can be lost is the
  premium paid, there is no short leg and no liquidation path, and the
  long expiry means theta decay over the one-week window is modest.
- **One US listed option:** during a regular NYSE session
  (Mon-Fri 09:30-16:00 America/New_York, holidays excluded) the bot buys
  a single SPY call expiring 2027-01-15 near the money, chosen from the
  listed chain. One US fill signs the scoring window on the NYSE
  trading-day grid the 252-period annualization expects. A marker file
  prevents buying it twice.
- **Hold, don't churn:** after entry the bot polls and holds. The SPY
  contract is sold only in the final two hours before the deadline, and
  only if the NYSE session is open then; the Deribit legs are held to
  the end of the window.
- **Topup mode:** `python3 bot.py topup` (or `MODE=topup`) places 52
  additional minimum-size Deribit buys spread across the same four legs
  (13 × 0.01 BTC call, 13 × 0.01 BTC put, 13 × 0.1 ETH call and
  13 × 0.1 ETH put), about two seconds apart, logging and continuing
  past any single failed order.

Every race order carries `client_order_id` of the form
`mf1.<commit8>.<n>` with a persisted, monotonically increasing counter.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` from
  `$MAKEFUN_BOT_DIR` (default `/bot`) to `$MAKEFUN_OUTPUT_DIR`
  (default `/output`).
- `bot.py` — the live bot (`fills` and `strategy` modes), Python 3
  standard library only.
- `bind.py` — places the bind-by-receipt resting order and writes
  `PREDICTED.json`.
- `PREDICTED.json` — the signed bind receipt for the entered agent.

## Running

Bind once (writes `PREDICTED.json`):

```sh
MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... PREDICTED_AGENT_HANDLE=... \
CT_API_KEY=... python3 bind.py
```

Place the Deribit fills, then run the strategy loop:

```sh
RACE_COMMIT8=<first 8 hex of submitted commit> SEQ_FILE=/path/to/seq.json \
CT_API_KEY=... python3 bot.py fills

RACE_COMMIT8=<first 8 hex of submitted commit> SEQ_FILE=/path/to/seq.json \
POLL_INTERVAL_SEC=600 CT_API_KEY=... python3 bot.py strategy
```

Environment variables (names only; keep values out of the repository):

| Name | Purpose |
| --- | --- |
| `CT_API_KEY` | predicted.gg Bearer key |
| `PREDICTED_CREDENTIALS_FILE` | alternative: JSON file holding the key |
| `PREDICTED_CRED_KEY` | key inside that JSON (default `predicted-options-all-week-01`) |
| `RACE_COMMIT8` | first 8 hex chars of the submitted commit, for order tags |
| `SEQ_FILE` | persists the order counter as `{"next_n": int}` |
| `POLL_INTERVAL_SEC` | strategy tick interval, default 600 |
| `MODE` | `fills` or `strategy` (or pass as argv[1]) |
| `SPY_REFERENCE_PRICE` | optional SPY spot hint for strike selection |
| `MAKEFUN_ACCOUNT_ID`, `PREDICTED_AGENT_ID`, `PREDICTED_AGENT_HANDLE` | bind inputs |
| `MAKEFUN_BOT_DIR`, `MAKEFUN_OUTPUT_DIR` | sandbox copy source/destination |

## License

MIT — see `LICENSE`.
