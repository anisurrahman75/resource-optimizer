"""inspect_job exactly as it was before the object-lifetime change (diagnostics.py at 2c8786d), kept so tests can
check that the lower-memory version returns identical records."""
from resources import PROFILE
from policies import Forecast, GRID
from trace import frequency_hours, initial, matured_outcome, time_at, week
from diagnostics import outside_closes, scaling


def reference_inspect_job(job, development, zone, shorter, full_hours):
    issues = {}
    weeks = []
    closed = paired = dev_closed = False
    for t in range(4):
        w = week(job, t, shorter=shorter)
        hours = len(frequency_hours(w)) if full_hours else len(w.peaks)
        feedback_eligible = w.covered and hours > 0
        primary = matured_outcome(job,w,shorter) if t >= 2 and not development else w
        primary_hours = len(frequency_hours(primary)) if full_hours else len(primary.peaks)
        evaluable = primary.covered and primary_hours > 0
        disposition = "lookback"
        if t in issues:
            eligible = issues[t]["eligible"]
            disposition = "closed" if eligible and evaluable else "lost" if eligible else "abstained"
            if t == 1:
                dev_closed = eligible and evaluable
            elif t == 2:
                closed = eligible and feedback_eligible
            else:
                paired = eligible and evaluable
        weeks.append(dict(running_us=w.running_us, observed_us=w.observed_us,
                          instance_hours=len(w.peaks), frequency_hours=hours,
                          outcome_observed_us=primary.observed_us,
                          excluded_at_close_us=primary.observed_us-w.observed_us,
                          **{f'{PROFILE.exposure_metric}_hours':sum(float(x)*d for _,_,x,d in primary.pieces)},
                          disposition=disposition, audit=dict(w.audit)))
        issue = t+1
        if issue not in ((1,) if development else (2, 3)):
            continue
        cutoff = time_at(issue)
        eligible = w.usable and (closed if issue == 3 else initial(job, cutoff) is not None)
        distinct = 0
        if eligible:
            forecast = Forecast(w, cutoff, zone)
            distinct = len({forecast.schedule(p) for p in GRID})
        issues[issue] = dict(eligible=eligible, distinct=distinct, vertical_scaling=scaling(job, cutoff))
    return dict(development=development, development_closed=dev_closed, closed=closed,
                update=issues.get(3, {}).get("eligible", False), paired=paired,
                outside_closes=outside_closes(job), weeks=weeks, issues=issues)
