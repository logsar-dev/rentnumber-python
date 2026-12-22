"""Get a code with the cheapest number in one country. This spends from your wallet.

Usage:
    python example.py --check               # reads your balance and a price, rents nothing
    python example.py --check telegram CA   # the same for another app and country
    python example.py whatsapp GB           # rents a number and waits for the code
"""
import os
import sys

from rentnumber import RentNumber, PriceTooHigh, Timeout

args = sys.argv[1:]
check = not args or "--check" in args
args = [a for a in args if a != "--check"]
service = args[0] if args else "whatsapp"
rn = RentNumber(api_key=os.environ["RENTNUMBER_API_KEY"])

balance = rn.balance()
print("Balance: %s %s" % (balance["currency"], balance["balance"]))
country = rn.country(args[1] if len(args) > 1 else "GB")
row = rn.cheapest(service, country["id"])
if not row:
    sys.exit("No stock for %s in %s right now." % (service, country["name"]))
print("Cheapest %s number in %s: NGN %.2f" % (service, country["name"], row["final_price"]))
if check:
    print("Check finished. Nothing was rented.")
    sys.exit()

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
