"""Get a code with the cheapest number in stock. This spends from your wallet.

Usage:
    python example.py --check        # reads your balance and WhatsApp prices, rents nothing
    python example.py whatsapp       # rents a number and waits for the code
"""
import os
import sys

from rentnumber import RentNumber, PriceTooHigh, Timeout

arg = sys.argv[1] if len(sys.argv) > 1 else "--check"
service = "whatsapp" if arg == "--check" else arg
rn = RentNumber(api_key=os.environ["RENTNUMBER_API_KEY"])

balance = rn.balance()
print("Balance: %s %s" % (balance["currency"], balance["balance"]))
row = rn.cheapest(service)
if not row:
    sys.exit("No stock for %s right now." % service)
print("Cheapest %s number: %s, NGN %.2f" % (service, row["country_name"], row["final_price"]))
if arg == "--check":
    sys.exit("Check finished. Nothing was rented.")

try:
    rental = rn.rent(row["id"], max_price=row["final_price"])
except PriceTooHigh:
    sys.exit("The price went up before we rented. Nothing was charged.")

print("Your number:", rental["phone"], "- enter it in the app now.")
try:
    done = rn.wait_for_code(rental["rental_id"], timeout=300)
    print("Code:", done["code"] or done["sms"])
except Timeout as e:
    if e.refunded:
        print("No code arrived. The rental was cancelled and refunded.")
    else:
        print("No code arrived, and the refund isn't confirmed yet. Check the rental on your dashboard.")
