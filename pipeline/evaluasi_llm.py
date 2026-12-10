#!/usr/bin/env python
"""Evaluasi pelabelan LLM per tahap (Bab III 3.6.3).

Masukan: llm/label_pengembangan.csv, llm/label_korpus.csv, llm/label_ulang_validasi.csv (kumpul_hasil_llm.py),
anotasi/label_manusia.csv (kappa_anotasi.py; label akhir = mayoritas, atau hasil diskusi untuk 1-1-1),
anotasi/sampel_400.csv (bahasa, induk, teks).

Tahap 1 - pengembangan (100 tweet, lembar 1_pengembangan):
  llm/kesalahan_pengembangan.csv  - setiap label model yang berbeda dari label manusia, beserta teksnya
  llm/evaluasi_pengembangan.csv   - ringkasan kappa & macro-F1 per model (bahan keputusan prompt final)
Tahap 2 - validasi (300 tweet validasi diambil dari label korpus lewat tweet_id), framing dan sentimen terpisah:
  - Cohen's kappa tiap model vs label manusia
  - Cohen's kappa mayoritas 3 LLM vs label manusia -> syarat >= 0,61
  - Fleiss' kappa antar-3-LLM (fungsi yang sama dengan kappa_anotasi.py)
  - macro-F1 (2.25)-(2.26) tiap model dan mayoritas LLM; P/R/F1 per kelas
  - kappa & macro-F1 per bahasa (Indonesia / Inggris / lainnya) - hanya dilaporkan
  Tweet tanpa label manusia atau tanpa mayoritas LLM dikeluarkan dari perbandingan yang memakainya; jumlahnya dicetak.
  -> processed/evaluasi_llm.csv, processed/evaluasi_llm_per_kelas.csv
  Daftar kesalahan data validasi sengaja tidak dibuat agar tidak dipakai memperbaiki prompt.
Tahap 3 - konsistensi: label 3_ulang_validasi vs label tahap 2 pada 300 tweet validasi yang sama,
  persen kesepakatan & Cohen's kappa per model per dimensi -> processed/evaluasi_llm_konsistensi.csv

Macro-F1 dirata-rata atas kelas yang muncul pada label manusia atau prediksi; P atau R 0/0 dihitung 0.
Tahap yang labelnya belum lengkap untuk ketiga model dilewati dengan pesan (tahap 1 memakai model yang sudah ada).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PROC = ROOT / "processed"
sys.path.insert(0, str(ROOT))
from buat_batch_llm import LLM, MODEL  # noqa: E402
from kappa_anotasi import AMBANG_KAPPA, LABELS, cohen_kappa, fleiss_kappa  # noqa: E402
from voting_llm import mayoritas  # noqa: E402

BAHASA = {"in": "indonesia", "en": "inggris"}

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def per_kelas(y: list[str], p: list[str]) -> pd.DataFrame:
    y, p = np.array(y), np.array(p)
    rows = []
    for c in sorted(set(y) | set(p)):
        benar = int(((y == c) & (p == c)).sum())
        bias, prev = int((p == c).sum()), int((y == c).sum())
        P = benar / bias if bias else 0.0
        R = benar / prev if prev else 0.0
        rows.append({"kelas": c, "n_manusia": prev, "n_prediksi": bias, "precision": P, "recall": R,
                     "f1": 2 * P * R / (P + R) if P + R else 0.0})
    return pd.DataFrame(rows)


def baca_label(nama: str) -> pd.DataFrame | None:
    p = LLM / f"label_{nama}.csv"
    return pd.read_csv(p, dtype=str) if p.exists() else None


def lengkap(df: pd.DataFrame | None, model=MODEL) -> list[str]:
    """Model yang labelnya lengkap (framing & sentimen) pada df."""
    if df is None:
        return []
    return [m for m in model if all(f"{v}_{m}" in df and df[f"{v}_{m}"].notna().all() for v in LABELS)]


def label_manusia() -> pd.DataFrame:
    man = pd.read_csv(ROOT / "anotasi" / "label_manusia.csv", dtype=str)
    smp = pd.read_csv(ROOT / "anotasi" / "sampel_400.csv", dtype=str)
    man = man.merge(smp[["sampel_id", "tweet_id", "induk", "teks"]], on="sampel_id")
    man["kelompok_bahasa"] = man["bahasa"].map(BAHASA).fillna("lainnya")
    return man


def tahap1(man: pd.DataFrame):
    lab = baca_label("pengembangan")
    ada = lengkap(lab)
    if not ada:
        print("[tahap 1] lewati: belum ada model dengan lembar 1_pengembangan yang lolos")
        return
    d = man[man["bagian"] == "pengembangan"].merge(lab, on="tweet_id", how="inner")
    rows, ring = [], []
    for v, cats in LABELS.items():
        s = d[d[f"{v}_akhir"].notna()]
        for m in ada:
            y, p = s[f"{v}_akhir"].tolist(), s[f"{v}_{m}"].tolist()
            ring.append({"dimensi": v, "model": m, "n": len(s), "pct_sama_manusia": 100 * np.mean(np.array(y) == np.array(p)),
                         "cohen_kappa": cohen_kappa(y, p, cats), "macro_f1": per_kelas(y, p)["f1"].mean()})
            for r in s[s[f"{v}_{m}"] != s[f"{v}_akhir"]].to_dict("records"):
                rows.append({"sampel_id": r["sampel_id"], "dimensi": v, "model": m,
                             "label_manusia": r[f"{v}_akhir"], "label_model": r[f"{v}_{m}"],
                             "induk": r["induk"], "teks": r["teks"]})
    pd.DataFrame(rows).to_csv(LLM / "kesalahan_pengembangan.csv", index=False, encoding="utf-8-sig")
    rg = pd.DataFrame(ring)
    rg.to_csv(LLM / "evaluasi_pengembangan.csv", index=False)
    print(f"[tahap 1] model {', '.join(ada)}: {len(rows)} kesalahan -> llm/kesalahan_pengembangan.csv")
    print(rg.round(3).to_string(index=False))


def tahap2(man: pd.DataFrame):
    korpus = baca_label("korpus")
    if korpus is None or len(lengkap(korpus)) < len(MODEL):
        print("[tahap 2] lewati: label korpus belum lengkap untuk ketiga model")
        return
    d0 = man[man["bagian"] == "validasi"].merge(korpus, on="tweet_id", how="left")
    eval_rows, kelas_rows = [], []
    for v, cats in LABELS.items():
        mcols = [f"{v}_{m}" for m in MODEL]
        d = d0.copy()
        d[f"{v}_llm"] = [mayoritas(r)[0] for r in d[mcols].itertuples(index=False)]
        ada_manusia = d[f"{v}_akhir"].notna()
        ada_llm = d[f"{v}_llm"].notna()
        eval_rows.append({"dimensi": v, "pembanding": "antar_3_llm", "bahasa": "semua", "n": len(d),
                          "ukuran": "fleiss_kappa",
                          "nilai": fleiss_kappa([list(r) for r in d[mcols].itertuples(index=False)], cats)})
        penilai = [(m, f"{v}_{m}", ada_manusia) for m in MODEL] + [("mayoritas_llm", f"{v}_llm", ada_manusia & ada_llm)]
        for nama, col, mask in penilai:
            for bhs in ["semua", "indonesia", "inggris", "lainnya"]:
                s = d[mask] if bhs == "semua" else d[mask & (d["kelompok_bahasa"] == bhs)]
                if s.empty:
                    continue
                y, p = s[f"{v}_akhir"].tolist(), s[col].tolist()
                pk = per_kelas(y, p)
                base = {"dimensi": v, "pembanding": nama, "bahasa": bhs, "n": len(s)}
                k = cohen_kappa(y, p, cats)
                eval_rows.append({**base, "ukuran": "cohen_kappa_vs_manusia", "nilai": k,
                                  "memenuhi_0.61": (k >= AMBANG_KAPPA) if nama == "mayoritas_llm" and bhs == "semua" else None})
                eval_rows.append({**base, "ukuran": "macro_f1", "nilai": pk["f1"].mean()})
                if bhs == "semua":
                    kelas_rows.append(pk.assign(dimensi=v, pembanding=nama))
        print(f"[tahap 2/{v}] dikeluarkan: {(~ada_manusia).sum()} tanpa label manusia, "
              f"{(ada_manusia & ~ada_llm).sum()} tanpa mayoritas LLM (1-1-1)")

    ev = pd.DataFrame(eval_rows)
    ev.to_csv(PROC / "evaluasi_llm.csv", index=False)
    pd.concat(kelas_rows)[["dimensi", "pembanding", "kelas", "n_manusia", "n_prediksi", "precision",
                           "recall", "f1"]].to_csv(PROC / "evaluasi_llm_per_kelas.csv", index=False)
    print(ev[ev["bahasa"] == "semua"].pivot_table(index=["dimensi", "pembanding"], columns="ukuran",
                                                 values="nilai").round(3).to_string())
    for v in LABELS:
        k = ev[(ev.dimensi == v) & (ev.pembanding == "mayoritas_llm") & (ev.bahasa == "semua")
               & (ev.ukuran == "cohen_kappa_vs_manusia")]["nilai"]
        if len(k):
            print(f"[syarat] {v}: kappa mayoritas LLM vs manusia {k.iloc[0]:.3f} -> "
                  f"{'MEMENUHI' if k.iloc[0] >= AMBANG_KAPPA else 'BELUM MEMENUHI'}")


def tahap3():
    korpus, ulang = baca_label("korpus"), baca_label("ulang_validasi")
    ada = [m for m in lengkap(ulang) if m in lengkap(korpus)]
    if not ada:
        print("[tahap 3] lewati: belum ada model dengan label korpus dan ulang validasi yang lengkap")
        return
    j = ulang.merge(korpus, on="tweet_id", suffixes=("_ulang", "_korpus"), validate="1:1")
    rows = []
    for v, cats in LABELS.items():
        for m in ada:
            a, b = j[f"{v}_{m}_korpus"], j[f"{v}_{m}_ulang"]
            rows.append({"dimensi": v, "model": m, "n": len(j), "pct_sepakat": 100 * (a == b).mean(),
                         "cohen_kappa": cohen_kappa(a.tolist(), b.tolist(), cats)})
    kd = pd.DataFrame(rows)
    kd.to_csv(PROC / "evaluasi_llm_konsistensi.csv", index=False)
    print(f"[tahap 3] konsistensi tahap 2 vs ulang validasi ({len(j)} tweet):")
    print(kd.round(3).to_string(index=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tahap", choices=["1", "2", "3", "semua"], default="semua")
    t = ap.parse_args().tahap
    man = label_manusia()
    if t in ("1", "semua"):
        tahap1(man)
    if t in ("2", "semua"):
        tahap2(man)
    if t in ("3", "semua"):
        tahap3()


if __name__ == "__main__":
    main()
