import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("hybrid", Path(__file__).parents[1] / "custom_components/weather_intelligence/hybrid.py")
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

def test_latency():
    result = h.hybrid_nowcast({"eta_minutes": 15}, 1000, 1480, None, [], 3600)
    assert result["eta_minutes"] == 7
    assert result["status"] == "approaching_echo"

def test_elapsed_is_not_rain():
    result = h.hybrid_nowcast({"eta_minutes": 5}, 1000, 1480, None, [], 3600)
    assert result["status"] == "arrival_estimate_elapsed"
    assert result["eta_minutes"] is None

def test_measured_rain():
    rain = {"value": 1.2, "freshness": "direct", "reported": 1450}
    assert h.hybrid_nowcast({}, 1000, 1480, rain, [], 3600)["status"] == "measured_rain"

def test_unknown_and_stale():
    assert h.hybrid_nowcast({}, 1000, 1480, None, [], 3600)["status"] == "uncertain"
    assert h.hybrid_nowcast({}, 1000, 2300, None, [], 3600) is None
