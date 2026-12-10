# Proses Data dan Analisis Jaringan: Polemik Bridgeplay–NotProton di X

Dokumen ini mencatat apa yang dilakukan dari pengambilan data sampai analisis jaringan (RQ1 & RQ2), beserta angka dan alasannya. Isinya disusun mengikuti urutan subbab Bab III supaya bisa langsung diolah jadi teks.

Status per 20 Nov 2026:
- Build resmi dan analisis jaringan sudah dijalankan. Semua angka di bawah berasal dari `data/processed/`.
- Framing & sentimen (RQ3) **belum** dikerjakan.

---

## Ringkasan angka

| Item | Jumlah |
|---|---|
| Periode | 20 Okt 2026 00.00 – 4 Nov 2026 00.00 WIB |
| Tweet unik (setelah filter) | **2.768** |
| Tweet yang dibuang (di luar topik, beserta turunannya) | 699 |
| Akun dengan profil | 1.638 |
| Interaksi (event) total | 5.849 (reply 2.455, mention 1.455, quote 291, retweet 1.648) |
| Interaksi tanpa retweet | **4.201** |
| Jaringan utama (reply + quote + mention) | **952 node, 2.645 edge** |
| Jaringan gabungan (termasuk retweet) | 1.655 node, 4.164 edge |
| Kredit API terpakai (perkiraan) | ±331.884 kredit, 3.821 request |

---

## 3.x Sumber data dan alat

- **Sumber:** platform X (Twitter), diambil lewat **twitterapi.io**. Ini layanan pihak ketiga, bukan API resmi X. Sebutkan ini apa adanya di Bab III.
- **Endpoint yang dipakai:**
  - `advanced_search`: pencarian kata kunci per jendela waktu.
  - `replies`: semua balasan sebuah tweet.
  - `quotes`: semua quote tweet.
  - `retweeters`: daftar akun yang me-retweet.
- **Alat:** Python 3.12 dengan pustaka `requests`, `pandas`, `networkx`, `numpy`, `scipy`, dan `PyYAML`. Gephi dipakai untuk visualisasi.
- **Kode:**
  - `data/scraper.py`: pengambilan data dan pembentukan dataset.
  - `data/analisis_jaringan.py`: analisis jaringan.
  - `data/config.yaml`: semua parameter, termasuk query, daftar tweet yang dibuang, dan seed.
- Data mentah (JSON per halaman API) disimpan di `data/raw/`. Dataset final ada di `data/processed/`.

## 3.x Teknik pengumpulan data

Ada empat tahap. Keempatnya bisa dijelaskan sebagai *keyword search*, diikuti *conversation expansion* (snowball), diikuti pencarian tambahan, diikuti filter topik.

### Tahap 1: Pencarian kata kunci utama

- **Query:** `bridgeplay OR notproton OR "raymond chin" OR raymondchins`
- **Rentang:** 20 Okt 2026 00.00 sampai 4 Nov 2026 00.00 WIB (batas akhir eksklusif). Tweet rilis Bridgeplay terbit 21 Okt 09.33 WIB.
- **Pemecahan waktu:** rentang dibagi ke jendela **6 jam**, mode `Latest`, maksimal 200 halaman per jendela. Alasannya, pencarian per jendela kecil mengurangi tweet yang terlewat karena batas hasil per pencarian.
- **Bahasa:** semua bahasa (tidak memakai filter `lang`).

### Tahap 2: Perluasan percakapan (conversation expansion)

1. Dari hasil tahap 1, dipilih semua tweet yang dibuat sejak 20 Okt dan punya minimal 1 interaksi (reply + quote + retweet ≥ 1).
2. Untuk tiap tweet terpilih, diambil semua **reply**, **quote**, dan **retweeter**-nya, maksimal 25 halaman per tweet.
3. **Fill-gaps:** jumlah reply/quote yang dilaporkan API dibandingkan dengan yang sudah terambil. Kalau ada selisih ≥ 1, percakapan diambil ulang lebih dalam (reply dari reply, quote dari quote). Proses ini diulang maksimal **8 putaran**.

