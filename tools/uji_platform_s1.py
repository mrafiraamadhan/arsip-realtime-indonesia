"""
Uji pergantian satelit pada deret Sentinel-1 (Sentinel-1A -> Sentinel-1D, 2026).

Untuk tiap blok: baca deret VH orbit utama (sama seperti proses_blok), lalu catat per tanggal:
platform, jumlah piksel sahih, geseran koreksi_tanggal, dan statistik VH mentah (sebelum koreksi tanggal)
pada kelas WorldCover yang relatif stabil: air permanen (80, median deret <= -20 dB), hutan (10),
serta lahan pertanian (40). Fraksi piksel air yang menyentuh lantai -35 dB menunjukkan beda lantai derau.

Keluaran: arsip/kaltim_padi/uji/platform_s1.csv
Pakai: python tools/uji_platform_s1.py 4_2 4_4 7_2
"""
import csv
import os
import sys

import numpy as np
from rasterio.transform import from_origin

sys.path.insert(0, "src")
import s1_padi_kaltim as m  # noqa: E402


def contoh(mask, maks=150_000, seed=0):
    idx = np.flatnonzero(mask)
    if len(idx) > maks:
        idx = np.random.default_rng(seed).choice(idx, maks, replace=False)
    return np.sort(idx)


def main(bloks):
    os.makedirs(f"{m.KELUAR}/uji", exist_ok=True)
    rows = []
    for bid in bloks:
        r, c = map(int, bid.split("_"))
        bb = m.bb_blok(r, c)
        grid = from_origin(bb[0], bb[3], m.RES, m.RES)
        wc = m.baca_worldcover(bb, grid)
        items = m.cari_item(bb)
        tutup, ntgl, k, its = m.pilih_orbit(items, bb)[0]
        VH, tgl, plat = m.baca_stack(sorted(its, key=lambda i: i.datetime), bb, grid)
        T = len(tgl)
        flat = VH.reshape(T, -1)
        w = wc.ravel()
        i_air = contoh(w == 80); i_hutan = contoh(w == 10, seed=1); i_tani = contoh(w == 40, seed=2)
        a = flat[:, i_air].astype("float32"); h = flat[:, i_hutan].astype("float32"); p = flat[:, i_tani].astype("float32")
        with np.errstate(all="ignore"):
            stabil = np.nanmedian(a, 0) <= -20.0          # air yang memang gelap sepanjang deret
        a = a[:, stabil]
        zona = np.zeros((m.NB, m.NB), "int16")
        off = m.koreksi_tanggal(VH.copy(), zona)
        print(f"blok {bid} orbit {k}: {T} tanggal; piksel air {a.shape[1]}, hutan {h.shape[1]}, pertanian {p.shape[1]}", flush=True)
        for t in range(T):
            with np.errstate(all="ignore"):
                row = {"blok": bid, "orbit": f"{k[0]}-{k[1]}", "tanggal": tgl[t], "platform": plat.get(tgl[t], "?"),
                       "frak_sahih": round(float(np.isfinite(flat[t, ::7]).mean()), 3), "geser_koreksi": round(float(off[t]), 3),
                       "n_air": int(np.isfinite(a[t]).sum()),
                       "med_air": round(float(np.nanmedian(a[t])), 2) if np.isfinite(a[t]).any() else "",
                       "p10_air": round(float(np.nanpercentile(a[t], 10)), 2) if np.isfinite(a[t]).any() else "",
                       "p90_air": round(float(np.nanpercentile(a[t], 90)), 2) if np.isfinite(a[t]).any() else "",
                       "frak_lantai_air": round(float((a[t] <= -34.9).sum() / max(1, np.isfinite(a[t]).sum())), 4),
                       "med_hutan": round(float(np.nanmedian(h[t])), 2) if np.isfinite(h[t]).any() else "",
                       "med_tani": round(float(np.nanmedian(p[t])), 2) if np.isfinite(p[t]).any() else "",
                       "p05_tani": round(float(np.nanpercentile(p[t], 5)), 2) if np.isfinite(p[t]).any() else ""}
            rows.append(row)
        del VH, flat, a, h, p
    with open(f"{m.KELUAR}/uji/platform_s1.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader(); wr.writerows(rows)
    print("selesai:", len(rows), "baris", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or ["4_2", "4_4", "7_2"])
