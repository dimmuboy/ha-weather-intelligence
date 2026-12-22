"""Provisional comparison of counter increases, not independent storm events."""

def evaluate(samples, observations, now, start):
    scores = {k: dict(hits=0, false_alarms=0, misses=0, correct_negatives=0)
              for k in ("radar", "model", "hybrid")}
    unknown = 0
    last_end = start
    errors = []
    for row in sorted(samples.values(), key=lambda r:r.get("hybrid_prediction", {}).get("issued", 0)):
        h = row.get("hybrid_prediction")
        if not h:
            continue
        issued = h["issued"]
        end = issued+3600
        if issued < last_end or end > now:
            continue
        last_end = end
        # Require valid observations bracketing the window within five minutes.
        before = [o for o in observations if issued-300 <= o[0] <= issued]
        after = [o for o in observations if end <= o[0] <= end+300]
        if not before or not after:
            unknown += 1
            continue
        segment = [o for o in observations if before[-1][0] <= o[0] <= after[0][0]]
        if any(v is None for _,v in segment) or any(b[1]<a[1] for a,b in zip(segment,segment[1:])):
            unknown += 1
            continue
        increases = [b[0] for a,b in zip(segment,segment[1:]) if b[1]>a[1]]
        # Boundary-straddling increments cannot be assigned reliably.
        if any(b[1]>a[1] and (a[0]<issued or b[0]>end) for a,b in zip(segment,segment[1:])):
            unknown += 1
            continue
        observed = bool(increases)
        radar = row.get("radar", {}).get("nowcast", {})
        eta = radar.get("eta_minutes")
        age = h["radar_age_minutes"]
        # Radar only covers 60 minutes from frame time, not issue time.
        # A negative is not comparable across the full future hour.
        rp = True if eta is not None and eta>age else None
        mp = True if h.get("model_precipitation_mm") is not None and h["model_precipitation_mm"]>=.1 else None
        hp = True if h["status"] in ("approaching_echo","model_rain_possible") else None
        # Keep individual coverage visible; do not score abstentions as dry.
        for key,p in (("radar",rp),("model",mp),("hybrid",hp)):
            if p is not None:
                scores[key]["hits" if observed else "false_alarms"] += 1
        if h["status"]=="approaching_echo" and increases and h.get("eta_minutes") is not None:
            errors.append(abs((increases[0]-issued)/60-h["eta_minutes"]))
    for s in scores.values():
        n=s["hits"]+s["false_alarms"]
        s["positive_predictions"]=n
        s["precision"]=round(s["hits"]/n,3) if n else None
        s["misses"]=None
        s["correct_negatives"]=None
    return {"scores":scores,"unknown_observation_windows":unknown,
            "eta_mae_minutes":round(sum(errors)/len(errors),1) if errors else None,
            "eta_samples":len(errors),
            "method":"nonoverlapping 60min windows; positive predictions only; counter increments; provisional, unequal coverage"}
