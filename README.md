# ChatDaftar — WhatsApp Chat to Order Book (Offline, Free)

**Turn an exported WhatsApp chat into a clean order book — orders.csv +
orders.xlsx — on your own computer. No account, no server, no upload.**

WhatsApp Business took away its built-in Orders tab (removal began
15 November 2026; access for open orders ended 28 December 2026). The
catalog and carts stay, but the order list is now the shopkeeper's
problem. ChatDaftar — *daftar* is the register book every Pakistani
shop already knows — rebuilds that order list from the chat export you
can already download.

## The problem

Small shops take orders in WhatsApp chats. The quantity is in one
message, the address in another, "bhej diya" arrives two hours later,
and someone copies it all by hand into a notebook or spreadsheet.
Orders get lost, statuses get forgotten, and profit tracking is guesswork.

Existing fixes ask you to leave WhatsApp, pay for a platform, or hand
your customer list to a server. ChatDaftar does none of that.

## What it does

- Reads an exported WhatsApp chat `.txt` — **Android and iOS formats**,
  multi-line messages, media placeholders skipped but counted.
- Detects order-like messages with **transparent rules** (no AI, no
  black box): quantities (`2x`, `x2`, `3 pieces`), money (`Rs 4,500`,
  `PKR 1200`, `4500/-`), Pakistani mobiles (`0300-1234567`,
  `+92 321 9876543`), address cues, and status words in **English, Roman
  Urdu and Urdu script** (چاہیے، بھیج دیا، مل گیا) — `confirm kar diya`, `bhej diya`, `mil gaya`, `COD`,
  `Easypaisa`, `JazzCash`.
- Groups each order's scattered messages into one row: customer, item
  text, quantity, amount, phone, address hint, status
  (Pending → Confirmed → Dispatched → Delivered), payment.
- Writes **orders.csv** and **orders.xlsx** — phone numbers stored as
  text, so Excel cannot eat the leading zero.
- Flags every uncertain row **"Needs review"** with the reason
  (no phone / amount / quantity / address in chat).
- **USD amounts** (`$25.50`, `USD 40`) get their own column and total —
  never converted to PKR at a guessed rate.
- Filter a daily book with `--since YYYY-MM-DD`, `--until YYYY-MM-DD`
  and `--status Delivered` (or `Cancelled`).
- **Cancelled orders** (`cancel kar diya`, `order cancel`, منسوخ) are
  terminal: listed in the book, never counted in the priced total, and
  a fresh order after a cancellation starts a new row.
- **Possible-duplicate warning:** the same customer sending the same
  basket/phone again within 24 hours is flagged "possible duplicate —
  check before dispatch" (flagged only, never merged or deleted).
- Quantities written as words count too — `do pieces`, `teen packets`,
  تین پیکٹ — in English, Roman Urdu and Urdu script.
- `--html` also writes a **printable orders.html** book for the counter,
  with review rows highlighted and cancelled rows struck through.
- Prints a summary: orders found, status counts, priced totals in PKR
  and USD, kept separate.

## The trust rule

**The tool drafts, the shopkeeper decides.** ChatDaftar never invents an
item, price, phone or address that is not in the chat. If it is not
there, the cell stays empty and the row is flagged. The original export
is never modified, and `--dry-run` previews everything before writing.

## Quick start

Requires Python 3.10+. Zero dependencies — nothing to install.

```bash
# 1. In WhatsApp: open the chat > ⋮ > More > Export chat (without media)
# 2. Preview the drafted order book:
python chatdaftar.py orders chat.txt --dry-run

# 3. Write orders.csv + orders.xlsx beside the chat file:
python chatdaftar.py orders chat.txt

# Or choose where the book goes:
python chatdaftar.py orders chat.txt --out-dir ./books
```

Try it on the included sample (fictional shop, fictional customers):

```bash
python chatdaftar.py orders examples/sample-chat.txt --dry-run
```

```
ChatDaftar 1.2.0 — sample-chat.txt
  Messages read:   10  (media skipped: 1)
  Orders drafted:  2
    Pending      1
    Delivered    1
  Needs review:    1
  Priced total:    PKR 4,500  across 1 priced order(s)
```

## How detection works (honest limits)

- Rule-based extraction **will miss** very informal orders ("wo wala
  bhej do" with no quantity, price or order word). The review flag and
  the dry-run preview exist for exactly this.
- It reads **one exported chat at a time** and groups by conversation
  flow. A busy group chat with many simultaneous customers needs the
  review pass most.
- Amounts are taken as stated in the chat (latest stated amount wins,
  so a corrected total replaces the first quote). ChatDaftar does not
  calculate prices.
- It does **not** connect to WhatsApp, the WhatsApp API, or any server.
  It reads the export file on your disk, offline.

## FAQ

**Is my customer data uploaded anywhere?**
No. ChatDaftar is a single Python file with no network code. Your chat
export never leaves your computer.

**Does it work with WhatsApp Business chats?**
Yes — Business chats export the same way (Export chat), and the same
formats are parsed. Your catalog and carts are untouched; this only
rebuilds the order list.

**What if an order has no price in the chat?**
The amount cell stays empty, the row is flagged "Needs review", and it
is excluded from the priced total. Nothing is guessed.

**Can I edit the rules?**
Yes — quantities, money, phone, address, status and payment rules are
plain lists at the top of `chatdaftar.py`. Add your shop's words.

## Tests

```bash
python -m unittest discover -s tests -v
```

22 tests: Android + iOS parsing, multi-line messages, Roman Urdu and
Urdu-script status words, number-word quantities, cancelled and
possible-duplicate orders, USD separation, filters, review flagging,
CSV/XLSX/HTML output with leading-zero-safe phone numbers.

## License

MIT — free for personal and commercial use. See [LICENSE](LICENSE).

---

Keywords: whatsapp orders to excel, whatsapp chat to excel, order book
pakistan, whatsapp business orders tab removed, small shop order
management, offline order tracker, roman urdu, daftar, khata,
printable order book, cancelled order tracker, duplicate order check.