Tahap ini sumber data terbesar. Sebanyak **2.265 dari 2.768 tweet (82%)** ditemukan lewat endpoint replies.

### Tahap 3: Pencarian tambahan (9 putaran, 13 Nov 2026)

Alasannya: analisis kata pada tweet yang sesuai topik menunjukkan **68% tweet tidak menyebut nama produk/aktor**. Orang membahas kasus ini dengan istilah lain seperti "GPL", "open source", "fork", "nimpa/timpa", "tekbro", "CodeWeavers/CrossOver", atau meme tertentu. Karena itu dilakukan pencarian tambahan dengan istilah tersebut.

Hampir semua istilah ini dipakai juga di topik lain. Contohnya, "GPL" juga nama liga sepak bola Ghana, dan "Raymond" juga nama atlet atau politisi. Karena itu semua query tambahan diberi **filter manual**. Tweet hasil query tambahan hanya masuk dataset kalau sudah dibaca dan dinilai sesuai topik. Daftar ID yang lolos ada di `manual_include_ids` di `config.yaml`.

| Putaran | Strategi | Tweet baru dibaca | Lolos (sesuai topik) |
|---|---|---|---|
| 1 | Istilah teknis/lisensi: GPL, CodeWeavers, "open source" + etika/fork, "raymond" + istilah teknis | 219 | 21 |
| 2 | "open source", fork, timpa/nimpa, CrossOver/Wine, URL repo | ±250 | 14 |
| 3 | Penelusuran akun yang sudah terlibat (`from:akun` + istilah kasus) | 757 | 113 |
| 4 | Istilah/meme khas: nimpa, overclaim, tekbro, vibe coder, Ternak Uang, GDG/DevFest, sapaan "ko Ray", rebrand, AI slop | 322 | 5 |
| 5 | Seluruh tweet non-reply dari 346 penulis paling aktif, 24–27 Okt | 2.271 | 65 |
| 6 | Sama dengan putaran 5, untuk 21–23 Okt dan 27–30 Okt | 3.926 | 2 |
| 7 | Sisa jendela putaran 6, tweet 413 akun yang hanya me-reply, akun baru | 1.515 | 12 |
| 8 | Salah eja nama, "RC" + istilah kasus, meme "hey claude… make no mistake" | ±220 | 0 |
| 9 | Meme "programmer handal", "script kiddie", "larper", quote dari tweet ramai, tweet akun reply-only 26 Okt | ±650 | 2 |

Tweet yang lolos filter manual juga diperluas percakapannya, seperti di tahap 2.

**Bukti kejenuhan (saturation).** Pakai ini untuk berargumen bahwa pengumpulan sudah maksimal:
- Hasil yang lolos per putaran turun tajam: 65, lalu 12, 2, 0, 0, 0, dan 2.
- Pencarian `conversation_id:` pada tweet utama mengembalikan 55 tweet, **0 baru**. Artinya cakupan reply dinilai lengkap.
- Pencarian `to:raymondchins`, `from:raymondchins`, dan "gen ai labs" juga mengembalikan **0 tweet baru**.

Rincian lengkap tiap query dan hasilnya ada dalam komentar di `config.yaml` (bagian `query_tambahan`).

### Tahap 4: Filter topik (pembuangan data di luar topik)

Sebanyak **119 tweet "akar"** dibuang lewat `exclude_tweet_ids`. Saat build, tiap tweet akar dibuang **beserta seluruh turunannya** (reply, quote, retweet, dan apa pun dengan `conversation_id` yang sama). Total yang terbuang **699 tweet**.

Kategori tweet akar:

| Kode | Isi | Jumlah tweet akar |
|---|---|---|
| A | Akar di luar topik (mis. Raymond Chin membahas ekonomi/MSCI, promo acara TV) | 9 |
| B | Cabang percakapan yang melenceng | 9 |
| C | Tagar #PamerAjaDulu / pamer GitHub umum | 8 |
| D | Reply nyasar (tidak berhubungan dengan kasus) | 20 |
| E | Thread di luar topik dari strategi penelusuran akun | 28 |
| E-ragu | Ragu-ragu, dibuang demi kehati-hatian | 3 |
| F | Tweet lama (sebelum periode) yang ikut terkutip | 4 |
| G1–G5 | Hasil baca manual: sepak bola, obrolan bahasa Inggris soal gelar CS, kripto, promo hackathon, dll. | 36 |
| Lainnya | Komplain tiket DevFest | 2 |

