"""Experimental bulk echo advection, not a precipitation guarantee."""
import math


def sample_grid(raw, geo, lat, lon, gain, offset):
    import numpy as np
    from .radar import lonlat_to_pixel
    # Regular approximate local kilometre grid, north at top.
    axis = np.arange(-100, 101, dtype=float)
    cols = [lonlat_to_pixel(geo, lon + x / (111.195 * math.cos(math.radians(lat))), lat)[0] for x in axis]
    rows = [lonlat_to_pixel(geo, lon, lat - y / 111.195)[1] for y in axis]
    c, r = np.meshgrid(np.floor(cols).astype(int), np.floor(rows).astype(int))
    valid = (c >= 0) & (c < geo["width"]) & (r >= 0) & (r < geo["height"])
    values = raw[np.clip(r, 0, geo["height"]-1), np.clip(c, 0, geo["width"]-1)]
    return np.where(valid & (values != 255), np.where(values == 0, -20, values * gain + offset), np.nan).astype(np.float32)


def motion(previous, current, minutes):
    import numpy as np
    if not 4 <= minutes <= 16 or previous.shape != current.shape:
        return None
    a = np.isfinite(previous) & (previous >= 15)
    b = np.isfinite(current) & (current >= 15)
    if min(a.sum(), b.sum()) < 50:
        return None
    # Zero-padded FFT cross-correlation; verify overlap without wraparound.
    shape = tuple(2*n for n in a.shape)
    corr = np.fft.irfft2(np.fft.rfft2(b.astype(float), s=shape, axes=(0,1)) *
                        np.conj(np.fft.rfft2(a.astype(float), s=shape, axes=(0,1))), s=shape, axes=(0,1))
    limit = min(40, math.ceil(minutes * 2))
    candidates = sorted(((float(corr[y % shape[0], x % shape[1]]), y, x)
                         for y in range(-limit, limit+1) for x in range(-limit, limit+1)
                         if math.hypot(x,y) <= limit), reverse=True)
    peak, dy, dx = candidates[0]
    score = peak / math.sqrt(float(a.sum()) * float(b.sum()))
    if score < .45 or math.hypot(dx,dy) >= limit-1:
        return None
    return {"east_kmh": dx*60/minutes, "north_kmh": -dy*60/minutes,
            "overlap": round(score,3)}


def analyze(frames):
    import numpy as np
    latest = frames[-1][1]
    yy, xx = np.indices(latest.shape)
    distance = np.hypot(xx-100, yy-100)
    echo = np.isfinite(latest) & (latest >= 15) & (distance <= 100)
    result = {"frames": len(frames), "nearest_echo_km": round(float(distance[echo].min()),1) if echo.any() else None,
              "coverage_fraction": round(float(np.isfinite(latest[distance<=100]).mean()),3),
              "motion": None, "eta_minutes": None}
    local = distance <= 3
    result["local_echo"] = bool(np.any(echo & local)) if np.isfinite(latest[local]).all() else None
    if result["local_echo"]:
        result["eta_minutes"] = 0
    result["trajectory_complete"] = False
    vectors = [v for (t,a),(u,b) in zip(frames,frames[1:]) if (v := motion(a,b,(u-t)/60))]
    if len(vectors) < 2:
        return result
    east = float(np.median([v["east_kmh"] for v in vectors]))
    north = float(np.median([v["north_kmh"] for v in vectors]))
    spread = max(math.hypot(v["east_kmh"]-east,v["north_kmh"]-north) for v in vectors)
    speed = math.hypot(east,north)
    result["motion"] = {"speed_kmh": round(speed,1), "towards_deg": round(math.degrees(math.atan2(east,north))%360,1) if speed else None,
                        "east_kmh": round(east,1), "north_kmh": round(north,1), "pairs":len(vectors), "spread_kmh":round(spread,1)}
    if spread > 20 or speed < 5 or result["coverage_fraction"] < .8:
        return result
    # Backtrace the home disc into the latest frame, assuming constant motion.
    for minute in range(0,61,5):
        cx, cy = 100-east*minute/60, 100+north*minute/60
        if not (3 <= cx <= latest.shape[1]-4 and 3 <= cy <= latest.shape[0]-4):
            break
        disc = (xx-cx)**2+(yy-cy)**2 <= 9
        if not disc.any() or not np.isfinite(latest[disc]).all():
            break
        if np.any(latest[disc]>=15):
            result["eta_minutes"] = minute
            break
    else:
        result["trajectory_complete"] = True
    return result
