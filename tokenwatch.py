#!/usr/bin/env python3
"""
tokenwatch — Zero-cost, local-first AI Subscription & Cost Guardian.
Author: Aman Kumawat
Pure Python standard library (zero pip dependencies).
"""

from __future__ import annotations

import argparse
import csv
import http.server
import json
import os
import socketserver
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

VERSION = "0.1.0"
APP_DIR = Path.home() / ".tokenwatch"
DB_PATH = APP_DIR / "usage.db"
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "daily_budget_usd": 2.0,
    "monthly_budget_usd": 30.0,
    "currency": "USD",
    "usd_to_inr": 86.0,
    "warn_threshold": 0.80,
    "fallback_url": "http://localhost:11434",
    "fallback_model": "qwen2.5-coder",
}

DEFAULT_PRICES: dict[str, dict[str, float]] = {
    "claude-opus-4": {"in": 15.0, "out": 75.0, "cache_write": 18.75, "cache_read": 1.50},
    "claude-sonnet-4": {"in": 3.0, "out": 15.0, "cache_write": 3.75, "cache_read": 0.30},
    "claude-haiku-4": {"in": 0.80, "out": 4.0, "cache_write": 1.0, "cache_read": 0.08},
    "claude-3-7-sonnet": {"in": 3.0, "out": 15.0, "cache_write": 3.75, "cache_read": 0.30},
    "claude-3-5-sonnet": {"in": 3.0, "out": 15.0, "cache_write": 3.75, "cache_read": 0.30},
    "gpt-4.1": {"in": 2.0, "out": 8.0, "cache_write": 2.0, "cache_read": 0.50},
    "gpt-4o": {"in": 2.50, "out": 10.0, "cache_write": 2.50, "cache_read": 1.25},
    "gpt-4o-mini": {"in": 0.15, "out": 0.60, "cache_write": 0.15, "cache_read": 0.075},
    "o3-mini": {"in": 1.10, "out": 4.40, "cache_write": 1.10, "cache_read": 0.55},
    "gemini-2.5-pro": {"in": 1.25, "out": 10.0, "cache_write": 1.25, "cache_read": 0.31},
    "gemini-2.5-flash": {"in": 0.15, "out": 0.60, "cache_write": 0.15, "cache_read": 0.04},
    "deepseek-chat": {"in": 0.27, "out": 1.10, "cache_write": 0.27, "cache_read": 0.07},
    "local": {"in": 0.0, "out": 0.0, "cache_write": 0.0, "cache_read": 0.0},
    "default": {"in": 2.0, "out": 8.0, "cache_write": 2.0, "cache_read": 0.50},
}

USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def ensure_app_dir() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    ensure_app_dir()
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def load_prices() -> dict[str, dict[str, float]]:
    prices = dict(DEFAULT_PRICES)
    candidates = [
        Path.cwd() / "prices.json",
        Path(__file__).resolve().parent / "prices.json",
        APP_DIR / "prices.json",
    ]
    for path in candidates:
        if path.exists():
            try:
                user_prices = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(user_prices, dict):
                    prices.update(user_prices)
                    break
            except json.JSONDecodeError:
                pass
    return prices


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def to_usd(amount: float | None, currency: str, usd_to_inr: float, default_usd: float) -> float:
    if amount is None:
        return default_usd
    if currency.upper() == "INR":
        return amount / usd_to_inr if usd_to_inr > 0 else amount
    return amount


def match_price(
    model: str,
    prices: dict[str, dict[str, float]],
    is_local: bool = False,
) -> dict[str, float]:
    if is_local:
        return prices.get("local", DEFAULT_PRICES["local"])
    m = (model or "").lower()
    if m.startswith("ollama/") or m.endswith(":local"):
        return prices.get("local", DEFAULT_PRICES["local"])
    if m in prices:
        return prices[m]
    for key in sorted(prices.keys(), key=len, reverse=True):
        if key not in ("default", "local") and key in m:
            return prices[key]
    return prices.get("default", DEFAULT_PRICES["default"])


