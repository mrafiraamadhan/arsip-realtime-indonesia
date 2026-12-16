"""
Penjajakan untuk pemantauan padi Kukar, Paser, PPU (Kalimantan Timur) dari Sentinel-1.

1. Batas kecamatan tiga kabupaten (COD-AB Indonesia di HDX, berkode BPS/Kemendagri; cadangan geoBoundaries).
2. Inventaris Sentinel-1 GRD sejak 2024: lintasan (orbit relatif + arah), jumlah tanggal, satelit,
   dan persentase luas tiap kabupaten yang tertutup jejak lintasan itu.
3. Cek koleksi sentinel-1-rtc (tanggal terakhir) sebagai alternatif.

Keluaran: arsip/kaltim_padi/batas_kecamatan.geojson, arsip/kaltim_padi/uji/inventaris_s1.json
"""
import io, json, os, re, sys, zipfile
from collections import defaultdict

import requests
from shapely.geometry import shape, mapping
from shapely.ops import unary_union

UA = {"User-Agent": "arsip-realtime-indonesia (riset statistik; github.com/mrafiraamadhan)"}
KAB = {"6401": "Paser", "6403": "Kutai Kartanegara", "6409": "Penajam Paser Utara"}
KELUAR = "arsip/kaltim_padi"


def dari_hdx():
    import shapefile
    meta = requests.get("https://data.humdata.org/api/3/action/package_show?id=cod-ab-idn", headers=UA, timeout=60).json()
    res = meta["result"]["resources"]
    res = sorted(res, key=lambda r: 0 if "shp" in (r.get("format") or "").lower() else 1)
    for r in res:
        url = r["url"]
        if not ("shp" in (r.get("format") or "").lower()):
            continue
        print("  unduh", url, flush=True)
        try:
            z = zipfile.ZipFile(io.BytesIO(requests.get(url, headers=UA, timeout=900).content))
        except Exception as e:
            print("  gagal", url, e, flush=True); continue
        shp = [n for n in z.namelist() if n.lower().endswith(".shp")]
        print("  isi zip:", shp, flush=True)
        nama = [n for n in shp if re.search(r"adm(in)?_?3|level_?3", n.lower())]
        if not nama:
            continue
        b = nama[0][:-4]
        sf = shapefile.Reader(shp=io.BytesIO(z.read(b + ".shp")), dbf=io.BytesIO(z.read(b + ".dbf")))
        kol = [f[0] for f in sf.fields[1:]]
        print("  adm3:", nama[0], kol, flush=True)
        low = {k.lower(): k for k in kol}
        kpc = low.get("adm3_srcid") or next((low[k] for k in low if re.fullmatch(r"adm3_?pcode", k)), None)
        knm = next((low[k] for k in ("adm3_en", "adm3_name", "adm3_id", "adm3_ref", "name") if k in low), None)
        print("  kolom kode/nama:", kpc, knm, flush=True)
        out, contoh = [], []
        for sr in sf.iterShapeRecords():
            p = dict(zip(kol, sr.record))
            kode = re.sub(r"\D", "", str(p.get(kpc) or ""))
            if len(contoh) < 3:
                contoh.append(p)
            if kode[:4] in KAB:
                out.append({"type": "Feature", "geometry": sr.shape.__geo_interface__,
                            "properties": {"kode_kec": kode, "kode_kab": kode[:4], "kabupaten": KAB[kode[:4]],
                                           "kecamatan": str(p.get(knm) or "").strip()}})
        print("  contoh rekaman:", contoh, flush=True)
        if out:
            return out, "COD-AB Indonesia (BPS) via HDX, " + nama[0]
    return None, None


def dari_geoboundaries():
    def unduh(level, rilis):
        r = requests.get(f"https://www.geoboundaries.org/api/current/{rilis}/IDN/{level}/", headers=UA, timeout=60)
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            print(f"  geoBoundaries {rilis} {level}: HTTP {r.status_code}", flush=True)
            return None
        m = r.json()
        return requests.get(m.get("simplifiedGeometryGeoJSON") or m["gjDownloadURL"], headers=UA, timeout=600).json()
    adm2 = unduh("ADM2", "gbOpen") or unduh("ADM2", "gbHumanitarian")
    adm3 = unduh("ADM3", "gbHumanitarian") or unduh("ADM3", "gbOpen")
    if not adm2 or not adm3:
        return None, None
    cari = {"Paser": "6401", "Kutai Kartanegara": "6403", "Penajam Paser Utara": "6409"}
    poli = {}
    for f in adm2["features"]:
        n = f["properties"]["shapeName"]
        for k, kode in cari.items():
            if re.sub(r"[^a-z]", "", n.lower()) == re.sub(r"[^a-z]", "", k.lower()):
                poli[kode] = shape(f["geometry"]).buffer(0)
    print("ADM2 ditemukan:", {k: v.area for k, v in poli.items()}, flush=True)
    out = []
    for f in adm3["features"]:
        g = shape(f["geometry"]).buffer(0)
        for kode, p in poli.items():
            if p.contains(g.representative_point()):
                out.append({"type": "Feature", "geometry": mapping(g),
                            "properties": {"kode_kec": "", "kode_kab": kode, "kabupaten": KAB[kode],
                                           "kecamatan": f["properties"]["shapeName"]}})
    return out, "geoBoundaries (gbOpen ADM2 + gbHumanitarian ADM3)"


