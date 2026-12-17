"""
Galeri audit peta sawah: untuk tiap titik sampel, potongan citra optik Sentinel-2 (600 m x 600 m) pada
beberapa tanggal cerah dan deret VH Sentinel-1 piksel itu, supaya titik bisa dilabel sawah / bukan / ragu.

Titik dibaca dari arsip/kaltim_padi/audit/sampel_audit.csv (kolom: id, lon, lat, blok). Strata sengaja
tidak ada di berkas itu, sehingga lembar galeri tidak menunjukkan apa kata peta tentang titik tersebut.

Perintah:
  python tools/galeri_audit.py rencana            -> JSON daftar blok yang memuat titik
  python tools/galeri_audit.py blok --id R_C      -> hasil_audit/galeri_R_C.npz
  python tools/galeri_audit.py lembar             -> hasil_audit/lembar_NN.png

Citra: Copernicus Sentinel-1 GRD dan Sentinel-2 L2A (ESA) via Microsoft Planetary Computer.
"""
import argparse, csv, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import s1_padi_kaltim as P  # noqa: E402

SAMPEL = "arsip/kaltim_padi/audit/sampel_audit.csv"
OUT = "hasil_audit"
SETENGAH = 300.0          # m, setengah sisi potongan Sentinel-2
NPX = 60                  # 600 m / 10 m
NCHIP = 4                 # tanggal cerah per titik
CERAH = (2, 4, 5, 6)      # SCL: bayangan topografi, vegetasi, bukan vegetasi, air
S2_MULAI, S2_AKHIR = "2024-01-01", "2026-12-16"


def baca_sampel():
    with open(SAMPEL) as f:
        return list(csv.DictReader(f))


def rencana():
    blok = sorted({r["blok"] for r in baca_sampel()})
    print(json.dumps(blok))


# ------------------------------------------------------------------ Sentinel-1: deret VH per titik
def deret_vh(bid, titik):
    from rasterio.transform import from_origin
    r, c = map(int, bid.split("_"))
    bb = P.bb_blok(r, c)
    grid = from_origin(bb[0], bb[3], P.RES, P.RES)
    items = P.cari_item(bb)
    skor = P.pilih_orbit(items, bb)
    hasil = {t["id"]: None for t in titik}
    for tutup, ntgl, k, its in skor:
        if tutup < 0.05 or ntgl < 40:
            continue
        kurang = [t for t in titik if hasil[t["id"]] is None or np.isfinite(hasil[t["id"]][1]).sum() < 40]
        if not kurang:
            break
        VH, tgl, _ = P.baca_stack(sorted(its, key=lambda i: i.datetime), bb, grid)
        if VH is None:
            continue
        P.koreksi_tanggal(VH, None)
        hari = np.array([(date.fromisoformat(d) - P.EPOCH).days for d in tgl], "int16")
        for t in kurang:
            iy = int((bb[3] - float(t["lat"])) / P.RES); ix = int((float(t["lon"]) - bb[0]) / P.RES)
            v = VH[:, iy, ix].astype("float32")
            lama = hasil[t["id"]]
            if lama is None or np.isfinite(v).sum() > np.isfinite(lama[1]).sum():
                hasil[t["id"]] = (hari, v, f"{k[0]}-{k[1]}")
        print(f"  orbit {k}: {len(tgl)} tanggal", flush=True)
        del VH
    return hasil


# ------------------------------------------------------------------ Sentinel-2: potongan beberapa tanggal cerah
def _jendela(src, lon, lat, res):
    from rasterio.warp import transform
    from rasterio.windows import from_bounds
    xs, ys = transform("EPSG:4326", src.crs, [lon], [lat])
    x, y = xs[0], ys[0]
    return from_bounds(x - SETENGAH, y - SETENGAH, x + SETENGAH, y + SETENGAH, transform=src.transform)


