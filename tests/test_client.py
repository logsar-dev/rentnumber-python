"""Runs against a small local server that answers in the shapes shown in the API docs."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from rentnumber import ConnectionFailed, PriceTooHigh, RentNumber, RentNumberError, Timeout

ROW = {"stock": 120, "rental_type": "short", "provider_id": 3, "provider_name": "Premium",
       "country_id": 1, "country_name": "Nigeria", "iso_code": "NG", "flag": ""}
PRICES = [dict(ROW, id=1, final_price="450.00"),
          dict(ROW, id=2, final_price="99.50", stock=0),
          dict(ROW, id=3, final_price="50.00", rental_type="long"),
          dict(ROW, id=4, final_price="1200.00", stock=None),
          dict(ROW, id=5, final_price="300.00", rental_type="both")]
WAITING = {"success": True, "rental_id": 101, "phone": "+2348012345678", "status": "waiting",
           "code": None, "sms": None, "cost": 450, "expires_at": "2026-04-12T15:30:00Z"}
RECEIVED = dict(WAITING, status="received", code="123456", sms="Your verification code is 123456")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(size)) if size else None
        self.server.calls.append((self.command, self.path, body))
        if self.headers.get("X-API-KEY") != "good":
            status, data = 401, {"success": False, "error": "Invalid API key."}
        else:
            queue = self.server.routes[(self.command, self.path)]
            status, data = queue.pop(0) if len(queue) > 1 else queue[0]
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _answer


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.calls, self.server.routes = [], {}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/api/v1" % self.server.server_port
        self.rn = RentNumber("good", base_url=self.url, min_interval=0)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def route(self, method, path, *answers):
        self.server.routes[(method, "/api/v1" + path)] = list(answers)

    def test_balance(self):
        self.route("GET", "/balance", (200, {"success": True, "balance": 5000, "currency": "NGN"}))
        self.assertEqual(self.rn.balance(), {"balance": 5000, "currency": "NGN"})

    def test_bad_key(self):
        with self.assertRaises(RentNumberError) as c:
            RentNumber("bad", base_url=self.url, min_interval=0).balance()
        self.assertEqual(c.exception.status, 401)

    def test_unreachable(self):
        with self.assertRaises(ConnectionFailed):
            RentNumber("good", base_url="http://127.0.0.1:9", min_interval=0).balance()

    def test_cheapest_skips_long_term_and_empty(self):
        self.route("GET", "/services/whatsapp/prices?country_id=1", (200, {"success": True, "data": PRICES}))
        row = self.rn.cheapest("whatsapp", 1)
        self.assertEqual((row["id"], row["final_price"]), (5, 300.0))

    def test_cheapest_when_the_api_leaves_out_rental_type(self):
        rows = [{k: v for k, v in dict(ROW, id=i, final_price=p, stock=s).items() if k != "rental_type"}
                for i, p, s in [(1, "900.00", None), (2, "400.00", 158), (3, "600.00", 151), (4, "100.00", 0)]]
        rows.append(dict(ROW, id=5, final_price="50.00", rental_type="long"))
        self.route("GET", "/services/whatsapp/prices?country_id=1", (200, {"success": True, "data": rows}))
        self.assertEqual(self.rn.cheapest("whatsapp", 1)["id"], 2)

    def test_country_by_code_or_name_is_fetched_once(self):
        self.route("GET", "/countries", (200, {"success": True, "data": [
            {"id": 7, "iso_code": "US", "name": "United States", "flag": ""},
            {"id": 9, "iso_code": "GB", "name": "United Kingdom", "flag": ""}]}))
        self.route("GET", "/services/whatsapp/prices?country_id=9", (200, {"success": True, "data": PRICES}))
        self.assertEqual(self.rn.cheapest("whatsapp", "gb")["id"], 5)
        self.assertEqual(self.rn.country("United Kingdom")["id"], 9)
        self.assertEqual([c[1] for c in self.server.calls].count("/api/v1/countries"), 1)
        with self.assertRaises(ValueError):
            self.rn.country("Atlantis")

    def test_all_countries_follow_the_pages(self):
        base = "/services/whatsapp/prices"
        first = {"success": True, "data": [dict(ROW, id=1, final_price="450.00"), dict(ROW, id=2, final_price="500.00")],
                 "limit": 2, "offset": 0, "has_more": True}
        second = {"success": True, "data": [dict(ROW, id=3, final_price="90.00", country_id=9)],
                  "limit": 2, "offset": 2, "has_more": False}
        self.route("GET", base, (200, first))
        self.route("GET", base + "?offset=2", (200, second))
        self.assertEqual([r["id"] for r in self.rn.prices("whatsapp")], [1, 2, 3])
        self.assertEqual(self.rn.cheapest("whatsapp")["id"], 3)

    def test_empty_page_stops_the_paging(self):
        self.route("GET", "/services/whatsapp/prices", (200, {"success": True, "data": [], "has_more": True}))
        self.assertEqual(self.rn.prices("whatsapp"), [])

    def test_no_stock_in_a_country(self):
        self.route("GET", "/services/whatsapp/prices?country_id=1", (200, {"success": True, "data": []}))
        self.assertIsNone(self.rn.cheapest("whatsapp", 1))

    def test_rent_sends_cap(self):
        self.route("POST", "/rent", (200, WAITING))
        self.rn.rent(1, max_price=450)
        self.assertEqual(self.server.calls[-1][2], {"pricing_id": 1, "max_price": 450})

    def test_price_too_high(self):
        self.route("POST", "/rent", (409, {"success": False, "error": "x"}))
        with self.assertRaises(PriceTooHigh):
            self.rn.rent(1, max_price=1)

    def test_code_arrives_after_a_provider_error(self):
        self.route("GET", "/rental/101", (200, WAITING), (502, {"success": False, "error": "x"}), (200, RECEIVED))
        self.assertEqual(self.rn.wait_for_code(101, timeout=5, every=0.01)["code"], "123456")

    def test_timeout_cancels_and_reports_refund(self):
        self.route("GET", "/rental/101", (200, WAITING))
        self.route("POST", "/rental/101/cancel",
                   (200, {"success": True, "status": "refunded", "refunded": True, "amount": 450}))
        with self.assertRaises(Timeout) as c:
            self.rn.wait_for_code(101, timeout=0.1, every=0.01)
        self.assertTrue(c.exception.refunded)

    def test_refused_cancel_is_not_called_a_refund(self):
        self.route("GET", "/rental/101", (200, WAITING))
        self.route("POST", "/rental/101/cancel", (400, {"success": False, "error": "x"}))
        with self.assertRaises(Timeout) as c:
            self.rn.wait_for_code(101, timeout=0.1, every=0.01)
        self.assertFalse(c.exception.refunded)

    def test_code_landing_during_cancel_is_returned(self):
        self.route("GET", "/rental/101", (200, RECEIVED))
        self.route("POST", "/rental/101/cancel", (400, {"success": False, "error": "x"}))
        self.assertEqual(self.rn.wait_for_code(101, timeout=0, every=0.01)["code"], "123456")

    def test_expired_rental(self):
        self.route("GET", "/rental/101", (200, dict(WAITING, status="expired")))
        with self.assertRaises(Timeout):
            self.rn.wait_for_code(101, timeout=1, every=0.01)

    def test_long_term(self):
        self.route("POST", "/long-term/rent", (200, {"success": True, "rental_id": 7}))
        self.route("GET", "/long-term/rentals", (200, {"success": True, "data": [{"rental_id": 7}]}))
        self.route("GET", "/long-term/rentals/7/poll", (200, {"success": True, "messages": []}))
        self.route("POST", "/long-term/rentals/7/extend", (200, {"success": True}))
        self.rn.rent_long_term(9001, max_price=12000)
        self.assertEqual(self.server.calls[-1][2], {"provider_service_id": 9001, "max_price": 12000})
        self.assertEqual(self.rn.long_term_rentals(), [{"rental_id": 7}])
        self.assertEqual(self.rn.long_term_messages(7)["messages"], [])
        self.rn.extend(7, 30)
        self.assertEqual(self.server.calls[-1][2], {"days": 30})


if __name__ == "__main__":
    unittest.main()
