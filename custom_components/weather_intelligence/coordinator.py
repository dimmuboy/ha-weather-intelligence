import logging
import asyncio
import json
from time import perf_counter, process_time
from datetime import timedelta
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from .const import DOMAIN, PARAMETERS
from .radar_client import fetch_radar
from .nowcast import analyze
from .hybrid import hybrid_nowcast
from .verification import verify
from .engine import (
    compact_forecasts, counter_streams, ensemble_forecasts, met_hourly_amounts,
    pirate_hourly_amounts, precipitation_interval, precipitation_verification_samples, rain_hour_boundary, shared_rain,
)
from .engine import number, normalize, select_reading, merge_warnings, temperature_scores, continuous_rain, frost_flags, forecast_values, parameter_scores, hourly_rain

_LOGGER = logging.getLogger(__name__)

class WeatherCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        self.options = {**entry.data, **entry.options}
        super().__init__(hass, _LOGGER, name=DOMAIN,
                         update_interval=timedelta(minutes=1))
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.archive = {"forecasts": [], "observations": {}}
        self.last_fetch = {}
        self.latest_forecasts = {}
        self.ensemble_rows = []
        self.ensemble_diagnostics = {}
        self.scores = {}
        self.parameter_scores = {}
        self.precipitation_samples = {}
        self.last_score = 0
        self.provider_status = {}
        self._unsub = None
        self.performance = {}
        self.event_count = 0
        self.event_seconds = 0.0
        self.last_metrics = 0
        self.cycle_samples = []
        self.event_max_ms = 0.0
        self.last_prune = 0
        self.radar_history = {}
        self.raw_radar = None
        self.radar_frames = []
        self.verification = {}
        self.last_verification = 0
        self.radar_last_attempt = 0
        self.radar_error = None
        self.radar_fetch_ms = 0
        self.archive_dirty = False
        self.archive_bytes = 0
        self.last_size_rows = -1

    async def async_load(self):
        saved = await self.store.async_load()
        if saved:
            self.archive = saved

    def _provider_hourly_amounts(self, domain, config_entry):
        """Use cached source data where the HA forecast loses precipitation metadata."""
        if config_entry is None:
            return {}
        if domain == "met":
            coordinator = getattr(config_entry, "runtime_data", None)
            weather = getattr(coordinator, "data", None)
            client = getattr(weather, "_weather_data", None)
            return met_hourly_amounts(getattr(client, "data", None))
        if domain == "pirateweather":
            entry_data = self.hass.data.get(domain, {}).get(config_entry.entry_id, {})
            coordinator = entry_data.get("weather_coordinator")
            forecast = getattr(coordinator, "data", None)
            hourly = getattr(forecast, "hourly", None)
            block = hourly() if callable(hourly) else None
            rows = (getattr(row, "d", None) for row in (getattr(block, "data", None) or ()))
            return pirate_hourly_amounts(rows, getattr(coordinator, "requested_units", None))
        return {}

    def readings(self, now):
        result = {}
        registry = er.async_get(self.hass)
        # Activity is scoped to the same registered device, not another transport
        # or a model. Only configured physical measurement candidates are used.
        device_activity = {}
        devices = {}
        shared_devices = set(self.options.get("shared_station_devices", []))
        physical_activity = 0
        for entity_id in {e for k in PARAMETERS for e in self.options.get(k, [])}:
            entry = registry.async_get(entity_id)
            state = self.hass.states.get(entity_id)
            if not entry or not entry.device_id or not state:
                continue
            devices[entity_id] = entry.device_id
            if state.state not in ("unknown", "unavailable"):
                device_activity[entry.device_id] = max(
                    device_activity.get(entry.device_id, 0),
                    state.last_reported.timestamp())
        physical_activity = max((device_activity.get(d, 0) for d in shared_devices), default=0)
        for key, (_, unit) in PARAMETERS.items():
            items = []
            for entity_id in self.options.get(key, []):
                state = self.hass.states.get(entity_id)
                if state is None:
                    continue
                value = normalize(state.state, state.attributes.get("unit_of_measurement"), unit)
                if value is not None and ((key == "humidity" and not 0 <= value <= 100)
                    or (key in ("wind_speed", "gust_speed", "rain_total", "rain_rate", "illuminance", "uv_index") and value < 0)
                    or (key in ("temperature", "dew_point") and not -90 <= value <= 70)):
                    value = None
                items.append({"entity_id": entity_id, "value": value,
                              "reported": state.last_reported.timestamp(),
                              "device_reported": device_activity.get(devices.get(entity_id)),
                              "physical_group": sorted(shared_devices) if devices.get(entity_id) in shared_devices else None,
                              "physical_reported": physical_activity if devices.get(entity_id) in shared_devices else None})
            chosen = select_reading(items, now, self.options["max_age_minutes"] * 60, key)
            if key == "rain_total":
                old_streams = self.archive.get("rain_counter_streams", {})
                streams = counter_streams(items, old_streams, now, self.options["max_age_minutes"] * 60)
                if streams != old_streams:
                    self.archive["rain_counter_streams"] = streams
                    self.archive_dirty = True
            if key == "rain_total" and chosen:
                previous = self.archive.get("rain_baseline") or {}
                # Prefer continuity while the previous counter is directly fresh.
                # Other measurements retain normal freshest-source selection.
                active = select_reading([i for i in items if i["entity_id"] == previous.get("source")], now, self.options["max_age_minutes"] * 60, key)
                if active and active["freshness"] == "direct":
                    chosen = active
            if key == "rain_total" and chosen:
                shared = set(self.options.get("shared_rain_counters", []))
                peers = [i for i in items if i["entity_id"] in shared and i["value"] is not None]
                if chosen["entity_id"] in shared and len(peers)==len(shared) and len(peers)>=2 and all(0<=now-(i.get("device_reported") or 0)<=300 for i in peers) and len({i["value"] for i in peers})==1:
                    chosen = {**chosen, "synchronized_group": sorted(shared)}
            if key == "uv_index" and chosen is None:
                fallback = []
                for eid in self.options.get("uv_fallback", []):
                    state = self.hass.states.get(eid)
                    value = number(state.state) if state else None
                    if value is not None and value >= 0:
                        fallback.append({"entity_id": eid, "value": value, "reported": state.last_reported.timestamp()})
                chosen = select_reading(fallback, now, self.options["max_age_minutes"]*60, key)
                if chosen:
                    chosen = {**chosen, "freshness": "modeled", "quality": "modeled_uv"}
            result[key] = chosen
        previous = self.archive.get("rain_baseline")
        result["rain_total"], self.archive["rain_baseline"] = shared_rain(result["rain_total"], previous, self.archive.get("rain_counter_streams", {}), self.options.get("shared_rain_counters", []))
        if self.archive["rain_baseline"] != previous:
            self.archive_dirty = True
        return frost_flags(result, self.options.get("frost_mode", "automatic"),
                           self.hass.states.is_state(self.options["heater_entity"], "on")
                           if self.options.get("heater_entity") else self.options.get("frost_mode") == "heated")

    def environmental(self, now):
        radar = {}
        for entity_id in self.options.get("radar", []):
            state = self.hass.states.get(entity_id)
            if not state or state.state in ("unknown", "unavailable"):
                continue
            stamp = dt_util.parse_datetime(state.state)
            dbz = number(state.attributes.get("max_dbz"))
            if stamp and stamp.tzinfo and dbz is not None:
                age = now - stamp.timestamp()
                if 0 <= age <= 1800:
                    history = self.radar_history.setdefault(entity_id, [])
                    if not history or stamp.timestamp() > history[-1][0]:
                        history.append((stamp.timestamp(), dbz))
                    history[:] = [item for item in history if item[0] >= now - 3600][-12:]
                    radar[entity_id] = {"max_dbz": dbz, "timestamp": state.state,
                        "regional_dbz_change": round(dbz - history[0][1], 1) if len(history) > 1 else None,
                        "trend_minutes": round((history[-1][0] - history[0][0]) / 60, 1) if history else 0,
                        "bbox": {k: state.attributes.get(k) for k in
                                 ("bbox_south", "bbox_west", "bbox_north", "bbox_east")}}
        if self.raw_radar:
            stamp = dt_util.parse_datetime(self.raw_radar['timestamp'])
            if stamp and 0 <= now - stamp.timestamp() <= 1800:
                radar['shmu_zmax'] = {**self.raw_radar, 'fetch_error': self.radar_error}
        if 'shmu_zmax' in radar:
            radar['shmu_zmax']['verification'] = self.verification
        lightning = {}
        for entity_id in self.options.get("lightning", []):
            state = self.hass.states.get(entity_id)
            if not state:
                continue
            value = number(state.state)
            if value is not None:
                lightning[entity_id] = {"value": value,
                    "unit": state.attributes.get("unit_of_measurement"),
                    "reported": state.last_reported.isoformat()}
        result = {"radar": radar, "lightning": lightning}
        for key in ("air_quality", "modeled_uv"):
            sources = {}
            for entity_id in self.options.get(key, []):
                state = self.hass.states.get(entity_id)
                if state and state.state not in ("unknown", "unavailable"):
                    sources[entity_id] = {"value": state.state, "unit": state.attributes.get("unit_of_measurement"), "reported": state.last_reported.isoformat()}
            result[key] = sources
        return result

    def warnings(self, now):
        items = []
        for entity_id in self.options.get("warnings", []):
            state = self.hass.states.get(entity_id)
            if state is None or state.state != "on":
                continue
            attrs = dict(state.attributes)
            rows = attrs.get("warnings", [attrs])
            if not isinstance(rows, (list, tuple)):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = {k: row.get(k) for k in ("event", "severity", "headline", "description", "onset", "expires", "awareness_type", "awareness_level")}
                item["area"] = ", ".join(sorted(row.get("areas") or [])) if isinstance(row.get("areas"), list) else str(row.get("area") or "")
                item["event"] = item["event"] or attrs.get("friendly_name") or entity_id
                item["sources"] = [entity_id]
                items.append(item)
        return merge_warnings(items, now)

    @callback
    def start_listeners(self):
        ids = list({e for k in (*PARAMETERS, "warnings") for e in self.options.get(k, [])})
        if ids:
            self._unsub = async_track_state_change_event(self.hass, ids, self._changed)

    @callback
    def _changed(self, event):
        if self.data is None:
            return
        started = perf_counter()
        now = dt_util.utcnow().timestamp()
        # Avoid resetting the coordinator refresh timer on frequent sensor events.
        self.data = {**self.data, "readings": self.readings(now), "warnings": self.warnings(now)}
        self.async_update_listeners()
        self.event_count += 1
        elapsed = perf_counter() - started
        self.event_seconds += elapsed
        self.event_max_ms = max(self.event_max_ms, elapsed * 1000)

    @callback
    def stop_listeners(self):
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def _async_update_data(self):
        started = perf_counter()
        cpu_started = process_time()
        now = dt_util.utcnow().timestamp()
        readings = self.readings(now)
        bucket = str(int(now // 3600) * 3600)
        if readings["temperature"]:
            # One observation close to the start of each hour; do not overwrite.
            if now % 3600 < 300:
                if bucket not in self.archive["observations"]:
                    self.archive["observations"][bucket] = readings["temperature"]["value"]
                    self.archive_dirty = True
        if now % 3600 < 300:
            observed = {k: readings[k]["value"] for k in ("temperature", "humidity", "wind_speed", "gust_speed")
                        if readings.get(k) and readings[k].get("freshness") == "direct"
                        and not readings[k].get("quality")}
            if observed:
                target = self.archive.setdefault("parameter_observations", {}).setdefault(bucket, {})
                for key, value in observed.items():
                    if key not in target:
                        target[key] = value
                        self.archive_dirty = True
        rain = readings.get("rain_total")
        if now % 3600 < 300:
            # Give a directly reported counter most of the boundary window before using device activity.
            boundary = rain_hour_boundary(rain, now) if now % 3600 >= 180 or (rain or {}).get("freshness") == "direct" else None
            previous = self.archive.get("rain_hour_boundary")
            if boundary and (not previous or previous["bucket"] < boundary["bucket"]):
                amount = hourly_rain(previous, boundary)
                if amount is not None:
                    self.archive.setdefault("parameter_observations", {}).setdefault(str(previous["bucket"]), {})["precipitation"] = amount
                self.archive["rain_hour_status"] = {
                    "boundary": boundary["bucket"], "freshness": boundary["freshness"], "hourly_mm": amount,
                    "status": "recorded" if amount is not None else "no_compatible_previous_boundary",
                }
                self.archive["rain_hour_boundary"] = boundary
                self.archive_dirty = True
            elif now % 3600 >= 240 and (previous or {}).get("bucket") != int(bucket):
                status = {"boundary": int(bucket), "status": (rain or {}).get("quality") or "counter_unavailable_or_stale"}
                if self.archive.get("rain_hour_status") != status:
                    self.archive["rain_hour_status"] = status
                    self.archive_dirty = True
        if self.options.get('radar') and now - self.radar_last_attempt >= 300:
            self.radar_last_attempt = now
            radar_started = perf_counter()
            try:
                frame = await fetch_radar(self.hass, self.raw_radar)
                if frame is not None:
                    grid = frame.pop('_grid')
                    stamp = dt_util.parse_datetime(frame['timestamp']).timestamp()
                    if not self.radar_frames or stamp > self.radar_frames[-1][0]:
                        self.radar_frames = [(t,g) for t,g in self.radar_frames if t >= stamp-2400][-5:] + [(stamp,grid)]
                        frame['nowcast'] = await self.hass.async_add_executor_job(analyze, list(self.radar_frames))
                        self.raw_radar = frame
                        rows = self.archive.setdefault('radar_samples', {})
                        rows[str(int(stamp))] = {'radar': dict(frame), 'observed_at': now,
                            'rain_rate': readings.get('rain_rate'), 'rain_total': readings.get('rain_total'),
                            'temperature': readings.get('temperature'),
                            'lightning': self.environmental(now)['lightning']}
                        self.archive['radar_samples'] = {k:v for k,v in rows.items() if int(k) >= now-self.options['retention_days']*86400}
                        self.archive_dirty = True
                self.radar_error = None
            except Exception as err:
                self.radar_error = type(err).__name__
                _LOGGER.debug('SHMU raw radar fetch failed', exc_info=True)
            self.radar_fetch_ms = (perf_counter() - radar_started) * 1000
        if self.options.get('radar') and now-self.last_verification >= 900:
            self.last_verification = now
            try:
                self.verification = await verify(self.hass, self.archive.get('radar_samples', {}), self.options.get('rain_total', []), now)
            except Exception as err:
                self.verification = {'status': 'error', 'error': type(err).__name__}
                _LOGGER.debug('Radar verification failed', exc_info=True)
        previous_fetch = dict(self.last_fetch)
        fetch_started = perf_counter()
        for entity_id in self.options["providers"]:
            if now - self.last_fetch.get(entity_id, 0) >= self.options["forecast_interval"] * 60:
                state = self.hass.states.get(entity_id)
                if state is None or state.state in ("unknown", "unavailable"):
                    self.provider_status[entity_id] = {
                        **self.provider_status.get(entity_id, {}), "error": "provider_not_ready"}
                    continue
                try:
                    async with asyncio.timeout(20):
                        response = await self.hass.services.async_call(
                            "weather", "get_forecasts", {"type": "hourly", "entity_id": entity_id},
                            blocking=True, return_response=True)
                    state = self.hass.states.get(entity_id)
                    registry_entry = er.async_get(self.hass).async_get(entity_id)
                    config_entry = self.hass.config_entries.async_get_entry(registry_entry.config_entry_id) if registry_entry and registry_entry.config_entry_id else None
                    domain = config_entry.domain if config_entry else getattr(registry_entry, "platform", None)
                    amounts = self._provider_hourly_amounts(domain, config_entry)
                    normalized_count = 0
                    count = 0
                    latest = []
                    issued = dt_util.utcnow().timestamp()
                    for row in (response or {}).get(entity_id, {}).get("forecast", []):
                        valid = dt_util.parse_datetime(row.get("datetime", ""))
                        values = forecast_values(row, state.attributes if state else {})
                        if valid and valid.tzinfo and 0 < valid.timestamp()-issued <= 48*3600:
                            stamp = valid.timestamp()
                            amount = (amounts.get(stamp) if domain in ("met", "pirateweather")
                                      else values.get("precipitation"))
                            interval = precipitation_interval(domain, stamp, met_hourly=amount is not None)
                            if not values and (amount is None or not interval):
                                continue
                            sample = {"source": entity_id, "issued": issued, "valid": stamp, **values}
                            if amount is not None and interval:
                                sample.update(interval, precipitation_normalized=amount)
                                normalized_count += 1
                            self.archive["forecasts"].append(sample)
                            latest.append({**sample, "condition": row.get("condition")})
                            count += 1
                            self.archive_dirty = True
                    if not count:
                        raise ValueError("No usable future forecast samples")
                    self.provider_status[entity_id] = {
                        "samples": count, "fetched": issued, "integration": domain,
                        "normalized_precipitation_samples": normalized_count,
                    }
                    self.last_fetch[entity_id] = issued
                    self.latest_forecasts[entity_id] = latest
                except Exception:
                    self.provider_status[entity_id] = {**self.provider_status.get(entity_id, {}), "error": "forecast_unavailable"}
                    _LOGGER.warning("Unable to retrieve forecast for %s", entity_id, exc_info=True)
        fetch_ms = (perf_counter() - fetch_started) * 1000
        if previous_fetch != self.last_fetch:
            issued = dt_util.utcnow().timestamp()
            rows, diagnostics = await self.hass.async_add_executor_job(
                ensemble_forecasts, dict(self.latest_forecasts), dict(self.parameter_scores),
                issued, max(3600, self.options["forecast_interval"]*120), self.precipitation_samples)
            self.ensemble_rows = rows
            self.ensemble_diagnostics = diagnostics
            self.archive["forecasts"].extend(rows)
            self.archive_dirty |= bool(rows)
        if self.raw_radar:
            stamp = dt_util.parse_datetime(self.raw_radar["timestamp"]).timestamp()
            issued = dt_util.utcnow().timestamp()
            hybrid = hybrid_nowcast(self.raw_radar["nowcast"], stamp, issued,
                self.readings(issued).get("rain_rate"), self.ensemble_rows,
                max(3600, self.options["forecast_interval"]*120), self.latest_forecasts.values())
            self.raw_radar["hybrid"] = hybrid
            sample = self.archive.get("radar_samples", {}).get(str(int(stamp)))
            if sample is not None and hybrid is not None and "hybrid_prediction" not in sample:
                sample["hybrid_prediction"] = dict(hybrid)
                counter = self.readings(issued).get("rain_total") or {}
                reason = ("counter_unavailable" if counter.get("raw_value") is None else
                          counter.get("quality") or ("stale_counter" if counter.get("freshness") not in ("direct", "device_activity") else
                          "device_inactive" if not 0 <= issued-(counter.get("device_reported") or counter.get("reported", 0)) <= 300 else None))
                sample["counter_checkpoint"] = {"time": issued, "source": counter.get("entity_id"),
                    "raw": counter.get("raw_value"), "reported": counter.get("reported"),
                    "synchronized_group": counter.get("synchronized_group"),
                    "rejection_reason": reason,
                    "usable": bool(counter.get("freshness") in ("direct", "device_activity") and not counter.get("quality")
                                   and counter.get("raw_value") is not None
                                   and 0 <= issued-(counter.get("device_reported") or counter.get("reported", 0)) <= 300)}
                self.archive_dirty = True
        if now - self.last_prune >= 3600:
            before = (len(self.archive["forecasts"]), len(self.archive["observations"]), len(self.archive.get("parameter_observations", {})))
            cutoff = now - self.options["retention_days"] * 86400
            self.archive["forecasts"] = [r for r in self.archive["forecasts"] if r["issued"] >= cutoff]
            original = self.archive["forecasts"]
            compacted = await self.hass.async_add_executor_job(compact_forecasts, list(original), now)
            self.archive["forecasts"] = compacted + original[len(original):]
            self.archive["observations"] = {k:v for k,v in self.archive["observations"].items() if int(k)>=cutoff}
            self.archive["parameter_observations"] = {k:v for k,v in self.archive.get("parameter_observations", {}).items() if int(k)>=cutoff}
            self.last_prune = now
            after = (len(self.archive["forecasts"]), len(self.archive["observations"]), len(self.archive["parameter_observations"]))
            self.archive_dirty |= before != after
        if self.archive_dirty:
            self.store.async_delay_save(lambda: self.archive, 10)
            self.archive_dirty = False
        score_started = perf_counter()
        if now - self.last_score >= 3600:
            self.scores = await self.hass.async_add_executor_job(temperature_scores, [r for r in self.archive["forecasts"] if "temperature" in r], dict(self.archive["observations"]))
            forecasts = list(self.archive["forecasts"])
            observations = dict(self.archive.get("parameter_observations", {}))
            self.parameter_scores = await self.hass.async_add_executor_job(parameter_scores, forecasts, observations)
            self.precipitation_samples = await self.hass.async_add_executor_job(
                lambda: precipitation_verification_samples(forecasts, observations, training=True))
            self.last_score = now
        score_ms = (perf_counter()-score_started)*1000
        if now - self.last_metrics >= 300:
            snapshot = {**self.archive, "forecasts": list(self.archive["forecasts"]), "observations": dict(self.archive["observations"]), "parameter_observations": dict(self.archive.get("parameter_observations", {}))}
            if len(snapshot["forecasts"]) != self.last_size_rows:
                self.archive_bytes = await self.hass.async_add_executor_job(lambda: len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8")))
                self.last_size_rows = len(snapshot["forecasts"])
            cycle_ms = (perf_counter()-started)*1000
            self.cycle_samples.append(cycle_ms)
            self.performance = {"cycle_ms": round(cycle_ms, 2),
                "process_cpu_ms_during_cycle": round((process_time()-cpu_started)*1000, 2),
                "cycle_mean_ms": round(sum(self.cycle_samples)/len(self.cycle_samples), 2),
                "cycle_max_ms": round(max(self.cycle_samples), 2),
                "event_max_ms": round(self.event_max_ms, 2),
                "archive_json_bytes_estimate": self.archive_bytes,
                "radar_fetch_ms": round(self.radar_fetch_ms, 2),
                "radar_error": self.radar_error,
                "radar_frames": len(self.radar_frames),
                "radar_archive_samples": len(self.archive.get("radar_samples", {})),
                "fetch_ms": round(fetch_ms, 2), "score_ms": round(score_ms, 2),
                "event_count": self.event_count, "event_processing_ms": round(self.event_seconds*1000, 2),
                "forecast_rows": len(self.archive["forecasts"]), "observation_rows": len(self.archive["observations"]),
                "sampled_at": now}
            self.last_metrics = now
            self.event_count = 0
            self.event_seconds = 0.0
            self.event_max_ms = 0.0
            self.cycle_samples.clear()
        else:
            self.cycle_samples.append((perf_counter()-started)*1000)
        return {"performance": self.performance, "readings": self.readings(dt_util.utcnow().timestamp()), "warnings": self.warnings(now),
                "environmental": self.environmental(now), "scores": self.scores, "parameter_scores": self.parameter_scores, "provider_status": dict(self.provider_status)}