> ⚠️ **Penting untuk Bab III dan validitas:** pembacaan manual (memilih tweet sesuai topik dan menandai yang dibuang) dilakukan oleh asisten AI (Claude). Kriteria dan kategori pembuangan sudah kamu setujui ("opsi 2"). Sebaiknya kamu **memeriksa ulang sampel acak**, misalnya 50 tweet yang lolos dan 50 yang dibuang, supaya bisa menulis bahwa filter divalidasi peneliti. Penulisan di Bab III juga harus jujur soal siapa yang melakukan apa.

## 3.x Etika dan anonimisasi

- **ID akun di-hash:** SHA-256 dengan *salt* rahasia (disimpan di `.env`, tidak dipublikasikan), dipotong 16 karakter heksadesimal. Hash-nya konsisten, jadi akun yang sama selalu mendapat kode yang sama, tetapi tidak bisa dibalik ke akun aslinya.
- **Pengecualian:** hanya akun publik yang menjadi subjek kasus, yaitu **@raymondchins**, yang tidak di-hash.
- **Teks tweet:** semua `@username` di teks dan bio diganti `@user`, kecuali akun publik. Tanpa langkah ini, hashing tidak ada gunanya karena username masih terbaca di teks.
- **Username** akun non-publik dikosongkan di `users.csv`.
- **Konsekuensi untuk penulisan hasil:** akun selain @raymondchins disebut dengan kode, misalnya "akun bd80…" atau "Akun A", dan peran/ciri umumnya dideskripsikan tanpa menyebut identitas.

## 3.x Konstruksi jaringan

**Node** adalah akun. **Edge** berarah dari akun pelaku ke akun sasaran. Jenis edge:

| Jenis | Arah edge | Catatan |
|---|---|---|
| reply | pembalas → penulis tweet yang dibalas | |
| quote | pengutip → penulis tweet yang dikutip | |
| mention | penulis → akun yang di-@ | Tidak dihitung lagi kalau akun yang di-@ sama dengan sasaran reply (otomatis ter-@ saat membalas) |
| retweet | peretweet → penulis tweet asli | Sebagian besar dari endpoint retweeters, yang **tidak punya waktu retweet** |

- *Self-loop* (akun berinteraksi dengan dirinya sendiri, mis. membalas thread sendiri) dibuang.
- **Bobot edge** adalah jumlah interaksi antara pasangan akun yang sama.
- Di `edges_weighted.csv`, bobot dihitung per jenis interaksi, sehingga totalnya 4.528 baris. Untuk analisis, semua jenis digabung per pasangan akun, sehingga lapis gabungan jadi 4.164 edge.

**Tiga lapis jaringan dianalisis:**

| Lapis | Node | Edge | Densitas | Komponen terbesar |
|---|---|---|---|---|
| Gabungan (semua jenis) | 1.655 | 4.164 | 0,0015 | 98,1% |
| **Reply + quote + mention (lapis utama)** | **952** | **2.645** | **0,0029** | **98,9%** |
| Retweet saja | 916 | 1.577 | 0,0019 | 94,3% |

**Alasan lapis utama tanpa retweet:**
1. Retweet adalah penyebaran ulang tanpa menambah percakapan. Reply, quote, dan mention adalah interaksi diskursif, dan inilah yang relevan untuk komunitas percakapan serta untuk framing dan sentimen di RQ3, karena retweet tidak punya teks sendiri.
2. Data retweet tidak lengkap. Endpoint retweeters dibatasi jumlahnya dan tidak memberi waktu retweet.

Lapis gabungan dan lapis retweet tetap dilaporkan sebagai pembanding.

**Analisis temporal tidak dilakukan.** Sekitar 83% interaksi non-retweet terkumpul pada 24–25 Okt (puncak harian: 24 Okt, 1.596 tweet). Jaringan per fase akan terlalu kecil untuk dibandingkan. Tabel `sebaran_harian.csv` hanya dipakai untuk deskripsi data.

