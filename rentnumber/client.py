import json
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://rentnumber.net/api/v1"


class RentNumberError(Exception):
    """The API answered with success: false or an HTTP error."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class PriceTooHigh(RentNumberError):
    """HTTP 409: the live price is above max_price. Nothing was charged."""


class ConnectionFailed(RentNumberError):
    """The API could not be reached, or did not answer in time."""


class Timeout(RentNumberError):
    """No SMS arrived. `refunded` is True only when the API confirmed the refund."""

    def __init__(self, message, refunded=False):
        super().__init__(message)
        self.refunded = refunded


class RentNumber:
    """Small client for https://rentnumber.net/api/v1.

    >>> rn = RentNumber(api_key="YOUR_KEY")
    >>> rn.balance()
    {'balance': 5000, 'currency': 'NGN'}
    """

    def __init__(self, api_key=None, base_url=BASE_URL, timeout=60, min_interval=0.5):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # The docs ask for about two requests a second at most.
        self.min_interval = min_interval
        self._last_call = 0.0
        self._countries = None

    # ---------- low level ----------
    def _request(self, method, path, params=None, body=None):
        wait = self.min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        url = self.base_url + path
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/json", "User-Agent": "rentnumber-python/0.2"}
        if self.api_key:
            headers["X-API-KEY"] = self.api_key
        data = None
        if body is not None:
            data = json.dumps({k: v for k, v in body.items() if v is not None}).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        self._last_call = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode() or "{}")
            except ValueError:
                payload = {}
            message = payload.get("error") or e.reason
            cls = PriceTooHigh if e.code == 409 else RentNumberError
            raise cls(message, status=e.code) from None
        except OSError as e:  # includes URLError and socket timeouts
            raise ConnectionFailed("could not reach the API: %s" % e) from e
        except ValueError:
            raise RentNumberError("the API sent an answer that isn't JSON") from None
        # Check `success`, not the message text: messages may change.
        if payload.get("success") is False:
            raise RentNumberError(payload.get("error", "unknown error"))
        return payload

    # ---------- account and wallet ----------
    def balance(self):
        r = self._request("GET", "/balance")
        return {"balance": r.get("balance"), "currency": r.get("currency")}

    def deposit_methods(self):
        """Ways to fund the wallet, with the accepted range and the USD rate."""
        return self._request("GET", "/deposits/methods")

    def transactions(self, limit=50, offset=0):
        return self._request("GET", "/transactions", {"limit": limit, "offset": offset})

    # ---------- directory and prices ----------
    def services(self):
        return self._request("GET", "/services")["data"]

    def countries(self):
        return self._request("GET", "/countries")["data"]

    def country(self, code_or_name):
        """Look up a country by ISO code ("GB") or name ("United Kingdom").

        The country list is fetched once and then remembered.
        """
        if self._countries is None:
            self._countries = self.countries()
        wanted = code_or_name.strip().lower()
        for c in self._countries:
            if wanted in ((c.get("iso_code") or "").lower(), (c.get("name") or "").lower()):
                return c
        raise ValueError("no country called %r" % code_or_name)

    def prices(self, service_slug, country_id=None):
        """Every price row for a service. Each row's `id` is the pricing_id for rent().

        Without country_id you get all countries. The API sends long answers in
        pages, and this follows them to the end, so naming a country is faster.
        """
        path = "/services/%s/prices" % urllib.parse.quote(service_slug)
        rows, offset = [], None
        while True:
            answer = self._request("GET", path, {"country_id": country_id, "offset": offset})
            page = answer["data"]
            rows += page
            if not answer.get("has_more") or not page:
                break
            offset = len(rows)
        for row in rows:
            # final_price comes back as a decimal string, e.g. "450.00"
            row["final_price"] = float(row["final_price"])
        return rows

    def cheapest(self, service_slug, country=None, in_stock=True):
        """The lowest-priced short-term row for a service, or None.

        `country` is an ISO code ("GB"), a name or a numeric country id. Leave it
        out to compare every country. Rows with stock 0 are skipped unless
        in_stock is False. A stock of None means the supplier reports no figure,
        so those rows stay in.
        """
        if country is None or isinstance(country, int):
            country_id = country
        else:
            country_id = self.country(country)["id"]
        rows = [
            r for r in self.prices(service_slug, country_id)
            if r.get("rental_type") != "long"
            and (not in_stock or r.get("stock") is None or r["stock"] > 0)
        ]
        return min(rows, key=lambda r: r["final_price"]) if rows else None

    # ---------- short-term rentals ----------
    def rent(self, pricing_id, max_price=None):
        """Rent a number. Charged at the live price; pass max_price (NGN) to cap it.

        If this raises ConnectionFailed, check rentals() before you try again:
        the number may have been rented even though the answer never arrived.
        """
        return self._request("POST", "/rent", body={"pricing_id": pricing_id, "max_price": max_price})

    def rental(self, rental_id):
        return self._request("GET", "/rental/%s" % rental_id)

    def rentals(self):
        return self._request("GET", "/rentals")["data"]

    def cancel(self, rental_id):
        """Cancel a rental that has no SMS yet. Check `refunded` in the answer."""
        return self._request("POST", "/rental/%s/cancel" % rental_id)

    def wait_for_code(self, rental_id, timeout=300, every=5, cancel_on_timeout=True):
        """Poll until the SMS arrives, then return the rental with `code` and `sms`.

        `code` can be None when a message arrived without a recognisable code,
        so read `sms` as well. Raises Timeout if nothing arrives. By default the
        rental is cancelled first, and Timeout.refunded says if the refund went through.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                r = self.rental(rental_id)
            except RentNumberError as e:
                # A dropped connection or provider hiccup shouldn't lose the code.
                if not isinstance(e, ConnectionFailed) and e.status not in (429, 500, 502, 503, 504):
                    raise
                r = {}
            if self._has_message(r):
                return r
            if r.get("status") in ("cancelled", "expired", "refunded"):
                raise Timeout("rental %s ended with status %s" % (rental_id, r["status"]),
                              refunded=r["status"] == "refunded")
            time.sleep(every)
        if not cancel_on_timeout:
            raise Timeout("no SMS for rental %s within %ss, still active" % (rental_id, timeout))
        try:
            refunded = bool(self.cancel(rental_id).get("refunded"))
        except RentNumberError:
            # The cancel can be refused because the SMS landed at the last moment.
            r = self.rental(rental_id)
            if self._has_message(r):
                return r
            refunded = r.get("status") == "refunded"
        raise Timeout("no SMS for rental %s within %ss" % (rental_id, timeout), refunded=refunded)

    @staticmethod
    def _has_message(rental):
        return bool(rental.get("code") or rental.get("sms")
                    or rental.get("status") in ("received", "completed"))

    # ---------- long-term rentals ----------
    def long_term_services(self):
        return self._request("GET", "/long-term/services")["data"]

    def long_term_tiers(self, service_slug):
        """Durations and prices. Each tier's `id` is what rent_long_term() takes."""
        return self._request("GET", "/long-term/services/%s/tiers" % urllib.parse.quote(service_slug))

    def rent_long_term(self, provider_service_id, max_price=None):
        return self._request("POST", "/long-term/rent",
                             body={"provider_service_id": provider_service_id, "max_price": max_price})

    def long_term_rentals(self):
        return self._request("GET", "/long-term/rentals")["data"]

    def long_term_messages(self, rental_id):
        return self._request("GET", "/long-term/rentals/%s/poll" % rental_id)

    def extend(self, rental_id, days):
        """Keep a long-term number for more days. This charges the wallet."""
        return self._request("POST", "/long-term/rentals/%s/extend" % rental_id, body={"days": days})
