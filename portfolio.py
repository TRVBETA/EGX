import config as _cfg

# These are true constants (won't change at runtime)
FEE_FIXED_EGP = _cfg.FEE_FIXED_EGP
FEE_PCT = _cfg.FEE_PCT

def _trades_file():
    return _cfg.TRADES_FILE

def _entry_file():
    return _cfg.ENTRY_FILE

def _watchlist_file():
    return _cfg.WATCHLIST_FILE
from utils import to_float
import os
import re
import shutil
import csv
import threading
from datetime import datetime, timezone

# Thread-safe locks for local data files
_trades_lock = threading.Lock()
_watchlist_lock = threading.Lock()


def est_fee(value: float) -> float:
    return float(FEE_FIXED_EGP + value * FEE_PCT)


def parse_trades():
    import sqlite3
    from config import DB_PATH
    rows = []
    try:
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        cur.execute("SELECT ts, side, symbol, qty, price, fees, net_value FROM trades ORDER BY ts ASC, id ASC")
        for row in cur.fetchall():
            rows.append({
                "ts": row[0],
                "side": row[1],
                "sym": row[2],
                "qty": float(row[3]),
                "price": float(row[4]),
                "fees": float(row[5]),
                "net": float(row[6])
            })
        con.close()
    except Exception as e:
        log.warning(f"Error loading trades from DB: {e}")
    return rows

def append_trade(side: str, sym: str, qty: float, price: float, fees: float):
    import sqlite3
    from config import DB_PATH
    from datetime import datetime, timezone
    
    sym = sym.upper()
    ts = datetime.now(timezone.utc).isoformat()
    value = qty * price
    net = (value - fees) if side.upper() == "SELL" else -(value + fees)

    try:
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        cur.execute(
            "INSERT INTO trades (ts, side, symbol, qty, price, fees, net_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ts, side.upper(), sym, qty, price, fees, net)
        )
        con.commit()
        con.close()
    except Exception as e:
        log.error(f"Failed to save trade to DB: {e}")
        raise


def compute_positions(trades):
    pos, realized, sold_cost = {}, {}, {}
    for tr in trades:
        sym = tr["sym"]
        qty = float(tr["qty"])
        price = float(tr["price"])
        fees = float(tr["fees"])
        value = qty * price
        pos.setdefault(sym, {"qty": 0.0, "avg_cost": 0.0})
        realized.setdefault(sym, 0.0)
        sold_cost.setdefault(sym, 0.0)

        if tr["side"] == "BUY":
            old_qty = pos[sym]["qty"]
            old_cost = old_qty * pos[sym]["avg_cost"]
            add_cost = value + fees
            new_qty = old_qty + qty
            if new_qty > 0:
                pos[sym]["avg_cost"] = (old_cost + add_cost) / new_qty
            pos[sym]["qty"] = new_qty
        else:
            old_qty = pos[sym]["qty"]
            qty_sold = old_qty if qty > old_qty + 1e-9 else qty
            cost_basis = qty_sold * pos[sym]["avg_cost"]
            realized[sym] += ((value - fees) - cost_basis)
            sold_cost[sym] += cost_basis
            pos[sym]["qty"] = max(0.0, old_qty - qty_sold)

    pos = {k: v for k, v in pos.items() if v["qty"] > 1e-9}
    return pos, realized, sold_cost


