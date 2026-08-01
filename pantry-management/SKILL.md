---
name: pantry-management
description: Manage grocery and pantry workflows across live delivery apps with webcmd. Use when Codex is asked to order groceries, manage recurring grocery lists, restock daily/weekly/monthly staples, compare Blinkit/Zepto or other vendors, edit carts, review checkout totals, generate UPI QR codes safely, maintain pantry preferences/history, migrate pantry data, or help package/share this pantry system for other users.
---

# Pantry Management

## Core Rule

Treat pantry work as a configurable shopping workflow. Normalize the user request into line items, apply pantry policy, inspect live vendor state, and keep payment authorization with the user.

Read `references/pantry-policy.md` before shopping decisions, substitutions, cart changes, checkout decisions, QR generation, or pantry-state updates.

Read `references/sharing.md` when the user asks to install, migrate, publish, share, onboard another user, or move pantry state outside Codex.

Use `scripts/pantry_state.py` for deterministic pantry state reads and writes. Prefer `PANTRY_HOME` for user-owned state. Use `PANTRY_STATE_PATH` only for legacy single-file state or explicit overrides.

## State Model

Do not store user pantry data inside the skill folder. The skill folder is shareable code and policy only.

Default user data location:

```text
${PANTRY_HOME:-~/.pantry}/
  config.json
  staples.json
  grocery_lists.json
  preferences.json
  history.sqlite
```

Useful commands:

```bash
python3 scripts/pantry_state.py init
python3 scripts/pantry_state.py show
python3 scripts/pantry_state.py list-lists
python3 scripts/pantry_state.py show-list weekly
python3 scripts/pantry_state.py upsert-list-item weekly "Pepsi Zero" --query "Pepsi Zero Sugar" --quantity 1 --unit "300 ml"
python3 scripts/pantry_state.py restock-plan weekly
python3 scripts/pantry_state.py suggest-list-items --min-count 2
python3 scripts/pantry_state.py promote-history-item weekly "RiteBite Max Protein Ultimate"
python3 scripts/pantry_state.py migrate-legacy
python3 scripts/pantry_state.py add-history --status upi_qr_generated --vendor blinkit --items '[...]' --total 122
python3 scripts/pantry_state.py export-history --format csv
```

## Request Shapes

Support the same item loop for:

- Direct order: `order bananas`, `order Pepsi Zero 500 ml and bananas`
- Multi-item pantry refill: `restock daily pantry`
- Grocery list management: `add milk to my daily list`, `show my weekly groceries`, `remove Pepsi Zero from monthly`
- History learning: `what should be on my regular grocery list?`, `suggest recurring items from history`
- Vendor-specific order: `use Blinkit only`
- Compare-only: `compare Blinkit and Zepto for avocados`
- Cart edit: `remove bananas from Blinkit cart`
- Preference update: `never buy banana chips when I ask for bananas`
- Migration/setup: `move pantry history out of Codex`, `set this up for my friend`

For ambiguous requests, make the safest useful assumption only when it does not spend money or modify a cart. Ask before cart changes if the item identity, quantity, address, substitution policy, or budget is unclear.

## Shopping Workflow

