"""Pure helpers for source selection and temperature verification."""
from datetime import datetime
import math

def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None

def normalize(value, unit, target):
    value = number(value)
    if value is None:
        return None
    if unit == target or target is None:
        return value
    if target == "°C" and unit == "°F":
        return (value - 32) * 5 / 9
    if target == "°C" and unit == "K":
        return value - 273.15
    if target == "hPa" and unit == "mbar":
        return value
    if target == "hPa" and unit == "Pa":
        return value / 100
    if target == "m/s" and unit == "km/h":
        return value / 3.6
    if target == "m/s" and unit == "mph":
        return value * 0.44704
    if target == "mm" and unit == "in":
        return value * 25.4
    if target == "mm/h" and unit == "in/h":
        return value * 25.4
    return None

def freshest(candidates, now, max_age):
    valid = [item for item in candidates if item["value"] is not None
             and 0 <= now - item["reported"] <= max_age]
    return max(valid, key=lambda item: item["reported"], default=None)

def warning_key(item):
    return (str(item.get("event") or item.get("awareness_type") or "").casefold(),
            str(item.get("onset", "")), str(item.get("expires", "")),
            str(item.get("area", "")))

def merge_warnings(items, now):
    merged = {}
    for raw in items:
        item = dict(raw)
        for key in ("onset", "expires"):
            try:
                item[key] = datetime.fromisoformat(item[key]).timestamp()
            except (ValueError, TypeError, KeyError):
                item[key] = None
        if item["expires"] is not None and item["expires"] <= now:
            continue
        key = warning_key(item)
        if key in merged:
            old = merged[key]
            sources = sorted(set(old["sources"] + item["sources"]))
            severity = {"minor": 1, "moderate": 2, "severe": 3, "extreme": 4}
            if severity.get(str(item.get("severity")).lower(), 0) > severity.get(str(old.get("severity")).lower(), 0):
                merged[key] = item
            merged[key]["sources"] = sources
        else:
            merged[key] = item
    return list(merged.values())

def temperature_scores(forecasts, observations):
    # Observations are hourly buckets, forecasts are selected nearest desired lead.
    selected = {}
    for row in forecasts:
        target = row["valid"]
        actual = observations.get(str(int(target // 3600) * 3600))
        if actual is None:
            continue
        lead = (target - row["issued"]) / 3600
        for horizon in (1, 6, 12, 24):
            distance = abs(lead - horizon)
            if distance > 0.5:
                continue
            key = (row["source"], horizon, target)
            if key not in selected or distance < selected[key][0]:
                selected[key] = (distance, row["temperature"] - actual)
    scores = {}
    for (source, horizon, _), (_, error) in selected.items():
        scores.setdefault(source, {}).setdefault(str(horizon), []).append(error)
    return {source: {h: {"mae": round(sum(map(abs, e))/len(e), 3),
                         "bias": round(sum(e)/len(e), 3), "samples": len(e)}
                     for h,e in horizons.items()} for source,horizons in scores.items()}
