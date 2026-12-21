"""Fetch only newly published SHMU radar composites."""
import asyncio
import re
from datetime import datetime, timezone
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .radar import decode_zmax

BASE = "https://opendata.shmu.sk/meteorology/weather/radar/composite/skcomp/zmax/"
DAY = re.compile(r'href=["\'](\d{8})/["\']')
FRAME = re.compile(r'href=["\'](T_PA[A-Z]V22_C_LZIB_(\d{14})\.hdf)["\']')


async def _get(session, url, limit):
    async with session.get(url, allow_redirects=False) as response:
        response.raise_for_status()
        if response.status != 200:
            raise ValueError("Unexpected SHMU HTTP status")
        body = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            body.extend(chunk)
            if len(body) > limit:
                raise ValueError("SHMU response exceeds size limit")
        return bytes(body)


async def fetch_radar(hass, previous):
    session = async_get_clientsession(hass)
    async with asyncio.timeout(25):
        listing = (await _get(session, BASE, 2_000_000)).decode("utf-8")
        days = sorted(set(DAY.findall(listing)), reverse=True)[:2]
        for day in days:
            listing = (await _get(session, BASE + day + "/", 2_000_000)).decode("utf-8")
            frames = sorted(set(FRAME.findall(listing)), key=lambda f: f[1])
            if not frames:
                continue
            name, stamp = frames[-1]
            if previous and previous.get("file") == name:
                return previous
            payload = await _get(session, BASE + day + "/" + name, 5_000_000)
            result = await hass.async_add_executor_job(
                decode_zmax, payload, hass.config.latitude, hass.config.longitude)
            age = (datetime.now(timezone.utc) - result["timestamp"]).total_seconds()
            if not -60 <= age <= 1800:
                raise ValueError("Radar frame is stale or in the future")
            result["timestamp"] = result["timestamp"].isoformat()
            result["file"] = name
            return result
        raise ValueError("No SHMU radar frames found")
