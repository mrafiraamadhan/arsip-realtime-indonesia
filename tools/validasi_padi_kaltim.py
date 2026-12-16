"""
Bandingkan hasil deteksi Sentinel-1 (arsip/kaltim_padi) dengan angka BPS yang terbit.

Rujukan BPS (rilis/berita resmi, dikutip media):
  * Luas panen Kaltim: 2023 = 57,08 ribu ha; 2024 = 63,04 ribu ha; 2025 = 66,52 ribu ha.
  * Produksi per kabupaten (ribu ton GKG): Kukar 115,10 / 106,55 / 110,87; Paser 28,61 / 52,89 / 67,65;
    PPU 45,10 / 48,11 / 47,58 (2023 / 2024 / 2025); Kaltim 226,97 / 249,64 / 270,87.
  * Puncak panen 2024: September, 19.130 ha. Caturwulan I 2024: 24.190 ha (Kaltim).
Luas panen per kabupaten diperkirakan = luas panen Kaltim x pangsa produksi kabupaten
(asumsi produktivitas setara; diganti angka resmi per kabupaten bila tersedia).
Keluaran: arsip/kaltim_padi/validasi_bps.csv dan cetakan ringkas.
"""
import csv

import pandas as pd

LP_KALTIM = {2023: 57080, 2024: 63040, 2025: 66520}
PROD = {"Kutai Kartanegara": {2023: 115.10, 2024: 106.55, 2025: 110.87},
        "Paser": {2023: 28.61, 2024: 52.89, 2025: 67.65},
        "Penajam Paser Utara": {2023: 45.10, 2024: 48.11, 2025: 47.58}}
PROD_KALTIM = {2023: 226.97, 2024: 249.64, 2025: 270.87}
K = "arsip/kaltim_padi"


def main():
    kt = pd.read_csv(f"{K}/kabupaten_tahunan.csv")
    rows = []
    for kab, pr in PROD.items():
        for th in (2024, 2025):
            bps = LP_KALTIM[th] * pr[th] / PROD_KALTIM[th]
            r = kt[(kt.kabupaten == kab) & (kt.tahun == th)].iloc[0]
            rows.append({"kabupaten": kab, "tahun": th, "luas_panen_bps_perkiraan": round(bps),
                         "panen_satelit": round(r.ha_panen_perkiraan), "rasio": round(r.ha_panen_perkiraan / bps, 2),
                         "tanam_satelit": round(r.ha_tanam), "tanam_tanpa_saring": round(r.ha_tanam_tanpa_saring)})
    v = pd.DataFrame(rows)
    tot = v.groupby("tahun")[["luas_panen_bps_perkiraan", "panen_satelit"]].sum()
    tot["rasio"] = (tot.panen_satelit / tot.luas_panen_bps_perkiraan).round(2)
    print(v.to_string(index=False)); print(tot)
    v.to_csv(f"{K}/validasi_bps.csv", index=False)
    b = pd.read_csv(f"{K}/kecamatan_bulanan.csv")
    b["th"] = b.bulan.str[:4].astype(int); b["bl"] = b.bulan.str[5:].astype(int)
    p24 = b[b.th == 2024].groupby("bl").ha_panen_perkiraan.sum()
    print("Panen satelit 2024 per bulan (3 kabupaten):", p24.round(0).to_dict())
    print("Caturwulan I 2024 satelit:", round(p24.loc[[1, 2, 3, 4]].sum()), "| BPS Kaltim 24.190 ha (x0,83 ~ 20.100 ha untuk 3 kab)")
    print("Bulan puncak panen satelit 2024:", int(p24.idxmax()), "| BPS: September (19.130 ha Kaltim)")


if __name__ == "__main__":
    main()
