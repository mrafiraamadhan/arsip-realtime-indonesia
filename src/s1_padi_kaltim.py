"""
Deteksi musim tanam padi per piksel di Kukar, Paser, dan Penajam Paser Utara dari radar Sentinel-1.

Beda dengan versi DIY (s1_padi_kecamatan.py):
  * Tidak memakai peta sawah beku. Setiap piksel diperiksa per musim: apakah ada pola
    "tergenang singkat lalu sinyal VH naik bertahap" (olah tanah/tanam -> padi tumbuh).
    Sawah yang baru dicetak otomatis ikut terdeteksi begitu ditanami.
  * Wilayah luas, jadi diolah per blok 0,5 derajat (matriks GitHub Actions), lalu digabung.
  * Penyaring Kalimantan Timur: genangan permanen (kolam tambang, danau), genangan panjang
    (rawa/dataran banjir Mahakam) dan piksel tanpa siklus ditolak oleh aturan bentuk siklus.

Perintah:
  python src/s1_padi_kaltim.py rencana            -> JSON daftar blok (untuk matriks)
  python src/s1_padi_kaltim.py blok --id R_C      -> hasil/blok_R_C.npz
  python src/s1_padi_kaltim.py gabung             -> arsip/kaltim_padi/*.csv, *.tif

Citra: Copernicus Sentinel-1 GRD (ESA) via Microsoft Planetary Computer. Batas: COD-AB Indonesia (BPS) via HDX.
"""
import argparse, csv, glob, json, math, os, sys, time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import numpy as np
import rasterio
from affine import Affine
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_gcps, from_origin
from rasterio.warp import reproject
from rasterio.windows import Window
from rasterio.windows import transform as window_transform

os.environ.update({"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
                   "GDAL_HTTP_MULTIPLEX": "YES", "VSI_CACHE": "TRUE", "GDAL_HTTP_MAX_RETRY": "4",
                   "GDAL_HTTP_RETRY_DELAY": "3"})

KELUAR = "arsip/kaltim_padi"
BATAS = f"{KELUAR}/batas_kecamatan.geojson"
HASIL = "hasil"
RES = 0.0004                       # ~44 m
BLOK = 0.5                         # derajat
NB = int(round(BLOK / RES))        # 1250 piksel per sisi blok
X0, Y1 = 115.0, 2.0                # pojok kiri-atas kisi global (kelipatan 0,5 derajat)
NBARIS, NKOLOM = 9, 6             # 115-118 BT, 2 LU - 2,5 LS
FAK = 4                            # GRD 10 m dibaca pada overview 1/4
EPOCH = date(2023, 9, 1)           # hari ke-0; mulai Sep 2023 agar tanam MT 2023/24 (panen awal 2024) tertangkap
MULAI = EPOCH.isoformat()

# Aturan siklus padi (dB, hari). Dipilih dari literatur pemetaan padi Sentinel-1 (VH turun saat
# tergenang, lalu naik 6-10 dB menuju puncak vegetatif dalam 50-90 hari) dan diuji pada DIY.
RENDAH = -19.0       # VH titik tanam (tergenang/olah tanah) harus <= ini
NAIK = 5.0           # kenaikan minimum dari titik tanam ke puncak
PUNCAK_MIN = -18.5   # puncak vegetatif harus >= ini (bukan air/rumput tipis)
JEDA_PUNCAK = (35, 110)  # puncak dicari 35-110 hari setelah titik tanam
GENANG_MAKS = 80     # fase rendah tak terputus (s <= titik tengah tanam-puncak) paling lama 80 hari
PISAH = 70           # dua titik tanam minimal berjarak 70 hari
AIR_FRAKSI = 0.45    # piksel yang >= 45% tanggal di bawah -20 dB dianggap genangan permanen
UMUR_PANEN = 100     # perkiraan panen = titik tanam + 100 hari (sawah pindah tanam, varietas ~115 hari)
KMAKS = 12           # maksimum titik tanam disimpan per piksel
# Ambang dua-tingkat: di lahan pertanian WorldCover 2021 sawah sering bergenangan dangkal (Paser/PPU)
RENDAH_PERTANIAN = -17.0   # ... atau >= 1,5 dB di bawah kuartil bawah piksel itu sendiri
NAIK_PERTANIAN = 3.5
PUNCAK_PERTANIAN = -19.0
# Pembeda dari banjir sesaat di vegetasi tinggi (dataran banjir Mahakam, sepanjang Belayan):
VEG_MED = -15.0      # piksel bermedian VH di atas ini = bervegetasi tinggi (hutan/semak/kebun)
PULIH_MAKS = 0.60    # ... dan bila 8-28 hari setelah titik tanam sudah pulih > 60% menuju puncak -> bukan sawah
SAWAH_MED = -16.0    # pada tanggal banjir, hanya piksel bermedian <= ini (khas sawah) yang boleh dihitung tanam
BANJIR_DROP = 5.0    # tanggal banjir: banyak piksel vegetasi stabil turun >= 5 dB di bawah mediannya
BANJIR_FRAK = 0.01   # ... minimal 1% piksel vegetasi dan >= 4x fraksi biasa


def gx(lon):
    return int(round((lon - X0) / RES))


def gy(lat):
    return int(round((Y1 - lat) / RES))


def bb_blok(r, c):
    x0 = X0 + c * BLOK; y1 = Y1 - r * BLOK
    return (x0, y1 - BLOK, x0 + BLOK, y1)


def muat_batas():
    fc = json.load(open(BATAS))
    return fc["features"]


def ha_piksel(lat):
    return (RES * 111320 * math.cos(math.radians(lat))) * (RES * 110574) / 1e4


# ---------------------------------------------------------------- rencana blok
def rencana():
    from shapely.geometry import box, shape
    from shapely.ops import unary_union
    fitur = muat_batas()
    semua = unary_union([shape(f["geometry"]) for f in fitur])
    out = []
    for r in range(NBARIS):
        for c in range(NKOLOM):
            b = box(*bb_blok(r, c))
            a = b.intersection(semua).area
            if a > 0.002:            # > ~25 km2 di dalam tiga kabupaten
                out.append(f"{r}_{c}")
    print(json.dumps(out))
    return out


# ---------------------------------------------------------------- baca Sentinel-1
def _vektor(root, daftar, nilai):
    out = []
    for v in root.find(daftar):
        out.append((int(v.findtext("line")), np.array(v.findtext("pixel").split(), float),
                    np.array(v.findtext(nilai).split(), float)))
    return out


