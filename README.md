# Harbor & Finch Time and Billing

A small, in-memory time-and-billing module for the fictional solo law firm. It
uses only the Python standard library, stores all money as `decimal.Decimal`,
and has no database and no graphical or web UI. You can drive it from the
terminal with `main.py` or run a deterministic scripted scenario with
`secondmain.py`.

## Running

```powershell
python main.py        # interactive terminal flow
python secondmain.py  # 13 self-checking scripted cases
python -m pytest -q   # run the test suite
```

`main.py` is a menu-driven terminal program. It prompts for matters, time
entries, free-entry corrections, draft invoices, discounts, replacements,
finalization, voiding, and discarding. Invalid input prints a clear error and
re-prompts the same field. A draft with entries is only discarded after the
preview is shown and the user answers `y` at the terminal. `Ctrl+C` or EOF exits
cleanly. `secondmain.py` needs no input; it runs 13 scripted cases with PASS/FAIL
checks, prints a summary, and exits with an error if any case fails.

## Terminal menu

```text
1) Create hourly matter
2) Create flat-fee matter
3) Record time entry
4) Modify time entry          # free or draft-used entries
5) Create invoice             # choose a draft and finalize it
6) Create draft invoice       # one or more same-matter entries; optional 0-100 discount
7) Modify draft invoice       # discount, add/remove entries, replace an entry
8) Void invoice
9) Discard draft
10) Show status
0) Exit
```

A draft claims each of its entries immediately. An invoice may contain one or
more entries from the same matter, but each entry can be on only one active
invoice. Discarding a draft or voiding a finalized invoice releases all of its
entries. Billed entries, meaning entries on a finalized non-voided invoice, are
visible but locked until the invoice is voided.

## Project layout

```text
billing/
  __init__.py          # public API re-exports
  constants.py         # CENT, HUNDRED, TEN, D0
  rates.py             # DEFAULT_RATES
  role.py              # Role enum
  matter_kind.py       # MatterKind enum
  invoice_status.py    # InvoiceStatus enum
  errors.py            # all exception classes
  validators.py        # shared input validation helpers
  matter.py            # Matter
  time_entry.py        # TimeEntry
  billed_line.py       # BilledLine
  discard_token.py     # DiscardToken
  discard_preview.py   # DiscardPreview
  invoice.py           # Invoice
  registry.py          # BillingRegistry
  cli.py               # interactive terminal flow and parsers
  demo.py              # 13 self-checking scripted cases
main.py                # interactive entry point
secondmain.py          # scripted-demo entry point
test_billing.py        # domain tests
test_cli.py            # parser and interactive-flow tests
test_demo.py           # demo smoke test
```

`from billing import ...` continues to work because `billing/__init__.py`
re-exports the public classes, enums, constants, and exceptions.

## Quick example

```python
from datetime import date
from decimal import Decimal

from billing import BillingRegistry, Matter, MatterKind, Role, TimeEntry

registry = BillingRegistry()
matter = Matter(MatterKind.HOURLY, "Smith v. Jones")
work = TimeEntry("Dana", Role.PARTNER, matter, date(2026, 6, 1), 7, "Draft motion")

invoice = registry.create_invoice(matter)
invoice.add_entry(work)
invoice.set_discount(Decimal("10"))
invoice.finalize(on=date(2026, 6, 2))

print(invoice.number)           # INV-2026-0001
print(invoice.subtotal)         # 80.00
print(invoice.discount_amount)  # 8.00
print(invoice.total)            # 72.00
```

## Design

- `Role`, `MatterKind`, `InvoiceStatus` are enums.
- `TimeEntry` is a frozen, identity-based record. It cannot be edited after
  creation. Its billable time is stored as whole 6-minute blocks.
- `Matter` is either hourly or flat fee, with optional per-role rate overrides.
- `Invoice` covers exactly one matter. It is a draft until finalized, then
  immutable except for voiding. Finalization stores a frozen snapshot of every
  billed line and the invoice totals.
