"""
Verifikasi referensi paper BESTARI ke Crossref (metadata resmi penerbit) dan OpenAlex (status indeks jurnal).
Keluaran: arsip/kaltim_padi/rujukan/referensi_cek2.json
"""
import json, os, time, urllib.parse

import requests

UA = {"User-Agent": "arsip-realtime-indonesia/1.0 (mailto:322537287+mrafiraamadhan@users.noreply.github.com)"}
DOI = [
    "10.1371/journal.pone.0296262", "10.11137/1982-3908_2024_47_55638", "10.1051/bioconf/202411902006",
    "10.1038/nature20584", "10.1080/22797254.2025.2484711", "10.3390/agriculture14030345",
    "10.21082/akp.v17n2.2019.123-137", "10.29244/ijsa.v6i1p41-49", "10.29244/jkebijakan.v11i1.53470",
    "10.21082/ip.v29n2.2020.p95-110", "10.25181/jppt.v19i2.1569", "10.21009/jsa.06105", "10.14710/elipsoida.2021.10729",
    "10.5304/jafscd.2026.152.007",
]
JUDUL = [
    "Strategi Pemenuhan Kebutuhan Pangan di Ibu Kota Nusantara (IKN) Kalimantan Timur",
    "system dynamics rice production consumption East Kalimantan capital relocation",
    "Sentinel-1 paddy rice Indonesia remote sensing earth sciences",
    "rawa lebak padi Kalimantan produktivitas banjir",
    "lahan sawah dilindungi alih fungsi kebijakan pengendalian",
    "luas baku sawah Indonesia citra satelit",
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
    json.dump(out, open("arsip/kaltim_padi/rujukan/referensi_cek2.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
