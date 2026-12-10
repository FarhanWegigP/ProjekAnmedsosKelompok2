#!/usr/bin/env python
"""Validasi dan pengumpulan lembar Excel pelabelan LLM per tahap:
<folder_anotasi>/<tahap>/<model>/lembar_anotasi_llm.xlsx (+ PROMPT.md).

Tahap (subset kode samaran dari llm/manifest.json):
  1_pengembangan   - 100 tweet pengembangan (penyempurnaan prompt)
  2_korpus         - 2.664 tweet seluruh korpus (label analisis; 300 tweet validasi diambil dari sini)
  3_ulang_validasi - 300 tweet validasi dilabeli ulang (uji konsistensi)

Pemeriksaan tiap lembar (tidak ada perbaikan otomatis):
  - sheet "anotasi" dengan kolom tepat id, induk, teks, framing, sentimen
  - jumlah baris = ukuran subset (baris kosong sama sekali di akhir diabaikan); himpunan id = subset, tanpa duplikat
  - induk dan teks setiap baris sama dengan acuan untuk id tersebut (llm/batch/korpus_*.json; hanya CRLF/LF
    yang disamakan). Label dikaitkan lewat id, sehingga urutan baris tidak memengaruhi hasil.
  - tidak ada sel framing/sentimen kosong; label termasuk himpunan yang sah
Status: ok / belum_lengkap (hanya sel label kosong) / gagal / belum_ada.
PROMPT.md: hash dicatat; peringatan bila tidak ada atau berbeda antarmodel dalam satu tahap.
Lembar yang lolos disalin ke llm/hasil/<tahap>/<model>/lembar_<sha12>.xlsx (arsip). Bila lembar tidak ada
lagi di folder anotasi, arsip terbaru yang dipakai.

Output (llm/):
  status_lembar.csv     - per tahap x model: status, baris terisi, hash prompt, masalah
  riwayat_hasil.csv     - hash setiap lembar yang lolos + hash PROMPT.md-nya (ditambah, tidak ditimpa)
  label_pengembangan.csv, label_korpus.csv, label_ulang_validasi.csv
                        - tweet_id, framing_claude, framing_gpt, framing_gemini, sentimen_* (lembar yang lolos)
"""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from buat_batch_llm import HASIL, LLM, MODEL, NAMA_LEMBAR, folder_anotasi, korpus_acuan, sha256  # noqa: E402
from sampel_anotasi import FRAMING, SENTIMEN  # noqa: E402

# tahap -> (himpunan di manifest, nama file label)
TAHAP = {"1_pengembangan": ("pengembangan", "label_pengembangan.csv"),
         "2_korpus": ("korpus", "label_korpus.csv"),
         "3_ulang_validasi": ("validasi", "label_ulang_validasi.csv")}
KOLOM = ["id", "induk", "teks", "framing", "sentimen"]
DIZINKAN = {"framing": set(FRAMING), "sentimen": set(SENTIMEN)}

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def sel(v) -> str:
    return "" if v is None else str(v).replace("\r\n", "\n")


def periksa(p: Path, subset: list[str], acuan: pd.DataFrame) -> tuple[pd.DataFrame | None, str, list[str], int]:
    """(label per id, status, masalah, n_baris_terisi_lengkap). acuan: index id, kolom induk & teks."""
    try:
        wb = load_workbook(p, read_only=True, data_only=True)
    except Exception as e:
        return None, "gagal", [f"tidak dapat dibuka: {str(e)[:80]}"], 0
    sheets = wb.sheetnames
    if "anotasi" not in sheets:
        wb.close()
        return None, "gagal", [f"sheet 'anotasi' tidak ada (sheet: {sheets})"], 0
    rows = [list(r) for r in wb["anotasi"].iter_rows(values_only=True)]
    wb.close()
    masalah = [f"[peringatan] sheet tambahan {sheets}"] if len(sheets) > 1 else []
    header = [sel(v).strip() for v in rows[0]] if rows else []
    while header and header[-1] == "":
        header.pop()
    if header != KOLOM:
        return None, "gagal", masalah + [f"kolom berubah: {header}"], 0
    data = [[sel(v) for v in (r + [None] * 5)[:5]] for r in rows[1:]]
    while data and all(v == "" for v in data[-1]):
        data.pop()
    df = pd.DataFrame(data, columns=KOLOM)
    if len(df) != len(subset):
        return None, "gagal", masalah + [f"{len(df)} baris, seharusnya {len(subset)}"], 0
    dup = df.loc[df["id"].duplicated(), "id"].tolist()
    hilang, asing = set(subset) - set(df["id"]), set(df["id"]) - set(subset)
    if dup or hilang or asing:
        return None, "gagal", masalah + [f"id tidak cocok dengan subset: ganda {dup[:3]}, hilang "
                                         f"{sorted(hilang)[:3]}, asing {sorted(asing)[:3]}"], 0
    ref = acuan.loc[df["id"]]
    for c in ("induk", "teks"):
        beda = df.index[df[c].values != ref[c].fillna("").map(sel).values]
        if len(beda):
            contoh = ", ".join(f"baris {i + 2}" for i in beda[:5])
            masalah.append(f"kolom {c} berubah pada {len(beda)} baris ({contoh})")
    kosong = (df["framing"].str.strip() == "") | (df["sentimen"].str.strip() == "")
    for v, ok in DIZINKAN.items():
        salah = df[(df[v].str.strip() != "") & ~df[v].isin(ok)]
        if len(salah):
            contoh = ", ".join(f"baris {i + 2}={x!r}" for i, x in zip(salah.index[:3], salah[v][:3]))
            masalah.append(f"{len(salah)} label {v} tidak sah ({contoh})")
    n_isi = int((~kosong).sum())
    if any(not m.startswith("[peringatan]") for m in masalah):
        return None, "gagal", masalah, n_isi
    if kosong.any():
        return None, "belum_lengkap", masalah + [f"{int(kosong.sum())} baris belum berlabel lengkap "
                                                 f"(pertama: baris {int(kosong.idxmax()) + 2})"], n_isi
    return df.set_index("id")[["framing", "sentimen"]], "ok", masalah, n_isi


