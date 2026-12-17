"""
Telusuri endpoint API publik SP2KP Kemendag dari seluruh chunk JavaScript situsnya,
lalu coba panggil endpoint di bawah public/api tanpa parameter untuk melihat bentuk jawabannya.
Keluaran: arsip/kaltim_padi/sumber/sp2kp_api.json
"""
import json, os, re, time
from urllib.parse import urljoin

import requests

OUT = "arsip/kaltim_padi/sumber"
S = requests.Session(); S.headers.update({"User-Agent": "Mozilla/5.0 (riset statistik; github.com/mrafiraamadhan)"})
ROOT = "https://sp2kp.kemendag.go.id/"


def get(u):
    try:
        return S.get(u, timeout=60)
    except Exception as e:  # noqa: BLE001
        print("GAGAL", u, type(e).__name__, flush=True)
        return None


def main():
    os.makedirs(OUT, exist_ok=True)
    r = get(ROOT)
    chunk = set(re.findall(r"/_nuxt/([A-Za-z0-9_\-]+\.js)", r.text))
    sudah, antre = set(), list(chunk)
    basis, pakai = {}, []
    while antre and len(sudah) < 600:
        c = antre.pop()
        if c in sudah:
            continue
        sudah.add(c)
        rr = get(urljoin(ROOT, "/_nuxt/" + c))
        if rr is None or not rr.ok:
            continue
        t = rr.text
        for n in re.findall(r"""["'`]\.?/?(?:_nuxt/)?([A-Za-z0-9_\-]{6,12}\.js)["'`]""", t):
            if n not in sudah:
                antre.append(n)
        for var, b in re.findall(r"""(?:const|let|var)?\s*([A-Za-z_$][\w$]*)\s*=\s*["'](https://api-sp2kp\.kemendag\.go\.id/[a-z\-]+/api)["']""", t):
            basis.setdefault(b, set()).add(c)
            for m in re.finditer(r"\$\{" + re.escape(var) + r"\}(/[A-Za-z0-9_\-/]+)", t):
                pakai.append({"chunk": c, "basis": b, "path": m.group(1), "konteks": t[max(0, m.start() - 200): m.end() + 200]})
        time.sleep(0.1)
    print("chunk dibaca", len(sudah), "basis", list(basis), "pemakaian", len(pakai), flush=True)
    uji = {}
    for p in {(x["basis"], x["path"]) for x in pakai if "/public/" in x["basis"] or "report" in x["basis"]}:
        u = p[0] + p[1]
        rr = get(u)
        uji[u] = None if rr is None else {"status": rr.status_code, "awal": rr.text[:400]}
        time.sleep(0.3)
    json.dump({"basis": {k: sorted(v) for k, v in basis.items()}, "pakai": pakai, "uji": uji},
              open(f"{OUT}/sp2kp_api.json", "w"), ensure_ascii=False, indent=1)
    print("uji", len(uji), flush=True)


if __name__ == "__main__":
    main()
