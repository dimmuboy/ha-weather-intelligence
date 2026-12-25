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

# Only slowly changing measurements may borrow device activity.
# The original report timestamp is never rewritten.
SLOW_PARAMETERS = {"humidity", "rain_total", "rain_rate", "illuminance", "uv_index"}

def select_reading(candidates, now, max_age, parameter):
    direct = freshest(candidates, now, max_age)
    if direct is not None:
        return {**direct, "freshness": "direct"}
    if parameter not in SLOW_PARAMETERS:
        return None
    valid = [item for item in candidates
             if item["value"] is not None
             and 0 <= now - item["reported"] <= (7*86400 if parameter == "humidity" or (parameter == "uv_index" and item["value"] == 0) else 86400)
             and item.get("device_reported") is not None
             and 0 <= now - item["device_reported"] <= max_age]
    chosen = max(valid, key=lambda item: item["reported"], default=None)
    return {**chosen, "freshness": "device_activity"} if chosen else None

def warning_key(item):
    return (str(item.get("event") or item.get("awareness_type") or item.get("headline") or item["sources"][0]).strip().casefold(),
            item.get("onset"), item.get("expires"))

def merge_warnings(items, now):
    merged = []
    severity = {"minor": 1, "moderate": 2, "severe": 3, "extreme": 4}
    for raw in items:
        item = dict(raw)
        for key in ("onset", "expires"):
            try:
                dt = datetime.fromisoformat(item[key])
                item[key] = dt.timestamp() if dt.tzinfo else None
            except (ValueError, TypeError, KeyError):
                item[key] = None
        if item["expires"] is not None and item["expires"] <= now:
            continue
        match = next((old for old in merged if warning_key(old) == warning_key(item)
                      and (not old.get("area") or not item.get("area") or old["area"].casefold() == item["area"].casefold())
                      and item.get("onset") is not None and item.get("expires") is not None), None)
        if match is None:
            merged.append(item)
            continue
        sources = sorted(set(match["sources"] + item["sources"]))
        area = match.get("area") or item.get("area")
        if severity.get(str(item.get("severity")).lower(), 0) > severity.get(str(match.get("severity")).lower(), 0):
            match.update(item)
        match["sources"] = sources
        match["area"] = area
    return merged

def continuous_rain(reading, previous):
    """Do not count offsets or resets as rain. Persist baseline across restarts."""
    if reading is None:
        return None, previous
    raw = reading["value"]
    source = reading["entity_id"]
    reported = reading["reported"]
    if not previous:
        total = 0.0
    else:
        total = previous["total"]
        if previous["source"] != source and reading.get("synchronized_group") and reading.get("synchronized_group") == previous.get("synchronized_group") and reported >= previous["reported"]:
            total += max(0.0, raw - previous["raw"])
        elif previous["source"] == source and reported > previous["reported"]:
            total += max(0.0, raw - previous["raw"])
        elif reported <= previous["reported"] and previous["source"] == source:
            return {**reading, "value": total, "raw_value": raw}, previous
    return {**reading, "value": round(total, 4), "raw_value": raw}, {
        "source": source, "raw": raw, "reported": reported, "total": total,
        "synchronized_group": reading.get("synchronized_group")}

