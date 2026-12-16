"""Ambil abstrak referensi dari OpenAlex dan Crossref untuk memastikan isi yang dikutip sesuai."""
import json, os, time, re
import requests
UA = {"User-Agent": "arsip-realtime-indonesia/1.0 (mailto:322537287+mrafiraamadhan@users.noreply.github.com)"}
DOI = ["10.21082/akp.v17n2.2019.123-137", "10.21082/akp.v23n1.2025.135-150", "10.29244/jkebijakan.v12i1.62161",
       "10.29244/jkebijakan.v11i1.53470", "10.21082/ip.v29n2.2020.p95-110", "10.29244/ijsa.v6i1p41-49",
       "10.11137/1982-3908_2024_47_55638", "10.1371/journal.pone.0296262", "10.1016/j.erss.2020.101476",
       "10.5194/hess-21-2579-2017", "10.1080/23276665.2014.911489", "10.1016/j.jssas.2012.05.002",
       "10.1016/j.rse.2021.112679", "10.3390/ijgi9110663", "10.3390/rs14164101", "10.3390/rs9050440"]
out = {}
for d in DOI:
    rec = {}
    try:
        r = requests.get(f"https://api.openalex.org/works/doi:{d}", headers=UA, timeout=30)
        if r.status_code == 200:
            j = r.json(); inv = j.get("abstract_inverted_index") or {}
            pos = sorted((p, w) for w, ps in inv.items() for p in ps)
            rec["openalex"] = " ".join(w for _, w in pos)
            rec["sumber"] = (j.get("primary_location") or {}).get("source", {}) and j["primary_location"]["source"].get("display_name")
    except Exception as e:
        rec["galat_oa"] = str(e)[:100]
    try:
        r = requests.get(f"https://api.crossref.org/works/{d}", headers=UA, timeout=30)
        if r.status_code == 200:
            rec["crossref"] = re.sub("<[^>]+>", " ", r.json()["message"].get("abstract", ""))
    except Exception as e:
        rec["galat_cr"] = str(e)[:100]
    out[d] = rec; print(d, len(rec.get("openalex", "")), len(rec.get("crossref", "")), flush=True); time.sleep(0.4)
os.makedirs("arsip/kaltim_padi/rujukan", exist_ok=True)
json.dump(out, open("arsip/kaltim_padi/rujukan/abstrak.json", "w"), ensure_ascii=False, indent=1)
