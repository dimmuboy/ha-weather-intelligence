"""Discover official ALADIN hourly GRIB files without decoding them."""
import re
from datetime import datetime, timedelta, timezone

BASE = "https://opendata.shmu.sk/meteorology/weather/nwp/aladin/sk/4.5km/"
FILE = re.compile(r'href="(al-grib_sk_(\d{3})-(\d{8})-(\d{4})-nwp-\.grb)"')
RUN = re.compile(r'href="(0000|0600|1200|1800)/"')


def catalogue(html, day, run):
    """Return unique hourly files for the requested run."""
    return {
        int(hour): f"{BASE}{day}/{run}/{name}"
        for name, hour, date, cycle in FILE.findall(html)
        if date == day and cycle == run and int(hour) <= 72
    }


async def discover(session, now=None, horizon=48):
    """Find newest run covering the requested future hourly horizon."""
    now = now or datetime.now(timezone.utc)
    for offset in range(2):
        day = (now - timedelta(days=offset)).strftime("%Y%m%d")
        async with session.get(BASE + day + "/", timeout=20) as response:
            if response.status == 404:
                continue
            response.raise_for_status()
            runs = sorted(set(RUN.findall(await response.text())), reverse=True)
        for run in runs:
            issued = datetime.strptime(day + run, "%Y%m%d%H%M").replace(tzinfo=timezone.utc)
            if issued > now:
                continue
            async with session.get(f"{BASE}{day}/{run}/", timeout=20) as response:
                if response.status == 404:
                    continue
                response.raise_for_status()
                files = catalogue(await response.text(), day, run)
            first = int((now - issued).total_seconds() // 3600) + 1
            needed = range(max(1, first), max(1, first) + horizon)
            if all(hour in files for hour in needed):
                return issued, {hour: files[hour] for hour in needed}
    return None


async def fetch_aladin(hass, previous=None):
    """Fetch a complete future run only when its identity changes."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .aladin_decoder.forecast import parse_forecast
    from dataclasses import asdict
    import asyncio
    import math
    session = async_get_clientsession(hass)
    async with asyncio.timeout(150):
        found = await discover(session)
        if found is None:
            raise ValueError("No complete ALADIN run")
        run, files = found
        if previous and previous.get("run") == run.isoformat():
            return previous
        pairs = []
        # Sequential requests avoid bursts against the public service.
        for hour, url in files.items():
            async with session.get(url, timeout=20) as response:
                response.raise_for_status()
                payload = await response.content.read(2_000_001)
                # read(n) may return a partial chunk; consume the remainder bounded.
                chunks = [payload]
                size = len(payload)
                async for chunk in response.content.iter_chunked(65536):
                    size += len(chunk)
                    if size > 2_000_000:
                        raise ValueError("Oversized GRIB file")
                    chunks.append(chunk)
                if size > 2_000_000:
                    raise ValueError("Oversized GRIB file")
                pairs.append((hour, b"".join(chunks)))
        steps = await hass.async_add_executor_job(parse_forecast, pairs, hass.config.latitude, hass.config.longitude)
        rows = []
        for step, (hour, _) in zip(steps, pairs, strict=True):
            if step.run != run or step.time != run + timedelta(hours=hour):
                raise ValueError("ALADIN run mismatch")
            row = asdict(step)
            row["time"] = step.time.isoformat()
            row["run"] = step.run.isoformat()
            if any(isinstance(v, float) and not math.isfinite(v) for v in row.values()):
                raise ValueError("Nonfinite ALADIN field")
            rows.append(row)
        return {"run": run.isoformat(), "fetched": datetime.now(timezone.utc).isoformat(), "steps": rows}
