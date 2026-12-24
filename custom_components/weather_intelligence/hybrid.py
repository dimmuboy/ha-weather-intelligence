"""Experimental evidence fusion; not calibrated rain probabilities."""
import math


def hybrid_nowcast(radar, stamp, now, rain, models, max_model_age, provider_rows=()):
    age = (now-stamp)/60
    if not 0 <= age <= 20:
        return None
    rain = rain or {}
    rate = rain.get("value")
    measured = (rate is not None and rain.get("freshness") == "direct"
                and not rain.get("quality") and 0 <= now-rain.get("reported", 0) <= 300)
    dry_supported = (rate == 0 and not rain.get("quality")
                     and rain.get("freshness") in ("direct", "device_activity")
                     and 0 <= now-(rain.get("device_reported") or rain.get("reported", 0)) <= 300)
    # Model amount is context only: providers may label different hourly windows.
    rows = sorted((r for r in models if r["source"] == "ensemble_corrected"
                   and now < r["valid"] <= now+3600
                   and 0 <= now-r["issued"] <= max_model_age
                   and "precipitation" in r), key=lambda r:r["valid"])
    model = rows[0] if rows else None
    amount = model["precipitation"] if model else None
    eta = radar.get("eta_minutes")
    remaining = max(0, math.ceil(eta-age)) if eta is not None else None
    if measured and rate > 0:
        status = "measured_rain"
    elif radar.get("local_echo"):
        status = "local_echo_unconfirmed"
    elif remaining is not None and eta > age:
        status = "approaching_echo"
    elif remaining is not None:
        status = "arrival_estimate_elapsed"
    elif radar.get("trajectory_complete"):
        status = "model_rain_possible" if amount is not None and amount >= .1 else "no_echo_on_trajectory"
    elif amount is not None and amount >= .1:
        status = "model_rain_possible"
    else:
        status = "uncertain"
    target = stamp + eta*60 if status == "approaching_echo" else now
    votes = []
    for rows in provider_rows:
        nearby = [r for r in rows if abs(r["valid"]-target)<=3600 and 0<=now-r["issued"]<=max_model_age]
        if nearby:
            condition = min(nearby, key=lambda r:abs(r["valid"]-target)).get("condition")
            kind = {"snowy":"snow", "snowy-rainy":"mixed", "rainy":"rain", "pouring":"rain"}.get(condition)
            if kind:
                votes.append(kind)
    kind = votes[0] if len(votes)>=2 and len(set(votes))==1 else None
    return {"precipitation_type": kind, "type_evidence": "model_agreement" if kind else "unknown", "status": status, "issued": now, "radar_age_minutes": round(age,1),
            "eta_minutes": remaining if status == "approaching_echo" else None,
            "arrival_timestamp": stamp + eta*60 if status == "approaching_echo" else None,
            "rain_rate_mm_h": rate if measured or dry_supported else None,
            "rain_rate_evidence": "direct" if measured else "device_activity_zero" if dry_supported else "unknown",
            "model_precipitation_mm": amount,
            "model_valid": model["valid"] if model else None,
            "radar_local_echo": radar.get("local_echo"),
            "radar_trajectory_complete": radar.get("trajectory_complete", False)}