def migrate_entry_to_trades_if_needed():
    if os.path.exists(_trades_file()) or not os.path.exists(_entry_file()):
        return
    try:
        with open(_entry_file(), "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except:
        return
    start = 1 if lines and lines[0].lower().startswith("symbol") else 0
    entries = {}
    for ln in lines[start:]:
        p = [x.strip() for x in ln.split(",")]
        if len(p) >= 3 and p[0] and to_float(p[1]) is not None and to_float(p[2]) is not None:
            entries[p[0].upper()] = {"qty": float(p[1]), "avg": float(p[2])}
    if not entries:
        return
    with open(_trades_file(), "w", encoding="utf-8") as f:
        f.write("ts,side,symbol,qty,price,fees,net\n")
        ts = datetime.now(timezone.utc).isoformat()
        for sym, v in sorted(entries.items()):
            qty, avg = v["qty"], v["avg"]
            f.write(f"{ts},BUY,{sym},{qty},{avg},0.0000,{-(qty*avg):.4f}\n")
    try:
        entry_file = _entry_file()
        shutil.copyfile(entry_file, entry_file + ".bak")
    except:
        pass


def _valid_symbol(sym: str) -> bool:
    return bool(re.fullmatch(r"[A-Z0-9]{2,10}", (sym or "").strip().upper()))


def _normalize_symbol(sym: str) -> str:
    return (sym or "").strip().upper()


def load_watchlist():
    import sqlite3
    from config import DB_PATH
    out = []
    try:
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        cur.execute("SELECT symbol FROM watchlist ORDER BY added_ts ASC")
        for row in cur.fetchall():
            out.append(row[0])
        con.close()
    except Exception as e:
        log.warning(f"Error loading watchlist from DB: {e}")
    return out

def save_watchlist(symbols):
    import sqlite3
    from config import DB_PATH
    from datetime import datetime, timezone
    
    clean = []
    seen = set()
    for sym in symbols:
        t = _normalize_symbol(sym)
        if _valid_symbol(t) and t not in seen:
            clean.append(t)
            seen.add(t)

    try:
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        cur.execute("DELETE FROM watchlist")
        now = datetime.now(timezone.utc).isoformat()
        for sym in clean:
            cur.execute("INSERT INTO watchlist (symbol, added_ts) VALUES (?, ?)", (sym, now))
        con.commit()
        con.close()
    except Exception as e:
        log.warning(f"Error saving watchlist to DB: {e}")
        
    return clean


def format_watchlist(symbols):
    if not symbols:
        return "Watchlist is empty."
    return "<b>Watchlist</b>\n" + "\n".join(f"• {sym}" for sym in symbols)


def cmd_watch(chat_id: int, args):
    from telegram_client import tg_send
    from utils import esc

    action = (args[0].lower() if args else "list")

    if action in ("list", "show"):
        tg_send(chat_id, format_watchlist(load_watchlist()))
        return

    if action in ("add", "+"):
        if len(args) < 2:
            tg_send(chat_id, "Usage: /watch add SYMBOL")
            return
        sym = _normalize_symbol(args[1])
        if not _valid_symbol(sym):
            tg_send(chat_id, "Invalid symbol. Use 2–10 letters/numbers, e.g. HRHO.")
            return
        symbols = load_watchlist()
        if sym in symbols:
            tg_send(chat_id, f"{esc(sym)} is already in your watchlist.")
            return
        symbols.append(sym)
        save_watchlist(symbols)
        tg_send(chat_id, f"✅ Added {esc(sym)} to watchlist.")
        return

    if action in ("remove", "rm", "del", "delete", "-"):
        if len(args) < 2:
            tg_send(chat_id, "Usage: /watch remove SYMBOL")
            return
        sym = _normalize_symbol(args[1])
        symbols = load_watchlist()
        if sym not in symbols:
            tg_send(chat_id, f"{esc(sym)} is not in your watchlist.")
            return
        save_watchlist([s for s in symbols if s != sym])
        tg_send(chat_id, f"✅ Removed {esc(sym)} from watchlist.")
        return

    if action == "clear":
        save_watchlist([])
        tg_send(chat_id, "✅ Watchlist cleared.")
        return

    tg_send(chat_id, "Usage: /watch [list] | /watch add SYMBOL | /watch remove SYMBOL | /watch clear")


def cmd_buy(chat_id: int, sym: str, qty: float, price: float):
    from telegram_client import tg_send
    from utils import esc

    if qty <= 0 or price <= 0:
        tg_send(chat_id, "Qty and price must be positive numbers.")
        return

    value = qty * price
    fees = est_fee(value)
    append_trade("BUY", sym, qty, price, fees)
    tg_send(chat_id, f"✅ BUY saved: <b>{esc(sym)}</b> qty={qty:g} price={price:g}\nFees~{fees:.2f} | Total~{(value+fees):.2f}")


def cmd_sell(chat_id: int, sym: str, qty: float, price: float):
    from telegram_client import tg_send
    from utils import esc

    if qty <= 0 or price <= 0:
        tg_send(chat_id, "Qty and price must be positive numbers.")
        return

    pos, _, _ = compute_positions(parse_trades())
    open_qty = pos.get(sym.upper(), {}).get("qty", 0.0)
    if open_qty <= 0:
        tg_send(chat_id, f"No open position for {esc(sym)}.")
        return
    if qty > open_qty + 1e-9:
        tg_send(chat_id, f"Qty exceeds open position. Open={open_qty:g}.")
        return

    value = qty * price
    fees = est_fee(value)
    append_trade("SELL", sym, qty, price, fees)
    tg_send(chat_id, f"✅ SELL saved: <b>{esc(sym)}</b> qty={qty:g} price={price:g}\nFees~{fees:.2f} | Net~{(value-fees):.2f}")


def cmd_pnl(chat_id: int, only_symbol=None):
    from telegram_client import tg_send
    from utils import esc
    from market import egx_stock, get_last_price

    pos, realized, sold_cost = compute_positions(parse_trades())
    syms = [only_symbol.upper()] if only_symbol else sorted(set(list(pos.keys()) + list(realized.keys())))
    if not syms:
        tg_send(chat_id, "No trades yet.")
        return

    lines = ["<b>P/L Report</b>"]
    total_real, total_unr = 0.0, 0.0
    total_invested_open = 0.0
    total_invested_sold = 0.0

    for sym in syms:
        real = realized.get(sym, 0.0)
        scost = sold_cost.get(sym, 0.0)
        real_pct = (real / scost * 100) if scost > 0 else 0.0
        unr = 0.0
        unr_txt = "0.00"
        qty_txt = "0"

        if sym in pos:
            q, avg = pos[sym]["qty"], pos[sym]["avg_cost"]
            qty_txt = f"{q:g}"
            cost = q * avg
            total_invested_open += cost
            try:
                last = get_last_price(egx_stock(sym).get("stock", {}))
            except:
                last = None
            if last is None:
                unr_txt = "N/A"
            else:
                value = q * last
                unr = (value - est_fee(value)) - cost
                unr_pct = (unr / cost * 100) if cost > 0 else 0.0
                unr_txt = f"{unr:,.2f} ({unr_pct:+.2f}%)"

        total_real += real
        total_invested_sold += scost
        total_unr += unr
        real_txt = f"{real:,.2f} ({real_pct:+.2f}%)" if scost > 0 else f"{real:,.2f}"
        icon = "🟢" if (real + unr) >= 0 else "🔴"

        if qty_txt != "0":
            lines.append(f"{icon} <b>{esc(sym)}</b> (Qty: {qty_txt})\n   Realized: {real_txt} | Unrealized: {unr_txt}")
        else:
            lines.append(f"{icon} <b>{esc(sym)}</b> | Realized: {real_txt} | Unrealized: {unr_txt}")

    net_total = total_real + total_unr
    total_base = total_invested_open + total_invested_sold
    total_pct = (net_total / total_base * 100) if total_base > 0 else 0.0
    lines.append(f"\n<b>Total Invested (Open):</b> {total_invested_open:,.2f} EGP")
    lines.append(f"<b>Total</b> | Realized: {total_real:,.2f} | Unrealized: {total_unr:,.2f} | Net: {net_total:,.2f} ({total_pct:+.2f}%)")
    tg_send(chat_id, "\n".join(lines))
