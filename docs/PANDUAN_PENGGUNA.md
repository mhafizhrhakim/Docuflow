# Panduan singkat DocuFlow

> Versi ringkas panduan ini tampil di aplikasi lewat tombol **? Panduan** dan bisa dicetak dari sana. Kalau salah satunya diubah, sesuaikan juga yang lain (`frontend/index.html`, elemen `#guide-dialog`).

DocuFlow mengambil tabel dari PDF (digital maupun hasil scan), file Word (.docx), dan gambar PNG/JPG supaya bisa dicek dan dipakai di Excel. Hasilnya membantu membaca dokumen, tetapi angka penting tetap harus dicocokkan dengan dokumen aslinya.

## 1. Mode kerja dan format file

- **Single PDF**: satu dokumen. Halaman digital dan halaman scan ditampilkan terpisah.
- **Multi-document**: beberapa dokumen sekaligus, masing-masing dalam satu kartu.
- **Digital / Scan**: satu dokumen, tetapi hanya halaman digital (paling cepat, tanpa OCR) atau hanya halaman scan.
- **🧮 Hitung** (tombol di atas tabel dan di tab Snip): beri label pada kolom atau sel, lalu cek perhitungan dan cocokkan dengan angka atau teks di dokumen. Lihat bagian 5.
- **✂ Snip**: mengambil isian tertentu (nomor dokumen, tanggal, total, dan lainnya) atau tabel tertentu dari banyak dokumen dengan menarik kotak di PDF. Lihat bagian 4.
- **Riwayat**: membuka lagi hasil 24 jam terakhir tanpa ekstraksi ulang.
- File yang bisa dibuka: PDF, Word (.docx), PNG, dan JPG. Word dan gambar diubah dulu ke PDF dalam beberapa detik, lalu diproses seperti PDF biasa. Untuk dokumen Google Docs, unduh dulu lewat *File > Download > Microsoft Word (.docx)* atau PDF, lalu unggah filenya.

## 2. Arti tanda kuning

- **Baris berlatar kuning**: baris ini harus dicocokkan dengan PDF.
- **Sel bergaris oranye**: sel yang diragukan, misalnya angka yang dibaca ulang, sel kosong di kolom angka, atau hasil OCR yang kurang meyakinkan.
- Tanda kuning tidak berarti datanya salah, tetapi harus dicek sebelum dipakai.
- Klik sebuah baris untuk melihat letaknya di pratinjau PDF. Zoom tidak berubah.
- **Kolom Paraf, TTD, Tanda tangan, atau Signature** berisi ✓ kalau ada coretan paraf atau tanda tangan di sel itu, dan kosong kalau tidak ada. Bacaan OCR aslinya (misalnya "WM") muncul saat kursor diarahkan ke sel. Kolom *Diketahui oleh* dan *Disetujui oleh* tidak diubah karena kadang berisi nama.

## 3. Koreksi, nama tabel, dan Saran

- **Mengubah sel atau header**: klik dua kali, ketik, lalu tekan Enter. Tekan Esc untuk batal.
- **Mengganti nama tabel**: klik ✎ di judul tabel, ketik nama baru, lalu tekan Enter. Kosongkan untuk kembali ke nama otomatis.
- **Nama otomatis** diambil dari judul yang tercetak di atas tabel (berlabel *dari dokumen*). Kalau tabel tidak punya judul, namanya disusun dari nama kolom (berlabel *dari nama kolom*).
- **Saran (n)** muncul di atas tabel scan kalau ada kata yang kemungkinan salah baca. Kata itu dicari dari teks yang berulang di dokumen yang sama. Contohnya, kalau 40 baris bertuliskan *Ordered from catalog* dan satu baris terbaca *Ordered trom catalog*, aplikasi menyarankan mengganti *trom* dengan *from*.
- Kata yang disarankan diberi garis bawah ungu putus-putus. Klik kata itu, lalu pilih *Ganti* (sel ini saja), *Ganti semua* (semua sel dengan saran yang sama di semua halaman), atau *Abaikan*. Di daftar Saran, *Lihat* membuka sel berikutnya dan menyorot asalnya di PDF supaya bisa dicek dulu.
- Angka tidak pernah disarankan, karena selisih angka bisa menjadi temuan audit. Angka tetap dicek lewat tanda kuning. Tidak ada kata yang diganti sebelum *Ganti* dipilih. Penggantian yang sudah disetujui diingat browser ini untuk dokumen berikutnya di kolom yang sama.
- Koreksi dan nama tabel ikut tersimpan di ekspor dan Riwayat.

