# Pantry Management Skill

Reusable pantry and grocery-ordering workflow for AI coding agents. The skill helps an agent compare live grocery vendors, prepare carts, review checkout totals, generate UPI QR codes safely, and maintain pantry preferences without storing private user data in the skill repository.

The current implementation is packaged as an Agent Skill-style folder and is intended to work with both Codex and Claude Code.

## What It Does

- Compares grocery items across live vendor adapters such as Blinkit and Zepto.
- Applies pantry preferences, recurring grocery lists, staple rules, rejected terms, budgets, and substitution policy.
- Inspects carts before mutation and verifies carts after mutation.
- Reviews visible checkout fees, including delivery, handling, small-cart, surge, tip, donation, discounts, and platform fees.
- Generates UPI QR codes only when policy allows it, then stops before payment authorization.
- Keeps each user's pantry state outside the skill folder in `PANTRY_HOME`.

## Safety Boundary

This skill may help an agent add items to a cart, open checkout, select UPI, and generate a QR code when the user's local policy permits it.

It must not:

- approve UPI payments
- enter UPI PINs, OTPs, CVVs, or banking credentials
- commit irreversible payment authorization
- store addresses, payment details, browser traces, screenshots, receipts, or order history in this repository

The user always performs the final payment approval in their own payment app.

## Repository Layout

```text
pantry-management/
  SKILL.md
  agents/
    openai.yaml
  references/
    pantry-policy.md
    sharing.md
  scripts/
    pantry_state.py
```

`pantry-management/` is the shareable skill package. User data is separate.

## User Data Model

By default, the helper stores user-owned pantry state in:

```text
${PANTRY_HOME:-~/.pantry}/
  config.json
  staples.json
  grocery_lists.json
  preferences.json
  history.sqlite
```

Use `PANTRY_HOME` to choose another location:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 path/to/pantry-management/scripts/pantry_state.py init
```

Do not commit `PANTRY_HOME`.

## Requirements

- Python 3.10 or newer.
- Node.js/npm for `npx`.
- `webcmd` vendor adapters available through `npx webcmd`.
- Logged-in vendor browser sessions on the user's own machine.
- A delivery location configured in each grocery vendor account.

Smoke-check vendor access:

```bash
npx webcmd blinkit cart -f json --site-session persistent --keep-tab true --window foreground
npx webcmd zepto cart -f json --site-session persistent --keep-tab true --window foreground
```

If a cart command fails because the user is not logged in or no location is configured, fix that in the vendor UI before trying live cart writes.

## Install For Codex

Codex can load local skills from repository and user skill folders. Current Codex documentation lists these local authoring/discovery locations:

- repo skill: `.agents/skills/<skill-name>/SKILL.md`
- user skill: `$HOME/.agents/skills/<skill-name>/SKILL.md`

Install as a user skill:

```bash
mkdir -p "$HOME/.agents/skills"
cp -R pantry-management "$HOME/.agents/skills/pantry-management"
```

Or install into a repository so a team can share it:

```bash
mkdir -p .agents/skills
cp -R pantry-management .agents/skills/pantry-management
```

Some Codex environments, including older/local setups, may also load skills from `~/.codex/skills`. If your Codex session already uses that directory, this compatibility install works too:

```bash
mkdir -p "$HOME/.codex/skills"
cp -R pantry-management "$HOME/.codex/skills/pantry-management"
```

Invoke explicitly in Codex:

```text
$pantry-management compare banana prices on Blinkit and Zepto
```

Or ask naturally:

```text
Order bananas and Pepsi Zero from Blinkit.
```

Codex may invoke the skill automatically when the request matches the skill description.

## Install For Claude Code

Claude Code skills are also directories containing `SKILL.md`. Install as a personal skill:

```bash
mkdir -p "$HOME/.claude/skills"
cp -R pantry-management "$HOME/.claude/skills/pantry-management"
```

Or install as a project skill committed to a repository:

```bash
mkdir -p .claude/skills
cp -R pantry-management .claude/skills/pantry-management
```

Invoke explicitly in Claude Code:

```text
/pantry-management compare banana prices on Blinkit and Zepto
```

Claude Code can also load skills automatically when relevant. If a top-level skills directory did not exist when Claude Code started, restart Claude Code so it can watch that directory.

## Initialize A User's Pantry

After installing the skill, initialize local state:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 "$HOME/.agents/skills/pantry-management/scripts/pantry_state.py" init
```

For Claude Code personal installs:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 "$HOME/.claude/skills/pantry-management/scripts/pantry_state.py" init
```

Add recurring grocery-list items:

```bash
python3 path/to/pantry-management/scripts/pantry_state.py upsert-list-item daily banana \
  --query banana \
  --quantity 1 \
  --unit "3 pcs" \
  --preferred-variant Banana \
  --reject-term chips \
  --reject-term raw \
  --reject-term candy

