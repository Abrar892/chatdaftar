#!/usr/bin/env python3
"""ChatDaftar — turn a WhatsApp chat export into a clean order book.

Small shops take orders in WhatsApp chats: a quantity here, an address
there, a "bhej diya" two hours later. ChatDaftar reads the chat export
(.txt) you can already download from WhatsApp and drafts an order book
(orders.csv + orders.xlsx) using transparent rules — quantities, money,
Pakistani mobile numbers, address cues, and status words in English and
Roman Urdu.

The tool drafts, the shopkeeper decides: every uncertain row is flagged
"Needs review", and nothing is invented that is not in the chat. It runs
fully offline, has zero dependencies, and never modifies the export.

Usage:
    python chatdaftar.py orders chat.txt
    python chatdaftar.py orders chat.txt --dry-run
    python chatdaftar.py orders chat.txt --out-dir ./books
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

__version__ = "1.2.0"

# --------------------------------------------------------------------------
# Chat export parsing (Android + iOS formats)
# --------------------------------------------------------------------------

# Android: 31/12/2026, 9:41 am - Sender: message
#          12/31/26, 9:41 AM - Sender: message
#          31/12/2026, 21:41 - Sender: message
ANDROID_RE = re.compile(
    r"^(\d{1,2})/(\d{1,2})/(\d{2,4}),\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*"
    r"([AaPp][Mm])?\s*-\s*(.*)$"
)
# iOS: [31/12/2026, 9:41:22 am] Sender: message
IOS_RE = re.compile(
    r"^\[(\d{1,2})/(\d{1,2})/(\d{2,4}),\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*"
    r"([AaPp][Mm])?\]\s*(.*)$"
)

MEDIA_MARKERS = (
    "<media omitted>",
    "image omitted",
    "video omitted",
    "audio omitted",
    "sticker omitted",
    "gif omitted",
    "document omitted",
    "contact card omitted",
)

SYSTEM_HINTS = (
    "messages and calls are end-to-end encrypted",
    "created group",
    "added you",
    "changed the subject",
    "changed this group's icon",
    "security code changed",
    "you're now an admin",
    "left",
    "joined using this group's invite link",
)


@dataclass
class Message:
    when: datetime
    sender: str | None  # None for system lines
    text: str
    is_media: bool = False


def _to_datetime(d1: int, d2: int, year: int, hour: int, minute: int,
                 second: int, ampm: str | None) -> datetime:
    if year < 100:
        year += 2000
    # Exports are day-first in Pakistan (31/12/2026) but month-first in
    # some locales (12/31/26). If the first number cannot be a month,
    # it is the day; if the second cannot be a month, swap.
    if d1 > 12:
        day, month = d1, d2
    elif d2 > 12:
        day, month = d2, d1
    else:
        day, month = d1, d2  # day-first default (Pakistan)
    if ampm:
        ampm = ampm.lower()
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    return datetime(year, month, day, hour, minute, second)


def parse_chat(text: str) -> list[Message]:
    """Parse a WhatsApp .txt export into messages (multi-line aware)."""
    messages: list[Message] = []
    for raw in text.splitlines():
        line = raw.replace("\u200e", "").replace("\u202f", " ").rstrip()
        match = ANDROID_RE.match(line) or IOS_RE.match(line)
        if match:
            d1, d2, year, hour, minute, second, ampm, rest = match.groups()
            when = _to_datetime(
                int(d1), int(d2), int(year), int(hour), int(minute),
                int(second or 0), ampm,
            )
            sender, sep, body = rest.partition(": ")
            if not sep or len(sender) > 60:
                messages.append(Message(when, None, rest))
                continue
            body = body.strip()
            is_media = body.lower() in MEDIA_MARKERS
            messages.append(Message(when, sender.strip(), body, is_media))
        elif messages and line.strip():
            # Continuation of the previous multi-line message.
            messages[-1].text += "\n" + line.strip()
    return messages


# --------------------------------------------------------------------------
# Order detection — transparent rules, English + Roman Urdu
# --------------------------------------------------------------------------

QTY_PATTERNS = (
    re.compile(r"\b(\d{1,3})\s*x\b", re.I),                 # 2x
    re.compile(r"\bx\s*(\d{1,3})\b", re.I),                 # x2
    re.compile(r"\b(\d{1,3})\s*(?:pieces?|pcs|packets?|packs?|"
               r"dozen|pairs?|bottles?|boxes|kg)\b", re.I),
    re.compile(r"\b(?:quantity|qty)\s*[:=]?\s*(\d{1,3})\b", re.I),
)

# Shops write quantities as words as often as digits: "do pieces",
# "teen packets", "تین پیکٹ". A number word only counts when a unit
# noun follows it, so "bhej do" (send it) is never read as quantity 2.
NUMBER_WORDS = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "chhay": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ایک": 1, "دو": 2, "تین": 3, "چار": 4, "پانچ": 5, "چھ": 6,
    "سات": 7, "آٹھ": 8, "نو": 9, "دس": 10,
}
QTY_WORD_RE = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in NUMBER_WORDS) + r")\s+"
    r"(?:pieces?|pcs|packets?|packs?|pairs?|bottles?|boxes|kg|dozen|"
    r"پیس|پیکٹ|جوڑے)\b", re.I)


def _quantity(text: str) -> int | None:
    qty = _first_int(QTY_PATTERNS, text)
    if qty is not None:
        return qty
    match = QTY_WORD_RE.search(text)
    if match:
        return NUMBER_WORDS[match.group(1).lower()]
    return None


MONEY_PATTERNS = (
    re.compile(r"\b(?:rs\.?|pkr)\s*([\d][\d,]*)\b", re.I),
    re.compile(r"\b([\d][\d,]*)\s*/-", re.I),
    re.compile(r"\b([\d][\d,]*)\s*(?:rupees|rupay|rupaye)\b", re.I),
    re.compile(r"([\d][\d,]*)\s*(?:روپے|روپیہ)"),
    re.compile(r"\btotal\s*[:=]?\s*(?:rs\.?|pkr)?\s*([\d][\d,]*)\b", re.I),
)

# USD is kept in its own column and never converted to PKR: a guessed
# exchange rate would invent money the chat never stated.
USD_PATTERNS = (
    re.compile(r"\$\s*([\d][\d,]*(?:\.\d{1,2})?)\b"),
    re.compile(r"\b(?:usd|dollars?)\s*([\d][\d,]*(?:\.\d{1,2})?)\b", re.I),
    re.compile(r"\b([\d][\d,]*(?:\.\d{1,2})?)\s*(?:usd|dollars?)\b", re.I),
)

PHONE_RE = re.compile(r"(?:\+92|0092|0)[- ]?(3\d{2})[- ]?(\d{7})\b")

ADDRESS_CUES = (
    "house", "street", "block", "phase", "town", "road", "mohalla",
    "gali", "flat", "address", "near", "sector", "colony", "chowk",
    "bazaar", "market", "ghar no", "makaan", "گھر", "گلی", "محلہ", "پتہ",
)

INTENT_WORDS = (
    "order", "chahiye", "chaiye", "mangwa", "book kar", "booking",
    "deliver kar", "bhej do", "bhej dein", "send kar", "lena hai",
    "le loon", "buy", "purchase", "چاہیے", "آرڈر", "بھیج دیں", "منگوا",
)

STATUS_RULES = (
    # Cancelled is checked first and is terminal: a cancelled order must
    # never be dispatched or counted in the priced total, even if the
    # chat earlier said "bhej diya".
    ("Cancelled", ("cancelled", "canceled", "cancel kar diya",
                   "cancel ho gaya", "cancel kar do", "order cancel",
                   "منسوخ", "کینسل")),
    ("Delivered", ("delivered", "mil gaya", "mil gya", "receive ho gaya",
                   "received", "pohanch gaya", "ponch gaya", "مل گیا",
                   "پہنچ گیا")),
    ("Dispatched", ("dispatched", "dispatch", "bhej diya", "bhej dia",
                    "bhej di", "sent", "rider nikal", "on the way",
                    "rawana", "بھیج دیا", "روانہ")),
    ("Confirmed", ("confirmed", "confirm kar", "confirm ho", "order done",
                   "book ho gaya", "pakka", "تصدیق", "پکا")),
)

PAYMENT_RULES = (
    ("COD", ("cod", "cash on delivery")),
    ("Paid", ("paid", "payment kar di", "payment ho gayi", "easypaisa", "ادائیگی",
              "jazzcash", "bank transfer", "advance bhej")),
)


@dataclass
class Order:
    when: datetime
    customer: str
    texts: list[str] = field(default_factory=list)
    quantity: int | None = None
    amount_pkr: int | None = None
    amount_usd: float | None = None
    phone: str = ""
    address_hint: str = ""
    status: str = "Pending"
    payment: str = ""
    last_when: datetime | None = None
    possible_duplicate_of: int | None = None  # 1-based order number

    @property
    def item_text(self) -> str:
        joined = " | ".join(t.replace("\n", " ") for t in self.texts)
        return joined[:300]

    def review_reasons(self) -> list[str]:
        reasons = []
        if not self.phone:
            reasons.append("no phone in chat")
        if self.amount_pkr is None and self.amount_usd is None:
            reasons.append("no amount in chat")
        if self.quantity is None:
            reasons.append("no quantity in chat")
        if not self.address_hint:
            reasons.append("no address cue in chat")
        if self.possible_duplicate_of is not None:
            reasons.append(
                f"possible duplicate of order "
                f"#{self.possible_duplicate_of} - check before dispatch")
        return reasons

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons())


def _first_int(patterns, text: str) -> int | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return int(match.group(1).replace(",", ""))
    return None


def _first_float(patterns, text: str) -> float | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return float(match.group(1).replace(",", ""))
    return None


def _phone(text: str) -> str:
    match = PHONE_RE.search(text.replace(" ", " ").replace("-", "-"))
    if not match:
        compact = re.sub(r"[\s-]", "", text)
        match = PHONE_RE.search(compact)
    if not match:
        return ""
    return "0" + match.group(1) + match.group(2)


def _address_hint(text: str) -> str:
    low = text.lower()
    if any(cue in low for cue in ADDRESS_CUES):
        for line in text.splitlines():
            if any(cue in line.lower() for cue in ADDRESS_CUES):
                return line.strip()[:160]
        return text.strip()[:160]
    return ""


def _status(text: str) -> str | None:
    low = text.lower()
    for status, words in STATUS_RULES:
        if any(w in low for w in words):
            return status
    return None


def _payment(text: str) -> str:
    low = text.lower()
    for payment, words in PAYMENT_RULES:
        if any(w in low for w in words):
            return payment
    return ""


STATUS_RANK = {"Pending": 0, "Confirmed": 1, "Dispatched": 2,
               "Delivered": 3, "Cancelled": 4}


def _is_order_start(text: str) -> bool:
    low = text.lower()
    has_intent = any(w in low for w in INTENT_WORDS)
    has_qty = _quantity(text) is not None
    has_money = (_first_int(MONEY_PATTERNS, text) is not None
                 or _first_float(USD_PATTERNS, text) is not None)
    return has_intent or (has_qty and has_money) or (has_qty and has_intent)


def _carries_order_detail(text: str) -> bool:
    return bool(
        _phone(text)
        or _address_hint(text)
        or _status(text)
        or _payment(text)
        or _first_int(MONEY_PATTERNS, text) is not None
        or _first_float(USD_PATTERNS, text) is not None
        or _quantity(text) is not None
    )


MERGE_WINDOW = timedelta(hours=12)  # a shop day: order in the morning,
# "mil gaya" in the evening still belongs to the same order


def extract_orders(messages: list[Message]) -> list[Order]:
    """Draft orders from parsed messages.

    An order starts at an order-like message from a customer. Later
    messages in the same chat that carry order detail (phone, address,
    status, payment, amount, quantity) attach to the most recent open
    order within the merge window, whoever sent them — in a shop chat
    the customer sends the address and the shop sends "bhej diya".
    """
    orders: list[Order] = []
    for msg in messages:
        if msg.sender is None or msg.is_media or not msg.text.strip():
            continue
        if any(hint in msg.text.lower() for hint in SYSTEM_HINTS):
            continue

        recent = orders[-1] if orders else None
        within = (
            recent is not None
            and recent.last_when is not None
            and msg.when - recent.last_when <= MERGE_WINDOW
        )

        # A status/payment update ("order confirm kar diya", "bhej diya")
        # belongs to the open order — it never starts a new one, even
        # though it contains order words. Same for a reply from the
        # other side of the chat with no quantity of its own
        # ("address bhej dein").
        is_update = within and recent.status not in ("Cancelled", "Delivered") and (
            _status(msg.text) is not None
            or _payment(msg.text) != ""
            or (recent.customer != msg.sender
                and _quantity(msg.text) is None)
        )
        if _is_order_start(msg.text) and not is_update and not (
            within and recent.customer == msg.sender
            and _status(msg.text) is None
            and recent.status == "Pending"
            and msg.when - recent.when <= timedelta(minutes=30)
        ):
            order = Order(when=msg.when, customer=msg.sender,
                          last_when=msg.when)
            orders.append(order)
            _absorb(order, msg)
        elif within and _carries_order_detail(msg.text):
            _absorb(recent, msg)
        # Anything else is ordinary chat — ignored, never guessed at.
    _mark_possible_duplicates(orders)
    return orders


def _mark_possible_duplicates(orders: list[Order]) -> None:
    """Flag a later order that looks like the same order sent twice.

    Same customer within 24 hours with the same phone, or the same
    quantity and amount, is worth a human check before dispatching
    twice. It is only a flag — rows are never merged or deleted.
    """
    for i, order in enumerate(orders):
        if order.status == "Cancelled":
            continue
        for j, earlier in enumerate(orders[:i]):
            if earlier.status == "Cancelled":
                continue
            if order.customer.lower() != earlier.customer.lower():
                continue
            if order.when - earlier.when > timedelta(hours=24):
                continue
            same_phone = bool(order.phone) and order.phone == earlier.phone
            same_basket = (
                order.quantity is not None
                and order.quantity == earlier.quantity
                and ((order.amount_pkr is not None
                      and order.amount_pkr == earlier.amount_pkr)
                     or (order.amount_usd is not None
                         and order.amount_usd == earlier.amount_usd)))
            if same_phone or same_basket:
                order.possible_duplicate_of = j + 1
                break


def _absorb(order: Order, msg: Message) -> None:
    order.texts.append(msg.text)
    order.last_when = msg.when
    qty = _quantity(msg.text)
    if qty is not None and order.quantity is None:
        order.quantity = qty
    amount = _first_int(MONEY_PATTERNS, msg.text)
    if amount is not None:
        order.amount_pkr = amount  # latest stated amount wins (totals)
    usd = _first_float(USD_PATTERNS, msg.text)
    if usd is not None:
        order.amount_usd = usd
    phone = _phone(msg.text)
    if phone and not order.phone:
        order.phone = phone
    hint = _address_hint(msg.text)
    if hint and not order.address_hint:
        order.address_hint = hint
    status = _status(msg.text)
    if status and STATUS_RANK[status] > STATUS_RANK[order.status]:
        order.status = status
    payment = _payment(msg.text)
    if payment:
        order.payment = payment


# --------------------------------------------------------------------------
# Output — CSV + a minimal, dependency-free XLSX writer
# --------------------------------------------------------------------------

COLUMNS = (
    "Order", "Date", "Time", "Customer", "Item / chat text", "Quantity",
    "Amount (PKR)", "Amount (USD)", "Phone", "Address hint", "Status", "Payment",
    "Needs review", "Review reasons",
)


def order_rows(orders: list[Order]) -> list[list]:
    rows = []
    for i, order in enumerate(orders, start=1):
        reasons = order.review_reasons()
        rows.append([
            i,
            order.when.strftime("%Y-%m-%d"),
            order.when.strftime("%H:%M"),
            order.customer,
            order.item_text,
            order.quantity if order.quantity is not None else "",
            order.amount_pkr if order.amount_pkr is not None else "",
            order.amount_usd if order.amount_usd is not None else "",
            order.phone,
            order.address_hint,
            order.status,
            order.payment,
            "YES" if reasons else "",
            "; ".join(reasons),
        ])
    return rows


def write_csv(path: Path, rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        writer.writerows(rows)


def _cell_ref(col: int, row: int) -> str:
    letters = ""
    col += 1
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{row}"


def write_xlsx(path: Path, rows: list[list]) -> None:
    """Write a real .xlsx with only the standard library.

    Phone numbers are written as text so Excel cannot eat the leading
    zero — the exact corruption this family of tools exists to stop.
    """
    all_rows = [list(COLUMNS)] + rows
    sheet_rows = []
    for r, row in enumerate(all_rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = _cell_ref(c, r)
            if isinstance(value, (int, float)) and value != "":
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                text = escape(str(value))
                cells.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'
                )
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main"><sheetData>'
        + "".join(sheet_rows)
        + "</sheetData></worksheet>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships"><sheets>'
        '<sheet name="Order Book" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
        'content-types">'
        '<Default Extension="rels" ContentType="application/vnd.'
        'openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.spreadsheetml.'
        'worksheet+xml"/></Types>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def write_html(path: Path, rows: list[list], summary: dict) -> None:
    """Write a printable, standalone order book (orders.html).

    One self-contained file with inline CSS — open it in any browser
    and print it for the counter. All chat text is escaped, and rows
    needing review are highlighted so they cannot be missed on paper.
    """
    head = "".join(f"<th>{escape(str(c))}</th>" for c in COLUMNS)
    body_rows = []
    for row in rows:
        cls = ' class="review"' if row[12] else ""
        if row[10] == "Cancelled":
            cls = ' class="cancelled"'
        cells = "".join(f"<td>{escape(str(v))}</td>" for v in row)
        body_rows.append(f"<tr{cls}>{cells}</tr>")
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>ChatDaftar order book</title>
<style>
body{{font-family:system-ui,sans-serif;margin:24px;color:#17202a}}
h1{{font-size:20px;margin:0 0 4px}} p{{color:#555;margin:0 0 16px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #ccd;padding:6px 8px;text-align:left;
vertical-align:top}} th{{background:#0f766e;color:#fff}}
tr.review{{background:#fff7e0}} tr.cancelled{{color:#999;
text-decoration:line-through}}
@media print{{body{{margin:8px}}}}
</style></head><body>
<h1>Order book</h1>
<p>{summary['orders_found']} order(s) drafted &middot;
{summary['needs_review']} need review &middot;
priced total PKR {summary['total_value_pkr']:,}
(cancelled orders excluded). Drafted by ChatDaftar from a chat
export — check flagged rows before dispatch.</p>
<table><thead><tr>{head}</tr></thead>
<tbody>{''.join(body_rows)}</tbody></table>
</body></html>
"""
    path.write_text(html, encoding="utf-8")