def _grid_lut(vek, baris, kolom):
    vek = sorted(vek, key=lambda x: x[0])
    lines = np.array([v[0] for v in vek], float)
    V = np.stack([np.interp(kolom, v[1], v[2]) for v in vek])
    if len(lines) == 1:
        return np.repeat(V, len(baris), 0)
    j = np.clip(np.searchsorted(lines, baris, side="right") - 1, 0, len(lines) - 2)
    w = np.clip((baris - lines[j]) / np.maximum(lines[j + 1] - lines[j], 1), 0, 1)[:, None]
    return V[j] * (1 - w) + V[j + 1] * w


def _get(url):
    import requests
    import planetary_computer as pc
    for i in range(4):
        try:
            r = requests.get(pc.sign(url), timeout=120)
            r.raise_for_status()
            return r.content
        except Exception:
            if i == 3:
                raise
            time.sleep(5 * (i + 1))


def kalibrasi(it, pol, baris, kolom):
    import xml.etree.ElementTree as ET
    cal = ET.fromstring(_get(it.assets[f"schema-calibration-{pol}"].href))
    A = _grid_lut(_vektor(cal, "calibrationVectorList", "sigmaNought"), baris, kolom)
    noi = ET.fromstring(_get(it.assets[f"schema-noise-{pol}"].href))
    daftar = "noiseRangeVectorList" if noi.find("noiseRangeVectorList") is not None else "noiseVectorList"
    nilai = "noiseRangeLut" if daftar == "noiseRangeVectorList" else "noiseLut"
    N = _grid_lut(_vektor(noi, daftar, nilai), baris, kolom)
    az = np.ones_like(N)
    if noi.find("noiseAzimuthVectorList") is not None:
        for b in noi.find("noiseAzimuthVectorList"):
            a0, a1 = int(b.findtext("firstAzimuthLine")), int(b.findtext("lastAzimuthLine"))
            r0, r1 = int(b.findtext("firstRangeSample")), int(b.findtext("lastRangeSample"))
            lin = np.array(b.findtext("line").split(), float); lut = np.array(b.findtext("noiseAzimuthLut").split(), float)
            bi = (baris >= a0) & (baris <= a1); ki = (kolom >= r0) & (kolom <= r1)
            if bi.any() and ki.any():
                az[np.ix_(bi, ki)] = np.interp(baris[bi], lin, lut)[:, None] if len(lin) > 1 else lut[0]
    return A * A, N * az