### Mengubah susunan tabel

Kalau kolom atau baris tabel tidak pas dengan dokumen, perbaiki susunannya langsung di tabel. Klik kanan sel yang bermasalah (atau arahkan kursor ke sel lalu klik tombol ⋯ di pojoknya). Menu yang muncul berisi:

- **Baris**: sisipkan baris di atas atau di bawah, gabungkan dengan baris di atas (untuk keterangan yang terpotong ke baris baru), pisahkan baris (kalau dua baris terbaca menjadi satu sel berisi dua baris teks), atau hapus baris.
- **Kolom**: sisipkan kolom di kiri atau di kanan, atau hapus kolom.
- **Header**: jadikan baris ini header, jadikan header kembali baris data, atau tambah baris header kosong.
- **Rapikan isi**: *Pisahkan isi kolom…* memecah satu kolom menjadi dua, misalnya "2 sets" menjadi "2" dan "sets". Pilih titik pisahnya, lihat contohnya, beri nama kolom kalau perlu, lalu klik *Pisahkan kolom*. *Gabung dengan kolom kanan* menyatukan dua kolom. *Geser sel ke kanan/kiri* memindahkan isi sel yang masuk ke kolom sebelahnya.
- **Tabel**: *Ambil ulang tabel ini dari PDF* (lihat di bawah), atau hapus tabel yang sebenarnya bukan tabel.

Setelah tabel diubah, muncul label *Diubah manual* di judul tabel, dan sel yang diubah diberi segitiga biru kecil di pojok kanan atas. Klik *↶ Urungkan* atau tekan Ctrl+Z untuk membatalkan langkah terakhir, *↷ Ulangi* atau Ctrl+Y untuk mengulanginya, dan *Kembalikan ke hasil asli* untuk membuang semua perubahan di tabel itu. Susunan baru ikut ke Salin, ekspor, dan Riwayat.

### Pilih area tabel

Dipakai kalau tabel tidak terdeteksi sama sekali, atau terdeteksi tapi kolomnya berantakan.

1. Klik **⬚ Pilih area tabel** di toolbar pratinjau (atau tombol *Pilih area tabel di PDF* di pesan "Tidak ada tabel terdeteksi").
2. Tarik kotak di sekeliling tabel pada pratinjau. Garis biru putus-putus adalah batas kolom yang diusulkan.
3. Geser garis biru kalau batas kolomnya kurang pas. Klik dua kali di dalam kotak untuk menambah garis, atau tarik garis keluar kotak untuk menghapusnya. Kotak juga bisa digeser dan diubah ukurannya lewat titik di sisinya.
4. Hasilnya langsung terlihat di panel tabel. Centang *Baris pertama jadi header* kalau baris teratas berisi judul kolom.
5. Klik **Ambil tabel**. Tabel ditambahkan ke halaman itu dan bisa dirapikan lagi lewat menu klik kanan. Klik *Batal* atau tekan Esc untuk keluar tanpa menyimpan.

Kalau kotak yang ditarik dari toolbar menimpa tabel yang sudah terdeteksi, muncul label *⚠ Kotak ini menimpa Tabel N* dan garis kolomnya langsung mengikuti kolom tabel itu. Tombolnya jadi dua: **Ganti Tabel N** mengganti tabel lama dengan hasil baru, dan **Tambah sebagai tabel baru** menyimpan keduanya. Pilih *Ganti* supaya isi tabel tidak dobel di Excel.

### Ambil ulang tabel yang salah

Dipakai kalau tabel sudah terdeteksi tapi kolomnya tergabung, ada yang hilang, atau bergeser.

