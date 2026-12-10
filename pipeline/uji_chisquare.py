#!/usr/bin/env python
"""Perbandingan antarkomunitas (Bab III 3.6.4): chi-square + Cramér's V, komunitas x framing/sentimen.

Masukan: file label seluruh tweet (default anotasi/label_final.csv) berkolom tweet_id, framing, sentimen.
Baris dengan label kosong (mis. tweet yang tidak dapat dilabeli) dikeluarkan.
Komunitas: komunitas Leiden penulis pada lapis utama; komunitas < min_community_size akun dan penulis
tanpa komunitas (isolate) digabung menjadi "lain-lain".

Dua unit analisis:
  tweet - setiap tweet berlabel satu pengamatan
  akun  - setiap akun diberi label yang paling sering muncul pada tweet-nya; akun dengan dua label
          atau lebih berfrekuensi tertinggi sama (seri) dikeluarkan

chi-square (2.17)-(2.18), alfa 0,05; Cramér's V (2.19) V = sqrt(chi2 / (n (k - 1))), k = min(baris, kolom),
dilaporkan bila signifikan. Syarat nilai harapan: >= 5 pada sedikitnya 80% sel dan tidak ada sel < 1.

Output (processed/):
  chisquare_ringkasan.csv               - per unit x variabel: n, chi2, df, p, V, syarat nilai harapan
  chisquare_<unit>_<variabel>_observasi.csv / _harapan.csv / _residu.csv (residu terstandar)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy.stats import chi2_contingency

ROOT = Path(__file__).resolve().parent
PROC = ROOT / "processed"
LAIN = "lain-lain"
ALFA = 0.05

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def komunitas_penulis(cfg: dict) -> dict:
    a = cfg["analysis"]
    layer, min_kom = a.get("node_layer", "reply_quote_mention"), a.get("min_community_size", 10)
    nd = pd.read_csv(PROC / f"node_metrik_{layer}.csv", dtype={"Id": str})
    return {r.Id: (str(r.komunitas) if r.ukuran_komunitas >= min_kom else LAIN) for r in nd.itertuples()}


def modus_akun(df: pd.DataFrame, var: str) -> tuple[pd.DataFrame, int]:
    rows, seri = [], 0
    for (akun, kom), g in df.groupby(["author_id", "komunitas"]):
        c = g[var].value_counts()
        if len(c) > 1 and c.iloc[0] == c.iloc[1]:
            seri += 1
            continue
        rows.append({"author_id": akun, "komunitas": kom, var: c.index[0]})
    return pd.DataFrame(rows), seri


def uji(df: pd.DataFrame, var: str, unit: str) -> dict:
    obs = pd.crosstab(df["komunitas"], df[var])
    obs = obs.loc[sorted(obs.index, key=lambda s: (s == LAIN, int(s) if s != LAIN else 0))]
    chi2, p, dof, exp = chi2_contingency(obs.to_numpy(), correction=False)
    exp = pd.DataFrame(exp, index=obs.index, columns=obs.columns)
    n = int(obs.to_numpy().sum())
    k = min(obs.shape)
    v = float(np.sqrt(chi2 / (n * (k - 1)))) if k > 1 else float("nan")
    resid = (obs - exp) / np.sqrt(exp)
    for nama, t in (("observasi", obs), ("harapan", exp), ("residu", resid)):
        t.to_csv(PROC / f"chisquare_{unit}_{var}_{nama}.csv")
    pct5 = float((exp.to_numpy() >= 5).mean() * 100)
    return {"unit": unit, "variabel": var, "n": n, "baris": obs.shape[0], "kolom": obs.shape[1],
            "chi2": chi2, "df": dof, "p": p, "signifikan": p < ALFA,
            "cramers_v": v if p < ALFA else float("nan"), "cramers_v_info": v,
            "pct_sel_harapan_>=5": pct5, "harapan_min": float(exp.to_numpy().min()),
            "syarat_harapan_terpenuhi": pct5 >= 80 and exp.to_numpy().min() >= 1}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--labels", default=str(ROOT / "anotasi" / "label_final.csv"))
    args = ap.parse_args()
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    lab = pd.read_csv(args.labels, dtype=str)
    tw = pd.read_csv(PROC / "tweets.csv", dtype=str)[["tweet_id", "author_id"]]
    df = lab.merge(tw, on="tweet_id", how="left", validate="1:1")
    if df["author_id"].isna().any():
        sys.exit(f"{df['author_id'].isna().sum()} tweet_id di file label tidak ada di tweets.csv")
    df["komunitas"] = df["author_id"].map(komunitas_penulis(cfg)).fillna(LAIN)

    rows = []
    for var in ("framing", "sentimen"):
        d = df[df[var].notna() & (df[var].str.strip() != "")].copy()
        print(f"[{var}] {len(d)} tweet berlabel ({len(df) - len(d)} dikeluarkan), {d['author_id'].nunique()} akun")
        rows.append(uji(d, var, "tweet"))
        akun, seri = modus_akun(d, var)
        r = uji(akun, var, "akun")
        r["akun_seri_dikeluarkan"] = seri
        rows.append(r)
    out = pd.DataFrame(rows)
    out.to_csv(PROC / "chisquare_ringkasan.csv", index=False)
    for _, r in out.iterrows():
        print(f"[{r['unit']}/{r['variabel']}] n={r['n']}, chi2={r['chi2']:.2f}, df={r['df']}, p={r['p']:.4g}, "
              f"V={r['cramers_v_info']:.3f}{'' if r['signifikan'] else ' (tidak signifikan)'}, "
              f"sel harapan>=5: {r['pct_sel_harapan_>=5']:.0f}%"
              f"{'' if r['syarat_harapan_terpenuhi'] else ' -> SYARAT TIDAK TERPENUHI'}")


if __name__ == "__main__":
    main()
