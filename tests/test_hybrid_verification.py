import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("hv", Path(__file__).parents[1]/"custom_components/weather_intelligence/hybrid_verification.py")
hv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hv)

def samples():
    return {str(t): {"counter_checkpoint":{"time":t,"source":"counter","raw":1 if t<1600 else 2,"usable":True},
                     "hybrid_prediction":{"issued":t,"radar_age_minutes":10,"status":"model_rain_possible","model_precipitation_mm":.2}}
            for t in range(1000,4601,300)}

def test_checkpoints():
    result = hv.evaluate(samples(), [], 4600, 1000)
    assert result["eligible_windows"] == 1
    assert result["scores"]["hybrid"]["hits"] == 1

def test_missing_checkpoint():
    rows = samples()
    del rows["1600"]
    assert hv.evaluate(rows, [], 4600, 1000)["eligible_windows"] == 0


def test_rejection_reason():
    rows = samples()
    del rows["1600"]
    result = hv.evaluate(rows, [], 4600, 1000)
    assert result["rejection_reasons"]["checkpoint_gap"] >= 1
    assert result["rejected_windows"][0]["max_gap_seconds"] == 600


def boundary_samples(early=False):
    rows = samples()
    for row in rows.values():
        c = row["counter_checkpoint"]
        c["raw"] = 2 if c["time"] >= (1600 if early else 4000) else 1
        row["hybrid_prediction"]["radar_age_minutes"] = 11
    return rows

def test_boundary_already_wet():
    rows = boundary_samples(True)
    rows["4000"]["counter_checkpoint"]["raw"] = 3
    rows["4300"]["counter_checkpoint"]["raw"] = 3
    rows["4600"]["counter_checkpoint"]["raw"] = 3
    result = hv.evaluate(rows, [], 4600, 1000)
    assert result["scores"]["hybrid"]["hits"] == 1
    assert result["boundary_resolved"] == 1

def test_boundary_recorder():
    rows = boundary_samples()
    for stamp, expected in [(3900,"hits"), (3980,"false_alarms")]:
        result = hv.evaluate(rows, [(1000,1),(stamp,2)], 4600, 1000, "counter")
        assert result["scores"]["hybrid"][expected] == 1
        assert result["boundary_resolved"] == 1
