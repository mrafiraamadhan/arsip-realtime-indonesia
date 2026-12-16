"""
Gambar untuk paper BESTARI dari hasil arsip/kaltim_padi (300 dpi, PNG).
  g1_peta_sawah.png       : peta status piksel (aktif tiga tahun / baru 2026 / berhenti / sekali) + batas kecamatan
  g2_kalender.png         : luas tanam & perkiraan panen per bulan per kabupaten, Sep 2023 - Des 2026
  g3_contoh_deret.png     : contoh deret VH: sawah, kolam tambang, banjir sesaat di dataran banjir
  g4_kecamatan.png        : sawah aktif per kecamatan 2024-2026 (15 terbesar)
"""
import glob, json, os, sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, "src")
import s1_padi_kaltim as m  # noqa: E402

K = "arsip/kaltim_padi"
G = f"{K}/gambar"
NAVY, TEAL, GOLD, RED, GREY = "#0C234F", "#00919E", "#A67C00", "#B03A2E", "#9AA5B1"
WARNA_KAB = {"Kutai Kartanegara": NAVY, "Paser": TEAL, "Penajam Paser Utara": GOLD}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False})


def peta():
    from shapely.geometry import shape
    fitur = m.muat_batas()
    titik = {"aktif tiga tahun": [], "baru 2026 (tidak ada di 2024)": [], "berhenti (ada 2024, tidak 2026)": [], "lainnya": []}
    e = np.datetime64(m.EPOCH.isoformat())
    for f in sorted(glob.glob(f"{K}/blok/ringkas_*.npz")):
        d = np.load(f)
        r, c = map(int, str(d["bid"]).split("_"))
        props = [x["properties"] for x in fitur]
        hulu = np.isin(d["zona"].astype(int), [i + 1 for i, p in enumerate(props) if p["kode_kec"] in m.ZONA_HULU])
        yak = m.saring(d["tanam"].astype("int64"), d["wc"], d["medp"], hulu, d["p90"] if "p90" in d.files else None)
        t = d["tanam"].astype("int64")
        ada = (t >= 0) & (yak[:, None] > 0)
        dt = e + np.where(ada, t, 0).astype("timedelta64[D]")
        th = dt.astype("datetime64[Y]").astype(int) + 1970; bl = dt.astype("datetime64[M]").astype(int) % 12 + 1
        a = {y: (ada & (th == y) & (bl <= 10)).any(1) for y in (2024, 2025, 2026)}
        yy, xx = np.divmod(d["sel"].astype("int64"), m.NB)
        lon = m.X0 + (c * m.NB + xx + 0.5) * m.RES; lat = m.Y1 - (r * m.NB + yy + 0.5) * m.RES
        kel = np.where(a[2024] & a[2025] & a[2026], 0, np.where(a[2026] & ~a[2024], 1, np.where(a[2024] & ~a[2026], 2, 3)))
        sah = ada.any(1)
        for i, k in enumerate(titik):
            mm = sah & (kel == i)
            titik[k].append(np.c_[lon[mm], lat[mm]])
    fig, ax = plt.subplots(figsize=(6.3, 8.2))
    for f in fitur:
        g = shape(f["geometry"])
        for p in getattr(g, "geoms", [g]):
            x, y = p.exterior.xy; ax.plot(x, y, color=GREY, lw=0.3)
    for (k, pts), col, sz in zip(titik.items(), [NAVY, TEAL, RED, "#C8CDD3"], [0.15, 0.25, 0.25, 0.08]):
        p = np.vstack(pts) if pts else np.zeros((0, 2))
        ax.scatter(p[:, 0], p[:, 1], s=sz, c=col, lw=0, label=f"{k}", rasterized=True)
    ax.set_aspect("equal"); ax.set_xlabel("Bujur"); ax.set_ylabel("Lintang")
    ax.legend(markerscale=20, loc="lower left", frameon=False, fontsize=7)
    ax.set_title("Status piksel sawah terdeteksi Sentinel-1 (tanam Jan-Okt), Kukar-Paser-PPU", fontsize=8)
    fig.tight_layout(); fig.savefig(f"{G}/g1_peta_sawah.png", dpi=300); plt.close(fig)


