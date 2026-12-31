# Changelog

## 1.2.0 — 2026-12-31

- Cancelled orders (`cancel kar diya`, `order cancel`, منسوخ) are
  terminal, excluded from priced totals, and `--status Cancelled`
  filters them; a new order after a cancellation starts a fresh row.
- Possible-duplicate flag: same customer, same phone or same
  quantity+amount within 24 hours is flagged for a human check before
  dispatch (never merged or deleted).
- Number-word quantities in English, Roman Urdu and Urdu script
  (`do pieces`, `teen packets`, تین پیکٹ); "bhej do" is not a quantity.
- `--html` writes a printable, standalone orders.html order book with
  review rows highlighted and cancelled rows struck through.
- Tests: 22/22.

## 1.1.0 — 2026-12-31

- Urdu-script order/status/address words (چاہیے، آرڈر، بھیج دیا، مل گیا،
  تصدیق، گھر/گلی/محلہ) alongside English and Roman Urdu; روپے amounts.
- USD amounts in their own column/total, never converted to PKR.
- `--since` / `--until` / `--status` filters for daily order books.
- Tests: 17/17.

## 1.0.0 — 2026-12-31

First release.

- Parse exported WhatsApp chats in Android and iOS formats, including
  multi-line messages; media placeholders skipped but counted.
- Draft orders with transparent rules: quantities, Rs/PKR amounts,
  Pakistani mobile numbers (03… and +92…), address cues, and status /
  payment words in English and Roman Urdu (confirm kar diya, bhej diya,
  mil gaya, COD, Easypaisa, JazzCash).
- Group an order's scattered messages into one row across a shop day;
  status only moves forward (Pending → Confirmed → Dispatched →
  Delivered).
- Write orders.csv and orders.xlsx (phone numbers as text, leading zero
  safe), flag uncertain rows "Needs review" with reasons, never invent
  data that is not in the chat.
- `--dry-run` preview, `--out-dir`, `--json` summary. Original export
  untouched. Zero dependencies, fully offline.