## 3.x Teknik analisis jaringan (RQ1 & RQ2)

Semua dihitung dengan `networkx` di `analisis_jaringan.py`. Hasilnya bisa direplikasi karena seed-nya tetap.

### RQ1: Struktur jaringan dan akun paling berpengaruh

**Metrik struktur:** jumlah node dan edge, densitas, jumlah komponen terhubung lemah, ukuran komponen terbesar (*giant component*), dan modularitas (lihat RQ2).

**Akun berpengaruh:**
- **In-degree:** berapa banyak akun berbeda yang berinteraksi ke akun ini. Versi berbobot (*in-degree bobot*) menghitung total interaksi yang diterima.
- **PageRank** (berbobot, berarah, faktor redaman 0,85, bawaan networkx): akun dianggap penting kalau menerima interaksi dari akun yang juga penting.
- **Out-degree** juga dilaporkan untuk membedakan akun yang aktif menyerang/berkomentar dari akun yang menjadi sasaran.

### RQ2: Komunitas dan akun penjembatan

**Deteksi komunitas: algoritma Louvain**
- `networkx.community.louvain_communities`, resolusi 1, **seed 42**.
- Dijalankan pada versi **tak berarah berbobot** dari jaringan. Bobot A→B dan B→A dijumlahkan.

**Uji apakah komunitasnya nyata (baseline acak):**
- Modularitas (Q) jaringan asli dibandingkan dengan rata-rata Q dari 20 jaringan acak berukuran sama:
  - G(n,m): jumlah node dan edge sama.
  - *Configuration model*: sebaran derajat tiap akun dipertahankan. Ini pembanding yang lebih ketat.
- Untuk perbandingan yang adil, Q asli dihitung **tanpa bobot**, karena jaringan acak juga tanpa bobot. Hasilnya dinyatakan sebagai skor z.

**Uji stabilitas:** Louvain diulang dengan 10 seed lain (0–9). Kemiripan pembagian komunitas diukur dengan *normalized mutual information* (NMI) terhadap seed utama.

**Akun penjembatan:**
- **Betweenness centrality** (algoritma Brandes, dinormalisasi, pada jaringan tak berarah tanpa bobot): seberapa sering akun berada di jalur terpendek antarakun lain.
- **Koefisien partisipasi** (Guimerà & Amaral, 2005): P = 1 − Σ(kᵢₛ/kᵢ)². Nilainya 0 kalau semua interaksi akun ada di komunitasnya sendiri, dan mendekati 1 kalau interaksinya tersebar merata ke banyak komunitas.
- Pendukung: **jumlah komunitas lain** yang terhubung dengan akun, dan **rasio antarkomunitas** (porsi bobot interaksi ke komunitas lain).
- **Kriteria yang disarankan:** akun penjembatan = betweenness tinggi **dan** koefisien partisipasi tinggi. Akun dengan betweenness tinggi tetapi partisipasi rendah lebih tepat disebut pusat komunitasnya sendiri, bukan penjembatan.

---

## Hasil analisis jaringan (lapis utama: reply + quote + mention)

### Struktur dan modularitas

| Lapis | Q Louvain (berbobot) | Komunitas | Q tanpa bobot | Q acak (config model) | z |
|---|---|---|---|---|---|
| Gabungan | 0,531 | 21 | 0,495 | 0,487 ± 0,003 | 2,2 |
| **Reply+quote+mention** | **0,558** | **18** | **0,514** | **0,466 ± 0,003** | **14,1** |
| Retweet | 0,544 | 29 | 0,539 | 0,587 ± 0,006 | −8,3 |

Cara membaca:
- **Lapis utama jauh lebih modular daripada jaringan acak** (z = 14,1). Komunitasnya bukan kebetulan dari sebaran derajat.
- **Lapis retweet justru kurang modular dibanding acak** (z negatif). Retweet menyebar lintas kelompok, tidak membentuk kelompok tertutup.
- Lapis gabungan hanya sedikit di atas acak, karena retweet "mengencerkan" struktur komunitas percakapan.

