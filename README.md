# Harbor & Finch Time and Billing

A small in-memory Python module for the fictional solo law firm. Standard
library only; all money uses `Decimal`.

```powershell
python main.py          # interactive terminal flow
python secondmain.py    # 13 self-checking scripted cases
python test_billing.py  # domain tests directly
python -m pytest -q     # full test suite
```

## Design

- `Role`, `MatterKind`, `InvoiceStatus`: small enums for valid domain states.
- `TimeEntry`: frozen record of worker, role, matter, date, minutes, and
  description. Entries are never edited; corrections replace them.
- `Matter`: hourly or flat fee, required name, positive flat fee when
  applicable, and per-role rate overrides.
- `Invoice`: one matter with one or more entries. A draft computes live totals;
  finalization stores a frozen `BilledLine` snapshot, number, date, and totals.
- `BilledLine`, `DiscardToken`, `DiscardPreview`: immutable value objects for
  snapshots and safe draft discard.
- `BillingRegistry`: owns entry claims, invoices, discard previews, and per-year
  invoice counters. This keeps cross-invoice rules in one place.
- `validators.py`, `cli.py`, `demo.py`: input validation, terminal flow, and the
  scripted demo stay outside the domain model.

Why split this way: each class has one responsibility, the registry owns the
cross-invoice invariants, frozen entries plus snapshots make finalized invoices
safe, and the CLI/demo remain separate from billing rules.

## Spec gaps and decisions

| Gap / contradiction | Decision |
|---|---|
| Time rounding | Round each entry up to 6-minute blocks: 1–6 minutes → 0.1 h, 7–12 → 0.2 h. Never aggregate minutes first. |
| Money rounding | Round each line to cents with `ROUND_HALF_UP`; subtotal = sum of rounded lines; discount = rounded subtotal × percentage; total = subtotal − discount. |
| Matter kind, fee, rates, name | Enum kind; flat-fee matters require a positive fee; hourly matters must not have one; every matter has a required trimmed name; overrides are positive, at most 2 decimal places, and apply only to their role. |
| Worker identity | No `Person` class; name and role live on the immutable `TimeEntry`. |
| Invoice numbering and dates | Number is assigned at finalization using the finalization year; counters are per year, 4+ digits, uncapped, and never reused. Store the finalization date; no due date. |
| Finalization | Require at least one entry; refuse billed entries and a second finalized non-voided flat-fee invoice; validate, then issue the number, claim entries, and freeze atomically. Failure changes nothing. |
| Multiple entries and claims | An invoice may contain one or more entries from one matter. Drafts claim each entry immediately; an entry can be on only one active invoice. Discard/void release claims. |
| Editing entries | Entries are immutable. Option 4 replaces a free or draft-used entry (with warning); option 7 edits a draft (discount, add/remove/replace entries) and saves a new draft. Billed entries stay locked until voided. |
| Discount | Optional 0–100, applied to the subtotal; also applies to flat fees. 100% gives a zero total. |
| Finalized immutability | Finalization snapshots line rates, amounts, totals, number, and date. Later rate changes cannot alter a finalized or voided invoice; a voided invoice keeps its record and cannot be re-finalized. |
| Python immutability limits | `object.__setattr__` can bypass private/frozen guards. The locks are conventions plus assertions, not a security boundary. |

## Next with more time

Everything is currently in memory. There is no database, file storage, graphical
UI, or web UI; numbers, claims, and previews reset when the process ends. With
more time I would add durable persistence (for example SQLite or Postgres) for
matters, entries, invoices, claims, and the per-year invoice counter, so billing
and numbering survive restarts.