def calc_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write: int,
    cache_read: int,
    prices: dict[str, dict[str, float]],
    is_local: bool = False,
) -> float:
    p = match_price(model, prices, is_local=is_local)
    cost = (
        input_tokens * p.get("in", 0.0)
        + output_tokens * p.get("out", 0.0)
        + cache_write * p.get("cache_write", 0.0)
        + cache_read * p.get("cache_read", 0.0)
    ) / 1_000_000.0
    return round(cost, 6)


def fmt_money(usd: float, cfg: dict[str, Any], currency_override: str | None = None) -> str:
    cur = (currency_override or cfg.get("currency", "USD")).upper()
    if cur == "INR":
        val = usd * float(cfg.get("usd_to_inr", 86.0))
        return f"₹{val:,.2f}"
    return f"${usd:,.4f}" if usd < 0.1 else f"${usd:,.2f}"


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def bar(ratio: float, width: int = 24) -> str:
    ratio = max(0.0, min(ratio, 1.0))
    filled = int(round(ratio * width))
    raw = "█" * filled + "░" * (width - filled)
    if ratio >= 1.0:
        return c(raw, "31")
    if ratio >= 0.8:
        return c(raw, "33")
    return c(raw, "32")


def get_db() -> sqlite3.Connection:
    ensure_app_dir()
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            ts TEXT NOT NULL,
            day TEXT NOT NULL,
            month TEXT NOT NULL,
            source TEXT NOT NULL,
            project TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            cache_write_tokens INTEGER DEFAULT 0,
            cache_read_tokens INTEGER DEFAULT 0,
            cost_usd REAL DEFAULT 0.0
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_day ON events(day)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_month ON events(month)")
    conn.commit()
    return conn


def upsert_event(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    ts: str,
    source: str,
    project: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int,
    cache_read_tokens: int,
    prices: dict[str, dict[str, float]],
    is_local: bool = False,
) -> None:
    day = ts[:10] if len(ts) >= 10 else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    month = day[:7]
    cost = calc_cost_usd(
        model, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens,
        prices, is_local=is_local,
    )
    conn.execute(
        """
        INSERT INTO events (
            event_id, ts, day, month, source, project, model,
            input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, cost_usd
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(event_id) DO UPDATE SET
            cost_usd = CASE
                WHEN excluded.input_tokens >= input_tokens
                 AND excluded.output_tokens >= output_tokens
                 AND excluded.cache_write_tokens >= cache_write_tokens
                 AND excluded.cache_read_tokens >= cache_read_tokens
                THEN excluded.cost_usd
                ELSE cost_usd
            END,
            input_tokens = MAX(input_tokens, excluded.input_tokens),
            output_tokens = MAX(output_tokens, excluded.output_tokens),
            cache_write_tokens = MAX(cache_write_tokens, excluded.cache_write_tokens),
            cache_read_tokens = MAX(cache_read_tokens, excluded.cache_read_tokens)
        """,
        (
            event_id, ts, day, month, source, project, model,
            input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, cost,
        ),
    )


def find_claude_roots(extra_paths: list[str] | None = None) -> list[Path]:
    roots: list[Path] = []
    if extra_paths:
        for p in extra_paths:
            path = Path(os.path.expanduser(p))
            if path.exists():
                roots.append(path)
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_dir:
        for part in env_dir.split(","):
            cand = Path(os.path.expanduser(part.strip())) / "projects"
            if cand.exists():
                roots.append(cand)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    default_cands = [
        Path.home() / ".claude" / "projects",
        (Path(xdg) if xdg else Path.home() / ".config") / "claude" / "projects",
    ]
    for cand in default_cands:
        if cand.exists() and cand not in roots:
            roots.append(cand)
    return roots