- `BillingRegistry` owns active-entry claims, invoices, discard previews, and
  per-year invoice counters. A draft claims each of its entries immediately.
- `BilledLine`, `DiscardToken`, and `DiscardPreview` are small immutable value
  objects.

Statuses are `DRAFT`, `FINALIZED`, `VOIDED`, and `DISCARDED`. A discarded draft
is removed from active tracking and never got an invoice number.

## Key decisions

### Rounding time

The spec says time is billed in tenths of an hour and rounded up. **Decision:
round each entry independently**, using `blocks = (minutes + 5) // 6`. So
1 and 6 minutes are 0.1 h, 7 and 10 minutes are 0.2 h. Two 1-minute entries bill
0.2 h, not 0.1 h. Rounding aggregated minutes instead would underbill and would
contradict "any entry longer than 0 minutes bills at least 0.1 hour."

### Rounding money

The spec says amounts are in dollars, rounded to the nearest cent with halves
rounded up, but does not say where rounding happens. **Decision: round each line
amount to cents with `ROUND_HALF_UP`, then sum the rounded lines to get the
subtotal.** The discount is computed from the rounded subtotal and rounded to
cents, and `total = subtotal - discount_amount`. This keeps every displayed
amount in cents and makes the breakdown reconcile exactly. Rounding only the
final total would leave sub-cent line amounts and could make
`subtotal - discount != total` after rounding. For example, a $0.01 subtotal at
50% discount gives a $0.01 discount and a $0.00 total.

### Hourly versus flat fee

**Decision: an enum on the matter.** A flat-fee matter must carry a positive
flat fee; an hourly matter must not carry one. A flat-fee invoice records time
entries but bills the flat fee as its subtotal. Flat-fee lines show hours only,
with no notional dollar rate or amount, because the hours are not what is billed.

### Worker identity

The spec gives the worker only a name and role. **Decision: no `Person` class.**
Name and role live on the immutable `TimeEntry`. A `Person` class is the natural
next step only if work needs to be looked up or grouped by person.

### Matter names

**Decision: every matter must have a non-empty name.** The name is trimmed and
stored; blank or whitespace-only names are rejected in both the domain and the
terminal flow. This makes drafts and status output unambiguous.

### Roles and rates

Defaults are Partner $400, Associate $250, and Paralegal $120. A matter override
beats the default for that role only. **Decision: overrides, fees, and rates must
be finite, positive `Decimal`s with at most two decimal places.** Zero, negative,
`NaN`, `Infinity`, and sub-cent rates are rejected.

### Invoice number year

The spec does not say which date supplies the year. **Decision: the invoice
number is assigned at finalization and uses the finalization date's year.** An
invoice prepared on December 31, 2026 and finalized on January 2, 2027 becomes
`INV-2027-0001`.

### Invoice counter

**Decision: each year has its own counter, padded to at least four digits and
not capped.** After `INV-2026-9999` comes `INV-2026-10000`. Numbers are never
reused. Voiding consumes the number; drafts and discarded drafts do not.

### Invoice dates

The spec gives the invoice no date field. **Decision: store the finalization
date.** No due date is added because the spec does not ask for one.

### Failed finalization

**Decision: validate everything first, then issue the number, then claim and
freeze the invoice.** Finalization is refused when:

- the invoice has no entries (hourly and flat-fee alike),
- one of its entries is already billed on a finalized non-voided invoice, or
- a flat-fee matter already has a finalized non-voided invoice.

A refused finalization changes nothing, claims nothing, and consumes no number;
the draft stays in the draft list. In-memory number issuance cannot fail, so the
number is effectively the commit point.

### Flat-fee uniqueness

