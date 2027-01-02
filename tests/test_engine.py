import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("engine", Path(__file__).parents[1] / "custom_components/weather_intelligence/engine.py")
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

def test_freshness():
    assert engine.freshest([{"value": 2, "reported": 10}, {"value": 3, "reported": 20}], 25, 20)["value"] == 3
    assert engine.freshest([{"value": 2, "reported": 10}], 40, 20) is None


def test_hourly_rain_records_zero_from_a_live_station_with_unchanged_counter():
    reading = {
        "entity_id": "rain_a", "raw_value": 10.1, "freshness": "device_activity",
        "device_reported": 3750, "counter_streams": {"rain_a": {"resets": 0}, "rain_b": {"resets": 0}},
        "synchronized_group": ["rain_a", "rain_b"],
    }
    previous = engine.rain_hour_boundary(reading, 3780)
    current = engine.rain_hour_boundary({**reading, "device_reported": 7350}, 7380)
    assert engine.hourly_rain(previous, current) == 0
    assert engine.hourly_rain(previous, {**current, "raw": 10.2}) is None
    assert engine.hourly_rain(previous, {**current, "resets": 1}) is None
    assert engine.hourly_rain(previous, {**current, "bucket": 10800}) is None
    assert engine.hourly_rain(previous, {**current, "source": "rain_b"}) == 0
    assert engine.hourly_rain(previous, {**current, "source": "unrelated"}) is None
    assert engine.rain_hour_boundary(reading, 7380) is None
    assert engine.rain_hour_boundary({**reading, "quality": "possible_icing"}, 3780) is None


def test_hourly_rain_still_records_wet_hours_from_adjacent_direct_reports():
    previous_alpha = {"bucket": 3600, "source": "rain_a", "raw": 10.1}
    current = {"bucket": 7200, "source": "rain_a", "raw": 10.5, "freshness": "direct", "resets": 0}
    assert engine.hourly_rain(previous_alpha, current) == 0.4
    assert engine.hourly_rain(previous_alpha, {**current, "raw": 9.0}) is None

def test_units():
    assert engine.normalize(36, "km/h", "m/s") == 10
    assert engine.normalize("unavailable", "°C", "°C") is None

def test_score():
    rows = [{"source": "a", "issued": 0, "valid": 86400, "temperature": 5}]
    assert engine.temperature_scores(rows, {"86400": 3})["a"]["24"]["mae"] == 2

def test_warning_dedup_and_expiry():
    a = {"event": "Fog", "onset": "2026-01-01T00:00:00+00:00", "expires": "2026-01-02T00:00:00+00:00", "area": "District", "sources": ["a"]}
    b = {**a, "area": "", "sources": ["b"]}
    assert len(engine.merge_warnings([a,b], 0)) == 1
    assert engine.merge_warnings([a,b], 0)[0]["sources"] == ["a","b"]
    assert len(engine.merge_warnings([a,{**a,"event":"Ice"}], 0)) == 2
    assert engine.merge_warnings([a], 2000000000) == []

def test_rain_switch_and_reset():
    def row(source, value, reported):
        return {"entity_id":source,"value":value,"reported":reported}
    a, state = engine.continuous_rain(row("a", 100, 1), None)
    assert a["value"] == 0
    a, state = engine.continuous_rain(row("a", 102, 2), state)
    assert a["value"] == 2
    a, state = engine.continuous_rain(row("b", 200, 3), state)
    assert a["value"] == 2
    a, state = engine.continuous_rain(row("b", 201, 4), state)
    assert a["value"] == 3
    a, state = engine.continuous_rain(row("b", 0, 5), state)
    assert a["value"] == 3

def test_device_activity_fallback():
    row = {"value": 0, "reported": 100, "device_reported": 990}
    assert engine.select_reading([row], 1000, 60, "uv_index")["freshness"] == "device_activity"
    assert engine.select_reading([row], 1000, 60, "uv_index")["reported"] == 100
    assert engine.select_reading([row], 1000, 60, "wind_speed") is None
    assert engine.select_reading([{**row, "device_reported": 800}], 1000, 60, "humidity") is None
    assert engine.select_reading([{**row, "value": None}], 1000, 60, "humidity") is None
    assert engine.select_reading([row], 90000, 60, "humidity") is None
    fresh = {"value": 1, "reported": 980}
    assert engine.select_reading([row, fresh], 1000, 60, "humidity")["freshness"] == "direct"

def test_parameter_scores():
    rows = [{"source": "a", "issued": 0, "valid": 172800, "wind_speed": 5}]
    assert engine.parameter_scores(rows, {"172800": {"wind_speed": 3}})["a"]["wind_speed"]["48"]["mae"] == 2

def test_frost_flags():
    readings = {"temperature": {"value": 0}, "humidity": {"value": 95}, "wind_speed": {"value": 0}}
    assert engine.frost_flags(readings)["wind_speed"]["quality"] == "possible_icing"

