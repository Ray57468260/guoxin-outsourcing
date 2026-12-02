from datetime import datetime, timezone as datetime_timezone
from types import SimpleNamespace

from django.test import SimpleTestCase, override_settings

from ..outsourcing import processing_dates


@override_settings(TIME_ZONE="Asia/Shanghai")
class ProcessingDateTests(SimpleTestCase):
    def test_dates_use_business_timezone_and_are_sorted_and_deduplicated(self):
        records = [SimpleNamespace(performed_at=datetime(2026, 10, day, hour, tzinfo=datetime_timezone.utc))
                   for day, hour in [(2, 18), (1, 18), (2, 1)]]
        self.assertEqual(processing_dates(records), {
            "processing_dates": ["2026-10-02", "2026-10-03"],
            "processing_started_on": "2026-10-02", "last_processed_on": "2026-10-03",
        })

    def test_unstarted_material_has_no_actual_dates(self):
        self.assertEqual(processing_dates([]), {
            "processing_dates": [], "processing_started_on": None, "last_processed_on": None,
        })
