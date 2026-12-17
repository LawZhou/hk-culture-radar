"""Parser tests for Cityline concert crawler using saved fixture."""

import json
import unittest
from datetime import datetime
from pathlib import Path

from crawlers.cityline import parse_cityline_events
from crawlers.common import HKT

FIXTURE = Path(__file__).parent / "fixtures" / "cityline_sample.json"


class TestCitylineParser(unittest.TestCase):
    def test_parse_cityline_fixture(self):
        payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
        # 2026-12-18 10:00 HKT -> public sale (1797649200000 = 2026-12-19 11:00 HKT) is upcoming
        ref_now = datetime(2026, 12, 18, 10, 0, tzinfo=HKT)
        items = parse_cityline_events(payload, ref_now=ref_now)

        # Should include both HK concert listings (public sale & presale) and exclude Macau + KMB bus pass
        ids = {i["id"] for i in items}
        self.assertEqual(ids, {"cityline:34887", "cityline:34886"})

        by_id = {i["id"]: i for i in items}
        pub = by_id["cityline:34887"]
        self.assertEqual(pub["venue"], "亞洲國際博覽館")
        self.assertEqual(pub["sale_status"], "Upcoming public sale")
        self.assertIsNotNone(pub["sale_windows"]["public_sale_at"])
        self.assertEqual(pub["url"], "https://shows.cityline.com/tc/2027/kyuhyuncontinue.html")
        self.assertEqual(pub["event_date_display"], "2027-02-14")

        pre = by_id["cityline:34886"]
        self.assertEqual(pre["sale_status"], "Sold out")
        self.assertIsNotNone(pre["sale_windows"]["presale_at"])
        self.assertIsNone(pre["sale_windows"]["public_sale_at"])


if __name__ == "__main__":
    unittest.main()
