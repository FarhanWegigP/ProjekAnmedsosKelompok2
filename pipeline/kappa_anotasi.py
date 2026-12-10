#!/usr/bin/env python
"""Keandalan anotasi manual (Bab III 3.6.2): Fleiss' kappa tiga anotator + label mayoritas.

Masukan: anotasi/lembar_anotasi_A1..A3.xlsx (diisi anotator) dan anotasi/sampel_400.csv.
Opsional: anotasi/hasil_diskusi.csv (sampel_id, framing, sentimen) untuk tweet tanpa mayoritas
(label 1-1-1) yang sudah dibahas bersama; nilainya mengisi label akhir.

Output (anotasi/):
  kappa_manusia.csv       - Fleiss' kappa (2.20)-(2.24) framing & sentimen: seluruh 400, pengembangan,
                            validasi; plus Cohen's kappa tiap pasangan anotator sebagai pelengkap
  label_manusia.csv       - label tiap anotator, label mayoritas, label akhir, penanda perlu diskusi
  perlu_diskusi.csv       - tweet tanpa label mayoritas (belum ada di hasil_diskusi.csv)
  jumlah_kategori_validasi.csv - jumlah tiap kategori (label akhir) pada data validasi;
                            kategori < 20 contoh ditandai perlu sampel tambahan
"""
from __future__ import annotations

import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "anotasi"
sys.path.insert(0, str(ROOT))
from sampel_anotasi import ANOTATOR, FRAMING, SENTIMEN  # noqa: E402

LABELS = {"framing": FRAMING, "sentimen": SENTIMEN}
AMBANG_KAPPA, MIN_CONTOH = 0.61, 20

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def fleiss_kappa(rows: list[list[str]], cats: list[str]) -> float:
    """rows: label dari n penilai untuk setiap butir (n sama untuk semua butir)."""
    n = len(rows[0])
    nij = np.array([[r.count(c) for c in cats] for r in rows], dtype=float)  # N x k
    N = len(nij)
    pj = nij.sum(0) / (N * n)                                   # (2.20)
    Pi = (nij * (nij - 1)).sum(1) / (n * (n - 1))               # (2.21)
    Pbar, Pe = Pi.mean(), (pj ** 2).sum()                       # (2.22), (2.23)
    return float((Pbar - Pe) / (1 - Pe)) if Pe < 1 else float("nan")  # (2.24)


def cohen_kappa(a: list[str], b: list[str], cats: list[str]) -> float:
    a, b = np.array(a), np.array(b)
    po = (a == b).mean()
    pe = sum((a == c).mean() * (b == c).mean() for c in cats)
    return float((po - pe) / (1 - pe)) if pe < 1 else float("nan")


def mayoritas(labels: list[str]) -> str | None:
    c = Counter(labels).most_common()
    return c[0][0] if c[0][1] >= 2 else None


def baca_lembar(a: str) -> pd.DataFrame:
    df = pd.read_excel(OUT / f"lembar_anotasi_{a}.xlsx", sheet_name="anotasi", dtype=str)
    df = df[["sampel_id", "framing", "sentimen"]].copy()
    for v, cats in LABELS.items():
        df[v] = df[v].str.strip().str.lower()
        kosong = df[v].isna().sum()
        salah = df[df[v].notna() & ~df[v].isin(cats)]
        if kosong or len(salah):
            sys.exit(f"Lembar {a}: {v} kosong {kosong} baris, tidak valid {len(salah)} baris "
                     f"(contoh {salah['sampel_id'].head(5).tolist()}). Lengkapi dulu.")
    return df.rename(columns={"framing": f"framing_{a}", "sentimen": f"sentimen_{a}"})


def main():
    smp = pd.read_csv(OUT / "sampel_400.csv", dtype=str)[["sampel_id", "bagian", "bahasa", "strata"]]
    df = smp
    for a in ANOTATOR:
        df = df.merge(baca_lembar(a), on="sampel_id", how="left", validate="1:1")
    diskusi = OUT / "hasil_diskusi.csv"
    disk = pd.read_csv(diskusi, dtype=str).set_index("sampel_id") if diskusi.exists() else None

    krow = []
    for v, cats in LABELS.items():
        cols = [f"{v}_{a}" for a in ANOTATOR]
        df[f"{v}_mayoritas"] = [mayoritas(list(r)) for r in df[cols].itertuples(index=False)]
        akhir = df[f"{v}_mayoritas"].copy()
        if disk is not None and v in disk:
            isi = df["sampel_id"].map(disk[v].str.strip().str.lower())
            akhir = akhir.fillna(isi)
        df[f"{v}_akhir"] = akhir
        for bag, sub in (("seluruh", df), ("pengembangan", df[df.bagian == "pengembangan"]),
                         ("validasi", df[df.bagian == "validasi"])):
            k = fleiss_kappa([list(r) for r in sub[cols].itertuples(index=False)], cats)
            krow.append({"label": v, "data": bag, "n": len(sub), "ukuran": "fleiss_kappa", "nilai": k,
                         "memenuhi_0.61": k >= AMBANG_KAPPA if bag == "seluruh" else None})
        for x, y in combinations(ANOTATOR, 2):
            krow.append({"label": v, "data": "seluruh", "n": len(df), "ukuran": f"cohen_kappa_{x}_{y}",
                         "nilai": cohen_kappa(df[f"{v}_{x}"].tolist(), df[f"{v}_{y}"].tolist(), cats),
                         "memenuhi_0.61": None})
    kp = pd.DataFrame(krow)
    kp.to_csv(OUT / "kappa_manusia.csv", index=False)
    df["perlu_diskusi"] = df["framing_akhir"].isna() | df["sentimen_akhir"].isna()
    df.to_csv(OUT / "label_manusia.csv", index=False)
    df[df["perlu_diskusi"]].to_csv(OUT / "perlu_diskusi.csv", index=False)

    jrow = []
    val = df[df["bagian"] == "validasi"]
    for v, cats in LABELS.items():
        cnt = val[f"{v}_akhir"].value_counts()
        for c in cats:
            jrow.append({"label": v, "kategori": c, "n_validasi": int(cnt.get(c, 0)),
                         "perlu_sampel_tambahan": int(cnt.get(c, 0)) < MIN_CONTOH})
    jk = pd.DataFrame(jrow)
    jk.to_csv(OUT / "jumlah_kategori_validasi.csv", index=False)

    for v in LABELS:
        k = kp[(kp.label == v) & (kp.data == "seluruh") & (kp.ukuran == "fleiss_kappa")]["nilai"].iloc[0]
        print(f"[kappa] {v}: Fleiss {k:.3f} -> {'LANJUT' if k >= AMBANG_KAPPA else 'REVISI codebook & anotasi ulang'}")
    print(f"[diskusi] {df['perlu_diskusi'].sum()} tweet tanpa label mayoritas"
          + ("" if disk is None else " (setelah hasil_diskusi.csv)"))
    kurang = jk[jk["perlu_sampel_tambahan"]]
    if len(kurang):
        print("[validasi] kategori < 20 contoh (label akhir yang sudah ada): "
              + ", ".join(f"{r.kategori} ({r.n_validasi})" for r in kurang.itertuples()))


if __name__ == "__main__":
    main()
