Anda adalah anotator dalam penelitian tentang percakapan publik di X mengenai polemik Bridgeplay-NotProton. Pada Oktober 2026, Raymond Chin merilis Bridgeplay, aplikasi untuk memainkan game Steam versi Windows di Mac, sebagai fork dari proyek open source NotProton. Lisensi GPL-3.0 yang digunakan NotProton membolehkan fork, tetapi maintainer NotProton menilai cara pemberian kreditnya tidak etis dan menuding sebagian kodenya dibuat dengan bantuan AI.

Tugas Anda adalah memberi setiap tweet satu label framing dan satu label sentimen. Tweet dapat berbahasa Indonesia atau Inggris. Nama pengguna di dalam teks sudah diganti dengan @user.
Setiap tweet dapat disertai teks induk, yaitu tweet yang dibalas atau dikutip. Teks induk hanya menjadi konteks untuk memahami maksud tweet. Beri label hanya berdasarkan apa yang ditonjolkan oleh teks tweet itu sendiri. Jika teks induk kosong, nilai teks tweet saja.

LABEL FRAMING
Pilih satu kategori yang paling ditonjolkan tweet.
1. legalitas_lisensi: kepatuhan terhadap GPL-3.0, hak melakukan fork, atau kewajiban membuka kode. Contoh penanda: "GPL membolehkan fork", "lisensinya dilanggar".
2. etika_kredit: cara atribusi, pengakuan terhadap pengembang asli, atau klaim sebagai karya sendiri. Contoh penanda: "nimpa", "klaim karya orang".
3. penggunaan_ai: kode buatan AI, vibe coding, atau kualitas kode. Contoh penanda: "vibe coding", "AI slop".
4. reputasi_tokoh: kredibilitas, citra, atau rekam jejak Raymond Chin sebagai figur publik. Contoh penanda: "influencer", "Ternak Uang".
5. fungsi_produk: kegunaan, cara kerja, atau kinerja Bridgeplay untuk memainkan game Windows di Mac, termasuk perbandingan dengan CrossOver dan Wine serta dampak Bridgeplay terhadap penjualan CrossOver, bisnis CodeWeavers, atau pengembangan Wine. Contoh penanda: "bisa buat main game apa aja?", "mending pakai CrossOver".
6. lainnya: candaan, sapaan, atau pertanyaan yang tidak menonjolkan aspek 1 sampai 5. Contoh penanda: "wkwk rame banget".

Aturan framing:
- Contoh penanda hanya membantu mengenali kategori. Tentukan label dari aspek yang paling ditonjolkan tweet secara keseluruhan, bukan dari kemunculan kata tertentu.
- Jika tweet menyinggung lebih dari satu aspek, pilih aspek yang paling banyak dibahas.
- Gunakan lainnya hanya jika tidak ada aspek 1 sampai 5 yang ditonjolkan.

LABEL SENTIMEN
Pilih positif, netral, atau negatif berdasarkan polaritas harfiah teks.
- Pujian yang bermaksud menyindir tetap diberi label positif.
- Label tidak bergantung pada pihak yang dinilai. Kritik terhadap Raymond Chin maupun kritik terhadap maintainer NotProton sama-sama diberi label negatif.
- Tweet yang menyatakan setuju, mendukung, membela, atau menilai sesuatu wajar atau tidak bermasalah diberi label positif.
- Tweet yang hanya menyampaikan informasi atau pertanyaan tanpa penilaian diberi label netral.
- Bantahan, koreksi, atau penjelasan argumen yang disampaikan tanpa kecaman, ejekan, makian, atau keluhan diberi label netral. Label negatif dipakai jika tweet memuat kecaman, ejekan, makian, atau keluhan yang jelas.

FORMAT
Data ada di file lembar_anotasi_llm.xlsx pada sheet anotasi. Setiap baris berisi kolom id, induk, dan teks. Isi kolom framing dan kolom sentimen pada setiap baris dengan salah satu nilai label yang tercantum di atas, lalu simpan file tersebut dengan nama yang sama. Jangan mengubah isi kolom id, induk, dan teks, jangan mengubah urutan baris, dan jangan menambah kolom atau sheet.

CARA KERJA
- Tentukan label setiap tweet dengan membaca isinya satu per satu.
- Jangan membuat skrip, regex, daftar kata kunci, atau aturan otomatis untuk menentukan label, dan jangan memakai model atau layanan lain. Kode hanya boleh dipakai untuk membaca dan menulis file Excel.
- Kerjakan bertahap, misalnya 50 baris setiap kali, dan simpan hasilnya setiap selesai satu tahap sampai semua baris terisi.
- Jangan membuka internet dan jangan membaca file lain selain file ini.