def test_forecast_values():
    assert engine.forecast_values({"wind_speed": 36, "humidity": 90}, {"wind_speed_unit": "km/h"}) == {"wind_speed": 10, "humidity": 90}

def test_counter_streams_independent_and_restart():
    a = {"entity_id":"a","value":100,"reported":10}
    b = {"entity_id":"b","value":100,"reported":11}
    streams = engine.counter_streams([a,b], {}, 12, 60)
    streams = engine.counter_streams([{**a,"value":101,"reported":13}], streams, 14, 60)
    assert streams["a"]["raw"] == 101 and streams["b"]["raw"] == 100
    assert engine.counter_streams([a], streams, 14, 60) == streams
    streams = engine.counter_streams([{**a,"value":0,"reported":15}], streams, 16, 60)
    assert streams["a"]["resets"] == 1

def test_compaction_preserves_scores():
    rows = [{"source":"a","valid":86400,"issued":i,"temperature":i/1000} for i in (0,100,1000,5000)]
    actual = {"86400": 3}
    compact = engine.compact_forecasts(rows, 100000)
    assert len(compact) < len(rows)
    assert engine.temperature_scores(rows, actual) == engine.temperature_scores(compact, actual)

def test_heater_only_protects_wind():
    readings = {"temperature":{"value":0},"humidity":{"value":95},"wind_speed":{"value":0},"rain_total":{"value":10}}
    result = engine.frost_flags(readings, "heated", True)
    assert "quality" not in result["wind_speed"]
    assert result["rain_total"]["quality"] == "possible_icing"

def test_shared_rain_lag_and_switch():
    group = ["a","b"]
    streams = {k:{"raw":100,"reported":1,"resets":0} for k in group}
    def row(k,v,t,sync=False):
        return {"entity_id":k,"value":v,"reported":t,"synchronized_group":group if sync else None}
    _, state = engine.shared_rain(row("a",100,1,True),None,streams,group)
    result,state = engine.shared_rain(row("a",102,2),state,streams,group)
    assert result["value"] == 2
    result,state = engine.shared_rain(row("b",101,3),state,streams,group)
    assert result["value"] == 2
    result,state = engine.shared_rain(row("b",103,4),state,streams,group)
    assert result["value"] == 3

def test_precipitation_interval_and_separate_scores():
    interval = engine.precipitation_interval("shmu", 7200)
    assert interval == {"precipitation_interval_start":3600,"precipitation_interval_end":7200}
    assert engine.precipitation_interval("open_meteo",7200) == interval
    assert engine.precipitation_interval("met",7200) == {}
    rows = [{"source":"a","issued":3600,"valid":7200,"precipitation":2,**interval},
            {"source":"b","issued":3600,"valid":7200,"precipitation":2}]
    scores = engine.parameter_scores(rows, {"3600":{"precipitation":2},"7200":{"precipitation":0}})
    assert scores["a"]["precipitation_normalized"]["1"]["mae"] == 0
    assert scores["a"]["precipitation"]["1"]["mae"] == 2
    assert "precipitation_normalized" not in scores["b"]


def rain_row(source, domain, start, amount, *, issued=None, **extra):
    valid = start if domain == "met" else start + 3600
    return {"source": source, "valid": valid,
            "issued": start - 60 if issued is None else issued,
            "precipitation": amount,
            **engine.precipitation_interval(domain, valid, met_hourly=True), **extra}


def test_verified_provider_hours_and_liquid_units():
    payload = {"properties": {"timeseries": [
        {"time": "1970-01-01T02:00:00+01:00", "data": {
            "next_1_hours": {"details": {"precipitation_amount": 0}},
            "next_6_hours": {"details": {"precipitation_amount": 4}},
        }},
        {"time": "1970-01-01T02:00:00Z", "data": {
            "next_6_hours": {"details": {"precipitation_amount": 5}},
        }},
    ]}}
    assert engine.met_hourly_amounts(payload) == {3600: 0}
    assert engine.precipitation_interval("met", 3600, met_hourly=True) == {
        "precipitation_interval_start": 3600, "precipitation_interval_end": 7200}
    assert engine.precipitation_interval("pirateweather", 7200) == engine.precipitation_interval("shmu", 7200)
    assert engine.precipitation_interval("pirateweather", 7210) == {}
    pirate = [
        {"time": 7200, "liquidAccumulation": 0.3, "precipAccumulation": 6, "precipType": "mixed"},
        {"time": 10800, "precipAccumulation": 0.2, "precipType": "rain"},
        {"time": 14400, "precipAccumulation": 5, "precipType": "snow"},
        {"time": 18000, "precipIntensity": 4, "precipType": "rain"},
    ]
    assert engine.pirate_hourly_amounts(pirate, "si") == {7200: 3, 10800: 2}
    assert engine.pirate_hourly_amounts([{"time": 7200, "liquidAccumulation": 0.5}], "us") == {7200: 12.7}


