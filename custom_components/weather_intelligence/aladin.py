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
