"""Uji baca Copernicus DEM GLO-30 dari Planetary Computer untuk satu titik di Tenggarong Seberang."""
import sys, os
sys.path.insert(0, "src")
import s1_padi_kaltim as P  # noqa: F401  (variabel GDAL)
import numpy as np, rasterio, planetary_computer as pc
from pystac_client import Client
from rasterio.vrt import WarpedVRT
from rasterio.transform import from_origin
from rasterio.enums import Resampling
cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)
items = list(cat.search(collections=["cop-dem-glo-30"], bbox=[117.0, -0.4, 117.2, -0.2]).items())
print("items", [i.id for i in items], list(items[0].assets))
it = items[0]
with rasterio.open(it.assets["data"].href) as src:
    print(src.profile)
    w = src.window(117.10, -0.28, 117.12, -0.26)
    a = src.read(1, window=w)
    print("direct", a.shape, a.min(), a.max(), np.median(a))
    tr = from_origin(117.0, -0.2, 0.0004, 0.0004)
    with WarpedVRT(src, crs="EPSG:4326", transform=tr, width=500, height=500, resampling=Resampling.bilinear) as vrt:
        b = vrt.read(1, masked=True)
        print("vrt", b.shape, float(b.min()), float(b.max()), float(np.ma.median(b)), np.ma.getmaskarray(b).mean())
        print("vrt nodata", vrt.nodata, "src nodata", src.nodata)