def scan_claude_logs(extra_paths: list[str] | None = None) -> tuple[int, int]:
    roots = find_claude_roots(extra_paths)
    if not roots:
        return 0, 0

    prices = load_prices()
    conn = get_db()
    files_scanned = 0
    dedup: dict[str, dict[str, Any]] = {}

    for root in roots:
        for jsonl in root.rglob("*.jsonl"):
            files_scanned += 1
            fallback_project = jsonl.parent.name
            try:
                with jsonl.open("r", encoding="utf-8", errors="replace") as f:
                    for idx, line in enumerate(f):
                        line = line.strip()
                        if not line or '"usage"' not in line:
                            continue
                        try:
                            rec = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if rec.get("type") != "assistant":
                            continue
                        msg = rec.get("message") or {}
                        usage = msg.get("usage")
                        if not isinstance(usage, dict):
                            continue

                        req_id = rec.get("requestId") or msg.get("id") or f"{jsonl.stem}:{idx}"
                        event_id = f"claude:{req_id}"
                        ts = rec.get("timestamp") or datetime.now(timezone.utc).isoformat()
                        cwd = rec.get("cwd")
                        project = Path(cwd).name if cwd else fallback_project
                        model = msg.get("model") or "unknown"

                        inp = int(usage.get("input_tokens") or 0)
                        out = int(usage.get("output_tokens") or 0)
                        cw = int(usage.get("cache_creation_input_tokens") or 0)
                        cr = int(usage.get("cache_read_input_tokens") or 0)

                        prev = dedup.get(event_id)
                        if prev is None:
                            dedup[event_id] = {
                                "ts": ts, "project": project, "model": model,
                                "in": inp, "out": out, "cw": cw, "cr": cr,
                            }
                        else:
                            prev["in"] = max(prev["in"], inp)
                            prev["out"] = max(prev["out"], out)
                            prev["cw"] = max(prev["cw"], cw)
                            prev["cr"] = max(prev["cr"], cr)
            except OSError:
                continue

    for eid, d in dedup.items():
        upsert_event(
            conn,
            event_id=eid,
            ts=d["ts"],
            source="claude-code",
            project=d["project"],
            model=d["model"],
            input_tokens=d["in"],
            output_tokens=d["out"],
            cache_write_tokens=d["cw"],
            cache_read_tokens=d["cr"],
            prices=prices,
        )
    conn.commit()
    conn.close()
    return files_scanned, len(dedup)


def get_spend_totals(conn: sqlite3.Connection) -> tuple[float, float]:
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    month = now.strftime("%Y-%m")
    today_usd = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM events WHERE day = ?", (today,)).fetchone()[0]
    month_usd = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM events WHERE month = ?", (month,)).fetchone()[0]
    return float(today_usd), float(month_usd)


