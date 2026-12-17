"""
Ambil data pembanding untuk kalender panen radar Kaltim:
  A. BRS BPS Kaltim Februari 2026 (angka tetap 2025): luas panen bulanan 2024-2025.
  B. PIHPS BI: harga beras harian Provinsi Kalimantan Timur (pasar tradisional, dan produsen bila ada), 2023-09 s.d. kini.
  C. SP2KP Kemendag: telusuri endpoint API publik dari bundel JavaScript situsnya.
Keluaran: arsip/kaltim_padi/sumber/
"""
import datetime as dt, gzip, io, json, os, re, subprocess, sys, time
from urllib.parse import urljoin

import requests

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pypdf"], check=False)
from pypdf import PdfReader  # noqa: E402

OUT = "arsip/kaltim_padi/sumber"
UA = {"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)"}
S = requests.Session(); S.headers.update(UA)
log = {}


def get(url, **kw):
    try:
        r = S.get(url, timeout=90, **kw)
        return r
    except Exception as e:  # noqa: BLE001
        print("GAGAL", url[:120], type(e).__name__, flush=True)
        return None


def bps_brs():
    halaman = "https://kaltim.bps.go.id/id/pressrelease/2026/02/02/1227/luas-panen-dan-produksi-padi-di-provinsi-kalimantan-timur-2025--angka-tetap-.html"
    hasil = {}
    en = ("https://kaltim.bps.go.id/en/pressrelease/2026/02/02/1227/in-2025-the-rice-harvest-area-will-reach-66-52-"
          "thousand-hectares-with-rice-production-of-270-87-thousand-tons-of-dry-milled-grain-gkg-.html")
    for url in [en, halaman]:
        r = get(url)
        if r is None:
            continue
        m = re.findall(r"https://web-?api\.bps\.go\.id/download\.php\?f=[^\"'<>\s\\]+", r.text)
        hasil[url] = {"status": r.status_code, "tautan": len(m)}
        if not m:
            continue
        pdf = get(m[0].replace("&amp;", "&"))
        if pdf is None or not pdf.content.startswith(b"%PDF"):
            hasil[url]["pdf"] = "bukan pdf"
            continue
        teks = []
        for i, p in enumerate(PdfReader(io.BytesIO(pdf.content)).pages):
            teks.append(f"\n===== halaman {i + 1} =====\n{p.extract_text() or ''}")
        open(f"{OUT}/bps_brs_padi_kaltim_2025.txt", "w").write("".join(teks))
        hasil[url]["pdf"] = len(pdf.content)
        break
    log["bps_brs"] = hasil
    print("BPS", hasil, flush=True)


def pihps():
    base = "https://www.bi.go.id/hargapangan/WebSite/TabelHarga/"
    info = {}
    r = get(base + "GetRefPriceType"); pt = r.json() if r is not None and r.ok else []
    r = get(base + "GetRefProvince"); prov = r.json() if r is not None and r.ok else []
    json.dump({"price_type": pt, "province": prov}, open(f"{OUT}/pihps_ref.json", "w"), ensure_ascii=False)
    daftar_prov = prov.get("data", prov) if isinstance(prov, dict) else prov
    kaltim = [p for p in daftar_prov if "timur" in str(p.get("name", "")).lower() and "kalimantan" in str(p.get("name", "")).lower()]
    info["kaltim"] = kaltim
    daftar_pt = pt.get("data", pt) if isinstance(pt, dict) else pt
    if not kaltim:
        log["pihps"] = info; print("PIHPS tanpa Kaltim", str(prov)[:300], flush=True); return
    pid = kaltim[0]["id"]
    for t in daftar_pt:
        tid = t.get("id")
        r = get(base + "GetRefCommodityAndCategory", params={"price_type_id": tid})
        kom = r.json() if r is not None and r.ok else []
        kom = kom.get("data", kom) if isinstance(kom, dict) else kom
        json.dump(kom, open(f"{OUT}/pihps_komoditas_pt{tid}.json", "w"), ensure_ascii=False)
        pilih = [k["id"] for k in kom if re.search(r"beras|gabah", str(k.get("name", "")), re.I)]
        info[f"pt{tid}"] = {"nama": t.get("name"), "komoditas": [k.get("name") for k in kom if k["id"] in pilih]}
        if not pilih:
            continue
        semua = []
        mulai = dt.date(2023, 9, 1); akhir = dt.date.today()
        while mulai <= akhir:
            sampai = min(mulai + dt.timedelta(days=89), akhir)
            prm = {"price_type_id": tid, "comcat_id": ",".join(map(str, pilih)), "province_id": pid,
                   "regency_id": "", "market_id": "", "tipe_laporan": 1,
                   "start_date": mulai.isoformat(), "end_date": sampai.isoformat()}
            r = get(base + "GetGridDataDaerah", params=prm)
            if r is not None and r.ok:
                try:
                    semua.append({"dari": prm["start_date"], "sampai": prm["end_date"], "data": r.json()})
                except ValueError:
                    semua.append({"dari": prm["start_date"], "error": r.text[:300]})
            else:
                semua.append({"dari": prm["start_date"], "status": None if r is None else r.status_code})
            mulai = sampai + dt.timedelta(days=1)
            time.sleep(1.0)
        with gzip.open(f"{OUT}/pihps_kaltim_pt{tid}.json.gz", "wt", encoding="utf-8") as f:
            json.dump(semua, f, ensure_ascii=False)
        info[f"pt{tid}"]["potongan"] = len(semua)
        print("PIHPS pt", tid, t.get("name"), len(pilih), "komoditas", len(semua), "potongan", flush=True)
    log["pihps"] = info


def sp2kp():
    r = get("https://sp2kp.kemendag.go.id/")
    if r is None:
        return
    js = sorted(set(urljoin(r.url, s) for s in re.findall(r"""(?:src|href)=["'](/_nuxt/[^"']+\.js)["']""", r.text)))
    temuan = {}
    for u in js[:80]:
        rr = get(u)
        if rr is None or not rr.ok:
            continue
        t = rr.text
        for m in re.finditer(r"api-sp2kp\.kemendag\.go\.id[^\"'`\s]*|[\"'`](/(?:api|report|laporan|harga|public|dashboard|master|statistik)[A-Za-z0-9_\-/]*)[\"'`]", t):
            k = m.group(0).strip("\"'`")
            if k not in temuan:
                temuan[k] = t[max(0, m.start() - 160): m.end() + 160]
    json.dump({"skrip": js, "temuan": temuan}, open(f"{OUT}/sp2kp_endpoint.json", "w"), ensure_ascii=False, indent=1)
    log["sp2kp"] = {"skrip": len(js), "temuan": len(temuan)}
    print("SP2KP skrip", len(js), "temuan", len(temuan), flush=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in (bps_brs, pihps, sp2kp):
        try:
            f()
        except Exception as e:  # noqa: BLE001
            log[f.__name__ + "_error"] = repr(e)[:500]
            print("ERROR", f.__name__, repr(e)[:300], flush=True)
    json.dump(log, open(f"{OUT}/laporan_ambil.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
