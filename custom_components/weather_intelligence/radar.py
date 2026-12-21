"""SHMU ZMAX ODIM decoder. All HDF5 work must run in an executor.

SHMU's declared yscale can contradict its corner coordinates. Geolocate by
the geographic corners in Mercator projection as in vaind/ha-shmu/geo.py.
"""
from datetime import datetime, timezone
from io import BytesIO
from math import atan, cos, exp, floor, log, pi, radians, tan


def mercator_y(latitude):
    if not -85 < latitude < 85:
        raise ValueError("Invalid Mercator latitude")
    return log(tan(pi / 4 + radians(latitude) / 2))


def lonlat_to_pixel(geo, lon, lat):
    west, south, east, north = geo["bounds"]
    return (
        (lon - west) / (east - west) * geo["width"],
        (mercator_y(north) - mercator_y(lat))
        / (mercator_y(north) - mercator_y(south)) * geo["height"],
    )


def pixel_to_lonlat(geo, col, row):
    west, south, east, north = geo["bounds"]
    lon = west + col / geo["width"] * (east - west)
    y = mercator_y(north) - row / geo["height"] * (
        mercator_y(north) - mercator_y(south))
    return lon, (2 * atan(exp(y)) - pi / 2) * 180 / pi


def georeference(attrs):
    """Corner-calibrated Mercator; fail on unsupported or badly formed grid."""
    width, height = int(attrs["xsize"]), int(attrs["ysize"])
    proj = attrs["projdef"]
    if isinstance(proj, bytes):
        proj = proj.decode("ascii")
    if "+proj=merc" not in proj or not (1 <= width <= 5000 and
                                         1 <= height <= 5000 and
                                         width * height <= 10_000_000):
        raise ValueError("Unsupported radar projection or grid dimensions")
    bounds = (
        float(attrs["UL_lon"]), float(attrs["LL_lat"]),
        float(attrs["UR_lon"]), float(attrs["UL_lat"])
    )
    west, south, east, north = bounds
    if not (-180 <= west < east <= 180 and -85 < south < north < 85):
        raise ValueError("Invalid radar bounds")
    geo = {"width": width, "height": height, "bounds": bounds,
           "projection": proj, "geolocation_method": "corner Mercator"}
    # A one-pixel difference between ODIM corners is normal on these files.
    for lon, lat, col, row in (
        (attrs["LL_lon"], attrs["LL_lat"], 0, height),
        (attrs["UR_lon"], attrs["UR_lat"], width, 0),
        (attrs["LR_lon"], attrs["LR_lat"], width, height),
    ):
        x, y = lonlat_to_pixel(geo, float(lon), float(lat))
        if abs(x - col) > 1.5 or abs(y - row) > 1.5:
            raise ValueError("Inconsistent radar corner coordinates")
    xscale, yscale = float(attrs["xscale"]), float(attrs["yscale"])
    if xscale <= 0 or yscale <= 0:
        raise ValueError("Invalid ODIM pixel scale")
    derived_y = (
        xscale * width / radians(east - west)
        * (mercator_y(north) - mercator_y(south)) / height
    )
    geo.update(
        declared_pixel_size_m=(xscale, yscale),
        inferred_vertical_pixel_size_m=derived_y,
        yscale_conflicts_with_corners=abs(yscale / derived_y - 1) > 0.02,
    )
    return geo


def local_echo(raw, geo, lat, lon, gain, offset, radius_km=3):
    """Return local dBZ and coverage; no echo differs from no radar coverage."""
    import numpy as np

    if not 0 < radius_km <= 50:
        raise ValueError("Invalid radius")
    col, row = lonlat_to_pixel(geo, lon, lat)
    if not (0 <= col < geo["width"] and 0 <= row < geo["height"]):
        return {"covered": False, "max_dbz": None}
    dlat = radius_km / 111.195
    dlon = dlat / max(cos(radians(lat)), .01)
    x0, y0 = lonlat_to_pixel(geo, lon - dlon, lat + dlat)
    x1, y1 = lonlat_to_pixel(geo, lon + dlon, lat - dlat)
    x0, x1 = max(0, floor(x0)), min(geo["width"], floor(x1) + 1)
    y0, y1 = max(0, floor(y0)), min(geo["height"], floor(y1) + 1)
    data = raw[y0:y1, x0:x1]
    cols, rows = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    w, s, e, n = geo["bounds"]
    cell_x = 111.195 * cos(radians(lat)) * (e-w) / geo["width"]
    cell_y = 111.195 * (n-s) / geo["height"]
    disc = (((cols + .5-col) * cell_x)**2
            + ((rows + .5-row) * cell_y)**2 <= radius_km**2)
    covered = disc & (data != 255)
    echoes = covered & (data != 0)
    if not np.any(covered):
        return {"covered": False, "max_dbz": None}
    return {"covered": True,
            "max_dbz": float(np.max(data[echoes]) * gain + offset)
            if np.any(echoes) else None}


def decode_zmax(payload, lat=None, lon=None):
    """Return georeferenced ZMAX summary, without storing full pixel data."""
    import h5py
    import numpy as np

    if not 100 <= len(payload) <= 5_000_000:
        raise ValueError("Unexpected radar payload length")
    with h5py.File(BytesIO(payload), "r") as f:
        geo = georeference(f["where"].attrs)
        what = f["dataset1/what"].attrs
        quantity = what["quantity"]
        product = what["product"]
        quantity = quantity.decode() if isinstance(quantity, bytes) else quantity
        product = product.decode() if isinstance(product, bytes) else product
        if quantity != "DBZH" or product != "MAX":
            raise ValueError("Unsupported radar product/quantity")
        dataset = f["dataset1/data1/data"]
        if dataset.shape != (geo["height"], geo["width"]) or dataset.dtype != np.uint8:
            raise ValueError("Unexpected radar grid shape/type")
        if float(what["nodata"]) != -1 or float(what["undetect"]) != 0:
            raise ValueError("Unsupported radar sentinel encoding")
        gain, offset = float(what["gain"]), float(what["offset"])
        date, time = what["enddate"], what["endtime"]
        date = date.decode() if isinstance(date, bytes) else date
        time = time.decode() if isinstance(time, bytes) else time
        timestamp = datetime.strptime(date+time, "%Y%m%d%H%M%S").replace(
            tzinfo=timezone.utc)
        data = dataset[:]
        echoes = (data != 0) & (data != 255)
        result = {"timestamp": timestamp, **geo,
                  "max_dbz": float(np.max(data[echoes]) * gain + offset)
                  if np.any(echoes) else None}
        if (lat is None) != (lon is None):
            raise ValueError("Specify latitude and longitude together")
        if lat is not None:
            result["local"] = local_echo(data, geo, lat, lon, gain, offset)
            from .nowcast import sample_grid
            result["_grid"] = sample_grid(data, geo, lat, lon, gain, offset)
        return result