def temperature_scores(forecasts, observations):
    # Observations are hourly buckets, forecasts are selected nearest desired lead.
    selected = {}
    for row in forecasts:
        target = row["valid"]
        actual = observations.get(str(int(target // 3600) * 3600))
        if actual is None:
            continue
        lead = (target - row["issued"]) / 3600
        for horizon in (1, 6, 12, 24, 48):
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

def frost_flags(readings, mode="automatic", heater_active=False):
    """Potential icing, not a diagnosis."""
    if mode == "disabled":
        return readings
    temp = (readings.get("temperature") or {}).get("value")
    humidity = (readings.get("humidity") or {}).get("value")
    if temp is not None and humidity is not None and temp <= 1 and humidity >= 90:
        for key in ("wind_speed", "gust_speed", "rain_total", "rain_rate", "illuminance"):
            if key in ("wind_speed", "gust_speed") and mode == "heated" and heater_active:
                continue
            if readings.get(key):
                readings[key] = {**readings[key], "quality": "possible_icing"}
    return readings

def forecast_values(row, attrs):
    fields = {
        "temperature": ("temperature", attrs.get("temperature_unit"), "°C"),
        "humidity": ("humidity", "%", "%"),
        "wind_speed": ("wind_speed", attrs.get("wind_speed_unit"), "m/s"),
        "gust_speed": ("wind_gust_speed", attrs.get("wind_speed_unit"), "m/s"),
        "precipitation": ("precipitation", attrs.get("precipitation_unit"), "mm"),
    }
    result = {}
    for key, (field, unit, target) in fields.items():
        value = normalize(row.get(field), unit, target)
        if value is not None and (key == "temperature" or value >= 0):
            if key != "humidity" or value <= 100:
                result[key] = value
    return result

def parameter_scores(forecasts, observations):
    result = {}
    for parameter in ("temperature", "humidity", "wind_speed", "gust_speed", "precipitation"):
        rows = [{**r, "temperature": r[parameter]} for r in forecasts if parameter in r]
        actual = {k: v[parameter] for k, v in observations.items()
                  if isinstance(v, dict) and parameter in v}
        for source, scores in temperature_scores(rows, actual).items():
            result.setdefault(source, {})[parameter] = scores
    normalized = [{**r, "valid": r["precipitation_interval_end"], "temperature": r["precipitation"]}
                  for r in forecasts if "precipitation_interval_end" in r and "precipitation" in r
                  and r["precipitation_interval_end"] - r["precipitation_interval_start"] == 3600]
    actual = {str(int(k)+3600): v["precipitation"] for k,v in observations.items()
              if isinstance(v, dict) and "precipitation" in v}
    for source, scores in temperature_scores(normalized, actual).items():
        result.setdefault(source, {})["precipitation_normalized"] = scores
    return result

def hourly_rain(previous, current):
    """Only compare adjacent hourly boundaries from the same physical counter."""
    if not previous or not current:
        return None
    if previous["source"] != current["source"]:
        return None
    if current["bucket"] - previous["bucket"] != 3600:
        return None
    delta = current["raw"] - previous["raw"]
    return round(delta, 4) if delta >= 0 else None

def blend_values(values, parameter):
    """Return weighted estimate and transparent diagnostics."""
    if not values:
        return None, {}
    trained = parameter != "precipitation" and all(score.get("samples", 0) >= 20 for _, score in values.values())
    floor = {"temperature": 0.5, "humidity": 2, "wind_speed": 0.3,
             "gust_speed": 0.3, "precipitation": 0.2}.get(parameter, 0.5)
    weights = {source: 1 / max(floor, score["mae"]) if trained else 1
               for source, (_, score) in values.items()}
    total = sum(weights.values())
    weights = {source: weight / total for source, weight in weights.items()}
    numbers = [v for v, _ in values.values()]
    return round(sum(values[s][0] * w for s, w in weights.items()), 2), {
        "weights": {s: round(w, 4) for s, w in weights.items()},
        "spread": round(max(numbers) - min(numbers), 3),
        "sources": len(numbers), "trained": trained}


ENSEMBLE_SOURCES = ("ensemble_equal", "ensemble_weighted", "ensemble_corrected", "ensemble_adaptive")

def ensemble_forecasts(latest, scores, now, max_age):
    """Build simultaneous forecasts without using future observations."""
    groups = {}
    for source, rows in latest.items():
        for row in rows:
            if row["valid"] > now and 0 <= now-row["issued"] <= max_age:
                groups.setdefault(row["valid"], {})[source] = row
    output = []
    diagnostics = {}
    for valid, sources in sorted(groups.items()):
        if len(sources) < 2:
            continue
        variants = {s: {"source": s, "issued": now, "valid": valid} for s in ENSEMBLE_SOURCES}
        for key in ("temperature", "humidity", "wind_speed", "gust_speed", "precipitation"):
            values = {}
            for source, row in sources.items():
                if key not in row:
                    continue
                lead = (valid-row["issued"])/3600
                horizon = str(min((1,6,12,24,48), key=lambda h: abs(h-lead)))
                values[source] = (row[key], scores.get(source, {}).get(key, {}).get(horizon, {}))
            if len(values) < 2:
                continue
            weighted, details = blend_values(values, key)
            corrected = dict(values)
            corrections = {}
            # Wind correction is archived for evaluation, not published by adaptive.
            if key in ("temperature", "wind_speed", "gust_speed") and details["trained"]:
                for source, (value, score) in values.items():
                    n = score["samples"]
                    adjustment = max(-3., min(3., score.get("bias", 0)*n/(n+40)))
                    corrected[source] = (max(0., value-adjustment) if key != "temperature" else value-adjustment, score)
                    corrections[source] = round(-adjustment, 3)
            variants["ensemble_equal"][key] = round(sum(v for v,_ in values.values())/len(values), 2)
            variants["ensemble_weighted"][key] = weighted
            variants["ensemble_corrected"][key] = blend_values(corrected, key)[0]
            horizon = str(min((1,6,12,24,48), key=lambda h: abs(h-(valid-now)/3600)))
            a = scores.get("ensemble_weighted", {}).get(key, {}).get(horizon, {})
            b = scores.get("ensemble_corrected", {}).get(key, {}).get(horizon, {})
            use_correction = (key == "temperature" and details["trained"] and a.get("samples", 0) >= 30
                              and a.get("samples") == b.get("samples") and b["mae"] < a["mae"] * 0.95)
            variants["ensemble_adaptive"][key] = variants["ensemble_corrected"][key] if use_correction else weighted
            if not output:
                diagnostics[key] = {**details, "bias_corrections": corrections, "adaptive_mode": "corrected" if use_correction else "weighted"}
        output.extend(r for r in variants.values() if len(r)>3)
    return output, diagnostics

def counter_streams(items, previous, now, max_age):
    """Keep independent latest counter baselines; never sum transport deltas."""
    result = dict(previous or {})
    for item in items:
        raw = item.get("value")
        stamp = item["reported"]
        if raw is None or not 0 <= now-stamp <= max_age:
            continue
        source = item["entity_id"]
        old = result.get(source)
        if old and stamp <= old["reported"]:
            continue
        result[source] = {"raw": raw, "reported": stamp,
                          "resets": (old or {}).get("resets", 0) + int(bool(old and raw < old["raw"]))}
    return result

def compact_forecasts(rows, now):
    """Retain future rows and exact winners for existing verification horizons."""
    winners = {}
    keep = set()
    for i, row in enumerate(rows):
        if row["valid"] >= now - 3600:
            keep.add(i)
            continue
        lead = (row["valid"]-row["issued"])/3600
        for horizon in (1,6,12,24,48):
            distance = abs(lead-horizon)
            if distance > .5:
                continue
            for key in ("temperature","humidity","wind_speed","gust_speed","precipitation","precipitation_interval_end"):
                if key not in row:
                    continue
                group = (row["source"], row["valid"], horizon, key)
                if group not in winners or distance < winners[group][0]:
                    winners[group] = (distance, i)
    keep.update(i for _,i in winners.values())
    return [row for i,row in enumerate(rows) if i in keep]

def shared_rain(reading, previous, streams, shared):
    """Bridge only counters with a previously observed common raw value.
    A lagging transport cannot lower the high-water mark."""
    if not reading:
        return None, previous
    source = reading["entity_id"]
    group = sorted(shared)
    raw = reading["value"]
    old = previous or {}
    aligned = old.get("aligned_group") == group and len(group) >= 2
    resets = {k: streams[k]["resets"] for k in group if k in streams}
    if aligned and resets != old.get("group_resets"):
        aligned = False
    if aligned and source in group and old.get("source") in group:
        high = old.get("high_water", old["raw"])
        total = old["total"] + max(0., raw-high)
        state = {**old, "source":source, "raw":raw, "reported":reading["reported"],
                 "total":total, "high_water":max(high,raw),
                 "synchronized_group":reading.get("synchronized_group")}
        reason = "shared_high_water"
    else:
        result, state = continuous_rain(reading, previous)
        state = dict(state)
        total = result["value"]
        state.pop("aligned_group", None)
        state.pop("group_resets", None)
        state.pop("high_water", None)
        reason = "same_source" if old.get("source") == source else "rebase"
    if reading.get("synchronized_group") == group and len(resets) == len(group) and not aligned:
        state.update(aligned_group=group, group_resets=resets, high_water=raw)
    return {**reading, "value":round(total,4), "raw_value":raw,
            "counter_streams":streams, "counter_mode":reason,
            "counter_aligned":bool(state.get("aligned_group")),
            "counter_difference":round(max(streams[k]["raw"] for k in group)-min(streams[k]["raw"] for k in group),4)
            if len(group)>=2 and all(k in streams for k in group) else None}, state

def precipitation_interval(domain, valid):
    """Only explicitly supported hourly accumulation conventions."""
    if domain in ("shmu", "open_meteo"):
        return {"precipitation_interval_start": valid-3600,
                "precipitation_interval_end": valid}
    return {}