def main():
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    root = folder_anotasi(cfg)
    man = json.loads((LLM / "manifest.json").read_text(encoding="utf-8"))
    acuan = korpus_acuan().set_index("id")
    peta = dict(pd.read_csv(LLM / "peta_id.csv", dtype=str).itertuples(index=False))
    riw_p = LLM / "riwayat_hasil.csv"
    kol_riw = ["tahap", "model", "file_sha256", "arsip", "prompt_sha256", "waktu_file", "dikumpulkan"]
    riw = pd.read_csv(riw_p, dtype=str).reindex(columns=kol_riw) if riw_p.exists() else pd.DataFrame(columns=kol_riw)

    status, baru = [], []
    for tahap, (himp, nama_label) in TAHAP.items():
        subset = [i for b in man["himpunan"][himp].values() for i in b]
        label = pd.DataFrame({"tweet_id": [peta[i] for i in subset]}, index=subset)
        prompts = {}
        for m in MODEL:
            folder = root / tahap / m
            pm = folder / "PROMPT.md"
            prompts[m] = sha256(pm) if pm.exists() else ""
            p, lokasi = folder / NAMA_LEMBAR, "folder_anotasi"
            if not p.exists():
                arsip = sorted((HASIL / tahap / m).glob("lembar_*.xlsx"), key=lambda x: x.stat().st_mtime)
                if not arsip:
                    status.append({"tahap": tahap, "model": m, "status": "belum_ada", "baris_terisi": 0,
                                   "n_subset": len(subset), "masalah": f"{p} tidak ada"})
                    continue
                p, lokasi = arsip[-1], "arsip"
            df, st, masalah, n_isi = periksa(p, subset, acuan)
            if not prompts[m] and lokasi == "folder_anotasi":
                masalah.append("[peringatan] PROMPT.md belum ada di folder ini")
            waktu = datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
            status.append({"tahap": tahap, "model": m, "status": st, "baris_terisi": n_isi,
                           "n_subset": len(subset), "lokasi": lokasi, "prompt_sha256": prompts[m][:12],
                           "file": str(p), "waktu_file": waktu, "masalah": " | ".join(masalah)})
            if df is None:
                continue
            h = sha256(p)
            tujuan = HASIL / tahap / m / f"lembar_{h[:12]}.xlsx"
            if not tujuan.exists():
                tujuan.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, tujuan)
                if prompts[m]:
                    shutil.copy2(folder / "PROMPT.md", tujuan.with_name(f"PROMPT_{h[:12]}.md"))
            if h not in set(riw.loc[(riw["tahap"] == tahap) & (riw["model"] == m), "file_sha256"]):
                baru.append({"tahap": tahap, "model": m, "file_sha256": h,
                             "arsip": f"llm/hasil/{tahap}/{m}/{tujuan.name}", "prompt_sha256": prompts[m],
                             "waktu_file": waktu, "dikumpulkan": datetime.now().isoformat(timespec="seconds")})
            label[f"framing_{m}"] = df.loc[subset, "framing"].values
            label[f"sentimen_{m}"] = df.loc[subset, "sentimen"].values
        beda_prompt = {v for v in prompts.values() if v}
        if len(beda_prompt) > 1:
            print(f"[peringatan] {tahap}: PROMPT.md berbeda antarmodel ({ {m: v[:12] for m, v in prompts.items()} })")
        kol = ["tweet_id"] + [f"{v}_{m}" for v in ("framing", "sentimen") for m in MODEL]
        label.reindex(columns=kol).to_csv(LLM / nama_label, index=False)

    st = pd.DataFrame(status).fillna("")
    st.to_csv(LLM / "status_lembar.csv", index=False)
    if baru:
        pd.concat([riw, pd.DataFrame(baru)]).to_csv(riw_p, index=False)
    for r in st.itertuples():
        print(f"[{r.tahap}/{r.model}] {r.status}: {r.baris_terisi}/{r.n_subset} baris terisi"
              + (f" ({r.lokasi})" if getattr(r, "lokasi", "") else "")
              + (f" - {r.masalah}" if r.masalah else ""))
    print(f"[selesai] {len(baru)} lembar baru diarsipkan")


if __name__ == "__main__":
    main()