def summarize(orders: list[Order], messages: list[Message]) -> dict:
    by_status: dict[str, int] = {}
    for order in orders:
        by_status[order.status] = by_status.get(order.status, 0) + 1
    return {
        "messages_read": len(messages),
        "media_skipped": sum(1 for m in messages if m.is_media),
        "orders_found": len(orders),
        "by_status": by_status,
        "needs_review": sum(1 for o in orders if o.needs_review),
        # Cancelled orders are listed but never counted as money owed.
        "priced_orders": sum(1 for o in orders
                             if o.status != "Cancelled"
                             and (o.amount_pkr is not None
                                  or o.amount_usd is not None)),
        "total_value_pkr": sum(o.amount_pkr or 0 for o in orders
                               if o.status != "Cancelled"),
        "total_value_usd": round(sum(o.amount_usd or 0 for o in orders
                                     if o.status != "Cancelled"), 2),
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def filter_orders(orders: list[Order], since: date | None = None,
                  until: date | None = None,
                  status: str | None = None) -> list[Order]:
    """Keep only orders in a date range / status (shop's daily book)."""
    kept = []
    for order in orders:
        day = order.when.date()
        if since and day < since:
            continue
        if until and day > until:
            continue
        if status and order.status.lower() != status.lower():
            continue
        kept.append(order)
    return kept


def _parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"date must be YYYY-MM-DD, got {value!r}")


