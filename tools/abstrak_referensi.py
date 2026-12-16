"""Ambil abstrak referensi dari OpenAlex dan Crossref untuk memastikan isi yang dikutip sesuai."""
import json, os, time, re
import requests
UA = {"User-Agent": "arsip-realtime-indonesia/1.0 (mailto:322537287+mrafiraamadhan@users.noreply.github.com)"}
DOI = ["10.1080/2150704X.2016.1225172", "10.3390/rs9020119", "10.3390/rs11141666", "10.1016/j.jag.2018.07.022",
       "10.1016/j.rse.2021.112679", "10.1016/j.erss.2020.101476", "10.1016/j.isprsjprs.2016.05.010", "10.1016/j.rse.2011.05.028",
       "10.1109/TGRS.2017.2765248", "10.1038/nature20584", "10.3390/rs61110773", "10.3390/rs11070887", "10.5194/hess-21-2579-2017",
       "10.1080/01431161.2017.1420938", "10.3390/agriculture14030345", "10.1080/22797254.2025.2484711"]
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
    try:
        r = requests.get(f"https://api.semanticscholar.org/graph/v1/paper/DOI:{d}", params={"fields": "title,abstract,tldr"}, headers=UA, timeout=30)
        if r.status_code == 200:
            j = r.json(); rec["s2"] = j.get("abstract") or ""; rec["tldr"] = (j.get("tldr") or {}).get("text", "")
    except Exception as e:
        rec["galat_s2"] = str(e)[:100]
    out[d] = rec; print(d, len(rec.get("openalex", "")), len(rec.get("crossref", "")), flush=True); time.sleep(0.4)
os.makedirs("arsip/kaltim_padi/rujukan", exist_ok=True)
json.dump(out, open("arsip/kaltim_padi/rujukan/abstrak2.json", "w"), ensure_ascii=False, indent=1)
