"""
Unduh publikasi BPS Kaltim tentang luas panen padi dan simpan teks halaman yang relevan
(untuk memvalidasi deteksi Sentinel-1 per kabupaten dan per bulan).
Keluaran: arsip/kaltim_padi/rujukan/<nama>.txt
"""
import io, os, re, subprocess, sys

import requests

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pypdf"], check=False)
from pypdf import PdfReader  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)"}
HALAMAN = {
    "ringkasan_padi_kaltim_2024": "https://kaltim.bps.go.id/id/publication/2025/06/05/93f99f4e514b153f2617078d/ringkasan-eksekutif-luas-panen-dan-produksi-padi-di-provinsi-kalimantan-timur-2024.html",
    "padi_kaltim_2023": "https://kaltim.bps.go.id/id/publication/2024/09/17/5cf9d1e6b5bf5c22084d36b5/luas-panen-dan-produksi-padi-di-provinsi-kalimantan-timur-2023.html",
    "kaltim_dalam_angka_2025": "https://kaltim.bps.go.id/id/publication/2025/02/28/2fd1ffbcf042aa223f3b9b25/provinsi-kalimantan-timur-dalam-angka-2025.html",
}
KATA = re.compile(r"padi|luas panen|harvested", re.I)
OUT = "arsip/kaltim_padi/rujukan"


def main():
    os.makedirs(OUT, exist_ok=True)
    for nama, url in HALAMAN.items():
        try:
            html = requests.get(url, headers=UA, timeout=60).text
            m = re.findall(r"https://webapi\.bps\.go\.id/download\.php\?f=[^\"'<>\s]+", html)
            print(nama, "tautan unduh:", len(m), flush=True)
            if not m:
                continue
            pdf = requests.get(m[0].replace("&amp;", "&"), headers=UA, timeout=300).content
            print("  ukuran", len(pdf), pdf[:5], flush=True)
            rd = PdfReader(io.BytesIO(pdf))
            teks = []
            for i, p in enumerate(rd.pages):
                t = p.extract_text() or ""
                if nama.startswith("kaltim_dalam_angka") and not KATA.search(t):
                    continue
                teks.append(f"\n===== halaman {i + 1} =====\n{t}")
            open(f"{OUT}/{nama}.txt", "w").write("".join(teks))
            print(f"  {len(rd.pages)} halaman, {len(teks)} disimpan", flush=True)
        except Exception as e:
            print(nama, "gagal:", type(e).__name__, str(e)[:200], flush=True)


if __name__ == "__main__":
    main()