1. Klik kanan sel mana saja di tabel itu, lalu pilih **↻ Ambil ulang tabel ini dari PDF**.
2. Kotak langsung terpasang di posisi tabel itu pada pratinjau, dan garis kolomnya mengikuti kolom tabel lama. Simbol mata uang yang terpisah (misalnya "¥") tetap ikut angka di kanannya.
3. Geser garis yang salah, klik dua kali di dalam kotak untuk menambah garis yang kurang, atau tarik garis keluar kotak untuk menghapusnya. Hasilnya langsung terlihat di panel tabel dengan judul *Pengganti Tabel N*.
4. Klik **Ganti Tabel N**. Tabel lama diganti di tempat yang sama, jadi nomornya tidak berubah dan tidak ada data dobel. Judul kolom tabel lama ikut dipakai kalau jumlah kolomnya sama.
5. Kalau hasilnya salah, klik *Urungkan* di notifikasi, tekan Ctrl+Z, atau klik *Kembalikan ke hasil asli* di judul tabel.

Kalau tabel lama sudah pernah diubah manual, aplikasi bertanya dulu sebelum mengganti, karena perubahan itu ikut terganti. Pilihannya *Batal*, *Tambah sebagai tabel baru*, atau *Ganti Tabel N*.

Tabel dari area pilihan disusun dari teks yang sudah dibaca, jadi tidak ada OCR ulang. Sel yang dibaca OCR dengan yakin rendah tetap diberi tanda kuning, sama seperti tabel hasil deteksi, jadi cocokkan sel itu dengan PDF-nya. Hasil yang dibuka dari Riwayat versi lama (sebelum v2.39) belum menyimpan teks OCR beserta tingkat keyakinannya, jadi PDF perlu diekstrak ulang dulu supaya fitur ini lengkap.

## 4. Snip: ambil isian dan tabel pilihan

Tab **✂ Snip** dipakai kalau yang dibutuhkan bukan seluruh tabel, tetapi isian tertentu dari banyak dokumen, misalnya nomor invoice, tanggal, dan total dari 20 invoice, atau satu tabel tertentu dari tiap dokumen. Ada dua jenis: **Text snip** untuk teks dan **Table snip** untuk tabel. Pilih di kiri atas.

### Menambah dokumen

- Klik **＋ Tambah dokumen** (bisa beberapa sekaligus). Formatnya sama dengan tab lain: PDF, Word (.docx), PNG, dan JPG.
- Dokumen yang sudah selesai diekstrak di Single PDF bisa dipakai tanpa OCR ulang: klik **Pakai dokumen dari Single PDF**, atau di Single PDF klik **✂ Buka di Snip** (halaman yang sedang dibuka ikut terbawa). Kalau dokumen itu diekstrak di mode *Digital / Scan* dengan halaman digital saja, Snip memprosesnya lagi dengan OCR supaya halaman scan juga bisa diambil.
- Dokumen diproses satu per satu di belakang layar. Statusnya terlihat di kolom Dokumen: *Antre*, *Diproses* atau *OCR* dengan persentase, lalu *Siap*. Dokumen yang sudah *Siap* bisa langsung dipakai walaupun yang lain masih diproses.
- Pindah dokumen dengan tombol ‹ › di bar atas, atau klik nama dokumen di tabel.

### Text snip

1. Atur kolomnya dulu. Kolom awal: *Nomor dokumen*, *Tanggal*, *Total*. Klik judul kolom untuk mengganti namanya, **＋ Kolom** untuk menambah, ✕ untuk menghapus (ada konfirmasi kalau kolomnya sudah berisi).
2. Pilih tipe kolom di bawah judulnya: **Teks**, **Tanggal**, atau **Angka**.
3. Sel yang bergaris biru putus-putus adalah sel aktif. Tarik kotak di sekitar teks di PDF; isinya masuk ke sel itu dan sel aktif pindah ke kolom berikutnya. Setelah kolom terakhir, dokumen berikutnya yang sudah *Siap* dibuka otomatis.
4. Isian yang memang tidak ada di dokumen itu: klik **Lewati sel ini**. Selnya bertuliskan *dilewati*, dan di Excel dibiarkan kosong dengan catatan.
5. Salah ambil: tekan Ctrl+Z (Ctrl+Y untuk mengulang), atau klik sel mana saja lalu tarik kotak lagi. Delete mengosongkan sel aktif. Klik dua kali sel untuk mengetik isinya sendiri.

Klik sel yang sudah terisi untuk melihat asalnya: dokumen dan halamannya dibuka, kotak asalnya berwarna biru, dan isian lain di halaman itu bergaris hijau dengan nama kolomnya. Arahkan kursor ke sel untuk melihat nama file, halaman, dan cara angkanya dibaca (misalnya *Dibaca 1250000.5 (Rp)*).

