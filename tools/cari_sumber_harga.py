"""
Telusuri sumber harga beras dan gabah yang bisa dikaitkan dengan kalender panen radar
(PIHPS BI, Panel Harga Bapanas, SP2KP Kemendag, dataset harga produsen Bapanas).

Untuk tiap halaman: simpan HTML, ambil skrip JS yang dimuat halaman, lalu catat alamat
yang tampak seperti endpoint data. Untuk halaman dataset Bapanas: coba unduh tautan CSV/XLSX/JSON.
Keluaran: arsip/kaltim_padi/sumber/
"""
import gzip, json, os, re
from urllib.parse import urljoin

import requests

OUT = "arsip/kaltim_padi/sumber"
UA = {"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)"}
HALAMAN = {
    "pihps": "https://www.bi.go.id/hargapangan/TabelHarga/PasarTradisionalDaerah",
    "panelharga": "https://panelharga.badanpangan.go.id/",
    "sp2kp": "https://sp2kp.kemendag.go.id/",
    "bapanas_produsen": "https://data.badanpangan.go.id/datasetpublications/n9c/rata-rata-harga-pangan-bulanan-produsen-provinsi",
}
URL_POLA = re.compile(r"""(https?://[^\s"'<>`\\)]+|["'`](/[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-\.]+)+)["'`])""")
KATA = re.compile(r"api|/Get[A-Z]|harga|price|komoditas|commodit|download|export|\.csv|\.xlsx|dataset", re.I)
UNDUH = re.compile(r"""(?:href|data-url|data-href)=["']([^"']+)["']""", re.I)


def ambil(url, maks=8_000_000):
    try:
        r = requests.get(url, headers=UA, timeout=60)
        return r.status_code, r.headers.get("content-type", ""), r.content[:maks]
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__, b""


def main():
    os.makedirs(OUT, exist_ok=True)
    laporan = {}
    for nama, url in HALAMAN.items():
        st, ct, isi = ambil(url)
        teks = isi.decode("utf-8", "replace")
        with gzip.open(f"{OUT}/{nama}.html.gz", "wt", encoding="utf-8") as f:
            f.write(teks)
        skrip = [urljoin(url, s) for s in re.findall(r"""<script[^>]+src=["']([^"']+)["']""", teks, re.I)]
        temuan = set()
        for m in URL_POLA.finditer(teks):
            u = m.group(1) or m.group(2)
            if u and KATA.search(u):
                temuan.add(u.strip("\"'`"))
        info_skrip = []
        for s in skrip[:30]:
            st2, ct2, isi2 = ambil(s)
            t2 = isi2.decode("utf-8", "replace")
            n = 0
            for m in URL_POLA.finditer(t2):
                u = (m.group(1) or m.group(2) or "").strip("\"'`")
                if u and KATA.search(u):
                    temuan.add(u)
                    n += 1
            info_skrip.append({"src": s, "status": st2, "bytes": len(isi2), "temuan": n})
        tautan = sorted({urljoin(url, h) for h in UNDUH.findall(teks)
                         if re.search(r"csv|xlsx|json|download|export|datasetpublications", h, re.I)})
        laporan[nama] = {"url": url, "status": st, "content_type": ct, "bytes": len(isi),
                         "skrip": info_skrip, "endpoint": sorted(temuan)[:400], "tautan_unduh": tautan[:200]}
        print(nama, st, len(isi), "skrip", len(skrip), "endpoint", len(temuan), "tautan", len(tautan), flush=True)

    # Coba unduh berkas dataset harga produsen Bapanas
    hasil_unduh = []
    for u in laporan["bapanas_produsen"]["tautan_unduh"]:
        if not re.search(r"csv|xlsx|json|download|export", u, re.I):
            continue
        st, ct, isi = ambil(u, maks=50_000_000)
        nama = re.sub(r"[^A-Za-z0-9_.-]", "_", u.split("//", 1)[-1])[-120:]
        if st == 200 and isi:
            with open(f"{OUT}/unduh_{nama}", "wb") as f:
                f.write(isi)
        hasil_unduh.append({"url": u, "status": st, "content_type": ct, "bytes": len(isi)})
        print("unduh", st, ct, len(isi), u, flush=True)
    laporan["unduhan_bapanas"] = hasil_unduh
    with open(f"{OUT}/laporan_penelusuran.json", "w") as f:
        json.dump(laporan, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