def _baca(href, lon, lat, n):
    import rasterio
    for i in range(3):
        try:
            with rasterio.open(href) as src:
                w = _jendela(src, lon, lat, src.res[0])
                return src.read(1, window=w, out_shape=(n, n), boundless=True, fill_value=0)
        except Exception:
            if i == 2:
                raise
            time.sleep(3 * (i + 1))


def potongan_s2(bb, titik):
    import planetary_computer as pc
    from pystac_client import Client
    from shapely.geometry import Point, shape
    cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)
    items = list(cat.search(collections=["sentinel-2-l2a"], bbox=list(bb), datetime=f"{S2_MULAI}/{S2_AKHIR}",
                            query={"eo:cloud_cover": {"lt": 70}}, max_items=4000).items())
    print(f"  Sentinel-2: {len(items)} item", flush=True)
    geo = [shape(it.geometry) for it in items]
    keluar = {}
    for t in titik:
        lon, lat = float(t["lon"]), float(t["lat"])
        pt = Point(lon, lat)
        per_tgl = {}
        for it, g in zip(items, geo):
            if g.contains(pt):
                per_tgl.setdefault(it.datetime.date().isoformat(), it)
        kand = sorted(per_tgl.items())

        def cek(kv):
            d, it = kv
            try:
                scl = _baca(it.assets["SCL"].href, lon, lat, NPX // 2)
                return d, it, float(np.isin(scl, CERAH).mean())
            except Exception as e:
                return d, it, -1.0

        with ThreadPoolExecutor(16) as ex:
            cerah = [(d, it, f) for d, it, f in ex.map(cek, kand) if f >= 0.95]

        def baca_rgb(it):
            off = 1000 if str(it.properties.get("s2:processing_baseline", "05.00")) >= "04.00" else 0
            pita = [_baca(it.assets[b].href, lon, lat, NPX).astype("float32") for b in ("B04", "B03", "B02")]
            return np.clip((np.stack(pita, -1) - off) / 10000.0, 0, 1)

        # pilih tanggal yang saling berjauhan (mulai dari yang terbaru); tolak potongan berkabut/berawan tipis
        # yang lolos SCL: reflektan biru (B02) median > 0,10 atau > 10% piksel biru > 0,15
        hari = lambda d: date.fromisoformat(d).toordinal()
        pilih, sisa = [], list(cerah)
        while sisa and len(pilih) < NCHIP:
            x = sisa[-1] if not pilih else max(sisa, key=lambda y: min(abs(hari(y[0]) - hari(p[0])) for p in pilih))
            sisa.remove(x)
            try:
                ref = baca_rgb(x[1])
            except Exception:
                continue
            biru = ref[..., 2]
            if np.median(biru) > 0.10 or (biru > 0.15).mean() > 0.10:
                continue
            pilih.append((x[0], ref))
        pilih.sort(key=lambda x: x[0])
        rgb = [(np.clip(ref / 0.18, 0, 1) ** (1 / 1.4) * 255).astype("uint8") for _, ref in pilih]
        tgl = [d for d, _ in pilih]
        keluar[t["id"]] = (np.array(rgb, "uint8") if rgb else np.zeros((0, NPX, NPX, 3), "uint8"), tgl, len(cerah))
        print(f"  {t['id']}: {len(kand)} tanggal, {len(cerah)} cerah, dipakai {tgl}", flush=True)
    return keluar


def blok(bid):
    titik = [t for t in baca_sampel() if t["blok"] == bid]
    os.makedirs(OUT, exist_ok=True)
    r, c = map(int, bid.split("_"))
    bb = P.bb_blok(r, c)
    print(f"blok {bid}: {len(titik)} titik", flush=True)
    s2 = potongan_s2(bb, titik)
    vh = deret_vh(bid, titik)
    simpan = {}
    for t in titik:
        i = t["id"]
        rgb, tgl, ncerah = s2[i]
        simpan[f"rgb_{i}"] = rgb
        simpan[f"s2tgl_{i}"] = np.array(tgl)
        simpan[f"ncerah_{i}"] = np.array(ncerah)
        if vh[i] is not None:
            simpan[f"vhhari_{i}"], simpan[f"vh_{i}"], orbit = vh[i][0], vh[i][1].astype("float16"), vh[i][2]
            simpan[f"orbit_{i}"] = np.array(orbit)
    np.savez_compressed(f"{OUT}/galeri_{bid}.npz", **simpan)
    print(f"blok {bid} selesai", flush=True)


# ------------------------------------------------------------------ lembar galeri
def lembar(per_lembar=12):
    import glob
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    data = {}
    for f in glob.glob(f"{OUT}/galeri_*.npz"):
        z = np.load(f)
        for k in z.files:
            data[k] = z[k]
    ids = sorted({t["id"] for t in baca_sampel()})            # id sudah acak sejak penarikan sampel
    t0 = np.datetime64(P.EPOCH.isoformat())
    kotak = P.RES * 111320 / 10.0                              # sisi piksel peta (~44 m) dalam piksel potongan
    for n in range(0, len(ids), per_lembar):
        bag = ids[n:n + per_lembar]
        fig, ax = plt.subplots(len(bag), NCHIP + 1, figsize=(11, 1.05 * len(bag)),
                               gridspec_kw={"width_ratios": [1] * NCHIP + [3.2]}, squeeze=False)
        for j, i in enumerate(bag):
            rgb = data.get(f"rgb_{i}", np.zeros((0, NPX, NPX, 3), "uint8"))
            tgl = [str(x) for x in data.get(f"s2tgl_{i}", [])]
            for q in range(NCHIP):
                a = ax[j, q]
                a.set_xticks([]); a.set_yticks([])
                if q < len(rgb):
                    a.imshow(rgb[q], interpolation="nearest")
                    m = NPX / 2 - kotak / 2
                    a.add_patch(Rectangle((m - 0.5, m - 0.5), kotak, kotak, fill=False, ec="red", lw=0.9))
                    a.set_title(tgl[q], fontsize=7, pad=1.5)
                else:
                    a.text(0.5, 0.5, "tak ada\ncitra cerah", ha="center", va="center", fontsize=6, transform=a.transAxes)
                if q == 0:
                    a.set_ylabel(i, fontsize=9, fontweight="bold", rotation=0, ha="right", va="center")
            a = ax[j, NCHIP]
            if f"vh_{i}" in data:
                x = t0 + data[f"vhhari_{i}"].astype("timedelta64[D]")
                a.plot(x, data[f"vh_{i}"].astype("float32"), "-o", ms=1.8, lw=0.7, color="#1f4e79")
            a.set_ylim(-27, -8)
            a.set_xlim(np.datetime64("2023-09-01"), np.datetime64("2027-01-01"))
            a.axhline(-19, color="0.6", lw=0.5, ls="--")
            a.xaxis.set_major_locator(mdates.MonthLocator((1, 7)))
            a.xaxis.set_major_formatter(mdates.DateFormatter("%m/%y"))
            a.tick_params(labelsize=6, length=2)
            a.grid(axis="x", color="0.85", lw=0.4)
            if j == 0:
                a.set_title("VH (dB), garis putus = -19 dB", fontsize=7, pad=1.5)
        fig.subplots_adjust(left=0.06, right=0.99, top=0.97, bottom=0.03, wspace=0.08, hspace=0.42)
        fig.savefig(f"{OUT}/lembar_{n // per_lembar + 1:02d}.png", dpi=120)
        plt.close(fig)
        print("lembar", n // per_lembar + 1, bag, flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("perintah", choices=["rencana", "blok", "lembar"])
    ap.add_argument("--id")
    a = ap.parse_args()
    if a.perintah == "rencana":
        rencana()
    elif a.perintah == "blok":
        blok(a.id)
    else:
        lembar()


if __name__ == "__main__":
    main()