Tanda di sel:

- **Kuning**: dibaca OCR dengan yakin rendah. Cocokkan dengan PDF.
- **Garis bawah merah**: di kolom Angka atau Tanggal, isinya tidak terbaca sebagai angka atau tanggal. Di Excel tetap masuk sebagai teks apa adanya.

Pembacaan angka mengikuti cara angka itu dicetak. "Rp 1.250.000,50" dibaca 1250000,5; "¥ 980,000" dibaca 980000; "(3,500)" dibaca minus 3500; "12.500" dibaca dua belas ribu lima ratus. Angka lebih dari 15 digit (nomor rekening, NIK, nomor referensi) tetap teks supaya digit terakhirnya tidak berubah di Excel. Tanggal bisa ditulis dengan nama bulan Indonesia atau Inggris ("2 Desember 2026", "14 Nov 2026", "Nov 14, 2026") maupun angka. Tanggal angka dibaca hari dulu, seperti di Indonesia: "14/11/2026" atau "14.11.2026". Format bulan dulu ala Amerika ("11/14/2026") tidak ditebak dan tetap teks.

### Table snip

1. Pilih **Table snip**, lalu tarik kotak di sekitar tabel di PDF.
2. Garis kolom biru langsung disarankan. Geser garis yang salah, klik dua kali di dalam kotak untuk menambah garis, atau tarik garis keluar kotak untuk menghapusnya. Hasilnya terlihat di kartu *Table snip baru*.
3. Centang **Baris pertama jadi header** kalau baris paling atas di kotak adalah judul kolom.
4. Klik **Simpan snip**. Tabelnya masuk ke daftar *Tersimpan* dan kotak hijaunya tetap terlihat di PDF.

Table snip yang tersimpan bisa dirapikan lewat klik kanan sel, sama seperti tabel hasil ekstraksi (sisip atau hapus kolom, pisah isi kolom, jadikan baris header, dan seterusnya), termasuk Ctrl+Z. Tombol di kartunya: **Lihat di PDF**, **Salin**, dan **Hapus** (bisa diurungkan lewat notifikasi).

### Salin, ekspor, dan sesi

- **Salin** menyalin grid Text snip (atau semua Table snip kalau sedang di Table snip) untuk ditempel di Excel.
- **⇩ Ekspor Excel** membuat satu file berisi sheet *Text snip* dan satu sheet per Table snip. Di sheet *Text snip*, kolom Angka berisi angka asli (bisa langsung dijumlah; mata uang tetap tampil lewat format sel) dan kolom Tanggal berisi tanggal Excel. Setiap sel punya catatan (comment) berisi nama file dan halaman asalnya, jadi bisa ditelusuri tanpa membuka DocuFlow. Sel yang kuning di aplikasi juga kuning di Excel.
- Sesi Snip tersimpan otomatis di browser ini selama 24 jam: kolom, isi sel, dan Table snip tetap ada walaupun halaman ditutup. Dokumennya disimpan di Riwayat dengan label *Snip*; kalau dokumen itu sudah lewat 24 jam di Riwayat, isi yang sudah diambil tetap ada tetapi asalnya tidak bisa ditampilkan lagi.
- **Sesi baru** mengosongkan Snip. Riwayat tidak ikut terhapus.

## 5. 🧮 Hitung: cek perhitungan dan cocokkan

Hitung dipakai untuk mengecek apakah angka di dokumen benar, misalnya Qty × Harga sama dengan Jumlah di tiap baris, jumlah kolom sama dengan Subtotal, Subtotal × 11% sama dengan PPN, dan Subtotal + PPN sama dengan Total. Bisa juga untuk mencocokkan teks, misalnya nomor PO di beberapa invoice.

Tombol **🧮 Hitung** ada di atas tabel halaman digital dan scan (Single PDF, Digital / Scan, dan dokumen Single PDF yang dibuka dari Riwayat) dan di bar tab Snip. Selama Hitung aktif, panel tabelnya melebar penuh supaya kolom hasil terlihat. Klik lagi tombolnya atau tekan Esc untuk keluar.

### Memberi label

