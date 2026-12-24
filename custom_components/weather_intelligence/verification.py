"""Read Recorder history in its database executor, not the event loop."""
from datetime import datetime, timezone
from homeassistant.components.recorder import get_instance, history
from .engine import normalize
from .hybrid_verification import evaluate


def read_history(hass, entity_ids, start, end):
    return history.get_significant_states(
        hass, datetime.fromtimestamp(start, timezone.utc),
        datetime.fromtimestamp(end, timezone.utc),
        entity_ids=entity_ids, include_start_time_state=True,
        significant_changes_only=False, minimal_response=False,
        no_attributes=False)


async def verify(hass, samples, entities, now):
    if not entities:
        return {"status": "no_rain_counter"}
    # One physical counter per evaluation; never subtract different transports.
    entity = entities[0]
    start = now - 6*3600
    rows = await get_instance(hass).async_add_executor_job(
        read_history, hass, [entity], start, now)
    events = []
    observations = []
    previous = None
    valid = 0
    for state in rows.get(entity, []):
        value = normalize(state.state, state.attributes.get("unit_of_measurement"), "mm")
        stamp = state.last_updated.timestamp()
        observations.append((stamp, value if value is not None and value >= 0 else None))
        if value is None or value < 0:
            previous = None
            continue
        valid += 1
        if previous is not None and value > previous and stamp >= start:
            events.append(stamp)
        previous = value
    errors = []
    hits = misses = false_alarms = dry = unknown = 0
    eligible = 0
    first_stamp = min((s.last_updated.timestamp() for s in rows.get(entity, [])), default=now)
    for key, row in samples.items():
        stamp = int(key)
        eta = row.get("radar", {}).get("nowcast", {}).get("eta_minutes")
        issued = max(stamp, row.get("observed_at", stamp))
        if issued < max(start, first_stamp) or stamp+3600 > now:
            continue
        radar = row.get("radar", {}).get("nowcast", {})
        if not radar.get("motion") or radar.get("coverage_fraction", 0) < .8:
            unknown += 1
            continue
        eligible += 1
        observed = next((t for t in events if issued <= t <= stamp+3600), None)
        if eta is not None and observed is not None:
            hits += 1
            errors.append(round((observed-stamp)/60-eta, 1))
        elif eta is not None:
            false_alarms += 1
        elif observed is not None:
            misses += 1
        else:
            dry += 1
    hybrid = await hass.async_add_executor_job(evaluate, dict(samples), sorted(observations), now, start, entity)
    retained_start = min((r.get("hybrid_prediction", {}).get("issued", now) for r in samples.values()), default=now)
    retained = await hass.async_add_executor_job(evaluate, dict(samples), [], now, retained_start, None)
    # Recorder-based ETA remains limited to the queried history; do not extrapolate it.
    retained["recorder_eta_scope_hours"] = 6
    return {"status": "ok" if valid else "no_recorded_states",
            "retained_checkpoint_verification": retained,
            "hybrid": hybrid,
            "entity": entity, "recorded_states": valid,
            "counter_increases": len(events), "matched_predictions": len(errors),
            "mean_absolute_timing_error_minutes": round(sum(map(abs,errors))/len(errors),1) if errors else None,
            "eligible_windows": eligible, "hits": hits, "possible_false_alarms": false_alarms,
            "possible_misses": misses, "no_event_windows": dry, "unknown_windows": unknown,
            "method": "overlapping frame windows; counter increases after issue; provisional negatives"}
