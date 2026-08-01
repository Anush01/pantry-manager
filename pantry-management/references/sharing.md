# Sharing Pantry Management

## Portability Model

Share the skill folder, not the user's pantry data.

Portable:

- `SKILL.md`
- `scripts/`
- `references/`
- `agents/openai.yaml`

User-local:

- `PANTRY_HOME`
- Vendor login sessions
- Delivery addresses
- Payment instruments
- Order history
- Price observations
- Personal preferences

This lets the skill be published in a repo, copied into another Codex installation, or bundled in a plugin without leaking personal data.

## Install For Another User

1. Copy `pantry-management/` into their agent's skills directory.
   - Codex repo skill: `.agents/skills/pantry-management/`
   - Codex user skill: `~/.agents/skills/pantry-management/`
   - Claude Code project skill: `.claude/skills/pantry-management/`
   - Claude Code personal skill: `~/.claude/skills/pantry-management/`
   - Older/local Codex compatibility path: `~/.codex/skills/pantry-management/`
2. Ensure `npx webcmd` works on their machine.
3. Have them log in to each grocery vendor in the persistent webcmd browser session.
4. Choose a pantry data directory:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 path/to/pantry-management/scripts/pantry_state.py init
```

5. Configure recurring grocery lists and policy:

```bash
python3 path/to/pantry-management/scripts/pantry_state.py upsert-list-item daily banana --query banana --quantity 1 --unit "3 pcs" --preferred-variant Banana --reject-term chips --reject-term raw
python3 path/to/pantry-management/scripts/pantry_state.py upsert-list-item weekly "Pepsi Zero" --query "Pepsi Zero Sugar" --quantity 1 --unit "300 ml" --substitution-policy cheapest_equivalent
python3 path/to/pantry-management/scripts/pantry_state.py list-lists
python3 path/to/pantry-management/scripts/pantry_state.py show
```

6. Test with compare-only requests before live orders:

```text
Use $pantry-management to compare banana prices on Blinkit and Zepto.
```

For Claude Code, invoke the same skill as:

```text
/pantry-management compare banana prices on Blinkit and Zepto.
```

7. Test a low-value live order only after cart inspection and payment policy are clear.

## Migration From Codex-Local State

For users who already have `~/.codex/pantry/state.json`:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 path/to/pantry-management/scripts/pantry_state.py migrate-legacy
python3 path/to/pantry-management/scripts/pantry_state.py show
```

The migration copies config, staples, preferences, and history into the new user-owned layout. It does not delete the legacy file.

## Recommended Repository Layout

For a shareable repo:

```text
pantry-management/
  SKILL.md
  agents/openai.yaml
  references/
    pantry-policy.md
    sharing.md
  scripts/
    pantry_state.py
```

Do not commit `PANTRY_HOME`, browser traces, screenshots with addresses, order receipts, or exported history unless the user explicitly wants a private backup repo.

## Multi-User Defaults

New installs should be conservative:

- Empty staples by default.
- Compare-only is safe without cart mutation.
- No hard-coded addresses.
- No hard-coded payment policy overrides.
- QR generation allowed only according to each user's explicit config.
- Vendor list can include Blinkit and Zepto, but availability depends on the user's location.

## Privacy Modes

When exporting or sharing history, offer:

- `full`: exact items, totals, fees, vendors, notes.
- `redacted`: no address, no payment-frame details, no account identifiers.
- `price-only`: product, unit, vendor, price, timestamp.

Use `scripts/pantry_state.py export-history` for machine-readable history. Redaction should be preferred for support/debugging.

## Webcmd Distribution Notes

The skill assumes `webcmd` vendor adapters exist on the user's machine. If an adapter is missing or stale:

- Use compare-only flows first.
- Avoid checkout automation until cart read/add/remove and visible checkout review are verified.
- Add vendor-specific quirks to `references/pantry-policy.md` only after repeated failures.
- Keep webcmd adapter improvements separate from personal pantry preferences.
