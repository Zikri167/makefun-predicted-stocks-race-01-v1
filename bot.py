"""Bot paper predicted.gg: long-only saham likuid, konservatif.

Skor race memakai MPPM gamma=10, jadi tujuan utama bukan return besar,
melainkan return kecil yang stabil dengan drawdown sangat rendah.
Karena itu eksposur dibatasi kecil, beli dilakukan bertahap, dan ada
stop keras berbasis penurunan equity dari puncak.

Jalan:
  python3 bot.py --once     # satu siklus keputusan (1-2 order kecil)
  python3 bot.py --status   # ringkasan akun/posisi/order, tanpa order
  python3 bot.py --flatten  # jual semua posisi saham

Env wajib untuk order: PREDICTED_API_KEY, RACE_COMMIT8 (8 hex).
Env opsional: BOT_STATE (path file state, default bot-state.json).
Nilai env rahasia tidak pernah dicetak.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

API_BASE = "https://api.predicted.gg"
UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA"]

GROSS_CAP = 0.10          # maks ~10% equity (di bawah plafon 12%)
PER_SYMBOL_CAP = 0.035    # maks ~3,5% equity per simbol
SLICE_FRAC = 0.006        # satu irisan beli ~0,6% equity
DEADBAND = 0.002          # momentum di bawah 0,2% dianggap datar
SOFT_DD = 0.015           # turun >1,5% dari puncak: kurangi eksposur
HARD_DD = 0.03            # turun >3% dari puncak: flatten
MIN_FILLS = 10
MIN_NOTIONAL = 25.0


# ---------------------------------------------------------------- state
def load_state(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("counter", 0)
            data.setdefault("peak_equity", 0.0)
            return data
    except (OSError, ValueError):
        pass
    return {"counter": 0, "peak_equity": 0.0}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def valid_commit8(value):
    return bool(value) and re.fullmatch(r"[0-9a-fA-F]{8}", value) is not None


def reserve_order_id(state, path, commit8):
    """Ambil nomor berikutnya dan simpan dulu sebelum order dikirim.

    Dengan begitu nomor tidak pernah dipakai ulang sesudah restart,
    bahkan bila proses mati di tengah pengiriman order.
    """
    state["counter"] = int(state.get("counter", 0)) + 1
    save_state(path, state)
    return "mf1.%s.%d" % (commit8.lower(), state["counter"])


# ---------------------------------------------------------------- http
class ApiError(Exception):
    pass


def http_json(method, url, api_key=None, payload=None, retries=2):
    body = None
    headers = {"Accept": "application/json", "User-Agent": "stocks-race-bot/1"}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            # Catat status saja; jangan pernah mencetak header auth.
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            # Redaksi pola mirip token agar pesan error server tidak
            # pernah membocorkan kredensial ke log.
            detail = re.sub(r"(?i)bearer\s+\S+", "bearer [redacted]", detail)
            detail = re.sub(r"[A-Za-z0-9_\-]{32,}", "[redacted]", detail)
            last = ApiError("HTTP %s %s %s" % (e.code, method, url.split("?")[0]))
            if detail:
                last = ApiError("%s :: %s" % (last, detail.replace("\n", " ")))
            if e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            last = ApiError("network %s %s: %s" % (method, url.split("?")[0], type(e).__name__))
        if attempt < retries:
            time.sleep(1.0 + attempt)
    raise last


class Client:
    def __init__(self, api_key):
        self._key = api_key

    def get(self, path):
        return http_json("GET", API_BASE + path, api_key=self._key)

    def post_order(self, payload):
        # Retry aman: client_order_id sama, server idempoten.
        return http_json("POST", API_BASE + "/v1/orders",
                         api_key=self._key, payload=payload, retries=1)


# ---------------------------------------------------------------- parsing
def as_list(data, *keys):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
        # dict simbol -> objek
        vals = [v for v in data.values() if isinstance(v, dict)]
        if vals:
            return vals
    return []


def num(obj, *keys, default=0.0):
    for k in keys:
        v = obj.get(k) if isinstance(obj, dict) else None
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                continue
    return default


def account_equity(account):
    if isinstance(account, dict) and isinstance(account.get("account"), dict):
        account = account["account"]
    if not isinstance(account, dict):
        return 0.0
    return num(account, "equity", "portfolio_value", "balance",
               "net_liquidation_value", "cash", "buying_power")


def parse_positions(data):
    out = {}
    for p in as_list(data, "positions", "data", "items"):
        sym = str(p.get("symbol") or p.get("ticker") or "").upper()
        if not sym:
            continue
        qty = num(p, "qty", "quantity", "shares", "position")
        value = num(p, "market_value", "value", "notional", "marketValue")
        if value == 0.0 and qty:
            value = qty * num(p, "current_price", "price", "mark_price", "avg_price")
        out[sym] = {"qty": qty, "value": abs(value),
                    "asset_class": str(p.get("asset_class") or "stock").lower()}
    return out


def tradable_symbols(data):
    """Simbol universe yang terkonfirmasi tradable sebagai saham."""
    rows = as_list(data, "instruments", "data", "items")
    if not rows:
        return set(UNIVERSE)  # tidak ada info: jangan lumpuh, cap tetap jalan
    ok = set()
    seen = set()
    for r in rows:
        sym = str(r.get("symbol") or r.get("ticker") or "").upper()
        if sym not in UNIVERSE:
            continue
        seen.add(sym)
        ac = str(r.get("asset_class") or r.get("type") or "stock").lower()
        tradable = r.get("tradable", r.get("is_tradable", True))
        status = str(r.get("status") or "active").lower()
        if ac in ("stock", "equity", "us_equity") and tradable and status in ("active", "tradable", "open", ""):
            ok.add(sym)
    # Simbol yang tidak muncul sama sekali dilewati (tidak terverifikasi).
    return ok


def count_fills(orders, commit8):
    fills = 0
    tagged = 0
    for o in as_list(orders, "orders", "data", "items"):
        status = str(o.get("status") or "").lower()
        filled_qty = num(o, "filled_qty", "filled_quantity")
        if status in ("filled", "partially_filled", "partial_fill") or filled_qty > 0:
            fills += 1
            cid = str(o.get("client_order_id") or "")
            if cid.startswith("mf1.%s." % commit8.lower()):
                tagged += 1
    return fills, tagged


# ---------------------------------------------------------------- sinyal
def yahoo_closes(symbol):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s"
           "?range=5d&interval=15m" % symbol)
    data = http_json("GET", url, retries=1)
    try:
        result = data["chart"]["result"][0]
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError) as e:
        raise ApiError("yahoo %s: bentuk respons tak dikenal (%s)"
                       % (symbol, type(e).__name__))
    return [float(c) for c in closes if isinstance(c, (int, float)) and c > 0]


def momentum_score(closes):
    """Skor momentum: campuran gerak ~1 hari dan 5 hari.

    Positif berarti tren naik. Mengembalikan None bila data kurang.
    """
    if not closes or len(closes) < 8:
        return None
    last = closes[-1]
    day_ago = closes[-27] if len(closes) >= 27 else closes[0]
    ret_day = last / day_ago - 1.0
    ret_5d = last / closes[0] - 1.0
    return 0.6 * ret_day + 0.4 * ret_5d


def decide(scores, positions, equity, fills):
    """Keputusan murni (mudah dites): daftar aksi dict.

    scores: {simbol: skor atau None}; positions: hasil parse_positions.
    Aksi: {"side","symbol","notional"} — jual memakai notional juga,
    kecuali flatten yang memakai qty di jalur terpisah.
    """
    if equity <= 0:
        return []
    gross = sum(p["value"] for p in positions.values())
    actions = []

    # Trim dulu: momentum berbalik negatif jelas, atau posisi lewat cap.
    for sym in UNIVERSE:
        pos = positions.get(sym)
        if not pos or pos["value"] <= 0:
            continue
        cap_value = PER_SYMBOL_CAP * equity
        score = scores.get(sym)
        if pos["value"] > cap_value:
            excess = pos["value"] - cap_value
            if excess >= MIN_NOTIONAL:
                actions.append({"side": "sell", "symbol": sym,
                                "notional": round(excess, 2), "why": "over-cap"})
        elif score is not None and score < -DEADBAND:
            sell = max(MIN_NOTIONAL, pos["value"] * 0.5)
            actions.append({"side": "sell", "symbol": sym,
                            "notional": round(min(sell, pos["value"]), 2),
                            "why": "momentum-negative"})
    if actions:
        return actions[:2]

    # Beli bertahap: simbol momentum positif terkuat, maks 2 irisan.
    room = GROSS_CAP * equity - gross
    if room < MIN_NOTIONAL:
        return []
    slice_notional = max(MIN_NOTIONAL, SLICE_FRAC * equity)
    ranked = sorted(
        ((s, sc) for s, sc in scores.items() if sc is not None),
        key=lambda kv: kv[1], reverse=True)
    for sym, score in ranked:
        if len(actions) >= 2 or room < MIN_NOTIONAL:
            break
        if score <= DEADBAND:
            continue
        held = positions.get(sym, {}).get("value", 0.0)
        per_room = PER_SYMBOL_CAP * equity - held
        notional = min(slice_notional, room, per_room)
        if notional >= MIN_NOTIONAL:
            actions.append({"side": "buy", "symbol": sym,
                            "notional": round(notional, 2), "why": "momentum"})
            room -= notional

    # Kejar syarat minimal fills: order kecil bertag pada simbol
    # terkuat yang tersedia (atau SPY) walau momentum datar, selama
    # masih di dalam cap. Ini menjaga >=10 fills dan rasio tag tinggi.
    if not actions and fills < MIN_FILLS and room >= MIN_NOTIONAL:
        candidates = [s for s, _ in ranked] or list(scores.keys()) or ["SPY"]
        for sym in candidates:
            held = positions.get(sym, {}).get("value", 0.0)
            per_room = PER_SYMBOL_CAP * equity - held
            notional = min(max(MIN_NOTIONAL, slice_notional * 0.5), room, per_room)
            if notional >= MIN_NOTIONAL:
                actions.append({"side": "buy", "symbol": sym,
                                "notional": round(notional, 2),
                                "why": "fill-quota"})
                break
    return actions


# ---------------------------------------------------------------- pasar
def market_open(now=None):
    if os.environ.get("BOT_FORCE_MARKET_OPEN") == "1":
        return True
    now = now or datetime.now(ZoneInfo("America/New_York"))
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


# ---------------------------------------------------------------- order
def place(client, state, state_path, commit8, action):
    cid = reserve_order_id(state, state_path, commit8)
    payload = {
        "client_order_id": cid,
        "symbol": action["symbol"],
        "asset_class": "stock",
        "side": action["side"],
        "type": "market",
        "time_in_force": "day",
    }
    if action.get("qty"):
        payload["qty"] = action["qty"]
    else:
        payload["notional"] = action["notional"]
    result = client.post_order(payload)
    if isinstance(result, dict) and result.get("error"):
        # HTTP 200 tapi body error: anggap gagal, jangan diam.
        raise ApiError("order %s ditolak: %s" % (cid, str(result["error"])[:160]))
    status = ""
    if isinstance(result, dict):
        status = str(result.get("status") or
                     (result.get("order") or {}).get("status") or "")
    print("order %s %s %s notional=%s qty=%s status=%s why=%s" % (
        cid, action["side"], action["symbol"],
        action.get("notional", "-"), action.get("qty", "-"),
        status or "accepted?", action.get("why", "")))
    return result


def flatten(client, state, state_path, commit8, positions):
    done = 0
    for sym, pos in sorted(positions.items()):
        if pos["asset_class"] not in ("stock", "equity", "us_equity"):
            continue
        if pos["qty"] > 0:
            place(client, state, state_path, commit8,
                  {"side": "sell", "symbol": sym, "qty": pos["qty"],
                   "why": "flatten"})
            done += 1
        elif pos["value"] >= MIN_NOTIONAL:
            place(client, state, state_path, commit8,
                  {"side": "sell", "symbol": sym,
                   "notional": round(pos["value"], 2), "why": "flatten"})
            done += 1
    print("flatten: %d order jual" % done)
    return done


def reduce_exposure(client, state, state_path, commit8, positions, equity,
                    target_frac):
    gross = sum(p["value"] for p in positions.values())
    excess = gross - target_frac * equity
    if excess < MIN_NOTIONAL:
        print("reduce: eksposur sudah di bawah target")
        return 0
    done = 0
    for sym, pos in sorted(positions.items(),
                           key=lambda kv: kv[1]["value"], reverse=True):
        if excess < MIN_NOTIONAL or done >= 2:
            break
        if pos["asset_class"] not in ("stock", "equity", "us_equity"):
            continue
        sell = min(pos["value"], excess)
        if sell >= MIN_NOTIONAL:
            place(client, state, state_path, commit8,
                  {"side": "sell", "symbol": sym,
                   "notional": round(sell, 2), "why": "drawdown-reduce"})
            excess -= sell
            done += 1
    return done


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--flatten", action="store_true")
    args = ap.parse_args(argv)
    if not (args.once or args.status or args.flatten):
        args.status = True

    api_key = os.environ.get("PREDICTED_API_KEY", "")
    commit8 = os.environ.get("RACE_COMMIT8", "")
    state_path = os.environ.get("BOT_STATE", "bot-state.json")
    if not api_key:
        print("PREDICTED_API_KEY kosong", file=sys.stderr)
        return 2
    needs_order = args.once or args.flatten
    if needs_order and not valid_commit8(commit8):
        print("RACE_COMMIT8 harus 8 hex; tidak order", file=sys.stderr)
        return 2

    state = load_state(state_path)
    client = Client(api_key)
    try:
        account = client.get("/v1/account")
        equity = account_equity(account)
        positions = parse_positions(client.get("/v1/positions"))
        orders = client.get("/v1/orders")
    except ApiError as e:
        print("api error: %s" % e, file=sys.stderr)
        return 1

    fills, tagged = count_fills(orders, commit8) if valid_commit8(commit8) else (0, 0)
    gross = sum(p["value"] for p in positions.values())
    print("equity=%.2f gross=%.2f (%.2f%%) fills=%d tagged_fills=%d counter=%d" % (
        equity, gross, (100.0 * gross / equity if equity else 0.0),
        fills, tagged, int(state.get("counter", 0))))
    for sym, pos in sorted(positions.items()):
        print("  pos %s qty=%s value=%.2f" % (sym, pos["qty"], pos["value"]))

    if args.status:
        return 0

    # Puncak equity untuk stop keras.
    if equity > float(state.get("peak_equity", 0.0)):
        state["peak_equity"] = equity
        save_state(state_path, state)
    peak = float(state.get("peak_equity", 0.0))
    drawdown = (peak - equity) / peak if peak > 0 else 0.0

    try:
        if args.flatten:
            flatten(client, state, state_path, commit8, positions)
            return 0
        if drawdown > HARD_DD:
            print("drawdown %.2f%% > 3%%: flatten" % (100 * drawdown))
            flatten(client, state, state_path, commit8, positions)
            return 0
        if drawdown > SOFT_DD:
            print("drawdown %.2f%% > 1,5%%: kurangi eksposur" % (100 * drawdown))
            reduce_exposure(client, state, state_path, commit8,
                            positions, equity, GROSS_CAP / 2)
            return 0
        if not market_open():
            print("pasar NYSE tutup; tidak order")
            return 0

        try:
            allowed = tradable_symbols(client.get("/v1/instruments"))
        except ApiError as e:
            print("instruments gagal (%s); pakai universe" % e)
            allowed = set(UNIVERSE)

        scores = {}
        for sym in UNIVERSE:
            if sym not in allowed:
                continue
            try:
                scores[sym] = momentum_score(yahoo_closes(sym))
            except Exception as e:  # harga gagal: fallback tanpa harga
                print("harga %s gagal: %s" % (sym, type(e).__name__))
                scores[sym] = None
        print("scores: %s" % {k: (round(v, 5) if v is not None else None)
                               for k, v in scores.items()})

        actions = decide(scores, positions, equity, fills)
        if not actions:
            print("tidak ada aksi (cap/deadband/fills cukup)")
            return 0
        for action in actions:
            place(client, state, state_path, commit8, action)
        return 0
    except ApiError as e:
        print("api error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
