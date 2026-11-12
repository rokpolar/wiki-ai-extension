"""Shared record contract test support."""


def case_record():
    return {
        "product_id": "case:silverstone:sg13",
        "category": "case",
        "manufacturer": "SilverStone",
        "model": "SG13",
        "hardware_revision": None,
        "fields": {"volume": {"value": 11.5, "unit": "L", "source_ids": ["s1"]}},
        "sources": [
            {
                "source_id": "s1",
                "url": "https://maker.example/sg13",
                "checked_at": "2026-10-12",
                "locator": "Specifications",
                "applies_to": {"model": "SG13", "hardware_revision": None},
                "kind": "official",
            }
        ],
    }
