# Panduan pelabelan LLM (alur Excel tiga tahap)

Semua lembar ada di luar repositori: `D:\projekanmedsossem7_anotasi_llm\<tahap>\<model>\` berisi `lembar_anotasi_llm.xlsx` dan
`PROMPT.md`. Model: `claude` (Claude Code), `gpt` (Codex), `gemini` (Antigravity).

| Tahap | Folder | Isi | Tujuan |
|---|---|---|---|
| 1 | `1_pengembangan` | 100 tweet pengembangan | melihat kesalahan model untuk menyusun prompt final |
| 2 | `2_korpus` | 2.664 tweet | label analisis; 300 tweet validasi diambil dari sini untuk evaluasi |
| 3 | `3_ulang_validasi` | 300 tweet validasi | dilabeli ulang untuk uji konsistensi |

**Tahap 2 dan 3 baru dijalankan setelah prompt final ditaruh sebagai `PROMPT.md` di folder tahap
tersebut.** Jangan memakai PROMPT tahap 1 untuk tahap 2 dan 3.

Aturan setiap sesi:
1. Buka **hanya folder model yang bersangkutan** di aplikasinya, misalnya `D:\projekanmedsossem7_anotasi_llm_pengembangan\gpt`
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
