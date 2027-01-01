"""SLA clock: 24/7 calendar time, paused while the ticket waits on the customer."""
from datetime import datetime, timedelta, timezone

from app.sla import DEFAULT_TARGETS as TARGETS, active_minutes, ticket_sla

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def h(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def hist(*steps):
    return [{"status": s, "at": at} for s, at in steps]


def test_targets_match_the_spec():
    assert TARGETS["critical"] == (60, 8 * 60)
    assert TARGETS["high"] == (4 * 60, 24 * 60)
    assert TARGETS["medium"] == (8 * 60, 3 * 24 * 60)
    assert TARGETS["low"] == (24 * 60, 5 * 24 * 60)


def test_active_minutes_skips_waiting_on_customer():
    history = hist(("new", h(0)), ("open", h(1)), ("pending", h(2)), ("open", h(12)), ("resolved", h(13)))
    assert active_minutes(history, h(0), h(13)) == 3 * 60       # 13h minus 10h waiting
    assert active_minutes(history, h(0), h(5)) == 2 * 60        # cut in the middle of the wait
    assert active_minutes(history, h(0), h(1)) == 60


def test_pause_keeps_a_ticket_inside_sla():
    # critical: 8h resolution. 18h on the calendar, of which 12h waiting on the customer -> 6h active
    history = hist(("new", h(0)), ("open", h(0.5)), ("pending", h(2)), ("open", h(14)), ("resolved", h(18)))
    s = ticket_sla("critical", h(0), h(0.5), h(18), history, now=h(30))
    assert s["response"] == "met" and s["resolution"] == "met" and s["overall"] == "met"
    assert s["response_min"] == 30 and s["resolution_min"] == 6 * 60


def test_without_pause_the_same_ticket_breaches():
    history = hist(("new", h(0)), ("open", h(0.5)), ("resolved", h(18)))
    s = ticket_sla("critical", h(0), h(0.5), h(18), history, now=h(30))
    assert s["resolution"] == "breached" and s["overall"] == "breached"


def test_late_first_response_breaches():
    history = hist(("new", h(0)), ("open", h(2)), ("resolved", h(3)))
    s = ticket_sla("critical", h(0), h(2), h(3), history, now=h(30))
    assert s["response"] == "breached" and s["resolution"] == "met" and s["overall"] == "breached"


def test_open_ticket_running_then_breached():
    history = hist(("new", h(0)))
    running = ticket_sla("high", h(0), None, None, history, now=h(3))
    assert running["response"] == "running" and running["overall"] == "running"
    late = ticket_sla("high", h(0), None, None, history, now=h(5))
    assert late["response"] == "breached" and late["overall"] == "breached"


def test_open_ticket_waiting_does_not_breach():
    history = hist(("new", h(0)), ("open", h(1)), ("pending", h(2)))
    s = ticket_sla("high", h(0), h(1), None, history, now=h(100))   # waiting for 98h, 2h active
    assert s["resolution"] == "running" and s["overall"] == "running"


def test_no_urgency_is_not_counted():
    assert ticket_sla(None, h(0), None, None, hist(("new", h(0))), now=h(1))["overall"] == "n/a"


def test_ticket_clock_counts_down_and_pauses():
    from datetime import datetime, timedelta, timezone
    from app.sla import ticket_clock
    t0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    hist = [{"status": "new", "at": t0}]
    c = ticket_clock("critical", t0, None, None, hist, t0 + timedelta(minutes=20), "new")
    assert c["next"] == "response" and c["left_min"] == 40 and c["overall"] == "running"
    c = ticket_clock("critical", t0, None, None, hist, t0 + timedelta(minutes=75), "new")
    assert c["left_min"] == -15 and c["response"]["state"] == "breached"
    # answered after 30 min, then waited on the customer for 2 hours: those 2 hours don't count
    hist = [{"status": "new", "at": t0}, {"status": "open", "at": t0 + timedelta(minutes=30)},
            {"status": "pending", "at": t0 + timedelta(minutes=60)}]
    c = ticket_clock("critical", t0, t0 + timedelta(minutes=30), None, hist, t0 + timedelta(minutes=180), "pending")
    assert c["next"] == "resolution" and c["paused"] and c["left_min"] == 480 - 60
    assert c["response"]["state"] == "met"
    assert ticket_clock(None, t0, None, None, hist, t0, "new") is None
    done = ticket_clock("low", t0, t0 + timedelta(hours=1), t0 + timedelta(hours=2), hist, t0 + timedelta(days=9), "resolved")
    assert done["next"] is None and done["left_min"] is None and done["overall"] == "met"


def test_time_a_ticket_sat_resolved_before_a_reopen_is_not_counted():
    # high urgency: worked 2 hours, resolved, reopened 10 days later, closed again 5 minutes after that
    reopened = h(2) + timedelta(days=10)
    done = reopened + timedelta(minutes=5)
    history = hist(("new", h(0)), ("open", h(0.5)), ("resolved", h(2)), ("open", reopened), ("resolved", done))
    assert active_minutes(history, h(0), done) == 2 * 60 + 5
    s = ticket_sla("high", h(0), h(0.5), done, history, done + timedelta(days=1))
    assert (s["response"], s["resolution"], s["overall"]) == ("met", "met", "met")
    # while it is open again, the clock goes on from the 2 hours it had used
    s = ticket_sla("high", h(0), h(0.5), None, history[:4], reopened + timedelta(hours=1))
    assert s["resolution"] == "running"
    assert active_minutes(history[:4], h(0), reopened + timedelta(hours=1)) == 3 * 60
