"""
Verifikasi referensi paper BESTARI ke Crossref (metadata resmi penerbit) dan OpenAlex (status indeks jurnal).
Keluaran: arsip/kaltim_padi/rujukan/referensi_cek.json
"""
import json, os, time, urllib.parse

import requests

UA = {"User-Agent": "arsip-realtime-indonesia/1.0 (mailto:322537287+mrafiraamadhan@users.noreply.github.com)"}
DOI = [
    "10.1016/j.rse.2011.05.028", "10.3390/rs61110773", "10.1080/2150704X.2016.1225172", "10.3390/rs11070887",
    "10.3390/rs9020119", "10.1016/j.jag.2018.07.022", "10.1016/j.isprsjprs.2016.05.010", "10.3390/rs11141666",
    "10.1109/LGRS.2018.2865816", "10.1109/TGRS.2017.2765248", "10.1080/01431161.2017.1420938", "10.3390/rs9050440",
    "10.3390/rs14164101", "10.5194/hess-21-2579-2017", "10.1016/j.erss.2020.101476", "10.1007/s11273-011-9244-4",
    "10.1016/j.jssas.2012.05.002", "10.3390/ijgi9110663", "10.1080/23276665.2014.911489", "10.3390/rs10081200",
]
JUDUL = [
    "Mapping Paddy Rice in Rice-Wetland Coexistence Zone by Integrating Sentinel-1 and Sentinel-2 Data",
    "Unsupervised mapping of rice paddy fields and their inundation patterns using Sentinel-1 SAR images and GIS",
    "Penggunaan Systematic Point Sample Sebagai Area Master Frame dalam Mengestimasi Luas Panen Padi",
    "Evaluasi Pelaksanaan Cetak Sawah di Provinsi Kalimantan Barat",
    "Kebijakan Menuju Kemandirian Beras di Kabupaten Banyumas Jawa Tengah",
    "area sampling frame paddy harvest area BPS simulation accuracy",
    "ketahanan pangan beras Kalimantan Timur",
    "pemetaan lahan sawah Sentinel-1 Indonesia",
    "fase pertumbuhan padi Sentinel-1 backscatter VH",
    "alih fungsi lahan sawah Kalimantan Timur",
    "lubang bekas tambang batubara Kalimantan Timur",
    "swasembada beras cetak sawah evaluasi",
]


def ringkas(m):
    a = [f"{x.get('family', '')}, {x.get('given', '')}".strip(", ") for x in m.get("author", [])]
    return {"doi": m.get("DOI"), "judul": (m.get("title") or [""])[0], "penulis": a,
            "jurnal": (m.get("container-title") or [""])[0], "issn": m.get("ISSN", []),
            "tahun": (m.get("issued", {}).get("date-parts") or [[None]])[0][0], "volume": m.get("volume"),
            "nomor": m.get("issue"), "halaman": m.get("page"), "artikel": m.get("article-number"),
            "tipe": m.get("type"), "penerbit": m.get("publisher")}


def openalex_sumber(issn):
    for s in issn:
        try:
            r = requests.get(f"https://api.openalex.org/sources/issn:{s}", headers=UA, timeout=30)
            if r.status_code == 200:
                j = r.json()
                return {k: j.get(k) for k in ("display_name", "is_in_doaj", "is_indexed_in_scopus", "is_core",
                                              "host_organization_name", "type", "issn") if k in j}
        except Exception:
            pass
    return None


def main():
    out = {"doi": [], "cari": []}
    for d in DOI:
        try:
            r = requests.get(f"https://api.crossref.org/works/{urllib.parse.quote(d)}", headers=UA, timeout=30)
            if r.status_code != 200:
                out["doi"].append({"doi": d, "galat": r.status_code}); print(d, "HTTP", r.status_code, flush=True); continue
            m = ringkas(r.json()["message"])
            m["openalex_sumber"] = openalex_sumber(m["issn"])
            out["doi"].append(m); print(json.dumps(m, ensure_ascii=False)[:400], flush=True)
        except Exception as e:
            out["doi"].append({"doi": d, "galat": str(e)[:200]})
        time.sleep(0.5)
    for q in JUDUL:
        try:
            r = requests.get("https://api.crossref.org/works", params={"query.bibliographic": q, "rows": 5}, headers=UA, timeout=30)
            hasil = [ringkas(m) for m in r.json()["message"]["items"]]
            for h in hasil[:3]:
                h["openalex_sumber"] = openalex_sumber(h["issn"])
            out["cari"].append({"kueri": q, "hasil": hasil})
            print("KUERI", q, "->", [(h["doi"], h["judul"][:80], h["jurnal"]) for h in hasil], flush=True)
        except Exception as e:
            out["cari"].append({"kueri": q, "galat": str(e)[:200]})
        time.sleep(0.5)
    os.makedirs("arsip/kaltim_padi/rujukan", exist_ok=True)
    json.dump(out, open("arsip/kaltim_padi/rujukan/referensi_cek.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
