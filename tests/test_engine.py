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
