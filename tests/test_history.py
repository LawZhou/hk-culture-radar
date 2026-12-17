"""Tests for daily HK showtime snapshots, 180-day pruning, and thinning rules."""

import unittest
from datetime import datetime

from crawlers.common import HKT
from crawlers.history import evaluate_thinning, update_showtime_history


class TestShowtimeHistory(unittest.TestCase):
    def test_snapshot_and_180_day_pruning(self):
        ref_now = datetime(2026, 12, 18, 12, 0, tzinfo=HKT)
        old_history = {
            "hkmovie:old": {
                "2026-01-01": {
                    "cinema_count": 5,
                    "showtimes_next_3d": 10,
                    "avg_showtimes_per_day": 10.0,
                    "last_scheduled_date": "2026-01-05",
                }
            },
            "hkmovie:active": {
                "2026-12-10": {
                    "cinema_count": 12,
                    "showtimes_next_3d": 18,
                    "avg_showtimes_per_day": 18.0,
                    "last_scheduled_date": "2026-12-15",
                }
            },
        }
        films = [
            {
                "id": "hkmovie:active",
                "hk_cinema_count": 3,
                "showtimes_next_3d": 5,
                "avg_showtimes_per_day": 5.0,
                "last_scheduled_date": "2026-12-20",
            }
        ]
        updated = update_showtime_history(old_history, films, ref_now=ref_now)
        self.assertNotIn("hkmovie:old", updated)
        self.assertIn("2026-12-18", updated["hkmovie:active"])
        self.assertEqual(updated["hkmovie:active"]["2026-12-18"]["cinema_count"], 3)

    def test_thinning_rules(self):
        ref_now = datetime(2026, 12, 18, 12, 0, tzinfo=HKT)

        # Out < 14 days -> NEVER thinning even if showtimes drop
        recent_film = {
            "status": "now_showing",
            "release_date": "2026-12-10",
            "hk_cinema_count": 2,
            "avg_showtimes_per_day": 3.0,
        }
        hist = {
            "2026-12-10": {"avg_showtimes_per_day": 18.0},
            "2026-12-14": {"avg_showtimes_per_day": 12.0},
            "2026-12-18": {"avg_showtimes_per_day": 3.0},
        }
        res_recent = evaluate_thinning(recent_film, hist, ref_now=ref_now)
        self.assertFalse(res_recent["is_thinning"])

        # Out >= 14 days and < 50% of recorded peak -> thinning with peak evidence
        older_film = {
            "status": "now_showing",
            "release_date": "2026-11-26",
            "hk_cinema_count": 3,
            "avg_showtimes_per_day": 5.0,
        }
        res_thin = evaluate_thinning(older_film, hist, ref_now=ref_now)
        self.assertTrue(res_thin["is_thinning"])
        self.assertEqual(res_thin["evidence"], "3 cinemas · 5 showtimes/day, peak 18")

        # Out >= 14 days but only 1 day tracked and 6 cinemas -> NOT enough history yet
        short_hist = {"2026-12-18": {"avg_showtimes_per_day": 6.0}}
        mid_film = {
            "status": "now_showing",
            "release_date": "2026-11-26",
            "hk_cinema_count": 6,
            "avg_showtimes_per_day": 6.0,
        }
        res_not_enough = evaluate_thinning(mid_film, short_hist, ref_now=ref_now)
        self.assertFalse(res_not_enough["is_thinning"])
        self.assertIn("Not enough history yet", res_not_enough["evidence"])


if __name__ == "__main__":
    unittest.main()