1. Load pantry policy and state with `scripts/pantry_state.py show`.
2. For grocery-list edits, use `upsert-list-item`, `remove-list-item`, `list-lists`, `show-list`, or `suggest-list-items`; do not touch vendor carts.
3. For `restock <list>` requests, run `restock-plan <list>` and convert its `line_items` into shopping line items.
4. Convert direct order requests into line items with `name`, `quantity`, `unit`, `constraints`, `substitution_policy`, and optional `vendor`.
5. Resolve vendor intent before touching carts.
6. Inspect every vendor cart that might be modified before adding anything.
7. Search live vendor results. Prefer `webcmd <vendor>` adapters; use browser commands only when adapter coverage is insufficient.
8. Select products by exact grocery identity, requested unit/pack size, availability, saved preferences, delivered total, and freshness.
9. For substitutions, obey the line item policy: `strict`, `nearest_size`, `same_brand`, `cheapest_equivalent`, or `ask`.
10. For order requests, create a cart transaction: `observed_before`, `planned_changes`, `observed_after`, `checkout_review`, and `payment_status`.
11. Add only the chosen quantity. For `3 pcs`, prefer one `3 pcs` pack over multiple separate units.
12. Verify the post-add cart by adapter or visible UI. Stop if unrelated cart lines appear unexpectedly.
13. Review visible checkout/cart totals, including delivery, handling, small-cart, platform, surge, tip, donation, discounts, and substitutions. Treat visible bill totals as the source of truth when adapters disagree.
14. Follow payment policy. Direct grocery order requests may proceed to UPI QR generation when policy allows it, the cart contains only expected items, checkout is valid, address is clear, and total does not cross a hard limit.
15. Stop at QR generation. Never approve UPI payment, enter OTP/PIN, enter CVV, or complete irreversible payment authorization.
16. Update pantry history with observed items, substitutions, visible fees, QR/payment status, and failures.

## Grocery List Workflow

Use grocery lists for items the user buys repeatedly. Default lists are `daily`, `weekly`, `monthly`, `ad_hoc`, and `staples`.

For list management:

```bash
python3 scripts/pantry_state.py list-lists
python3 scripts/pantry_state.py show-list weekly
python3 scripts/pantry_state.py upsert-list-item weekly "Pepsi Zero" --query "Pepsi Zero Sugar" --quantity 1 --unit "300 ml" --substitution-policy cheapest_equivalent
python3 scripts/pantry_state.py remove-list-item weekly "Pepsi Zero"
python3 scripts/pantry_state.py suggest-list-items --min-count 2
python3 scripts/pantry_state.py promote-history-item weekly "RiteBite Max Protein Ultimate"
```

For restocking:

```bash
python3 scripts/pantry_state.py restock-plan daily
python3 scripts/pantry_state.py restock-plan weekly
python3 scripts/pantry_state.py restock-plan monthly
```

The `restock-plan` output is the source of truth for list-derived line items. It does not mutate vendor carts by itself.

When a user asks what belongs on their regular grocery list, use `suggest-list-items` to identify repeated historical purchases, then ask before adding suggestions unless the user explicitly said to add them. If the user approves a suggestion, use `promote-history-item <list> <name>` to preserve the latest observed unit, vendor, and product ID when available.

## Vendor Guidance

For Blinkit:

```bash
npx webcmd blinkit search "<query>" --limit 12 -f json --site-session persistent --keep-tab true --window foreground
npx webcmd blinkit cart -f json --site-session persistent --keep-tab true --window foreground
npx webcmd blinkit add-to-cart <productId> --quantity <n> -f json --site-session persistent --keep-tab true --window foreground
npx webcmd blinkit checkout -f json --site-session persistent --keep-tab true --window foreground
```

For Zepto:

```bash
npx webcmd zepto search "<query>" --limit 12 -f json --site-session persistent --keep-tab true --window foreground
npx webcmd zepto product <product-url> -f json --site-session persistent --keep-tab true --window foreground
npx webcmd zepto cart -f json --site-session persistent --keep-tab true --window foreground
npx webcmd zepto add-to-cart <product-url> --quantity <n> -f json --site-session persistent --keep-tab true --window foreground
npx webcmd zepto location -f json --site-session persistent --keep-tab true --window foreground
```

Do not run two commands against the same vendor session in parallel when either command drives browser state or mutates a cart. Parallelize independent reads only when sessions cannot collide.

## Sharing And Installation

The shareable artifact is this skill folder plus its bundled scripts and references. User data, browser sessions, payment methods, addresses, and pantry history stay outside the skill.

When helping another user adopt it:

1. Copy or install the skill folder into their Codex skills directory.
2. Install/configure `webcmd` and vendor browser sessions on their machine.
3. Run `scripts/pantry_state.py init` with their chosen `PANTRY_HOME`.
4. Add their staples, vendors, budgets, and payment policy.
5. Validate with compare-only requests before live cart writes.

See `references/sharing.md` for the full onboarding and portability model.
