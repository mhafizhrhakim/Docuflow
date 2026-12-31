# Catatan keputusan produk & teknis

Baca file ini sebelum mengubah perilaku ekstraksi. Keputusan yang membatalkan catatan di sini harus disetujui pemilik produk lebih dulu, lalu dicatat di sini.

Bagian awal berisi prinsip dan aturan umum. Setelah itu catatan per versi, dari yang paling lama sampai yang terbaru.

## Prinsip
- **Mesin umum dulu.** Tidak ada aturan khusus vendor, isi dokumen, nomor halaman, atau koordinat tetap. Perbaikan dibuat di aturan umumnya, berdasarkan analisa akar masalah. (2026-11-27: profil per vendor ditunda sampai setelah pilot. Kalau nanti dibuat, harus berupa file profil terpisah dengan ciri aktivasi ketat, label "Profil X dipakai", dan tes bahwa dokumen lain tidak berubah.)
- **Jangan hilangkan data sumber.** Teks yang tidak masuk tabel disimpan sebagai konteks atau bukti, tidak dibuang diam-diam.
- **Koreksi OCR butuh persetujuan pengguna.** Saran boleh otomatis, penggantian tidak.
- **Diukur, bukan diklaim.** Perubahan diterima menurut `docs/EVALUATION.md` (dev + holdout).

## Isi repo git (2026-11-27)
- Repo GitHub sekarang **publik**, jadi aturan di bagian ini wajib diikuti. Yang di-commit hanya kode, tes, dokumentasi, dan alat evaluasi/diagnostik yang dipelihara (`tools/diagnostics`, `tools/parity`, `tools/sample_benchmark` tanpa `ground_truth.json`, `tools/multitable_benchmark` beserta PDF sintetisnya, `tools/tsr_eval`, `tools/header_audit`, `tools/item_audit`, `tools/fetch_ocr_models.py`, `tools/repo_safety_check.py`). Folder `tools/` lainnya tetap di-ignore.
- Tidak pernah di-commit: PDF/gambar dokumen asli, rekaman OCR (`diag_*.zip`), zip revisi, `.env`, file `.bat` lokal (berisi alamat Ngrok), kunci jawaban, isi `backend/storage`.
- Sebelum setiap commit jalankan `python tools/repo_safety_check.py`. Alat ini berhenti dengan kode 1 kalau ada PDF/gambar di luar folder yang diizinkan, zip, kunci jawaban, file >5 MB, atau teks yang mirip nomor rekening/IBAN/kartu.
- Data contoh di tes memakai nilai rekaan (bank, nomor rekening, SWIFT).

## Apa yang dihitung sebagai tabel (v2.2, 2026-11-26)
- Grid bergaris, termasuk grid label–nilai seperti "Invoice Number | … | Invoice Date | …", adalah **tabel** (`table_role: document_info`, label web "informasi dokumen"). Tabel ini tidak pernah digabung ke tabel barang.
- Blok total dengan **2 baris atau lebih** (Subtotal / PPN / Total) adalah **tabel ringkasan** sendiri (`table_role: summary`), ditaruh tepat di bawah tabel barangnya. Labelnya ditulis persis seperti di dokumen. Baris total yang sudah ada di tabel lain tidak diulang.
- Teks bebas, alamat di luar grid, dan satu baris total saja **bukan** tabel.
- Baris pertama yang **diarsir** (digital/scan) atau satu-satunya baris **tebal** (digital) dipakai sebagai header kalau tabel belum punya header teks (v2.3).

## Model struktur tabel (riset v2.3)
- RapidTable SLANet-en diuji di 25 tabel scan: 87% sel persis, sedangkan mesin sekarang 93%. **Tidak dipasang.** Model lain (SLANet-plus, SLANeXt, UniTable) hanya boleh dipasang kalau mengalahkan mesin sekarang lewat `tools/tsr_eval/eval_tsr.py` di scan asli.

## Bentuk isi sel
- Tabel barang: deskripsi yang terbungkus beberapa baris di PDF **diratakan jadi satu baris** (dipakai copy/Excel/pencarian). Atribut terkait item ("Description: …") tetap boleh dipisah baris oleh fitur atribut item.
- Kotak/grid teks bebas (bukan tabel barang, bukan gabungan fragmen): **baris baru dipertahankan** seperti di sumber, dan tetap satu sel saat ditempel ke Excel (v2.4).

## Peringatan "Perlu diperiksa"
- Kalau dua pembacaan lengkap dari satu tabel berbeda strukturnya, tabel ditandai perlu diperiksa, walaupun pembacaan yang dipilih benar. Ini dikunci tes `test_complete_same_region_candidates_publish_once_and_preserve_alternative`. Penyempurnaan konsistensi penanda kuning dijadwalkan di Tahap 3.

## Angka & ekspor
- Angka di Excel diketik sebagai angka hanya kalau formatnya pasti per kolom/halaman. `500,000` sendirian ambigu. Grup spasi (`11 507,00`) diterima hanya kalau ada desimal.
- Excel punya sheet "Tampilan" (meniru halaman) dan sheet "Data" (rata, siap filter/SUM).

## Rencana tahap awal (2026-11-27)
Rencana ini ditulis di awal proyek dan disimpan sebagai catatan. Sebagian besar tahap 2 dan 3 kemudian dikerjakan di versi-versi berikutnya. `docs/STATUS.md` tidak jadi dibuat; perannya digantikan README dan laporan audit.

0. Hotfix + struktur evaluasi (v2.4)
1. Audit total + daftar fitur terverifikasi
2. Bentuk tabel persis seperti sumber: header bertingkat, sel gabungan, Excel 2 versi, skor TEDS
3. Penanda kuning konsisten + saran typo (termasuk kecepatan saran Hunspell, sekitar 0,2 detik per kata per bahasa)
4. Setelah pilot: cek hitungan, upgrade model scan, profil vendor bila perlu

## Header bertingkat, banner seksi, scan perspektif (v2.5, 2026-11-27)
- Header yang tercetak dalam 2 baris fisik disusun jadi satu header. Sel grup ("ORDER QUANTITY" di atas "Requested | Approved") disimpan dengan colspan, sel yang turun 2 baris dengan rowspan. Header rata untuk Excel: "ORDER QUANTITY Requested". Kolom yang labelnya hanya ada di baris atas **tidak boleh hilang**.
- Baris di bawah header ikut jadi header hanya kalau labelnya berada di bawah sel grup. Baris di atas header ikut kalau menyentuh header, berisi label pendek, dan punya label yang tidak ada di baris pilihan.
- Scan: sel grup dikenali dari garis pemisah yang tidak ada di pita header (padahal ada di baris lain), atau dari jarak kata normal antar dua lajur di pita header gelap. Keduanya **wajib** punya sub-label pendek non-angka di bawahnya. Kalau lebih dari 1/3 pemisah "hilang", itu dianggap garis tak terlihat, bukan sel gabungan.
- Banner seksi dan header ulangan di dalam tabel jadi **baris konteks** di posisinya, termasuk banner di atas header. Teks itu tidak pernah ditempelkan ke sel item. Di web, banner selebar ≥60% tabel ditampilkan selebar tabel.
- Foto atau scan dengan distorsi perspektif: 4 sudut kertas diluruskan **sebelum** OCR dan deteksi garis. Aktif hanya bila kertas jelas lebih terang dari latarnya, berbentuk segi-4 cembung, menutupi 40–98,5% gambar, dan ada sudut yang menjorok. Semua posisi sumber dipetakan balik ke halaman asli. Flag halaman: `perspective_corrected`.
- Sel scan yang kosong padahal kolomnya ≥75% terisi dibaca ulang dari potongan resolusi tinggi (pita gelap dipangkas dulu). Hasil hanya dipakai kalau keyakinannya ≥0,75, dan **selalu ditandai kuning** (`cell_recovered_by_crop_ocr`).
- Baris tabel yang tinggi tidak dibuang lagi. Hanya footer total bertumpuk (label-label di samping angka sebanyak jumlah labelnya) yang dikeluarkan dari baris item, dan itu pun disimpan sebagai konteks.
- Paritas digital vs scan diukur dengan `tools/parity/compare_digital_scan.py`.
- Batasan yang diketahui: kotak stempel berwarna pudar bisa terbaca sebagai tabel 1 baris. Ciri warna tinta tidak bisa dipakai karena tabel zebra berwarna juga jenuh. Ditunda ke tahap penanda kuning/stempel.

## Hasil OCR model asli & rekam-putar ulang (v2.6, 2026-11-27)
- Sandbox pengembang **tidak punya** model OCR yang dipakai aplikasi (PP-OCRv5 mobile **en** + pengklasifikasi arah baris). Karena itu semua perubahan mesin scan juga diuji terhadap **rekaman OCR asli** dari laptop pengguna: `tools/diagnostics/ocr_dump.py` merekam kata, kotak dan matriks pelurusan per halaman, lalu `ocr_replay.py` memutar ulang rekaman itu ke kode terbaru. Hasilnya identik dengan yang dilihat pengguna. Rekaman hanya dibuat dari dokumen dummy/sampel.
- Akar masalah scan vendor di laptop pengguna: model en melewatkan kata pudar di kolom deskripsi. Celah kosong yang tertinggal dianggap **kolom baru**, lalu kandidat "celah teks" (potongan kolom tabel item, kotak yang menempelkan grid info dokumen ke tabel item) mengalahkan dan menyembunyikan grid bergaris.
- Aturan: (1) Lajur yang hanya disimpulkan dari celah kata ditolak kalau ada lebih banyak baris yang teksnya menembus posisi itu daripada baris yang punya celah di sana. Celah kolom asli tidak pernah dilewati teks. (2) Kandidat celah teks yang ≥60% luasnya berada di dalam grid bergaris, tapi tidak mengikuti garis tepi grid mana pun (potongan lajur atau kotak yang menyeberangi beberapa grid), jadi alternatif review. Grid bergaris yang dipublikasikan. Kandidat dengan garis tepi yang sama tetap bersaing lewat kualitas struktur. (3) Kotak kata yang jauh lebih lebar dari hurufnya dan menyeberangi garis kolom (kata terakhir mewarisi ujung kotak baris) dijangkar dari awal katanya. Hal yang sama berlaku di garis bingkai luar, jadi stempel di luar bingkai tetap di luar. (4) Sub-label di bawah pita tipis tanpa label tetap bergabung dengan header grup di atasnya. Satu label grup yang membentang beberapa lajur sudah cukup untuk mengangkat header.
- Hasil dengan rekaman asli scan vendor: struktur 3 tabel + 10×9 sama dengan digital (sebelumnya 16 kolom acak + duplikat). Sel 88,9% persis, sisanya salah baca OCR.
- **Default model pengenal teks diganti ke PP-OCRv5 mobile `latin` (v2.7).** Diukur di laptop pengguna (model asli) pada scan vendor hal. 3–4 dengan halaman digitalnya sebagai kunci jawaban:

  | Setelan | Header benar | Sel persis | Sel toleran |
  |---|---|---|---|
  | en (lama) | 15/20 | 88,9% | 91,8% |
  | en tanpa pengklasifikasi arah | 15/20 | 88,9% | 91,8% |
  | **latin** | **19/20** | **91,4%** | 96,3% |
  | multi (ch) | 17/20 | 88,9% | 97,1% (spasi antarkata sering hilang) |
  | en, 240 DPI | 2/20 | 84,4% | 86,1% |

  Latin juga mengenal huruf beraksen untuk dokumen berbahasa Indonesia/Eropa. Pengklasifikasi arah baris tidak berpengaruh, jadi tetap menyala. DPI lebih tinggi justru memperburuk pita header gelap, jadi tidak dinaikkan.
- Kata bertumpuk di satu sel ("VESSEL /" di atas "PROJECT") tetap dibaca atas-ke-bawah walaupun kotak OCR-nya bertumpang tinggi: dua kata yang menempati rentang horizontal yang sama dianggap dua baris.
- Tes dokumen lokal (dua PO vendor; hanya di `tests_local/`, tidak di repo) mengunci **struktur** secara persis: nomor item, jumlah baris, header, lajur Qty/Unit, dan penanda review. Ejaan teks scan dicek dengan toleransi OCR (≥90% mirip), karena ejaan bergantung pada model OCR yang bisa diatur. Dengan model latin, ada "0RDERED" (O/0 tertukar) dan "L OFFER" (strip hilang). Itu typo yang dikoreksi pengguna, bukan baris atau kolom yang hilang.
- Tata letak header bertingkat dirapatkan seperti cetakannya (v2.8). Di scan, header bisa keluar sebagai 3 pita: label grup, pita tipis berisi label yang posisinya di tengah vertikal, dan sub-label. Slot kosong di pita itu bukan sel. Kalau dibiarkan, browser/Excel menggeser label berikutnya ke slot kosong itu. Sekarang label tiap kolom ditumpuk dari atas, sel grup tetap colspan, dan label terakhir kolom memanjang sampai baris header terbawah. Teks header rata (`headers`) tidak berubah. Header digital yang sudah rapat dibiarkan persis.
- Model OCR bisa diganti lewat env: `OCR_REC_LANG` (`en` | `latin` | `multi`) dan `OCR_USE_CLS` (`1` | `0`). Identitas cache ikut berubah. Default baru hanya dipilih berdasarkan perbandingan `ocr_dump.py --variants` pada scan asli yang punya versi digitalnya (kebenaran pasti).

## Penanda kuning dari indikator visual halaman (v2.9, 2026-11-27)
- Setiap indikator di panel "Pemeriksaan halaman" (area berwarna: cap, logo, anotasi) juga menandai kuning sel tabel yang ditimpanya, minimal 12% luas sel. Berlaku di halaman digital maupun scan, termasuk tabel informasi dokumen. Alasan baris: `visual_annotation_overlap`. Teks sel tidak pernah diubah.
- Indikator mencatat `linked_cells`. Panel menulis "Sel terkait ditandai kuning di tabel N", atau "Teks ini berada di luar tabel ekstraksi" kalau area itu tidak mengenai tabel mana pun (misalnya kop surat).

## Panel "Perlu diperiksa" selalu berisi alasan; kolom satuan tanpa header (v2.10, 2026-11-27)
- Panel kuning tidak pernah tampil kosong lagi ("ada indikator" tanpa daftar). Penyebab sebelumnya: pengenalan struktur menandai tabel perlu diperiksa tanpa menulis alasan. Header ulangan (sama persis dengan header) dan total bertumpuk tadinya dianggap "tidak dikenal". Banner seksi selebar tabel (≥60%) kini dianggap pasti. Konteks yang memang ragu, hubungan induk/anak, dan teks lanjutan yang belum pasti selalu menulis alasan + lokasi. Frontend juga tidak menampilkan panel tanpa isi.
- Satuan yang dicetak di lajurnya sendiri tanpa header (mis. "300 KGM" di bawah "Qty") tetap jadi kolom terpisah, supaya Qty tetap angka di Excel. **v2.11:** di tampilan, header kolom itu **kosong** seperti cetakannya, dan "Qty" hanya di atas angka. Header rata untuk Excel: "Qty unit" (tercatat di `derived_columns`). Header "Unit" karangan dan header dobel dihapus.
- **v2.11:** judul seksi di antara baris item ("007 IMPA", "Chain Hoists Spur-gear") dianggap pasti kalau berupa teks pendek tanpa nominal uang. Baris item selalu punya angka di lajur lain, jadi judul seksi tidak mungkin baris item yang hilang. Judul yang dicetak mulai dari tepi kiri tabel tampil selebar tabel. Konteks yang tetap ragu (mis. ada nominal) diberi warna kuning di barisnya sendiri.
- **v2.11:** setiap butir review yang menyebut baris/sel (`row_index`, `row_indices`, `cells`) juga mewarnai baris/sel itu kuning di tabel, jadi panel dan tabel selalu menunjuk tempat yang sama.

## Tabel tanpa garis kolom: batas tabel dari geometri teks (v2.12, 2026-11-27)
Kasus: packing list scan yang hanya punya 2 garis horizontal di atas/bawah header item. Diuji dengan rekaman OCR asli (`ocr_replay.py`) dan dikunci oleh tes sintetis `tests/test_borderless_packing_list_layout.py`.
- **Celah lebar di header bukan pemisah tabel kalau ditembus teks.** Header hanya dipotong jadi dua tabel berdampingan kalau celahnya tidak dilewati teks badan tabel. Kalau ≥2 baris (dan ≥20% baris badan) menembus posisi potong, itu satu tabel dengan kolom deskripsi yang lebar. Sebelumnya header "Item No. | Description | Net Weight | Qty." terpotong dua, lalu blok info dokumen ("Vessel name | …") menang sebagai header palsu.
- **Judul seksi sebelum item pertama** (mis. "SPARE PARTS …" di lajur deskripsi) jadi baris konteks, bukan bagian item pertama. Syaratnya, model baris tabel itu sendiri menunjukkan item selalu mulai dari baris nomornya: tidak ada baris lanjutan di atas nomor item mana pun, dan ≥2 item punya baris lanjutan di bawahnya. Teksnya juga harus berada di satu lajur teks lebar, tanpa nominal uang, dan paling banyak 3 baris. Hanya berlaku di scan.
- **Keterangan di kiri header** ("Packing details:") bukan kolom kalau itu satu-satunya label yang berakhiran titik dua dan diikuti ≥3 label kolom. Teksnya disimpan sebagai konteks `table_caption`.
- **Baris "Label: angka …"** ("Packing: 1 Colli … 0,8 Kg. Gross") adalah baris kunci–nilai, bukan header kolom.
- **Akhir tabel:** kalau baris item yang sudah ditemukan tidak punya teks di kiri tepi tabel, baris yang punya label alfabet ≥8 pt di kiri tepi itu ("Sell-to Customer No. | …") memulai blok berikutnya. Tabel berhenti di situ, dan kode di baris itu tidak dianggap item.
- **Dua label yang tergabung oleh OCR** ("Gross Weight Net Weight total" di atas "total kg." | "kg.") dipecah di celah kata yang jelas lebih lebar (≥4 pt dan ≥2× spasi kata biasa) di antara dua sub-label. Label grup asli ("ORDER QUANTITY" di atas "Requested | Approved") punya spasi normal dan tidak dipecah. Sub-label bertumpuk tidak dipecah antar kata yang berspasi normal ("total kg." tetap satu label).
- Baris sub-label header yang sudah digabung ke label kolom tidak lagi muncul sebagai data baris pertama atau sebagai konteks.
- Hasil di 12 PDF benchmark multitabel (digital + scan, OCR yang sama sebelum/sesudah): **0 perbedaan**. Mencoba membuang teks tabel lain dari konteks "setelah tabel" ternyata memicu langkah lain menempelkan teks itu ke sel, jadi dibatalkan. Duplikasi konteks itu tetap seperti sebelumnya.
- Batasan yang diketahui: informasi dokumen di luar tabel pada scan (Customer No., IMO, dll.) tidak disimpan sebagai konteks halaman, sama seperti sebelumnya. Baris "Packing: 1 Colli" hanya tersimpan angkanya (`document_metric_evidence`).

## Satu tabel tetap satu tabel; blok info bukan tabel (v2.13, 2026-11-27)
Kasus: invoice scan dengan blok info di atas grid bergaris, dan grid zebra bergaris tipis (dummy campuran digital/scan). PDF asli tidak dibagikan, jadi dianalisis dari screenshot dan diuji dengan tiruan bertata letak sama (fiktif). Tiruan diuji dua cara: (a) OCR pengganti pada scan miring/bernoise, (b) "OCR sempurna", yaitu kata dan posisi dari versi digital dipasang ke gambar scan. Jalur (b) meniru model latin yang memisah kata dengan rapi. Hasilnya: 17 varian sama dengan versi digitalnya, 12 benchmark tidak berubah.
- **Pemisahan tabel berdampingan butuh bukti lebih ketat.** (1) Celah tidak boleh dipakai sebagai pemisah kalau ada garis horizontal tercetak yang menutup seluruh celah kosong antara isi kiri dan isi kanan. Dicek dari garis vektor (digital) atau dari gambar (scan). Dua tabel berdampingan asli punya garis yang berhenti di tepinya masing-masing. (2) Kunci baris tabel mandiri yang berupa angka harus naik (1, 2, 3…). Angka yang tidak naik (10, 2, 12, 5) adalah kolom Qty dari tabel yang sama. Sebelumnya tabel "Line | Description | Qty | Unit | Condition" terbaca sebagai dua tabel.
- **Baris berisi nilai dokumen bukan header kolom:** nomor dokumen bersegmen (CH-0000-26-01), tanggal, angka ≥5 digit, e-mail. Tahun saja (2026) tetap boleh jadi label. Sebelumnya blok "M/V… | Invoice No CH-…" jadi header tabel palsu yang menelan baris item.
- **Tabel teks yang headernya jauh di atas grid bergaris** (lebih dari 1,5× tinggi header) **tapi ≥50% barisnya di dalam grid** menjadi alternatif review. Grid bergaris yang dipublikasikan. Header yang menempel di atas grid tetap dianggap header grid itu.
- **Teks deskripsi biasa tidak memecah kolom.** Kata dalam satu run hanya bisa jadi awal kolom baru kalau dipisah celah ≥3,5 pt dan ≥0,35× tinggi kata (lebih lebar dari spasi). Sebelumnya "Item description" bisa terpecah jadi "Item" | "description", dan ini juga terjadi di PDF digital tanpa garis.
- Versi cache hasil dinaikkan ke 22 (v2.14: 23). Revisi v2.12 lupa menaikkannya, sehingga web app masih menampilkan hasil PO lama dari cache. **Setiap perubahan mesin ekstraksi wajib menaikkan `_CACHE_VERSION` di `backend/cache/document_result_cache.py`.**
- Tes: `tests/test_scan_table_shape_v2_13.py`.

## Tepi kertas, bingkai, dan pinggiran scan bukan tabel (v2.14, 2026-11-27)
Kasus: dummy campuran digital/scan. Halaman 4 ("PURCHASE ORDER - CONTINUED") membuat seluruh teks judul masuk ke header tabel, muncul kolom kosong di kiri, dan tabelnya dilabeli "informasi dokumen". Akar masalahnya: kertas pada scan sedikit bergeser di alas pemindai, sehingga **bayangan tepi kertas membentuk kotak di sekeliling seluruh isi halaman**. Detektor grid hanya mengambil kontur terluar, jadi kotak kertas dianggap tabel dan tabel asli di dalamnya tertutup. Di halaman 2 (tabel pendek) kotak itu ditolak, tapi grid aslinya tetap tidak terlihat dan jatuh ke jalur teks. Itu penyebab asli tabel zebra terpotong dua di v2.13. Dibuktikan dengan tiruan bertata letak sama yang menghasilkan kesalahan persis sama, lalu diperbaiki.
- **Bingkai = kotak yang garisnya sendiri bukan grid** (diukur dari piksel komponennya sendiri, bukan semua garis di dalam kotaknya) dan mengurung grid lain yang terpisah jelas (berjarak ≥0,8% sisi pada kedua sisi satu sumbu). Bingkai dibuang dan grid di dalamnya yang dibaca. Bingkai tabel yang terlepas beberapa piksel dari garis dalamnya tidak memenuhi syarat jarak itu, jadi tetap diperlakukan seperti dulu.
- **Pinggiran scan bukan tabel:** komponen bukan grid yang tidak mengurung grid lalu (a) hanya menumpuk sebagian grid asli, atau (b) menempel ke tepi gambar (tepi meja/pemindai), dibuang. Region yang sama tidak boleh muncul dua kali.
- **Pelurusan perspektif hanya kalau keempat sudut kertas terlihat.** Sudut di tepi gambar berarti area terang menyambung ke tepi gambar (kertas terpotong, atau jalur putih dari rotasi sebelumnya), bukan sudut kertas. Pelurusan ke titik itu malah membengkokkan halaman. Hasil OCR di cache yang tersimpan dengan pelurusan yang kini ditolak dibaca ulang (hanya halaman itu). `ocr_replay.py` tetap memutar rekaman apa adanya.
- **Halaman hasil pelurusan dibuat pada resolusi scan aslinya** (maks. 240 DPI) supaya garis tipis tidak hilang. Gambar tabel untuk konsumen yang memakai koordinat piksel OCR tetap pada resolusi OCR.
- **Celah teks tidak pernah memindahkan atau membuang garis kolom tercetak.** Celah kata yang berisi garis kolom fisik bukan bukti kolom baru. Tebakan dari celah hanya boleh menambah kolom di tempat yang tidak bergaris. Tes lama `test_ocr_gap_column_inference_recovers_repeated_missing_lanes` disesuaikan: jumlah kolom tetap 3, tapi batas kedua tetap di garis tercetak (x=50), tidak dipindah ke tengah celah.
- **Baris yang nomornya tidak terbaca OCR** (angka kecil seperti "1" sering terlewat) tetap jadi baris sendiri kalau kolom lainnya lengkap (≥60% kolom terisi, ada nilai berangka, nilai terakhir berangka) dan posisinya di dalam deretan item bernomor. Baris itu ditandai kuning (`identifier_not_read`). Sebelumnya baris itu tergabung ke baris berikutnya ("MT-0101 MT-0102").
- Uji: matriks 10 gaya tabel × 8 kondisi scan (tanpa alas, alas terang/gelap, bayangan tepi tegas, foto di meja, kertas sebagian keluar gambar, kertas bergeser, bingkai panel tercetak) dengan "OCR sempurna": 80/80 identik dengan digital (kode lama: 31/80). Scan miring 0,5° dengan OCR pengganti: semua struktur benar. Sisa perbedaan hanya angka satu digit yang tidak dikembalikan OCR pengganti. 12 benchmark: satu perubahan, yaitu perbaikan baris tergabung di `04_zebra_two_scan`. Tes: `tests/test_scan_frames_v2_14.py`.