python3 path/to/pantry-management/scripts/pantry_state.py upsert-list-item weekly "Pepsi Zero" \
  --query "Pepsi Zero Sugar" \
  --quantity 1 \
  --unit "300 ml" \
  --preferred-vendor blinkit \
  --substitution-policy cheapest_equivalent
```

Inspect current state:

```bash
python3 path/to/pantry-management/scripts/pantry_state.py list-lists
python3 path/to/pantry-management/scripts/pantry_state.py show-list daily
python3 path/to/pantry-management/scripts/pantry_state.py show
```

## Migration From Legacy Codex State

If the user already has old single-file state at `~/.codex/pantry/state.json`, migrate it into `PANTRY_HOME`:

```bash
export PANTRY_HOME="$HOME/.pantry"
python3 path/to/pantry-management/scripts/pantry_state.py migrate-legacy \
  --legacy-path "$HOME/.codex/pantry/state.json"
```

The migration copies config, staples, preferences, and history. It does not delete the legacy file.

## Recommended First Test

Start with compare-only tasks. They should not mutate carts:

```text
Use $pantry-management to compare banana prices on Blinkit and Zepto.
```

For Claude Code:

```text
/pantry-management compare banana prices on Blinkit and Zepto
```

Then test a low-value live order only after:

- cart reads work
- vendor login sessions are valid
- delivery location is correct
- `PANTRY_HOME` is initialized
- payment policy is understood

## Common Workflows

Compare only:

```text
Compare avocados on Blinkit and Zepto. Do not edit carts.
```

Vendor-specific order:

```text
Order bananas from Blinkit only.
```

Substitution-aware order:

```text
Order Pepsi Zero 500 ml and bananas. Use the cheapest equivalent Pepsi Zero if 500 ml is unavailable.
```

Cart edit:

```text
Remove bananas from my Blinkit cart.
```

Preference update:

```text
Never buy banana chips when I ask for bananas.
```

Grocery list management:

```text
Add Nandini milk 500 ml to my daily grocery list.
Show my weekly grocery list.
Remove Pepsi Zero from my weekly list.
What should I add to my regular grocery list based on history?
Promote RiteBite Max Protein Ultimate to my weekly grocery list.
Restock my weekly groceries.
```

## State Helper Commands

```bash
python3 pantry-management/scripts/pantry_state.py paths
python3 pantry-management/scripts/pantry_state.py init
python3 pantry-management/scripts/pantry_state.py show
python3 pantry-management/scripts/pantry_state.py list-lists
python3 pantry-management/scripts/pantry_state.py show-list weekly
python3 pantry-management/scripts/pantry_state.py upsert-list-item weekly "Pepsi Zero" --query "Pepsi Zero Sugar" --quantity 1 --unit "300 ml"
python3 pantry-management/scripts/pantry_state.py remove-list-item weekly "Pepsi Zero"
python3 pantry-management/scripts/pantry_state.py restock-plan weekly
python3 pantry-management/scripts/pantry_state.py suggest-list-items --min-count 2
python3 pantry-management/scripts/pantry_state.py promote-history-item weekly "RiteBite Max Protein Ultimate"
python3 pantry-management/scripts/pantry_state.py upsert-staple banana --query banana
python3 pantry-management/scripts/pantry_state.py add-history --status price_compared --vendor compare --items '[]'
python3 pantry-management/scripts/pantry_state.py export-history --format json
python3 pantry-management/scripts/pantry_state.py export-history --format csv
python3 pantry-management/scripts/pantry_state.py migrate-legacy
```

## Validation

Create a local virtualenv and install PyYAML for the Codex skill validator:

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install PyYAML
```

Then run the validator if you have Codex's `skill-creator` utility installed. For example:

```bash
./.venv/bin/python "$HOME/.codex/skills/.system/skill-creator/scripts/quick_validate.py" pantry-management
```

Expected output:

```text
Skill is valid!
```

The state helper has no third-party runtime dependency.

## Privacy Checklist Before Publishing

Before pushing to GitHub, verify that the repository does not contain:

- `~/.pantry` or copied pantry state
- `~/.codex/pantry/state.json`
- `history.sqlite` with real orders
- browser traces or screenshots
- receipts or downloads
- addresses or payment details
- `.env` files

This repository's `.gitignore` excludes common local state, environment, and browser automation artifacts, but still inspect `git status` before committing.

## Notes For Future Packaging

The current repository is a standalone skill package. For broader distribution, a plugin is the next step:

- keep this skill as the workflow layer
- move live vendor actions into controlled tools or MCP servers where possible
- declare tool dependencies in `agents/openai.yaml`
- keep user pantry data in `PANTRY_HOME`

Direct skill folders are good for local authoring and repo-scoped workflows. Plugins are better when distributing an installable bundle with multiple skills, connectors, MCP configuration, or UI assets.