The spec says a flat-fee matter bills the flat fee but does not say how many
times. **Decision: at most one finalized flat-fee invoice per matter identity,
checked at finalization.** Multiple flat-fee drafts may exist; only the first to
finalize succeeds, and the others are refused without being modified. The check
is per matter, so two different matters with the same fee do not block each
other. Voiding the finalized invoice releases the matter for a new invoice.

### Empty invoices

**Decision: every invoice needs at least one entry to finalize, hourly and
flat-fee alike.** Zero-entry flat-fee invoicing is not allowed. The terminal flow
creates drafts from one or more entries, so empty drafts cannot be created
through the UI; the domain also refuses to finalize one.

### Flat-fee discounts

**Decision: the discount applies to the flat fee**, since the fee is that
invoice's subtotal. A 100% discount is valid and produces a zero total.

### One active invoice per entry

**Decision: a draft claims each of its entries immediately.** An entry that is
already on a draft or a finalized invoice cannot be added to another draft. The
registry keeps an `entry_id -> active invoice` claim map covering both drafts and
finalized invoices. Discarding a draft or voiding a finalized invoice releases
all of its claims. This enforces “one active invoice per entry,” while allowing
an invoice to hold multiple entries from one matter.

### Editing entries

**Decision: time entries are immutable; corrections create a new entry.**

- **Option 4 — modify time entry:** can edit a free entry or an entry currently
  on a draft. Draft-used entries are marked, and the user must confirm because
  the draft will be updated in place. Worker, role, minutes, date, and
  description may change; the matter stays fixed. The old entry is removed
  everywhere and replaced by the new entry; the draft keeps its matter and
  discount and claims the new entry.
- **Option 7 — modify draft invoice:** shows every entry and allows changing the
  discount, adding free same-matter entries, removing entries, and replacing a
  selected entry. A replacement may change worker, role, minutes, date, and
  description; matter stays fixed. Saving creates a new draft object, removes
  the old draft, transfers claims for kept entries, frees removed entries, and
  claims new entries.

Billed entries cannot be modified or replaced. Voiding the finalized invoice
frees its entries for modification, replacement, and re-billing.

### Displaying an invoice

Drafts, finalized invoices, and voided invoices show the matter name, every entry
with worker, role, work date, minutes, and description, plus the subtotal, the
discount amount if any, and the final total.

### Finalized immutability and rate changes

**Decision: finalization snapshots the line rates, amounts, subtotal, discount,
total, number, and date.** Later matter rate changes cannot alter a finalized or
voided invoice. Draft invoices compute from current matter rates, so a rate
change does affect an unfinalized draft. A voided invoice keeps its number and
snapshot for the record, and cannot be finalized again.

### Discarding drafts

Voiding a draft is deliberately rejected. **Decision: an empty draft can be
discarded directly; a draft with entries cannot.** Discarding a non-empty draft
requires `preview_discard()` followed by `commit_discard(token)`. The preview is
non-mutating and shows the entries that would be removed from the draft. If the
draft changes between preview and commit, the commit raises
`StaleDiscardPreview` and the token is consumed, so the user must preview again.
Tokens are single-use. No operation auto-discards a draft. Discarding releases
the draft’s claims on its entries; the `TimeEntry` objects themselves are not
deleted and can be used in a new draft or modified through option 4.

### No database, no graphical UI

**Decision: everything is in memory.** There is no persistence layer, database,
file storage, graphical UI, or web UI. `main.py` is a plain terminal program;
`secondmain.py` is a non-interactive scripted demo. The registry is a plain
object. Invoice numbers, claims, and previews reset when the process ends. A
production system would need durable storage and a durable number sequence.

### Python cannot guarantee immutability

Private attributes, frozen dataclasses, read-only properties, and centralized
guard methods make accidental changes hard, but Python cannot stop determined
code from writing `object.__setattr__(...)` or poking at name-mangled fields.
The README is explicit that these are conventions plus assertions, not a
security boundary. Concurrency/thread safety is also out of scope.
