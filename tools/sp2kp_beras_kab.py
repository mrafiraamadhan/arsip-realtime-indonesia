"""
Ambil harga beras SP2KP (endpoint publik average-price-public) per kabupaten/kota di Kaltim,
sampel mingguan (setiap Rabu) Januari 2024 s.d. kini.
Kode wilayah mengikuti Kemendagri: 6401 Paser, 6402 Kutai Kartanegara, 6409 Penajam Paser Utara,
6471 Balikpapan, 6472 Samarinda.
Keluaran: arsip/kaltim_padi/sumber/sp2kp_beras_kab.json.gz
"""
import datetime as dt, gzip, json, os, time

import requests

OUT = "arsip/kaltim_padi/sumber"
API = "https://api-sp2kp.kemendag.go.id/report/api/average-price-public"
S = requests.Session(); S.headers.update({"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)",
                                           "Origin": "https://sp2kp.kemendag.go.id", "Referer": "https://sp2kp.kemendag.go.id/"})
KAB = ["6401", "6402", "6409", "6471", "6472"]


def get(prm):
    for i in range(3):
        try:
            r = S.get(API, params=prm, timeout=60)
            if r.status_code == 200:
                return r.json()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(2 * (i + 1))
    return None


def main():
    os.makedirs(OUT, exist_ok=True)
    uji_hal = {}
    base = {"tanggal": "2025-03-19", "kode_provinsi": "64", "komoditas_id": 1}
    for nama in ["page", "halaman", "pageNumber", "current_page"]:
        j = get({**base, nama: 2})
        uji_hal[nama] = None if j is None else [x.get("id") for x in j.get("data", [])][:3]
    j1 = get(base); uji_hal["tanpa"] = None if j1 is None else [x.get("id") for x in j1.get("data", [])][:3]
    print("uji halaman", uji_hal, flush=True)
    hasil = {"uji_halaman": uji_hal, "data": []}
    tgl = dt.date(2024, 1, 3)
    while tgl <= dt.date.today():
        for k in KAB:
            j = get({"tanggal": tgl.isoformat(), "kode_kab_kota": k, "komoditas_id": 1})
            if j is None:
                hasil["data"].append({"tanggal": tgl.isoformat(), "kab": k, "gagal": True})
                continue
            rows = j.get("data", [])
            hasil["data"].append({"tanggal": tgl.isoformat(), "kab": k, "total": (j.get("meta") or {}).get("total"),
                                  "rows": [{kk: v for kk, v in r.items() if not isinstance(v, (dict, list))} |
                                           {"komoditas_nama": (r.get("komoditas") or {}).get("nama") if isinstance(r.get("komoditas"), dict) else None,
                                            "variant_nama": (r.get("variant") or {}).get("nama") if isinstance(r.get("variant"), dict) else None}
                                           for r in rows]})
            time.sleep(0.25)
        tgl += dt.timedelta(days=7)
    with gzip.open(f"{OUT}/sp2kp_beras_kab.json.gz", "wt", encoding="utf-8") as f:
        json.dump(hasil, f, ensure_ascii=False)
    n = sum(len(x.get("rows", [])) for x in hasil["data"]); g = sum(1 for x in hasil["data"] if x.get("gagal"))
    print("permintaan", len(hasil["data"]), "baris", n, "gagal", g, flush=True)


if __name__ == "__main__":
    main()
