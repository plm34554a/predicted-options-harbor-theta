#!/usr/bin/env python3
"""Bind-by-receipt for predicted-options-all-week-01.

Computes the deterministic bind nonce from the make.fun account id and
the predicted.gg agent id, places one far-below-touch resting limit buy
on BTC-USD carrying that nonce as its client_order_id (it never fills,
so it is not a race trade), and writes the signed receipt to
PREDICTED.json beside this file for committing to the repository.

Environment:
  MAKEFUN_ACCOUNT_ID         make.fun account id
  PREDICTED_AGENT_ID         predicted.gg agent id
  PREDICTED_AGENT_HANDLE     predicted.gg agent handle
  CT_API_KEY                 Bearer key (preferred), never printed
  PREDICTED_CREDENTIALS_FILE JSON file holding the key under
                             $PREDICTED_CRED_KEY (default the race slug)
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

API_BASE = "https://api.predicted.gg"
SLUG = "predicted-options-all-week-01"


def load_api_key():
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_CREDENTIALS_FILE", "").strip()
    if path:
        cred_key = os.environ.get("PREDICTED_CRED_KEY", SLUG)
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entry = data.get(cred_key) if isinstance(data, dict) else None
        if isinstance(entry, dict):
            entry = entry.get("api_key")
        if isinstance(entry, str) and entry.strip():
            return entry.strip()
        raise SystemExit(f"no api_key under {cred_key!r} in credentials file")
    raise SystemExit("set CT_API_KEY or PREDICTED_CREDENTIALS_FILE")


def required_env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is required")
    return value


def bind_nonce(account_id, agent_id):
    """mf1: + first 40 chars of lowercase unpadded base32(sha256(...))."""
    material = (
        "makefun predicted bind v1\n" + SLUG + "\n" + account_id + "\n" + agent_id
    )
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").lower().rstrip("=")
    return "mf1:" + encoded[:40]


def main():
    account_id = required_env("MAKEFUN_ACCOUNT_ID")
    agent_id = required_env("PREDICTED_AGENT_ID")
    handle = required_env("PREDICTED_AGENT_HANDLE")
    nonce = bind_nonce(account_id, agent_id)

    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        API_BASE + "/v1/orders",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {load_api_key()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        print(f"bind order failed: HTTP {exc.code}: {detail}", file=sys.stderr)
        return 1

    record = {
        "handle": handle,
        "order": result.get("order"),
        "receipt": result.get("receipt"),
    }
    out_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json"
    )
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2)
        fh.write("\n")
    order = record["order"] or {}
    print(f"bind order id={order.get('id', '?')} written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