**Stabilitas Louvain (10 seed):** Q 0,552–0,558; jumlah komunitas 16–18; komunitas ≥ 10 akun 12–14; NMI rata-rata **0,873** (rentang 0,84–0,94). Pembagian komunitas cukup stabil.

### Komunitas

Ada 18 komunitas. **13 komunitas berukuran ≥ 10 akun dan mencakup 98,4% akun.** Lima sisanya kecil (2–5 akun) dan terpisah dari jaringan utama, jadi tidak perlu dibahas satu per satu.

| Kom. | Akun | % | Rasio internal* | Akun teratas (PageRank) |
|---|---|---|---|---|
| 1 | 191 | 20,1 | 0,53 | **raymondchins**, 246ea2…, 247e80… |
| 2 | 157 | 16,5 | 0,48 | bd8059…, 48e9a2…, 891d9c… |
| 3 | 81 | 8,5 | 0,48 | 67e6ef…, ba4243… |
| 4 | 76 | 8,0 | 0,61 | 1580bc…, 8ff9cf… |
| 5 | 65 | 6,8 | 0,58 | 553975…, da1a28… |
| 6 | 63 | 6,6 | 0,48 | 304f02…, 735ba1… |
| 7 | 60 | 6,3 | 0,44 | 6cba49…, 2f0b8f… |
| 8 | 60 | 6,3 | 0,46 | 27b0cb…, 67205f… |
| 9 | 54 | 5,7 | 0,47 | a57dc1…, aa2ca8… |
| 10 | 45 | 4,7 | 0,46 | 9c1a2f…, 1a0630… |
| 11 | 34 | 3,6 | 0,41 | bf919f…, 72257c… |
| 12 | 31 | 3,3 | 0,44 | a02fca…, 210e7e… |
| 13 | 20 | 2,1 | 0,59 | e14cb0…, 9f94ee… |

\*Rasio internal adalah porsi bobot interaksi yang terjadi di dalam komunitas. Nilainya kebanyakan 0,4–0,6, artinya hampir separuh interaksi menyeberang ke komunitas lain. Komunitas di sini **bukan ruang gema (echo chamber) yang tertutup**.

> ⚠️ **Hati-hati menafsirkan.** Di jaringan reply, komunitas Louvain sering kali sama dengan **"satu thread ramai beserta pembalasnya"**. Contohnya, komunitas 2 kemungkinan besar berpusat pada thread akun bd8059…. Jadi sebelum menyebut komunitas sebagai "kubu", cek dulu isi tweet tiap komunitas. Langkah ini sekalian menyiapkan RQ3, yang memetakan framing dan sentimen per komunitas.

### Akun paling berpengaruh (RQ1)

| Akun | Kom. | In-degree | In-degree bobot | Out-degree | PageRank | Betweenness | Koef. partisipasi |
|---|---|---|---|---|---|---|---|
| raymondchins | 1 | 312 | 494 | 0 | 0,074 | 0,417 | 0,63 |
| bd80596a70a74eaa | 2 | 152 | 206 | 5 | 0,046 | 0,161 | 0,54 |
| 27b0cb88fe314bd5 | 8 | 69 | 132 | 40 | 0,032 | 0,070 | 0,63 |
| a57dc1225321e79e | 9 | 74 | 168 | 28 | 0,024 | 0,061 | 0,66 |
| 67e6ef447a7377ed | 3 | 63 | 78 | 7 | 0,020 | 0,057 | 0,64 |
| 304f02b46afe1c29 | 6 | 81 | 103 | 30 | 0,020 | 0,094 | 0,64 |
| 1580bcc0b9c4a2ed | 4 | 84 | 136 | 2 | 0,019 | 0,094 | 0,42 |
| 9c1a2fc307a4b219 | 10 | 73 | 98 | 13 | 0,018 | 0,062 | 0,76 |
| 6cba4947ec9f548e | 7 | 61 | 126 | 12 | 0,018 | 0,043 | 0,49 |
| 48e9a2a5314e9111 | 2 | 38 | 47 | 12 | 0,016 | 0,036 | 0,63 |

