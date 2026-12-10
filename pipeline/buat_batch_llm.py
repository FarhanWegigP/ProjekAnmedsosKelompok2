#!/usr/bin/env python
"""Acuan korpus pelabelan LLM (Bab III 3.6.3): kode samaran, urutan, dan isi setiap tweet.

Pelabelan dilakukan lewat satu lembar Excel per model (dibuat terpisah di folder anotasi LLM, lihat
llm.folder_anotasi di config.yaml). File di sini adalah acuan untuk memeriksa lembar tersebut.

Membuat (data/llm/):
  batch/korpus_NNN.json        - seluruh tweet yang dapat dilabeli, urutan acak (seed tetap), 50 per file;
                                 gabungan korpus_001..054 = urutan baris lembar Excel
  batch/validasi_NNN.json, batch/pengembangan_NNN.json - subset 300/100 tweet sampel anotasi (acuan)
  peta_id.csv                  - kode samaran -> tweet_id asli (LOKAL SAJA, jangan diberikan ke model)
  manifest.json                - seed, hash prompt, daftar kode samaran per himpunan
  prompt_arsip/<sha12>.md      - salinan setiap versi prompt sumber
  PANDUAN_USER.md              - alur pelabelan Excel tiga tahap
  log_pelabelan.csv            - templat log per model (diisi manual); tidak ditimpa bila sudah ada

Kode samaran dipakai, bukan tweet_id asli, karena data ber-ID asli hanya disimpan di perangkat peneliti (3.3).
Menjalankan ulang aman: file acuan yang isinya berubah tidak ditimpa tanpa --force.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent
LLM = ROOT / "llm"
BATCH = LLM / "batch"
HASIL = LLM / "hasil"
PROMPT = ROOT / "prompt" / "prompt_pelabelan_v0.md"  # hanya dibaca
UKURAN_BATCH = 50
MODEL = ["claude", "gpt", "gemini"]
NAMA_LEMBAR = "lembar_anotasi_llm.xlsx"

sys.path.insert(0, str(ROOT))
from sampel_anotasi import populasi  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def folder_anotasi(cfg: dict) -> Path:
    """Folder lembar Excel model (di luar repo): <folder>/<model>/lembar_anotasi_llm.xlsx."""
    rel = (cfg.get("llm") or {}).get("folder_anotasi") or f"../../{ROOT.parent.name}_anotasi_llm"
    return (ROOT / rel).resolve()


def korpus_acuan() -> pd.DataFrame:
    """id, induk, teks sesuai urutan baris lembar Excel (gabungan korpus_001..NNN)."""
    rows = []
    for p in sorted(BATCH.glob("korpus_*.json")):
        rows += json.loads(p.read_text(encoding="utf-8"))
    return pd.DataFrame(rows, columns=["id", "induk", "teks"])


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


PANDUAN = r"""# Panduan pelabelan LLM (alur Excel tiga tahap)

