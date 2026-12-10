# Struktur Wacana Polemik Bridgeplay-NotProton di X

**Analisis Jaringan Interaksi, Komunitas Audiens, dan Framing dalam Isu Etika Open Source**

Final Project Analisis Media Sosial, Kelompok 2
Program Studi Sains Data, Fakultas Teknologi Informasi dan Sains Data, Universitas Sebelas Maret, 2026

| Nama | NIM |
|---|---|
| Farhan Wegig Pramudito | L0223014 |
| Regina Aurellia Tsaqif | L0223037 |
| Risquina Angelica Arvintyani | L0223038 |

![Jaringan percakapan lapis reply, quote, dan mention yang diwarnai per komunitas Leiden](gambar/graf_komunitas_gephi.png)

## Rumusan masalah

1. Komunitas apa saja yang terbentuk dalam percakapan tentang Bridgeplay di X berdasarkan jaringan interaksi, dan akun mana yang menjembatani antarkomunitas?
2. Framing apa yang paling banyak dibicarakan, bagaimana kecenderungan sentimennya, dan bagaimana sebarannya berbeda antarkomunitas?
3. Bagaimana struktur jaringan percakapan, dan akun mana yang paling berpengaruh?

## Ringkasan hasil

| RM | Hasil utama |
|---|---|
| 1 | Leiden menemukan 17 komunitas (12 berisi minimal 10 akun) dengan modularitas 0,560. Skor z terhadap 20 jaringan acak adalah 13,66, dan NMI terhadap 10 seed lain serta Louvain minimal 0,844. Sepuluh akun dengan betweenness tertinggi masing-masing menjembatani 9 sampai 11 komunitas besar. |
| 2 | Dari 2.532 tweet yang memiliki label mayoritas framing, etika pemberian kredit menjadi framing spesifik terbanyak (24,6%). Sentimennya 48,0% negatif, 43,4% netral, dan 8,6% positif. Sebaran framing berbeda antarkomunitas (χ² = 644,19, df = 60, p < 0,001, Cramér's V = 0,226). |
| 3 | Jaringan berisi 952 akun dan 2.645 edge dengan densitas 0,0029, dan tergolong tipe *clustered* menurut Himelboim. Pengaruh terpusat pada sedikit akun, terutama raymondchins (PageRank 0,074), dan 9 dari 10 akun dengan PageRank tertinggi juga termasuk 10 akun dengan jangkauan Independent Cascade terluas. |

Pembahasan lengkap ada di [laporan/Laporan_Final_Project_Kelompok2.docx](laporan/Laporan_Final_Project_Kelompok2.docx).

## Struktur repositori

```
laporan/        laporan akhir (.docx)
gambar/         graf komunitas dari Gephi dan diagram alur penelitian
pipeline/       seluruh kode, konfigurasi, dan hasil olahan
  prompt/       prompt pelabelan LLM (v0 awal, v1 final)
  anotasi/      label anotator manusia, label akhir, dan Fleiss' kappa
  llm/          label dari tiga LLM per tahap dan evaluasi pengembangan prompt
  processed/    hasil analisis jaringan, evaluasi LLM, dan uji chi-square
```

## Alur pipeline

Semua script ada di folder `pipeline/` dan dijalankan berurutan. Rincian setiap tahap ada di [pipeline/PROSES_DATA_DAN_ANALISIS.md](pipeline/PROSES_DATA_DAN_ANALISIS.md).

| No | Script | Fungsi | Output utama |
|---|---|---|---|
| 1 | `scraper.py` | Mengumpulkan tweet, reply, quote, dan retweet lewat twitterapi.io, menyaring topik, lalu meng-*hash* ID akun | `processed/tweets.csv`, `edges_events.csv`, `users.csv` (tidak dibagikan) |
| 2 | `analisis_jaringan.py` | Membangun jaringan, mendeteksi komunitas Leiden, menguji stabilitas dan keacakan, serta menghitung PageRank, betweenness, dan simulasi Independent Cascade | `statistik_lapis.csv`, `node_metrik_*.csv`, `komunitas_*.csv`, `akun_penghubung_*.csv`, `pengaruh_top10_*.csv`, `edges_gephi_*.csv` |
| 3 | `sampel_anotasi.py` | Mengambil 400 tweet sampel berstrata komunitas untuk anotasi manusia | lembar anotasi (tidak dibagikan) |
| 4 | `kappa_anotasi.py` | Menghitung Fleiss' kappa tiga anotator | `anotasi/kappa_manusia.csv`, `anotasi/label_manusia.csv` |
| 5 | `buat_batch_llm.py` | Menyiapkan batch tweet untuk dilabeli tiga LLM secara *zero-shot* | lembar pelabelan LLM |
| 6 | `kumpul_hasil_llm.py` | Mengumpulkan label dari Claude Opus 5.5, GPT 6 Luna, dan Gemini 4 Hydrogen | `llm/label_*.csv` |
| 7 | `voting_llm.py` | Menentukan label akhir dengan *majority vote* | `anotasi/label_final.csv`, `processed/voting_ringkasan.csv` |
| 8 | `evaluasi_llm.py` | Membandingkan label LLM dengan label manusia (Cohen's kappa, macro-F1) | `processed/evaluasi_llm*.csv` |
| 9 | `uji_chisquare.py` | Menguji hubungan komunitas dengan framing dan sentimen | `processed/chisquare_*.csv` |

Visualisasi jaringan dibuat di Gephi 0.11 dengan `processed/node_metrik_reply_quote_mention.csv` sebagai tabel node dan `processed/edges_gephi_reply_quote_mention.csv` sebagai tabel edge. Layout memakai ForceAtlas2 (LinLog), warna node mengikuti kolom `komunitas`, dan ukuran node mengikuti `pagerank`.

## Data dan privasi

Repositori ini hanya memuat kode dan hasil olahan. Teks tweet, profil akun, dan data interaksi mentah tidak dibagikan untuk melindungi privasi pengguna dan mengikuti ketentuan X, yang hanya membolehkan berbagi ID tweet.

- ID akun pada semua file sudah di-*hash* dengan SHA-256 dan *salt* rahasia. Satu-satunya akun yang tidak dianonimkan adalah akun publik `raymondchins`.
- File label (`llm/label_*.csv`, `anotasi/label_final.csv`) hanya memuat ID tweet dan labelnya.
- Akibatnya, sebagian besar script tidak dapat dijalankan ulang langsung dari repositori ini, sehingga hasil olahannya disediakan di `processed/`, `anotasi/`, dan `llm/`. Untuk mengumpulkan data sendiri, salin `pipeline/.env.example` menjadi `pipeline/.env`, lalu isi API key twitterapi.io dan `HASH_SALT` milik sendiri.

## Instalasi

```bash
cd pipeline
python -m venv .venv
.venv\Scripts\activate        # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

Seluruh analisis memakai seed 42, sehingga hasilnya sama setiap kali dijalankan ulang.