- **Satu kolom**: klik judul kolomnya. Kolom itu mendapat label berikutnya (A, B, C, dan seterusnya) dan berwarna.
- **Satu sel**: klik selnya, misalnya angka Subtotal.
- **Beberapa sel jadi satu label**: tahan Ctrl lalu klik sel-selnya satu per satu. Selama masih memilih, Ctrl + klik lagi sel yang sama untuk mengeluarkannya.
- Di tab Snip, kolom Text snip berarti satu nilai per dokumen, jadi Total dari 10 penawaran bisa dijumlah atau dicocokkan.
- Label bisa diambil dari tabel mana saja dan halaman mana saja di dokumen yang sama. Daftar label ada di panel Hitung; klik label untuk memasukkannya ke rumus, ✕ untuk menghapusnya.

Selama Hitung aktif, klik di tabel dipakai untuk memberi label, jadi isi sel tidak bisa diubah. Matikan Hitung dulu kalau mau mengoreksi sel.

### Menyusun cek

1. Klik kotak **Rumus**, lalu klik kolom atau sel dan tombol **+ − × ÷ ( ) Σ %**. Bisa juga diketik: huruf label, angka, dan tanda `+ - * /`. Contoh: `D*11%`.
2. Klik kotak **cocokkan dengan** (atau tekan Tab), lalu isi sisi yang dicocokkan, biasanya angka yang tercetak di dokumen. Kotak ini boleh dikosongkan kalau hanya ingin melihat hasil hitungnya.
3. Hasilnya langsung terlihat di bawah rumus. Klik **Simpan cek** atau tekan Enter.

Aturan hitungnya:

- × dan ÷ dihitung dulu, baru + dan −. Rumus boleh panjang dan pakai kurung, dan kedua sisi boleh berupa rumus, misalnya `A + B − C = D − E`.
- **Kolom dengan kolom dihitung per baris.** `A × B` cocokkan dengan `C` berarti setiap baris dicek sendiri. Di tabel muncul dua kolom tambahan: hasil hitungan dan *Cek* (✓ atau ✗ dengan selisihnya), dan baris yang beda diberi warna merah.
- **Σ** menjumlah satu kolom atau satu label berisi beberapa sel: `Σ(C)` cocokkan dengan `D`.
- Satu sel yang dipakai bersama kolom berlaku untuk semua baris, misalnya `A × K` dengan K satu sel kurs.
- **%** berarti dibagi seratus: `D × 11%`.
- Selisih 1 pada digit terakhir yang tercetak dianggap pembulatan: 1 untuk angka bulat, 0,01 untuk angka dengan dua desimal.
- Sel yang bukan angka (misalnya "N/A" atau "Included") tidak pernah dianggap 0. Cek itu ditandai *tidak bisa dicek* dengan nama barisnya. Sel kosong dilewati.
- Dua kolom dengan jumlah baris berbeda tidak dihitung per baris, dan pembagian dengan nol ditandai.

### Mencocokkan teks dan tanggal

Kalau kedua sisi hanya satu label (`B = C`) dan isinya bukan angka, isinya dicocokkan sebagai teks atau tanggal:

- **✓ sama**: isinya sama persis.
- **≈ mirip**: hanya beda huruf besar-kecil, spasi, atau tanda baca, misalnya "PT. Contoh Jaya" dan "PT CONTOH JAYA". Ditandai kuning supaya auditor yang memutuskan.
- **✗ beda**: bagian yang beda disorot di daftar angkanya.
- Tanggal yang ditulis berbeda tetapi harinya sama dianggap cocok, misalnya "14 Nov 2026" dan "14/11/2026".

Di tab Snip, kolom bertipe Teks selalu dicocokkan sebagai teks, walaupun isinya berupa angka (misalnya nomor PO "00123").

### Hasil hitung

Setiap cek yang disimpan muncul di daftar **Hasil hitung** dengan tanda ✓ cocok, ✗ beda, ≈ mirip, atau ! tidak bisa dicek.

- **Lihat**: menandai cek itu di tabel dan di PDF (baris yang beda diberi kotak merah), dan membuka halaman tempat bedanya.
- **Angka**: membuka angka yang dipakai beserta cara bacanya, misalnya *"145,000" dibaca 145,000*. Hilangkan centang pada angka atau baris yang tidak seharusnya ikut, misalnya baris Total yang ikut terbaca di dalam kolom.
- **✕**: menghapus cek, bisa diurungkan dari pesan di atas daftar.