def render_dashboard(
    *,
    today_usd: float,
    month_usd: float,
    projects: list[tuple[str, int, float]],
    models: list[tuple[str, int, float]],
    cache_read: int,
    total_in: int,
    cfg: dict[str, Any],
    currency: str | None = None,
    daily_budget: float | None = None,
    monthly_budget: float | None = None,
    demo: bool = False,
) -> None:
    cur = (currency or cfg.get("currency", "USD")).upper()
    fx = float(cfg.get("usd_to_inr", 86.0))
    d_budget = to_usd(daily_budget, cur, fx, float(cfg["daily_budget_usd"]))
    m_budget = to_usd(monthly_budget, cur, fx, float(cfg["monthly_budget_usd"]))
    d_ratio = (today_usd / d_budget) if d_budget > 0 else 0.0
    m_ratio = (month_usd / m_budget) if m_budget > 0 else 0.0

    title = " tokenwatch — AI Cost Guardian " + (c("[DEMO MODE]", "35") if demo else c("[LOCAL-FIRST]", "36"))
    print("\n" + c("═" * 62, "90"))
    print(c(title, "1"))
    print(c("═" * 62, "90"))

    print(f"  Today Spend   : {c(fmt_money(today_usd, cfg, cur), '1')} / {fmt_money(d_budget, cfg, cur)}")
    print(f"                  {bar(d_ratio)}  {d_ratio * 100:5.1f}%")
    print(f"  Month Spend   : {c(fmt_money(month_usd, cfg, cur), '1')} / {fmt_money(m_budget, cfg, cur)}")
    print(f"                  {bar(m_ratio)}  {m_ratio * 100:5.1f}%")

    warn = float(cfg.get("warn_threshold", 0.80))
    if d_ratio >= 1.0:
        print("\n  " + c("ALERT: Daily budget exceeded! Proxy fallback -> local model.", "31;1"))
    elif d_ratio >= warn:
        print("\n  " + c(f"WARNING: Daily spend crossed {int(warn * 100)}% of budget.", "33;1"))

    if projects:
        print("\n" + c("  Top Projects (This Month)", "1"))
        print(c("  " + "-" * 56, "90"))
        max_cost = max(p[2] for p in projects) or 1.0
        for name, toks, cost in projects[:6]:
            mini = bar(cost / max_cost, width=10)
            print(f"  {name[:22]:<22} {mini}  {fmt_tokens(toks):>8}  {fmt_money(cost, cfg, cur):>10}")

    if models:
        print("\n" + c("  Usage by Model (This Month)", "1"))
        print(c("  " + "-" * 56, "90"))
        for name, toks, cost in models[:6]:
            print(f"  {name[:30]:<30} {fmt_tokens(toks):>10}  {fmt_money(cost, cfg, cur):>12}")

    denom = total_in + cache_read
    if denom > 0:
        hit_pct = (cache_read / denom) * 100
        print(f"\n  Prompt Cache Efficiency : {c(f'{hit_pct:.1f}%', '36;1')} cache reads")

    print(c("═" * 62, "90") + "\n")


def cmd_report(args: argparse.Namespace) -> None:
    cfg = load_config()
    if args.demo:
        render_dashboard(
            today_usd=1.74,
            month_usd=21.40,
            projects=[
                ("saas-checkout", 18_400_000, 11.80),
                ("tokenwatch", 6_200_000, 4.95),
                ("portfolio-next", 4_100_000, 2.85),
                ("whatsapp-bot", 2_300_000, 1.80),
            ],
            models=[
                ("claude-sonnet-4", 21_500_000, 14.20),
                ("gpt-4o", 5_100_000, 5.10),
                ("gemini-2.5-flash", 4_400_000, 2.10),
                ("ollama/qwen2.5-coder", 9_800_000, 0.00),
            ],
            cache_read=26_400_000,
            total_in=2_100_000,
            cfg=cfg,
            currency=args.currency,
            daily_budget=args.daily_budget,
            monthly_budget=args.monthly_budget,
            demo=True,
        )
        return

    conn = get_db()
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    today_usd, month_usd = get_spend_totals(conn)

    projects = conn.execute(
        """
        SELECT project,
               SUM(input_tokens + output_tokens + cache_write_tokens + cache_read_tokens) AS toks,
               SUM(cost_usd) AS cost
        FROM events WHERE month = ?
        GROUP BY project ORDER BY cost DESC
        """,
        (month,),
    ).fetchall()

    models = conn.execute(
        """
        SELECT model,
               SUM(input_tokens + output_tokens + cache_write_tokens + cache_read_tokens) AS toks,
               SUM(cost_usd) AS cost
        FROM events WHERE month = ?
        GROUP BY model ORDER BY cost DESC
        """,
        (month,),
    ).fetchall()

    row = conn.execute(
        "SELECT COALESCE(SUM(cache_read_tokens), 0), COALESCE(SUM(input_tokens + cache_write_tokens), 0) "
        "FROM events WHERE month = ?",
        (month,),
    ).fetchone()
    conn.close()

    if not projects and month_usd == 0:
        print(c("No usage records yet.", "33"))
        print("Try: python tokenwatch.py scan   OR   python tokenwatch.py report --demo")
        return

    render_dashboard(
        today_usd=today_usd,
        month_usd=month_usd,
        projects=projects,
        models=models,
        cache_read=int(row[0]),
        total_in=int(row[1]),
        cfg=cfg,
        currency=args.currency,
        daily_budget=args.daily_budget,
        monthly_budget=args.monthly_budget,
    )


