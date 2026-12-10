#!/usr/bin/env python
"""Voting mayoritas tiga LLM untuk seluruh korpus (Bab III 3.6.3).

Masukan: llm/label_korpus.csv dari kumpul_hasil_llm.py.
Framing dan sentimen di-voting terpisah: label dipakai bila sedikitnya 2 dari 3 model sepakat;
tweet 1-1-1 tidak mendapat label pada dimensi tersebut (dikeluarkan dari uji chi-square) dan dihitung.

Output:
  anotasi/label_final.csv          - tweet_id, framing, sentimen (+ jumlah model yang sepakat), masukan uji_chisquare.py
  processed/voting_ringkasan.csv   - per dimensi: n, sepakat 3/3, 2/3, 1-1-1 (jumlah & persen)
Tidak menulis apa pun bila ada tweet korpus yang belum dilabeli ketiga model, kecuali --izinkan-tidak-lengkap.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from buat_batch_llm import LLM, MODEL  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def mayoritas(labels) -> tuple[str | None, int]:
    """Label mayoritas dan jumlah model yang memilihnya; None bila tidak ada yang dipilih >= 2 model."""
    c = Counter(labels).most_common(1)[0]
    return (c[0], c[1]) if c[1] >= 2 else (None, 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--izinkan-tidak-lengkap", action="store_true")
    args = ap.parse_args()
    man = json.loads((LLM / "manifest.json").read_text(encoding="utf-8"))
    n_korpus = sum(len(v) for v in man["himpunan"]["korpus"].values())
    src = LLM / "label_korpus.csv"
    df = pd.read_csv(src, dtype=str) if src.exists() else pd.DataFrame(columns=["tweet_id"])
    cols = [f"{v}_{m}" for v in ("framing", "sentimen") for m in MODEL]
    df = df.reindex(columns=["tweet_id"] + cols)
    lengkap = df[cols].notna().all(axis=1)
    kurang = n_korpus - int(lengkap.sum())
    if kurang:
        msg = f"{kurang} dari {n_korpus} tweet korpus belum dilabeli lengkap oleh ketiga model"
        if not args.izinkan_tidak_lengkap:
            sys.exit(msg + "; jalankan kumpul_hasil_llm.py dan lengkapi lembar yang belum lolos.")
        print(f"[peringatan] {msg}; hanya tweet lengkap yang di-voting")
    df = df[lengkap].copy()

    ring = []
    for v in ("framing", "sentimen"):
        hasil = [mayoritas(r) for r in df[[f"{v}_{m}" for m in MODEL]].itertuples(index=False)]
        df[v] = [h[0] for h in hasil]
        df[f"{v}_n_setuju"] = [h[1] for h in hasil]
        n = len(df)
        c = df[f"{v}_n_setuju"].value_counts()
        ring.append({"dimensi": v, "n_tweet": n,
                     "sepakat_3": int(c.get(3, 0)), "pct_sepakat_3": 100 * c.get(3, 0) / n if n else float("nan"),
                     "sepakat_2": int(c.get(2, 0)), "pct_sepakat_2": 100 * c.get(2, 0) / n if n else float("nan"),
                     "tanpa_mayoritas_111": int(c.get(1, 0)),
                     "pct_tanpa_mayoritas": 100 * c.get(1, 0) / n if n else float("nan")})
    df[["tweet_id", "framing", "sentimen", "framing_n_setuju", "sentimen_n_setuju"]] \
        .to_csv(ROOT / "anotasi" / "label_final.csv", index=False)
    r = pd.DataFrame(ring)
    r.to_csv(ROOT / "processed" / "voting_ringkasan.csv", index=False)
    print(r.round(2).to_string(index=False))
    print("[selesai] anotasi/label_final.csv siap untuk uji_chisquare.py")


if __name__ == "__main__":
    main()