Cek ikut tersimpan bersama dokumennya: di Riwayat untuk Single PDF, dan di sesi Snip untuk tab Snip.

### Sheet Pengecekan di Excel

Saat **Ekspor dokumen → Excel** (atau **⇩ Ekspor Excel** di tab Snip), semua cek masuk ke sheet **Pengecekan**. Angka yang dipakai ditulis di sheet itu, dan kolom *Hitungan*, *Dokumen*, *Cek*, dan *Selisih* berisi rumus Excel asli (misalnya `=B9*C9`, `=SUMPRODUCT(...)`, `=IF(ABS(...)<=1,"✓","✗")`), jadi reviewer bisa menelusuri dan menghitung ulang di Excel. Untuk Σ ada kolom *Ikut*: ubah menjadi 0 untuk mengeluarkan angka dari jumlah. Cocok-tidaknya teks ditulis sesuai hasil DocuFlow, karena "mirip" tidak punya rumus Excel.

Hitung belum ada di Multi-document. Untuk mengecek salah satu dokumennya, buka dokumen itu di Single PDF.

## 6. Salin dan ekspor

- **Salin ▾**: pilih *Semua tabel di halaman ini* atau *Baris terpilih* (centang barisnya dulu), lalu tempel langsung di Excel.
- **Ekspor ▾** di atas tabel: hanya halaman yang sedang dibuka. Pilihannya CSV, Excel yang mirip dokumen (ditambah sheet data), atau *Excel baris terpilih*.
- **Ekspor dokumen** (Single PDF dan Riwayat): Excel dengan sheet *Daftar Isi* dan satu sheet per halaman. Untuk CSV, setiap halaman menjadi satu file yang dikemas dalam ZIP.
- **Ekspor hasil gabungan** (Multi-document): satu sheet per dokumen, dinamai sesuai nama filenya.
- **⤢ Perbesar** membuka tabel dalam popup selebar setengah layar, berdampingan dengan halaman PDF-nya. Tabel digital terbuka di kiri dan tabel scan di kanan; di Multi-document, tabel terbuka di sisi kartunya. Di layar yang lebarnya di bawah 1100 px hanya tabelnya yang terbuka. Tutup dengan ✕, ⤡ Kecilkan, atau Esc.

## 7. Pratinjau dan keyboard

Klik pratinjau atau tabel untuk memilih panel. Panel yang aktif diberi garis biru, dan tombol keyboard bekerja di panel itu seperti di Adobe Acrobat. Tombol ini tidak aktif saat sedang mengetik di kotak Cari, kotak nomor halaman, atau saat mengubah sel. Kalau tabel sedang dibuka dengan ⤢ Perbesar, tombolnya bekerja di popup itu.

| Tombol | Fungsi |
| --- | --- |
| ← / → (atau Page Up / Page Down) | halaman sebelumnya / berikutnya |
| Home / End | halaman pertama / terakhir di kelompok itu (digital, scan, atau dokumen) |
| Ctrl + = / Ctrl + − | perbesar / perkecil pratinjau (25%–800%) |
| Ctrl + 0 | kembali pas selebar panel (100%) |
| Esc | menutup menu atau popup ⤢ Perbesar |

- **Mouse**: tarik pratinjau untuk menggeser, Ctrl + scroll untuk zoom di posisi kursor.
- **Touchpad**: cubit untuk zoom di posisi jari, geser dua jari untuk menggeser.
- Zoom tidak berubah saat pindah halaman atau saat asal sebuah sel disorot.
- Pada zoom yang sangat besar, gambar sedikit kurang tajam. Ini supaya browser tidak kehabisan memori.

## 8. Riwayat

- Setiap ekstraksi yang berhasil tersimpan otomatis dan terhapus 24 jam setelah diekstrak.
- **Buka** menampilkan hasil di layar asalnya. Dokumen dari Single PDF atau Digital / Scan terbuka di Single PDF (digital di kiri, scan di kanan), dan dokumen dari Multi-document terbuka sebagai kartu. Dokumen tidak diekstrak ulang, dan perubahan sel ikut tersimpan.
- Riwayat hanya ada di browser dan komputer tempat dokumen diekstrak. Kalau satu akun Windows dipakai bergantian, hapus dokumen rahasia setelah selesai.
- **Hapus** membuang dokumen dari browser sekaligus dari cache di server.

