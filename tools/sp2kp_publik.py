"""
Cari parameter endpoint publik SP2KP (average-price-komoditas-public, average-price-public)
dari halaman yang memanggilnya, lalu uji beberapa kombinasi untuk Kalimantan Timur (kode 64).
Keluaran: arsip/kaltim_padi/sumber/sp2kp_publik.json
"""
import json, os, re, time
from urllib.parse import urljoin

import requests

OUT = "arsip/kaltim_padi/sumber"
S = requests.Session(); S.headers.update({"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)",
                                           "Origin": "https://sp2kp.kemendag.go.id", "Referer": "https://sp2kp.kemendag.go.id/"})
ROOT = "https://sp2kp.kemendag.go.id/"
API = "https://api-sp2kp.kemendag.go.id/report/api/"


def get(u, **kw):
    try:
        return S.get(u, timeout=60, **kw)
    except Exception as e:  # noqa: BLE001
        print("GAGAL", u, type(e).__name__, flush=True)
        return None


def main():
    hasil = {"konteks": [], "uji": []}
    r = get(ROOT)
    utama = re.findall(r"/_nuxt/([A-Za-z0-9_\-]+\.js)", r.text)
    calon = set(utama) | {"ByQCi9Zb.js", "BTXxYByR.js", "CEIdjSGG.js", "T0RYAQZe.js"}
    # ikuti satu tingkat impor dari bundel utama untuk halaman statistik dan beranda
    for c in list(calon):
        rr = get(urljoin(ROOT, "/_nuxt/" + c))
        if rr is None or not rr.ok:
            continue
        for m in re.finditer(r"komoditasPublic\(|fetchDataPublic\(", rr.text):
            hasil["konteks"].append({"chunk": c, "teks": rr.text[max(0, m.start() - 700): m.end() + 500]})
        time.sleep(0.1)
    print("konteks", len(hasil["konteks"]), flush=True)
    kombinasi = [
        {}, {"kode_provinsi": "64"}, {"tanggal": "2025-03-17", "kode_provinsi": "64"},
        {"tanggal": "2025-03-17", "kode_provinsi": "64", "komoditas_id": 1},
        {"start_date": "2025-03-01", "end_date": "2025-03-31", "kode_provinsi": "64"},
        {"tanggal_awal": "2025-03-01", "tanggal_akhir": "2025-03-31", "kode_provinsi": "64"},
        {"kode_kab_kota": "6403"}, {"kode_kab_kota": "6403", "tanggal": "2025-03-17"},
        {"page": 2, "per_page": 50, "kode_provinsi": "64"}, {"limit": 1000, "kode_provinsi": "64"},
    ]
    for ep in ["average-price-komoditas-public", "average-price-public"]:
        for prm in kombinasi:
            rr = get(API + ep, params=prm)
            if rr is None:
                continue
            ringkas = {"endpoint": ep, "param": prm, "status": rr.status_code}
            try:
                j = rr.json()
                data = j.get("data") if isinstance(j, dict) else j
                ringkas["kunci"] = list(j.keys()) if isinstance(j, dict) else None
                ringkas["n"] = len(data) if isinstance(data, list) else None
                if isinstance(data, list) and data:
                    d0 = data[0]
                    ringkas["kolom"] = list(d0.keys())
                    ringkas["contoh"] = {k: d0[k] for k in list(d0)[:12] if not isinstance(d0[k], (dict, list))}
                    ringkas["tanggal"] = sorted({str(x.get("tanggal")) for x in data if isinstance(x, dict)})[:5]
                    ringkas["wilayah"] = sorted({str(x.get("nama_kab_kota")) for x in data if isinstance(x, dict)})[:10]
                    ringkas["komoditas"] = sorted({str((x.get("komoditas") or {}).get("nama")) if isinstance(x.get("komoditas"), dict) else str(x.get("komoditas")) for x in data if isinstance(x, dict)})[:15]
                ringkas["meta"] = {k: v for k, v in j.items() if k != "data"} if isinstance(j, dict) else None
            except ValueError:
                ringkas["awal"] = rr.text[:300]
            hasil["uji"].append(ringkas)
            print(ep, prm, rr.status_code, ringkas.get("n"), ringkas.get("wilayah"), flush=True)
            time.sleep(0.5)
    os.makedirs(OUT, exist_ok=True)
    json.dump(hasil, open(f"{OUT}/sp2kp_publik.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
