# Pantry Policy

## Storage Policy

Keep shareable skill code separate from user pantry data.

- `PANTRY_HOME` is the preferred root for user-owned pantry state.
- Default `PANTRY_HOME` is `~/.pantry`.
- `PANTRY_STATE_PATH` is legacy compatibility for a single JSON file, usually `~/.codex/pantry/state.json`.
- Never write user addresses, payment details, pantry history, or preferences into the skill folder.
- Use `scripts/pantry_state.py migrate-legacy` to move old Codex-local JSON state into `PANTRY_HOME`.

Recommended user state:

```text
PANTRY_HOME/
  config.json
  staples.json
  grocery_lists.json
  preferences.json
  history.sqlite
```

`config.json` contains policy: vendors, budgets, payment policy, fee thresholds, and address label only. `staples.json` contains legacy recurring items. `grocery_lists.json` contains first-class recurring grocery lists. `preferences.json` contains accepted/rejected substitutions and brand preferences. `history.sqlite` contains event history and price observations.

## Grocery List Rules

Treat `grocery_lists.json` as the primary model for recurring groceries. Keep `staples.json` for backward compatibility.

Default lists:

- `daily`: daily or near-daily groceries.
- `weekly`: recurring weekly groceries.
- `monthly`: monthly pantry, household, or personal-care items.
- `ad_hoc`: occasional items that are not recurring staples yet.
- `staples`: compatibility list mirrored from `staples.json`.

Each list item may contain:

```json
{
  "name": "Pepsi Zero",
  "canonical_query": "Pepsi Zero Sugar",
  "target_quantity": 1,
  "target_unit": "300 ml",
  "cadence": "weekly",
  "category": "drinks",
  "preferred_vendor": "blinkit",
  "preferred_variants": [],
  "reject_terms": [],
  "substitution_policy": "cheapest_equivalent",
  "vendor_product_ids": {"blinkit": "555222"},
  "active": true
}
```

Use deterministic list commands for state changes:

- `list-lists`: show available lists and counts.
- `show-list <list>`: show active list items.
- `upsert-list-item <list> <name>`: add or update a recurring item.
- `remove-list-item <list> <name>`: mark inactive by default.
- `restock-plan <list>`: convert active list items into line items for shopping.
- `suggest-list-items`: find repeated purchases in history that are not active list items.
- `promote-history-item <list> <name>`: add a history-backed item to a recurring list after user approval.

Do not mutate vendor carts for pure grocery-list management requests. For `restock <list>`, run `restock-plan` first, then follow vendor selection and cart rules for the generated line items.

Ask before adding history suggestions to a list unless the user explicitly asked to add or promote them. Prefer `promote-history-item` after approval so the latest observed unit, vendor, and product ID are preserved.

## Vendor Selection Rules

Resolve vendor intent before touching carts.

- If the user explicitly says `use Blinkit`, `from Blinkit`, `on Blinkit`, or equivalent, use only Blinkit.
- If the user explicitly says `use Zepto`, `from Zepto`, `on Zepto`, or equivalent, use only Zepto.
- If the user asks to compare and tell, report only. Do not add items, open checkout, generate QR codes, or alter carts.
- If the user asks to compare and order, compare configured vendors and buy from the cheapest valid vendor.
- If no vendor is specified, use `vendor_selection.default_mode`.

For comparisons, rank candidates by:

1. Exact grocery identity.
2. Requested unit, pack size, count, or variant.
3. Availability at the active delivery location.
4. Delivered total when available.
5. Earliest delivery as a tie-breaker.
6. Preferred vendor as the final tie-breaker.

For compare-only requests, avoid cart mutation. If delivered totals require cart mutation or checkout, compare item prices and state that fees are excluded.

## Matching Rules

Prefer exact grocery identity over search rank. A product is not a match just because the query string appears in its title.

For produce:

- Reject processed products unless requested: chips, snacks, candy, powder, puree, dried fruit.
- Reject raw/cooking variants unless requested.
- Treat regional/premium variants as substitutions, not exact matches, unless requested.
- Prefer requested pack size exactly.

For packaged goods:

- Match brand only when the user specified one or preferences require it.
- Match unit size before price when unit is explicit.
- Normalize units for comparison: ml, l, g, kg, pcs, pack count.
- Avoid bundled multi-packs unless requested or allowed by substitution policy.

## Substitution Policy

Represent each line item with a substitution policy:

- `strict`: exact identity and requested unit only; ask on mismatch.
- `nearest_size`: same identity, closest practical size.
- `same_brand`: same brand and identity, nearest size allowed.
- `cheapest_equivalent`: same identity, cheapest acceptable size/pack.
- `ask`: report candidates and wait.

Direct phrases can set policy:

- `exactly`, `only`, `no substitute` -> `strict`
- `nearest`, `closest size` -> `nearest_size`
- `cheapest one`, `cheapest equivalent` -> `cheapest_equivalent`

Store accepted substitutions in preferences when they are reusable. Example: `Pepsi Zero 500 ml` may accept `Pepsi Zero Sugar 300 ml` on Blinkit if the user confirms it.

## Cart Transaction Rules

Always inspect the existing cart before adding items.

Track each order as:

```json
{
  "observed_before": [],
  "planned_changes": [],
  "observed_after": [],
  "checkout_review": {},
  "payment_status": "not_started"
}
```

Stop and ask if:

- The cart contains unrelated items and the user did not approve mixing.
- Multiple cart lines could match a removal request.
- A cart mutation appears to affect the wrong item.
- The visible total crosses a hard limit.
- A new fee category appears and the fee policy requires confirmation.

For removals, prefer adapter remove/update commands. If unavailable, use visible cart controls and verify with the adapter after each edit.

## Checkout Rules

After adding items, report or record:

- Item names, variants, quantities, item total.
- Delivery, handling, small-cart, platform, surge, tip, donation, discounts, and other fees.
- Grand total.
- Unavailable items and substitutions.

Use visible checkout/cart totals as source of truth when an adapter returns incomplete totals. If adapter and visible totals disagree, record both and proceed from the visible total.

Suggested fee safeguards:

- Ask if optional tip or donation is selected.
- Ask if required fees exceed item subtotal and no prior rule allows it.
- Ask if surge or rain fee appears above `fee_policy.surge_confirmation_threshold`.

## Payment Safety

Allowed after explicit user approval, or without a second prompt for direct order requests when `payment_policy.auto_generate_upi_qr_for_direct_orders` is true and checkout rules are satisfied:

- Click `Proceed To Pay`.
- Select a payment method.
- Generate a UPI QR.

Never do these for the user:

- Approve UPI payment.
- Enter OTP/PIN.
- Submit card CVV or banking credentials.
- Confirm irreversible payment authorization.

After generating a UPI QR, make the QR fully visible. For cross-origin payment widgets, verify both the top-level iframe visibility and the frame-scoped QR image/canvas visibility.

## Webcmd Adapter Guidance

Do not drive the same vendor browser session with parallel mutating commands. Session lock failures should be retried sequentially.

Prefer future adapter capabilities when available:

- `remove-from-cart`
- `set-quantity`
- `checkout-visible`
- `payment-methods`
- `generate-upi-qr`
- `qr-status`
- `cart-diff`
- `location` for every vendor

Until these exist, use browser controls for missing behavior and verify the final state with adapters or frame-scoped inspection.
