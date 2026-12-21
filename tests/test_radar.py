"""Regression checks from SHMU ZMAX composite of 2026-12-21 21:35 UTC."""
import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location(
    "weather_intelligence_radar",
    Path(__file__).parents[1] / "custom_components/weather_intelligence/radar.py",
)
radar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(radar)

# Literal ODIM metadata from user's real composite. No binary fixture needed.
WHERE = {
    "UL_lat": 50.7, "UL_lon": 13.6,
    "UR_lat": 50.7, "UR_lon": 23.804495372410756,
    "LL_lat": 46.04688049237037, "LL_lon": 13.6,
    "LR_lat": 46.05, "LR_lon": 23.8,
    "projdef": b"+proj=merc +lon_0=18.7 +lat_0=0 +lon_ts=0 +lat_ts=48.43 +ellps=sphere",
    "xsize": 2270, "ysize": 1560,
    "xscale": 331.63612334801763, "yscale": 482.57307692307694,
}


def test_real_odim_corners_override_inconsistent_yscale():
    geo = radar.georeference(WHERE)
    assert geo["bounds"] == (13.6, 46.04688049237037, 23.804495372410756, 50.7)
    assert geo["yscale_conflicts_with_corners"]
    assert geo["inferred_vertical_pixel_size_m"] == pytest.approx(331.6, abs=1)


def test_location_and_inverse_mercator_are_consistent():
    geo = radar.georeference(WHERE)
    col, row = radar.lonlat_to_pixel(geo, 21.0, 48.57)
    assert col == pytest.approx(1646.14, abs=.05)
    assert row == pytest.approx(731.87, abs=.05)
    lon, lat = radar.pixel_to_lonlat(geo, col, row)
    assert lon == pytest.approx(21.0, abs=1e-8)
    assert lat == pytest.approx(48.57, abs=1e-8)


def test_fails_on_inconsistent_corners_or_projection():
    with pytest.raises(ValueError, match="corner"):
        radar.georeference({**WHERE, "LR_lat": 47.0})
    with pytest.raises(ValueError, match="projection"):
        radar.georeference({**WHERE, "projdef": b"+proj=utm +zone=34"})
