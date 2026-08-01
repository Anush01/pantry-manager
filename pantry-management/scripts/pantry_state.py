#!/usr/bin/env python3
"""Portable pantry state helper.

Stores user-owned pantry configuration in JSON and event history in SQLite.
The skill folder remains shareable and contains no personal pantry data.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "version": 2,
    "preferred_vendors": ["blinkit", "zepto"],
    "vendor_selection": {
        "default_mode": "compare_cheapest",
        "vendors": ["blinkit", "zepto"],
        "price_basis": "delivered_total",
        "tie_breaker": ["exact_match", "earliest_delivery", "preferred_vendor"],
        "preferred_vendor": "blinkit",
    },
    "default_address_label": None,
    "payment_policy": {
        "require_confirmation_before_cart_write": False,
        "require_confirmation_before_checkout": True,
        "require_confirmation_before_qr": True,
        "auto_generate_upi_qr_for_direct_orders": False,
        "never_authorize_payment": True,
    },
    "budget": {"soft_limit": None, "hard_limit": None, "currency": "INR"},
    "fee_policy": {
        "require_confirmation_when_fees_exceed_items": False,
        "surge_confirmation_threshold": None,
        "currency": "INR",
    },
}

DEFAULT_PREFERENCES: dict[str, Any] = {
    "preferred_brands": {},
    "rejected_terms": {},
    "accepted_substitutions": {},
    "notes": [],
}


def pantry_home() -> Path:
    raw = os.environ.get("PANTRY_HOME")
    if raw:
        return Path(raw).expanduser()
    return Path("~/.pantry").expanduser()


def legacy_state_path(raw: str | None = None) -> Path:
    return Path(raw or os.environ.get("PANTRY_STATE_PATH", "~/.codex/pantry/state.json")).expanduser()


def paths() -> dict[str, Path]:
    root = pantry_home()
    return {
        "home": root,
        "config": root / "config.json",
        "staples": root / "staples.json",
        "preferences": root / "preferences.json",
        "history": root / "history.sqlite",
    }


def deep_update(base: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value
    return base


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return json.loads(json.dumps(default))
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")


def connect_history(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(
        """
        create table if not exists history (
            id integer primary key autoincrement,
            timestamp text not null,
            status text not null,
            vendor text,
            items_json text not null,
            total real,
            currency text not null,
            notes text
        )
        """
    )
    db.execute(
        """
        create table if not exists price_observations (
            id integer primary key autoincrement,
            timestamp text not null,
            vendor text,
            product_id text,
            name text,
            variant text,
            price real,
            mrp real,
            currency text,
            available integer,
            source_history_id integer references history(id)
        )
        """
    )
    db.commit()
    return db


def init_state(overwrite: bool = False) -> None:
    p = paths()
    p["home"].mkdir(parents=True, exist_ok=True)
    if overwrite or not p["config"].exists():
        write_json(p["config"], DEFAULT_CONFIG)
    if overwrite or not p["staples"].exists():
        write_json(p["staples"], [])
    if overwrite or not p["preferences"].exists():
        write_json(p["preferences"], DEFAULT_PREFERENCES)
    connect_history(p["history"]).close()


def load_state(history_limit: int | None = None) -> dict[str, Any]:
    p = paths()
    if not p["config"].exists() and not p["staples"].exists() and not p["preferences"].exists():
        legacy = legacy_state_path()
        if legacy.exists():
            state = read_json(legacy, {})
            state["_storage"] = {
                "mode": "legacy",
                "legacy_state_path": str(legacy),
                "migration_hint": "Run migrate-legacy to move state into PANTRY_HOME.",
            }
            return state

    config = deep_update(json.loads(json.dumps(DEFAULT_CONFIG)), read_json(p["config"], {}))
    state = dict(config)
    state["staples"] = read_json(p["staples"], [])
    state["preferences"] = deep_update(
        json.loads(json.dumps(DEFAULT_PREFERENCES)), read_json(p["preferences"], {})
    )
    state["history"] = read_history(limit=history_limit)
    state["_storage"] = {
        "mode": "pantry_home",
        "pantry_home": str(p["home"]),
        "config": str(p["config"]),
        "staples": str(p["staples"]),
        "preferences": str(p["preferences"]),
        "history": str(p["history"]),
    }
    return state


def read_history(limit: int | None = None) -> list[dict[str, Any]]:
    p = paths()
    if not p["history"].exists():
        return []
    db = connect_history(p["history"])
    try:
        sql = "select * from history order by id"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql = "select * from history order by id desc limit ?"
            params = (limit,)
        rows = [dict(row) for row in db.execute(sql, params).fetchall()]
        if limit is not None:
            rows.reverse()
        for row in rows:
            row["items"] = json.loads(row.pop("items_json") or "[]")
        return rows
    finally:
        db.close()


def upsert_staple(args: argparse.Namespace) -> None:
    init_state()
    p = paths()
    staples = read_json(p["staples"], [])
    found = next((item for item in staples if item.get("name") == args.name), None)
    if found is None:
        found = {"name": args.name}
        staples.append(found)

    found["canonical_query"] = args.query or args.name
    if args.quantity is not None:
        found["target_quantity"] = args.quantity
    if args.unit:
        found["target_unit"] = args.unit
    if args.preferred_variant:
        found["preferred_variants"] = args.preferred_variant
    if args.reject_term:
        found["reject_terms"] = args.reject_term
    if args.substitution:
        found["substitutions"] = args.substitution
    if args.substitution_policy:
        found["substitution_policy"] = args.substitution_policy

    write_json(p["staples"], staples)


def add_history(args: argparse.Namespace) -> dict[str, Any]:
    init_state()
    items = json.loads(args.items) if args.items else []
    if not isinstance(items, list):
        raise SystemExit("--items must be a JSON list")

    timestamp = args.timestamp or datetime.now(timezone.utc).isoformat()
    db = connect_history(paths()["history"])
    try:
        cur = db.execute(
            """
            insert into history (timestamp, status, vendor, items_json, total, currency, notes)
            values (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timestamp,
                args.status,
                args.vendor,
                json.dumps(items, sort_keys=True),
                args.total,
                args.currency,
                args.notes,
            ),
        )
        history_id = int(cur.lastrowid)
        for item in items:
            if not isinstance(item, dict):
                continue
            price = item.get("price")
            if price is None:
                continue
            db.execute(
                """
                insert into price_observations
                (timestamp, vendor, product_id, name, variant, price, mrp, currency, available, source_history_id)
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    item.get("vendor") or args.vendor,
                    str(item.get("productId") or item.get("product_id") or ""),
                    item.get("name") or item.get("title"),
                    item.get("variant") or item.get("pack_size"),
                    price,
                    item.get("mrp"),
                    args.currency,
                    None if item.get("available") is None else int(bool(item.get("available"))),
                    history_id,
                ),
            )
        db.commit()
        row = db.execute("select * from history where id = ?", (history_id,)).fetchone()
        result = dict(row)
        result["items"] = json.loads(result.pop("items_json") or "[]")
        return result
    finally:
        db.close()


def migrate_legacy(args: argparse.Namespace) -> dict[str, Any]:
    source = legacy_state_path(args.legacy_path)
    if not source.exists():
        raise SystemExit(f"Legacy state not found: {source}")

    legacy = read_json(source, {})
    p = paths()
    if args.force and p["history"].exists():
        p["history"].unlink()
    if not args.force and p["history"].exists() and read_history(limit=1):
        raise SystemExit("PANTRY_HOME history already has rows; rerun with --force to replace it.")

    init_state(overwrite=args.force)

    config = deep_update(json.loads(json.dumps(DEFAULT_CONFIG)), read_json(p["config"], {}))
    for key in [
        "preferred_vendors",
        "vendor_selection",
        "default_address_label",
        "payment_policy",
        "budget",
        "fee_policy",
    ]:
        if key in legacy:
            config[key] = legacy[key]
    config["version"] = 2
    write_json(p["config"], config)

    if "staples" in legacy:
        write_json(p["staples"], legacy["staples"])
    if "preferences" in legacy:
        prefs = deep_update(json.loads(json.dumps(DEFAULT_PREFERENCES)), legacy["preferences"])
        write_json(p["preferences"], prefs)

    migrated = 0
    for entry in legacy.get("history", []):
        ns = argparse.Namespace(
            timestamp=entry.get("timestamp"),
            status=entry.get("status", "legacy"),
            vendor=entry.get("vendor"),
            items=json.dumps(entry.get("items", [])),
            total=entry.get("total"),
            currency=entry.get("currency", "INR"),
            notes=entry.get("notes"),
        )
        add_history(ns)
        migrated += 1

    return {"source": str(source), "pantry_home": str(p["home"]), "history_rows_migrated": migrated}


def export_history(args: argparse.Namespace) -> None:
    rows = read_history(limit=args.limit)
    if args.format == "json":
        print(json.dumps(rows, indent=2, sort_keys=True))
        return

    fieldnames = ["id", "timestamp", "status", "vendor", "total", "currency", "notes", "items"]
    writer = csv.DictWriter(sys.stdout, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        out = {key: row.get(key) for key in fieldnames}
        out["items"] = json.dumps(row.get("items", []), sort_keys=True)
        writer.writerow(out)


def print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage portable pantry state.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("paths", help="Print resolved pantry paths.")

    init = sub.add_parser("init", help="Create pantry state files if missing.")
    init.add_argument("--force", action="store_true", help="Overwrite config/staples/preferences.")

    show = sub.add_parser("show", help="Print merged pantry state.")
    show.add_argument("--history-limit", type=int, default=None)

    staple = sub.add_parser("upsert-staple", help="Create or update a staple rule.")
    staple.add_argument("name")
    staple.add_argument("--query")
    staple.add_argument("--quantity", type=float)
    staple.add_argument("--unit")
    staple.add_argument("--preferred-variant", action="append")
    staple.add_argument("--reject-term", action="append")
    staple.add_argument("--substitution", action="append")
    staple.add_argument(
        "--substitution-policy",
        choices=["strict", "nearest_size", "same_brand", "cheapest_equivalent", "ask"],
    )

    history = sub.add_parser("add-history", help="Append an order attempt/result.")
    history.add_argument("--timestamp")
    history.add_argument("--status", required=True)
    history.add_argument("--vendor")
    history.add_argument("--items", help="JSON list of ordered/reviewed items.")
    history.add_argument("--total", type=float)
    history.add_argument("--currency", default="INR")
    history.add_argument("--notes")

    migrate = sub.add_parser("migrate-legacy", help="Copy legacy JSON state into PANTRY_HOME.")
    migrate.add_argument("--legacy-path")
    migrate.add_argument("--force", action="store_true")

    export = sub.add_parser("export-history", help="Export history as JSON or CSV.")
    export.add_argument("--format", choices=["json", "csv"], default="json")
    export.add_argument("--limit", type=int)

    args = parser.parse_args()

    if args.cmd == "paths":
        print_json({key: str(value) for key, value in paths().items()})
    elif args.cmd == "init":
        init_state(overwrite=args.force)
        print_json({key: str(value) for key, value in paths().items()})
    elif args.cmd == "show":
        print_json(load_state(history_limit=args.history_limit))
    elif args.cmd == "upsert-staple":
        upsert_staple(args)
        print_json(load_state())
    elif args.cmd == "add-history":
        print_json(add_history(args))
    elif args.cmd == "migrate-legacy":
        print_json(migrate_legacy(args))
    elif args.cmd == "export-history":
        export_history(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