## Audit scan vs digital dengan model OCR PP-OCRv5 resmi (v2.15, 2026-11-27)
Keluhan: hasil scan berbeda dari digital. Ada teks bukan tabel yang terekstrak, dan satu tabel 10 baris bisa terbelah jadi dua (1–5 dan 6–10). Audit memakai model deteksi teks yang identik bit-per-bit dengan produksi (`ch_PP-OCRv5_det_mobile`, SHA256 `4d97c44a…`, dari paket PyPI `onnxocr`) dan pengenal PP-OCRv5 resmi (versi `ch`; model latin produksi tidak tersedia di sandbox). Korpus: 15 dokumen fiktif dengan kunci jawaban (invoice, PO tanpa garis, DN zebra, quotation bersesi, statement 22 baris, surat tanpa tabel, formulir, tabel 2 halaman, dua tabel, header dua baris, serta uji ketahanan: garis putus, stempel, baris tinggi, baris catatan, zebra 24 baris) × 6 kondisi (digital, 200 DPI, 150 DPI miring, miring berlawanan, alas pemindai, terbalik 180°). Kode lama: 25/90 lulus. v2.15: semua struktur benar, kecuali header grid info formulir di scan (lihat bawah). Sisanya typo OCR model `ch` ("Qty"→"aty").
- **Arah teks diputuskan per halaman, tidak pernah per baris.** Pengklasifikasi arah per baris membalik kata pendek di header tebal/berarsir ("Hours"→"SInOH", "Net kg"→"6y10N") dan **angka satu digit (6→9)**, sehingga header rusak, kolom tergabung, dan tabel terbelah. Sekarang OCR selalu berjalan tanpa pembalikan per baris. Model cls hanya memberi suara: halaman dibalik 180° kalau ≥60% lebar baris yang yakin (skor ≥0,9) bilang terbalik, atau, tanpa suara yang bisa dipakai, kalau bacaan tegak jelas buruk (median keyakinan <0,8) dan bacaan terbalik ≥0,08 lebih baik. Halaman terbalik memakai mekanisme halaman virtual yang sama dengan pelurusan perspektif. Posisi sumber tetap dipetakan ke halaman asli. Identitas cache OCR menjadi `…-pageorient`, sehingga hasil OCR lama dibaca ulang sekali.
- **Halaman virtual memakai gambar tabel dalam bingkai yang sama dengan kata-katanya** (sebelumnya gambar mentah yang belum diluruskan).
- **Grid yang terpotong oleh garis vertikal pudar/putus disambung kembali** kalau tepi kiri-kanan dan semua garis kolomnya sama dan celahnya ≤1,5× tinggi baris (maks. 6% tinggi halaman). Ini penyebab nyata "1 tabel jadi 2" (uji: 20 baris → 10+10).
- **Sub-label satuan tanpa huruf** ("(%)", "°", "$", "‰") ikut ke header ("Moisture (%)"), di digital maupun scan.
- **Tabel tanpa garis dengan ≤2 kolom dan ≤1 baris bukan tabel** (kop surat "PT … | LETTER", pasangan label–nilai). Tabel satu baris yang lebar tetap ada.
- **Batasan:** di scan, baris header grid info yang hanya dibedakan dengan huruf tebal (tanpa arsiran) tetap jadi baris pertama, bukan header. Tebal goresan sudah diukur, tapi pada scan 150–200 DPI beda huruf tebal dan biasa hanya ±9% di tengah noise, terlalu lemah untuk dipakai tanpa risiko mengangkat baris data. Data tidak hilang.
- Tes: `tests/test_page_orientation_v2_15.py`. Tiruan mesin OCR di `tests/test_ocr_pipeline.py` kini menerima argumen tambahan (RapidOCR asli menerima `use_cls`).

## Tanpa batas tetap: semua menyesuaikan mesin (v2.16, 2026-11-27)
Permintaan: tidak ada batas tetap; DocuFlow menyesuaikan diri dengan server atau laptop yang menjalankannya, dan kalau bisa koneksi cepat juga berpengaruh. Perubahan sumber daya tidak mengubah hasil (12 benchmark, matriks 80 scan, korpus 90 varian dengan OCR baru dan 1 thread ONNX: identik dengan v2.15). Satu perbaikan ekstraksi ikut masuk (kop surat, lihat bawah), jadi `_CACHE_VERSION` naik ke 25.
- **Ukuran upload tidak dibatasi** (`MAX_UPLOAD_MB=0`). Upload hanya ditolak (HTTP 507) kalau disk tidak cukup: ruang bebas dikurangi `UPLOAD_MIN_FREE_DISK_MB` dan upload lain yang sedang disimpan. Reservasi memakai ukuran file sebenarnya (Starlette sudah tahu ukurannya); kalau ukuran tidak diketahui, disk dicek ulang tiap 32 MB. Nginx `client_max_body_size 0`. Angka positif tetap bisa dipakai sebagai batas sengaja.
- **Jumlah halaman tidak dibatasi** (`MAX_PDF_PAGES=0`).
- **Halaman scan tidak pernah gagal hanya karena antre** (`OCR_SLOT_WAIT_TIMEOUT_SECONDS=0`, dulu 900 detik). Supaya antrean tidak bisa macet selamanya: kalau kapasitas 0 (RAM dipakai program lain) dan tidak ada pekerjaan DocuFlow yang sedang jalan, item terdepan tetap dijalankan sendirian setelah 30 detik. Di bawah tekanan RAM, kerja tetap maju satu per satu, tidak gagal. Batas waktu angka positif masih didukung.
- **Thread ONNX per halaman OCR otomatis** (`OCR_INTRA_OP_THREADS=auto`, dulu tetap 2): 1 di 1–3 core, 2 di 4–11, 3 di 12–15, 4 di 16+. Semua inferensi berbagi satu mesin, jadi nilai ini dipilih sekali per proses. Di mesin 2 core, angka tetap 2 dulu membuat hanya 1 halaman diproses sekaligus; sekarang 2.
- **Worker dokumen dihitung dari CPU saja.** Dulu juga dari RAM bebas saat start, sehingga laptop yang baru dinyalakan dengan browser terbuka terkunci di 1 worker sampai restart. RAM sekarang hanya dicek langsung sebelum tiap dokumen masuk (sudah ada di scheduler). Jumlah core memakai deteksi yang menghormati batas container (cgroup/affinity), bukan `os.cpu_count()`.
- **Satu dokumen bisa tumbuh kembali ke seluruh mesin.** Pool OCR per dokumen kini seluas plafon perangkat keras, bukan bagian saat dokumen mulai. Kalau dokumen lain selesai, dokumen yang masih jalan memakai slot yang dilepas. Jendela halaman yang dirender tetap mengikuti jatah langsung, jadi RAM tetap terjaga.
- **Antrean tanpa batas, dan tiap job tahu posisinya.** `backend/runtime/job_queue.py` mencatat job yang menunggu/jalan. Job menunggu menerima `queue_position`, dan UI menampilkan "Menunggu giliran ekstraksi · antrean ke-N". Setiap 60 detik TTL job yang masih hidup diperpanjang, jadi antrean panjang tidak membuat job kedaluwarsa sebelum jalan.
- **Ukuran cache mengikuti disk:** 5% ruang yang tersedia untuk cache (minimal 512 MB hasil / 256 MB OCR, tapi tidak pernah memakan cadangan ruang bebas). Batas umur (24 jam idle / 72 jam) tetap. `DOCUFLOW_CACHE_MAX_MB` / `DOCUFLOW_OCR_CACHE_MAX_MB` berupa angka = batas tetap.
- **Pengaruh koneksi internet:** OCR dan ekstraksi jalan di CPU server, jadi koneksi cepat tidak membuat ekstraksi itu sendiri lebih cepat. Yang dipengaruhi koneksi: (1) waktu upload; (2) unduhan hasil, yang kini dikompresi gzip oleh backend (sebelumnya hanya oleh Nginx di Docker, tidak di `npm run dev`); (3) frekuensi polling progress yang mengikuti waktu bolak-balik terukur dan Network Information API: cepat/LAN ±300 ms, lambat atau hemat data 1,5–3 detik, maksimal 5 detik. Gangguan jaringan ditunggu sampai 3 menit dengan jeda bertambah, tidak langsung menggagalkan job panjang.
- **Startup mencatat nilai yang dipakai**, misalnya `DocuFlow resources: adaptive (cpu_cores=8, document_workers=4, ocr_threads_per_page=2); no fixed caps`. `.env` lama yang masih berisi `MAX_UPLOAD_MB=50`, `MAX_PDF_PAGES=300`, `OCR_INTRA_OP_THREADS=2`, `OCR_SLOT_WAIT_TIMEOUT_SECONDS=900`, atau `DOCUFLOW_CACHE_MAX_MB=512` tetap berlaku sebagai batas sengaja dan tercantum di log itu. Hapus baris tersebut untuk mode otomatis penuh. `/api/health` → `resources` menampilkan kapasitas saat ini dan antrean.
- **`OCR_MODEL_TIER=server` tidak disarankan** untuk dokumen ini (DEPLOYMENT.md diperbaiki). Tier itu memakai pengenal `ch` yang merekatkan kata Latin. Server yang lebih kuat menjadi lebih cepat lewat lebih banyak halaman paralel, bukan lewat tier ini.
- **Kop surat bukan tabel, walaupun judulnya terbaca sebagai dua kata.** Pada scan 150 DPI miring, OCR membaca judul besar "PACKING LIST" sebagai dua kotak, sehingga kop surat terlihat seperti 3 kolom dengan satu baris (alamat | nomor dokumen) dan lolos dari aturan v2.15 (≤2 kolom). Aturan baru: tabel tanpa garis yang hanya punya satu baris dan baris itu mengisi paling banyak 2 dari ≥3 kolom bukan rekaman data (kop surat, blok tanda tangan). Tabel satu baris yang kolomnya terisi (ringkasan packing) tetap ada. Di korpus hanya varian ini yang berubah. Kekeliruan saya: laporan v2.15 menyebut semua struktur korpus benar, padahal tabel palsu ini sudah ada di log saat itu.
- Tes: `tests/test_adaptive_runtime_v2_16.py`, `tests/test_scan_letterhead_v2_16.py` (gagal di v2.15, lulus di v2.16), `tests/test_adaptive_workers.py` (ditulis ulang sesuai perilaku baru), tes antrean di `tests/test_async_inspection_jobs.py`, dua tes JS di `tests/frontend_table_interactions.test.mjs`. `tests/test_no_application_auth.py` kini mengizinkan `GZipMiddleware` (bukan lapisan auth).

## Semua tabel di halaman ikut terbaca, termasuk tabel 2 kolom (v2.17, 2026-11-28)
Dua keluhan scan, direproduksi dengan tiruan fiktif dari screenshot (PDF asli tidak dibagikan). Keduanya ternyata juga terjadi di jalur digital, jadi akarnya di logika bersama, bukan di OCR.
- **Tabel 2 kolom tanpa garis tidak terdeteksi** ("C. Ringkasan: Indikator | Hasil" di bawah tabel "Pergerakan Barang"). Jalur geometri hanya menerima baris tabel yang diawali kode/nomor (SP-001, 1, 2 …), atau tabel ≥3 kolom dengan kolom angka. Tabel 2 kolom yang barisnya diawali teks biasa ("Total SKU dipantau | 6 SKU") tidak punya jangkar, jadi selalu terlewat. Inilah sebabnya halaman lain yang tabel keduanya punya kode/nomor atau ≥3 kolom terbaca 2 tabel, sedangkan halaman ini tidak. Aturan baru (`header_is_ruled_table_head`) berlaku untuk jumlah kolom berapa pun. Baris yang sejajar dengan label header diterima sebagai tabel kalau:
  - label header pendek (≤5 kata, tanpa titik dua);
  - ada satu garis cetak di bawah header yang melintasi semua label (dibaca dari gambar vektor untuk PDF digital, dari raster untuk scan);
  - tidak ada garis di antara baris data (kalau ada, itu tabel bergaris yang punya detektor sendiri; tanpa syarat ini, satu baris di dalam grid sempat terbaca sebagai header tabel baru);
  - jarak antarbaris teratur dan berjarak (≥1,5× tinggi teks). Blok alamat satu spasi di bawah "Bill To | Ship To" bukan baris tabel.
- **Tabel ringkasan terpisah ikut ditempel ke tabel item.** "Subtotal / PPN 11% / TOTAL" di tabel "Ringkasan | Nilai (Rp)" yang terpisah dianggap total lepas karena posisinya di bawah tabel item, lalu disalin ke footer tabel item. "Pengiriman" tidak ikut karena labelnya bukan kata kunci total, dan isinya jadi tampil dua kali. Sekarang nilai yang berada di dalam baris tabel lain adalah milik tabel itu dan tidak dijadikan footer tabel item. `_summary_blocks_as_tables` juga membuang footer yang sudah ada di tabel lain walaupun sisanya kurang dari 2.
- Verifikasi: 12 tiruan (2 digital, 10 scan: 150/200 DPI, miring 0,4°, di atas alas scanner, OCR PP-OCRv5 asli) semuanya menghasilkan 2 tabel dengan isi benar. Korpus 90 varian, matriks 80 scan, 12 benchmark dan 27 PDF digital identik dengan v2.16. `_CACHE_VERSION` naik ke 26.
- Tes: `tests/test_ruled_header_tables_v2_17.py`. Dua tes gagal di v2.16 dan lulus di v2.17. Dua tes lainnya menjaga agar teks sejajar tanpa garis dan blok satu spasi tetap bukan tabel.

## Nama tabel, ekspor semua halaman/dokumen, angka terlewat tidak lagi diam (v2.18, 2026-11-28)
- **Nama tabel tidak pernah dikarang.** Urutannya:
  1. nama yang diubah manual oleh pengguna;
  2. judul yang tercetak tepat di atas tabel (`table_titles.py`, sama untuk digital dan scan);
  3. untuk tabel lanjutan, judul tabel yang sama di halaman sebelumnya (`table_title_source: "continued"`);
  4. nama kolomnya ("Kolom: No, Kode, Barang, …").

  Baris di atas tabel diterima sebagai judul hanya kalau: paling dekat (≤2,5× tinggi baris, minimal 12 pt), tidak ada tabel lain di antaranya, mulai di kiri/tengah tabel, 1–12 kata, sebagian besar huruf, diawali huruf besar/angka, angka hanya sebagai penomoran ("A.", "2)", "Tabel 3"), bukan "Label: nilai" atau "Label     nilai", bukan subjudul dengan "|", bukan kalimat, dan bukan baris terakhir paragraf yang kalimatnya belum selesai. Akibatnya "Shipment SHP-2026-77", "Member No KC-000123", "Valid until 31 Dec 2026" dan "Supplier  PT Contoh Abadi" yang sempat lolos di korpus kini ditolak.
  - Di korpus (17 PDF digital + 73 scan) hanya judul asli yang terbaca, dan digital/scan konsisten.
  - UI: "Tabel 1 · A. Tiket Berdasarkan Kategori · 5 baris · halaman 6" + label sumber (dari dokumen / lanjutan / dari nama kolom / diubah manual) + tombol ✎ untuk mengganti nama (kosongkan untuk kembali otomatis). Nama manual ikut ke semua ekspor.