def kalender():
    b = pd.read_csv(f"{K}/kecamatan_bulanan.csv")
    b = b[(b.bulan >= "2023-09") & (b.bulan <= "2026-12")]
    fig, axs = plt.subplots(2, 1, figsize=(6.3, 4.6), sharex=True)
    for ax, kol, jud in zip(axs, ["ha_tanam", "ha_panen_perkiraan"], ["Luas tanam terdeteksi (ha)", "Perkiraan luas panen = tanam + 100 hari (ha)"]):
        t = b.groupby(["bulan", "kabupaten"])[kol].sum().unstack().fillna(0)
        bawah = np.zeros(len(t))
        for kab in ["Kutai Kartanegara", "Paser", "Penajam Paser Utara"]:
            if kab in t:
                ax.bar(range(len(t)), t[kab].values, bottom=bawah, color=WARNA_KAB[kab], label=kab, width=0.8)
                bawah += t[kab].values
        ax.set_title(jud, fontsize=8, loc="left")
        ax.set_xticks(range(0, len(t), 3)); ax.set_xticklabels(t.index[::3], rotation=45, ha="right")
    axs[0].legend(frameon=False, fontsize=7, ncol=3)
    fig.tight_layout(); fig.savefig(f"{G}/g2_kalender.png", dpi=300); plt.close(fig)


def pilih_banjir(d2, tg2):
    """Piksel Muara Kaman bervegetasi (median > -15 dB) yang anjlok terdalamnya jatuh pada April 2025."""
    calon = d2[d2.kecamatan == "Muara Kaman"]
    for _, row in calon.iterrows():
        v = row.values[8:].astype(float)
        if np.nanmedian(v) > -15 and np.isfinite(v).any():
            t = tg2[int(np.nanargmin(v))]
            if t.year == 2025 and t.month == 4 and np.nanmin(v) < -21:
                return calon.loc[[_]]
    return calon.head(0)


def contoh():
    d1 = pd.read_csv(f"{K}/uji/diag_4_4_deret.csv"); d2 = pd.read_csv(f"{K}/uji/diag2_4_3_deret.csv")
    tg1 = pd.to_datetime(d1.columns[5:]); tg2 = pd.to_datetime(d2.columns[8:])
    pil = [(d1[(d1.lon == 117.1102) & (d1.lat == -0.2658)], tg1, 5, "Sawah, Tenggarong Seberang (2 siklus/tahun)", NAVY),
           (d1[(d1.lon == 117.3946) & (d1.lat == -0.115)], tg1, 5, "Kolam bekas tambang terbentuk, Marang Kayu", RED),
           (pilih_banjir(d2, tg2), tg2, 8, "Dataran banjir Muara Kaman: anjlok dalam lalu pulih cepat (a.l. banjir April 2025)", GOLD)]
    fig, axs = plt.subplots(3, 1, figsize=(6.3, 5.2), sharex=True)
    for ax, (row, tg, o, jud, col) in zip(axs, pil):
        if len(row):
            ax.plot(tg, row.iloc[0].values[o:].astype(float), ".-", ms=2.5, lw=0.8, color=col)
        ax.axhline(m.RENDAH, color=GREY, lw=0.6, ls="--")
        ax.set_ylim(-30, -8); ax.set_ylabel("VH (dB)"); ax.set_title(jud, fontsize=8, loc="left")
    fig.tight_layout(); fig.savefig(f"{G}/g3_contoh_deret.png", dpi=300); plt.close(fig)


def kecamatan():
    r = pd.read_csv(f"{K}/kecamatan_ringkasan.csv")
    r = r.sort_values("aktif_2025", ascending=False).head(15).iloc[::-1]
    fig, ax = plt.subplots(figsize=(6.3, 4.4))
    y = np.arange(len(r)); h = 0.27
    for j, (th, col) in enumerate([(2024, GREY), (2025, TEAL), (2026, NAVY)]):
        ax.barh(y + (1 - j) * h, r[f"aktif_{th}"], height=h, color=col, label=str(th))
    ax.set_yticks(y); ax.set_yticklabels([f"{a} ({ {'Kutai Kartanegara': 'Kukar', 'Paser': 'Paser', 'Penajam Paser Utara': 'PPU'}[b]})" for a, b in zip(r.kecamatan, r.kabupaten)])
    ax.set_xlabel("Sawah aktif (ha, tanam Jan-Okt)"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(f"{G}/g4_kecamatan.png", dpi=300); plt.close(fig)


if __name__ == "__main__":
    os.makedirs(G, exist_ok=True)
    for fn in (kalender, kecamatan, contoh, peta):
        try:
            fn(); print("ok", fn.__name__)
        except Exception as ex:
            print("gagal", fn.__name__, type(ex).__name__, ex)
