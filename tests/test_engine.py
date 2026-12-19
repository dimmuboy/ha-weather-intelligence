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