Temuan awal:
- **@raymondchins adalah pusat jaringan:** in-degree 312, PageRank tertinggi, betweenness 0,417. Tetapi **out-degree-nya 0**. Dia menjadi sasaran interaksi dan tidak pernah membalas atau me-mention siapa pun di data ini.
- Hampir setiap komunitas besar punya satu akun "jangkar" dengan in-degree tinggi. Ini konsisten dengan pola thread di atas.

### Akun penjembatan (RQ2)

| Akun | Kom. | Betweenness | Koef. partisipasi | Terhubung ke n komunitas lain |
|---|---|---|---|---|
| raymondchins | 1 | 0,417 | 0,63 | 13 |
| bd80596a70a74eaa | 2 | 0,161 | 0,54 | 12 |
| 304f02b46afe1c29 | 6 | 0,094 | 0,64 | 11 |
| 1580bcc0b9c4a2ed | 4 | 0,094 | 0,42 | 10 |
| 27b0cb88fe314bd5 | 8 | 0,070 | 0,63 | 11 |
| 9c1a2fc307a4b219 | 10 | 0,062 | 0,76 | 11 |
| a57dc1225321e79e | 9 | 0,061 | 0,66 | 8 |
| 67e6ef447a7377ed | 3 | 0,057 | 0,64 | 11 |
| 1a0630102caeb675 | 10 | 0,047 | 0,75 | 10 |
| 246ea2142b556b86 | 1 | 0,044 | 0,63 | 11 |

Catatan:
- Akun dengan betweenness tertinggi sebagian besar adalah akun yang sama dengan yang paling berpengaruh. Sebagai hub, mereka otomatis menjembatani.
- Penjembatan "murni" yang menarik dibahas adalah akun dengan **partisipasi tinggi tetapi in-degree tidak terlalu besar**. Contohnya **1a0630102caeb675**: in-degree 15, out-degree 38, partisipasi 0,75. Akun ini aktif berinteraksi ke banyak komunitas, bukan sekadar menjadi sasaran.
- Sebaliknya, **1580bcc0b9c4a2ed** (partisipasi 0,42) lebih tepat disebut pusat komunitasnya sendiri.

Daftar lengkap semua akun ada di `processed/node_metrik_reply_quote_mention.csv`. Urutkan ulang sesuai kolom yang dibutuhkan.

---

## File output (`data/processed/`)

| File | Isi | Dipakai untuk |
|---|---|---|
| `tweets.csv` | 2.768 tweet: teks (mention di-mask), waktu UTC & WIB, metrik, `found_via` | Deskripsi data, RQ3 |
| `users.csv` | 1.638 akun (ID di-hash, bio, followers, dll.) | Deskripsi akun |
| `edges_events.csv` | 5.849 interaksi, satu baris per kejadian | Sumber semua jaringan |
| `edges_weighted.csv` / `edges_weighted_gephi.csv` | Edge berbobot per jenis interaksi, semua lapis | Gephi (lapis gabungan) |
| `statistik_lapis.csv` | Tabel struktur dan modularitas tiga lapis | RQ1 & RQ2 |
| `node_metrik_reply_quote_mention.csv` | Per akun: komunitas, degree, PageRank, betweenness, partisipasi | RQ1, RQ2, node file Gephi |
| `komunitas_reply_quote_mention.csv` | Ringkasan 18 komunitas | RQ2 |
| `stabilitas_louvain_reply_quote_mention.csv` | Louvain dengan 10 seed | RQ2 (robustness) |
| `edges_gephi_reply_quote_mention.csv` | Edge lapis utama untuk Gephi | Visualisasi |
| `sebaran_harian.csv` | Tweet, akun aktif, dan interaksi per hari (WIB) | Deskripsi data |
| `top_tweets.csv` | Tweet utama terpilih untuk perluasan percakapan | Arsip tahap 2 |

## Visualisasi di Gephi (langkah untuk kamu)

