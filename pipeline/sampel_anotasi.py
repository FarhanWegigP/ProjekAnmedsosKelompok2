#!/usr/bin/env python
"""Sampel anotasi manual (Bab III 3.6.1-3.6.2): 400 tweet bertingkat proporsional per komunitas.

Unit: tweet yang punya teks sendiri (tweet awal, reply, quote). Tweet yang setelah tautan dan
mention dibuang tidak menyisakan huruf/angka (hanya tautan, media, atau emoji) dikecualikan.
Strata: komunitas Leiden lapis utama berisi >= min_community_size akun; komunitas lebih kecil dan
penulis tanpa komunitas (isolate) digabung menjadi strata "lain-lain".
Alokasi: 100 pengembangan + 300 validasi, masing-masing proporsional terhadap jumlah tweet per
strata (metode sisa terbesar), diambil acak tanpa pengembalian dengan seed tetap.
Teks induk: reply -> teks tweet yang dibalas; quote -> teks tweet yang dikutip (keduanya bila ada).
Nama pengguna diganti @user, kecuali @raymondchins.

Output (anotasi/):
  sampel_400.csv          - internal: sampel_id, tweet_id, penulis, strata, bagian, bahasa, induk, teks
  alokasi_strata.csv      - populasi dan jumlah sampel per strata
  lembar_anotasi_A1..A3.xlsx - lembar untuk tiga anotator (tanpa id asli, strata, maupun bagian)

Butuh node_metrik_<lapis utama>.csv dari analisis_jaringan.py. Tidak menimpa lembar yang sudah ada
kecuali dengan --force (lembar yang sudah diisi anotator bisa hilang).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parent
PROC = ROOT / "processed"
OUT = ROOT / "anotasi"
PROMPT = ROOT / "prompt" / "prompt_pelabelan_v0.md"  # hanya dibaca
FRAMING = ["legalitas_lisensi", "etika_kredit", "penggunaan_ai", "reputasi_tokoh", "fungsi_produk", "lainnya"]
SENTIMEN = ["positif", "netral", "negatif"]
ANOTATOR = ["A1", "A2", "A3"]
N_DEV, N_VAL = 100, 300
KEEP_HANDLE = {"raymondchins"}
LAIN = "lain-lain"

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def anonim(t: str) -> str:
    return re.sub(r"@(\w+)", lambda m: m.group(0) if m.group(1).lower() in KEEP_HANDLE | {"user"}
                  else "@user", t or "")


def punya_teks(t: str) -> bool:
    t = re.sub(r"https?://\S+", "", t or "")
    t = re.sub(r"@\w+", "", t)
    return bool(re.search(r"[^\W_]", t))


def sisa_terbesar(pop: pd.Series, total: int) -> pd.Series:
    """Alokasi proporsional bilangan bulat (Hamilton / largest remainder)."""
    q = pop / pop.sum() * total
    n = np.floor(q).astype(int)
    sisa = (q - n).sort_values(ascending=False, kind="mergesort")
    n[sisa.index[: total - n.sum()]] += 1
    return n


def populasi(cfg: dict) -> pd.DataFrame:
    a = cfg["analysis"]
    layer, min_kom = a.get("node_layer", "reply_quote_mention"), a.get("min_community_size", 10)
    tw = pd.read_csv(PROC / "tweets.csv", dtype=str)
    nodes = pd.read_csv(PROC / f"node_metrik_{layer}.csv", dtype={"Id": str})
    kom = dict(zip(nodes["Id"], nodes["komunitas"]))
    besar = set(nodes.loc[nodes["ukuran_komunitas"] >= min_kom, "komunitas"])
    teks = dict(zip(tw["tweet_id"], tw["text"].fillna("")))

    def induk(r) -> str:
        bag = []
        if pd.notna(r["in_reply_to_tweet_id"]) and r["in_reply_to_tweet_id"] in teks:
            bag.append(("[dibalas] " if pd.notna(r["quoted_tweet_id"]) else "") + teks[r["in_reply_to_tweet_id"]])
        if pd.notna(r["quoted_tweet_id"]) and r["quoted_tweet_id"] in teks:
            bag.append(("[dikutip] " if pd.notna(r["in_reply_to_tweet_id"]) else "") + teks[r["quoted_tweet_id"]])
        return anonim("\n".join(bag))

    tw["jenis"] = np.where(tw["in_reply_to_tweet_id"].notna(), "reply",
                           np.where(tw["quoted_tweet_id"].notna(), "quote", "awal"))
    tw["punya_teks"] = tw["text"].map(punya_teks)
    print(f"[populasi] {len(tw)} tweet, {(~tw['punya_teks']).sum()} hanya tautan/media/emoji dikecualikan")
    tw = tw[tw["punya_teks"]].copy()
    k = tw["author_id"].map(kom)
    tw["strata"] = [str(int(x)) if pd.notna(x) and x in besar else LAIN for x in k]
    tw["induk"] = tw.apply(induk, axis=1)
    tw["teks"] = tw["text"].map(anonim)
    return tw


def tulis_lembar(path: Path, df: pd.DataFrame, nama: str):
    wb = Workbook()
    ws = wb.active
    ws.title = "anotasi"
    kolom = ["sampel_id", "induk", "teks", "framing", "sentimen", "catatan"]
    ws.append(kolom)
    for r in df.itertuples():
        ws.append([r.sampel_id, r.induk, r.teks, None, None, None])
    n = len(df) + 1
    for col, w in zip("ABCDEF", (10, 60, 60, 20, 12, 30)):
        ws.column_dimensions[col].width = w
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDDDDD")
    for row in ws.iter_rows(min_row=2, max_row=n, min_col=2, max_col=3):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "B2"
    for col, opts in (("D", FRAMING), ("E", SENTIMEN)):
        dv = DataValidation(type="list", formula1='"' + ",".join(opts) + '"', allow_blank=True,
                            showErrorMessage=True, errorTitle="Label tidak valid",
                            error="Pilih dari daftar label.")
        dv.add(f"{col}2:{col}{n}")
        ws.add_data_validation(dv)
    cb = wb.create_sheet("codebook")
    cb.column_dimensions["A"].width = 140
    cb.append([f"Anotator {nama}. Isi kolom framing dan sentimen untuk setiap baris. Pedoman label:"])
    for line in PROMPT.read_text(encoding="utf-8").split("\n"):
        if line.strip() == "FORMAT":
            break  # bagian format JSON hanya untuk LLM
        cb.append([line])
    for row in cb.iter_rows():
        row[0].alignment = Alignment(wrap_text=True)
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--force", action="store_true", help="timpa lembar anotasi yang sudah ada")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    seed = cfg["analysis"].get("seed", 42)
    OUT.mkdir(exist_ok=True)
    lembar = [OUT / f"lembar_anotasi_{a}.xlsx" for a in ANOTATOR]
    if any(p.exists() for p in lembar) and not args.force:
        sys.exit("Lembar anotasi sudah ada; tidak ditimpa. Pakai --force bila memang ingin membuat ulang.")

    tw = populasi(cfg)
    pop = tw.groupby("strata").size()
    pop = pop[sorted(pop.index, key=lambda s: (s == LAIN, int(s) if s != LAIN else 0))]
    n_dev, n_val = sisa_terbesar(pop, N_DEV), sisa_terbesar(pop, N_VAL)
    rng = np.random.default_rng(seed)
    bag = []
    for s in pop.index:
        g = tw[tw["strata"] == s].sort_values("tweet_id")
        pick = g.iloc[rng.permutation(len(g))[: n_dev[s] + n_val[s]]].copy()
        pick["bagian"] = ["pengembangan"] * n_dev[s] + ["validasi"] * n_val[s]
        bag.append(pick)
    smp = pd.concat(bag)
    smp = smp.iloc[rng.permutation(len(smp))].reset_index(drop=True)  # urutan acak, strata tidak berurutan
    smp["sampel_id"] = [f"S{i:03d}" for i in range(1, len(smp) + 1)]

    al = pd.DataFrame({"strata": pop.index, "n_tweet_populasi": pop.values,
                       "pct_populasi": 100 * pop.values / pop.sum(),
                       "n_pengembangan": n_dev.values, "n_validasi": n_val.values})
    al.to_csv(OUT / "alokasi_strata.csv", index=False)
    smp[["sampel_id", "tweet_id", "author_id", "strata", "bagian", "jenis", "lang", "induk", "teks"]] \
        .rename(columns={"author_id": "penulis", "lang": "bahasa"}) \
        .to_csv(OUT / "sampel_400.csv", index=False, encoding="utf-8-sig")
    for p, a in zip(lembar, ANOTATOR):
        tulis_lembar(p, smp, a)

    print(al.to_string(index=False))
    print(f"[sampel] {len(smp)} tweet ({(smp['bagian'] == 'pengembangan').sum()} pengembangan, "
          f"{(smp['bagian'] == 'validasi').sum()} validasi); jenis {smp['jenis'].value_counts().to_dict()}; "
          f"bahasa in/en {(smp['lang'] == 'in').sum()}/{(smp['lang'] == 'en').sum()}; "
          f"tanpa teks induk {(smp['induk'] == '').sum()}")


if __name__ == "__main__":
    main()
