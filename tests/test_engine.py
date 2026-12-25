import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("engine", Path(__file__).parents[1] / "custom_components/weather_intelligence/engine.py")
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

def test_freshness():
    assert engine.freshest([{"value": 2, "reported": 10}, {"value": 3, "reported": 20}], 25, 20)["value"] == 3
    assert engine.freshest([{"value": 2, "reported": 10}], 40, 20) is None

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