Semua lembar ada di luar repositori: `{folder}\<tahap>\<model>\` berisi `lembar_anotasi_llm.xlsx` dan
`PROMPT.md`. Model: `claude` (Claude Code), `gpt` (Codex), `gemini` (Antigravity).

| Tahap | Folder | Isi | Tujuan |
|---|---|---|---|
| 1 | `1_pengembangan` | 100 tweet pengembangan | melihat kesalahan model untuk menyusun prompt final |
| 2 | `2_korpus` | 2.664 tweet | label analisis; 300 tweet validasi diambil dari sini untuk evaluasi |
| 3 | `3_ulang_validasi` | 300 tweet validasi | dilabeli ulang untuk uji konsistensi |

**Tahap 2 dan 3 baru dijalankan setelah prompt final ditaruh sebagai `PROMPT.md` di folder tahap
tersebut.** Jangan memakai PROMPT tahap 1 untuk tahap 2 dan 3.

Aturan setiap sesi:
1. Buka **hanya folder model yang bersangkutan** di aplikasinya, misalnya `{folder}_pengembangan\gpt`
   di Codex. JANGAN membuka repositori proyek di aplikasi tersebut, karena repositori memuat
   `peta_id.csv`, data mentah ber-ID asli, dan `.env`. Folder dipisah per model agar satu model tidak
   melihat jawaban model lain.
2. Gunakan **percakapan baru** untuk setiap tahap, terutama tahap 3, agar model tidak mengingat label
   tahap 2.
3. Minta model membaca `PROMPT.md`, lalu mengisi lembar Excel sampai semua baris berlabel.
4. Catat versi model persis yang tampil di aplikasi dan tanggalnya di `data/llm/log_pelabelan.csv`.
5. Dari folder `data/`, jalankan `python kumpul_hasil_llm.py`. Skrip memeriksa semua tahap: jumlah baris,
   id, kolom induk/teks, sel kosong, dan label yang sah. Lembar yang lolos diarsipkan ke `data/llm/hasil/`
   bersama PROMPT.md-nya. Masalah tercantum di `data/llm/status_lembar.csv` dan tidak diperbaiki otomatis.

Setelah tiap tahap:
- Tahap 1: `python evaluasi_llm.py --tahap 1` -> `llm/kesalahan_pengembangan.csv` dan
  `llm/evaluasi_pengembangan.csv`, bahan untuk prompt final.
- Tahap 2: `python evaluasi_llm.py --tahap 2` -> kappa/F1 pada 300 tweet validasi (syarat kappa mayoritas
  LLM >= 0,61). Bila terpenuhi: `python voting_llm.py`, lalu `python uji_chisquare.py`.
- Tahap 3: `python evaluasi_llm.py --tahap 3` -> kesepakatan dan kappa antara tahap 2 dan tahap 3.
"""


def tulis_json(p: Path, data, force: bool):
    teks = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    if p.exists() and p.read_text(encoding="utf-8") != teks and not force:
        sys.exit(f"{p.name} sudah ada dengan isi berbeda; tidak ditimpa (pakai --force bila disengaja, "
                 "lembar Excel yang sudah dibuat menjadi tidak cocok).")
    p.write_text(teks, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--force", action="store_true", help="timpa file acuan yang isinya berubah")
    args = ap.parse_args()
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    seed = cfg["analysis"].get("seed", 42)
    BATCH.mkdir(parents=True, exist_ok=True)
    HASIL.mkdir(exist_ok=True)

    tw = populasi(cfg).sort_values("tweet_id").reset_index(drop=True)
    tw["id"] = [f"T{i:04d}" for i in range(1, len(tw) + 1)]
    smp = pd.read_csv(ROOT / "anotasi" / "sampel_400.csv", dtype=str)
    assert set(smp["tweet_id"]) <= set(tw["tweet_id"]), "sampel_400 tidak cocok dengan populasi"
    tw[["id", "tweet_id"]].to_csv(LLM / "peta_id.csv", index=False)
    rec = tw.set_index("tweet_id")

    rng = np.random.default_rng(seed)
    himpunan = {
        "korpus": tw["tweet_id"].tolist(),
        "validasi": sorted(smp.loc[smp["bagian"] == "validasi", "tweet_id"]),
        "pengembangan": sorted(smp.loc[smp["bagian"] == "pengembangan", "tweet_id"]),
    }
    manifest = {"seed": seed, "ukuran_batch": UKURAN_BATCH, "prompt": str(PROMPT.relative_to(ROOT)),
                "prompt_sha256": sha256(PROMPT), "himpunan": {}}
    for nama, ids in himpunan.items():
        ids = [ids[i] for i in rng.permutation(len(ids))]
        batches = {}
        for b, s in enumerate(range(0, len(ids), UKURAN_BATCH), 1):
            nb = f"{nama}_{b:03d}"
            isi = [{"id": rec.at[t, "id"], "induk": rec.at[t, "induk"], "teks": rec.at[t, "teks"]}
                   for t in ids[s:s + UKURAN_BATCH]]
            tulis_json(BATCH / f"{nb}.json", isi, args.force)
            batches[nb] = [x["id"] for x in isi]
        manifest["himpunan"][nama] = batches
        print(f"[acuan] {nama}: {len(ids)} tweet")
    (LLM / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    arsip = LLM / "prompt_arsip"
    arsip.mkdir(exist_ok=True)
    (arsip / f"{manifest['prompt_sha256'][:12]}.md").write_bytes(PROMPT.read_bytes())
    (LLM / "PANDUAN_USER.md").write_text(PANDUAN.replace("{folder}", str(folder_anotasi(cfg))),
                                         encoding="utf-8")
    log = LLM / "log_pelabelan.csv"
    if not log.exists():
        pd.DataFrame([{"model": m, "aplikasi": a, "versi_model": "", "tanggal_mulai": "",
                       "tanggal_selesai": "", "catatan": ""}
                      for m, a in zip(MODEL, ["Claude Code", "Codex", "Antigravity"])]).to_csv(log, index=False)
        print(f"[log] templat {log.name} dibuat; isi versi_model dan tanggal secara manual")


if __name__ == "__main__":
    main()