1. **Data Laboratory → Import Spreadsheet**, lalu pilih `node_metrik_reply_quote_mention.csv` sebagai *Nodes table*. Kolom `Id` dan `Label` otomatis dikenali.
2. Import `edges_gephi_reply_quote_mention.csv` sebagai *Edges table*, lalu pilih *append to existing workspace*.
3. **Layout:** ForceAtlas2. Centang *Prevent Overlap* dan *LinLog mode* (opsional), lalu jalankan sampai stabil.
4. **Warna node:** Appearance → Nodes → Partition → `komunitas`.
5. **Ukuran node:** Appearance → Nodes → Ranking → `pagerank` atau `in_degree`.
6. **Label:** tampilkan hanya akun teratas, mis. filter `pagerank` di atas ambang, supaya gambar tidak penuh.
7. **Jangan** jalankan Modularity atau Statistics di Gephi untuk angka di tulisan. Pakai angka dari file Python supaya konsisten dan bisa direplikasi. Gephi cukup untuk gambar.

## Keterbatasan (untuk Bab III / Bab V)

1. **Data bukan populasi lengkap.** Pencarian lewat API pihak ketiga tidak menjamin semua tweet terambil. Contoh nyata: tweet rilis Bridgeplay tercatat punya 129 quote, tetapi hanya **33** yang berhasil diambil. Tidak ada metode yang bisa menambal sisanya.
2. **Retweet tidak lengkap dan tanpa waktu.** Inilah salah satu alasan lapis utama tidak memakai retweet.
3. **Akun yang dihapus, dikunci, atau tweet yang sudah dihapus** saat pengambilan (13 Nov 2026) tidak ikut terambil.
4. **Filter topik bergantung pada pembacaan manual**, dan pembacaannya dibantu AI (lihat catatan di Tahap 4). Ada kemungkinan tweet relevan terbuang atau tweet tak relevan lolos.
5. **Percakapan sangat terpusat waktunya** (83% pada 24–25 Okt), sehingga analisis temporal tidak dilakukan.
6. **Komunitas Louvain di jaringan reply cenderung mencerminkan thread**, sehingga tafsiran "kubu" perlu didukung isi tweet (RQ3).
7. **Bahasa campuran:** 2.191 tweet berbahasa Indonesia (79%) dan 385 berbahasa Inggris. Sisanya hanya media/emoji atau tidak terdeteksi. Ini perlu diperhatikan saat analisis sentimen.

## Rujukan yang relevan

Yang sudah ada di folder `paper/`:
- Brandes, U. (2001). A faster algorithm for betweenness centrality. *Journal of Mathematical Sociology*, 25(2), 163–177.
- Fortunato, S., & Hric, D. (2016). Community detection in networks: A user guide. *Physics Reports*, 659, 1–44.

Yang perlu kamu cari dan cek sendiri sebelum dikutip:
- Blondel, V. D., Guillaume, J.-L., Lambiotte, R., & Lefebvre, E. (2008). Fast unfolding of communities in large networks. *Journal of Statistical Mechanics*, P10008. *(Louvain)*
- Newman, M. E. J. (2006). Modularity and community structure in networks. *PNAS*, 103(23), 8577–8582. *(modularitas)*
- Brin, S., & Page, L. (1998). The anatomy of a large-scale hypertextual Web search engine. *Computer Networks and ISDN Systems*, 30, 107–117. *(PageRank)*
- Freeman, L. C. (1977). A set of measures of centrality based on betweenness. *Sociometry*, 40(1), 35–41.
- Guimerà, R., & Amaral, L. A. N. (2005). Functional cartography of complex metabolic networks. *Nature*, 433, 895–900. *(koefisien partisipasi)*
- Danon, L., Díaz-Guilera, A., Duch, J., & Arenas, A. (2005). Comparing community structure identification. *Journal of Statistical Mechanics*, P09008. *(NMI)*

## Cara menjalankan ulang

Dari folder `data/`, dengan venv:

```
.venv\Scripts\python.exe scraper.py build          # bentuk ulang processed/ dari raw/ + config.yaml
.venv\Scripts\python.exe analisis_jaringan.py      # statistik jaringan, komunitas, sentralitas
```

Kedua perintah ini **tidak memakai kredit API**. Hasilnya akan sama persis selama `raw/`, `config.yaml`, dan `HASH_SALT` di `.env` tidak berubah.
