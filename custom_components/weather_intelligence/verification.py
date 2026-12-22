"""Read Recorder history in its database executor, not the event loop."""
from datetime import datetime, timezone
from homeassistant.components.recorder import get_instance, history
from .engine import normalize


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
    previous = None
    valid = 0
    for state in rows.get(entity, []):
        value = normalize(state.state, state.attributes.get("unit_of_measurement"), "mm")
        stamp = state.last_updated.timestamp()
        if value is None or value < 0:
            previous = None
            continue
        valid += 1
        if previous is not None and value > previous and stamp >= start:
            events.append(stamp)
        previous = value
    errors = []
    for key, row in samples.items():
        stamp = int(key)
        eta = row.get("radar", {}).get("nowcast", {}).get("eta_minutes")
        if eta is None or stamp < start or stamp+3600 > now:
            continue
        observed = next((t for t in events if stamp <= t <= stamp+3600), None)
        if observed is not None:
            errors.append(round((observed-stamp)/60-eta, 1))
    return {"status": "ok" if valid else "no_recorded_states",
            "entity": entity, "recorded_states": valid,
            "counter_increases": len(events), "matched_predictions": len(errors),
            "mean_absolute_timing_error_minutes": round(sum(map(abs,errors))/len(errors),1) if errors else None,
            "method": "first recorded counter increase within 60 minutes; matched only"}
