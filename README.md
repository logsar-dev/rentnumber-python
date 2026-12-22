# rentnumber-python

A small Python client for the [RentNumber](https://rentnumber.net) API. Rent a phone number, receive the SMS verification code in your code, and cancel for a refund when no code arrives.

- Standard library only, no dependencies (Python 3.8+)
- Handles the price cap, the polling and the cancel on timeout for you
- Full API reference: https://rentnumber.net/api-docs

RentNumber has numbers from 170 countries for nearly 3,000 services. This client is made by RentNumber.

## Install

```bash
pip install git+https://github.com/logsar-dev/rentnumber-python
```

## Get an API key

1. Create an account at [rentnumber.net](https://rentnumber.net).
2. Fund your wallet in Naira (bank transfer, card or USSD) or crypto (BTC, ETH or USDT).
3. Copy your API key from the dashboard.

```bash
export RENTNUMBER_API_KEY=your_key
```

Keep the key on your server. Don't put it in browser code or commit it to a repository.

## Check that it works, without spending anything

```bash
git clone https://github.com/logsar-dev/rentnumber-python
cd rentnumber-python
python example.py --check
```

This reads your balance and the current WhatsApp price for a UK number. It rents nothing. For another app and country, use `python example.py --check telegram CA`.

## Receive a WhatsApp code

This rents a number, so it spends from your wallet.

```python
import os
from rentnumber import RentNumber, Timeout

rn = RentNumber(api_key=os.environ["RENTNUMBER_API_KEY"])

row = rn.cheapest("whatsapp", "GB")  # lowest UK price with stock, or None
if row is None:
    raise SystemExit("No UK WhatsApp numbers in stock right now.")
rental = rn.rent(row["id"], max_price=row["final_price"])
print("Enter this number in WhatsApp:", rental["phone"])

try:
    print("Code:", rn.wait_for_code(rental["rental_id"])["code"])
except Timeout as e:
    print("No code arrived. Refunded:", e.refunded)
```

The country can be an ISO code, a name or an `id` from `rn.countries()`. Leave it out to compare every country. To see every option in one country, not only the cheapest:

```python
uk = rn.country("GB")
for row in rn.prices("telegram", uk["id"]):
    print(row["provider_name"], row["final_price"], row["stock"])
```

## What the client covers

| Method | Endpoint |
|---|---|
| `balance()` | `GET /balance` |
| `transactions(limit, offset)` | `GET /transactions` |
| `deposit_methods()` | `GET /deposits/methods` |
| `services()`, `countries()` | `GET /services`, `GET /countries` |
| `country(code_or_name)` | one entry from `GET /countries` |
| `prices(slug, country_id=None)` | `GET /services/{slug}/prices` |
| `cheapest(slug, country=None)` | the lowest of those prices, skipping long-term and out-of-stock rows |
| `rent(pricing_id, max_price=None)` | `POST /rent` |
| `rental(id)`, `rentals()` | `GET /rental/{id}`, `GET /rentals` |
| `wait_for_code(id, timeout=300)` | polls `GET /rental/{id}` |
| `cancel(id)` | `POST /rental/{id}/cancel` |
| `long_term_services()` | `GET /long-term/services` |
| `long_term_tiers(slug)` | `GET /long-term/services/{slug}/tiers` |
| `rent_long_term(tier_id, max_price=None)` | `POST /long-term/rent` |
| `long_term_rentals()` | `GET /long-term/rentals` |
| `long_term_messages(id)` | `GET /long-term/rentals/{id}/poll` |
| `extend(id, days)` | `POST /long-term/rentals/{id}/extend` |

Account sign-up, starting a deposit and temporary email addresses are in the [API docs](https://rentnumber.net/api-docs) but not in this client.

## Things worth knowing

- **Prices are live.** A `pricing_id` isn't a locked quote. Pass `max_price` (in Naira) and the API refuses with HTTP 409, raised here as `PriceTooHigh`, instead of charging you more. Nothing is charged on a 409.
- **Naming a country is faster.** Without one, `prices()` and `cheapest()` go through every country, which can take several requests.
- **What works without a key.** `services()`, `countries()` and `long_term_services()` do: `RentNumber().countries()`. Everything else needs your key.
- **Refunds.** A short-term rental that never received an SMS can be cancelled, and the money goes back to your wallet. `wait_for_code` cancels for you when it times out, and `Timeout.refunded` is `True` only when the API confirmed the refund.
- **Lost connection while renting.** If `rent()` raises `ConnectionFailed`, look at `rentals()` before you try again. The number may already be yours.
- **How long a number lasts.** It varies by supplier. Read `expires_at` in the rental. For an account you'll log in to again, use a long-term number.
- **Request rate.** The API asks for about two requests a second at most, and the client spaces its calls to match.
- **Errors.** Check the exception type and `status`, not the message text, because messages can change.

Use numbers for accounts and tests that are yours, and follow the rules of the app you're verifying.

## Run the tests

```bash
python -m unittest discover tests
```

The tests use a local stand-in server, so they need no key and spend nothing.

## License

MIT
