"""Tick identity and queue-lag arithmetic, including the null cases."""

from __future__ import annotations

import json

import pytest

from bullion.tick_clock import derive_slot, queue_delay_seconds, write_heartbeat


class TestDeriveSlot:
    def test_late_dispatch_maps_to_its_own_slot(self):
        assert derive_slot("2026-12-08T06:16:20Z") == "06:15"

    def test_exact_boundary_is_inclusive(self):
        assert derive_slot("2026-12-08T22:15:00Z") == "22:15"

    def test_last_slot_of_day(self):
        assert derive_slot("2026-12-08T23:59:59Z") == "23:15"

    def test_dispatch_before_first_tick_has_no_slot(self):
        # Reaching into the previous day would invent a slot the scheduler
        # never scheduled; absent measurement wins.
        assert derive_slot("2026-12-08T04:00:00Z") is None

    def test_absent_dispatch(self):
        assert derive_slot(None) is None
        assert derive_slot("") is None

    def test_unparseable_dispatch(self):
        assert derive_slot("not-a-stamp") is None


class TestQueueDelay:
    def test_positive_lag(self):
        assert queue_delay_seconds(
            "2026-12-08T06:15:00Z", "2026-12-08T06:15:34Z"
        ) == pytest.approx(34.0)

    def test_negative_skew_is_recorded_not_clamped(self):
        assert queue_delay_seconds(
            "2026-12-08T06:15:10Z", "2026-12-08T06:15:04Z"
        ) == pytest.approx(-6.0)

    def test_absent_dispatch(self):
        assert queue_delay_seconds(None, "2026-12-08T06:15:00Z") is None

    def test_absent_job_start(self):
        assert queue_delay_seconds("2026-12-08T06:15:00Z", None) is None

    def test_unparseable_either_side(self):
        assert queue_delay_seconds("nope", "2026-12-08T06:15:00Z") is None
        assert queue_delay_seconds("2026-12-08T06:15:00Z", "also-nope") is None


class TestHeartbeat:
    def test_heartbeat_named_for_slot_and_pinned_to_its_date(self, tmp_path):
        path = write_heartbeat(
            tmp_path, "19:15", "2026-12-07T19:15:04Z", "2026-12-07T19:15:36Z"
        )
        assert path.name == "heartbeat_1915.json"
        payload = json.loads(path.read_text())
        assert payload["tick_slot_utc"] == "19:15"
        assert payload["slot_date_utc"] == "2026-12-07"
        assert payload["dispatched_utc"] == "2026-12-07T19:15:04Z"
        assert payload["job_started_utc"] == "2026-12-07T19:15:36Z"
        assert payload["schema_version"] == "bullion.heartbeat"

    def test_slotless_heartbeat_overwrites_one_file(self, tmp_path):
        first = write_heartbeat(tmp_path, None, None, "2026-12-07T12:00:00Z")
        second = write_heartbeat(tmp_path, None, None, "2026-12-08T12:00:00Z")
        assert first.name == "heartbeat_unscheduled.json"
        assert second.name == "heartbeat_unscheduled.json"
        assert first == second

    def test_heartbeat_overwrites_per_slot_no_pileup(self, tmp_path):
        for day in ("2026-12-07", "2026-12-08"):
            write_heartbeat(tmp_path, "19:15", f"{day}T19:15:04Z", f"{day}T19:15:36Z")
        names = {p.name for p in (tmp_path / "_runs").glob("heartbeat_*.json")}
        assert names == {"heartbeat_1915.json"}
        # The date moved with the newest dispatch.
        assert json.loads(
            (tmp_path / "_runs" / "heartbeat_1915.json").read_text()
        )["slot_date_utc"] == "2026-12-08"


class TestEpochStamps:
    """cron-job.org can only produce epoch seconds; accepts that shape, nothing else.

    The negative-delay incident of 2026-12-08 is the reason this exists: the
    scheduler had no way to send ISO 8601, so the payload carried a hardcoded
    literal and every tick was filed under 19:15.
    """

    def test_epoch_seconds_become_an_iso_stamp(self):
        from bullion.tick_clock import normalise_stamp

        # 2026-12-08T10:15:00Z
        assert normalise_stamp("1796724900") == "2026-12-08T10:15:00Z"

    def test_an_epoch_stamp_derives_its_own_slot(self):
        from bullion.tick_clock import derive_slot, normalise_stamp

        assert derive_slot(normalise_stamp("1796724900")) == "10:15"

    def test_iso_passes_through_untouched(self):
        from bullion.tick_clock import normalise_stamp

        assert normalise_stamp("2026-12-08T10:15:00Z") == "2026-12-08T10:15:00Z"

    def test_garbage_is_not_rewritten_into_a_plausible_stamp(self):
        from bullion.tick_clock import derive_slot, normalise_stamp

        # Passed through byte-for-byte: rewriting is how a bad payload becomes
        # a plausible-looking stamp.
        assert normalise_stamp("2026-12-08T19:15:00Z ") == "2026-12-08T19:15:00Z "
        assert normalise_stamp("yesterday") == "yesterday"
        assert derive_slot(normalise_stamp("yesterday")) is None
        assert normalise_stamp(None) is None

    def test_a_twelve_digit_number_is_not_treated_as_epoch(self):
        # Milliseconds would silently land in the wrong century; refuse the shape.
        from bullion.tick_clock import normalise_stamp

        assert normalise_stamp("1796724900123") == "1796724900123"
