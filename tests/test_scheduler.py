"""Tests for the cbox fair-share scheduler and daily compute cap.

Runs against bin/cbox in an isolated temp directory: no Azure calls, no SSH, no real state touched.
    python3 -m pytest tests/        (or: python3 tests/test_scheduler.py)
"""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import tempfile
from pathlib import Path

CBOX = Path(__file__).resolve().parent.parent / "bin" / "cbox"
NOW = dt.datetime(2026, 12, 8, 18, 0, tzinfo=dt.timezone.utc)  # noon Central


def load(box_cpus=32, minutes=0.0, cap_extra=None):
    """Fresh cbox module with all file paths pointed at a temp dir."""
    loader = importlib.machinery.SourceFileLoader("cbox_under_test", str(CBOX))
    spec = importlib.util.spec_from_loader("cbox_under_test", loader)
    c = importlib.util.module_from_spec(spec)
    loader.exec_module(c)
    d = Path(tempfile.mkdtemp())
    c.STATE, c.LOCK, c.LOG, c.COMPS, c.STAGING = d / "s.json", d / "l", d / "log", d, d / "st"
    c.PRIORITY = {"alpha": 0, "beta": 1}
    for comp in c.PRIORITY:
        (d / comp).mkdir()
    c.now = lambda: NOW
    state = {"box_cpus": box_cpus, "meter": {"day": c.cap_day(), "minutes": minutes, "last": c.iso(NOW)}}
    if cap_extra:
        state["cap_extra"] = cap_extra
    c.save_state(state)
    return c


def queue(c, comp, *cores):
    """Queue one job per entry in `cores` for `comp`, oldest first."""
    with open(c.COMPS / comp / "jobs.jsonl", "a") as f:
        for i, n in enumerate(cores):
            f.write(json.dumps({"job_id": f"{comp}-{n}-{i}", "comp": comp, "status": "queued", "cores": n,
                                "cpus": None, "src": "/x", "queued_at": f"2026-12-08T17:{i:02d}:00Z",
                                "start": f"2026-12-08T17:{i:02d}:00Z", "attempts": 1}) + "\n")


def launch_all(c):
    """Drive plan() the way schedule() does, without SSH. Returns launched job ids in order."""
    out = []
    while True:
        j, _ = c.plan()
        if j is None:
            return out
        c.update_job(j, status="running", cpus=c.free_cpus()[:int(j["cores"])])
        out.append(j["job_id"])


def test_share_is_box_split_evenly():
    c = load()
    assert c.share() == 16


def test_one_competition_can_borrow_the_whole_box():
    c = load()
    queue(c, "beta", 32)
    assert launch_all(c) == ["beta-32-0"]
    assert c.usage()["beta"] == 32


def test_priority_breaks_ties_between_competitions_under_share():
    c = load()
    queue(c, "beta", 16)
    queue(c, "alpha", 16)
    assert launch_all(c) == ["alpha-16-0", "beta-16-0"]


def test_borrower_cannot_take_cores_reserved_for_a_competition_under_share():
    c = load()
    queue(c, "beta", 24)
    assert launch_all(c) == ["beta-24-0"]  # beta borrows 8 beyond its share while alpha is idle
    queue(c, "alpha", 16)
    queue(c, "beta", 8)
    # 8 cores are free, but alpha (using 0 of 16) has them reserved: beta may not borrow them,
    # and alpha's 16-core job does not fit yet. Nothing launches; nothing running is preempted.
    j, why = c.plan()
    assert j is None and "alpha needs 16" in why
    assert c.usage() == {"alpha": 0, "beta": 24}


def test_within_a_competition_jobs_run_first_in_first_out():
    c = load()
    queue(c, "alpha", 8, 8, 8)
    assert launch_all(c) == ["alpha-8-0", "alpha-8-1", "alpha-8-2"]


def test_cap_phases_open_drain_closed():
    assert load(minutes=0).cap_phase() == "open"
    assert load(minutes=11 * 60).cap_phase() == "drain"   # no new launches in the last hour
    assert load(minutes=12 * 60).cap_phase() == "closed"  # running jobs pause


def test_one_day_cap_extension_applies_only_that_day():
    c = load(minutes=12 * 60, cap_extra={"day": "2026-12-08", "hours": 6})
    assert c.cap_hours() == 18 and c.cap_phase() == "open"
    c = load(minutes=12 * 60, cap_extra={"day": "2026-12-07", "hours": 6})
    assert c.cap_hours() == 12 and c.cap_phase() == "closed"


def test_date_range_cap_extension_is_inclusive():
    for day, expected in [("2026-12-07", 12), ("2026-12-08", 18), ("2026-12-14", 18), ("2026-12-15", 12)]:
        c = load(cap_extra={"from": "2026-12-08", "until": "2026-12-14", "hours": 6})
        c.cap_day = lambda d=day: d
        assert c.cap_hours() == expected, day


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} passed")