def baca(it, bb, grid, pol="vh"):
    """Sigma0 VH (dB) terkalibrasi & bebas noise termal pada kisi blok. Afin lokal dari GCP di sekitar blok."""
    import planetary_computer as pc
    with rasterio.open(pc.sign(it.assets[pol].href)) as src:
        g, _ = src.gcps
        dekat = [q for q in g if bb[0] - 0.15 <= q.x <= bb[2] + 0.15 and bb[1] - 0.15 <= q.y <= bb[3] + 0.15]
        if len(dekat) < 6:
            return None
        T = from_gcps(dekat)
        inv = ~T
        pts = [inv * (x, y) for x, y in [(bb[0], bb[1]), (bb[0], bb[3]), (bb[2], bb[1]), (bb[2], bb[3])]]
        c0 = max(0, int(min(p[0] for p in pts)) - 40); c1 = min(src.width, int(max(p[0] for p in pts)) + 40)
        r0 = max(0, int(min(p[1] for p in pts)) - 40); r1 = min(src.height, int(max(p[1] for p in pts)) + 40)
        if c1 - c0 < 200 or r1 - r0 < 200:
            return None
        win = Window(c0, r0, c1 - c0, r1 - r0)
        data = src.read(1, window=win, out_shape=(max(1, win.height // FAK), max(1, win.width // FAK))).astype("float32")
        wt = window_transform(win, T) * Affine.scale(win.width / data.shape[1], win.height / data.shape[0])
    if not (data > 0).any():
        return None
    h, w = data.shape
    baris = r0 + (np.arange(h) + 0.5) * win.height / h
    kolom = c0 + (np.arange(w) + 0.5) * win.width / w
    A2, N = kalibrasi(it, pol, baris, kolom)
    valid = data > 0
    s0 = np.where(valid, np.maximum(data * data - N, 0) / A2, 0).astype("float32")
    s0[valid] = np.maximum(s0[valid], 10 ** (-3.5))
    dst = np.zeros((NB, NB), "float32")
    reproject(s0, dst, src_transform=wt, src_crs="EPSG:4326", dst_transform=grid, dst_crs="EPSG:4326",
              src_nodata=0, dst_nodata=0, resampling=Resampling.average)
    dst[dst <= 0] = np.nan
    return (10 * np.log10(dst)).astype("float16")


def cari_item(bb):
    from pystac_client import Client
    for i in range(6):
        try:
            cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
            return list(cat.search(collections=["sentinel-1-grd"], bbox=list(bb), datetime=f"{MULAI}/..",
                                   max_items=3000).items())
        except Exception as e:
            if i == 5:
                raise
            tunggu = 30 * (i + 1)
            print(f"  STAC gagal ({type(e).__name__}); coba lagi dalam {tunggu} dtk", flush=True)
            time.sleep(tunggu)


def pilih_orbit(items, bb):
    """Kelompokkan per (arah, orbit relatif); urutkan menurut cakupan blok x jumlah tanggal."""
    from shapely.geometry import box, shape
    from shapely.ops import unary_union
    b = box(*bb)
    grup = defaultdict(list)
    for it in items:
        grup[(it.properties.get("sat:orbit_state"), it.properties.get("sat:relative_orbit"))].append(it)
    skor = []
    for k, its in grup.items():
        tutup = unary_union([shape(i.geometry) for i in its]).intersection(b).area / b.area
        ntgl = len({i.datetime.date() for i in its})
        skor.append((tutup, ntgl, k, its))
    skor.sort(key=lambda x: -(x[0] * x[1]))
    return skor


def baca_stack(items, bb, grid, ntread=6):
    per_tgl, plat = {}, {}

    def kerja(it):
        tgl = it.datetime.date().isoformat()
        try:
            return tgl, baca(it, bb, grid), it.properties.get("platform", "?").upper()
        except Exception as e:
            return tgl, None, f"{it.id}: {type(e).__name__} {str(e)[:120]}"

    with ThreadPoolExecutor(ntread) as ex:
        for tgl, vh, info in ex.map(kerja, items):
            if vh is None:
                if "Error" in str(info) or ":" in str(info):
                    print("  lewati", tgl, info, flush=True)
                continue
            plat[tgl] = info
            per_tgl[tgl] = vh if tgl not in per_tgl else np.where(np.isnan(per_tgl[tgl]), vh, per_tgl[tgl])
    tgl = sorted(per_tgl)
    if not tgl:
        return None, [], {}
    return np.stack([per_tgl[t] for t in tgl]), tgl, plat


def koreksi_tanggal(VH, zona):
    """Geser tiap tanggal dengan median selisih pada piksel paling stabil (hutan/atap) -> redam beda satelit."""
    T = VH.shape[0]
    sub = VH[:, ::5, ::5].astype("float32").reshape(T, -1)
    ok = np.isfinite(sub).sum(0) >= 0.8 * T
    sub = sub[:, ok]
    if sub.shape[1] < 200:
        return np.zeros(T)
    with np.errstate(all="ignore"):
        med = np.nanmedian(sub, 0); sd = np.nanstd(sub, 0)
    ref = (sd <= np.nanpercentile(sd, 10)) & (med > -16)
    off = np.array([np.nanmedian(sub[t, ref] - med[ref]) if np.isfinite(sub[t, ref]).sum() > 50 else 0.0
                    for t in range(T)])
    off = np.nan_to_num(off)
    for t in range(T):
        if abs(off[t]) > 0.05:
            VH[t] = (VH[t].astype("float32") - off[t]).astype("float16")
    return off


# ---------------------------------------------------------------- deteksi siklus
def median3(v):
    """Median bergulir 3 titik di sepanjang waktu (abaikan NaN). v: T x N float32."""
    a = np.stack([np.roll(v, 1, 0), v, np.roll(v, -1, 0)])
    a[0, 0] = np.nan; a[2, -1] = np.nan
    with np.errstate(all="ignore"):
        m = np.nanmedian(a, 0)
    return np.where(np.isfinite(v), m, np.nan)


def deteksi(v, hari, banjir=None, rendah=None, naik=None, puncak_min=None, relatif=None):
    """v: T x N (dB), hari: T (hari sejak EPOCH). Kembalikan (tanam: N x KMAKS hari atau -1, info).
    Titik tanam dibaca dari nilai mentah (genangan singkat 1 tanggal tidak hilang),
    puncak vegetatif dari nilai yang dihaluskan median 3 titik (redam bintik)."""
    T, N = v.shape
    s = median3(v)
    with np.errstate(all="ignore"):
        frak_air = np.nanmean(np.where(np.isfinite(s), s <= -20.0, np.nan), 0)
    nval = np.isfinite(v).sum(0)
    tanam = np.full((N, KMAKS), -1, "int16")
    k = np.zeros(N, "int16")
    akhir = np.full(N, -10_000)
    bisa = (frak_air < AIR_FRAKSI) & (nval >= 0.5 * T)
    with np.errstate(all="ignore"):
        medp = np.nanmedian(v, 0)
        p25 = np.nanpercentile(v, 25, axis=0)
    if banjir is None:
        banjir = np.zeros(T, bool)
    R_ = RENDAH if rendah is None else rendah
    N_ = NAIK if naik is None else naik
    P_ = PUNCAK_MIN if puncak_min is None else puncak_min
    rel = np.zeros(N, bool) if relatif is None else relatif
    for i in range(1, T - 1):
        vi = v[i]
        # titik tanam: di bawah ambang mutlak, atau (piksel "relatif") >= 1,5 dB di bawah kuartil bawah pikselnya
        kand = bisa & np.isfinite(vi) & (hari[i] - akhir >= PISAH) & \
            ((vi <= R_) | (rel & (vi <= p25 - 1.5) & (vi <= -16.5)))
        if not kand.any():
            continue
        jendela = np.flatnonzero(np.abs(hari - hari[i]) <= 18)
        with np.errstate(all="ignore"):
            mn = np.nanmin(v[jendela], 0)
        kand &= vi <= mn + 1e-3
        if not kand.any():
            continue
        jp = np.flatnonzero((hari - hari[i] >= JEDA_PUNCAK[0]) & (hari - hari[i] <= JEDA_PUNCAK[1]))
        if len(jp) < 2:
            continue
        with np.errstate(all="ignore"):
            pk = np.nanmax(s[jp], 0)
        kand &= np.isfinite(pk) & (pk >= vi + N_) & (pk >= P_)
        if not kand.any():
            continue
        # panjang fase rendah yang tidak terputus di sekitar titik tanam (pakai nilai dihaluskan):
        # mundur/maju selama s <= titik tengah tanam-puncak. Rawa/dataran banjir tergenang berbulan-bulan -> ditolak.
        ref = vi + 0.5 * (pk - vi)          # titik tengah antara titik tanam dan puncak
        lo = np.full(N, hari[i]); hi = np.full(N, hari[i])
        terus = np.ones(N, bool)
        for j in range(i - 1, max(-1, i - 16), -1):
            terus &= ~(s[j] > ref)
            lo = np.where(terus, hari[j], lo)
        terus = np.ones(N, bool)
        for j in range(i + 1, min(T, i + 16)):
            terus &= ~(s[j] > ref)
            hi = np.where(terus, hari[j], hi)
        kand &= (hi - lo) <= GENANG_MAKS
        jm = np.flatnonzero((hari - hari[i] >= 20) & (hari - hari[i] <= 50))
        if len(jm):
            with np.errstate(all="ignore"):
                tengah = np.nanmean(v[jm], 0)
            kand &= ~(np.isfinite(tengah) & (tengah < vi - 0.5))
        # pemulihan: vegetasi tinggi yang pulih cepat = banjir sesaat, bukan padi tumbuh
        jw = np.flatnonzero((hari - hari[i] >= 8) & (hari - hari[i] <= 28))
        if len(jw):
            with np.errstate(all="ignore"):
                rr = np.nanmean(v[jw], 0)
                pulih = (rr - vi) / np.maximum(pk - vi, 0.5)
            kand &= ~((medp > VEG_MED) & np.isfinite(pulih) & (pulih > PULIH_MAKS))
        # tanggal banjir (+-1 tanggal): hanya piksel bermedian khas sawah
        if banjir[max(0, i - 1):i + 2].any():
            kand &= medp <= SAWAH_MED
        idx = np.flatnonzero(kand & (k < KMAKS))
        tanam[idx, k[idx]] = hari[i]
        k[idx] += 1
        akhir[idx] = hari[i]
    tlast = np.flatnonzero(hari >= hari[-1] - 24)
    with np.errstate(all="ignore"):
        mn_akhir = np.nanmin(v[tlast], 0)
    basah_baru = bisa & np.isfinite(mn_akhir) & (mn_akhir <= RENDAH) & (hari[-1] - akhir > PISAH)
    with np.errstate(all="ignore"):
        p90 = np.nanpercentile(s, 90, axis=0)
    return tanam, {"frak_air": frak_air, "nval": nval, "basah_baru": basah_baru, "medp": medp, "p90": p90}


def tanggal_banjir(v, tgl):
    """Tanggal ketika banyak piksel vegetasi stabil (median >= -14,5 dB) anjlok >= 5 dB serentak."""
    with np.errstate(all="ignore"):
        med = np.nanmedian(v, 0)
    stab = np.flatnonzero(med >= -14.5)
    if len(stab) < 1000:
        return np.zeros(len(tgl), bool), []
    stab = stab[:: max(1, len(stab) // 200_000)]
    # banjir = anjlok >= 5 dB LALU pulih ke <= 2 dB dari median dalam 3 tanggal berikutnya (~36 hari).
    # Kebakaran/pembukaan lahan tidak pulih, jadi tidak terhitung sebagai banjir.
    T = len(tgl)
    vs = v[:, stab]; ms = med[stab]
    F = np.zeros(T)
    for t in range(T):
        x = vs[t]
        ok = np.isfinite(x)
        if ok.sum() < 500:
            continue
        turun = ok & (x <= ms - BANJIR_DROP)
        if t + 1 < T:
            with np.errstate(all="ignore"):
                nanti = np.nanmax(vs[t + 1:min(T, t + 4)], 0)
            pulih = np.isfinite(nanti) & (nanti >= ms - 2.0)
        else:
            pulih = np.zeros_like(turun)
        F[t] = (turun & pulih).sum() / ok.sum()
    F = np.nan_to_num(F)
    dasar = np.median(F)
    b = F >= max(BANJIR_FRAK, 4 * dasar)
    return b, [(tgl[t], round(float(F[t]), 4)) for t in np.flatnonzero(b)]


def proses_blok(bid):
    r, c = map(int, bid.split("_"))
    bb = bb_blok(r, c)
    grid = from_origin(bb[0], bb[3], RES, RES)
    fitur = muat_batas()
    zona = rasterize([(f["geometry"], i + 1) for i, f in enumerate(fitur)], out_shape=(NB, NB),
                     transform=grid, fill=0, dtype="int16")
    dalam = zona > 0
    print(f"blok {bid} bb={bb}; piksel dalam 3 kabupaten: {int(dalam.sum())}", flush=True)
    os.makedirs(HASIL, exist_ok=True)
    if not dalam.any():
        return
    t0 = time.time()
    items = cari_item(bb)
    skor = pilih_orbit(items, bb)
    for tutup, ntgl, k, its in skor[:4]:
        print(f"  orbit {k}: tutup {tutup:.0%}, {ntgl} tanggal, {len(its)} item", flush=True)
    sel = np.flatnonzero(dalam.ravel())
    wc = baca_worldcover(bb, grid)
    wcs = wc.ravel()[sel] if wc is not None else np.zeros(len(sel), "uint8")
    c40 = wcs == 40                      # lahan pertanian WorldCover 2021 -> ambang dua-tingkat (lebih peka)
    print(f"  piksel lahan pertanian WorldCover: {int(c40.sum())}", flush=True)
    terbaik = {"nval": np.zeros(len(sel), "int16")}
    hasil = {}
    dipakai = []
    for tutup, ntgl, k, its in skor:
        if tutup < 0.05 or ntgl < 40:
            continue
        if dipakai and terbaik["nval"].min() >= 40:
            break
        VH, tgl, plat = baca_stack(sorted(its, key=lambda i: i.datetime), bb, grid)
        if VH is None:
            continue
        print(f"  baca orbit {k}: {len(tgl)} tanggal {tgl[0]}..{tgl[-1]} dalam {time.time()-t0:.0f} dtk", flush=True)
        off = koreksi_tanggal(VH, zona)
        print(f"  koreksi tanggal: median per satelit " +
              str({p: round(float(np.median([off[i] for i, t in enumerate(tgl) if plat.get(t) == p])), 2)
                   for p in set(plat.values())}), flush=True)
        hari = np.array([(date.fromisoformat(t) - EPOCH).days for t in tgl])
        v = VH.reshape(len(tgl), -1)[:, sel].astype("float32")
        del VH
        banjir, daftar_banjir = tanggal_banjir(v, tgl)
        print(f"  tanggal banjir terdeteksi: {daftar_banjir}", flush=True)
        tanam = np.full((len(sel), KMAKS), -1, "int16"); air = np.zeros(len(sel), "float32")
        nval = np.zeros(len(sel), "int16"); basah = np.zeros(len(sel), bool); medp = np.full(len(sel), np.nan, "float32")
        p90 = np.full(len(sel), np.nan, "float32")
        for a in range(0, len(sel), 200_000):
            b = min(len(sel), a + 200_000)
            cc = c40[a:b]
            tn, info = deteksi(v[:, a:b], hari, banjir, rendah=np.where(cc, RENDAH_PERTANIAN, RENDAH),
                               naik=np.where(cc, NAIK_PERTANIAN, NAIK), puncak_min=np.where(cc, PUNCAK_PERTANIAN, PUNCAK_MIN),
                               relatif=cc)
            tanam[a:b] = tn; air[a:b] = np.nan_to_num(info["frak_air"], nan=1)
            nval[a:b] = info["nval"]; basah[a:b] = info["basah_baru"]; medp[a:b] = info["medp"]; p90[a:b] = info["p90"]
        del v
        lebih = nval > terbaik["nval"]
        terbaik["nval"] = np.where(lebih, nval, terbaik["nval"])
        for nama, arr in (("tanam", tanam), ("frak_air", air), ("basah_baru", basah), ("medp", medp), ("p90", p90)):
            hasil[nama] = arr if nama not in hasil else np.where(lebih[:, None] if arr.ndim == 2 else lebih, arr, hasil[nama])
        hasil["orbit"] = np.where(lebih, len(dipakai) + 1, hasil.get("orbit", np.zeros(len(sel), "int8"))).astype("int8")
        dipakai.append({"orbit": f"{k[0]}-{k[1]}", "tanggal_awal": tgl[0], "tanggal_akhir": tgl[-1],
                        "n_tanggal": len(tgl), "tutup": round(tutup, 3), "banjir": daftar_banjir})
        print(f"  deteksi selesai {time.time()-t0:.0f} dtk; piksel bertanam >=1: {int((tanam[:, 0] >= 0).sum())}", flush=True)
    if not dipakai:
        print("  tidak ada orbit yang memadai", flush=True)
        return
    # versi ringkas untuk repo: hanya piksel bertanam/tergenang + luas dipantau per kecamatan
    yy, xx = np.divmod(sel, NB)
    lat = bb[3] - (yy + 0.5) * RES
    ha = (RES * 111320 * np.cos(np.radians(lat))) * (RES * 110574) / 1e4
    nz = len(fitur) + 1
    zsel = zona.ravel()[sel]
    pantau = np.bincount(zsel, weights=ha * (terbaik["nval"] >= 40), minlength=nz)
    pantau_wc40 = np.bincount(zsel, weights=ha * ((terbaik["nval"] >= 40) & (wcs == 40)), minlength=nz)
    ev = (hasil["tanam"][:, 0] >= 0) | hasil["basah_baru"]
    # audit omisi: luas piksel terpantau tanpa deteksi per zona x kelas WorldCover, dan sampel acak 1%
    # dari piksel tanpa deteksi di kelas pertanian, semak, rumput, dan rawa herba (seed tetap per blok)
    tak = (terbaik["nval"] >= 40) & ~ev
    tak_luas = np.bincount(zsel.astype("int64") * 256 + wcs, weights=ha * tak, minlength=nz * 256).reshape(nz, 256)
    rng = np.random.default_rng(20261217 + 100 * r + c)
    kand = np.flatnonzero(tak & np.isin(wcs, [20, 30, 40, 90]))
    pilih = kand[rng.random(len(kand)) < 0.01]
    np.savez_compressed(f"{HASIL}/ringkas_{bid}.npz", bid=bid, bb=np.array(bb), sel=sel[ev].astype("int32"),
                        zona=zsel[ev].astype("int16"), tanam=hasil["tanam"][ev], basah_baru=hasil["basah_baru"][ev],
                        medp=hasil["medp"][ev].astype("float16"), p90=hasil["p90"][ev].astype("float16"), wc=wcs[ev].astype("uint8"),
                        orbit=hasil["orbit"][ev], pantau=pantau, pantau_wc40=pantau_wc40,
                        tak_luas=tak_luas.astype("float32"), tak_sel=sel[pilih].astype("int32"),
                        tak_zona=zsel[pilih].astype("int16"), tak_wc=wcs[pilih].astype("uint8"),
                        tak_medp=hasil["medp"][pilih].astype("float16"), tak_air=hasil["frak_air"][pilih].astype("float16"),
                        meta=json.dumps({"orbit": dipakai, "epoch": MULAI, "worldcover": wc is not None,
                                         "dibuat": datetime.now(timezone.utc).isoformat()}))
    np.savez_compressed(f"{HASIL}/blok_{bid}.npz", bid=bid, bb=np.array(bb), sel=sel.astype("int32"),
                        zona=zona.ravel()[sel], tanam=hasil["tanam"], nval=terbaik["nval"],
                        frak_air=hasil["frak_air"].astype("float16"), basah_baru=hasil["basah_baru"],
                        orbit=hasil["orbit"], meta=json.dumps({"orbit": dipakai, "epoch": MULAI,
                                                                "dibuat": datetime.now(timezone.utc).isoformat()}))
    print(f"blok {bid} selesai {time.time()-t0:.0f} dtk", flush=True)


# ---------------------------------------------------------------- gabung
SEDANG_MED = -15.5   # di luar lahan pertanian WorldCover: median VH harus <= ini dan >= 2 siklus tanam
SEDANG_MED_BAWAH = -18.0   # ... dan >= ini (piksel didominasi air, mis. tambak, ditolak)
SEDANG_PUNCAK = -15.0      # ... dan puncak tajuk (persentil 90 VH) >= ini
SEDANG_KELAS = [20, 30, 90, 95]   # semak, rumput, rawa herba, mangrove/bekas mangrove (bukan hutan/lahan terbuka)


# Zona hulu Mahakam (pembagian wilayah Pemkab Kukar: Tabang, Kenohan, Kembang Janggut, Kota Bangun, Muara Wis,
# Muara Muntai) + Muara Kaman (lahan gambut). Dataran banjir, danau, dan gambut: banjir berulang meniru siklus padi.
ZONA_HULU = {"6403060", "6403070", "6403080", "6403150", "6403160", "6403170", "6403180"}


def saring(tanam, wc, medp, hulu=None, p90=None):
    """Tingkat kepercayaan per piksel:
      2 = tinggi : lahan pertanian WorldCover 2021, >= 1 siklus;
      1 = sedang : di luar lahan pertanian tetapi semak/rumput/rawa/bekas mangrove, >= 2 siklus,
                   median VH -18 s.d. -15,5 dB (bukan air dominan/tambak, bukan hutan) dan puncak tajuk
                   (persentil 90) >= -15 dB -> kandidat sawah baru/pasang surut di luar peta 2021;
      0 = ditolak: hutan/lahan terbuka (kawasan tambang), tambak, banjir sesaat.
    Zona hulu Mahakam: hanya lahan pertanian, >= 2 siklus, median <= -16 dB."""
    nev = (tanam >= 0).sum(1)
    medp = medp.astype("float32")
    tinggi = (nev >= 1) & (wc == 40)
    sedang = (nev >= 2) & np.isin(wc, SEDANG_KELAS) & (medp <= SEDANG_MED) & (medp >= SEDANG_MED_BAWAH)
    if p90 is not None:
        sedang &= p90.astype("float32") >= SEDANG_PUNCAK
    if hulu is not None:
        tinggi = np.where(hulu, (nev >= 2) & (wc == 40) & (medp <= -16.0), tinggi)
        sedang = np.where(hulu, False, sedang)
    return np.where(tinggi, 2, np.where(sedang, 1, 0)).astype("int8")


def gabung(sumber=None):
    fitur = muat_batas()
    nz = len(fitur) + 1
    props = [f["properties"] for f in fitur]
    os.makedirs(KELUAR, exist_ok=True)
    W, H = NKOLOM * NB, NBARIS * NB
    grid = from_origin(X0, Y1, RES, RES)
    peta_awal = np.zeros((H, W), "uint8")        # tahun pertama terdeteksi tanam (Jan-Okt): 1=2024 2=2025 3=2026
    peta_ip = np.zeros((3, H, W), "uint8")       # jumlah tanam per tahun kalender 2024, 2025, 2026
    peta_akhir = np.zeros((H, W), "uint8")       # 1 = tergenang baru, calon tanam belum terkonfirmasi
    peta_yakin = np.zeros((H, W), "uint8")       # 1 = ditolak, 2 = sedang, 3 = tinggi
    BL0 = (2023, 9)
    NBL = 48                                     # Sep 2023 .. Agu 2027
    m_tanam = np.zeros((nz, NBL)); m_panen = np.zeros((nz, NBL)); m_tanam_mentah = np.zeros((nz, NBL))
    kat = ["aktif_2024", "aktif_2025", "aktif_2026", "baru_2026_vs_2024", "berhenti_2026_vs_2024",
           "aktif_tiga_tahun", "tergenang_baru_terakhir", "ip_2024_ha_tanam", "ip_2025_ha_tanam", "ip_2026_ha_tanam",
           "ha_yakin_tinggi", "ha_yakin_sedang", "ha_ditolak", "luas_dipantau", "luas_pertanian_worldcover"]
    agg = {k: np.zeros(nz) for k in kat}
    meta_blok = {}
    e = np.datetime64(EPOCH.isoformat())
    off0 = (BL0[0] - 1970) * 12 + BL0[1] - 1
    berkas = sorted(glob.glob(sumber or f"{KELUAR}/blok/ringkas_*.npz"))
    for f in berkas:
        d = np.load(f, allow_pickle=False)
        bid = str(d["bid"]); r, c = map(int, bid.split("_"))
        meta_blok[bid] = json.loads(str(d["meta"]))
        sel = d["sel"].astype("int64"); zona = d["zona"].astype("int64"); tanam = d["tanam"].astype("int64")
        basah = d["basah_baru"].astype(bool); wc = d["wc"]; medp = d["medp"]
        agg["luas_dipantau"] += d["pantau"]; agg["luas_pertanian_worldcover"] += d["pantau_wc40"]
        yy, xx = np.divmod(sel, NB)
        Y = r * NB + yy; X = c * NB + xx
        lat = Y1 - (Y + 0.5) * RES
        ha = (RES * 111320 * np.cos(np.radians(lat))) * (RES * 110574) / 1e4
        hulu = np.isin(zona, [i + 1 for i, p in enumerate(props) if p["kode_kec"] in ZONA_HULU])
        yakin = saring(tanam, wc, medp, hulu, d["p90"] if "p90" in d.files else None)
        peta_yakin[Y, X] = np.where((tanam[:, 0] >= 0), yakin + 1, 0).astype("uint8")
        for t, kk in ((2, "ha_yakin_tinggi"), (1, "ha_yakin_sedang")):
            agg[kk] += np.bincount(zona, weights=ha * (yakin == t), minlength=nz)
        agg["ha_ditolak"] += np.bincount(zona, weights=ha * ((yakin == 0) & (tanam[:, 0] >= 0)), minlength=nz)
        ada_mentah = tanam >= 0
        ada = ada_mentah & (yakin[:, None] > 0)
        tg = np.where(ada_mentah, tanam, 0)
        dt_t = e + tg.astype("timedelta64[D]")
        dt_p = e + (tg + UMUR_PANEN).astype("timedelta64[D]")
        mi_t = dt_t.astype("datetime64[M]").astype(int) - off0
        mi_p = dt_p.astype("datetime64[M]").astype(int) - off0
        th = dt_t.astype("datetime64[Y]").astype(int) + 1970
        bl = dt_t.astype("datetime64[M]").astype(int) % 12 + 1
        zz = np.repeat(zona[:, None], tanam.shape[1], 1); hh = np.repeat(ha[:, None], tanam.shape[1], 1)
        for mi, M, msk in ((mi_t, m_tanam, ada), (mi_p, m_panen, ada), (mi_t, m_tanam_mentah, ada_mentah)):
            ok = msk & (mi >= 0) & (mi < NBL)
            np.add.at(M, (zz[ok], mi[ok]), hh[ok])
        aktif = {}
        for t in (2024, 2025, 2026):
            aktif[t] = (ada & (th == t) & (bl <= 10)).any(1)
            nt = (ada & (th == t)).sum(1)
            peta_ip[t - 2024, Y, X] = np.minimum(nt, 255).astype("uint8")
            agg[f"aktif_{t}"] += np.bincount(zona, weights=ha * aktif[t], minlength=nz)
            agg[f"ip_{t}_ha_tanam"] += np.bincount(zona, weights=ha * nt, minlength=nz)
        peta_awal[Y, X] = np.where(aktif[2024], 1, np.where(aktif[2025], 2, np.where(aktif[2026], 3, 0))).astype("uint8")
        bs = basah & ((wc == 40) | (yakin > 0))
        peta_akhir[Y, X] = bs.astype("uint8")
        agg["baru_2026_vs_2024"] += np.bincount(zona, weights=ha * (aktif[2026] & ~aktif[2024]), minlength=nz)
        agg["berhenti_2026_vs_2024"] += np.bincount(zona, weights=ha * (aktif[2024] & ~aktif[2026]), minlength=nz)
        agg["aktif_tiga_tahun"] += np.bincount(zona, weights=ha * (aktif[2024] & aktif[2025] & aktif[2026]), minlength=nz)
        agg["tergenang_baru_terakhir"] += np.bincount(zona, weights=ha * bs, minlength=nz)
    nama_bl = []
    for i in range(NBL):
        y, m = divmod(BL0[1] - 1 + i, 12)
        nama_bl.append(f"{BL0[0] + y}-{m + 1:02d}")
    with open(f"{KELUAR}/kecamatan_bulanan.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["kode_kec", "kabupaten", "kecamatan", "bulan", "ha_tanam", "ha_panen_perkiraan",
                                        "ha_tanam_tanpa_saring"])
        for z in range(1, nz):
            p = props[z - 1]
            for i in range(NBL):
                if m_tanam[z, i] or m_panen[z, i] or m_tanam_mentah[z, i]:
                    w.writerow([p["kode_kec"], p["kabupaten"], p["kecamatan"], nama_bl[i],
                                round(m_tanam[z, i], 1), round(m_panen[z, i], 1), round(m_tanam_mentah[z, i], 1)])
    with open(f"{KELUAR}/kecamatan_ringkasan.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["kode_kec", "kabupaten", "kecamatan"] + kat)
        for z in range(1, nz):
            p = props[z - 1]
            w.writerow([p["kode_kec"], p["kabupaten"], p["kecamatan"]] + [round(agg[k][z], 1) for k in kat])
    with open(f"{KELUAR}/kabupaten_tahunan.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["kabupaten", "tahun", "ha_tanam", "ha_panen_perkiraan", "ha_tanam_tanpa_saring"])
        for kab in sorted({p["kabupaten"] for p in props}):
            zs = [i + 1 for i, p in enumerate(props) if p["kabupaten"] == kab]
            for t in (2024, 2025, 2026):
                idx = [i for i, n in enumerate(nama_bl) if n.startswith(str(t))]
                w.writerow([kab, t, round(m_tanam[np.ix_(zs, idx)].sum(), 1), round(m_panen[np.ix_(zs, idx)].sum(), 1),
                            round(m_tanam_mentah[np.ix_(zs, idx)].sum(), 1)])
    for nama, arr, tag in (("peta_tahun_pertama_tanam.tif", peta_awal[None], "1=2024,2=2025,3=2026 (tanam Jan-Okt)"),
                           ("peta_jumlah_tanam_per_tahun.tif", peta_ip, "band1=2024,band2=2025,band3=2026"),
                           ("peta_tergenang_baru.tif", peta_akhir[None], "1=tergenang 24 hari terakhir, belum terkonfirmasi"),
                           ("peta_kepercayaan.tif", peta_yakin[None], "1=ditolak,2=sedang,3=tinggi (piksel pernah terdeteksi)")):
        with rasterio.open(f"{KELUAR}/{nama}", "w", driver="GTiff", width=W, height=H, count=arr.shape[0], dtype="uint8",
                           crs="EPSG:4326", transform=grid, compress="deflate", nodata=0, tiled=True) as dst:
            dst.write(arr)
            dst.update_tags(keterangan=tag, sumber="Copernicus Sentinel-1 GRD (ESA) via Microsoft Planetary Computer; ESA WorldCover 2021")
    if os.path.exists(f"{KELUAR}/peta_orbit.tif"):
        os.remove(f"{KELUAR}/peta_orbit.tif")
    json.dump({"blok": meta_blok, "aturan": {"RENDAH": RENDAH, "NAIK": NAIK, "PUNCAK_MIN": PUNCAK_MIN,
                                             "JEDA_PUNCAK": JEDA_PUNCAK, "GENANG_MAKS": GENANG_MAKS, "PISAH": PISAH,
                                             "AIR_FRAKSI": AIR_FRAKSI, "UMUR_PANEN": UMUR_PANEN, "RES": RES,
                                             "VEG_MED": VEG_MED, "PULIH_MAKS": PULIH_MAKS, "SAWAH_MED": SAWAH_MED,
                                             "BANJIR_DROP": BANJIR_DROP, "BANJIR_FRAK": BANJIR_FRAK, "SEDANG_MED": SEDANG_MED,
                                             "ZONA_HULU": sorted(ZONA_HULU), "SEDANG_MED_BAWAH": SEDANG_MED_BAWAH,
                                             "SEDANG_PUNCAK": SEDANG_PUNCAK, "SEDANG_KELAS": SEDANG_KELAS,
                                             "RENDAH_PERTANIAN": RENDAH_PERTANIAN, "NAIK_PERTANIAN": NAIK_PERTANIAN,
                                             "PUNCAK_PERTANIAN": PUNCAK_PERTANIAN},
               "dibuat": datetime.now(timezone.utc).isoformat()},
              open(f"{KELUAR}/meta_run.json", "w"), indent=1)
    print("gabung selesai:", len(meta_blok), "blok", flush=True)
    print(open(f"{KELUAR}/kabupaten_tahunan.csv").read(), flush=True)


# ---------------------------------------------------------------- diagnosa
def baca_jrc(bb, grid):
    """Kejadian air permukaan JRC GSW (0-100%, 1984-2021) pada kisi blok; None bila gagal."""
    try:
        import planetary_computer as pc
        from pystac_client import Client
        cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
        its = list(cat.search(collections=["jrc-gsw"], bbox=list(bb), max_items=10).items())
        out = np.full((NB, NB), 255, "uint8")
        for it in its:
            with rasterio.open(pc.sign(it.assets["occurrence"].href)) as src:
                tmp = np.full((NB, NB), 255, "uint8")
                reproject(rasterio.band(src, 1), tmp, dst_transform=grid, dst_crs="EPSG:4326",
                          resampling=Resampling.average, dst_nodata=255)
                out = np.where(tmp != 255, tmp, out)
        return out
    except Exception as e:
        print("JRC gagal:", type(e).__name__, str(e)[:200], flush=True)
        return None


def baca_worldcover(bb, grid):
    """Kelas ESA WorldCover 2021 (10 m) pada kisi blok, ambil kelas terbanyak (mode). None bila gagal."""
    try:
        import planetary_computer as pc
        from pystac_client import Client
        cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
        its = list(cat.search(collections=["esa-worldcover"], bbox=list(bb),
                              query={"esa_worldcover:product_version": {"eq": "2.0.0"}}, max_items=10).items())
        if not its:
            its = list(cat.search(collections=["esa-worldcover"], bbox=list(bb), max_items=10).items())
        out = np.zeros((NB, NB), "uint8")
        for it in its:
            with rasterio.open(pc.sign(it.assets["map"].href)) as src:
                tmp = np.zeros((NB, NB), "uint8")
                reproject(rasterio.band(src, 1), tmp, dst_transform=grid, dst_crs="EPSG:4326",
                          resampling=Resampling.mode, dst_nodata=0)
                out = np.where(tmp > 0, tmp, out)
        return out
    except Exception as e:
        print("WorldCover gagal:", type(e).__name__, str(e)[:200], flush=True)
        return None


def fitur_piksel(v, hari):
    """Ciri pembeda per piksel: fraksi tanggal sangat basah, episode basah terpanjang (hari)."""
    s = median3(v)
    with np.errstate(all="ignore"):
        f22 = np.nanmean(np.where(np.isfinite(s), s <= -22.0, np.nan), 0)
        f20 = np.nanmean(np.where(np.isfinite(s), s <= -20.0, np.nan), 0)
    T, N = v.shape
    run = np.zeros(N); mulai = np.full(N, np.nan); terpanjang = np.zeros(N)
    for t in range(T):
        b = np.nan_to_num(s[t], nan=0) <= -20.0
        mulai = np.where(b & np.isnan(mulai), hari[t], np.where(b, mulai, np.nan))
        dur = np.where(b, hari[t] - mulai, 0)
        terpanjang = np.maximum(terpanjang, np.nan_to_num(dur))
    return f20, f22, terpanjang


def diagnosa(bid, kec):
    """Bandingkan ciri piksel terdeteksi per kecamatan (sawah vs dataran banjir) + contoh deret."""
    global RENDAH, NAIK, PUNCAK_MIN, GENANG_MAKS
    r, c = map(int, bid.split("_"))
    bb = bb_blok(r, c)
    grid = from_origin(bb[0], bb[3], RES, RES)
    fitur = muat_batas()
    pilih = [i + 1 for i, f in enumerate(fitur) if f["properties"]["kode_kec"] in kec]
    zona = rasterize([(f["geometry"], i + 1) for i, f in enumerate(fitur)], out_shape=(NB, NB),
                     transform=grid, fill=0, dtype="int16")
    sel = np.flatnonzero(np.isin(zona.ravel(), pilih))
    jrc = baca_jrc(bb, grid)
    wc = baca_worldcover(bb, grid)
    items = cari_item(bb)
    tutup, ntgl, k, its = pilih_orbit(items, bb)[0]
    VH, tgl, plat = baca_stack(sorted(its, key=lambda i: i.datetime), bb, grid)
    koreksi_tanggal(VH, zona)
    hari = np.array([(date.fromisoformat(t) - EPOCH).days for t in tgl])
    v = VH.reshape(len(tgl), -1)[:, sel].astype("float32")
    del VH
    tn, _ = deteksi(v, hari)
    wcs = wc.ravel()[sel] if wc is not None else np.zeros(len(sel), "uint8")
    c40 = wcs == 40
    tl, _ = deteksi(v, hari, rendah=np.where(c40, -17.0, RENDAH), naik=np.where(c40, 3.5, NAIK),
                    puncak_min=np.where(c40, -19.0, PUNCAK_MIN), relatif=c40)
    th_ = lambda t: (np.datetime64(EPOCH.isoformat()) + np.where(t >= 0, t, 0).astype("timedelta64[D]")).astype("datetime64[Y]").astype(int) + 1970
    zk0 = zona.ravel()[sel]
    acak = {}
    for z in pilih:
        nm = fitur[z - 1]["properties"]["kecamatan"]
        m = c40 & (zk0 == z)
        if m.any():
            acak[nm] = {"n_piksel_pertanian": int(m.sum()),
                        "asli_frak_ada_tanam": round(float((tn[m, 0] >= 0).mean()), 3),
                        "duatingkat_frak_ada_tanam": round(float((tl[m, 0] >= 0).mean()), 3),
                        "asli_tanam_2025_per_piksel": round(float(((tn[m] >= 0) & (th_(tn[m]) == 2025)).sum(1).mean()), 3),
                        "duatingkat_tanam_2025_per_piksel": round(float(((tl[m] >= 0) & (th_(tl[m]) == 2025)).sum(1).mean()), 3)}
    f20, f22, panjang = fitur_piksel(v, hari)
    jr = jrc.ravel()[sel].astype(float) if jrc is not None else np.full(len(sel), np.nan)
    jr[jr == 255] = np.nan
    zk = zona.ravel()[sel]
    nev = (tn >= 0).sum(1); nevl = (tl >= 0).sum(1)
    out = {"blok": bid, "orbit": str(k), "n_tanggal": len(tgl), "jrc_ada": jrc is not None, "per_kec": {}, "pertanian_wc": acak}
    q = lambda x: [round(float(y), 3) for y in np.nanpercentile(x, [10, 25, 50, 75, 90])] if np.isfinite(x).any() else []
    for z in pilih:
        nm = fitur[z - 1]["properties"]["kecamatan"]
        for g, m in (("terdeteksi", (zk == z) & (nev > 0)), ("longgar_saja", (zk == z) & (nev == 0) & (nevl > 0))):
            if not m.any():
                continue
            kls = {}
            if wc is not None:
                w_ = wc.ravel()[sel][m]
                for kv in (10, 20, 30, 40, 50, 60, 80, 90, 95):
                    if (w_ == kv).any():
                        kls[str(kv)] = round(float((w_ == kv).mean()), 3)
            out["per_kec"][f"{nm}|{g}"] = {"n": int(m.sum()), "worldcover": kls, "f20": q(f20[m]), "f22": q(f22[m]),
                                          "basah_terpanjang_hari": q(panjang[m]), "jrc": q(jr[m]),
                                          "n_tanam": q(nev[m] if g == "terdeteksi" else nevl[m])}
    if wc is not None:
        for z in pilih:
            nm = fitur[z - 1]["properties"]["kecamatan"]
            w_ = wc.ravel()[sel][zk == z]
            out["per_kec"][f"{nm}|semua_piksel"] = {"n": int(len(w_)), "worldcover": {str(kv): round(float((w_ == kv).mean()), 3)
                                                     for kv in (10, 20, 30, 40, 50, 60, 80, 90, 95) if (w_ == kv).any()}}
    os.makedirs(f"{KELUAR}/uji", exist_ok=True)
    json.dump(out, open(f"{KELUAR}/uji/diag2_{bid}.json", "w"), indent=1)
    print(json.dumps(out, indent=1), flush=True)
    rng = np.random.default_rng(0)
    yy, xx = np.divmod(sel, NB)
    with open(f"{KELUAR}/uji/diag2_{bid}_deret.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["grup", "kecamatan", "lon", "lat", "jrc", "f22", "panjang", "tanam"] + tgl)
        for z in pilih:
            nm = fitur[z - 1]["properties"]["kecamatan"]
            for g, m in (("terdeteksi", (zk == z) & (nev > 0)), ("longgar_saja", (zk == z) & (nev == 0) & (nevl > 0)),
                         ("wc40_acak", (zk == z) & c40)):
                idx = np.flatnonzero(m)
                for j in (rng.choice(idx, min(40, len(idx)), replace=False) if len(idx) else []):
                    w.writerow([g, nm, round(bb[0] + (xx[j] + 0.5) * RES, 5), round(bb[3] - (yy[j] + 0.5) * RES, 5),
                                "" if np.isnan(jr[j]) else int(jr[j]), round(float(f22[j]), 3), int(panjang[j]),
                                ";".join(str(x) for x in (tn[j] if g == "terdeteksi" else tl[j]) if x >= 0)] +
                               [round(float(x), 1) if np.isfinite(x) else "" for x in v[:, j]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("perintah", choices=["rencana", "blok", "gabung", "diagnosa"])
    ap.add_argument("--kec", default="")
    ap.add_argument("--id")
    a = ap.parse_args()
    if a.perintah == "rencana":
        rencana()
    elif a.perintah == "blok":
        proses_blok(a.id)
    elif a.perintah == "diagnosa":
        diagnosa(a.id, a.kec.split(","))
    else:
        gabung()


if __name__ == "__main__":
    main()
