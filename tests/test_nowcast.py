import importlib.util
from pathlib import Path
import numpy as np

spec = importlib.util.spec_from_file_location("nowcast", Path(__file__).parents[1] / "custom_components/weather_intelligence/nowcast.py")
n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(n)

def test_eastward_echo():
    frames = []
    for i in range(3):
        a = np.full((201,201), -20.)
        a[95:106, 65+i*5:76+i*5] = 30
        frames.append((i*300,a))
    result = n.analyze(frames)
    assert result["motion"]["east_kmh"] == 60
    assert result["motion"]["north_kmh"] == 0
    assert result["eta_minutes"] is not None

def test_no_echo():
    a = np.full((201,201), -20.)
    assert n.analyze([(0,a),(300,a),(600,a)])["motion"] is None
