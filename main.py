import os

from tranzakht import TranzakClient
from tranzakht.exceptions import TranzakError


product_name = "Iphone 13 Pro Max"
product_price = 100
currency = "HTG"

api_key = os.getenv("TRANZAK_API_KEY")
if not api_key:
    raise RuntimeError("Set TRANZAK_API_KEY before running this example.")

client = TranzakClient(api_key=api_key)

try:
    payment = client.create_payment(
        amount=product_price,
        currency=currency,
        payment_method="moncash",
        customer_name="John Doe",
        reference="ORDER_123456789",
        metadata={
            "product_name": product_name,
            "product_price": product_price,
            "currency": currency,
        },
    )
    print(payment)
except TranzakError as e:
    print(e)