def main():
    os.makedirs(f"{KELUAR}/uji", exist_ok=True)
    fitur, sumber = dari_hdx()
    if not fitur:
        fitur, sumber = dari_geoboundaries()
    if not fitur:
        sys.exit("Batas kecamatan tidak didapat.")
    for f in fitur:
        f["geometry"] = mapping(shape(f["geometry"]).buffer(0).simplify(0.0003))
    per = defaultdict(list)
    for f in fitur:
        per[f["properties"]["kabupaten"]].append(f["properties"]["kecamatan"])
    print("Sumber batas:", sumber, flush=True)
    for k, v in per.items():
        print(f"  {k}: {len(v)} kecamatan -> {sorted(v)}", flush=True)
    json.dump({"type": "FeatureCollection", "atribusi": sumber, "features": fitur},
              open(f"{KELUAR}/batas_kecamatan.geojson", "w"))

    kab = {k: unary_union([shape(f["geometry"]) for f in fitur if f["properties"]["kabupaten"] == k]) for k in per}
    semua = unary_union(list(kab.values()))
    bb = [round(x, 3) for x in semua.bounds]
    print("BB tiga kabupaten:", bb, flush=True)

    import planetary_computer as pc
    from pystac_client import Client
    cat = Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)
    items = list(cat.search(collections=["sentinel-1-grd"], bbox=bb, datetime="2024-01-01/..", max_items=5000).items())
    print(f"GRD: {len(items)} item", flush=True)
    grup = defaultdict(lambda: {"tanggal": set(), "platform": defaultdict(int), "jejak": [], "jam_utc": set()})
    for it in items:
        p = it.properties
        g = grup[(p.get("sat:orbit_state"), p.get("sat:relative_orbit"))]
        g["tanggal"].add(it.datetime.date().isoformat())
        g["platform"][p.get("platform", "?")] += 1
        g["jejak"].append(shape(it.geometry))
        g["jam_utc"].add(it.datetime.strftime("%H:%M"))
    hasil = []
    for (arah, orb), g in sorted(grup.items(), key=lambda x: -len(x[1]["tanggal"])):
        jejak = unary_union(g["jejak"])
        tutup = {k: round(100 * v.intersection(jejak).area / v.area, 1) for k, v in kab.items()}
        tg = sorted(g["tanggal"])
        per_th = defaultdict(int)
        for t in tg:
            per_th[t[:4]] += 1
        r = {"arah": arah, "orbit": orb, "n_tanggal": len(tg), "pertama": tg[0], "terakhir": tg[-1],
             "tanggal_per_tahun": dict(per_th), "platform": dict(g["platform"]), "tutup_persen": tutup,
             "jam_utc": sorted(g["jam_utc"])[:6]}
        hasil.append(r)
        print(json.dumps(r), flush=True)
    rtc = {}
    try:
        it_rtc = list(cat.search(collections=["sentinel-1-rtc"], bbox=bb, datetime="2025-06-01/..", max_items=500).items())
        tg = sorted({i.datetime.date().isoformat() for i in it_rtc})
        rtc = {"n_item": len(it_rtc), "pertama": tg[0] if tg else None, "terakhir": tg[-1] if tg else None}
    except Exception as e:
        rtc = {"galat": str(e)[:200]}
    print("RTC:", rtc, flush=True)
    luas = {k: round(v.area * 111.32 * 110.57 * 0.9998, 0) for k, v in kab.items()}
    json.dump({"sumber_batas": sumber, "bb": bb, "luas_km2_kira": luas, "lintasan": hasil, "rtc": rtc,
               "jumlah_kecamatan": {k: len(v) for k, v in per.items()}},
              open(f"{KELUAR}/uji/inventaris_s1.json", "w"), indent=1)


if __name__ == "__main__":
    main()
