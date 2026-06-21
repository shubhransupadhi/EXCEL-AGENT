"""Generate a synthetic sample spreadsheet for testing the Copilot.

This data is entirely made up and domain-agnostic on purpose -- the Copilot
has no knowledge of these columns; it discovers them at runtime.

    python make_sample.py
"""

from __future__ import annotations

import random

import openpyxl

random.seed(7)

CARD_TYPES = ["EBC", "VISA", "MASTERCARD", "AMEX"]
TXN_TYPES = ["Business Inquiry", "Payment", "Refund", "Chargeback", "Authorization"]
STATUSES = ["Approved", "Declined"]
PROCESSORS = ["Stripe", "Adyen", "PayPal", "Square"]
REGIONS = ["North", "South", "East", "West"]
MERCHANTS = ["TalentBeat", "ABC Corp", "Globex", "Initech", "Umbrella", "Hooli"]


def main(path: str = "sample.xlsx", rows: int = 500) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Transactions"

    headers = [
        "Transaction Type",
        "Card Type",
        "Merchant Name",
        "Status",
        "Processor",
        "Region",
        "Amount",
    ]
    ws.append(headers)

    for i in range(rows):
        merchant = f"{random.choice(MERCHANTS)}_{random.randint(1000, 1999)}"
        ws.append([
            random.choice(TXN_TYPES),
            random.choice(CARD_TYPES),
            merchant,
            random.choice(STATUSES),
            random.choice(PROCESSORS),
            random.choice(REGIONS),
            round(random.uniform(10, 5000), 2),
        ])

    # Plant a specific, findable merchant near the very end to prove that
    # schema discovery samples the WHOLE sheet, not just the first rows.
    ws.append(["Payment", "EBC", "TalentBeat_1939", "Approved", "Stripe", "West", 1234.56])

    wb.save(path)
    print(f"Wrote {path} with {rows + 1} data rows and headers: {headers}")


if __name__ == "__main__":
    main()
