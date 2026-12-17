"""
Lapisan air dan ketinggian untuk piksel peta sawah (kisi 0,0004 derajat, sama dengan peta padi).

Sumber (via Microsoft Planetary Computer):
  - Copernicus DEM GLO-30 (cop-dem-glo-30), ketinggian permukaan 30 m
  - JRC Global Surface Water (jrc-gsw): occurrence (persen waktu tergenang 1984-2021) dan seasonality (bulan berair)

Untuk setiap piksel yang ada di ringkas_*.npz (piksel bertanam/tergenang) dan sampel piksel tanpa deteksi:
  dem       ketinggian (m)
  occ       persen kehadiran air di piksel itu
  seas      jumlah bulan berair dalam setahun
  d_tetap   jarak ke air tetap terdekat (occurrence >= 75%), m
  d_musim   jarak ke air tetap atau musiman terdekat (occurrence >= 10%), m
  tinggi_rel  ketinggian piksel dikurangi ketinggian air tetap terdekat (pendekatan HAND), m
Air dicari sampai 100 piksel (~4,4 km) di luar blok.

  python tools/air_sawah.py rencana
  python tools/air_sawah.py blok --id R_C      -> hasil_air/air_R_C.npz
"""
import argparse, glob, json, os, sys, time
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import s1_padi_kaltim as P  # noqa: E402  (juga mengatur variabel GDAL)

R = "arsip/kaltim_padi"
OUT = "hasil_air"
MARGIN = 100


def rencana():
    print(json.dumps(sorted(os.path.basename(f)[8:-4] for f in glob.glob(f"{R}/blok/ringkas_*.npz"))))


def mosaik(cat, koleksi, aset, bb, transform, n, resampling):
    """Baca semua tile yang menyentuh bb ke kisi tujuan; kembalikan array float32 (NaN = tanpa data)."""
    import rasterio
    from rasterio.vrt import WarpedVRT
    items = list(cat.search(collections=[koleksi], bbox=list(bb)).items())
    out = np.full((n, n), np.nan, "float32")
    for it in items:
        for coba in range(3):
            try:
                with rasterio.open(it.assets[aset].href) as src:
                    # DEM tidak punya nilai nodata: tanpa nilai pengisi, area di luar tile terbaca 0 dan
                    # menimpa tile sebelumnya
                    kw = {"nodata": -32767.0} if src.dtypes[0].startswith("float") else {}
                    with WarpedVRT(src, crs="EPSG:4326", transform=transform, width=n, height=n,
                                   resampling=resampling, **kw) as vrt:
                        a = vrt.read(1, masked=True)
                isi = ~np.ma.getmaskarray(a)
                out[isi] = a.data[isi]
                break
            except Exception as e:
                if coba == 2:
                    print(f"  gagal {koleksi} {it.id}: {e!r}", flush=True)
                time.sleep(5 * (coba + 1))
    return out, len(items)


def blok(bid):
    import planetary_computer as pc
    from pystac_client import Client
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from scipy import ndimage

    r, c = map(int, bid.split("_"))
    bb = P.bb_blok(r, c)
    n = P.NB + 2 * MARGIN
    x0, y1 = bb[0] - MARGIN * P.RES, bb[3] + MARGIN * P.RES
    bbm = (x0, y1 - n * P.RES, x0 + n * P.RES, y1)
    tr = from_origin(x0, y1, P.RES, P.RES)
    cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)

    dem, nd = mosaik(cat, "cop-dem-glo-30", "data", bbm, tr, n, Resampling.bilinear)
    occ, no = mosaik(cat, "jrc-gsw", "occurrence", bbm, tr, n, Resampling.average)
    seas, ns = mosaik(cat, "jrc-gsw", "seasonality", bbm, tr, n, Resampling.max)
    print(f"blok {bid}: tile DEM {nd}, occurrence {no}, seasonality {ns}", flush=True)
    occ_ = np.nan_to_num(occ, nan=0.0); occ_[occ_ > 100] = 0.0       # 255 = tanpa data di JRC
    seas = np.where(seas > 12, 0.0, seas)
    lat_c = (bbm[1] + bbm[3]) / 2
    samp = (P.RES * 110574.0, P.RES * 111320.0 * np.cos(np.radians(lat_c)))

    tetap = occ_ >= 75
    if tetap.any():
        d_tetap, (iy, ix) = ndimage.distance_transform_edt(~tetap, sampling=samp, return_indices=True)
        tinggi_rel = dem - dem[iy, ix]
    else:
        d_tetap = np.full((n, n), np.nan, "float32"); tinggi_rel = np.full((n, n), np.nan, "float32")
    musim = occ_ >= 10
    d_musim = ndimage.distance_transform_edt(~musim, sampling=samp) if musim.any() else np.full((n, n), np.nan, "float32")

    z = np.load(f"{R}/blok/ringkas_{bid}.npz", allow_pickle=True)
    simpan = {"bid": bid, "margin": MARGIN}
    for nama, sel in (("ev", z["sel"]), ("tak", z["tak_sel"])):
        yy, xx = np.divmod(sel.astype(np.int64), P.NB)
        yy = yy + MARGIN; xx = xx + MARGIN
        for k, arr in (("dem", dem), ("occ", occ_), ("seas", seas), ("d_tetap", d_tetap),
                       ("d_musim", d_musim), ("tinggi_rel", tinggi_rel)):
            simpan[f"{nama}_{k}"] = np.asarray(arr)[yy, xx].astype("float32")
    os.makedirs(OUT, exist_ok=True)
    np.savez_compressed(f"{OUT}/air_{bid}.npz", **simpan)
    print(f"blok {bid} selesai: {len(z['sel'])} piksel ev, {len(z['tak_sel'])} piksel sampel tanpa deteksi", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("perintah", choices=["rencana", "blok"])
    ap.add_argument("--id")
    a = ap.parse_args()
    rencana() if a.perintah == "rencana" else blok(a.id)


if __name__ == "__main__":
    main()
