"""Parser tests for URBTIX open-data XML crawler using saved fixture."""

import unittest
from datetime import datetime
from pathlib import Path

from crawlers.common import HKT
from crawlers.urbtix import parse_urbtix_xml

FIXTURE = Path(__file__).parent / "fixtures" / "urbtix_sample.xml"


class TestUrbtixParser(unittest.TestCase):
    def test_parse_urbtix_fixture(self):
        xml_text = FIXTURE.read_text(encoding="utf-8")
        ref_now = datetime(2026, 12, 17, 23, 0, tzinfo=HKT)
        items = parse_urbtix_xml(xml_text, ref_now=ref_now)

        ids = {i["id"] for i in items}
        self.assertEqual(ids, {"urbtix:15926", "urbtix:14934"})

        by_id = {i["id"]: i for i in items}
        pop = by_id["urbtix:15926"]
        self.assertEqual(pop["title"], "湯令山 Coliseum 演唱會2027")
        self.assertEqual(pop["venue"], "香港體育館")
        self.assertEqual(pop["sale_status"], "On sale")
        self.assertIsNone(pop["sale_windows"]["public_sale_at"])
        self.assertEqual(len(pop["event_dates"]), 2)
        self.assertEqual(pop["event_dates"][0], "2027-01-20T20:15:00+08:00")
        self.assertEqual(pop["category"], "Pop Concert")


if __name__ == "__main__":
    unittest.main()