- **Ekspor semua.**
  - Single PDF: tombol "Ekspor semua halaman" di panel klasifikasi. Excel berisi sheet "Daftar Isi" plus satu sheet per halaman yang punya tabel. Halaman tanpa tabel tidak dibuatkan sheet, tapi dicatat di Daftar Isi dengan alasannya.
  - Multi-document: "Ekspor hasil gabungan" kini menghasilkan satu sheet per dokumen. Nama sheet = nama file tanpa .pdf, karena judul cetak seperti "PURCHASE ORDER" akan sama di banyak dokumen. Isinya semua tabel dari semua halaman dokumen itu, masing-masing berlabel "Hal. N · Tabel M · nama". Dokumen tanpa tabel tetap dapat sheet berisi keterangan.
  - Isi tiap sheet: judul, keterangan (halaman · baris · asal nama), header bergaris, data, lalu 2 baris kosong. Angka menjadi angka Excel dengan aturan separator yang sama seperti ekspor tata letak.
  - Daftar Isi berisi tautan ke tiap sheet dan langsung ke tiap tabel.
  - Nama sheet aman untuk Excel (≤31 karakter, tanpa `[]:*?/\`, unik, tidak bentrok dengan "Daftar Isi").
  - CSV: satu file per halaman/dokumen dengan susunan yang sama. Kalau lebih dari satu file, diunduh sebagai ZIP plus "Daftar Isi.csv".
  - Excel dibuat backend (`/api/documents/export/workbook`, `book_xlsx.py`) dari tabel yang dipegang browser, jadi koreksi dan nama manual ikut. Batas per permintaan sama dengan ekspor lama (32 MB, 500 ribu sel); kalau lewat, pengguna diarahkan ke ekspor per halaman atau CSV.
  - Ekspor per halaman yang lama tidak berubah.
- **Angka yang terlewat OCR tidak lagi diam.** Kasus pemicunya: di tiruan scan, angka "8" sendirian di kolom "Servis" tidak terbaca dan selnya kosong tanpa tanda.
  - `_recover_empty_cells_by_crop` kini juga jalan untuk tabel tanpa garis: kotak sel diambil dari batas kolom × pita baris.
  - Potongan dipersempit ke tinta yang ada.
  - Satu karakter diterima hanya sebagai digit di kolom angka (keyakinan ≥0,9).
  - Kalau area sel benar-benar kertas kosong, sel dibiarkan (memang kosong).
  - Kalau ada tinta tapi tidak terbaca, sel ditandai untuk diperiksa (`empty_cell_in_numeric_column`).
  - Nilai yang terbaca ulang selalu ditandai `cell_recovered_by_crop_ocr`.
  - Hasil: benchmark 01 kini mendapat "1" yang dulu kosong. Di korpus muncul 6 tanda baru, semuanya angka Qty yang memang tertutup stempel atau terlewat OCR.
- Verifikasi:
  - Tes browser (Chrome) pada aplikasi berjalan: judul tampil, ganti nama tersimpan, ekspor Excel/CSV/ZIP untuk single dan multi menghasilkan sheet/file yang benar.
  - Workbook dibuka dan dirender untuk diperiksa kerapiannya.
  - Korpus, matriks dan PDF digital identik dengan v2.17 (judul tidak mengubah isi tabel).
  - `_CACHE_VERSION` naik ke 27.
- Tes: `tests/test_table_titles_and_book_export_v2_18.py` (16) dan 4 tes JS baru di `tests/frontend_table_interactions.test.mjs`.

## Riwayat 24 jam, panduan pengguna, README untuk tim IT (v2.19, 2026-11-28)
Permintaan: halaman Riwayat di sebelah Multi-document. Dokumen yang sudah diekstrak bisa dibuka lagi selama 24 jam lalu hilang sendiri, dan bisa dihapus lebih cepat. Tampilan detail cukup satu panel; halaman digital dan scan tidak dipisah jadi dua. Ditambah panduan singkat untuk pengguna dan README yang menjelaskan aplikasi ke tim IT.
- **Riwayat disimpan di browser (IndexedDB `docuflow-history`), bukan di server.** Isinya PDF, hasil ekstraksi, dan koreksi pengguna (nama tabel, sel, saran OCR yang diterima).
  - Alasannya: server tetap tidak menyimpan dokumen rahasia lebih lama dari proses dan cache, PDF bisa dipratinjau tanpa upload ulang, dan tidak perlu akun.
  - Konsekuensi: riwayat per browser. PC yang dipakai bersama (satu akun Windows) berbagi riwayat, dan riwayat tidak pindah ke PC lain.
- **Aturan simpan:**
  - Umur 24 jam dihitung dari ekstraksi. Membuka atau mengoreksi tidak memperpanjangnya.
  - Ekstraksi ulang file yang sama menggantikan entri lama. Kuncinya SHA-256 PDF dari server; kalau tidak ada, nama + ukuran + tanggal file.
  - Ekstraksi yang gagal tidak disimpan.
  - Koreksi disimpan otomatis 0,7 detik setelah perubahan terakhir dan saat tab ditutup. Pemicunya event `docuflow:table-edited`, dikirim tiap kali sel/header dikomit, saran OCR diterima, atau tabel diganti nama.
  - Entri kedaluwarsa dibuang saat aplikasi dibuka dan setiap menit.
- **Tampilan:**
  - Tab "Riwayat" dengan lencana jumlah.
  - Daftar berisi nama, sumber (Single/Multi), waktu, halaman/tabel, digital/scan, status tinjau, sisa waktu, dan aksi Buka/Ekspor/Hapus. Ada pencarian dan "Hapus semua" dengan konfirmasi dua langkah.
  - Detail memakai kartu dokumen yang sama dengan Multi-document: pratinjau, chip halaman yang menandai digital/scan, tabel yang bisa dikoreksi, serta ekspor Excel/CSV semua halaman. Tidak ada ekstraksi ulang.
  - Membuka Riwayat tidak membuang pekerjaan Single/Multi yang sedang tampil.
- **Hapus juga di server.**
  - `DELETE /api/documents/cache/{sha256}` menghapus cache hasil (dengan dan tanpa OCR) dan cache OCR per halaman milik sesi itu.
  - `DELETE /api/documents/inspect/jobs/{id}/result` dipanggil otomatis begitu hasil job diambil, jadi hasil job tidak menunggu TTL 1 jam.
  - Payload hasil kini membawa `document_sha256`.
  - Karena hanya level route yang berubah dan hasil mesin tetap, `_CACHE_VERSION` tidak naik.
- **Umur cache server disamakan jadi 24 jam** (`DOCUFLOW_CACHE_MAX_AGE_SECONDS` 259200 → 86400; cache OCR 72 → 24 jam). Ini menggantikan "72 jam" di entri v2.16. Tujuannya agar tidak ada sisa di server yang lebih tua dari riwayat di browser.
- **Panduan pengguna** ada di tombol "? Panduan" (dialog, bisa dicetak) dan di `docs/PANDUAN_PENGGUNA.md`; isinya harus dijaga sama. Isinya:
  - arti tanda kuning;
  - cara koreksi sel dan ganti nama tabel;
  - ekspor dan Riwayat;
  - batasan: tulisan tangan, angka tertutup stempel, tabel 2 kolom yang sama sekali tanpa garis.
- **README ditulis ulang untuk tim IT:**
  - apa aplikasinya;
  - fitur;
  - alur kerja;
  - struktur folder;
  - retensi data;
  - cara jalan lokal dan Docker;
  - konfigurasi;
  - keamanan, termasuk "tanpa login → hanya jaringan kantor/VPN";
  - aturan mengubah mesin;
  - batasan.
- Tes:
  - `tests/test_history_server_side_v2_19.py`: sha di payload, hapus hasil job, hapus cache → ekstraksi ulang segar, validasi id dan CSRF, cache OCR per sesi, default 24 jam.
  - `tests/frontend_history.test.mjs`: simpan/ganti, kedaluwarsa, koreksi tidak memperpanjang umur, kunci tanpa sha, format sisa waktu.
  - E2E di Chrome untuk alur single → riwayat → koreksi → buka ulang → ekspor → multi → hapus.

## Word (.docx) dan gambar (PNG/JPG) bisa diekstrak (v2.20, 2026-11-30)
Permintaan: selain PDF, tabel di file Word dan gambar juga bisa diekstrak. Formatnya dibuat secukupnya: .docx, .png, .jpg/.jpeg.
- **Semua diubah ke PDF dulu, di server** (`POST /api/documents/convert`, `backend/engine/document_conversion.py`). Browser mengunggah file aslinya, menerima PDF, lalu menjalankan alur PDF yang sudah ada: pratinjau PDF.js, ekstraksi, Riwayat, dan ekspor. Mesin ekstraksi tidak perlu tahu asal filenya.
  - Ada alternatif membaca tabel Word langsung dari XML-nya. Itu tidak dipilih: pratinjau dan Riwayat tetap butuh PDF, gambar yang ditempel di Word tidak akan terbaca, dan akan ada dua mesin yang hasilnya bisa berbeda.
- **Word → PDF lewat LibreOffice headless** (`libreoffice-writer-nogui` di image, tanpa Java/X11; font Carlito/Caladea/Liberation sebagai pengganti Calibri/Cambria/Arial/Times).
  - Tiap konversi memakai profil sementara sendiri, punya batas waktu (`DOCUFLOW_DOCX_TIMEOUT_SECONDS`, default 180), dan jumlah konversi serentak mengikuti CPU (cores/4, 1–4).
  - Hasilnya PDF digital dengan teks dan garis asli. Tabel bergaris Word terbaca persis tanpa OCR (tes: 2 tabel invoice rekaan, sama persis dengan isinya).
  - .doc lama dan .docx bersandi ditolak dengan pesan cara memperbaikinya.
  - Laptop tanpa LibreOffice: .docx ditolak (HTTP 503) dengan pesan jelas, dan footer aplikasi menyebutnya. `/api/health` → `formats.docx` menunjukkan ketersediaannya.
- **Gambar → PDF satu halaman** (Pillow + PyMuPDF). Halaman tanpa teks digital, jadi masuk jalur scan: orientasi, pelurusan, OCR, dan grid raster.
  - Ukuran halaman menentukan resolusi OCR:
    - DPI dari file dipercaya kalau 100–1200 (hasil scanner).
    - Gambar seukuran layar (≤1600 px) dianggap 96 DPI, sehingga teks layar diperbesar sebelum OCR.
    - Selain itu gambar dianggap selebar kertas A4 (sisi pendek / 8,27 inci). Foto HP umumnya menulis 72 DPI, yang tidak berarti apa-apa tentang kertasnya.
  - JPEG disisipkan apa adanya tanpa encode ulang. Rotasi EXIF (foto HP) diterapkan. PNG transparan diberi latar putih.
  - Isi file yang tidak sesuai ekstensinya ditolak (HTTP 422).
- **PDF hasil konversi deterministik**: metadata tanggal dibuang dan trailer /ID diturunkan dari SHA-256 file asli. File yang sama selalu menghasilkan PDF dengan SHA-256 yang sama, jadi cache hasil kena dan entri Riwayat tergantikan, tidak dobel.
- **Nama file asli dipertahankan di UI** ("invoice.docx"), padahal isinya PDF.
  - File hasil konversi bertipe `application/pdf`; itu penandanya.
  - Unggahan ekstraksi diberi nama `.pdf`.
  - Nama ekspor membuang ekstensi .pdf/.docx/.png/.jpg.
  - Lencana kartu menunjukkan PDF/DOCX/PNG/JPG.
  - Riwayat menyimpan PDF hasil konversi dengan nama asli.
- **Ditemukan dan diperbaiki saat menguji gambar (mesin scan, berlaku juga untuk PDF scan):**
  - **Teks yang bertumpuk di posisi x yang sama bukan garis kolom.** Pada tabel bergaris, deteksi garis vertikal menjumlahkan semua piksel vertikal per kolom piksel. Coretan huruf yang sama di setiap baris (angka "1".."8" di "Barang contoh N", atau batang "g" di kata yang sama) terjumlah setinggi garis, sehingga kolom Deskripsi terbelah dua. Aturan baru (`_drop_stacked_glyph_columns`) mempertahankan calon garis hanya kalau ia menyambung hampir satu baris penuh, atau mengisi ≥80% pita antarbaris yang dilewatinya. Tabel tanpa garis horizontal tidak disentuh. Hasilnya: 7 variasi gambar (scan 300/200 DPI, foto HP, foto berotasi EXIF, screenshot besar/kecil/transparan) sel per sel sama dengan hasil digital, padahal sebelumnya semuanya salah kolom.
  - **Judul tebal di bawah baris teks biasa tetap judul.** "Daftar Barang" (tebal) tepat di bawah "INVOICE No. …" (biasa) sebelumnya dianggap baris terakhir paragraf, karena ukuran dan tepi kirinya sama. Di halaman digital, beda ketebalan kini menandai judul. Scan tidak punya info font, jadi aturannya tidak berubah untuk scan.
  - `_CACHE_VERSION` naik ke 28 (lalu 29, lihat poin berikut).
- **Tabel teks dengan header berlatar warna terbaca utuh** (kasus contoh pengguna: "C. Ringkasan dan Tindak Lanjut", 3 kolom, tanpa garis, header abu-abu). Masalah yang sama juga terjadi di PDF digital, jadi ini bukan masalah OCR. Ada tiga penyebab:
  1. **Latar header belum diakui sebagai penanda.** Sejak v2.17, tabel tanpa garis yang barisnya diawali teks biasa butuh bukti bahwa itu tabel, yaitu garis di bawah header. Pita berwarna di belakang header kini juga diakui (`_shaded_band_behind_header`). Di halaman digital dibaca dari bentuk isi (fill) vektor; di scan/gambar dari raster, dengan syarat latar header ≥10 tingkat abu lebih gelap daripada latar baris pertama di ≥90% lebarnya. Pita harus berhenti sebelum baris data, jadi kotak berlatar di belakang seluruh blok tidak dihitung. Syarat v2.17 lainnya tetap berlaku: label pendek tanpa titik dua, jarak baris teratur, dan tidak ada garis di antara baris.
  2. **Tiap baris teks dianggap header tabel baru**, sehingga wilayah tabel terpotong setelah satu baris. Ini berlaku untuk tabel ≥3 kolom; tabel 2 kolom v2.17 tidak kena karena baris 2-run tidak memotong. Sekarang, di bawah header yang punya penanda (garis atau latar), baris yang tepat jatuh di kolom-kolom header itu dan tidak punya penanda sendiri adalah baris data (`_header_printed_mark`, `_runs_on_header_lanes`). Baris pertama tabel harus mulai di kolom pertama, dan tiap run jatuh di kolomnya sendiri.
  3. **Baris terakhir dari OCR digabung jadi satu sel** ("Dalam kondisi terkendali Lanjutkan monitoring"). Aturan penyambung teks terlipat (wrapped continuation) ikut berjalan pada baris itu sendiri, karena baris tanpa nomor yang berisi dua teks panjang terlihat seperti lipatan. Untuk baris tabel teks, baris itu sendiri kini tidak lagi diperlakukan sebagai lipatan.
  - Penyesuaian kecil:
    - Tabel berhenti di jarak baris yang tiba-tiba >1,4× lebih lebar, sehingga baris tanda tangan "Disusun oleh … / Diperiksa oleh …" tidak ikut.
    - Batas "jarak baris ≥1,5× tinggi teks" (pembeda blok satu spasi) untuk halaman OCR menjadi 1,1× tinggi kotak OCR. Kotak OCR sekitar 1,6–1,8× ukuran huruf, sedangkan kotak digital sekitar 1,2×. Dengan angka lama, tabel yang sama lolos di digital tapi ditolak di scan. Teks satu spasi tetap di bawah kedua batas.
  - Hasil:
    - Gambar contoh pengguna, tiruan digital, dan tiruan scan 200 DPI sama-sama menghasilkan tabel C 3×3 yang benar.
    - Korpus 90, matriks 80, 12 benchmark, 126 PDF digital, dan 12 tiruan scan v2.17/v2.18 identik.
    - Tes `tests/test_shaded_header_tables_v2_20.py` mencakup kasus positif dan kasus yang harus tetap bukan tabel: tanpa penanda, satu spasi, kotak berlatar di belakang semua baris, pasangan label: nilai, serta pengukuran raster.
  - `_CACHE_VERSION` naik ke 29.
- **Perbaikan kecil lain:**
  - Tutup detail Riwayat yang terpanggil dua kali bersamaan (klik kembali lalu langsung pindah tab) tidak lagi error. Ini bug v2.19.
  - Progres gabungan Multi-document tetap jalan kalau satu dokumen gagal dibuka atau gagal diubah.
- **Verifikasi:**
  - Korpus 90 varian, matriks 80 scan, 12 benchmark, dan 126 PDF digital (termasuk judul) identik dengan v2.19.
  - E2E Chrome 19/19: Word di Single, foto JPG di Single, file tidak didukung, Multi campuran PDF + Word + PNG + PNG rusak, ekspor gabungan dengan nama sheet dari nama file, Riwayat menyimpan dan membuka Word dengan pratinjau, Word yang sama tidak dobel.
  - Docker build memanggil `docker/smoke_convert.py`, jadi build gagal kalau konversi tidak jalan. Image belum dibangun di sandbox karena registry Docker tidak terjangkau. Nama paket Debian bookworm sudah diperiksa.
- **Batasan:**
  - Foto HP yang miring perspektif, gelap, atau kertasnya melengkung belum diluruskan; ini kandidat tahap berikutnya.
  - HEIC, TIFF, WEBP, .doc, dan Excel belum didukung.
  - Font Word yang tidak ada di server diganti, sehingga tata letak bisa sedikit bergeser.
- Tes: `tests/test_document_conversion_v2_20.py` (17 tes, termasuk tes garis-kolom yang gagal tanpa perbaikan), `tests/test_shaded_header_tables_v2_20.py` dan `tests/frontend_document_input.test.mjs`.

## Daftar panjang scan berhalaman-halaman terbaca utuh (v2.22, 2026-12-05)
Keluhan dari uji pengguna: pada PDF scan yang panjang (delivery note ratusan baris), header tiba-tiba muncul di tengah tabel lalu lanjutannya berantakan, dan sebagian baris hilang. PDF digital tidak bermasalah. Contoh yang dipakai: dua dokumen pengguna (tidak disimpan di repo) dan 18 tiruan rekaan dengan format yang sama, 5–15 halaman, 90–600 baris, dengan variasi miring, gelap, stempel, coretan "NOT RECEIVED", dan sel multi-baris. Halaman scan asli ternyata miring ±2,7°; blok kolom kanan yang terlihat "lebih tinggi" itu efek kemiringan, bukan cetakan yang bergeser.
- **Dua pembacaan satu tabel: yang barisnya lengkap menang** (`_row_superset_winner`, `ocr_raster_detector.py`). Detektor garis dan detektor baris berulang bisa membaca wilayah yang sama. Skor kualitas lama jenuh di 8 baris, jadi tidak melihat baris yang hilang. Contohnya baris coret di dekat atas halaman memotong grid, sehingga 20 dari 46 baris hilang. Sekarang, kalau satu pembacaan memuat ≥90% baris pembacaan lain (dicocokkan lewat nomor baris, atau teks baris) dan punya ≥2 baris lebih banyak, pembacaan itu yang dipakai.
- **Baris data yang terbaca sebagai header di halaman lanjutan dikembalikan** (`_header_reads_like_data_row`, `document_parser.py`). Halaman lanjutan tidak mencetak header. Kalau "header"-nya tidak berbagi kata dengan label kolom yang sama di halaman sebelumnya, dan ≥2 selnya (minimal separuh sel terisi) tampak seperti data kolomnya (angka di kolom angka, atau nilai yang berulang di kolom itu), header dari halaman sebelumnya dipakai. Teks baris itu ditampilkan di atas tabel dengan tanda periksa, bukan dibuang. Header palsu ini dulu juga diwariskan ke semua halaman berikutnya. Itu sumber "header di tengah tabel".
- **Tabel bersambung jadi satu tabel** (`_link_continued_tables`). Tabel terakhir sebuah halaman dan tabel pertama halaman berikutnya disambung kalau jumlah kolomnya sama, tabel kedua mulai di 40% atas halaman, dan header-nya diwarisi atau dicetak sama. Setiap bagian mendapat `continuation_group`.
  - Ekspor Excel/CSV "semua halaman" (Single maupun Multi) menulisnya sebagai **satu blok**: header sekali, baris berurutan, dan judul "Halaman 8–12 · … · satu tabel bersambung di 5 halaman". Sheet-nya bernama "Halaman 8-12".
  - Tampilan per halaman tetap per halaman, supaya bisa dicocokkan dengan halaman PDF di sebelahnya. Judul tabel menyebut "bagian 2 dari 5, tabel bersambung hal. 8–12 (232 baris)".
  - Tidak ada tombol "gabungkan". Hasil yang benar memang satu tabel.
- **Salah satu huruf di kolom label pendek diperbaiki dari isi kolom itu sendiri** (`column_vocabulary.py`). Contoh: "PAOK" → "PACK", "Ke" → "KG", "PIECE." → "PIECE".
  - Syarat kolom: ≥8 sel, nilainya sedikit ragam, dan semua satu token pendek.
  - Syarat nilai: muncul ≤2 kali, dan ada tepat satu nilai lain yang berbeda satu huruf dengan panjang sama, muncul ≥5 kali dan ≥5× lebih sering.
  - Angka tidak pernah diubah. Beda tambah/kurang huruf ("GM"/"GMS") juga tidak digabung, karena itu biasanya satuan yang memang berbeda.
  - Setiap perubahan dicatat sebagai temuan periksa beserta teks aslinya.
- **Spasi yang hilang di dalam kata OCR dipulihkan** (`_split_glued_words`, `ocr_adapter.py`). Model OCR kadang menulis "HAMBURGERBUN".
  - Kotak kata dipecah hanya kalau dua bukti sepakat: di gambar ada celah kosong selebar spasi (≥4 px dan ≥14% tinggi teks, di pita tengah huruf), dan pemecahan di celah itu (±1 huruf) hanya menghasilkan kata kamus (Hunspell id/en + kosakata lokal).
  - Potongan <3 huruf hanya boleh kata sambung umum. Kata yang sudah ada di kamus tidak pernah dipotong ("COCKTAIL" tetap utuh).
  - Nama merek dan kata tak dikenal ("SKYFLAKES") tidak disentuh.
  - `_OCR_CACHE_VERSION` naik ke 6.
- **Hasil:**
  - Dokumen pengguna (232 baris scan, dicocokkan dengan invoice digital di file yang sama): baris 232/232 dan Qty 231/232, sama seperti sebelumnya. Nama barang yang persis benar naik dari 135 jadi 185, tanpa satu pun kata yang terpecah salah.
  - 8 tiruan realistis (2570 baris):
    - baris 2515 → 2570;
    - halaman dengan header salah 23 → 0;
    - nama barang persis benar 2109 → 2397.
  - Korpus 90, matriks 80, 12 benchmark (tanpa pemecah kata), dan 126 PDF digital identik. Dengan pemecah kata, benchmark berubah di 4 sel dan semuanya benar ("Pressure gauge", "spare parts", "wafer type").
  - Kecepatan sama (file 14 halaman ±41 dtk vs ±42 dtk di mesin uji 2 core).
  - `_CACHE_VERSION` naik ke 30.
- **Batasan yang tersisa:**
  - Tata letak yang blok kolom kanannya benar-benar tercetak bergeser satu baris dari blok kiri (bukan karena miring) masih bisa memasangkan nilai ke baris sebelahnya. Bentuk ini tidak ada di dokumen pengguna; hanya ada di tiruan uji yang dibuat ekstrem.
  - Tulisan tangan di atas baris coret ("NOT RECEIVED") ikut terbaca di sel terdekat.
  - Satuan yang jarang muncul di satu halaman (mis. "doz" 3×) belum dikoreksi lintas halaman.

## Pembaca teks PP-OCRv6, perbaikan baris scan, dan tiga perbaikan pemakaian (v2.23, 2026-12-07)
Uji pengguna kedua: akurasi scan masih dirasa kurang (contoh: baris yang dicoret pecah jadi judul, spasi hilang setelah tanda baca, `catalogIMPA:990051,IMPAno:990051`). Kunci jawaban diambil dari invoice digital di dokumen yang sama (dua dokumen pengguna, 261 baris scan; tidak disimpan di repo).

- **Pembaca teks: PP-OCRv6 small** (`OCR_MODEL=ppocrv6-small`, default).
  - Asal model: rilis resmi tim PaddleOCR (Juni 2026), satu model untuk aksara Latin dan CJK.
  - Yang diganti hanya recognizer; detektor tetap PP-OCRv5 mobile.
  - Hasil pada dua dokumen pengguna, dibanding PP-OCRv5:
    - nama barang persis benar 72% → 97,3%;
    - salah karakter rata-rata 1,2% → 0,08%;
    - spasi hilang 58 → 3;
    - Qty 261/261;
    - waktu proses file 14 halaman di mesin uji 78 → 44 dtk.
  - Varian lain yang diukur: detektor v6 small (96,5%, kehilangan 1 baris tambahan) dan v6 tiny (91,2%, paling cepat).
  - Korpus 90 dokumen dengan OCR sungguhan: hasil per dokumen identik dengan PP-OCRv5 (47 lulus, 42 selisih yang sama).
  - 8 tiruan realistis: nama barang persis benar 93% → 98,8%.
  - Catatan pengukuran: mesin uji hanya punya recognizer PP-OCRv5 `ch`, bukan `latin` yang dipakai Docker (`latin` hanya tersedia dari HuggingFace, yang tidak terjangkau dari mesin uji). Karena itu model lama tetap ada di image: `OCR_MODEL=ppocrv5` mengembalikannya hanya dengan restart.
  - File model diambil dari wheel `onnxocr==4.0.0` di PyPI (Apache-2.0) oleh `tools/fetch_ocr_models.py`, dengan SHA-256 wheel dan file yang dipatok. Build offline cukup menaruh wheel itu di `docker/models/`.
  - Kalau file model tidak ada (misalnya laptop tanpa `fetch_ocr_models.py`), aplikasi memakai PP-OCRv5 dan log memberi peringatan. `/api/health` → `ocr.model` menunjukkan model yang aktif.
- **Baris yang dicoret dikembalikan** (`row_repair.merge_split_row_fragments`). Garis coret memotong baris pertama sebuah barang menjadi "judul", dan catatan tangan di bawahnya menjadi judul lain.
  - Potongan hanya digabung ke baris bernomor terdekat (diukur dari letak nomornya) kalau baris itu jelas terlalu pendek (<90% tinggi baris biasa di tabel itu) dan gabungannya ≤130% tinggi baris biasa.
  - Judul kelompok asli di samping baris normal tidak disentuh. Jumlah dan urutan baris tidak berubah.
  - Setiap penggabungan ditandai periksa beserta teks aslinya.
- **Teks cap di sel nomor disisihkan** (`repair_numbered_cells`). Contoh: `170\n20` (cap bundar menimpa kolom nomor) → `170`, karena hanya 170 yang pas di antara nomor sebelum dan sesudahnya. Teks yang disisihkan dicatat.
- **Konteks dobel dihapus** (`drop_context_inside_other_tables`). Baris "konteks" di bawah sebuah tabel yang sebenarnya berada di dalam area tabel lain (misalnya kotak alamat yang mengulang isi tabel barang di bawahnya) tidak lagi ditampilkan dua kali. Pada 12 benchmark, 8 konteks dobel seperti ini hilang; tidak ada perubahan lain.
- **Hasil halaman digital tampil lebih dulu.**
  - Sebelumnya halaman digital baru diekstrak setelah semua OCR selesai. Sekarang halaman digital diekstrak di utas utama sementara OCR berjalan di worker.
  - Hasil sementara (`/documents/inspect/jobs/{id}/partial`, progres `partial_ready`) langsung ditampilkan di mode Single. Halaman scan menampilkan "sedang dibaca OCR" sampai hasil lengkap menggantikannya.
  - Hasil akhir identik. Contoh dokumen pengguna 4 halaman (2 digital + 2 scan): hasil digital di detik 3,5, hasil lengkap di detik 30.
- **Catatan periksa ringkas.** Daftar panjang "Perlu diperiksa · N indikator" di bawah tabel diganti satu catatan kecil di atas tabel ("N sel/baris bertanda kuning perlu dicocokkan…"). Alasan tiap tanda muncul saat kursor diarahkan ke sel kuning, dan rincian lengkap tetap bisa dibuka (dilipat). Catatan halaman (cap/coretan) dibuat ringkas dengan cara yang sama.
- **Mode "Digital / Scan"** (tab keempat). Tampilan Single PDF dengan satu jenis halaman:
  - "Hanya halaman digital" meminta ekstraksi tanpa OCR (`ocr=false`), jadi selesai dalam hitungan detik.
  - "Hanya halaman scan" menampilkan dan mengekspor halaman scan saja.
  - Ganti pilihan saat dokumen terbuka berarti dokumen diproses ulang. Riwayat menyimpan halaman yang ditampilkan.
- `_CACHE_VERSION` 31. Regresi dengan OCR tersimpan (model lama) identik: korpus 90, matriks 80, 126 PDF digital; 12 benchmark berubah hanya di 8 konteks dobel tadi.

## Tabel invoice tanpa garis yang rapat: kolom satuan, baris kelompok, scan miring (v2.24, 2026-12-07)
Uji pengguna: pada invoice digital tanpa garis sel, satu kolom hilang. Polanya umum di invoice vendor mesin kapal, jadi diperbaiki sebagai pola, bukan untuk satu dokumen. Dokumen pengguna tidak disimpan di repo; pengujian otomatis memakai tiruan fiktif (`tests/test_borderless_invoice_v2_24.py`).

Pola tabelnya:
- tanpa garis sel, hanya garis di bawah header;
- satu kolom berlabel `%` saja, dengan "Discount" tercetak di atasnya;
- baris "Type: …" yang membuka kelompok barang, juga di antara dua barang;
- Subtotal lalu Total yang tercetak agak jauh di bawahnya;
- judul tabel ("VAT Amount Specification") tepat di atas header tabel kedua;
- kop surat di kaki halaman (telepon, rekening) di setiap halaman;
- baris berjarak satu baris teks.

Yang diperbaiki:
- **Kolom berlabel simbol satuan.** Label yang hanya `%`, `‰`, `°`, `#` atau `№` sekarang dihitung sebagai kolom kalau berdiri terpisah dari label di sebelahnya dan ada label pendek yang tercetak tepat di atas atau di bawahnya. Header menjadi "Discount %", dan angka diskon tidak lagi menempel ke Net Price (`10 1080,00` → `10` | `1080,00`). Simbol yang menempel ke labelnya ("VAT %") tetap satu kolom.
- **Baris kelompok di antara barang.** Baris "Label: nilai" di antara header dan barang pertama adalah judul kelompok. Kalau label yang sama muncul lagi di antara dua barang ("Type: Freight"), baris itu menjadi baris kelompok di posisi itu, bukan sambungan deskripsi barang di atasnya. Buktinya diambil dari tabel itu sendiri, jadi deskripsi yang memang bersambung tidak terpotong. Ekspor Excel/CSV/salin sekarang menaruh baris kelompok di posisi yang sama dengan tampilan, tidak lagi semuanya di atas.
- **Judul di atas header.** Kalimat tiga kata atau lebih di baris sendiri, di atas kolom pertama dan lebih lebar dari labelnya, adalah judul tabel, bukan bagian label kolom pertama.
- **Total yang tercetak lebih jauh.** Baris ringkasan boleh diukur dari baris ringkasan di atasnya (Subtotal), tidak hanya dari baris terakhir tabel. Subtotal dan Total kini tampil bersama sebagai tabel ringkasan.
- **Kop surat di kaki halaman bukan tabel.** Baris "Nama PT | Tel. +00 … | Bank" tidak dianggap header tabel: label kolom tidak berisi nomor telepon atau rekening (≥6 angka) kecuali ada setidaknya tiga label lain tanpa angka.

Untuk versi scan dari tata letak yang sama (diuji dengan render 150/200 dpi, miring ±1,2–2,5°, berderau):
- **Nomor barang tidak lagi ditumpuk.** Di tabel rapat, nomor barang yang barisnya sudah punya angka sendiri tidak dipindah ke baris tetangga. Dulu `5101 5102` bisa jadi satu sel dan dua barang tergabung; 24 barang terbaca 12 baris.
- **Batas baris OCR di tabel rapat.** Toleransi batas antarbaris tidak boleh melewati baris barang berikutnya: `min(5, jarak/2 − 3)` pt. Jarak baris normal (≥16 pt) tidak berubah.
- **Label header yang tergabung OCR dipisah dengan tepi kanan angka.** Kalau satu kotak header berisi dua label ("Quantity Unit Price") dan angka di bawahnya rata kanan pada dua tepi berbeda, kotak dipotong di antara kedua label.
- **Potongan gambar sel mengikuti kemiringan scan.** Kotak kata OCR diluruskan dengan geser (*shear*), tetapi potongan gambar untuk baca ulang sel, cek kertas kosong, dan pita gelap diambil dari gambar asli yang masih miring. Di sisi kanan halaman yang miring 2,5° selisihnya sampai 2 baris, sehingga sel kosong bisa terisi angka dari baris lain. Sekarang semua potongan memakai geser yang sama (`render_source_crop`, `page_shear_offset`).
- **Sel kosong yang memang kosong.** Kalau gambar menunjukkan kertas kosong di sel kolom angka (misalnya baris ongkos kirim tanpa diskon) dan baris itu punya minimal dua angka lain yang terbaca, tanda "mungkin angka terlewat" ditarik.
- **Baris teks "terlewat" yang ternyata sudah ada.** Pembacaan ulang baris yang sama tanpa spasi (`ROLLEDOATS` untuk `ROLLED OATS`) tidak lagi ditambahkan ke deskripsi.

Hasil:
- Dokumen pengguna, versi digital: 7 kolom, 24 barang, 2 baris kelompok di posisi yang benar, Subtotal + Total, judul tabel VAT benar.
- Versi scan (4 varian): hasil sama persis dengan versi digital, tanpa tanda periksa palsu. Sebelumnya hanya 12 baris dan 6 kolom.
- Regresi A/B dengan OCR sungguhan (PP-OCRv5 det + PP-OCRv6 rec, cache OCR yang sama untuk v2.23 dan v2.24):
  - 2 dokumen pengguna sebelumnya (261 baris scan): identik.
  - Matriks 210 PDF dan 12 benchmark: identik.
  - Korpus 90 PDF: isi tabel identik, kecuali satu header scan miring yang kini benar ("tem" → "Item"). Di 5 scan rekening koran, tanda periksa palsu berkurang (22 → 17 baris).
  - 97 tiruan: sel persis benar sama atau +1. Perbedaan hanya di sel yang tertutup cap (tetap ditandai periksa) dan di tiruan "baris bergeser" buatan.
  - pytest 709 lulus (3 gagal yang sama dengan v2.23: fixture dan unduhan model yang tidak ada di mesin uji); tes frontend 102 lulus.
- `_CACHE_VERSION` 32 (hasil lama di cache tidak dipakai lagi). Cache OCR tidak berubah.

## Sel di bawah cap dan kolom simbol tanpa keterangan (v2.25, 2026-12-07)
Lanjutan v2.24, dari kasus yang tersisa saat uji regresi.

- **Teks cap tidak lagi masuk ke sel.** Saat sel kosong dibaca ulang dari potongan gambar, sel yang tertutup cap berwarna (deteksi cap yang sudah ada) diperlakukan khusus:
  - kolom angka dibaca dengan warna cap dihapus, dan hanya diterima kalau terbaca jelas sebagai angka utuh (keyakinan ≥ 0,92, bukan "0"/"00");
  - kolom teks di bawah cap dibiarkan kosong dan ditandai periksa.
  Dulu teks cap ("RECEIVED", nama kapal) bisa tersalin menjadi isi sel. Kolom dihitung kolom angka kalau ≥ 85% isinya angka (sebelumnya harus 100%), jadi satu sel yang sudah salah baca tidak membuat kolom angka menerima teks.
- **Kolom "%" tanpa keterangan di atas/bawahnya.** Label simbol satuan yang berdiri sendiri kini juga diterima sebagai kolom kalau di bawahnya ada deretan angka sendiri: minimal 3 baris dan ≥ 40% baris angka, terletak di celah antara label kiri dan kanan. "VAT %" yang menempel tetap satu kolom.
- **Tidak diubah, dengan sengaja:** baris kelompok "Label: nilai" yang hanya muncul di tengah tabel tanpa contoh sebelum barang pertama tetap dianggap sambungan deskripsi. Tanpa bukti dari tabel itu sendiri, baris seperti "Serial no: …" di bawah barang tidak bisa dibedakan dari judul kelompok. Menebak di sini akan memotong deskripsi yang benar.

Hasil A/B terhadap v2.24 (OCR sungguhan, cache OCR sama):
- Korpus 90, matriks 210, benchmark 12, dan dokumen pengguna: identik.
- 97 tiruan: perubahan hanya di sel bercap. 11 sel berisi teks cap kini kosong dan ditandai periksa. 1 sel teks yang sebelumnya kebetulan benar di bawah cap kini kosong dan ditandai. 1 sel di tiruan "baris bergeser" buatan berubah dari kosong menjadi angka salah yang ditandai.
- pytest 712 lulus (3 gagal yang sama: fixture dan unduhan model yang tidak ada di mesin uji); tes frontend 102 lulus.
- `_CACHE_VERSION` 33.

## Kolom kode dan deskripsi tidak lagi tercampur (v2.26, 2026-12-08)
Uji pengguna: pada satu berkas campuran (invoice digital dan delivery note hasil scan), kolom header benar tetapi isi kolom kode dan deskripsi tercampur, paling parah di hasil OCR. Dokumen pengguna tidak disimpan di repo; pengujian memakai tiruan fiktif dari dua tata letak itu (`tests/test_code_description_columns_v2_26.py`).

Penyebab:
- **Batas kolom diletakkan di tengah antara dua label header.** Label "Description" tercetak di tengah kolom yang lebar, sedangkan teksnya rata kiri dan mulai tepat setelah kolom kode. Separuh kiri setiap baris deskripsi ("COUPLER", "25SH 3/8\", Ordered from …") jatuh ke kolom kode. Pada invoice digital, deskripsi rata tengah: baris yang panjang mulai satu spasi setelah kode, sehingga kata pertamanya ikut kolom kode.
- **Baris scan dibagi di titik tengah antara dua nomor barang.** Baris "Remarks:" di bawah deskripsi lebih dekat ke nomor barang berikutnya, jadi ikut barang berikutnya. Baris terakhir deskripsi yang panjang juga bisa pindah ke barang di bawahnya.
- **Baris terakhir deskripsi yang hanya angka dibuang** ("990127" di bawah "…IMPA no:"). Aturan lama hanya mempertahankan baris angka di kolom yang sangat lebar.

Perbaikan:
- **Batas kolom mengikuti celah kosong di badan tabel.** Untuk tiap pasang kolom, dicari jalur vertikal di antara kedua label yang (hampir) tidak dilewati teks. Batas hanya dipindah kalau batas lama memotong kata di ≥ 2 baris dan jalur itu ada di dalam rentang (bukan di ujungnya). Posisi akhirnya ditentukan sampai tingkat kata, sehingga kode dan kata pertama deskripsi yang berjarak satu spasi tetap terpisah. Awal kolom kanan ikut dipindah ke awal teksnya.
- **Baris scan dibagi di celah kosong terlebar di antara dua barang.** Kalau tidak ada celah yang menonjol (mis. "Remarks:" persis di tengah), halaman itu sendiri yang menentukan: tidak ada teks antara header dan nomor pertama, sedangkan nomor terakhir punya baris di bawahnya. Artinya setiap barang mulai di baris nomornya dan berlanjut ke bawah. Kalau celahnya tidak jelas dan bukti ini tidak ada, aturan titik tengah lama tetap dipakai.
- **Tabel digital yang nomornya di tengah baris-baris barangnya** (celah lebar jatuh di antara barang, bukan tepat di atas nomor) kini juga dibagi di celah itu. Sebelumnya baris atas tiap barang ikut barang sebelumnya.
- **Baris angka di ujung deskripsi dipertahankan** kalau seluruhnya berada di dalam kolom itu dan sel di atasnya sudah berisi kata. Angka di kolom nilai (Qty, harga) tetap tidak ikut, karena selnya tidak berisi kata.
- **Satuan yang benar tidak lagi "dibetulkan".** Koreksi kosakata kolom (v2.22) bisa mengganti satuan yang benar dengan satuan lain yang beda satu huruf, mis. "PR" (pasang) menjadi "PC" karena "PC" lebih sering muncul di kolom itu. Kini nilai yang memang kode satuan atau mata uang baku (daftar singkatan satuan Inggris/Indonesia dan kode ISO 4217) dibiarkan seperti terbaca. Salah baca OCR seperti "QM", "LTA", "PIEGE" tetap dibetulkan.

Hasil A/B terhadap v2.25 (OCR sungguhan, cache OCR sama):
- Tiruan tata letak pengguna (invoice digital, delivery note digital dan scan, scan miring 1,2° dan 1,5°): v2.25 mengulang persis kesalahan di dokumen pengguna; v2.26 benar sel per sel, digital maupun scan. Lebar kolom di tabel hasil mengikuti proporsi sumber, jadi tampilannya juga berubah. Contoh pada delivery note: kolom kode 90 → 45 pt, deskripsi 164 → 244 pt, Qty 122 → 85 pt (dulu kolom Qty tampak terlalu lebar).
- Korpus 90: 2 berkas PO scan tanpa garis membaik. 7 baris yang dulu salah kini benar: kata deskripsi ("warranty and") tidak lagi masuk ke Qty, dan angka Qty tidak lagi terulang di ujung deskripsi. Baris yang ditandai periksa turun dari 11 menjadi 4. 2 halaman terbalik (tidak terbaca sebelum maupun sesudah) hanya berubah satu potong teks acak.
- 97 tiruan: 1 berkas berubah. Isinya tetap sama dengan versi digitalnya; 3 tanda "baris mungkin bergeser" yang keliru hilang.
- Matriks 210, benchmark 12, dan dokumen pengguna sebelumnya: identik.
- Koreksi kosakata kolom di semua set uji: 10 koreksi salah baca yang ada tetap sama; satu-satunya perubahan adalah "PR" di tiruan invoice yang kini tidak diganti.
- pytest 720 lulus (8 tes baru; 3 gagal yang sama: fixture dan unduhan model yang tidak ada di mesin uji); tes frontend 102 lulus.
- `_CACHE_VERSION` 34. Cache OCR tidak berubah.

## Pemeriksaan silang otomatis dan kolom "Unit Price" yang terbelah (v2.27, 2026-12-09)
Tujuan: kesalahan baca yang masih tampak wajar (angka salah satu digit, kata deskripsi di kolom kode) tidak boleh lolos tanpa tanda. Pemeriksaan ini hanya memberi tanda kuning beserta alasannya; nilai sel tidak pernah diubah.

Perbaikan:
- **Qty × harga = jumlah.** Relasi dicari dari isi tabel sendiri, bukan dari nama kolom: tiga kolom angka yang hasil kalinya cocok di sebagian besar baris (minimal 3 baris pendukung, minimal 3 dari 4 baris lengkap, dan minimal 2 baris yang faktornya bukan 1). Baris yang tidak cocok ditandai di ketiga selnya, lengkap dengan hitungannya ("8 × 2.40 = 19.20, tetapi Amount tertulis 19.80"). Toleransi mengikuti jumlah desimal yang tercetak. Diskon atau pajak di baris yang sama (kolom berjudul Disc, PPN, Tax, atau berisi %) dianggap penjelasan yang sah. Format angka 1,234.50 dan 1.234,50 sama-sama dibaca. Di halaman scan pesannya menyebut kemungkinan salah baca; di halaman digital menyebut kemungkinan angka dokumen memang tidak cocok atau baris tergeser.
- **Pola kolom.** Kolom yang sebagian besar selnya satu kode atau angka: sel yang berisi kata tambahan ditandai. Kolom berjudul kode ("Code", "Part No", "SKU", "IMPA"), nomor baris ("No") atau angka ("Qty", "Price", "Amount") diperiksa walaupun sebagian besar selnya salah: sel kode berisi dua kata, satu kata panjang, atau dua kode; sel angka berisi kata yang bukan satuan atau mata uang. Awalan kode seperti "IMPA 990501" atau "PN 12-345" dan isian "2 PCS" atau "USD 10.00" tidak ditandai.
- **Judul dua kata di atas angka rata kanan tidak lagi terbelah.** Angka rata kanan yang lebarnya berbeda ("1.850.000" dan "210.000") mulai di x yang berbeda tetapi berakhir di x yang sama. Dulu keduanya dianggap dua jalur kolom, sehingga judul "Unit Price" dibelah menjadi "Unit" dan "Price" dan muncul kolom yang hampir kosong. Kini dua jalur yang seluruhnya angka, berakhir di x yang sama, dan tidak pernah muncul bersama dalam satu baris dianggap satu kolom.

Hasil A/B terhadap v2.26:
- Tanda baru di 414 berkas uji (korpus 90, tiruan 97, matriks 210, benchmark 12, dokumen pengguna 5): 0. Tidak ada tanda palsu.
- Korpus: 1 PO scan yang dulu punya kolom "Unit"/"Price" terbelah kini sama persis dengan versi digitalnya. Selebihnya identik.
- Kalau kesalahan lama v2.25 di tiruan dokumen pengguna muncul lagi, pemeriksaan pola kolom menandai 42 sel; 0 tanda pada hasil v2.27 yang benar.
- pytest 734 lulus (14 tes baru; 3 gagal yang sama karena fixture dan unduhan model tidak ada di mesin uji); tes frontend 102 lulus.
- `_CACHE_VERSION` 35. Cache OCR tidak berubah.

Batas: pemeriksaan ini tidak bisa menemukan kata deskripsi yang hilang tanpa jejak, dan relasi qty × harga hanya dipakai kalau tabel itu sendiri membuktikannya. Pemeriksaan jumlah total (Σ Amount = Total) belum ada karena total sering berada di halaman lain.

## Uji OCR berat: cap di atas teks, baris dicoret, digit salah baca (v2.28, 2026-12-09)
Uji: tiruan 15 halaman berdata fiktif (7 halaman invoice digital, 8 halaman delivery note scan 150 dpi, miring sampai 1,6°, noise, blur, JPEG, cap "RECEIVED" di atas teks, satu baris dicoret dengan tulisan tangan "NOT RECEIVED"). Invoice digital 138/138 baris benar. Di scan, v2.27 punya tiga kesalahan tanpa tanda: satu barang hilang di bawah cap (nomornya menempel ke baris sebelumnya, "113 114"), teks cap menggantikan nomor IMPA, dan satu digit salah baca (991721 terbaca 991727).

Perbaikan (semuanya pemeriksaan; nilai sel tidak diubah):
- **Dua nomor barang dalam satu sel nomor** (kolom berjudul No, Line No., S.No, dst.) ditandai: kemungkinan ada baris yang tidak terbaca dan tergabung.
- **Tulisan yang melewati garis kolom** di tabel scan bergaris ditandai di baris itu. Teks cetak selalu berada di dalam garis selnya; tulisan yang melewati garis antarkolom adalah cap, coretan, atau tulisan tangan. Tepi luar tabel dan kotak kop surat (tabel tanpa judul kolom) tidak dihitung.
- **Kode yang tertulis dua kali tetapi berbeda satu angka** dalam satu sel ("IMPA: 991721, IMPA no: 991727") ditandai. Pasangan angka berurutan (10021 / 10022) tidak ditandai.

Hasil:
- Tiruan 15 halaman: semua kesalahan di hasil scan kini ditandai; yang tersisa tanpa tanda hanya spasi yang hilang ("no:998701").
- 414 berkas uji: 5 tanda baru, semuanya di baris yang memang salah (teks cap "RECEIVED" masuk ke deskripsi pada korpus stress_stamp). Tidak ada tanda palsu; isi tabel identik dengan v2.27.
- `_CACHE_VERSION` 36.

Batas: baris yang tertutup cap belum dibaca ulang; v2.28 hanya memastikan baris itu tidak hilang tanpa tanda.

## Stempel di atas tabel: dihapus sebelum OCR, baris tidak boleh hilang (v2.29, 2026-12-09)
Masalah: di uji 15 halaman, stempel yang menutupi baris membuat OCR melewatkan satu baris barang seluruhnya. Hanya nomornya yang terbaca, lalu dianggap sambungan baris di atasnya ("113 114"), dan barang itu hilang dari tabel. Teks stempel ("RECEIVED", tanggal, nama kapal) juga masuk ke sel. v2.28 hanya menandai kejadian ini; v2.29 memperbaiki penyebabnya.

Perbaikan:
- **Tinta stempel berwarna dihapus sebelum OCR membaca halaman.** Di dalam area stempel yang ditemukan detektor stempel berwarna, tinta biru/merah dibuat putih; piksel yang gelap di semua kanal (teks hitam, termasuk teks hitam yang tertimpa stempel) tetap. Pengaman: hanya area yang punya bingkai stempel (lingkaran atau kotak) yang dibersihkan, sehingga teks cetak berwarna (template formulir biru, judul merah) tidak pernah terhapus; area yang hampir penuh warna (pita header berisi teks putih) juga tidak disentuh. Gambar untuk crop, pratinjau, dan tanda kuning tidak berubah. `_OCR_CACHE_VERSION` 8.
- **Nomor barang tidak boleh hilang.** Sel nomor berisi dua nomor yang sama-sama cocok dengan urutan (113 dan 114, di antara 112 dan 116), pada tabel scan bergaris yang punya celah setinggi baris: nomor kedua dipisah ke barisnya sendiri di celah itu, lalu tiap sel baris itu dibaca ulang dari gambar (per baris teks, tinta stempel berwarna dibuang, hanya bacaan yakin yang dipakai). Baris baru selalu ditandai kuning. Semua struktur per-baris (kotak sumber, tanda, bukti OCR, klasifikasi, referensi baris di pesan) ikut digeser.
- **Teks yang melewati garis kolom dikeluarkan dari sel** (stempel, coretan, tulisan tangan) dan disebut di pesan tanda kuning, misalnya "tidak dimasukkan ke sel: '02/12/2026'".
- **Baris yang terbelah garis coretan disatukan lagi**: dua baris pendek berurutan, hanya satu yang punya nomor, sel angkanya tidak bertabrakan, dan tingginya bersama-sama tidak lebih dari satu baris normal.
- **Kode berulang yang beda satu karakter** kini juga ditandai kalau salah satunya bukan angka murni ("991721" dan "99172T"); dua kode varian yang sama-sama mengandung huruf ("12345A"/"12345B") tidak.
- **Spasi setelah titik dua** yang hilang di OCR dikembalikan ("IMPA no:998701" → "IMPA no: 998701"); jam ("10:30") dan tautan tidak disentuh.
- Panduan pengguna: scan **berwarna** 200–300 DPI (sebelumnya disarankan grayscale), karena hanya scan berwarna yang memungkinkan stempel dihapus otomatis.

Hasil:
- Tiruan 15 halaman (138 barang), empat varian delivery note scan: stempel abu-abu tembus pandang, stempel abu-abu menutup penuh, berkas yang dikirim ke pengguna kemarin (dibuat ulang), dan scan berwarna dengan stempel biru. v2.28 pada berkas kemarin: barang 113/114 tergabung dan 114 hilang. v2.29 pada keempat varian: **0 barang hilang, 0 kesalahan tanpa tanda**. Sel yang masih salah (teks yang benar-benar tertutup stempel abu-abu, tulisan tangan "NOT RECEIVED") semuanya ditandai.
- Invoice berwarna dengan pita header biru bertulisan putih dan stempel merah "PAID" berbingkai: v2.28 membaca "PC PAID" di kolom Unit; v2.29 semua sel benar dan header utuh.
- 414 berkas uji (OCR dibaca ulang dari awal): jumlah dan jenis tanda kuning identik dengan v2.28. Isi yang berubah: 5 scan stress_stamp (teks stempel "RECEIVED" keluar dari deskripsi) dan 21 sel yang spasinya kembali ("DATE: 14/09/2026", "IMPA no: 174271"). Tidak ada hasil yang memburuk.
- pytest 745 lulus (8 tes baru; 3 gagal yang sama karena unduhan model); tes frontend 102 lulus. `_CACHE_VERSION` 37.

Batas yang tersisa: teks yang tertutup stempel abu-abu/hitam pada scan grayscale tidak bisa dipisahkan dari stempelnya; v2.29 memastikan barisnya tetap ada dan ditandai, tetapi isinya harus dicek manual. Scan berwarna menghindari masalah ini untuk stempel biru/merah.

## Kolom Unit yang menempel ke kolom sebelahnya (v2.30, 2026-12-10)
Temuan pengguna (delivery note scan, kolom Line | Our item | ISSA/IMPA | Ordered | Delivered | Unit | Description): satuan dicetak rapat di antara angka Delivered dan deskripsi. Hasilnya: judul "Unit" menempel ke "Description" ("Unit Description"; di scan bahkan "Delivered Unit Description"), satuan masuk ke sel Delivered ("12.00 CAN"), kolom Unit hilang, baris kedua kode ISSA/IMPA ("000105") hilang di scan, dan di Excel kode barang tampil "1,441,745". Tiruan fiktif dengan tata letak yang sama mengulang semua kesalahan ini di v2.25 sampai v2.29, tanpa tanda kuning.

Perbaikan:
- **Kolom yang tergabung dipisah lagi berdasarkan kata judulnya dan bukti isinya.** Judul berisi lebih dari satu label dengan salah satunya label satuan (Unit, UoM, Satuan) dipisah kalau sedikitnya 7 dari 10 sel terbaca tepat sebagai angka, kode satuan yang dikenal, lalu teks, sesuai urutan label. Kolom angka yang selnya berakhir dengan kode satuan, di sebelah judul yang diawali "Unit", juga dipisah. Judul "Unit Price" di atas angka tidak terpengaruh karena selnya tidak diawali kode satuan. Semua struktur per kolom (kotak sumber, batas kolom, tanda, bukti OCR) ikut dipisah dengan fungsi yang sudah ada.
- **Kode kedua di bawah kode** (dua baris kode ISSA/IMPA dalam satu sel) tetap masuk ke sel itu kalau keduanya kode angka panjang tanpa tanda desimal. Angka Qty atau harga tetap tidak ikut.
- **Excel:** angka diberi pemisah ribuan hanya kalau dokumennya mencetak pemisah ribuan. Kode barang 1441745 tetap 1441745.

Hasil:
- Tiruan digital dan scan: kolom Unit kembali, 15/15 baris benar di scan (termasuk kode dua baris), tanpa tanda kuning.
- 414 berkas uji: identik dengan v2.29 (tidak ada tabel dengan pola ini di set uji lama). Uji tata letak lain (PO Indonesia, quotation bergaris, packing list, invoice jasa, tiruan invoice/delivery note pengguna): tetap benar.
- pytest 749 lulus (4 tes baru; satu tes lama diperbarui: judul "Q'TY UNIT" di atas "1 PCS" kini jadi dua kolom); tes frontend 102 lulus. `_CACHE_VERSION` 38.

## Uji OCR berat 12 kondisi scan (v2.31, 2026-12-10)
Pertanyaan pengguna: apakah OCR sudah aman. Untuk menjawabnya dengan angka dibuat matriks uji: 7 dokumen fiktif (invoice, delivery note, PO Indonesia, quotation bergaris, packing list, invoice jasa, delivery note berkolom rapat) × 12 kondisi scan (100, 150, 200, 300 DPI; miring +2° dan −3°; buram; noise; JPEG kualitas 30; fotokopi gelap; fotokopi pudar; scan berwarna 200 DPI). Acuan benar = hasil ekstraksi PDF digital aslinya. Yang dihitung: sel salah, sel salah tanpa tanda kuning, baris hilang, dan judul kolom salah.

v2.30 pada 4.752 sel: 218 sel salah (79 tanpa tanda), 9 baris hilang, 7 judul salah. Penyebabnya:
1. Nomor baris kecil tidak terbaca. Baris yang hanya dijangkar oleh kodenya dibuang; sebagian isinya ditempel ke baris atas dan sisa deskripsinya hilang (scan 150 DPI).
2. Nomor baris dan kode terbaca sebagai satu kata ("2 31000000027"). Baris itu tidak dikenali sebagai baris baru, digabung ke baris atas, dan Qty/harga/jumlahnya hilang (100 DPI).
3. Di scan buram, kata kedua deskripsi ("Kuas **cat**", "Kabel **NYY**") berderet longgar di bawah kata kedua judul "Nama Barang". Deretan itu dianggap batas kolom, sehingga judul dan seluruh kolom terbelah dua.
4. Baris barang pertama yang tercetak rapat di bawah judul dibaca sebagai baris kedua judul: "Delivered (12.00 CAN)".
5. Angka tunggal ("0" di Disc%, "2" di Qty) terlewat OCR pada fotokopi gelap dan scan ber-noise. Kolom yang sebagian besar selnya terlewat tidak dibaca ulang dan tidak ditandai; tabel lanjutan tiga baris juga dilewati.
6. Saat sel nomor kosong dibaca ulang, potongannya ikut mengambil digit kode di sebelahnya ("231" untuk nomor 2).
7. Salah baca tanda: "40 x 30 x 25" menjadi "40× 30× 25", 1/2" menjadi "1/2°", dan "3,290.40" menjadi "3.290.40" (Excel menyimpannya sebagai teks, jadi tidak ikut dijumlah).
8. Di scan miring, kata "No" dari judul "Pkg No" masuk ke judul kolom Description.

Perbaikan. Semuanya generik dan hanya berlaku di halaman OCR, kecuali yang disebut lain.
- **Baris tanpa nomor tetap baris.** Baris lengkap (sebagian besar kolom terisi, minimal dua nilai angka, dan diakhiri angka) yang nomornya tidak terbaca dipertahankan sebagai baris sendiri dan ditandai "nomor tidak terbaca".
- **Nomor dan kode yang menempel** ("2 31000000027") diterima sebagai awal baris. Di tabel akhir keduanya dikembalikan ke kolomnya masing-masing, hanya kalau nomornya cocok dengan urutan dan sisanya berbentuk sama dengan kode lain di kolom sebelah. Baris itu ditandai.
- **Judul tidak dibelah oleh deret kata deskripsi.** Batas kolom yang ditembus teks badan tabel di beberapa baris (minimal 2 baris dan seperlima dari semua baris) tidak dipakai untuk membelah judul. Prinsipnya sama dengan v2.26: tepi kiri kolom selalu celah kosong.
- **Baris data bukan sub-judul.** Baris tepat di bawah judul yang berisi dua angka atau lebih, atau angka desimal, tidak digabung ke judul. Ini juga berlaku untuk PDF digital.
- **Judul yang terbelah di scan miring** dipisah di celah antar-kata yang paling lebar, kalau celah itu jelas lebih lebar (minimal dua kali) dari celah lainnya.
- **Angka tunggal yang terlewat.** Di kolom angka yang masih punya minimal dua nilai, sel kosong yang memuat tinta seukuran huruf (bukan bintik atau garis) dibaca ulang dari potongan gambar. Kalau berhasil, sel ditandai sebagai hasil baca ulang; kalau tidak, sel kosong itu ditandai. Kini berlaku juga untuk tabel dua baris.
- **Nomor dari baca ulang harus cocok dengan urutan.** "231" di antara nomor 1 dan 3 adalah 2 ditambah awal kode di sebelahnya; hanya kasus persis itu yang dipotong menjadi 2. Bacaan lain yang tidak cocok dengan urutan tidak dipakai, dan selnya ditandai.
- **Tanda yang salah baca:**
  - "×" di antara angka ditulis "x" dengan spasi yang seragam.
  - "°" sesudah pecahan ditulis sebagai tanda inci (pecahan tidak pernah diikuti derajat).
  - Angka yang semua pemisahnya sama ("3.290.40") ditulis ulang mengikuti format angka lain di kolomnya, lalu ditandai. Kolom yang formatnya campur atau tidak jelas dibiarkan.
- **Kode berulang yang kehilangan satu digit** ("IMPA: 999001, IMPA no: 99001") kini juga ditandai. Sebelumnya hanya kode yang berbeda satu digit di posisi yang sama. Berlaku juga untuk PDF digital.

Hasil:
- **Matriks uji (4.752 sel):**
  - v2.30: 218 sel salah, 79 tanpa tanda, 9 baris hilang, 7 judul salah.
  - v2.31: 20 sel salah, 5 tanpa tanda, 0 baris hilang, 0 judul salah.
  - Pada 150–300 DPI, scan berwarna, miring, noise, fotokopi gelap, dan fotokopi pudar: 0 sel salah tanpa tanda.
  - Lima sel tanpa tanda yang tersisa semuanya tanda baca di deskripsi (koma terbaca titik), pada JPEG kualitas 30 dan 100 DPI.
- **Uji terpisah: 5 dokumen fiktif yang tidak dipakai saat menyetel (13.164 sel).** Isinya faktur bergaris Indonesia, PO tanpa garis, invoice berwarna, delivery note, dan invoice 7 halaman.
  - Baik di v2.30 maupun v2.31: 0 baris hilang dan 0 judul salah.
  - Sel salah tanpa tanda: 75 di v2.30, 65 di v2.31.
  - Dari 65 itu, 64 ada di kolom deskripsi: koma/titik tertukar, spasi hilang, "from" terbaca "trom". Satu sel angka ("-" terbaca "+") ada di scan 100 DPI.
  - Pada 150–300 DPI: 7 sel tanpa tanda dari 9.873 sel, semuanya tanda baca/spasi di deskripsi.
- **414 berkas uji lama.** Semua perubahan isi adalah perbaikan:
  - "×" menjadi "x" di 38 berkas scan; PDF sumbernya memang mencetak "x".
  - Judul "Item description" yang dulu terbelah jadi dua kolom kembali menjadi satu kolom di 2 berkas, dan tanda "posisi baris tidak pasti" di kedua berkas itu (5 per berkas) hilang karena isinya kini benar.
  - 3 tanda baru untuk nomor Line yang memang tidak terbaca; sebelumnya sel itu kosong tanpa tanda.
  - Benchmark dan 5 dokumen asli identik dengan v2.30.
- **Tes:** pytest 762 lulus (13 tes baru; 3 gagal yang sama karena unduhan model tidak tersedia di mesin uji). Tes frontend 102 lulus.
- `_CACHE_VERSION` 39. Cache OCR tidak berubah.

Batas: tanda baca, spasi, dan huruf di dalam deskripsi panjang tidak bisa dicek otomatis. Pada scan di bawah 150 DPI, scan buram, atau JPEG yang sangat terkompresi, kesalahan seperti ini bisa lolos tanpa tanda. Angka (Qty, harga, jumlah) tetap dicek silang lewat qty × harga, dan kode yang tertulis dua kali dicek satu sama lain.

### v2.31.1 (2026-12-10): langkah perapian tabel tidak lagi menggagalkan halaman
Satu halaman scan di komputer pengguna berstatus "OCR gagal" setelah v2.31, padahal berkas yang sama terbaca normal di mesin uji: Python 3.11 dan versi library sama dengan image Docker, OCR dari nol, lewat endpoint web, dan 80 kali dengan kotak OCR digeser atau sebagian dihilangkan. Penyebabnya belum diketahui karena pengecualian di halaman OCR tidak dicatat di log server.
- Setiap langkah perapian sesudah tabel terbentuk (v2.27–v2.31: pemisahan kolom, perbaikan stempel, perbaikan scan, baca ulang sel kosong, cek silang) kini dijalankan terpisah. Kalau satu langkah error, langkah itu dilewati dan dicatat di log serta `skipped_refinements`, lalu tabel tetap tampil.
- Heuristik geometri baru v2.31 (baris tanpa nomor, nomor menempel kode, batas kolom yang ditembus teks, pemisahan judul di celah terlebar, baris data di bawah judul) kembali ke perilaku lama kalau menemui data yang tidak terduga.
- Halaman yang tetap gagal kini mencatat traceback lengkap di `docker compose logs backend`, dan pesan di layar menyertakan jenis error.

### v2.31.2 (2026-12-10): item yang muncul dua kali sebagai "judul grup"
Laporan pengguna, contoh fotokopi gelap: di bawah item 1 muncul baris tebal "31000000012) PAIL GALVANISED 12LTR, Ordered from catalog …", yaitu item 1 yang ditampilkan lagi sebagai judul grup (parent item).

Penyebabnya:
1. Nomor 1 dan kode item 1 terbaca menempel menjadi satu kata, sehingga sel Code item 1 masih kosong saat sistem mencari judul grup. Kolom kode baru dipisah belakangan (v2.31).
2. Pencarian judul grup mengambil kode atau label di atas anak pertama yang tidak dipunyai baris mana pun. Akibatnya item 1 sendiri terpilih sebagai judul grup.
3. Varian tanpa kode (miring −3°, pudar, berwarna) gagal lewat jalur cadangan dengan penyebab yang sama. Di jalur ini deskripsi item 1 beserta baris "Ordered from catalog IMPA:" dianggap label grup dengan detailnya.

Alat uji sebelumnya hanya membandingkan sel data, jadi baris tampilan tambahan tidak terhitung. Penilai stress test kini meniru tampilan: baris konteks, judul grup, dan teks lanjutan yang digabung ke sel. Uji A/B juga kini menyimpan judul grup dan status tiap halaman.

Aturan baru:
- **Baris item bukan judul grup.** Baris yang sudah menjadi baris item tabel (punya minimal dua angka seperti Qty, harga, atau jumlah) tidak bisa menjadi judul grup. Ini juga berlaku untuk baris di halaman yang punya dua angka atau lebih di kanan labelnya. Aturan dipakai di ketiga jalur pencarian judul grup.
- **Pemeriksaan akhir di backend.** Judul grup yang kodenya sama dengan kode di kolom kode sebuah baris, atau yang labelnya adalah awal teks sebuah baris, dihapus setelah semua perapian selesai. Ini juga berlaku untuk baris konteks `parent_item_heading`.
- **Pemeriksaan di tampilan.** Frontend tidak menampilkan judul grup seperti itu, termasuk pada hasil lama yang tersimpan di Riwayat.

Hasil:
- **Stress test 84 scan:** baris tampilan palsu turun dari 4 menjadi 0. Angka lain tidak berubah: 20 sel salah, 5 tanpa tanda, 0 baris hilang.
- **Uji terpisah 60 scan:** 0 baris palsu, tidak ada perubahan.
- **414 berkas uji:** isi, tanda, baris konteks, judul grup, dan status halaman identik dengan v2.31.1. Ketujuh judul grup asli (antara lain quotation bersub-bagian dan delivery note multiline) tetap ada.
- **Tes:** pytest 765 lulus; 3 gagal yang sama seperti sebelumnya karena unduhan model tidak tersedia di mesin uji. Tes frontend 103 lulus.

## Audit kesiapan serah terima ke tim IT (v2.32, 2026-12-10)
Permintaan pengguna: proyek siap diserahkan ke tim IT dan dipakai tanpa gagal. Setiap jalur yang bisa membuat proses gagal diuji: 28 berkas fiktif yang sengaja dibuat aneh lewat API HTTP sungguhan, dokumen panjang, 6 upload bersamaan, backend yang dimatikan paksa di tengah job, Chrome di atas build produksi, dan Nginx dengan `nginx.conf` proyek. Bukti lengkap dan batasannya ada di [AUDIT_SERAH_TERIMA_v2.32.md](AUDIT_SERAH_TERIMA_v2.32.md).

Temuan dan aturan baru:
- **Batas piksel render.** Halaman 14.400 pt dirender untuk deteksi stempel pada 900 megapiksel; backend memakai 6 GB lalu dimatikan sistem. Setiap render kini dibatasi: 36 MP untuk OCR dan potongan sel, 12 MP untuk deteksi stempel (`backend/engine/render_budget.py`). Resolusi hanya turun untuk halaman di atas batas itu, jadi A4 sampai A0 tidak berubah.
- **Halaman kosong bukan kegagalan.** Kalau OCR tidak menemukan teks sama sekali, gambar halaman diperiksa: tinta kurang dari 0,05 % piksel berarti halaman kosong (status `blank_page`). Halaman yang ada tintanya tetap `ocr_failed`, dengan pesan apa yang harus dilakukan. Di PDF yang diperbaiki otomatis (rusak), halaman scan yang tampak kosong dilaporkan sebagai tidak terbaca karena file rusak, karena gambarnya terpotong.
- **Halaman terputar.** Halaman scan tanpa tabel yang kotak teksnya kebanyakan tegak (minimal 6, dan lebih dari 3 kali jumlah kotak mendatar) berstatus `rotated_page`, dihitung gagal, dengan pesan untuk memutar halaman di PDF. Pemutaran otomatis tidak dipakai karena memindahkan koordinat sorotan dan posisi baris.
- **PDF rusak.** `document_repaired` dan `document_warnings` diisi kalau MuPDF harus memperbaiki file. Frontend menampilkan peringatan merah. Di Single PDF, tabel tetap ditampilkan walau pratinjau PDF.js gagal membuka file, dan kegagalan pratinjau halaman scan tidak lagi menggagalkan seluruh analisis. Di Multi-document kartu file seperti itu gagal dengan pesan berbahasa Indonesia (rusak/terpotong atau berpassword).
- **Strategi deteksi yang error dilewati.** Kalau satu strategi deteksi tabel (kandidat native, geometri, grid raster OCR, baris OCR, konteks parent, stempel) melempar error, strategi itu diganti hasil kosong, halaman diproses ulang tanpanya, dan namanya dicatat di `skipped_strategies`. Error di luar daftar strategi tetap dilempar. Halaman digital yang error menjadi `detection_error` tanpa menghentikan halaman lain. Langkah tingkat dokumen (tabel lanjutan, judul lanjutan, bukti nilai antarhalaman) dijalankan terpisah.
- **OCR dicoba ulang sekali** (persiapan dan inferensi) sebelum halaman dinyatakan gagal.
- **Ekspor tanpa rumus.** Sel XLSX bertipe rumus diubah menjadi teks sebelum disimpan. CSV dan salinan clipboard memberi awalan `'` pada nilai yang diawali `=`, `+`, `-`, `@`, tab, atau CR, kecuali angka biasa seperti "-5" atau "+2,5%". Angka dengan lebih dari 15 digit signifikan tetap teks. Salinan HTML memberi format teks (`mso-number-format:'\@'`) untuk kode berawalan nol, angka panjang, dan nilai yang mirip tanggal.
- **Job yang terputus karena restart.** Saat start, backend sudah menandai job yang belum selesai sebagai `failed`/`interrupted`. Endpoint hasil kini langsung menjawab HTTP 410 "Ekstraksi terhenti karena server dimulai ulang. Upload ulang dokumennya." Sebelumnya browser menunggu 60 detik lalu menampilkan "Hasil ekstraksi belum tersedia".
- **Gambar raksasa.** Gambar di atas batas Pillow (±179 MP) ditolak dengan pesan "Gambar terlalu besar", bukan "gambar rusak".
- **Keamanan.** Header Content-Security-Policy di ketiga blok header `nginx.conf`; PDF.js dibuka dengan `isEvalSupported: false` sehingga tidak butuh `unsafe-eval`. opentelemetry-api dinaikkan ke 1.45.2 (advisori ReDoS). `pip-audit` dan `npm audit`: 0 kerentanan.
- **Tes yang butuh PDF lokal** (`test_real_rapidocr_scan_pages_match_expected_physical_grid_counts`) kini dilewati kalau PDF-nya tidak ada, sama seperti dua tes lain di berkas itu, sehingga `pytest` di mesin IT tidak gagal karena berkas yang memang tidak ikut repo.

Hasil:
- **Akurasi tidak berubah.** Stress test 84 scan: 20 sel salah, 5 tanpa tanda, 0 baris hilang, 0 baris tampilan palsu. Uji terpisah 60 scan: 109 salah, 65 tanpa tanda, 0 baris hilang. Keduanya sama per baris dengan v2.31.2. 414 berkas uji: isi, tanda, baris konteks, judul grup, dan status halaman identik.
- **Ketahanan:** 28 berkas aneh selesai atau ditolak dengan pesan jelas. PDF digital 150 halaman 24 detik (puncak 0,55 GB); scan 30 halaman sekitar 60 detik (puncak 1,9 GB); 6 upload bersamaan selesai semua (puncak 2,4 GB); backend yang dimatikan paksa di tengah job memberi pesan upload ulang dan upload berikutnya normal.
- **Browser:** Chrome + Nginx asli + CSP, Single PDF, Multi-document, ekspor XLSX/CSV, dan Riwayat: 0 error konsol, 0 pelanggaran CSP.
- **Tes:** pytest 781 lulus, 0 gagal, 3 dilewati (PDF lokal). Tes frontend 106 lulus.
- `_CACHE_VERSION` 40 (status halaman baru dan `document_repaired`; juga membuang hasil cache v2.31 yang masih memuat judul grup ganda dari sebelum v2.31.2). Cache OCR tidak berubah.

## Baris bernomor tidak boleh digabung atau hilang (v2.33, 2026-12-14)
Pengguna menguji formulir lembur hasil scan (bukan dokumen audit): header dan kolom benar, tetapi baris hari libur yang berarsir ditumpuk ke baris di atasnya (Tgl "20 / 21 / 22", "27 / 28 / 29"), dan baris 13–15 di halaman pertama hilang. Masalah yang sama direproduksi dengan 10 replika fiktif (arsiran gelap dan terang, tanda tangan yang menembus garis baris, 150/200/300 DPI, miring) plus versi digitalnya: 20 dari 22 halaman salah di v2.32.

Penyebab dan aturan baru:
- **Baris yang hanya berisi nomornya** (deteksi geometri) dulu bukan awal baris karena "minimal satu kolom lain harus terisi", lalu nomornya ditempel ke baris di atas. Kini baris seperti itu menjadi baris sendiri bila (1) nomornya tepat nomor berikutnya (20 → 21, atau tanggal 31 → 1), (2) berjarak satu pitch baris (0,75–1,35) dari baris di atas dan minimal 0,75 pitch dari baris di bawah, dan (3) tidak ada teks lain di sampingnya. Aturan (3) menjaga nomor yang dicetak di tengah sel tinggi (di antara dua baris deskripsi), aturan (2) menjaga nomor yang tercetak bergeser setengah baris dari itemnya.
- **Baris dengan sedikit sel terisi** (grid ber-garis) dulu dibuang oleh ambang 45 % kolom terisi, yang dimaksudkan untuk footer dan blok legal. Kini baris yang nomornya melanjutkan penomoran tabel tetap menjadi baris (misalnya "16 | 08.43 | 18.58" di tabel 7 kolom, atau "3 | x | x | Izin Sakit"). Syaratnya, tabelnya sendiri bernomor baris demi baris (minimal 60 % baris yang lolos ambang punya nomor); tanpa itu, angka yang berdiri di baris sendiri pada grid yang bergeser tidak menggandakan tabel.
- **Baris kosong tercetak** (arsiran gelap yang nomornya tidak terbaca OCR) disimpan posisinya dan menjadi baris kosong hanya bila nomor di sekitarnya menyisakan tempat yang pas untuknya (20, [ ], [ ], 23). Nomor yang salah baca ("2" untuk 22, "28" dua kali) dihitung sebagai baris yang tidak terbaca dengan cara yang sama.
- **Garis baris tercetak menang atas baris teks.** Tanda tangan dan tulisan tangan yang menembus garis membuat pembagian baris dari baseline teks tampak lebih baik daripada garisnya, dan baris "18 / 19 / 20" menjadi satu. Pembagian dari baseline kini ditolak bila menyatukan nomor baris yang dipisahkan garis.
- **Batas tabel dan footer.** Baris kosong bernomor ikut dihitung untuk batas jarak 112 pt (dulu baris 14–15 di bawah dua baris kosong terputus dari tabel). Label yang menunggu nilai ("Jumlah Lembur :", "Total :") satu pitch di bawah baris terakhir tidak lagi menjadi isi baris terakhir. Baris data bernomor yang berisi kata ("3 x x Izin Sakit") tidak lagi dianggap header tabel baru, asalkan nomornya melanjutkan nomor di atasnya.
- **Skor kualitas** grid raster tidak menghitung baris yang dibuktikan oleh penomoran (kosong) sebagai tanda grid jarang, sehingga hasil grid yang lengkap tidak kalah dari hasil geometri yang menggabungkan baris.
- **Perbesar tabel.** Tombol "⤢ Perbesar" membuka tabel sebagai popup di separuh layar milik panelnya: digital di kiri, scan di kanan; di Multi-document sisi kartunya (kartu selebar layar: kanan). Pratinjau PDF halaman yang sama (panel pratinjau digital/scan, atau pratinjau kartu di Multi-document) ikut diangkat ke separuh lainnya: tabel scan di kanan dengan PDF scan di kiri, tabel digital di kiri dengan PDF digital di kanan. Pratinjau menyesuaikan lebar barunya (ResizeObserver di viewer PDF). Di layar di bawah 1100 px hanya tabelnya yang terbuka, hampir selebar layar. Toolbar pratinjau (Single PDF digital/scan dan kartu Multi-document) punya tombol Home / End ke halaman pertama / terakhir kelompoknya; tabel ikut pindah halaman. Panel pratinjau kini mengikuti tabelnya: begitu sebuah halaman ditampilkan dan PDF-nya terbuka, tulisan "Tidak ada halaman scan/digital" selalu disembunyikan, dan tulisan itu hanya muncul bila kelompoknya memang kosong (sebelumnya pratinjau scan bisa tertinggal kosong padahal tabelnya ada). Tempat panel ditahan placeholder agar halaman tidak bergeser. Tutup dengan ✕, "⤡ Kecilkan", atau Esc. Di layar di bawah 1100 px popup melebar hampir penuh.

Hasil: 22 halaman formulir lembur fiktif (20 scan + 2 digital) kini lengkap per baris, urut, tanpa nomor yang ditumpuk. Pada 3 halaman scan satu nomor di arsiran salah dibaca OCR (baris tetap di tempatnya, diberi tanda kuning). Stress test dan uji terpisah sama per baris dengan v2.32; 414 berkas uji lama identik kecuali 7 replika surat jalan fiktif yang kini memuat item terakhir bernomor (misalnya "38 | YELLOW BELL PEPPER FRESH") sebagai baris item, bukan konteks. pytest 790 lulus, tes frontend 106 lulus. `_CACHE_VERSION` 41.

## Tampilan kerja, keyboard, zoom, dan kolom Paraf (v2.34, 2026-12-15)
Permintaan pengguna: berpindah halaman dengan tombol keyboard (panah, Home, End) tanpa klik di layar; zoom yang tidak mentok dan bisa pindah ke bagian lain tanpa harus mengecilkan dulu, nyaman untuk touchpad maupun mouse; tampilan yang tidak membingungkan tim audit; dan kolom Paraf yang tidak lagi berisi huruf acak hasil OCR ("WM", "mw"). Mockup didiskusikan dan disetujui dulu, lalu rekomendasi disusun dari pola Adobe Acrobat (tombol standar), perilaku browser untuk pinch touchpad, batas kanvas PDF.js, dan pola layar verifikasi dokumen (klik nilai → sumbernya disorot; lompat ke tanda berikutnya).

Keputusan:
- **Tombol keyboard mengikuti Acrobat**: ← / → dan Page Up / Page Down pindah halaman, Home / End halaman pertama / terakhir, Ctrl+= / Ctrl+− zoom, Ctrl+0 pas lebar, N / Shift+N tanda kuning berikutnya / sebelumnya, spasi ditahan = kursor tangan. Tombol bekerja di *panel aktif* (preview + tabelnya; di Multi-document satu kartu), yaitu panel yang terakhir diklik, bergaris biru. Saat popup ⤢ Perbesar terbuka, panel popup itulah yang aktif. Tombol tidak bekerja saat mengetik (Cari, nomor halaman, sel yang sedang diubah) atau saat dialog terbuka (`frontend/src/js/workspace-keys.js`).
- **Zoom 25 %–800 %** dari "pas lebar" (100 %). Ctrl + scroll mouse dan pinch touchpad (browser mengirimnya sebagai wheel dengan ctrlKey) zoom di titik kursor; Safari memakai gesture event; layar sentuh dua jari. Saat gestur berjalan, gambar yang sudah ada diregangkan langsung lalu digambar ulang tajam 160 ms setelah gestur berhenti, di kanvas cadangan lalu ditukar sekaligus (tidak berkedip). Tarik dengan mouse menggeser; scroll dua jari menggeser seperti biasa. Kanvas dibatasi 4096 × 4096 piksel (batas bawaan PDF.js); di atas itu kepadatan piksel diturunkan dan diregangkan CSS, sehingga zoom 800 % pada halaman besar tidak menghabiskan memori browser. Halaman sekarang rata kiri bila lebih lebar dari panel (dulu `justify-content: center` memotong sisi kiri yang tidak bisa di-scroll). Pindah halaman mempertahankan zoom dan posisi horizontal, mulai dari atas halaman.
- **Klik baris tabel menyorot sumbernya** di pratinjau (kotak sel bila ada, kalau tidak kotak baris) tanpa mengubah zoom; pratinjau hanya bergeser bila sorotan di luar layar. Klik ganda tetap mengubah sel.
- **"N perlu dicek · Tanda berikutnya ↓"**: catatan kuning di atas tabel kini satu baris dengan tombol yang melompat ke sel bertanda berikutnya, dengan tombol keyboard N / Shift+N. (Dihapus lagi di v2.35 atas permintaan pengguna.)
- **Tampilan**: satu baris header (logo, mode, Panduan, Pilih dokumen); satu *bar dokumen* (nama, ukuran, status "Selesai · 4 hal (2 digital, 2 scan)", Ekspor dokumen, Ganti dokumen) yang menggantikan panel klasifikasi, chip nomor halaman dobel, legenda, dan progress bar yang tetap tampil setelah selesai (kini hanya saat berjalan). Panel preview: label Digital/Scan + halaman, toolbar satu baris (Home ← n/N → End · − % + Pas), status di bawah gambar. Tabel: Cari, Salin ▾ (semua tabel di halaman / baris terpilih), Ekspor ▾ (CSV / Excel / Excel baris terpilih), ⤢ Perbesar; baris tombol "Copy Baris Terpilih / Excel Baris Terpilih / Copy Semua" per tabel dihapus. Huruf dinaikkan ke 12–13 px (tabel 13 px dengan angka tabular); font IBM Plex Sans (OFL, dibundel di `frontend/public/assets/fonts`, tanpa CDN, sesuai CSP `font-src 'self'`). Warna hanya untuk arti: biru = digital / panel aktif, oranye = scan, kuning = perlu dicek. Menu tertutup saat klik di luar atau Esc; menu yang belum punya pilihan tampil nonaktif. Multi-document dan detail Riwayat memakai bagian yang sama.
- **Kolom Paraf / TTD / Tanda tangan / Signature berisi ✓ atau kosong** (`backend/engine/table_extraction/signature_cells.py`). Paraf tulisan tangan bukan teks; OCR menjadikannya huruf yang terlihat seperti data. Hanya kolom yang judulnya memang tanda tangan (juga "Paraf Atasan", "T.T.D."); "Diketahui oleh" / "Disetujui oleh" / "Signed by" tidak diubah karena bisa berisi nama. Ada tidaknya coretan diukur dari gambar halaman di dalam sel: pita tengah sel (33–67 % tinggi, 8 % dari sisi) dirender 150 DPI, piksel gelap (< 100) dihitung, lalu dibandingkan dengan sel kosong di baris yang sama. Sel bertanda bila kelebihannya ≥ 2 % pita + 3 × ragam sel kosong sebaris (deviasi absolut median, jadi satu coretan "Diketahui" tanpa teks tidak menaikkannya; minimal ragam binomial) dan ≥ 12 piksel. Pita tengah membuat paraf dari baris sebelah yang melewati garis tidak terhitung; pembanding sebaris membuat arsiran abu-abu dan noise scan tidak terhitung, dan baris berarsir gelap butuh kelebihan yang lebih besar. Teks OCR hanya dipakai sebagai bukti bila sel tidak punya geometri (OCR membaca huruf di arsiran). Bukti teks "OCR menemukan teks di sel" sengaja tidak dipakai: di arsiran gelap OCR juga menemukan teks. Bukti tinta untuk tabel digital tanpa kotak sel (tabel dari perataan teks) dicoba dari lajur kolom × baris teks, tetapi kotaknya terlalu longgar/sempit; tabel seperti itu tetap apa adanya. Bacaan OCR asli disimpan di `signature_cell_text` dan tampil sebagai tooltip; tanda kuning OCR untuk sel itu (confidence rendah, teks tak tertempatkan) dihapus karena menggambarkan coretannya, tanda lain di baris yang sama tetap. Di halaman digital teks ketikan selalu dipertahankan; sel kosong dengan coretan gambar mendapat ✓ bila tabelnya punya geometri sel. Dikalibrasi pada 10 replika formulir lembur fiktif (arsiran 0,55 dan 0,7–0,78, paraf menembus garis 5–9 pt, 150–300 DPI, miring): 350 dari 350 sel Paraf benar (tanda tangan → ✓, hari libur berarsir, "Izin Sakit", dan baris kosong → kosong); sel bertanda tangan minimal 1,6× ambang, sel kosong maksimal 0,64× ambang.

Hasil: stress test (84 berkas) dan uji terpisah (60 berkas) sama per baris dengan v2.33; 414 berkas uji lama (korpus, replika, matriks, benchmark, 5 dokumen asli) identik, karena tidak ada yang berkolom tanda tangan. Formulir lembur fiktif: 350 dari 350 sel Paraf benar, dan tanda kuning halaman scan turun dari 17 ke 13 (halaman 3) karena tanda OCR pada coretan paraf hilang. Uji browser (Chrome, nginx produksi): semua tombol keyboard, zoom 25 %–800 % (kanvas tetap ≤ 4096 × 4096 piksel), tarik untuk menggeser, klik baris → sorotan tanpa ubah zoom, N / Shift+N, menu Salin/Ekspor baris terpilih (isi clipboard dicek), popup ⤢ dengan keyboard, Multi-document, Riwayat; 0 error console. pytest 797 lulus, tes frontend 108 lulus. `_CACHE_VERSION` 42.

## Revisi setelah dicoba pengguna (v2.35, 2026-12-15)
Masukan pengguna setelah memakai v2.34 pada formulir lembur asli: (1) fitur "Tanda berikutnya" tidak diinginkan; (2) dokumen yang dibuka dari Riwayat harus tampil seperti saat diekstrak, bukan dalam kartu bergaya Multi-document; (3) perataan tabel "tidak berirama": di kolom Pulang, "19.28" rata kanan tetapi "18:59" rata kiri, dan judul kolom rata kiri di atas angka yang rata kanan; (4) tidak mau tampilan yang terasa dibuat-buat.

Keputusan:
- **"Tanda berikutnya" dihapus seluruhnya**: tombolnya, tombol keyboard N / Shift+N, penghitung, dan gaya sorotannya. Catatan kuning tinggal "13 sel perlu dicek" dengan *Rincian*; penjelasan cara membacanya pindah ke tooltip. Garis aksen kiri pada catatan itu juga dihapus. Klik baris tabel untuk menyorot sumber di PDF tetap ada.
- **Perataan diputuskan per kolom, bukan per sel** (`numericColumnIndexes`). Kolom rata kanan bila ≥ 60 % sel terisinya angka, jam ("18:59", "19.28"), atau tanggal; selain itu rata kiri. Judul kolom ikut perataan kolomnya. Kolom tanda tangan (✓) rata tengah, judulnya juga. Dulu tiap sel memutuskan sendiri dengan pola angka, sehingga jam bertitik dua dan sel teks di kolom angka keluar barisan.
- **Riwayat membuka hasil di layar asalnya.** Dokumen dari Single PDF atau Digital / Scan (keduanya disimpan sebagai `source: "single"`) dibuka di layar Single PDF dengan hasil tersimpan: tidak ada unggah atau ekstraksi ulang, bar dokumen menulis "dari Riwayat, diekstrak 16.16", dan koreksi sel tetap tersimpan ke entri riwayat yang sama. Dokumen dari Multi-document tetap dibuka sebagai kartu, seperti asalnya. Sebelum entri riwayat dilepas (dokumen lain dibuka, atau pindah mode), koreksi yang masih menunggu disimpan dulu.
- **Pratinjau tidak lagi bergeser ke samping pada 100 %**: ruang scrollbar dicadangkan (`scrollbar-gutter: stable`), jadi lebar "pas" tidak berubah saat scrollbar muncul di Windows.

Hasil: tes frontend 110 lulus (tambah: perataan per kolom, kolom jam + judulnya satu sisi, tidak ada tombol "Tanda berikutnya"). Uji browser: setiap kolom di kedua tabel memakai satu perataan, N tidak melakukan apa-apa, dokumen Single dari Riwayat terbuka di Single PDF tanpa permintaan ekstraksi ke server dan dengan koreksi tetap ada, keyboard tetap bekerja, dokumen Multi dari Riwayat tetap kartu; 0 error console. Backend tidak berubah.

## Saran penggantian dari isi dokumen sendiri (v2.36, 2026-12-15)
Permintaan pengguna: fitur "Saran penggantian" kurang efektif; buat supaya benar-benar terpakai. Fitur lama diukur dulu sebelum diubah. Pada uji terpisah (scan replika dengan teks asli digital sebagai kunci), OCR salah pada 129–134 token. Fitur lama memberi 16 saran: 0 benar, 9 salah (misalnya GALV → GALVO, ELEC → ELECT), 7 tidak jelas. Penyebabnya: saran berasal dari kamus umum (Hunspell/SymSpell), sehingga singkatan dan kode dagang dianggap salah eja, sementara salah baca yang paling sering justru tidak tersentuh (koma ↔ titik 60 kali, "trom" untuk "from" 13 kali, "MPA" untuk "IMPA"). Panelnya juga berupa kartu panjang di bawah setiap tabel, terpisah dari sel yang dimaksud.

Rujukan: koreksi OCR dari teks yang berulang di dokumen/korpus yang sama (Dong & Smith 2018; arXiv 2508.14557), verifikasi berkelompok ABBYY FlexiCapture (satu keputusan untuk banyak kemunculan yang sama), dan pola *cleanup suggestions* Google Sheets (saran di samping data, sel yang terkena disorot saat kursor di atas saran).

Keputusan:
- **Saran hanya dari teks yang berulang di dokumen yang sama** (`frontend/src/js/document-suggestions.js`, dihitung di browser). Semua tabel dengan judul kolom yang sama dikelompokkan, termasuk tabel bersambung di halaman lain. Untuk setiap kata, yang dihitung adalah apa yang tertulis di antara dua kata tetangga yang sama ("Ordered _ catalog"), tanpa membedakan huruf besar/kecil. Saran dibuat bila: penggantinya muncul ≥ 3 kali di posisi itu, ≥ 80 % dari semua yang tertulis di sana, kata aslinya paling banyak sekali (atau 10 %), dan bentuknya masuk akal sebagai salah baca. Kata: beda 1 huruf (≤ 5 huruf) atau 2 huruf, paling banyak 25 % panjangnya, dan pengganti minimal 4 huruf (kode pendek seperti PC/PK, EA dianggap kata berbeda). Tanda baca hanya ditukar dalam keluarganya (, . ; : atau tanda kutip). Sel yang hanya berisi satu kata (satuan, status, nama) tidak disarankan, karena nilai lain di kolom itu tidak menunjukkan ejaannya. Kolom tanda tangan dilewati.
- **Angka tidak pernah disarankan.** Selisih angka bisa jadi temuan audit (jumlah tidak cocok, harga beda), jadi tetap jadi tanda kuning untuk dicek manual.
- **Hanya halaman scan yang dikoreksi.** Halaman digital tetap dihitung sebagai bukti, tetapi teksnya tidak pernah diubah karena itulah yang ditulis vendor.
- **Saran kamus umum dihapus dari tampilan.** Endpoint `/api/documents/corrections/suggest` tetap ada di backend untuk kompatibilitas, tetapi tidak dipanggil lagi. `document-word-frequency.js` dan klien API-nya dihapus.
- **Tampilan** (`frontend/src/js/suggestion-panel.js`): tombol **Saran (n)** di toolbar tabel scan (Single PDF) dan di setiap kartu Multi-document, hanya muncul bila ada saran. Daftarnya dikelompokkan ("trom → from · 8 sel · hal. 1–6"), dengan alasan satu kalimat ('Di kolom DESCRIPTION, "Ordered from catalog" tertulis 121 kali.'), lalu *Lihat* (buka sel berikutnya, sorot sumbernya di PDF), *Ganti semua*, *Abaikan*. Tanda baca ditulis dengan nama ("titik → koma"). Kata yang disarankan bergaris bawah ungu titik-titik di sel (tanda baca diberi latar). Klik kata itu membuka kotak kecil berisi *Ganti* (sel ini), *Ganti semua (n)*, *Abaikan*; Esc menutup, panah berpindah antartombol tanpa membalik halaman. Kursor di atas satu saran menyorot kata-kata itu di tabel. Ungu tidak dipakai untuk arti lain.
- **Jejak perubahan**: penggantian lewat `applyOcrCorrectionSuggestion`, sehingga teks sumber, posisi, dan `basis` ("document" atau "learned") tercatat di `manual_ocr_corrections`. Saran yang diabaikan disimpan per sel di `manual_ignored_ocr_corrections`. Keduanya ikut ke ekspor dan ke Riwayat (dicek setelah reload).
- **Diingat untuk dokumen berikutnya.** Penggantian kata yang disetujui disimpan di browser (IndexedDB yang sama dengan sebelumnya) bersama nama kolomnya. Di dokumen berikutnya kata yang sama di kolom yang sama disarankan walau dokumennya terlalu pendek untuk punya cukup pengulangan, dengan alasan "Kamu pernah menyetujui penggantian ini di kolom …". Saran ini tidak muncul bila dokumen itu sendiri memakai ejaan aslinya ≥ 3 kali dan lebih sering daripada penggantinya.
- **Perbaikan yang ditemukan saat uji**: sorotan sumber di pratinjau Multi-document mendarat di tempat yang salah pada kartu karena wadah pratinjaunya tidak `position: relative`; sudah diperbaiki.

Hasil: uji terpisah 38 saran, 38 benar, 0 salah (". → ," 19, trom → from 13, rom → from 2, MPA → IMPA 2, fram → from 1, catalag → catalog 1). Stress test 1 dari 1 benar. 414 dokumen A/B: 5 saran, semuanya benar bila dibandingkan dengan versi digitalnya (GARLIO → GARLIC, DREAST → BREAST, DRASS → BRASS, DASS → BASS, RECIVED → RECEIVED), 0 di dokumen digital dan 5 dokumen asli. Simulasi ingatan (semua saran uji terpisah disetujui, lalu dijalankan ulang di semua set): tidak ada saran salah yang bertambah. Batasnya: kesalahan yang hanya muncul sekali di teks unik ("Oranige") tidak disarankan karena tidak ada pembandingnya, dan angka di formulir tulisan tangan tidak dikoreksi. Tes frontend 122 lulus. Uji browser (Chrome, nginx produksi, scan 7 halaman): Saran 6 untuk 15 sel, sorotan saat kursor di atas saran, Lihat berpindah halaman dan menyorot sumber, kotak di sel (Esc, panah), Ganti, Ganti semua, Abaikan, hasil tetap ada setelah reload dan dibuka dari Riwayat tanpa ekstraksi ulang, popup ⤢ ikut membawa daftar saran, Multi-document; 0 error console. Backend tidak berubah.

## Audit rilis: header yang hilang, terbelah, atau bercampur (v2.37, 2026-12-16)
Pertanyaan pengguna: apakah sudah dipastikan kolom header tidak akan tiba-tiba hilang, terbelah, atau bercampur lagi. Uji lama (stress 84 scan, uji terpisah 60 scan, 414 berkas A/B) memakai tata letak yang sudah dikenal dan, untuk scan, versi digital dokumen yang sama sebagai kunci, sehingga kesalahan pada PDF digital tidak terlihat. Audit ini memakai **16 tata letak fiktif baru** yang belum pernah dilihat mesin (`tools/header_audit/`), masing-masing dengan kunci jawaban dari data yang digambar: header dua dan tiga baris, judul bertingkat, header gelap bertulisan putih dengan baris zebra, kolom berjudul "#", "Tax %" di atas angka rata kanan, surat jalan tanpa garis, tabel bersambung tanpa header ulang, dua tabel di satu halaman, formulir hadir dengan baris akhir pekan berarsir dan kolom Paraf, dan lainnya. Tiap tata letak diuji sebagai PDF digital dan lima scan (200 DPI, 100 DPI, miring 3°, JPEG berat, tinta pudar), ditambah miring 1°, 1,5° dan 2° untuk lima tata letak yang paling peka.

Temuan (v2.36), semuanya tanpa tanda kuning kecuali disebut:
- **Kolom "#" hilang.** Label simbol hanya diterima bila celah ke label sebelahnya ≥ tinggi kotak teks; pada PDF digital kotak itu ikut jarak baris, sehingga celah 11,6 pt di bawah kotak 11,7 pt ditolak. Nomor baris menempel ke kolom sebelahnya ("1 PN-2951") dan semua kolom bergeser satu. Pada tabel zebra berheader gelap, karena jangkar baris hilang, baris 9–10 tergabung dan baris 11–16 hilang.
- **"Tax %" terbelah menjadi "Tax" dan "%".** Pemecah judul memakai posisi awal angka di bawahnya; angka rata kanan "0" dan "11" mulai di tempat yang kebetulan sejajar dengan "Tax" dan "%". Kolom kosong "Tax" muncul dan nilai Tax, Net, Amount bergeser satu kolom.
- **Surat jalan tanpa garis:** baris barang pertama ("1. | Tali tambang ... | 10 Rol") dibaca sebagai baris kedua header karena hanya punya satu angka, sehingga judul menjadi "Nama Barang (Tali tambang nylon 12 mm)". "Banyaknya" (tengah, di atas angka rata kanan) tidak dipasangkan ke jalur angkanya, sehingga Banyaknya dan Satuan menjadi satu kolom ("10 Rol").
- **Judul bertingkat tanpa garis** ("Quantity" di atas "Order | Deliv."): sub-label di baris bawah tidak menjadi judul kolom.
- **Kolom Paraf pada scan miring 1–3°:** kotak sel dari OCR datar, sedangkan garis tabel ikut miring. Di ujung kanan tabel lebar, kotak bisa bergeser lebih dari satu baris dari sel yang dimaksud: garis baris masuk ke pita tengah dan terbaca sebagai paraf (P11: 10–14 dari 21 sel kosong menjadi ✓), dan paraf asli bisa terhitung untuk baris sebelahnya (replika formulir lembur bertanda tangan yang dimiringkan lagi 1°/2,5°/−2°: 242 dari 374 sel benar).

Keputusan:
- **Label simbol** (`_is_stacked_unit_column_label`, `ocr_geometry.py`): celah minimal 0,6 tinggi kotak (spasi kata sekitar seperempatnya), bukti tetap wajib (judul bertumpuk atau angka di bawah simbol). Nomor baris yang tergabung dengan teks di sebelahnya ("1 Shackle ...") dihitung dari kotak katanya sendiri.
- **Simbol satuan tidak dipotong dari labelnya**: di pemecah judul (`_split_header_runs_by_observed_lanes`), kelompok yang isinya hanya simbol (%, ‰, °, #, №) dan berjarak kurang dari 0,6 tinggi kotak dari kata sebelumnya digabung lagi. Celah kata saja tidak dipakai sebagai syarat, karena label yang memang bersentuhan ("Invoice Qty" yang menempel ke "Unit") tetap dua kolom.
- **Label di tengah atas angka rata kanan**: setiap jalur data mencatat rentang nilainya (awal sampai akhir). Kata judul yang tidak dekat awal jalur mana pun dipasangkan ke satu-satunya jalur ringkas (≤ 60 pt) yang setengah rentangnya ia tutupi. Jalur teks lebar tidak punya rentang.
- **Baris bernomor adalah baris data** (`_reads_as_data_row`): baris yang diawali nomor ("1.", "(1)") dan baris berikutnya di posisi yang sama diawali nomor berikutnya tidak pernah ditempel ke judul kolom.
- **Sub-label bertingkat** (`_grouped_sub_label_runs`): label di baris tepat di bawah header (3–15 pt), di celah antara label header (tidak bertumpuk dengan label mana pun, minimal 4 pt), seluruhnya label (huruf, ≤ 24 karakter, bukan angka), 2–6 buah, menjadi judul kolom. Label grup tepat di atasnya yang menaungi ≥ 2 sub-label menjadi awalannya ("Quantity Order"). Pada tabel bergaris, PyMuPDF sudah memberi pasangan induk/anak ("Quantity / Order").
- **Paraf mengikuti garis tabel** (`signature_cells.py`): di setiap lajur kolom dicari garis baris yang miring (±4,5°, cakupan ≥ 75 % lebar lajur, tipis: bersih di atas atau di bawahnya, sehingga isi arsiran bukan garis; ambang abu < 175 karena garis scan lebih pucat dari tinta). Kemiringan dibaca dari lajur yang lebih lebar; garis di lajur Paraf harus searah dan bertemu garis di sel pertama baris itu (coretan pena tidak sampai ke kolom Tgl). Posisi baris di sel pertama (yang dekat teks OCR) diteruskan sepanjang kemiringan ke sel Paraf, lalu pita tengah sepertiga diukur di antara dua garis yang mengapitnya. Tanpa garis (tabel polos), cara lama dipakai. Area render diberi ruang 8 % lebar tabel di atas dan bawah.
- **Pembuat dokumen uji ikut repo** (`tools/header_audit/`): `make_layouts.py` membuat 16 tata letak × 6 kondisi beserta kunci jawaban, `audit.py` menjalankan ekstraksi dan menghitung header yang salah, sel yang salah, sel salah tanpa tanda kuning, serta baris hilang/lebih. Folder keluarannya di-ignore git.
- `_CACHE_VERSION` 43.

Hasil (111 dokumen tata letak baru, 117 tabel, 13.269 sel; v2.36 → v2.37): sel salah 799 → 279; salah tanpa tanda kuning 641 → 152; baris hilang atau berlebih 36 → 0; tabel dengan header salah 18 → 7. PDF digital 269 → 0 sel salah (semuanya dulu tanpa tanda), scan 200 DPI 39 → 0, miring 1° 77 → 0, JPEG berat 29 → 0 tanpa tanda. Kolom Paraf: formulir P11 di semua kondisi 0 salah; replika formulir lembur bertanda tangan yang dimiringkan lagi 1°/2,5°/−2° 242 → 367 dari 374 sel benar; 10 replika lurus tetap 312 dari 314 (2 sel yang sama seperti v2.36). Regresi: stress 84 scan, uji terpisah 60 scan, dan 414 berkas A/B identik dengan v2.36 (isi, tanda, judul grup, konteks, status halaman). pytest 806 lulus (9 tes baru: `test_header_audit_v2_37.py`, `test_signature_skew_v2_37.py`; 8 di antaranya gagal pada kode v2.36), node 122. Laporan lengkap: [AUDIT_RILIS_v2.37.md](AUDIT_RILIS_v2.37.md).

Batasan yang tersisa: tabel tanpa garis kolom yang di-scan miring 2–3° masih bisa menggabungkan kolom tanpa tanda kuning (131 dari 152 sel tanpa tanda yang tersisa ada di kondisi 3°). Judul bertingkat pada scan pudar atau miring 3° bisa memunculkan label grup sebagai kolom kosong tersendiri; nilainya tetap di bawah judul yang benar dan barisnya ditandai. Kolom kosong tanpa judul pada scan resolusi rendah (7 tabel) belum dibuang, karena membuangnya harus menggeser banyak struktur per kolom sekaligus.

## Persiapan serah terima ke IT (v2.37.1, 2026-12-16)
Sebelum dinyatakan final, repo diuji seperti yang akan diterima tim IT: commit terakhir di GitHub ditambah isi zip, hanya file yang ikut Git (clone bersih), bukan folder kerja di laptop.

Temuan:
- **Clone bersih tidak bisa di-build.** `Dockerfile` menyalin `tools/fetch_ocr_models.py`, tetapi `.gitignore` mengabaikan seluruh `tools/*` kecuali beberapa folder, sehingga file itu tidak pernah ada di GitHub. Laptop pengembang aman karena file datang dari zip; server yang meng-clone repo gagal di langkah `COPY`.
- **Alat audit header v2.37 juga ter-ignore** (`tools/header_audit/`), padahal dokumen serah terima menyuruh IT menjalankannya.
- Tanpa model PP-OCRv6 lokal, 3 tes scan mencoba mengunduh model lama dari internet dan gagal di jaringan tertutup; dengan `python tools/fetch_ocr_models.py` lebih dulu, clone bersih lulus 806 tes.
- Log container Docker tidak dibatasi ukurannya, sehingga server yang jalan berbulan-bulan bisa kehabisan disk.

Keputusan:
- `.gitignore`: pengecualian `!/tools/fetch_ocr_models.py` dan `!/tools/header_audit/` (folder `out/`-nya tetap di-ignore).
- `docker-compose.yml`: log tiap container diputar 5 × 10 MB. `nginx.conf`: `server_tokens off`.
- Versi yang berjalan terlihat di `/api/health` (`"version": "2.37.1"`, sama dengan `package.json` dan tag Git `v2.37.1`).
- `DEPLOYMENT.md`: langkah verifikasi memasang model OCR sebelum tes; daftar serah terima menunjuk ke kedua laporan audit, tag rilis, uji penerimaan dengan dokumen kantor, dan batasan yang diketahui.

Dokumentasi juga dirapikan sebelum diserahkan:
- `DEPLOYMENT.md` ditulis dalam bahasa Indonesia seperti dokumen lain, karena pembacanya tim IT kantor.
- `docs/architecture.md` disesuaikan dengan kode saat ini: alur job di latar belakang, daftar modul yang benar-benar ada, dan dua endpoint lama (`/documents/compare`, `/documents/corrections/suggest`) yang tidak lagi dipanggil tampilan.
- Tabel fitur di README tidak lagi berisi riwayat perbaikan per versi (riwayat itu ada di file ini). Catatan "jangan menjalankan pytest dari root" dihapus karena `pytest.ini` sudah membatasi tes ke folder `tests`.
- `AUDIT_RILIS_v2.37.md` tidak lagi menyebut audit header bisa dijalankan di dalam container, karena folder `tools/` memang tidak masuk image.
- Panduan pengguna dan panduan di aplikasi dirapikan bahasanya tanpa mengubah isi. File ini diurutkan dari versi terlama sampai terbaru.

Mesin ekstraksi tidak berubah dari v2.37 (`_CACHE_VERSION` tetap 43). Clone bersih: pytest 806 lulus, node 122, `npm ci` + build lulus, audit dependensi Python dan npm tanpa kerentanan.

## Ubah susunan tabel, Pilih area tabel, dan daftar item bernomor (v2.38.0, 2026-12-23)
Masukan tim audit setelah memakai v2.37:
- Satu penawaran harga hasil scan yang dulu terbaca sekarang menampilkan "Tidak ada tabel terdeteksi".
- Sesekali satu halaman dari dokumen beberapa halaman masih salah: kolom tidak terdeteksi atau tergabung.
- Minta fitur menambah dan menghapus kolom atau baris, merapikan kolom yang tergabung, dan menambah header, karena hasil ekstraksi tidak akan pernah sempurna di semua dokumen.
- Bertanya apakah bisa ada tombol "perbaiki otomatis".

Penyebab tabel yang hilang: daftar itemnya tidak berheader dan setiap baris diawali nomor urut ("1", "2") di kiri deskripsi. Strategi lajur angka berulang menghitung nomor itu sebagai lajur angka di kiri deskripsi, sehingga semua baris ditolak. Sebelumnya tabel ini lolos karena OCR lama tidak bisa membaca nomor yang tertutup tanda centang; PP-OCRv6 bisa membacanya, dan justru itu yang membuat barisnya ditolak. Masalah yang sama ada di v2.27 sampai v2.37.1. Pada PDF digital ditemukan juga kandidat tabel dari strategi teks PyMuPDF yang garis kolomnya memotong kata di kop surat, sehingga isi selnya potongan kata.

Keputusan mesin ekstraksi:
- Nomor urut di depan deskripsi tidak lagi dihitung sebagai lajur angka. Kalau setidaknya separuh baris bernomor dan posisinya sejajar (selisih paling banyak 14 pt), nomor itu menjadi kolom sendiri.
- Kandidat tabel strategi teks ditolak kalau garis kolomnya memotong kata (3 kata atau lebih, atau 2 kata yang mencakup paling sedikit 10% kata di area tabel).
- Header yang hanya terisi sebagian (misalnya hanya "HS code" di kolom terakhir) dulu tergambar mulai dari kolom pertama. Sekarang setiap judul tampil di kolom aslinya, dan sel header yang kosong bisa diisi dengan klik dua kali.

Tombol "perbaiki otomatis" tidak dibuat. Aplikasi tidak tahu isi yang benar, jadi perbaikan buta bisa merusak tabel yang sudah benar dan menyembunyikan salah baca yang seharusnya dicek. Sebagai gantinya ada dua alat yang hasilnya selalu terlihat dan bisa dibatalkan:
- **Ubah susunan tabel** lewat menu klik kanan (atau tombol ⋯ di pojok sel): sisip/hapus baris dan kolom, jadikan baris sebagai header atau sebaliknya, tambah baris header, pisahkan isi kolom (di spasi pertama, spasi terakhir, atau antara angka dan huruf, dengan contoh sebelum diterapkan), gabung dengan kolom kanan, geser sel ke kanan/kiri, pisahkan baris, dan gabung dengan baris di atas. Setiap tabel punya riwayat Urungkan/Ulangi sampai 40 langkah dan menyimpan hasil aslinya untuk *Kembalikan ke hasil asli*. Setiap operasi ikut menggeser data pendamping tabel: koordinat sumber sel dan baris, tanda kuning dan alasannya, koreksi OCR, header bertingkat, dan kolom Paraf. Dengan begitu klik baris tetap menyorot tempat yang benar di PDF dan tanda kuning tetap menempel di sel yang benar. Penggantian dari Saran juga bisa diurungkan dengan cara yang sama. Sheet "Catatan edit" di Excel tidak dibuat atas permintaan pengguna; sel yang diubah cukup ditandai segitiga biru di tampilan.
- **Pilih area tabel**: pengguna menarik kotak di sekeliling tabel pada pratinjau, menggeser garis kolom, lalu mengambil tabelnya. Hasil halaman sekarang membawa `ocr_words` (kata hasil OCR beserta posisinya di halaman seperti yang tampil di pratinjau, dengan kemiringan dan koreksi perspektif dikembalikan). Halaman digital memakai teks PDF yang dibaca PDF.js di browser. Browser hanya mengirim kata di dalam kotak ke `POST /api/documents/area-table` (`backend/engine/area_table.py`); tidak ada file yang diunggah ulang, tidak ada OCR ulang, dan tidak ada yang disimpan di server. Garis kolom diusulkan dari celah vertikal yang tidak dilewati teks. Celah yang lebih sempit tetap dihitung kalau di sebelahnya ada angka atau simbol mata uang, karena angka biasanya dicetak lebih rapat daripada kata. Baris lanjutan (deskripsi yang turun ke baris baru) digabung ke baris di atasnya.

`ocr_words` menambah sekitar 40 byte per kata (kira-kira 5 KB untuk halaman penawaran satu tabel, sebelum gzip). Hasil lama di Riwayat belum memilikinya, jadi PDF perlu diekstrak ulang sebelum memakai *Pilih area tabel* pada halaman scan. `_CACHE_VERSION` naik ke 44.

Hasil: replika penawaran fiktif dengan tata letak yang sama (scan 200 dan 150 DPI, dengan dan tanpa tanda centang, serta versi digital) kembali menghasilkan tabel. Regresi stress (84 scan), uji terpisah (60 scan), dan set audit header identik dengan v2.37.1. A/B 414 berkas (korpus, replika, matriks kondisi scan, benchmark multi-tabel, dan dokumen asli yang tidak disimpan di repo) identik dengan v2.37.1 pada isi, tanda kuning, judul grup, konteks, dan status halaman. pytest 818 lulus (12 tes baru di `test_headerless_items_v2_38.py` dan `test_area_table_v2_38.py`; 3 dari 4 tes daftar item gagal pada kode v2.37.1), node 134 (12 tes baru untuk perubahan susunan tabel). Uji di browser lewat nginx: menu klik kanan, Urungkan lewat tombol dan Ctrl+Z, pisah kolom, Kembalikan ke hasil asli, Pilih area tabel pada halaman scan dan digital, tombol di pesan "Tidak ada tabel terdeteksi", dan kartu Multi-document, tanpa error di konsol.

## Ambil ulang tabel dan tanda kuning di tabel area pilihan (v2.39.0, 2026-12-23)
Setelah *Pilih area tabel* ada di v2.38, muncul pertanyaan apakah fitur itu juga cocok untuk halaman yang ekstraksinya sudah berhasil. Jawabannya ya, karena keluhan yang paling sering justru tabel yang terdeteksi tapi kolomnya tergabung, hilang, atau bergeser. Tetapi cara kerja v2.38 punya tiga kekurangan untuk kasus itu:
- *Ambil tabel* selalu menambah tabel baru. Tabel lama yang salah tetap ada, dan kalau tidak dihapus, isinya dobel di Excel sehingga total bisa terhitung dua kali.
- Kotak dan garis kolom harus digambar dari nol, padahal posisi tabel lama sudah diketahui.
- Tabel dari area pilihan tidak punya tanda kuning untuk sel yang dibaca OCR dengan yakin rendah, sehingga terlihat lebih "bersih" daripada tabel hasil deteksi padahal salah bacanya tetap ada.

Keputusan:
- Menu klik kanan punya item **Ambil ulang tabel ini dari PDF**. Kotak dipasang di sekeliling baris data tabel itu (gabungan `row_source_bboxes`, header tidak ikut), dan garis kolom diletakkan di antara kolom-kolomnya berdasarkan `cell_source_bboxes`. Di celah antara dua kolom, garis diletakkan di celah terlebar yang tidak dilewati kata, kecuali kalau yang ada di celah itu hanya simbol mata uang ("¥", "USD", "Rp"); simbol itu ikut angka di kanannya. Hasilnya mengganti tabel di tempat yang sama (**Ganti Tabel N**).
- Penggantian mengubah objek tabel yang sama, bukan membuat objek baru, lewat `replaceTableContent` di `table-edit.js`. Nomor tabel, nama yang diubah manual, dan riwayat Urungkan tetap ada. Penggantian dihitung sebagai satu perubahan: bisa diurungkan dengan Ctrl+Z atau notifikasi *Urungkan*, dan *Kembalikan ke hasil asli* tetap mengembalikan tabel hasil ekstraksi. Judul kolom tabel lama dipakai lagi kalau jumlah kolomnya sama dan tabel baru tidak punya header sendiri.
- Kotak yang ditarik dari toolbar dan menutupi paling sedikit separuh area tabel yang sudah ada (diukur terhadap yang lebih kecil dari keduanya) dianggap menimpa tabel itu. Garis kolomnya mulai dari kolom tabel itu, lalu muncul label *⚠ Kotak ini menimpa Tabel N* dan dua tombol: **Ganti Tabel N** (utama) dan **Tambah sebagai tabel baru**. Kotak yang tidak menimpa tabel apa pun tetap memakai usulan garis dari celah teks dan tombol *Ambil tabel* seperti di v2.38.
- Kalau tabel yang akan diganti sudah pernah diubah manual, muncul konfirmasi dengan pilihan *Batal*, *Tambah sebagai tabel baru*, atau *Ganti Tabel N*. Tabel yang belum diedit langsung diganti tanpa pertanyaan, karena penggantian tetap bisa diurungkan.
- `ocr_words` sekarang membawa tingkat keyakinan OCR per kata (elemen ke-6). `build_area_table` memberi tanda kuning pada sel yang keyakinannya di bawah 0,75, batas yang sama dengan tabel hasil deteksi (`validation.py`), lengkap dengan `review_issues`, `rows_need_review`, `row_review_reasons`, dan `cell_confidence`. Teks dari PDF digital tidak punya nilai keyakinan dan tidak pernah ditandai. `_CACHE_VERSION` naik ke 45 supaya hasil lama yang belum membawa nilai keyakinan dihitung ulang.
- Menu klik kanan, tombol ⋯, dan notifikasi Urungkan dinaikkan lapisannya (z-index 960–990) supaya tetap terlihat di atas popup ⤢ Perbesar (901). Di v2.38 semuanya tertutup popup itu.

Hasil: A/B 414 berkas identik dengan v2.37.1 (nilai keyakinan di `ocr_words` tidak mengubah tabel hasil deteksi). pytest 819 lulus (tes baru: tanda kuning dari keyakinan OCR, dan keyakinan ikut di `ocr_words`), node 138 (4 tes baru untuk posisi tabel, garis kolom, tabel yang tertimpa, dan penggantian yang bisa diurungkan). Uji di browser lewat nginx: Ambil ulang dari menu klik kanan di popup Perbesar (kotak dan 5 garis kolom terpasang, "¥" ikut angka, judul kolom lama ikut), Ganti lalu Ctrl+Z, kotak dari toolbar yang menimpa Tabel 1 (label dan dua tombol), konfirmasi saat Tabel 1 sudah diedit, Kembalikan ke hasil asli, kotak yang tidak menimpa tabel (tetap *Ambil tabel*), dan Ambil ulang di kartu Multi-document, tanpa error di konsol.

## Tab Snip: Text snip dan Table snip (v2.40.0, 2026-12-23)
Tim audit sering tidak membutuhkan seluruh tabel, tetapi beberapa isian yang sama dari banyak dokumen: nomor invoice, tanggal, dan total dari 20 invoice, lalu dicocokkan di Excel. Di v2.39 caranya adalah mengekstrak tiap dokumen di Single PDF dan menyalin nilainya satu per satu. Pola kerjanya mengikuti DataSnipper (Text snip dan Table snip), dengan penyesuaian untuk cara kerja tim.

Keputusan:
- Tab baru **✂ Snip** di antara *Digital / Scan* dan *Riwayat*, dengan dua pilihan: *Table snip* dan *Text snip*. Seperti Riwayat, membuka tab ini tidak menghapus dokumen yang sedang terbuka di Single PDF atau Multi-document; perpindahan Single ↔ Multi tetap mulai dari awal seperti sebelumnya.
- Dokumen masuk lewat tombol tab itu sendiri (bisa banyak sekaligus), tombol header, *Pakai dokumen dari Single PDF*, atau tombol **✂ Buka di Snip** di bar dokumen Single PDF. Dokumen dari Single PDF dipakai beserta hasilnya, jadi tidak ada OCR ulang. Pengecualiannya dokumen dari *Digital / Scan* mode digital saja: halaman scan-nya belum dibaca, jadi Snip memprosesnya lagi dengan OCR. Tombol di tab ekstraksi hanya *Buka di Snip*; fitur snip sendiri tidak diselipkan ke tab lain supaya tampilannya tidak bertambah ramai.
- Dokumen diproses satu per satu dengan ekstraksi biasa (`inspectPdfDocument` dengan OCR) dan disimpan ke Riwayat dengan sumber `snip`. Statusnya *Antre*, *Diubah ke PDF*, *Diproses*/*OCR x%*, *Siap*, atau *Gagal*. Dokumen yang sudah *Siap* bisa langsung di-snip. Teks untuk snip diambil dari `ocr_words` halaman itu, atau dari teks PDF lewat PDF.js untuk halaman digital, sama seperti *Pilih area tabel*.
- **Text snip** berupa tabel satu baris per dokumen dan satu kolom per isian. Kolom awal *Nomor dokumen* (Teks), *Tanggal* (Tanggal), dan *Total* (Angka); nama dan jumlahnya bebas. Kotak yang ditarik di PDF mengisi sel aktif, lalu sel aktif pindah ke kanan; setelah kolom terakhir, dokumen berikutnya yang sudah *Siap* dibuka. Ada *Lewati sel ini* untuk isian yang memang tidak ada, Ctrl+Z/Ctrl+Y (60 langkah, untuk isi sel dan susunan kolom), Delete, klik dua kali untuk mengetik, dan klik sel untuk mengulang. Menghapus kolom yang berisi atau dokumen yang punya isian ditanyakan dulu.
- Teks di dalam kotak disusun per baris dari kata yang titik tengahnya ada di dalam kotak. OCR kadang memecah angka per karakter ("9", "8", "0", ","), jadi karakter tunggal yang hampir bersentuhan (celah < 0,18 tinggi huruf) disambung tanpa spasi; kata biasa tetap dipisah spasi. Karakter lebar dari OCR ("￥", "１") dinormalkan, dan tanda pemisah label yang ikut tertangkap di tepi kotak (": 14 Nov 2026") dibuang. Tanda minus di depan angka tidak dibuang.
- Tipe kolom menentukan isi di Excel. Angka dibaca mengikuti cara dicetak: kalau ada titik dan koma, yang terakhir adalah desimal; kalau hanya satu jenis, kelompok tepat tiga digit berarti ribuan ("12.500" = 12500). Mata uang (Rp, USD, SGD, EUR, JPY, $, €, £, ¥), persen, dan negatif dalam kurung dikenali. Lebih dari 15 digit tetap teks (batas Excel, sama dengan ekspor lain sejak v2.32). Tanggal angka dibaca hari dulu; format bulan dulu tidak ditebak. Kolom yang tipenya belum pernah dipilih mengambil tipe dari isian pertamanya. Isi yang tidak terbaca sesuai tipenya diberi garis bawah merah dan tetap ditulis sebagai teks, bukan dianggap 0.
- Sel yang bacaan OCR-nya di bawah 0,75 diberi warna kuning, sama dengan batas di `validation.py`. Isi yang dikoreksi manual tidak lagi diberi warna kuning.
- Asal setiap isian (dokumen, halaman, kotak) disimpan. Klik sel membuka dokumen dan halamannya; kotak isian lain di halaman itu tampil hijau dengan nama kolomnya, dan sel yang dipilih biru. Label diletakkan di atas kotak, lalu di kanan, bawah, atau kiri kalau menutupi kotak atau label lain.
- **Table snip** memakai kotak dan garis kolom yang sama dengan *Pilih area tabel* (`POST /api/documents/area-table`), dengan pilihan *Baris pertama jadi header*. Table snip yang disimpan ditampilkan dengan komponen tabel biasa, jadi menu klik kanan, Ctrl+Z, dan *Hapus tabel* langsung berlaku. Hapus bisa diurungkan.
- Ekspor lewat endpoint baru `POST /api/snips/export/xlsx` (`snip_xlsx.py`). Sheet *Text snip* berisi angka asli dengan format mata uang atau persen, tanggal Excel (`d mmm yyyy`), dan teks yang tidak pernah menjadi rumus. Setiap sel diberi comment "Sumber: file, halaman N", supaya nilai bisa ditelusuri tanpa DocuFlow. Sel yang dilewati kosong dengan comment, dan sel kuning ikut kuning. Setiap Table snip menjadi satu sheet dengan tata letak yang sama seperti *Ekspor dokumen*. Server mengecek ulang angka dan tanggal yang dikirim browser sebelum menulisnya, dan batas ukurannya sama dengan ekspor lain.
- Sesi Snip (kolom, isi, Table snip) disimpan di localStorage selama 24 jam sejak terakhir diubah. PDF dan hasil ekstraksinya tidak disimpan di localStorage, cukup id Riwayatnya, karena PDF terlalu besar untuk localStorage dan Riwayat sudah punya umur 24 jam sendiri. Kalau dokumennya sudah hilang dari Riwayat, isi yang sudah diambil tetap ada dan dokumen ditandai *Kedaluwarsa*.
- Ctrl+Z di tabel lain yang sedang tersembunyi (misalnya tabel Single PDF saat tab Snip terbuka) tidak lagi diproses oleh menu edit tabel.

Belum dikerjakan di versi ini: tanda centang (tick mark) dan Sum snip. Penjumlahan dan pencocokan angka direncanakan sebagai fitur *Hitung* tersendiri di v2.41.

Hasil: A/B 414 berkas identik dengan v2.37.1 (ekstraksi tidak berubah). pytest 823 lulus (4 tes baru untuk workbook Snip dan endpoint-nya), node 146 (8 tes untuk pembacaan teks di dalam kotak, angka, tanggal, dan status sesi Snip). Uji di browser lewat nginx dengan invoice contoh fiktif (dua PDF digital, satu scan, satu PNG): antrean tiga dokumen dengan status per dokumen, Text snip tiga kolom yang pindah otomatis ke dokumen berikutnya, Lewati lalu Ctrl+Z, total scan yang dibaca OCR per karakter menjadi "¥ 980,000" dengan tanda kuning, klik sel membuka dokumen dan kotak asalnya, koreksi dengan klik dua kali, Delete dan Ctrl+Z, kolom baru, Salin, Table snip dengan Baris pertama jadi header, hapus kolom lewat klik kanan lalu Ctrl+Z, Hapus tabel dan Urungkan, Lihat di PDF dari dokumen lain, Ekspor Excel (angka, format Rp/¥, tanggal, comment asal), muat ulang halaman dengan sesi kembali utuh, Buka di Snip dari Single PDF tanpa menghapus dokumen di Single PDF, hapus dokumen, dan Sesi baru, tanpa error di konsol. Alur v2.38 dan v2.39 (Pilih area tabel, Ambil ulang tabel) diuji ulang dengan hasil sama.

## 🧮 Hitung: cek perhitungan dan pencocokan (v2.41.0, 2026-12-23)
Pekerjaan audit setelah angka diambil adalah mengecek perhitungannya: Qty × harga = jumlah di tiap baris, jumlah kolom = subtotal, subtotal × PPN = pajak, subtotal + pajak = total, dan mencocokkan isian antar dokumen (nomor PO, tanggal). Sebelum v2.41 ini dikerjakan di Excel setelah ekspor, atau dengan kalkulator. Fitur ini mengikuti diskusi dan mockup Hitung yang sudah disetujui (cek per baris, cek total dengan daftar angka yang bisa di-uncheck, dan sheet Pengecekan berisi rumus).

Keputusan:
- Tombol **🧮 Hitung** di atas tabel halaman digital dan scan Single PDF (termasuk Digital / Scan dan dokumen Single PDF yang dibuka dari Riwayat) dan di bar tab Snip. Satu dokumen punya satu kumpulan label dan cek yang dipakai bersama panel digital dan scan. Selama Hitung terbuka, panel tabelnya melebar penuh, karena kolom hasil "A × B" dan "Cek" butuh tempat. Multi-document belum mendapat Hitung; kartunya kecil dan banyak, jadi tampilannya perlu dipikirkan tersendiri.
- Label A–Z (26 per dokumen). Klik judul kolom memberi label satu kolom, klik sel memberi label satu sel, Ctrl + klik beberapa sel menjadikannya satu label. Label boleh dari tabel dan halaman mana saja di dokumen yang sama, dan di Snip dari kolom atau sel Text snip (satu nilai per dokumen) maupun Table snip. Tabel dikenali lewat `hitung_key` yang disimpan di objek tabel, bukan nomor urutnya, supaya label tetap benar setelah tabel diedit, diambil ulang, atau dibuka dari Riwayat. Selama Hitung aktif, klik di tabel memberi label, jadi edit sel, tombol ⋯, dan klik-untuk-lihat-di-PDF dimatikan sementara.
- Rumus memakai + − × ÷, kurung, Σ, dan % dengan urutan hitung seperti Excel, sepanjang apa pun, dan kedua sisi "=" boleh rumus. Bisa disusun dengan klik (label dan tombol) atau diketik. Angka yang diketik dibaca seperti angka di dokumen ("1.250,50" = 1250,5) dan desimalnya dipertahankan untuk toleransi.
- Nilai berupa satu angka atau daftar. Daftar dengan daftar dihitung per posisi (per baris), satu nilai dengan daftar berlaku untuk semua baris, Σ menjumlah daftar. Dua daftar yang panjangnya beda tidak dihitung, dengan pesan yang menyebut kedua jumlah barisnya.
- Hitungan hanya untuk angka. Isi sel dibaca dengan aturan yang sama dengan Text snip (`snip-values.js`: mata uang, minus dalam kurung, persen, ribuan vs desimal). Teks yang bukan angka tidak pernah dianggap 0: baris itu atau Σ itu ditandai *tidak bisa dicek* dengan nama barisnya. Sel kosong dilewati. Pembagian dengan nol ditandai.
- Toleransi pembulatan adalah satu satuan digit terakhir yang tercetak di sisi dokumen: 1 untuk angka bulat, 0,01 untuk dua desimal. Ini menggantikan "selisih sampai 1" yang disebut di mockup, karena untuk angka berdesimal (USD 1,234.56) toleransi 1 akan menyembunyikan selisih sen yang nyata, sementara untuk angka bulat hasilnya sama.
- "=" juga mencocokkan teks dan tanggal kalau kedua sisi hanya satu label: ✓ sama persis, ≈ mirip (hanya beda huruf besar-kecil, spasi, atau tanda baca; ditandai kuning supaya auditor yang memutuskan), ✗ beda dengan bagian yang berbeda disorot. Tanggal dibandingkan sebagai tanggal, jadi "14 Nov 2026" = "14/11/2026". Kolom Text snip bertipe Teks selalu dicocokkan sebagai teks ("00123" ≠ "123"); kolom tabel tanpa tipe ditebak per baris (angka, lalu tanggal, lalu teks).
- Hasil per baris tampil di tabel sebagai dua kolom tambahan (hasil hitungan dan *Cek*), baris yang beda berwarna merah, dan di PDF baris itu diberi kotak merah dengan selisihnya; label diberi warna masing-masing di tabel dan di PDF. Kolom tambahan hanya hiasan tampilan: tidak masuk data tabel, salin, atau ekspor halaman.
- Daftar **Hasil hitung** menyimpan setiap cek dengan status ✓/✗/≈/!. *Angka* membuka nilai yang dipakai beserta cara bacanya, dan centangnya bisa dihilangkan per nilai (di dalam Σ) atau per baris (cek per baris), misalnya baris Total yang ikut terbaca di dalam kolom. Hasil selalu dihitung ulang dari isi tabel saat ini, jadi koreksi sel langsung ikut.
- Label dan cek disimpan di `result.hitung` (ikut Riwayat lewat mekanisme simpan koreksi yang sudah ada) dan di sesi Snip.
- Ekspor Excel mendapat sheet **Pengecekan** (`hitung_xlsx.py`): nilai yang dipakai ditulis di sheet, kolom Hitungan/Dokumen/Cek/Selisih berupa rumus Excel (`=B9*C9`, `=SUMPRODUCT(nilai, ikut)`, `=IF(ABS(dokumen-hitungan)<=toleransi,"✓","✗")`). Σ mendapat kolom *Ikut* (1/0) sehingga reviewer bisa mengeluarkan angka langsung di Excel. Tanggal dicocokkan dengan rumus; teks memakai hasil DocuFlow karena "mirip" tidak punya padanan rumus. Sheet ini ditulis setelah `neutralize_formulas`, karena rumusnya disengaja; nilai dari dokumen tetap disimpan sebagai teks (`data_type = "s"`), jadi isi seperti `=HYPERLINK(...)` dari dokumen tetap tidak jalan. Cek yang bentuknya rusak dilewati dengan catatan di sheet, bukan membuat ekspor gagal.

Hasil: A/B 414 berkas identik dengan v2.37.1 (ekstraksi tidak berubah). pytest 826 lulus (3 tes baru untuk sheet Pengecekan, Snip, dan endpoint yang menerima cek), node 153 (7 tes untuk rumus, per baris, Σ, persen, toleransi, bukan angka, jumlah baris berbeda, teks, dan tanggal). Rumus di sheet Pengecekan dihitung ulang dengan LibreOffice: baris 3 invoice contoh keluar ✗ dengan selisih 10.000, Σ dengan satu nilai di-uncheck (Ikut 0) ikut berubah, dan cek tanggal memakai rumus. Uji di browser lewat nginx dengan invoice fiktif: label kolom Qty/Harga/Amount, cek per baris dengan kolom A × B dan Cek di tabel, Σ(C) = Subtotal, D × 11% diketik, D + E = Total dengan Tab dan Enter, uncheck satu nilai Σ, label yang belum ada, Ctrl + klik dua sel jadi satu label, Hitung ditutup tanpa sisa tanda di tabel, cek kembali utuh dari Riwayat, dan Ekspor dokumen dengan sheet Pengecekan; di Snip: Σ kolom Total dua dokumen = angka yang diketik, cocokkan nomor dokumen (✗ dengan bagian yang beda disorot), klik judul kolom tidak membuka ganti nama, sesi dimuat ulang dengan cek tetap ada, dan Ekspor Excel dengan sheet Pengecekan. Alur Snip v2.40 dan Ambil ulang tabel v2.39 diuji ulang dengan hasil sama, tanpa error di konsol.

## 🧮 Hitung lintas halaman dan ekspor berisi perhitungan (v2.42.0, 2026-12-25)
Setelah demo Hitung ke tim audit, dua kebutuhan muncul: tabel invoice sering bersambung ke halaman berikutnya, padahal label kolom v2.41 hanya mencakup satu tabel di satu halaman; dan hasil Excel diharapkan sudah berisi perhitungannya, bukan hanya angka. Keputusan mengikuti mockup yang sudah disetujui, dengan satu penyederhanaan dari diskusi: tabel yang sudah dikenali bersambung tersambung otomatis.

Keputusan:
- Satu label kolom boleh berisi kolom yang sama dari beberapa tabel (`refs` lebih dari satu). Kalau tabelnya punya `continuation_group` lengkap dari backend (rantai tabel bersambung yang sama dengan yang dipakai Ekspor dokumen sejak v2.22), klik judul kolom sekali langsung memasukkan kolom itu dari semua halaman. Kolom pasangannya dicari lewat posisi yang sama kalau judulnya sama, lalu satu-satunya kolom dengan judul sama, lalu posisi yang sama kalau lebar tabelnya sama; kalau tidak ada yang cocok, halaman itu tidak ikut.
- Kalau sambungan tidak terbaca, Ctrl + klik judul kolom di halaman lain menyambungkannya ke label kolom dengan judul yang sama (atau label kolom yang terakhir dipakai), dan Ctrl + klik lagi melepasnya. Ctrl + klik pada sel tetap seperti v2.41 (beberapa sel jadi satu label). Bagian yang sudah ada di label lain tidak diambil dua kali. Penyambungan hanya untuk kolom tabel; kolom Text snip tidak ikut.
- Nomor baris berlanjut di label lintas halaman (baris pertama halaman 2 dari tabel 5 + 3 baris adalah Baris 6), sama dengan urutan di Ekspor dokumen yang menggabungkan tabel bersambung. Daftar *Angka* dikelompokkan per halaman, ringkasan cek menyebut *halaman 1–2*, nama label dan tanda di PDF menyebut *hal. 1–2*.
- Kalau isi sebuah label berubah karena disambung atau dilepas, centang yang dihilangkan di cek yang memakainya dikembalikan, karena centang itu menunjuk nomor baris yang sekarang berisi baris lain. Pesannya menyebut hal itu.
- Kalau jumlah baris dua label berbeda karena salah satunya belum mencakup semua halaman, pesan "Jumlah baris berbeda" ditambah label mana yang mencakup halaman mana dan cara menyambungnya.
- Ekspor: cek per baris dengan angka mendapat kolom rumus di samping tabelnya (`add_row_formulas` di `hitung_xlsx.py`): hasil hitungan (`=C2*D2`), *Cek* (`=IF(ABS(E2-F2)<=toleransi,"✓","✗")`, dengan pewarnaan bersyarat), dan *Selisih* (`=E2-F2`). Ini berlaku di sheet *Data* ekspor per halaman (`layout_xlsx.py`, yang sekarang juga mendapat sheet Pengecekan) dan di sheet halaman Ekspor dokumen (`book_xlsx.py`). Ini mengubah keputusan v2.41 bahwa kolom hasil hanya tampilan: sekarang ikut ekspor Excel, tetapi tetap tidak masuk data tabel, salin, maupun CSV.
- Browser mengirim, untuk setiap baris cek per baris, sel tabel yang dipakai setiap label (`cells`: kunci tabel, baris, kolom), dan setiap tabel di ekspor membawa asal barisnya: `hitung_key` (ekspor per halaman, baris tabel = baris sheet) atau `row_refs` (blok Ekspor dokumen, yang bisa berisi baris seksi dan baris dari dua halaman). Server hanya menaruh rumus di baris yang semua labelnya berasal dari baris tabel yang sama; sisanya cukup di sheet Pengecekan. Cek Σ, cek teks, dan cek dengan nilai tunggal yang bukan angka tidak mendapat kolom di samping tabel. Nilai tunggal yang angka ditulis sebagai konstanta di rumus.
- Sel di kolom berlabel yang tersimpan sebagai teks karena pemisah ribuannya ambigu ("12,500" bisa 12,5 atau 12.500) ditulis sebagai angka yang dibaca Hitung dari teks yang sama, supaya rumusnya memberi hasil yang sama di Excel berbahasa apa pun. Sel lain tidak diubah. Judul kolom berlabel diberi hurufnya, misalnya *Qty (A)*.
- Menu ekspor Excel (Ekspor ▾ di atas tabel dan Ekspor dokumen) mendapat centang **Sertakan hasil Hitung**, aktif dari awal dan hanya muncul kalau dokumen punya cek; satu pilihan untuk semua menu. Tanpa centang, hasilnya sama dengan ekspor sebelum v2.42. Ekspor dari daftar Riwayat menyertakan cek yang tersimpan, dihitung tanpa membuka dokumennya.

Hasil (sebelum perubahan mesin ekstraksi di bagian berikutnya): A/B 414 berkas identik dengan v2.37.1. pytest 831 lulus (5 tes baru: kolom rumus di ekspor per halaman beserta angka yang dibaca Hitung, tabel bersambung di Ekspor dokumen dengan baris seksi di tengah, ekspor tanpa cek tidak berubah, validasi `row_refs`, isian yang rusak dilewati), node 158 (5 tes baru: rentang halaman, kolom pasangan tabel bersambung termasuk kolom yang bergeser, `row_refs` di buku ekspor, label dua halaman dengan nomor baris berlanjut dan `cells`, pesan label yang kurang halaman). Rumus di sheet data dihitung ulang dengan LibreOffice: baris yang salah keluar ✗ dengan selisih 10.000, baris yang di-uncheck tertulis *tidak ikut*. Uji di browser lewat nginx dengan invoice fiktif dua halaman (5 + 3 baris): klik judul Qty langsung *hal. 1–2*, A × B = C per baris 8 dari 8 cocok, Σ(C) = Subtotal di halaman 2 cocok dengan angka dikelompokkan per halaman, Ctrl + klik melepas lalu menyambung lagi (pesan jumlah baris berbeda menyebut label yang kurang), ekspor halaman 2 dan Ekspor dokumen berisi kolom rumus dan Pengecekan, centang dilepas menghasilkan Excel polos, dan setelah dibuka ulang dari Riwayat label tetap *hal. 1–2*; ekspor dari daftar Riwayat juga berisi cek. Alur Hitung v2.41, Snip v2.40, dan Ambil ulang tabel v2.39 diuji ulang dengan hasil sama, tanpa error di konsol.

## Tabel yang tidak punya garis antar barang (v2.42.0, 2026-12-28)
Satu dokumen asli dari tim audit (5 halaman digital dan 5 halaman scan) gagal diekstrak, padahal halaman lain di dokumen yang sama ada yang berhasil. Tabelnya hanya bergaris kolom: setelah header, garis mendatar berikutnya baru ada di dasar halaman, dan barang-barangnya tercetak berurutan tanpa garis pemisah. Pembaca grid menganggap semua di antara dua garis itu satu baris, jadi nomor barang menumpuk ("1 2 3 4 5 6 7 8"), area yang sama kadang terbit dua kali (satu dari grid, satu dari posisi teks), baris "OFFER: ..." keluar dari barangnya, total di halaman terakhir hilang, dan di scan deskripsi bergeser ke barang berikutnya.

Pemilik produk meminta perbaikan umum: dokumen itu tidak boleh dikenali secara khusus, dan dokumen lain dengan bentuk tabel seperti ini harus ikut terbaca. Karena itu tidak ada nama vendor, kata di header, atau koordinat dari dokumen itu di dalam kode, dan ukurannya adalah dokumen fiktif yang digambar acak, bukan dokumen itu.

Keputusan:
- **Baris grid yang tinggi dipisah per barang** (`open_rows.py`). Barang dimulai di baris teks yang mengisi beberapa kolom sekaligus; baris di bawahnya yang hanya mengisi kolom deskripsi adalah lanjutannya. Yang dilihat hanya posisi dan jenis isi kolom. Baris yang tidak jelas berisi beberapa barang dikembalikan apa adanya, jadi grid biasa tidak berubah.
- **Satu area satu tabel.** Kalau grid dan pembaca posisi teks menghasilkan tabel di area yang sama, hanya satu yang terbit, di layar maupun di Excel.
- **Jarak tetap dihapus.** Batas 112 pt antar barang dan 13 pt di bawah header diganti ukuran dari halamannya sendiri (jarak baris, garis yang tercetak, isi kolom). Deskripsi panjang tidak lagi mengakhiri tabel, dan header boleh rapat ke barang pertama.
- **Baris "LABEL: isi" tetap di barangnya** kecuali memang membuka kelompok. Kalau jaraknya sama rata dan tidak menunjukkan apa-apa, barisnya dianggap bagian barang selama deskripsi di tabel itu memang berbaris-baris dan daftarnya tidak dimulai di halaman itu.
- **Sisa deskripsi di awal halaman** menjadi lanjutan barang terakhir halaman sebelumnya (`previous_page_continuation`, atau baris `continues_previous_row` kalau halamannya hanya berisi sisa teks itu). Di layar teksnya tetap di halaman tempat ia tercetak supaya bisa dicocokkan dengan PDF; di Ekspor dokumen teks itu disambung ke barangnya.
- **Bukan bagian barang**: "carried forward" dan sejenisnya, catatan yang melebar melewati kolom, teks di bawah total, serta baris di atas header seperti "DEPARTMENT: ...". Total di halaman tanpa barang keluar sebagai tabel ringkasan.
- **Formulir dan daftar bergaris penuh tidak berubah.** Label yang mengisi selnya sampai ke garis dan isi di sebelahnya tetap dua sel, dan grid scan yang lengkap menang atas dua bacaan sebagian dari posisi teks. Dua kesalahan ini sempat muncul selama pengerjaan dan sekarang dikunci di `tests/test_ruled_forms_v2_42.py`.
- **Judul kelompok** ("DECK STORES") dikenali dari jarak kosong di atasnya dan hanya sebagai pengecualian, termasuk di daftar yang barangnya satu baris semua.
- **Tabel tanpa garis kolom** (`geometry_extraction.py`) mendapat aturan yang sama. Batas kolom diletakkan di celah kosong antar isi, bukan di tengah dua judul, jadi teks yang mulai jauh di kiri judulnya tidak terpotong. Dua judul yang terbaca menyatu ("Satuan Harga Satuan") dipisah kalau barangnya menunjukkan satu kolom lebih.
- **Halaman dengan satu barang** tetap menjadi tabel, juga kalau nomornya tidak terbaca OCR.
- **Scan**: barang yang nomornya tidak terbaca tetap menjadi baris sendiri dan ditandai kuning. Baris deskripsi yang mirip kode ("240MM") tidak lagi dipindah ke baris di atasnya. Kemiringan baris dihitung dari seluruh pasangan kata di halaman (`_estimate_row_slope`), karena cara lama bisa menganggap halaman lurus itu miring kalau ada dua baris catatan yang padat, dan melewatkan kemiringan setengah derajat.
- `_CACHE_VERSION` naik ke 46 supaya hasil lama tidak dipakai.
- **Alat ukur ikut repo** (`tools/item_audit/`): 47 tata letak fiktif × digital, scan, dan scan pudar, dengan kunci jawaban.

Hasil, v2.41 → v2.42:

| Uji | Barang benar | Deskripsi benar | Tabel dobel |
| --- | --- | --- | --- |
| 240 desain acak, digital, pertama kali diuji (2.636 barang) | 1.394 → 2.635 | 1.192 → 2.562 | 48 → 1 |
| 40 desain acak, scan dengan OCR asli, pertama kali diuji (441 barang) | 281 → 438 | 235 → 434 | 0 → 0 |
| Audit barang, digital, set yang belum pernah dilihat (826 barang) | 667 → 826 | 617 → 821 | 25 → 0 |
| Audit barang, scan | 678 → 818 | 588 → 822 | 0 → 0 |
| Audit barang, scan pudar | 652 → 822 | 570 → 822 | 0 → 0 |

"Barang benar" berarti nomor, kode, jumlah, satuan, dan harga di baris itu benar semua. Setelah set itu dilihat, dua penyebab kesalahan yang tersisa ikut diperbaiki, sehingga angkanya sekarang 826, 825, dan 822 barang. Sisa kesalahan di scan adalah angka yang tidak terbaca atau menempel ("12" menjadi "123"); semuanya bertanda kuning kecuali satu. Audit header v2.37 (96 dokumen, 11.670 sel): sel salah 244 → 76, dan yang salah tanpa tanda kuning 139 → 11. Benchmark multi-tabel tetap menemukan semua tabel. Sebagai pembanding, 1.117 formulir dan daftar bergaris penuh yang digambar acak memberi hasil yang sama dengan v2.41 sebagai halaman digital; 602 di antaranya sebagai scan: sel benar 13.022 → 13.618 dari 15.234. Dokumen asli yang dilaporkan: 25 barang di halaman digital, qty × harga sama dengan jumlah di ke-25 baris dan totalnya sama dengan yang tercetak; di scan surat jalan 25 barang yang sama, dengan jumlah dan satuan cocok semua dan satu kode salah baca satu huruf. Tidak ada tabel dobel.

Belum diulang: uji A/B 414 berkas dari versi sebelumnya, karena berkasnya tidak ada di repo. Mesin ekstraksi dan pelurusan baris scan berubah, jadi dokumen kantor yang sudah lolos di v2.41 perlu dicoba lagi sebelum rilis dinyatakan final.

Batasan yang diketahui: salah ketik OCR (O dan 0, angka yang menempel) tidak diperbaiki di versi ini. Sisa deskripsi yang hanya satu baris di awal halaman kadang tidak bisa dibedakan dari judul kelompok, dan judul kelompok di baris paling bawah halaman bisa ikut ke barang terakhir. Barang yang angkanya tercetak di tengah deskripsi dan terpotong pergantian halaman bisa kehilangan sebagian deskripsinya.

## Gabungkan sel, jumlah rentang di Hitung, dan tarik file (v2.42.0, 2026-12-28)
Tiga permintaan dari uji coba yang sama: menggabungkan sel hasil ekstraksi ke samping dan ke bawah, membuka dokumen dengan menariknya ke halaman, dan menjumlah dari sel ini sampai sel itu lalu mencocokkannya dengan satu sel atau satu kolom.

Keputusan:
- **Gabungkan** memilih blok sel dengan menarik mouse atau Shift + klik (`cell-select.js`), lalu isinya benar-benar jadi satu sel (`cell-merge.js`, `joinCells`). Ini bukan *Merge cells* seperti Excel. Versi pertama v2.42 memakai cara itu dan ditarik (2026-12-29): sel yang tertutup jadi kosong, jadi kolomnya tidak bisa difilter, dan dua angka yang sama ditulis sekali sehingga jumlahnya berubah. Sekarang semua isi masuk ke sel pertama tanpa ada yang dibuang, baris yang jadi kosong hilang, dan baris yang kolom lainnya masih berisi tetap ada. Dua angka atau lebih ditanyakan dulu, karena gabungannya jadi teks. *Gabung dengan sel di kanan* dan *di bawah* dihapus dari menu karena fungsinya sama. Di header, satu judul di atas beberapa kolom tetap ada karena memang begitu bentuk header bertingkat.
- **Yang ditambah atau diketik pengguna tidak boleh hilang di sheet *Tampilan*.** Sheet itu menempatkan sel menurut kotaknya di PDF, jadi baris dan kolom yang disisipkan manual (tidak punya kotak) hilang tanpa pesan sejak v2.38; di sheet *Data* tidak. Sekarang baris atau kolom seperti itu diberi tempat di antara tetangganya dan isi halaman di bawahnya bergeser (`_place_typed_cells`, `layout_xlsx.py`). Sel yang kotaknya melebar juga dipotong sebelum teks berikutnya, karena teks di bawah kotak itu dulu ikut hilang, juga di tabel yang tidak diedit.
- Menarik di dalam satu sel tetap menyorot teksnya, klik tetap menunjukkan asalnya di PDF, dan klik dua kali tetap mengedit. Di kolom sempit tombol ⋯ menutupi separuh sel, jadi tarikan yang dimulai di tombol itu juga memilih sel; klik biasa tetap membuka menunya.
- **Jumlah rentang** adalah label Hitung biasa yang berisi sel berurutan dalam satu kolom, juga melewati halaman kalau tabelnya bersambung. Jumlahnya langsung terlihat selagi ditarik, lalu masuk ke rumus sebagai `Σ(A)` dan kotak pencocokannya aktif. Klik judul kolom sebagai pembanding berarti total kolom itu, karena yang dicocokkan total dengan total. Total yang tercetak di bawah tabel juga bisa diklik. Sel berisi teks tidak dianggap 0, sama seperti cek lain.
- **✓/✗ di Excel disamakan dengan aplikasi**: rumusnya sekarang `IF(ROUND(ABS(dokumen-hitungan),8)<=toleransi, ...)`. Tanpa pembulatan itu, selisih yang tepat sebesar toleransi (0,01) tersimpan sedikit di atas 0,01 di Excel (3 × 33,33 dibanding 100,00) dan ditandai ✗, padahal aplikasi menganggapnya cocok.
- **Tarik file** berlaku di seluruh halaman dan di semua tab, dan melakukan hal yang sama dengan tombol ＋ Pilih dokumen di tab itu (`drop-files.js`). Beberapa file di tab yang hanya memuat satu dokumen ditawarkan ke Multi-document. Dokumen yang masih terbuka tidak diganti sebelum pengguna menjawab, dan file yang formatnya tidak didukung disebut namanya.

Hasil (seluruh v2.42): pytest 999 lulus dan 3 dilewati karena berkas ujinya hanya ada di laptop pengembang (168 tes baru untuk ekstraksi, formulir, dan ekspor), node 188 lulus (30 baru). Uji di browser dengan backend asli: Gabungkan ke bawah, ke samping, dan blok, pertanyaan untuk angka, Urungkan, Gabungkan di Multi-document dan Table snip beserta Excel-nya, rentang di satu halaman dan lintas halaman (di dokumen asli, kolom jumlah halaman 1–4 cocok dengan total di halaman 5), rentang di Text snip dari dua dokumen, dan tarik file di semua tab. Rumus di Excel dihitung ulang dengan LibreOffice. Tidak ada error di konsol.

## Atur garis tabel di atas PDF (v2.43.0, 2026-12-29)
Permintaan dari uji coba: garis kolom dan baris yang bisa digeser seperti di Snip, supaya pengguna bisa merapikan sendiri kolom, baris, dan header yang tidak pas, termasuk header bertingkat.

Keputusan:
- **Garisnya digambar di atas PDF, bukan di atas tabel hasil.** Di PDF terlihat isi mana yang salah tempat. Tabel di panel menampilkan hasilnya langsung selagi garis ditarik, dan baru disimpan setelah *Selesai*, sebagai satu langkah yang bisa diurungkan.
- **Mulai dari hasil ekstraksi, bukan dari nol.** Garis awal dihitung dari letak sel, dan membuka lalu menutup mode ini tidak mengubah apa pun. *Ambil ulang tabel ini dari PDF* tetap ada untuk mulai dari kotak kosong.
- **Yang dipindah garis adalah isi tabelnya, bukan kata dari PDF.** Setiap kata di tabel diberi posisi dari kata yang sama di halaman, jadi ketikan pengguna dan koreksi OCR ikut pindah. Isi tanpa pasangan di halaman berada di tengah selnya. Kata di halaman yang tidak ada di tabel hanya diambil kalau sebuah garis memberinya tempat: baris yang terlewat, atau kotak yang dilebarkan. Baris dan kolom sisipan yang tidak punya tempat di PDF tetap mengikuti baris atau kolom sebelumnya.
- **Semuanya dihitung di browser** dari kata yang sudah ada (teks PDF atau hasil OCR). Tidak ada OCR ulang dan tidak ada yang dikirim ke server.
- **Batas header adalah salah satu garis baris.** Menariknya melewati teks meninggalkan garis biasa di tempat lama, jadi header dua baris cukup satu tarikan. Di tepi atas berarti tanpa header. Tabel tanpa header diusulkan memakai baris paling atas hanya kalau barisnya tidak berisi angka dan baris di bawahnya berisi angka.
- **Header bertingkat lewat ruas garis.** Hanya di area header satu ruas bisa dimatikan. Tebakan awalnya dari garis yang tercetak, dibaca dari gambar halaman sehingga berlaku juga untuk scan; tanpa garis tercetak, dari judul yang berada di tengah beberapa judul di bawahnya. Pilihan pengguna selalu menang. Di sheet *Tampilan* header-nya tetap bertingkat, di sheet *Data* menjadi "Harga › Satuan".
- **Tidak ada yang hilang diam-diam.** Isi di luar kotak disebut di atas pratinjau, begitu juga sel yang jadi berisi dua angka dan baris total yang ikut masuk ke tabel. Berpindah halaman menyimpan susunan yang sudah diubah.
- **Baris lanjutan yang tampil di dalam sel** (`item_attribute_continuation`) dulu ikut hilang kalau barisnya digabung ke baris di atasnya. Sekarang ditulis ke selnya lebih dulu, di semua penggabungan.

Batasan: garis memisahkan kata, tidak memotong kata; garisnya lurus, jadi pada scan yang miring sebuah garis baru bisa mengenai sebagian teks baris sebelahnya; dan mode ini belum ada di Table snip, yang sudah punya kotak dan garis kolom sendiri.

Hasil: node 208 lulus (20 baru) dan pytest 999 lulus. Di 303 tabel dari 150 dokumen uji, digital dan scan, membuka mode ini mengembalikan tabel yang persis sama. Pada lebih dari 40.000 rangkaian gerakan garis acak di tabel yang sama, sebagian setelah tabelnya diedit manual, tidak ada kata yang hilang atau dobel. Uji di browser dengan backend asli: geser, tambah, hapus, lebarkan kotak, batas header naik dan turun, header dua tingkat di PDF bergaris, tanpa garis, dan scan, Urungkan, Hitung, Excel, Multi-document, Riwayat, dan tampilan *Perbesar*.

## Layar penuh (v2.43.1, 2026-12-29)
Permintaan pengguna: tombol layar penuh. Yang dibuat penuh adalah seluruh halaman, bukan satu panel, karena menu, dialog, dan pesan ditempatkan di halaman dan tidak akan terlihat di atas satu panel. Tombolnya ada di header dan di popup ⤢ Perbesar, karena popup itu menutupi header.

Esc sudah dipakai untuk menutup menu, popup, dan *Atur garis*. Di Chrome dan Edge (lewat HTTPS atau localhost) Esc tetap milik aplikasi, dan menahannya keluar dari layar penuh. Di browser lain Esc langsung keluar dari layar penuh tanpa membuang pekerjaan yang sedang dibuka. Kalau browser tidak mendukung layar penuh, tombolnya tidak ditampilkan.

## Zoom tabel (v2.44.0, 2026-12-29)
Keluhan pengguna: di popup ⤢ Perbesar kolom paling kanan baru terlihat setelah digeser, karena popup-nya hanya setengah layar. Sekarang panel tabel punya zoom di kanan bawah, seperti di Excel, dan tombol *Pas* yang menampilkan semua kolom.

- Popup ⤢ Perbesar langsung memakai *Pas*, tetapi tidak otomatis di bawah 70% supaya tetap terbaca. Panel biasa tetap mulai dari 100%. Pilihan pengguna di masing-masing tempat dipertahankan selama halaman terbuka, juga saat pindah halaman dokumen.
- Zoom memakai properti CSS `zoom`, jadi teks di sel ikut dibungkus ulang dan judul kolom tetap menempel di atas. Memilih sel, menu klik kanan, dan *Atur garis* tetap bekerja di semua ukuran. Salin dan ekspor tidak berubah.
- Ctrl + scroll di atas tabel mengubah ukuran tabel, bukan ukuran seluruh halaman, sama seperti di pratinjau PDF.

## Urungkan di Hitung dan total satu kolom (v2.45.0, 2026-12-29)
Tiga permintaan dari pemakaian: label yang salah pilih di Hitung harus bisa dibatalkan dengan Ctrl+Z, ada juga Ulangi, dan menjumlah satu kolom tidak perlu menarik sel sampai bawah.

- **Total satu kolom: klik judul, lalu Σ.** Sebelumnya Σ hanya bekerja kalau diklik sebelum kolomnya; diklik sesudahnya, rumusnya menjadi `A Σ(` dan tidak bisa dihitung. Sekarang Σ memasang dirinya pada kolom yang sudah ada di rumus (`sumUp`). Tombolnya muncul di dekat judul yang baru diklik, lengkap dengan jumlahnya, karena panel Hitung bisa jauh di atas tabel.
- **Setiap kolom mendapat Σ sendiri.** `A × B` menjadi `Σ(A × B)`, tetapi `D + A` dengan D satu sel menjadi `D + Σ(A)`. Kalau seluruh rumus dibungkus sekaligus, D ikut dijumlah sebanyak jumlah baris dan totalnya salah tanpa terlihat.
- **Satu langkah adalah satu klik atau satu tombol.** Yang dicatat label, rumus, dan cek; berpindah kotak atau membuka *Angka* tidak dihitung sebagai langkah. Angka yang diketik beberapa digit dihitung satu langkah. Langkah tidak ikut disimpan ke Riwayat.
- **Selama Hitung aktif, Ctrl+Z hanya untuk Hitung.** Dulu Ctrl+Z bisa mengurungkan perubahan tabel di bawahnya tanpa terlihat, padahal tabel tidak bisa diedit selama Hitung aktif. Kalau panelnya tidak sedang tampil (tab lain), Ctrl+Z kembali ke tab itu.
- **Atur garis** mendapat Ulangi (Ctrl+Y dan tombol ↷). Tabel dan Text snip sudah punya sejak sebelumnya.
- Ikut dirapikan: satu kolom yang baru diklik tidak lagi menampilkan kolom hasil yang isinya sama dengan kolom itu, petunjuk panjang di panel hanya tampil sebelum ada label (sesudahnya lewat tombol ?) supaya tabel di popup ⤢ Perbesar tidak terdesak, dan dua label tanpa tanda di antaranya diberi pesan yang jelas.

Ditemukan saat pengujian, sudah ada sejak v2.41: label menunjuk nomor kolom dan baris, jadi bisa bergeser kalau tabelnya diedit sesudahnya. Diperbaiki di v2.45.1.

Hasil: node 225 lulus (11 baru) dan pytest 999 lulus. Di browser dengan backend asli: total kolom di satu halaman dan di tabel tiga halaman, dicocokkan dengan total yang tercetak, urungkan dan ulangi sampai habis, Riwayat, Table snip dan Text snip, popup ⤢ Perbesar di layar 1366 × 768, serta Hitung dan Atur garis yang aktif bersamaan.

## Label Hitung menempel ke kolomnya, daftar cek lebih ringkas (v2.45.1, 2026-12-29)
Label Hitung menyimpan nomor kolom dan baris. Kalau setelah itu sebuah kolom disisipkan di depannya, label "Jumlah" diam-diam menjumlah kolom Harga: di dokumen uji hasilnya 608.000, padahal seharusnya 1.297.000. Untuk alat audit ini lebih buruk daripada pesan error, karena tidak ada tandanya.

- **Setiap baris dan kolom punya pengenal** (`table-places.js`, field `hitung_places` di tabel) yang ikut berpindah di `remapRows` dan `remapColumns`. Semua perubahan susunan lewat dua fungsi itu, termasuk Atur garis, jadi tidak ada operasi yang terlewat. Selama susunan tabel belum pernah diubah, pengenalnya sama dengan nomor urut dan tidak ada yang disimpan, sehingga label dari versi sebelumnya tetap terbaca.
- **Disimpan di tabel, bukan di Hitung**, supaya Urungkan, Ulangi, Kembalikan ke hasil asli, dan Riwayat otomatis mengembalikan pengenal yang sesuai dengan keadaan tabel saat itu.
- **Yang hilang dilaporkan, tidak ditebak.** Kolom yang dihapus membuat ceknya *tidak bisa dicek* dan menyebut nama kolomnya. Baris yang digabung ke baris lain diikuti ke baris itu, dan baris yang dipecah tetap ikut di rentangnya. Setelah *Ambil ulang tabel*, kolom dicari dari judulnya dan baris dari isinya; yang tidak ketemu dilaporkan hilang.
- **Centang di Rincian** juga disimpan menurut barisnya, bukan nomornya. Centang dari versi sebelumnya masih terbaca.
- **Pilih ulang** meminta kolom untuk label yang hilang satu per satu. Tanpa itu pengguna harus menebak bahwa huruf yang kosong diisi berurutan, dan urutan yang terbalik menghasilkan rumus yang salah.
- **Daftar cek**: tombol *Lihat* diganti dengan mengklik ceknya, dan *Angka* menjadi *Rincian*, karena pengguna menanyakan arti kedua tombol itu. Melihat sebuah cek tidak lagi mengosongkan rumus yang sedang disusun.

Batasan: *Geser sel* di satu baris memindahkan isi sel, sedangkan label untuk satu sel tetap di kolomnya semula. Nama label di panel menampilkan isi sel yang sekarang ditunjuk.

Hasil: node 240 lulus (15 baru) dan pytest 999 lulus. Salah satu tes barunya menjalankan 4.000 perubahan tabel acak (sisip, hapus, gabung, pecah, urungkan, ulangi) dan memastikan label sel dan rentang selalu menunjuk isinya sendiri atau melaporkan hilang. Di browser dengan backend asli: sisip dan hapus kolom, Atur garis, Ambil ulang tabel, hapus tabel, Riwayat, tab Snip, dan Excel dengan rumus yang tetap di kolom yang benar.

## Isi yang bukan angka di Hitung (v2.46.0, 2026-12-30)
Pesan *"5." bukan angka. Hilangkan centangnya kalau memang tidak ikut* menyuruh pengguna mencari centang yang baru ada setelah cek disimpan dan Rincian dibuka. Di kasus itu menghilangkan centang juga keliru: jumlahnya memang 5, titiknya sisa OCR.

- **Masalah dan jalan keluarnya di satu tempat.** Setiap isi yang bukan angka didaftar di bawah rumus dengan *Betulkan* dan *Jangan dihitung*, tanpa menyimpan cek dulu. Cek yang sudah disimpan memakai daftar yang sama.
- **Betulkan mengubah tabelnya**, bukan hanya hitungannya, supaya tabel, Hitung, dan Excel tidak berbeda. Dicatat sebagai editan sel biasa, dan Ctrl+Z di Hitung mengembalikannya.
- **Tanda sisa di ujung angka dirapikan** (`5.`, `| 25`), dan selalu diberi keterangan. Titik atau koma di depan tidak dirapikan karena `,5` bisa berarti setengah. Huruf di dalam angka (`5.O`) hanya diusulkan di kotak isian, tidak pernah dipakai sendiri.
- **Mengeluarkan banyak isi sekaligus** menampilkan daftarnya dulu. Isi tabel tidak dihapus. Kalau sebagian besar kolom berisi kata, yang disarankan adalah memeriksa pilihan kolomnya.
- **Centang di pinggir tabel tidak dipakai**, karena di sana sudah ada centang untuk memilih baris yang disalin. Yang dikeluarkan tampil dicoret di tabel.

Batasan: baris yang dicoret tangan di scan tidak dikenali dan tetap ikut dihitung sampai dikeluarkan lewat *Pilih yang dihitung*. Total yang tercetak di bawah tabel tidak bisa dibetulkan dari daftar ini.

Hasil: node 250 lulus (10 baru) dan pytest 999 lulus. Di browser dengan backend asli: Single PDF, popup Perbesar di 1366 × 768, Text snip, Riwayat, dan Excel.

## Garis tabel yang pudar, formulir yang diisi tangan, dan tampilan Atas–bawah (v2.47.0, 2026-12-30)
Buku tanda terima 14 halaman hasil scan (formulir tercetak, diisi tangan) keluar sebagai pecahan tabel satu baris. Garisnya terlihat jelas oleh mata, tetapi di gambar hanya deretan titik abu-abu, dan kertasnya miring sekitar 1°.

- **Garis dicari dengan suara, bukan sambungan.** Detektor lama butuh garis yang utuh. `faint_rules.py` meluruskan halaman dulu, membagi lebarnya menjadi potongan pendek, dan menganggap sebuah posisi garis kalau sebagian besar potongannya bertinta. Garis kolom juga harus berdiri sendiri: di baris yang sebelahnya kosong pun garisnya tetap ada. Itu yang membedakannya dari tulisan yang sejajar ke bawah.
- **Detektor lama tetap diutamakan.** Yang baru hanya dipakai kalau tabel yang sama tidak terbaca (kurang dari 60% barisnya) atau ada kolom yang hilang. Karena itu dokumen yang sudah benar tidak berubah.
- **Baris yang selnya sebagian kosong tetap baris.** Baris "keterangan + nominal" dulu dianggap konteks lalu tidak tampil sama sekali. Sekarang dipertahankan kalau setinggi baris lain, memakai kolom teks dan nominal yang sama, dan bukan total. Di formulir dengan minimal 15 garis yang jaraknya sama dan tanpa nomor barang, setiap garis yang berisi tulisan menjadi satu baris.
- **Nama kolom yang terlalu pudar** diisi dari halaman lain hanya kalau formulirnya sama, dan dicatat di tabel (`header_from_other_pages`).
- **Tulisan pulpen biru terhapus sebagai stempel.** Baris tulisan yang rapat menyentuh tepi kotaknya di semua sisi, jadi lolos syarat "punya bingkai". Sekarang bingkainya harus berupa satu goresan yang mengelilingi, atau satu huruf besar setinggi capnya.
- **Memori habis karena nomor yang hilang.** Pemeriksaan nomor urut menulis setiap nomor di antara dua baris. Tanggal yang terbaca `15040126` di bawah nomor 1–9 membuatnya menulis 20 juta nomor dan server mati. Selisih di atas 200 sekarang dianggap jenis angka lain. Ini bisa terjadi di dokumen apa pun sejak sebelum v2.47.
- **Nominal bertitik** (`1.250.000`) sekarang dikenali sebagai kolom angka oleh pemeriksaan tanda kuning, jadi `2.400. C00` ditandai.
- **Atas–bawah** memakai satu kolom selebar kertas. Untuk dokumen campuran dipilih tab, bukan ditumpuk, supaya tidak perlu menggulir melewati pratinjau yang lain. Saat Hitung dibuka, panel tabelnya melebar penuh seperti biasa.

Batasan: isi tulisan tangan tetap sering salah baca dan sebagian tidak ditandai. Baris yang dicoret tetap ikut. Garis yang sama sekali tidak terlihat di gambar tidak bisa ditemukan.

Hasil: 14 dari 14 halaman contoh menjadi satu tabel dengan 6 kolom (sebelumnya 7, sebagian dengan baris yang hilang), dan waktu bacanya naik dari 119 menjadi 141 detik. Korpus 237 dokumen buatan tidak berubah.
Tes: node 254 lulus (4 baru) dan pytest 1014 lulus (15 baru). Di browser dengan backend asli: kedua tampilan, tab Digital dan Scan, Hitung yang ikut pindah tab, Perbesar, Riwayat, dan Digital / Scan dengan dokumen campuran.
