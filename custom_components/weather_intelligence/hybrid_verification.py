"""Checkpoint-based provisional verification of nonoverlapping windows."""

from bisect import bisect_left, bisect_right
from collections import Counter

def evaluate(samples, observations, now, start, entity=None):
    scores = {k: dict(hits=0, false_alarms=0, misses=None, correct_negatives=None)
              for k in ("radar", "model", "hybrid")}
    checkpoints = sorted((r["counter_checkpoint"] for r in samples.values()
                          if r.get("counter_checkpoint")), key=lambda c:c["time"])
    times = [c["time"] for c in checkpoints]
    unknown = eligible = 0
    reasons = {}
    rejected = []
    def reject(reason, issued, segment):
        reasons[reason] = reasons.get(reason, 0) + 1
        rejected.append({"issued": issued, "reason": reason,
                         "checkpoints": len(segment),
                         "sources": sorted({str(c.get("source")) for c in segment}),
                         "unusable": sum(not c.get("usable") for c in segment),
                         "max_gap_seconds": round(max((b["time"]-a["time"] for a,b in zip(segment,segment[1:])), default=0),1)})
    last_end = start
    errors = []
    boundary_resolved = 0
    skipped_legacy = 0
    for row in sorted(samples.values(), key=lambda r:r.get("hybrid_prediction", {}).get("issued", 0)):
        h = row.get("hybrid_prediction")
        if not h:
            continue
        issued = h["issued"]
        # Shared maximum horizon: radar frame + 60 minutes.
        end = issued + (60-h["radar_age_minutes"])*60
        if issued < last_end or end+420 > now:
            continue
        if not row.get("counter_checkpoint"):
            skipped_legacy += 1
            continue
        segment = checkpoints[bisect_left(times, issued):bisect_right(times, end+420)]
        if not segment or segment[0]["time"] != issued:
            reject("missing_start_checkpoint", issued, segment)
            unknown += 1
            continue
        stop = next((i for i,c in enumerate(segment) if c["time"] >= end), None)
        if stop is None:
            reject("missing_end_checkpoint", issued, segment)
            unknown += 1
            continue
        segment = segment[:stop+1]
        source = segment[0]["source"]
        group = segment[0].get("synchronized_group")
        same_group = bool(group and all(c.get("synchronized_group")==group for c in segment))
        if not source or any(not c["usable"] or (c["source"] != source and not same_group) or c["raw"] is None for c in segment):
            reject("missing_counter" if not source or any(c["raw"] is None for c in segment) else "source_changed" if any(c["source"] != source for c in segment) else next((c["rejection_reason"] for c in segment if not c["usable"] and c.get("rejection_reason")), "unusable_counter"), issued, segment)
            unknown += 1
            continue
        if any(b["time"]-a["time"]>420 or b["raw"]<a["raw"] for a,b in zip(segment,segment[1:])):
            reject("checkpoint_gap" if any(b["time"]-a["time"]>420 for a,b in zip(segment,segment[1:])) else "counter_reset", issued, segment)
            unknown += 1
            continue
        if same_group and any(c["source"] != source for c in segment):
            source = None  # no single transport history can resolve boundaries or ETA
        if entity == source and (any(v is None for t,v in observations if issued <= t <= end)
                or any(b[1] is not None and a[1] is not None and b[1]<a[1] for a,b in zip(observations,observations[1:]) if issued <= b[0] <= end)):
            invalid = any(v is None for t,v in observations if issued <= t <= end)
            reject("recorder_unavailable" if invalid else "recorder_counter_decrease", issued, segment)
            unknown += 1
            continue
        observed = segment[-1]["raw"] > segment[0]["raw"]
        if segment[-1]["raw"] > segment[-2]["raw"] and segment[-1]["time"] > end:
            # Earlier in-window increments already establish a positive outcome.
            observed = segment[-2]["raw"] > segment[0]["raw"]
            if not observed:
                # Resolve only with the same counter and matching endpoint values.
                left, right = segment[-2:]
                history = [(t,v) for t,v in observations if left["time"] < t <= right["time"]]
                baseline = [v for t,v in observations if t <= left["time"]]
                if (entity != source or not baseline or baseline[-1] != left["raw"]
                        or not history or history[-1][1] != right["raw"]
                        or any(v is None for t,v in history)
                        or any(b<a for a,b in zip([left["raw"]]+[v for t,v in history],
                                                   [v for t,v in history]))):
                    reject("boundary_increment", issued, segment)
                    unknown += 1
                    continue
                observed = any(t <= end and v > left["raw"] for t,v in history)
            boundary_resolved += 1
        last_end = end
        eligible += 1
        radar = row.get("radar", {}).get("nowcast", {})
        eta = radar.get("eta_minutes")
        age = h["radar_age_minutes"]
        rp = True if eta is not None and eta>age else None
        # Model interval semantics remain unverified; score as context signal only.
        mp = True if h.get("model_precipitation_mm") is not None and h["model_precipitation_mm"]>=.1 else None
        hp = True if h["status"] in ("approaching_echo","model_rain_possible") else None
        for key,p in (("radar",rp),("model",mp),("hybrid",hp)):
            if p is not None:
                scores[key]["hits" if observed else "false_alarms"] += 1
        # ETA is only scored after a preceding 30-minute unchanged counter,
        # with recent checkpoints and a recorded increase on the same transport.
        prior = checkpoints[bisect_left(times, issued-2100):bisect_right(times, issued)]
        if (hp and h["status"]=="approaching_echo" and observed and entity==source
                and h.get("eta_minutes") is not None and prior
                and prior[0]["time"] <= issued-1800
                and all(c["usable"] and c["source"]==source and c["raw"]==segment[0]["raw"] for c in prior)
                and all(b["time"]-a["time"]<=420 for a,b in zip(prior,prior[1:]))):
            prev = None
            for t,v in observations:
                if v is not None and prev is not None and v>prev and issued<t<=end:
                    errors.append(abs((t-issued)/60-h["eta_minutes"]))
                    break
                prev = v
    for s in scores.values():
        n=s["hits"]+s["false_alarms"]
        s["positive_predictions"]=n
        s["precision"]=round(s["hits"]/n,3) if n else None
    return {"scores":scores,"eligible_windows":eligible,"unknown_observation_windows":unknown,
            "boundary_resolved": boundary_resolved, "skipped_legacy": skipped_legacy,
            "rejection_reasons": reasons, "rejected_windows": rejected[-12:],
            "checkpoint_rejection_reasons": dict(Counter(c.get("rejection_reason") or "legacy_unknown" for c in checkpoints if start <= c["time"] <= now and not c.get("usable"))),
            "checkpoint_count": sum(start <= c["time"] <= now for c in checkpoints),
            "usable_checkpoint_count": sum(start <= c["time"] <= now and bool(c.get("usable")) for c in checkpoints),
            "eta_mae_minutes":round(sum(errors)/len(errors),1) if errors else None,
            "eta_samples":len(errors),
            "method":"nonoverlapping radar-valid windows; device activity checkpoints; provisional positive signals only"}