def test_ensemble_aligns_all_four_and_archives_the_published_amount():
    start = 3600
    latest = {
        "met": [rain_row("met", "met", start, 8, precipitation_normalized=1),
                rain_row("met", "met", start + 3600, 20)],
        "pw": [rain_row("pw", "pirateweather", start, 2)],
        "om": [rain_row("om", "open_meteo", start, 3)],
        "shmu": [rain_row("shmu", "shmu", start, 4)],
        "unverified": [{"source": "unverified", "issued": 3540, "valid": 7200, "precipitation": 90}],
    }
    rows, diagnostics = engine.ensemble_forecasts(latest, {}, 3540, 3600)
    adaptive = next(row for row in rows if row["source"] == "ensemble_adaptive" and row["valid"] == 7200)
    assert adaptive["precipitation_normalized"] == 2.5
    assert adaptive["precipitation_interval_start"] == 3600
    assert diagnostics["precipitation"]["weights"] == dict.fromkeys(("met", "om", "pw", "shmu"), 0.25)
    assert diagnostics["precipitation"]["adaptive_mode"] == "equal"
    scores = engine.parameter_scores(rows, {"3600": {"precipitation": 2.5}})
    assert scores["ensemble_adaptive"]["precipitation_normalized"]["1"]["mae"] == 0
    assert scores["ensemble_adaptive"]["precipitation_normalized"]["1"]["miss_rate"] == 0
    assert "precipitation" in adaptive  # Legacy same-timestamp ensemble retains its own series.


def test_rain_weights_train_on_common_hours_and_penalize_misses_and_false_alarms():
    wet, dry = range(5), range(5, 25)
    perfect = {i: (0.25, 0.25) for i in wet} | {i: (0, 0) for i in dry}
    misses = {i: (0, actual) for i, (_, actual) in perfect.items()}
    false_alarms = {i: (0.25, actual) for i, (_, actual) in perfect.items()}
    samples = {
        "perfect": perfect | {100: (100, 1)},
        "misses": misses,
        "false_alarms": false_alarms,
    }
    names = tuple(samples)
    weights, info = engine.precipitation_weights(names, samples)
    assert info["trained"]
    assert (info["common_samples"], info["wet_samples"], info["dry_samples"]) == (25, 5, 20)
    assert info["provider_metrics"]["perfect"]["wet_mae_mm"] == 0
    assert info["provider_metrics"]["misses"]["miss_rate"] == 1
    assert info["provider_metrics"]["false_alarms"]["false_alarm_rate"] == 1
    assert weights["perfect"] > weights["misses"] and weights["perfect"] > weights["false_alarms"]
    start = 3600
    latest = {name: [rain_row(name, "shmu", start, amount)]
              for name, amount in zip(names, (4, 0, 0))}
    rows, diagnostics = engine.ensemble_forecasts(latest, {}, 3540, 3600, {1: samples})
    scores = {row["source"]: row["precipitation_normalized"] for row in rows
              if "precipitation_normalized" in row}
    assert scores["ensemble_adaptive"] == scores["ensemble_weighted"] == round(4 * weights["perfect"], 2)
    assert scores["ensemble_equal"] == 1.33
    assert diagnostics["precipitation"]["adaptive_mode"] == "weighted"


def test_rain_weights_fall_back_with_disjoint_or_only_dry_training_hours():
    first = {i: (0, 0) for i in range(25)}
    second = {i: (0, 0) for i in range(25, 50)}
    for samples, count in (({"a": first, "b": second}, 0), ({"a": first, "b": first}, 25)):
        weights, info = engine.precipitation_weights(("a", "b"), samples)
        assert weights == {"a": 0.5, "b": 0.5}
        assert info["common_samples"] == count
        assert not info["trained"]


def test_normalized_and_legacy_scores_and_training_survive_compaction():
    start = 18 * 3600
    rows = [
        rain_row(source, domain, start, amount, issued=start + offset)
        for source, domain in (("met", "met"), ("pw", "pirateweather"))
        for amount, offset in ((1.5, -1500), (1, -60), (0, 20), (3, 600))
    ]
    observations = {str(start): {"precipitation": 1}}
    training = engine.precipitation_verification_samples(rows, observations, training=True)
    assert training == {1: {"met": {start: (1, 1)}, "pw": {start: (1, 1)}}}
    compact = engine.compact_forecasts(rows, start + 4 * 3600)
    assert len(compact) < len(rows)
    assert engine.parameter_scores(compact, observations) == engine.parameter_scores(rows, observations)
    assert engine.precipitation_verification_samples(compact, observations, training=True) == training


def test_rain_training_and_ensemble_scoring_exclude_forecasts_issued_during_the_target_hour():
    start = 3600
    latest = {"pw": [rain_row("pw", "pirateweather", start, 0.5, issued=start + 100)]}
    rows, _ = engine.ensemble_forecasts(latest, {}, start + 100, 3600)
    observations = {str(start): {"precipitation": 0.5}}
    assert engine.precipitation_verification_samples(latest["pw"], observations, training=True) == {}
    assert engine.parameter_scores(rows, observations) == {}
