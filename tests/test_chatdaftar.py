"""Tests for ChatDaftar — stdlib unittest, no pytest needed.

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chatdaftar as cd

ANDROID = """\
31/12/2026, 9:02 am - Messages and calls are end-to-end encrypted. No one outside of this chat can read them.
31/12/2026, 9:05 am - Ahmed Raza: Assalam o alaikum, mujhe 2x wireless earbuds chahiye, order kar dein
31/12/2026, 9:06 am - Ahmed Raza: Total Rs 4,500 hai na? COD kar dein ga
31/12/2026, 9:07 am - Ahmed Raza: Address: House 12, Street 4, Block C, Gulberg Town. Mobile 0300-1234567
31/12/2026, 9:10 am - City Mobile Shop: Wa alaikum assalam, order confirm kar diya hai
31/12/2026, 11:40 am - City Mobile Shop: Rider ko bhej diya hai
31/12/2026, 6:15 pm - Ahmed Raza: Mil gaya, shukriya!
31/12/2026, 6:20 pm - Fatima Noor: Bhai, 3 pieces phone cover chahiye
31/12/2026, 6:21 pm - Fatima Noor: <Media omitted>
"""

IOS = """\
[31/12/2026, 9:05:12 am] Ahmed Raza: mujhe x2 charger chahiye, Rs 1,200
[31/12/2026, 9:06:40 am] Ahmed Raza: mera number +92 321 9876543 hai
[31/12/2026, 9:07:01 am] City Mobile Shop: dispatched, payment kar di aap ne
"""


class ParseTests(unittest.TestCase):
    def test_android_format(self):
        msgs = cd.parse_chat(ANDROID)
        self.assertEqual(len(msgs), 9)
        self.assertEqual(msgs[1].sender, "Ahmed Raza")
        self.assertEqual(msgs[1].when.hour, 9)
        self.assertEqual(msgs[6].when.hour, 18)  # 6:15 pm

    def test_ios_format(self):
        msgs = cd.parse_chat(IOS)
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[0].sender, "Ahmed Raza")

    def test_multiline_message(self):
        text = ("31/12/2026, 9:05 am - Ahmed: order chahiye\n"
                "2x earbuds\n"
                "Rs 4500\n")
        msgs = cd.parse_chat(text)
        self.assertEqual(len(msgs), 1)
        self.assertIn("2x earbuds", msgs[0].text)

    def test_media_counted_and_skipped(self):
        msgs = cd.parse_chat(ANDROID)
        self.assertEqual(sum(1 for m in msgs if m.is_media), 1)

    def test_month_first_date_swaps(self):
        msgs = cd.parse_chat("12/31/26, 9:05 AM - Ahmed: order chahiye\n")
        self.assertEqual((msgs[0].when.month, msgs[0].when.day), (12, 31))


class ExtractTests(unittest.TestCase):
    def test_full_order_lifecycle(self):
        orders = cd.extract_orders(cd.parse_chat(ANDROID))
        self.assertEqual(len(orders), 2)
        first = orders[0]
        self.assertEqual(first.customer, "Ahmed Raza")
        self.assertEqual(first.quantity, 2)
        self.assertEqual(first.amount_pkr, 4500)
        self.assertEqual(first.phone, "03001234567")
        self.assertIn("House 12", first.address_hint)
        self.assertEqual(first.status, "Delivered")  # mil gaya
        self.assertEqual(first.payment, "COD")
        self.assertFalse(first.needs_review)

    def test_incomplete_order_flagged_not_invented(self):
        orders = cd.extract_orders(cd.parse_chat(ANDROID))
        second = orders[1]
        self.assertEqual(second.customer, "Fatima Noor")
        self.assertEqual(second.quantity, 3)
        self.assertIsNone(second.amount_pkr)   # never invented
        self.assertEqual(second.phone, "")
        self.assertTrue(second.needs_review)
        self.assertIn("no phone in chat", second.review_reasons())

    def test_ios_order_with_international_phone(self):
        orders = cd.extract_orders(cd.parse_chat(IOS))
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].quantity, 2)
        self.assertEqual(orders[0].amount_pkr, 1200)
        self.assertEqual(orders[0].phone, "03219876543")
        self.assertEqual(orders[0].status, "Dispatched")

    def test_ordinary_chat_is_not_an_order(self):
        text = ("31/12/2026, 9:05 am - Ahmed: Assalam o alaikum\n"
                "31/12/2026, 9:06 am - Shop: Wa alaikum assalam, "
                "kaise hain?\n")
        self.assertEqual(cd.extract_orders(cd.parse_chat(text)), [])

    def test_status_never_goes_backwards(self):
        text = ("31/12/2026, 9:05 am - Ahmed: 1x cable chahiye Rs 500\n"
                "31/12/2026, 9:10 am - Shop: bhej diya hai\n"
                "31/12/2026, 9:12 am - Shop: confirm kar diya tha pehle\n")
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(orders[0].status, "Dispatched")

    def test_summary_totals(self):
        msgs = cd.parse_chat(ANDROID)
        summary = cd.summarize(cd.extract_orders(msgs), msgs)
        self.assertEqual(summary["orders_found"], 2)
        self.assertEqual(summary["total_value_pkr"], 4500)
        self.assertEqual(summary["needs_review"], 1)
        self.assertEqual(summary["media_skipped"], 1)


class OutputTests(unittest.TestCase):
    def test_csv_and_xlsx_written_phone_as_text(self):
        orders = cd.extract_orders(cd.parse_chat(ANDROID))
        rows = cd.order_rows(orders)
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "orders.csv"
            xlsx_path = Path(tmp) / "orders.xlsx"
            cd.write_csv(csv_path, rows)
            cd.write_xlsx(xlsx_path, rows)
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("03001234567", csv_text)  # leading zero kept
            self.assertIn("Needs review", csv_text)
            with zipfile.ZipFile(xlsx_path) as zf:
                sheet = zf.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn("03001234567", sheet)
            self.assertIn('t="inlineStr"', sheet)  # phone stored as text

    def test_cli_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            chat = Path(tmp) / "chat.txt"
            chat.write_text(ANDROID, encoding="utf-8")
            rc = cd.main(["orders", str(chat), "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertFalse((Path(tmp) / "orders.csv").exists())

    def test_cli_missing_file(self):
        self.assertEqual(cd.main(["orders", "/nonexistent/chat.txt"]), 2)


if __name__ == "__main__":
    unittest.main()


class UrduUsdFilterTests(unittest.TestCase):
    URDU = (
        "31/12/2026, 9:05 am - علی: مجھے 2x جوتے چاہیے، 4500 روپے\n"
        "31/12/2026, 9:06 am - علی: گھر نمبر 5، گلی 2۔ موبائل 0300-1234567\n"
        "31/12/2026, 10:00 am - دکان: تصدیق ہو گئی، بھیج دیا ہے\n"
        "31/12/2026, 6:00 pm - علی: مل گیا، شکریہ\n"
    )

    def test_urdu_script_order(self):
        orders = cd.extract_orders(cd.parse_chat(self.URDU))
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].amount_pkr, 4500)
        self.assertEqual(orders[0].status, "Delivered")
        self.assertTrue(orders[0].address_hint)

    def test_usd_kept_separate_never_converted(self):
        text = ("31/12/2026, 9:05 am - Sara: order 1x bag chahiye, $25.50\n"
                "31/12/2026, 9:06 am - Sara: House 1 Street 2, 0321-9876543\n")
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(orders[0].amount_usd, 25.50)
        self.assertIsNone(orders[0].amount_pkr)
        self.assertFalse(orders[0].needs_review)
        summary = cd.summarize(orders, cd.parse_chat(text))
        self.assertEqual(summary["total_value_usd"], 25.50)
        self.assertEqual(summary["total_value_pkr"], 0)

    def test_date_and_status_filters(self):
        from datetime import date
        orders = cd.extract_orders(cd.parse_chat(ANDROID))
        self.assertEqual(len(cd.filter_orders(orders, status="Delivered")), 1)
        self.assertEqual(
            cd.filter_orders(orders, since=date(2027, 1, 1)), [])
        self.assertEqual(
            len(cd.filter_orders(orders, until=date(2026, 12, 31))), 2)


class CancelDuplicateHtmlTests(unittest.TestCase):
    def test_cancelled_is_terminal_and_excluded_from_total(self):
        text = ("31/12/2026, 9:05 am - Ahmed: 2x earbuds chahiye Rs 4,500\n"
                "31/12/2026, 9:06 am - Ahmed: House 1 Street 2, 0300-1234567\n"
                "31/12/2026, 10:00 am - Shop: bhej diya hai\n"
                "31/12/2026, 11:00 am - Ahmed: sorry, order cancel kar diya\n")
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(orders[0].status, "Cancelled")
        summary = cd.summarize(orders, cd.parse_chat(text))
        self.assertEqual(summary["total_value_pkr"], 0)  # not money owed
        self.assertEqual(summary["priced_orders"], 0)
        self.assertEqual(
            len(cd.filter_orders(orders, status="Cancelled")), 1)

    def test_new_order_after_cancellation_starts_fresh(self):
        text = ("31/12/2026, 9:05 am - Ahmed: 1x cable chahiye Rs 500\n"
                "31/12/2026, 9:30 am - Ahmed: cancel kar do wo wala\n"
                "31/12/2026, 10:00 am - Ahmed: 2x charger chahiye Rs 1,200\n")
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(len(orders), 2)
        self.assertEqual(orders[1].quantity, 2)
        self.assertEqual(orders[1].status, "Pending")

    def test_possible_duplicate_flagged_not_merged(self):
        text = ("31/12/2026, 9:05 am - Ahmed: 2x earbuds chahiye Rs 4,500, "
                "0300-1234567, House 1 Street 2\n"
                "01/01/2027, 8:05 am - Ahmed: 2x earbuds chahiye Rs 4,500, "
                "0300-1234567, House 1 Street 2\n")
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(len(orders), 2)  # flagged, never merged away
        self.assertIsNone(orders[0].possible_duplicate_of)
        self.assertEqual(orders[1].possible_duplicate_of, 1)
        self.assertTrue(any("possible duplicate of order #1" in r
                            for r in orders[1].review_reasons()))

    def test_number_word_quantities(self):
        self.assertEqual(cd._quantity("do pieces chahiye"), 2)
        self.assertEqual(cd._quantity("teen packets bhej dein"), 3)
        self.assertEqual(cd._quantity("تین پیکٹ چاہیے"), 3)
        self.assertIsNone(cd._quantity("bhej do"))  # verb, not quantity
        text = "31/12/2026, 9:05 am - Fatima: do pieces cover chahiye\n"
        orders = cd.extract_orders(cd.parse_chat(text))
        self.assertEqual(orders[0].quantity, 2)

    def test_html_book_written_and_escaped(self):
        text = ("31/12/2026, 9:05 am - Ahmed <b>: 1x cable chahiye "
                "Rs 500, 0300-1234567, House 1 Street 2\n")
        with tempfile.TemporaryDirectory() as tmp:
            chat = Path(tmp) / "chat.txt"
            chat.write_text(text, encoding="utf-8")
            rc = cd.main(["orders", str(chat), "--html"])
            self.assertEqual(rc, 0)
            html = (Path(tmp) / "orders.html").read_text(encoding="utf-8")
            self.assertIn("Order book", html)
            self.assertIn("Ahmed &lt;b&gt;", html)  # chat text escaped
            self.assertNotIn("Ahmed <b>", html)
