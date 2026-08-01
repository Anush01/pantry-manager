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

DEFAULT_GROCERY_LISTS: dict[str, Any] = {
    "version": 1,
    "lists": {
        "daily": {
            "description": "Daily or near-daily groceries.",
            "cadence": "daily",
            "items": [],
        },
        "weekly": {
            "description": "Recurring weekly groceries.",
            "cadence": "weekly",
            "items": [],
        },
        "monthly": {
            "description": "Recurring monthly pantry, household, and personal-care items.",
            "cadence": "monthly",
            "items": [],
        },
        "ad_hoc": {
            "description": "Occasional items that are not recurring staples yet.",
            "cadence": None,
            "items": [],
        },
        "staples": {
            "description": "Backward-compatible staple items.",
            "cadence": None,
            "items": [],
        },
    },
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
        "grocery_lists": root / "grocery_lists.json",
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
    created_grocery_lists = overwrite or not p["grocery_lists"].exists()
    if overwrite or not p["grocery_lists"].exists():
        write_json(p["grocery_lists"], DEFAULT_GROCERY_LISTS)
    if created_grocery_lists:
        sync_staples_list_from_legacy_staples()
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
    state["grocery_lists"] = load_grocery_lists()
    state["preferences"] = deep_update(
        json.loads(json.dumps(DEFAULT_PREFERENCES)), read_json(p["preferences"], {})
    )
    state["history"] = read_history(limit=history_limit)
    state["_storage"] = {
        "mode": "pantry_home",
        "pantry_home": str(p["home"]),
        "config": str(p["config"]),
        "staples": str(p["staples"]),
        "grocery_lists": str(p["grocery_lists"]),
        "preferences": str(p["preferences"]),
        "history": str(p["history"]),
    }
    return state


def normalize_list_name(name: str) -> str:
    return name.strip().lower().replace("-", "_").replace(" ", "_")


def load_grocery_lists() -> dict[str, Any]:
    p = paths()
    raw = read_json(p["grocery_lists"], DEFAULT_GROCERY_LISTS)
    data = deep_update(json.loads(json.dumps(DEFAULT_GROCERY_LISTS)), raw)
    data.setdefault("version", 1)
    data.setdefault("lists", {})
    for list_name, default_list in DEFAULT_GROCERY_LISTS["lists"].items():
        existing = data["lists"].setdefault(list_name, {})
        existing.setdefault("description", default_list.get("description"))
        existing.setdefault("cadence", default_list.get("cadence"))
        existing.setdefault("items", [])
    return data


def write_grocery_lists(data: dict[str, Any]) -> None:
    write_json(paths()["grocery_lists"], data)


def staple_to_list_item(staple: dict[str, Any], source: str) -> dict[str, Any] | None:
    if not isinstance(staple, dict) or not staple.get("name"):
        return None
    item = {
        "name": staple.get("name"),
        "canonical_query": staple.get("canonical_query") or staple.get("name"),
        "target_quantity": staple.get("target_quantity"),
        "target_unit": staple.get("target_unit"),
        "preferred_variants": staple.get("preferred_variants", []),
        "reject_terms": staple.get("reject_terms", []),
        "substitutions": staple.get("substitutions", []),
        "substitution_policy": staple.get("substitution_policy"),
        "active": True,
        "source": source,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    return {key: value for key, value in item.items() if value is not None}


def sync_staples_list_from_legacy_staples() -> None:
    p = paths()
    staples = read_json(p["staples"], [])
    if not staples:
        return
    grocery_lists = load_grocery_lists()
    staples_list = ensure_grocery_list(grocery_lists, "staples")
    if staples_list.get("items"):
        return
    for staple in staples:
        item = staple_to_list_item(staple, source="legacy_staple")
        if item:
            staples_list["items"].append(item)
    write_grocery_lists(grocery_lists)


def ensure_grocery_list(data: dict[str, Any], list_name: str) -> dict[str, Any]:
    normalized = normalize_list_name(list_name)
    lists = data.setdefault("lists", {})
    grocery_list = lists.setdefault(
        normalized,
        {
            "description": f"{normalized.replace('_', ' ').title()} groceries.",
            "cadence": None,
            "items": [],
        },
    )
    grocery_list.setdefault("items", [])
    return grocery_list


def list_item_key(item: dict[str, Any]) -> str:
    return str(item.get("name") or "").strip().lower()


def find_list_item(items: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    needle = name.strip().lower()
    for item in items:
        if list_item_key(item) == needle:
            return item
    return None


def apply_item_args(item: dict[str, Any], args: argparse.Namespace) -> None:
    item["name"] = args.name
    item["canonical_query"] = args.query or item.get("canonical_query") or args.name
    if args.quantity is not None:
        item["target_quantity"] = args.quantity
    if args.unit:
        item["target_unit"] = args.unit
    if args.cadence:
        item["cadence"] = args.cadence
    if args.category:
        item["category"] = args.category
    if args.preferred_vendor:
        item["preferred_vendor"] = args.preferred_vendor
    if args.preferred_variant:
        item["preferred_variants"] = args.preferred_variant
    if args.reject_term:
        item["reject_terms"] = args.reject_term
    if args.substitution:
        item["substitutions"] = args.substitution
    if args.substitution_policy:
        item["substitution_policy"] = args.substitution_policy
    if args.notes:
        item["notes"] = args.notes
    if args.vendor_product_id:
        product_ids = item.setdefault("vendor_product_ids", {})
        for raw in args.vendor_product_id:
            vendor, _, product_id = raw.partition(":")
            if vendor and product_id:
                product_ids[vendor] = product_id
    item.setdefault("active", True)
    if getattr(args, "inactive", False):
        item["active"] = False
    item["updated_at"] = datetime.now(timezone.utc).isoformat()


def upsert_grocery_list_item(args: argparse.Namespace) -> dict[str, Any]:
    init_state()
    data = load_grocery_lists()
    grocery_list = ensure_grocery_list(data, args.list)
    items = grocery_list.setdefault("items", [])
    found = find_list_item(items, args.name)
    if found is None:
        found = {
            "name": args.name,
            "active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": args.source,
        }
        items.append(found)
    apply_item_args(found, args)
    write_grocery_lists(data)
    return {"list": normalize_list_name(args.list), "item": found}


def remove_grocery_list_item(args: argparse.Namespace) -> dict[str, Any]:
    init_state()
    data = load_grocery_lists()
    list_name = normalize_list_name(args.list)
    grocery_list = data.get("lists", {}).get(list_name)
    if not grocery_list:
        raise SystemExit(f"Unknown grocery list: {list_name}")
    items = grocery_list.setdefault("items", [])
    found = find_list_item(items, args.name)
    if found is None:
        raise SystemExit(f"Item not found in {list_name}: {args.name}")

    if args.hard:
        grocery_list["items"] = [item for item in items if item is not found]
        status = "removed"
    else:
        found["active"] = False
        found["removed_at"] = datetime.now(timezone.utc).isoformat()
        status = "deactivated"
    write_grocery_lists(data)
    return {"list": list_name, "status": status, "item": found}


def grocery_list_summary() -> list[dict[str, Any]]:
    data = load_grocery_lists()
    result = []
    for name, grocery_list in sorted(data.get("lists", {}).items()):
        items = grocery_list.get("items", [])
        active_items = [item for item in items if item.get("active", True)]
        result.append(
            {
                "name": name,
                "description": grocery_list.get("description"),
                "cadence": grocery_list.get("cadence"),
                "item_count": len(items),
                "active_item_count": len(active_items),
            }
        )
    return result


def show_grocery_list(args: argparse.Namespace) -> dict[str, Any]:
    data = load_grocery_lists()
    list_name = normalize_list_name(args.list)
    grocery_list = data.get("lists", {}).get(list_name)
    if grocery_list is None:
        raise SystemExit(f"Unknown grocery list: {list_name}")
    if args.all:
        return {"name": list_name, **grocery_list}
    filtered = dict(grocery_list)
    filtered["items"] = [item for item in grocery_list.get("items", []) if item.get("active", True)]
    return {"name": list_name, **filtered}


def restock_plan(args: argparse.Namespace) -> dict[str, Any]:
    data = load_grocery_lists()
    list_name = normalize_list_name(args.list)
    grocery_list = data.get("lists", {}).get(list_name)
    if grocery_list is None:
        raise SystemExit(f"Unknown grocery list: {list_name}")
    selected = []
    for item in grocery_list.get("items", []):
        if not args.include_inactive and not item.get("active", True):
            continue
        selected.append(
            {
                "name": item.get("name"),
                "quantity": item.get("target_quantity"),
                "unit": item.get("target_unit"),
                "query": item.get("canonical_query") or item.get("name"),
                "constraints": {
                    "preferred_variants": item.get("preferred_variants", []),
                    "reject_terms": item.get("reject_terms", []),
                    "preferred_vendor": item.get("preferred_vendor"),
                    "substitution_policy": item.get("substitution_policy"),
                    "vendor_product_ids": item.get("vendor_product_ids", {}),
                },
            }
        )
    return {"list": list_name, "line_items": selected}


def suggest_list_items(args: argparse.Namespace) -> list[dict[str, Any]]:
    history = read_history()
    counts: dict[str, dict[str, Any]] = {}
    existing = {
        list_item_key(item)
        for grocery_list in load_grocery_lists().get("lists", {}).values()
        for item in grocery_list.get("items", [])
        if item.get("active", True)
    }

    for entry in history:
        timestamp = entry.get("timestamp")
        for item in entry.get("items", []):
            if not isinstance(item, dict):
                continue
            raw_name = item.get("requested") or item.get("name") or item.get("title")
            if not raw_name:
                continue
            key = str(raw_name).strip().lower()
            if key in existing:
                continue
            record = counts.setdefault(
                key,
                {
                    "name": raw_name,
                    "count": 0,
                    "last_seen_at": None,
                    "last_vendor": None,
                    "last_price": None,
                    "last_variant": None,
                    "last_product_id": None,
                },
            )
            record["count"] += 1
            if timestamp and (record["last_seen_at"] is None or timestamp > record["last_seen_at"]):
                record["last_seen_at"] = timestamp
                record["last_vendor"] = item.get("vendor") or entry.get("vendor")
                record["last_price"] = item.get("price")
                record["last_variant"] = item.get("variant") or item.get("pack_size")
                record["last_product_id"] = item.get("productId") or item.get("product_id")

    suggestions = [value for value in counts.values() if value["count"] >= args.min_count]
    suggestions.sort(key=lambda item: (-item["count"], item.get("name") or ""))
    return suggestions[: args.limit]


def promote_history_item(args: argparse.Namespace) -> dict[str, Any]:
    needle = args.name.strip().lower()
    best: dict[str, Any] | None = None
    best_timestamp: str | None = None
    count = 0
    for entry in read_history():
        timestamp = entry.get("timestamp")
        for item in entry.get("items", []):
            if not isinstance(item, dict):
                continue
            raw_name = item.get("requested") or item.get("name") or item.get("title")
            if not raw_name:
                continue
            normalized = str(raw_name).strip().lower()
            if needle != normalized and needle not in normalized:
                continue
            count += 1
            if best is None or (timestamp and (best_timestamp is None or timestamp > best_timestamp)):
                best = {"entry": entry, "item": item, "raw_name": raw_name}
                best_timestamp = timestamp

    if best is None:
        raise SystemExit(f"No matching history item found: {args.name}")
    if count < args.min_count and not args.force:
        raise SystemExit(
            f"Found {count} matching history item(s), below --min-count {args.min_count}; rerun with --force to promote anyway."
        )

    item = best["item"]
    entry = best["entry"]
    product_id = item.get("productId") or item.get("product_id")
    vendor = item.get("vendor") or entry.get("vendor")
    vendor_product_id = [f"{vendor}:{product_id}"] if vendor and product_id else None
    ns = argparse.Namespace(
        list=args.list,
        name=args.name,
        query=args.query or best["raw_name"],
        quantity=args.quantity,
        unit=args.unit or item.get("variant") or item.get("pack_size"),
        cadence=args.cadence,
        category=args.category,
        preferred_vendor=args.preferred_vendor or vendor,
        preferred_variant=args.preferred_variant,
        reject_term=args.reject_term,
        substitution=args.substitution,
        substitution_policy=args.substitution_policy,
        notes=args.notes or f"Promoted from {count} history match(es).",
        vendor_product_id=vendor_product_id,
        inactive=False,
        source="history",
    )
    result = upsert_grocery_list_item(ns)
    result["history_match_count"] = count
    result["last_seen_at"] = best_timestamp
    return result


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

    list_args = argparse.Namespace(
        list="staples",
        name=args.name,
        query=args.query,
        quantity=args.quantity,
        unit=args.unit,
        cadence=getattr(args, "cadence", None),
        category=getattr(args, "category", None),
        preferred_vendor=getattr(args, "preferred_vendor", None),
        preferred_variant=args.preferred_variant,
        reject_term=args.reject_term,
        substitution=args.substitution,
        substitution_policy=args.substitution_policy,
        notes=getattr(args, "notes", None),
        vendor_product_id=getattr(args, "vendor_product_id", None),
        inactive=False,
        source="staple",
    )
    upsert_grocery_list_item(list_args)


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
        grocery_lists = load_grocery_lists()
        staples_list = ensure_grocery_list(grocery_lists, "staples")
        staples_list["items"] = []
        for staple in legacy["staples"]:
            item = staple_to_list_item(staple, source="legacy_staple")
            if item:
                staples_list["items"].append(item)
        write_grocery_lists(grocery_lists)
    if "grocery_lists" in legacy:
        write_json(p["grocery_lists"], legacy["grocery_lists"])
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
    staple.add_argument("--cadence")
    staple.add_argument("--category")
    staple.add_argument("--preferred-vendor")
    staple.add_argument("--preferred-variant", action="append")
    staple.add_argument("--reject-term", action="append")
    staple.add_argument("--substitution", action="append")
    staple.add_argument(
        "--substitution-policy",
        choices=["strict", "nearest_size", "same_brand", "cheapest_equivalent", "ask"],
    )
    staple.add_argument("--notes")
    staple.add_argument(
        "--vendor-product-id",
        action="append",
        help="Vendor product mapping as vendor:product_id, e.g. blinkit:3874.",
    )

    sub.add_parser("list-lists", help="Show grocery list names and item counts.")

    show_list = sub.add_parser("show-list", help="Show active items in a grocery list.")
    show_list.add_argument("list")
    show_list.add_argument("--all", action="store_true", help="Include inactive items.")

    list_item = sub.add_parser("upsert-list-item", help="Create or update a grocery list item.")
    list_item.add_argument("list")
    list_item.add_argument("name")
    list_item.add_argument("--query")
    list_item.add_argument("--quantity", type=float)
    list_item.add_argument("--unit")
    list_item.add_argument("--cadence")
    list_item.add_argument("--category")
    list_item.add_argument("--preferred-vendor")
    list_item.add_argument("--preferred-variant", action="append")
    list_item.add_argument("--reject-term", action="append")
    list_item.add_argument("--substitution", action="append")
    list_item.add_argument(
        "--substitution-policy",
        choices=["strict", "nearest_size", "same_brand", "cheapest_equivalent", "ask"],
    )
    list_item.add_argument("--notes")
    list_item.add_argument(
        "--vendor-product-id",
        action="append",
        help="Vendor product mapping as vendor:product_id, e.g. blinkit:3874.",
    )
    list_item.add_argument("--inactive", action="store_true")
    list_item.add_argument("--source", default="manual")

    remove_item = sub.add_parser("remove-list-item", help="Deactivate or delete a grocery list item.")
    remove_item.add_argument("list")
    remove_item.add_argument("name")
    remove_item.add_argument("--hard", action="store_true", help="Delete instead of marking inactive.")

    plan = sub.add_parser("restock-plan", help="Return line items for a grocery list.")
    plan.add_argument("list")
    plan.add_argument("--include-inactive", action="store_true")

    suggest = sub.add_parser("suggest-list-items", help="Suggest recurring items from order history.")
    suggest.add_argument("--min-count", type=int, default=2)
    suggest.add_argument("--limit", type=int, default=20)

    promote = sub.add_parser("promote-history-item", help="Promote a recurring history item into a grocery list.")
    promote.add_argument("list")
    promote.add_argument("name")
    promote.add_argument("--query")
    promote.add_argument("--quantity", type=float)
    promote.add_argument("--unit")
    promote.add_argument("--cadence")
    promote.add_argument("--category")
    promote.add_argument("--preferred-vendor")
    promote.add_argument("--preferred-variant", action="append")
    promote.add_argument("--reject-term", action="append")
    promote.add_argument("--substitution", action="append")
    promote.add_argument(
        "--substitution-policy",
        choices=["strict", "nearest_size", "same_brand", "cheapest_equivalent", "ask"],
    )
    promote.add_argument("--notes")
    promote.add_argument("--min-count", type=int, default=2)
    promote.add_argument("--force", action="store_true")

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
    elif args.cmd == "list-lists":
        print_json(grocery_list_summary())
    elif args.cmd == "show-list":
        print_json(show_grocery_list(args))
    elif args.cmd == "upsert-list-item":
        print_json(upsert_grocery_list_item(args))
    elif args.cmd == "remove-list-item":
        print_json(remove_grocery_list_item(args))
    elif args.cmd == "restock-plan":
        print_json(restock_plan(args))
    elif args.cmd == "suggest-list-items":
        print_json(suggest_list_items(args))
    elif args.cmd == "promote-history-item":
        print_json(promote_history_item(args))
    elif args.cmd == "add-history":
        print_json(add_history(args))
    elif args.cmd == "migrate-legacy":
        print_json(migrate_legacy(args))
    elif args.cmd == "export-history":
        export_history(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
