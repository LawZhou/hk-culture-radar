"""Parser and classification tests for HKMovie crawler using saved fixture."""

import unittest
from datetime import datetime
from pathlib import Path

from crawlers.common import HKT
from crawlers.hkmovie import classify_anime, parse_movie_detail

FIXTURE = Path(__file__).parent / "fixtures" / "hkmovie_movie_sample.html"


class TestHKMovieParser(unittest.TestCase):
    def test_parse_detail_excludes_macau_and_detects_special_flag(self):
        html = FIXTURE.read_text(encoding="utf-8")
        ref_now = datetime(2026, 12, 18, 9, 0, tzinfo=HKT)
        film = parse_movie_detail(
            html,
            list_status="showing",
            overrides={"allow": [], "deny": []},
            ref_now=ref_now,
        )

        self.assertEqual(film["id"], "hkmovie:a03002d6-0381-4d6c-9329-0d11449acd3a")
        self.assertEqual(film["classification"], "anime")
        self.assertEqual(film["title_zh"], "百變小櫻之再見Magic咭")
        self.assertEqual(film["title_en"], "Cardcaptor Sakura: The Sealed Card")
        self.assertEqual(film["rating"], "I")
        self.assertEqual(film["runtime_min"], 93)
        self.assertEqual(film["distributor"], "Neofilms 新映影片")
        self.assertIn("特典場", film["special_flags"])
        # Macau cinema (region == 3) must be excluded
        self.assertEqual(film["hk_cinema_count"], 1)
        self.assertEqual(film["showtimes"][0]["cinema"], "英皇戲院（銅鑼灣時代廣場）")
        self.assertEqual(film["showtimes"][0]["shows"][0]["ticket_url"], "https://www.emperorcinemas.com/seat?id=1")
        self.assertEqual(film["last_scheduled_date"], "2026-12-20")

    def test_classification_rules_and_overrides(self):
        # Uncertain Cantonese animation -> possible_anime
        bucket, _ = classify_anime(
            uuid="u1",
            genres=["動畫"],
            language="粵語",
            versions=["粵語", "2D"],
            distributors=[],
            synopsis="",
            overrides={"allow": [], "deny": []},
        )
        self.assertEqual(bucket, "possible_anime")

        # English animation -> non_anime
        bucket, _ = classify_anime(
            uuid="u2",
            genres=["動畫"],
            language="英語",
            versions=["英語", "2D"],
            distributors=[],
            synopsis="",
            overrides={"allow": [], "deny": []},
        )
        self.assertEqual(bucket, "non_anime")

        # Manual allow / deny overrides
        bucket, _ = classify_anime(
            uuid="u3",
            genres=["劇情"],
            language="英語",
            versions=[],
            distributors=[],
            synopsis="",
            overrides={"allow": ["u3"], "deny": []},
        )
        self.assertEqual(bucket, "anime")

        bucket, _ = classify_anime(
            uuid="u4",
            genres=["動畫"],
            language="日語",
            versions=[],
            distributors=[],
            synopsis="",
            overrides={"allow": [], "deny": ["u4"]},
        )
        self.assertEqual(bucket, "non_anime")


if __name__ == "__main__":
    unittest.main()