def cmd_scan(args: argparse.Namespace) -> None:
    files, events = scan_claude_logs(args.path)
    if files == 0:
        print(c("No Claude Code JSONL logs found in default paths (~/.claude/projects).", "33"))
        print("Tip: pass --path /your/logs/dir OR test with: python tokenwatch.py report --demo")
        return
    print(c(f"Scanned {files} log file(s) -> {events} unique API requests synced (deduplicated).", "32"))
    cmd_report(argparse.Namespace(demo=False, currency=args.currency, daily_budget=None, monthly_budget=None))


def cmd_log(args: argparse.Namespace) -> None:
    prices = load_prices()
    conn = get_db()
    ts = datetime.now(timezone.utc).isoformat()
    eid = f"manual:{ts}:{args.project}:{args.model}"
    is_loc = args.provider.lower() == "ollama"
    upsert_event(
        conn,
        event_id=eid,
        ts=ts,
        source=args.provider,
        project=args.project,
        model=args.model,
        input_tokens=args.input,
        output_tokens=args.output,
        cache_write_tokens=0,
        cache_read_tokens=0,
        prices=prices,
        is_local=is_loc,
    )
    conn.commit()
    cost = calc_cost_usd(args.model, args.input, args.output, 0, 0, prices, is_local=is_loc)
    conn.close()
    cfg = load_config()
    print(c(f"Logged {args.model} ({args.input} in / {args.output} out) = {fmt_money(cost, cfg)}", "32"))


def cmd_config(args: argparse.Namespace) -> None:
    cfg = load_config()
    changed = False
    cur = (args.currency or cfg.get("currency", "USD")).upper()
    fx = args.usd_to_inr if args.usd_to_inr is not None else float(cfg.get("usd_to_inr", 86.0))
    if args.currency:
        cfg["currency"] = cur
        changed = True
    if args.usd_to_inr is not None:
        cfg["usd_to_inr"] = fx
        changed = True
    if args.daily_budget is not None:
        cfg["daily_budget_usd"] = round(to_usd(args.daily_budget, cur, fx, cfg["daily_budget_usd"]), 4)
        changed = True
    if args.monthly_budget is not None:
        cfg["monthly_budget_usd"] = round(to_usd(args.monthly_budget, cur, fx, cfg["monthly_budget_usd"]), 4)
        changed = True
    if args.fallback_url:
        cfg["fallback_url"] = args.fallback_url.rstrip("/")
        changed = True
    if args.fallback_model:
        cfg["fallback_model"] = args.fallback_model
        changed = True
    if changed:
        save_config(cfg)
        print(c("Updated ~/.tokenwatch/config.json", "32"))
    print(json.dumps(cfg, indent=2))


def cmd_export(args: argparse.Namespace) -> None:
    conn = get_db()
    rows = conn.execute(
        "SELECT ts, source, project, model, input_tokens, output_tokens, cache_write_tokens, cache_read_tokens, cost_usd "
        "FROM events ORDER BY ts DESC"
    ).fetchall()
    conn.close()
    out = Path(args.output)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "source", "project", "model", "input_tokens", "output_tokens", "cache_write", "cache_read", "cost_usd"])
        w.writerows(rows)
    print(c(f"Exported {len(rows)} row(s) to {out}", "32"))