## 9. Batasan yang perlu dicek manual

- **Tulisan tangan** tidak dibaca. Di kolom Paraf/TTD, aplikasi hanya menandai ada (✓) atau tidaknya coretan.
- **Teks yang tertutup stempel atau coretan** bisa tidak terbaca. Stempel biru atau merah pada scan berwarna dihapus sebelum dibaca, tetapi pada scan hitam-putih atau grayscale stempel menyatu dengan teks. Baris yang terkena stempel atau coretan selalu ditandai kuning, dan nomor barangnya tetap muncul walaupun isinya tidak terbaca.
- **Tabel tanpa garis yang barisnya diawali teks biasa** (bukan nomor atau kode) hanya terdeteksi kalau header-nya bergaris bawah atau berwarna latar. Kalau header-nya juga polos, tabel seperti itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- **Scan yang buram atau miring** bisa menghasilkan salah ketik, misalnya huruf O tertukar dengan angka 0, atau angka 1 dengan huruf l.
- **Tanda baca di deskripsi panjang** pada scan yang jelek (100 DPI, buram, atau JPEG yang sangat terkompresi) bisa salah baca tanpa tanda kuning, misalnya koma terbaca titik, spasi hilang, atau tanda inci (") terbaca derajat (°). Qty, harga, jumlah, dan kode tetap dicek silang, tetapi tanda baca tidak bisa dicek otomatis.
- **PDF atau Word berpassword** tidak bisa dibuka. Format Word lama (.doc) belum didukung, jadi simpan ulang sebagai .docx.
- **Foto HP** yang diambil dari samping, gelap, atau kertasnya melengkung bisa berantakan hasilnya.
- **Word dengan font khusus** bisa sedikit bergeser tata letaknya setelah diubah ke PDF, tetapi isi tabelnya tetap terbaca.

## 10. Tips scan dan foto

- Scan dalam mode **berwarna**, 200–300 DPI.
- Letakkan kertas lurus di pemindai, miringnya tidak lebih dari 1°. Pada tabel yang tidak punya garis kolom, scan yang miring 2–3° bisa membuat dua kolom tergabung tanpa tanda kuning. Tabel bergaris hampir tidak terpengaruh.
- Dengan scan berwarna, stempel biru atau merah bisa dihapus otomatis sehingga teks di bawahnya tetap terbaca. Kalau bisa, usahakan stempel tidak menutupi tabel.
- Di bawah 150 DPI, pada scan yang buram, atau pada JPEG yang sangat terkompresi, huruf dan tanda baca di deskripsi mulai sering salah baca.
- Untuk foto HP: taruh kertas di permukaan rata, foto tegak lurus dari atas di tempat terang tanpa bayangan, dan pastikan seluruh tabel masuk ke dalam foto.

## 11. Arti pesan di halaman

- **Halaman kosong**: halaman scan tanpa tulisan, misalnya sisi belakang kertas pada scan bolak-balik. Ini bukan kegagalan.
- **Halaman terputar**: halaman scan terbaca dalam posisi tidur (terputar 90°). Putar halaman itu di PDF (menu Rotate di Adobe Reader atau Microsoft Edge), simpan, lalu unggah lagi.
- **Tidak ada teks yang terbaca**: cetakan terlalu pudar atau terlalu gelap. Scan ulang dalam mode berwarna 200–300 DPI.
- **PERHATIAN: file PDF rusak/terpotong**: file belum terunduh dengan lengkap, misalnya lampiran email atau unduhan yang terputus. Yang tampil hanya bagian yang masih terbaca. Unduh ulang file aslinya sebelum hasilnya dipakai untuk audit. Di Multi-document, kartu file seperti ini gagal dengan pesan yang sama.
- **Gambar terlalu besar**: foto di atas sekitar 180 megapiksel, misalnya dari mode 200 MP di HP. Foto ulang dengan resolusi kamera biasa.
- **OCR gagal**: unggah ulang sekali. Kalau masih gagal, laporkan ke IT dengan menyebutkan nama file dan jamnya. Penyebabnya tercatat di log server.
