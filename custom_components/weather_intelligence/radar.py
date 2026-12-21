"""Decode ODIM composite metadata and reflectivity, without assuming geolocation."""
from io import BytesIO
from datetime import datetime, timezone


def decode_zmax(payload):
    """Run in an executor; return reflectivity and projection diagnostics."""
    import h5py
    import numpy as np
    from pyproj import CRS, Transformer

    with h5py.File(BytesIO(payload), "r") as f:
        where = f["where"].attrs
        what = f["dataset1/what"].attrs
        if what["quantity"].decode() != "DBZH":
            raise ValueError("Unsupported radar quantity")
        ds = f["dataset1/data1/data"]
        nx, ny = int(where["xsize"]), int(where["ysize"])
        if ds.shape != (ny, nx) or nx * ny > 10_000_000:
            raise ValueError("Invalid radar dimensions")
        crs = CRS.from_proj4(where["projdef"].decode())
        transform = Transformer.from_crs(4326, crs, always_xy=True)
        left, top = transform.transform(where["UL_lon"], where["UL_lat"])
        right, bottom = transform.transform(where["LR_lon"], where["LR_lat"])
        dx, dy = (right-left)/nx, (top-bottom)/ny
        consistent = (
            dx > 0 and dy > 0
            and abs(dx / float(where["xscale"]) - 1) < .02
            and abs(dy / float(where["yscale"]) - 1) < .02
        )
        raw = ds[:]
        nodata = int(what["nodata"])
        if nodata < 0 and raw.dtype.kind == "u":
            nodata %= 2 ** (raw.dtype.itemsize * 8)
        valid = (raw != nodata) & (raw != what["undetect"])
        dbz = raw.astype(np.float32) * float(what["gain"]) + float(what["offset"])
        dbz[~valid] = np.nan
        timestamp = datetime.strptime(
            what["enddate"].decode() + what["endtime"].decode(), "%Y%m%d%H%M%S"
        ).replace(tzinfo=timezone.utc)
        return {
            "timestamp": timestamp,
            "dbz": dbz,
            "projection": crs.to_string(),
            "bounds": (left, bottom, right, top),
            "derived_pixel_size": (dx, dy),
            "declared_pixel_size": (float(where["xscale"]), float(where["yscale"])),
            "geolocation_verified": False,
            "metadata_consistent": consistent,
            "max_dbz": float(np.max(dbz[valid])) if valid.any() else None,
        }