def cmd_proxy(args: argparse.Namespace) -> None:
    cfg = load_config()
    prices = load_prices()
    cur = (args.currency or cfg.get("currency", "USD")).upper()
    fx = float(cfg.get("usd_to_inr", 86.0))
    upstream = args.upstream.rstrip("/")
    fallback_url = (args.fallback_url or cfg["fallback_url"]).rstrip("/")
    fallback_model = args.fallback_model or cfg["fallback_model"]
    daily_budget = to_usd(args.daily_budget, cur, fx, float(cfg["daily_budget_usd"]))
    project_name = args.project

    class GuardHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *msg_args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            if self.path.rstrip("/") == "/health":
                body = json.dumps({"status": "ok", "version": VERSION}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            headers = {}
            auth = self.headers.get("Authorization")
            if auth:
                headers["Authorization"] = auth
            req = urllib.request.Request(f"{upstream}{self.path}", headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    resp_bytes = resp.read()
                    status = resp.status
                    ctype = resp.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as e:
                resp_bytes = e.read()
                status = e.code
                ctype = e.headers.get("Content-Type", "application/json")
            except Exception as e:
                resp_bytes = json.dumps({"error": f"upstream error: {e}"}).encode("utf-8")
                status = 502
                ctype = "application/json"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(resp_bytes)))
            self.end_headers()
            self.wfile.write(resp_bytes)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"invalid json"}')
                return

            if payload.get("stream", False):
                print(c("[INFO] Streaming request detected — response buffered, token logging skipped in v0.1.", "90"))

            conn = get_db()
            today_usd, _ = get_spend_totals(conn)
            conn.close()

            used_fallback = False
            target_base = upstream
            req_model = payload.get("model", "unknown")

            if daily_budget > 0 and today_usd >= daily_budget:
                used_fallback = True
                target_base = fallback_url
                payload["model"] = fallback_model
                print(c(f"[FALLBACK] Daily cap ({fmt_money(daily_budget, cfg, cur)}) hit -> routing to {fallback_model} @ {fallback_url}", "33"))
            elif daily_budget > 0 and today_usd >= daily_budget * float(cfg.get("warn_threshold", 0.8)):
                print(c(f"[WARN] Spend {fmt_money(today_usd, cfg, cur)} / {fmt_money(daily_budget, cfg, cur)}", "33"))

            forward_body = json.dumps(payload).encode("utf-8")
            forward_url = f"{target_base}{self.path}"
            headers = {"Content-Type": "application/json"}
            auth = self.headers.get("Authorization")
            if auth and not used_fallback:
                headers["Authorization"] = auth

            req = urllib.request.Request(forward_url, data=forward_body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    resp_bytes = resp.read()
                    status = resp.status
                    ctype = resp.headers.get("Content-Type", "application/json")
            except urllib.error.HTTPError as e:
                resp_bytes = e.read()
                status = e.code
                ctype = e.headers.get("Content-Type", "application/json")
            except Exception as e:
                resp_bytes = json.dumps({"error": f"upstream error: {e}"}).encode("utf-8")
                status = 502
                ctype = "application/json"

            if not payload.get("stream", False) and status < 400:
                try:
                    data = json.loads(resp_bytes.decode("utf-8"))
                    usage = data.get("usage") or {}
                    p_tok = int(usage.get("prompt_tokens") or 0)
                    c_tok = int(usage.get("completion_tokens") or 0)
                    used_model = fallback_model if used_fallback else (data.get("model") or req_model)
                    fallback_is_local = used_fallback and is_local_url(fallback_url)
                    if p_tok or c_tok:
                        conn = get_db()
                        ts = datetime.now(timezone.utc).isoformat()
                        eid = f"proxy:{data.get('id', ts)}"
                        upsert_event(
                            conn,
                            event_id=eid,
                            ts=ts,
                            source="proxy-fallback" if used_fallback else "proxy",
                            project=project_name,
                            model=used_model,
                            input_tokens=p_tok,
                            output_tokens=c_tok,
                            cache_write_tokens=0,
                            cache_read_tokens=0,
                            prices=prices,
                            is_local=fallback_is_local,
                        )
                        conn.commit()
                        conn.close()
                        cost = calc_cost_usd(used_model, p_tok, c_tok, 0, 0, prices, is_local=fallback_is_local)
                        tag = c("FREE", "32") if cost == 0 else fmt_money(cost, cfg, cur)
                        print(f"[LOG] {used_model:<24} {p_tok} in / {c_tok} out  ->  {tag}")
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass

            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(resp_bytes)))
            self.end_headers()
            self.wfile.write(resp_bytes)

    class ReusableServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
        allow_reuse_address = True

    server = ReusableServer(("127.0.0.1", args.port), GuardHandler)
    print(c(f"tokenwatch Cost-Guard Proxy running on http://127.0.0.1:{args.port}", "1;36"))
    print(f"  Upstream : {upstream}")
    print(f"  Budget   : {fmt_money(daily_budget, cfg, cur)}/day")
    print(f"  Fallback : {fallback_model} @ {fallback_url}")
    print(f"  Health   : http://127.0.0.1:{args.port}/health")
    print(c(f"  Point your OpenAI base_url to http://127.0.0.1:{args.port}/v1\n", "90"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nProxy stopped.")
        server.server_close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tokenwatch", description="Zero-cost, local-first AI Subscription & Cost Guardian.")
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = p.add_subparsers(dest="cmd")

    s_scan = sub.add_parser("scan", help="Scan local AI coding agent logs (Claude Code JSONL, deduplicated)")
    s_scan.add_argument("--path", action="append", help="Extra log directory to scan")
    s_scan.add_argument("--currency", choices=["USD", "INR", "usd", "inr"])
    s_scan.set_defaults(func=cmd_scan)

    s_rep = sub.add_parser("report", help="Show local spending dashboard")
    s_rep.add_argument("--demo", action="store_true", help="Show sample dashboard")
    s_rep.add_argument("--currency", choices=["USD", "INR", "usd", "inr"])
    s_rep.add_argument("--daily-budget", type=float)
    s_rep.add_argument("--monthly-budget", type=float)
    s_rep.set_defaults(func=cmd_report)

    s_log = sub.add_parser("log", help="Manually log token usage from any provider")
    s_log.add_argument("--provider", default="custom")
    s_log.add_argument("--project", default="default")
    s_log.add_argument("--model", required=True)
    s_log.add_argument("--input", type=int, required=True)
    s_log.add_argument("--output", type=int, required=True)
    s_log.set_defaults(func=cmd_log)

    s_cfg = sub.add_parser("config", help="View or update local budgets & currency")
    s_cfg.add_argument("--daily-budget", type=float)
    s_cfg.add_argument("--monthly-budget", type=float)
    s_cfg.add_argument("--currency", choices=["USD", "INR", "usd", "inr"])
    s_cfg.add_argument("--usd-to-inr", type=float)
    s_cfg.add_argument("--fallback-url")
    s_cfg.add_argument("--fallback-model")
    s_cfg.set_defaults(func=cmd_config)

    s_exp = sub.add_parser("export", help="Export usage history to CSV")
    s_exp.add_argument("--output", default="tokenwatch-export.csv")
    s_exp.set_defaults(func=cmd_export)

    s_prx = sub.add_parser("proxy", help="Run local OpenAI-compatible cost-guard proxy with Ollama fallback")
    s_prx.add_argument("--port", type=int, default=8787)
    s_prx.add_argument("--upstream", default="https://api.openai.com")
    s_prx.add_argument("--daily-budget", type=float)
    s_prx.add_argument("--currency", choices=["USD", "INR", "usd", "inr"])
    s_prx.add_argument("--fallback-url")
    s_prx.add_argument("--fallback-model")
    s_prx.add_argument("--project", default="proxy-app")
    s_prx.set_defaults(func=cmd_proxy)

    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if not hasattr(args, "func"):
        cmd_report(argparse.Namespace(demo=False, currency=None, daily_budget=None, monthly_budget=None))
        return
    args.func(args)


if __name__ == "__main__":
    main()