def cmd_orders(args: argparse.Namespace) -> int:
    source = Path(args.chat)
    if not source.is_file():
        print(f"ChatDaftar: file not found: {source}", file=sys.stderr)
        return 2
    text = source.read_text(encoding="utf-8-sig", errors="replace")
    messages = parse_chat(text)
    orders = filter_orders(extract_orders(messages), since=args.since,
                           until=args.until, status=args.status)
    summary = summarize(orders, messages)
    rows = order_rows(orders)

    print(f"ChatDaftar {__version__} — {source.name}")
    print(f"  Messages read:   {summary['messages_read']}"
          f"  (media skipped: {summary['media_skipped']})")
    print(f"  Orders drafted:  {summary['orders_found']}")
    for status in ("Pending", "Confirmed", "Dispatched", "Delivered",
                   "Cancelled"):
        if summary["by_status"].get(status):
            print(f"    {status:<12} {summary['by_status'][status]}")
    print(f"  Needs review:    {summary['needs_review']}"
          "  (missing phone / amount / quantity / address in chat)")
    print(f"  Priced total:    PKR {summary['total_value_pkr']:,}"
          f"  across {summary['priced_orders']} priced order(s)")
    if summary["total_value_usd"]:
        print(f"                   USD {summary['total_value_usd']:,.2f}"
              "  (kept separate, never converted)")

    if args.json:
        print(json.dumps(summary, indent=2))

    if args.dry_run:
        print("\nDry run — nothing written. Draft rows:")
        for row in rows:
            print(f"  #{row[0]} {row[1]} {row[3]}  qty={row[5] or '?'}"
                  f"  PKR {row[6] or '?'}"
                  f"{f'  USD {row[7]}' if row[7] != '' else ''}  {row[10]}"
                  f"{'  [NEEDS REVIEW]' if row[12] else ''}")
        return 0

    out_dir = Path(args.out_dir) if args.out_dir else source.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "orders.csv"
    xlsx_path = out_dir / "orders.xlsx"
    write_csv(csv_path, rows)
    write_xlsx(xlsx_path, rows)
    print(f"\nWrote {csv_path}")
    print(f"Wrote {xlsx_path}")
    if args.html:
        html_path = out_dir / "orders.html"
        write_html(html_path, rows, summary)
        print(f"Wrote {html_path} (printable order book)")
    print("Original chat export untouched. Review flagged rows before use.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="chatdaftar",
        description="Turn a WhatsApp chat export into a clean order book "
                    "(offline, zero dependencies).",
    )
    parser.add_argument("--version", action="version",
                        version=f"ChatDaftar {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    orders = sub.add_parser(
        "orders", help="Draft an order book from a chat export .txt")
    orders.add_argument("chat", help="Exported WhatsApp chat .txt file")
    orders.add_argument("--dry-run", action="store_true",
                        help="Preview drafted orders, write nothing")
    orders.add_argument("--out-dir",
                        help="Where to write orders.csv / orders.xlsx "
                             "(default: beside the chat file)")
    orders.add_argument("--since", type=_parse_day, metavar="YYYY-MM-DD",
                        help="Only orders on/after this date")
    orders.add_argument("--until", type=_parse_day, metavar="YYYY-MM-DD",
                        help="Only orders on/before this date")
    orders.add_argument("--status",
                        choices=["Pending", "Confirmed", "Dispatched",
                                 "Delivered", "Cancelled"],
                        help="Only orders with this status")
    orders.add_argument("--html", action="store_true",
                        help="Also write a printable orders.html book")
    orders.add_argument("--json", action="store_true",
                        help="Also print the summary as JSON")
    orders.set_defaults(func=cmd_orders)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
