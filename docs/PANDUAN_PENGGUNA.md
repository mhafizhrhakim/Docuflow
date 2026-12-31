# Panduan singkat DocuFlow

> Versi ringkas panduan ini tampil di aplikasi lewat tombol **? Panduan** dan bisa dicetak dari sana. Kalau salah satunya diubah, sesuaikan juga yang lain (`frontend/index.html`, elemen `#guide-dialog`).

DocuFlow mengambil tabel dari PDF (digital maupun hasil scan), file Word (.docx), dan gambar PNG/JPG supaya bisa dicek dan dipakai di Excel. Hasilnya membantu membaca dokumen, tetapi angka penting tetap harus dicocokkan dengan dokumen aslinya.

## 1. Mode kerja dan format file

- **Single PDF**: satu dokumen. Halaman digital dan halaman scan ditampilkan terpisah. Tampilannya bisa dipilih di kanan atas:
  - **Kiri–kanan**: halaman digital di kiri, halaman scan di kanan.
  - **Atas–bawah**: pratinjau di atas dan hasilnya tepat di bawahnya, selebar kertasnya. Kalau dokumennya campuran, pilih tab *Digital* atau *Scan* di atas pratinjau. Tabel dengan banyak kolom otomatis dilebarkan. Pilihan ini diingat untuk dokumen berikutnya.
- **Multi-document**: beberapa dokumen sekaligus, masing-masing dalam satu kartu.
- **Digital / Scan**: satu dokumen, tetapi hanya halaman digital (paling cepat, tanpa OCR) atau hanya halaman scan. Dokumen campuran boleh dipakai: yang muncul hanya jenis yang dipilih, dan di atasnya tertulis berapa halaman yang tidak ditampilkan beserta tombol untuk membukanya.
- **🧮 Hitung** (tombol di atas tabel dan di tab Snip): beri label pada kolom atau sel, lalu cek perhitungan dan cocokkan dengan angka atau teks di dokumen. Lihat bagian 5.
- **✂ Snip**: mengambil isian tertentu (nomor dokumen, tanggal, total, dan lainnya) atau tabel tertentu dari banyak dokumen dengan menarik kotak di PDF. Lihat bagian 4.
- **Riwayat**: membuka lagi hasil 24 jam terakhir tanpa ekstraksi ulang.
- File yang bisa dibuka: PDF, Word (.docx), PNG, dan JPG. Word dan gambar diubah dulu ke PDF dalam beberapa detik, lalu diproses seperti PDF biasa. Untuk dokumen Google Docs, unduh dulu lewat *File > Download > Microsoft Word (.docx)* atau PDF, lalu unggah filenya.

### Membuka file dengan ditarik

Selain lewat tombol **＋ Pilih dokumen**, file bisa ditarik dari folder (atau dari lampiran email yang sudah disimpan) lalu dilepas di mana saja di halaman DocuFlow. File dibuka di tab yang sedang aktif:

- **Single PDF** dan **Digital / Scan** membuka satu dokumen. Kalau yang dilepas beberapa file, aplikasi menawarkan membuka semuanya di Multi-document, atau file pertama saja.
- **Multi-document** membuka semuanya. Kalau sudah ada dokumen yang terbuka, pilih *Tambahkan* atau *Ganti semua*.
- **Snip** menambahkan dokumennya ke sesi yang sedang berjalan.
- **Riwayat** memulai ekstraksi baru di Single PDF.

Kalau masih ada dokumen yang terbuka, aplikasi bertanya dulu sebelum menggantinya. Hasil dokumen yang ditutup tetap ada di Riwayat. File dengan format lain dan folder dilewati, dengan pesan yang menyebut namanya.

## 2. Arti tanda kuning

- **Baris berlatar kuning**: baris ini harus dicocokkan dengan PDF.
- **Sel bergaris oranye**: sel yang diragukan, misalnya angka yang dibaca ulang, sel kosong di kolom angka, atau hasil OCR yang kurang meyakinkan.
- Tanda kuning tidak berarti datanya salah, tetapi harus dicek sebelum dipakai.
- Klik sebuah baris untuk melihat letaknya di pratinjau PDF. Zoom tidak berubah.
- **Baris "↑ lanjutan barang terakhir hal. N"** di atas barang pertama berisi sisa deskripsi barang dari halaman sebelumnya. Di layar teksnya tetap di halaman tempat ia tercetak supaya bisa dicocokkan dengan PDF. Di *Ekspor dokumen* teks itu disambung ke barangnya.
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

### Menggabungkan beberapa sel jadi satu

Dipakai kalau satu isi di dokumen terpecah ke beberapa sel, misalnya nama barang yang terbaca jadi tiga baris.

1. Tarik mouse dari sel awal ke sel akhir, ke samping, ke bawah, atau keduanya. Bisa juga klik sel awal lalu tahan Shift dan klik sel akhir.
2. Muncul bar kecil di dekat sel yang terpilih. Klik **Gabungkan 3 sel** (angkanya mengikuti jumlah sel yang dipilih).

Isinya disatukan di sel pertama. Sel yang bersebelahan disambung dengan spasi, dan sel di bawahnya menjadi baris teks baru di sel itu. Tidak ada isi yang dibuang, termasuk isi yang sama. Baris yang jadi kosong ikut hilang. Kalau di baris itu kolom lain masih berisi, misalnya Qty, barisnya tetap ada.

Kalau sel yang dipilih berisi dua angka atau lebih, DocuFlow bertanya dulu, karena angka yang disatukan jadi teks dan tidak ikut dijumlah.

Ctrl+Z mengurungkan. *Pisahkan baris* di menu klik kanan memecah lagi sel yang berisi beberapa baris teks. Bar yang sama juga menampilkan jumlah angka di sel yang terpilih, dan tombol **Salin** (atau Ctrl+C) menyalin sel itu saja.

Di header, memilih beberapa sel lalu **Gabung header** membuat satu judul di atas beberapa kolom, misalnya "Harga" di atas "Satuan" dan "Total". **Pisahkan** mengembalikannya.

### Atur garis tabel di PDF

Dipakai kalau kolom atau baris hasilnya tidak pas dengan dokumen: dua kolom tergabung, satu kolom terpecah, satu barang terpisah jadi beberapa baris, atau header-nya bertingkat.

1. Klik **▦ Atur garis** di judul tabel (atau klik kanan tabelnya → *Atur garis tabel di PDF*). Garis tabel muncul di atas PDF, persis seperti susunan hasil sekarang.
2. Geser garis yang salah. Tabel di panel langsung ikut berubah, dan sel yang isinya berubah diberi warna biru.
3. Klik **＋ Garis kolom** atau **＋ Garis baris**, lalu klik di tabel pada PDF untuk memecah kolom atau baris. Untuk menyatukan, klik garisnya lalu tekan Delete (atau klik ✕).
4. Salah geser: Ctrl+Z atau **↶** membatalkan langkah terakhir, Ctrl+Y atau **↷** mengulanginya.
5. Klik **Selesai**. Semuanya tercatat sebagai satu perubahan, jadi bisa diurungkan dengan Ctrl+Z.

**Header.** Garis kuning tebal adalah batas header: semua di atasnya jadi header, semua di bawahnya jadi data. Tarik ke bawah kalau header-nya lebih dari satu baris, atau ke tepi atas kalau tabelnya tanpa header.

**Header bertingkat.** Di area header, setiap ruas garis bisa diklik sendiri. Klik ruas di antara dua judul untuk menyatukannya, misalnya "Harga" di atas "Satuan" dan "Total". Ruas yang mati terlihat putus-putus, dan klik lagi memisahkannya. DocuFlow menebak susunan awalnya dari garis yang tercetak di dokumen. Di Excel, sheet yang mirip dokumen memakai header bertingkat yang sama, sedangkan sheet *Data* memakai satu baris judul seperti "Harga › Satuan".

**Tabel terpotong.** Tarik tepi kotaknya untuk memasukkan baris yang terlewat. Yang tertinggal di luar kotak disebut di atas pratinjau, jadi tidak ada yang hilang diam-diam.

Yang perlu diingat:

- Isi yang sudah diketik atau dikoreksi tetap dipakai.
- Garis memisahkan kata, tidak memotong kata. Kalau dua isi terbaca sebagai satu kata, perbaiki dengan mengetik di selnya.
- Kalau satu sel jadi berisi dua angka, muncul peringatan, karena sel itu tidak ikut dijumlah.
- Pindah halaman menyimpan susunan yang sudah diubah. *Batal* membuangnya.
- Paling nyaman sambil membuka **⤢ Perbesar**: PDF dan tabelnya terlihat berdampingan.

### Urungkan dan kembali ke hasil asli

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
- **Total satu kolom**: klik judul kolomnya, lalu **Σ Jumlahkan** (lihat *Menjumlah satu kolom* di bawah).
- **Jumlah rentang**: tarik dari sel awal ke sel akhir (lihat *Menjumlah dari sel ini sampai sel itu* di bawah).
- **Beberapa sel jadi satu label**: tahan Ctrl lalu klik sel-selnya satu per satu. Selama masih memilih, Ctrl + klik lagi sel yang sama untuk mengeluarkannya.
- **Total yang tercetak di bawah tabel** juga bisa diklik dan dipakai seperti sel biasa.
- Di tab Snip, kolom Text snip berarti satu nilai per dokumen, jadi Total dari 10 penawaran bisa dijumlah atau dicocokkan.
- Label bisa diambil dari tabel mana saja dan halaman mana saja di dokumen yang sama. Daftar label ada di panel Hitung; klik label untuk memasukkannya ke rumus, ✕ untuk menghapusnya.

### Salah klik: urungkan dan ulangi

Selama Hitung aktif, Ctrl+Z (atau tombol **↶** di panel) membatalkan langkah terakhir: label yang baru dibuat, tanda di rumus, cek yang disimpan atau dihapus, dan centang di **Rincian**. Ctrl+Y, Ctrl+Shift+Z, atau tombol **↷** mengulanginya. Bisa ditekan berkali-kali sampai kembali ke awal.

Perubahan isi tabel tidak ikut terurungkan. Untuk itu, matikan Hitung dulu, baru tekan Ctrl+Z.

### Menjumlah satu kolom

1. Klik judul kolomnya, misalnya Qty. Di dekat judul itu muncul tombol **Σ Jumlahkan** beserta jumlahnya, misalnya *54 angka, jumlah 3,344*. Kalau tabelnya bersambung, yang dihitung semua halamannya.
2. Klik tombol itu, atau **Σ Jumlahkan** di panel. Rumusnya menjadi `Σ(A)`, dan kotak **cocokkan dengan** langsung aktif.
3. Klik angka yang seharusnya sama, misalnya Total yang tercetak, lalu **Simpan cek** atau Enter.

- Tombol di panel juga menjumlah rumus yang sudah disusun: `A × B` menjadi `Σ(A × B)`. Angka tunggal tidak ikut dikalikan jumlah baris: `D + A` menjadi `D + Σ(A)`.
- Kalau jumlah satu kolom perlu ditambah kolom lain, tekan **+**, klik judul kolom berikutnya, lalu **Σ Jumlahkan** lagi.
- Cara lama tetap bisa: klik **Σ Jumlahkan** dulu, baru kolomnya, lalu tutup kurungnya.

### Menjumlah dari sel ini sampai sel itu

1. Dengan Hitung aktif, tarik mouse dari sel awal ke sel akhir. Jumlahnya langsung terlihat di dekat kursor, misalnya *Σ 6 angka, jumlah 499.48*. Cara lain: klik sel awal, lalu tahan Shift dan klik sel akhir. Shift + klik sekali lagi menggeser ujungnya.
2. Rentang itu masuk ke rumus sebagai `Σ(A)`, dan kotak **cocokkan dengan** langsung aktif. Klik angka yang seharusnya sama, misalnya Total yang tercetak. Kalau yang diklik judul kolom, kolom itu ikut dijumlah, jadi yang dicocokkan total dengan total. Bisa juga menarik rentang lain, atau mengetik angkanya.
3. Klik **Simpan cek** atau tekan Enter.

- Rentang boleh berlanjut ke halaman berikutnya kalau tabelnya bersambung: klik sel awal, pindah halaman, lalu Shift + klik sel akhir.
- Untuk menambah angka dari tempat lain ke jumlah yang sama, tahan Ctrl lalu tarik sel-selnya. Sel yang terpilih dua kali tetap dihitung sekali.
- Kalau yang dibutuhkan jumlah dari beberapa rentang, tekan tombol + setelah rentang pertama; rumusnya dilanjutkan di sisi kiri.
- Sel berisi teks di dalam rentang tidak dianggap 0. Lihat *Isi yang bukan angka* di bawah.

### Tabel yang bersambung ke halaman berikutnya

Kalau DocuFlow membaca tabel itu sebagai satu tabel bersambung (judul tabelnya menyebut *tabel bersambung hal. 1–2*), cukup klik judul kolomnya sekali di halaman mana saja. Labelnya langsung berisi kolom itu dari semua halaman, misalnya *Kolom Amount · Tabel 1 · hal. 1–2*, dan pesan di panel menyebut jumlah barisnya. Cek per baris dan Σ menghitung semua baris dari semua halaman itu; nomor barisnya berlanjut (baris pertama di halaman 2 menjadi Baris 6 kalau halaman 1 berisi 5 baris), dan di **Rincian** daftarnya dikelompokkan per halaman.

Kalau sambungannya tidak terbaca, sambung sendiri: beri label kolomnya di halaman pertama, buka halaman berikutnya, lalu tahan Ctrl dan klik judul kolom yang sama. Kolom itu masuk ke label yang judul kolomnya sama. Ctrl + klik lagi judul kolom itu untuk melepasnya. Kalau setelah disambung jumlah barisnya tidak sama dengan label lain di cek yang sama, pesan di cek itu menyebut label mana yang belum mencakup halaman mana.

Selama Hitung aktif, klik di tabel dipakai untuk memberi label, jadi isi sel tidak bisa diubah. Matikan Hitung dulu kalau mau mengoreksi sel.

### Menyusun cek

1. Klik kotak **Rumus**, lalu klik kolom atau sel dan tombol **+ − × ÷ ( ) %** atau **Σ Jumlahkan**. Bisa juga diketik: huruf label, angka, dan tanda `+ - * /`. Contoh: `D*11%`.
2. Klik kotak **cocokkan dengan** (atau tekan Tab), lalu isi sisi yang dicocokkan, biasanya angka yang tercetak di dokumen. Kotak ini boleh dikosongkan kalau hanya ingin melihat hasil hitungnya.
3. Hasilnya langsung terlihat di bawah rumus. Petunjuk singkat di panel bisa dibuka lagi lewat tombol **?**. Klik **Simpan cek** atau tekan Enter.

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

### Isi yang bukan angka

Kalau ada isi yang bukan angka, misalnya `5.O` atau `N/A`, daftarnya langsung muncul di bawah rumus dan selnya diberi kotak kuning di tabel. Untuk setiap isi ada dua pilihan:

- **Betulkan**: kalau OCR salah baca. Isi angka yang benar di kotaknya (kalau bisa ditebak, usulannya sudah terisi), lalu klik **Betulkan**. Isi selnya di tabel ikut berubah. Klik nama barisnya untuk melihat tempatnya di PDF.
- **Jangan dihitung**: kalau isinya memang bukan angka. Isi sel tetap ada di tabel, hanya tidak ikut dihitung, dan tampil dicoret.

Kalau jumlahnya banyak, klik **Jangan hitung semua yang bukan angka**. Daftarnya ditampilkan dulu untuk diperiksa sebelum dikeluarkan.

Angka yang hanya ketempelan titik atau koma di ujungnya, misalnya `5.`, langsung dibaca 5. Di bawah rumus tertulis *Dirapikan otomatis* supaya bisa dicocokkan dengan PDF.

### Memilih angka yang ikut dihitung

Klik **Pilih yang dihitung** di sebelah hasil rumus, lalu hilangkan centang pada baris yang tidak seharusnya ikut, misalnya barang yang dicoret di dokumen karena tidak diterima. DocuFlow tidak mengenali coretan seperti itu, jadi baris seperti ini perlu dikeluarkan sendiri. Di bawah rumus tertulis apa saja yang *Tidak dihitung*, dan **Hitung lagi** memasukkannya kembali. Semua langkah ini bisa dibatalkan dengan Ctrl+Z.

### Hasil hitung

Setiap cek yang disimpan muncul di daftar **Hasil hitung** dengan tanda ✓ cocok, ✗ beda, ≈ mirip, atau ! tidak bisa dicek.

- **Klik ceknya** untuk melihat letaknya: kolomnya diwarnai di tabel dan di PDF, baris yang beda diberi kotak merah, dan halaman tempat bedanya terbuka. Rumus yang sedang disusun tidak hilang.
- **Rincian**: membuka angka yang dipakai beserta cara bacanya, misalnya *"145,000" dibaca 145,000*. Hilangkan centang pada angka atau baris yang tidak seharusnya ikut, misalnya baris Total yang ikut terbaca di dalam kolom.
- **✕**: menghapus cek, bisa diurungkan dari pesan di atas daftar atau dengan Ctrl+Z.

Label menempel ke kolom, baris, atau selnya. Kalau tabelnya diedit sesudah label dibuat (kolom atau baris disisipkan, dihapus, digabung, dipisah, atau diatur lewat *Atur garis*), hasil ceknya mengikuti, dan centang yang dihilangkan tetap di baris yang sama. Setelah *Ambil ulang tabel*, kolomnya dicari lagi dari judulnya.

Kalau label sebuah cek dihapus, atau kolomnya sudah tidak ada di tabel, cek itu bertanda **!** dan menyebut label mana yang hilang. Klik **Pilih ulang**, lalu klik kolom atau sel untuk label itu; urutannya ditunjukkan di panel. Kalau ceknya memang tidak dipakai lagi, hapus dengan **✕**.

Cek ikut tersimpan bersama dokumennya: di Riwayat untuk Single PDF, dan di sesi Snip untuk tab Snip.

### Sheet Pengecekan di Excel

Saat **Ekspor dokumen → Excel**, **Ekspor ▾ → Excel (.xlsx)** di atas tabel, atau **⇩ Ekspor Excel** di tab Snip, semua cek masuk ke sheet **Pengecekan**. Angka yang dipakai ditulis di sheet itu, dan kolom *Hitungan*, *Dokumen*, *Cek*, dan *Selisih* berisi rumus Excel asli (misalnya `=B9*C9`, `=SUMPRODUCT(...)`, `=IF(ROUND(ABS(...),8)<=1,"✓","✗")`), jadi reviewer bisa menelusuri dan menghitung ulang di Excel. Untuk Σ ada kolom *Ikut*: ubah menjadi 0 untuk mengeluarkan angka dari jumlah. Cocok-tidaknya teks ditulis sesuai hasil DocuFlow, karena "mirip" tidak punya rumus Excel.

Cek per baris dengan angka juga ditulis langsung di samping tabelnya (sheet *Data* pada ekspor per halaman, sheet halaman pada Ekspor dokumen): kolom *A × B* berisi rumus hitungannya (misalnya `=C2*D2`), *Cek* berisi `=IF(ROUND(ABS(E2-F2),8)<=1,"✓","✗")`, dan *Selisih* berisi `=E2-F2`. Judul kolom yang dipakai diberi labelnya, misalnya *Qty (A)*. Angka di kolom berlabel ditulis sebagai angka yang dibaca Hitung, jadi rumusnya sama hasilnya di Excel berbahasa apa pun. Untuk tabel bersambung, Ekspor dokumen menulis semua barisnya dalam satu tabel; ekspor per halaman hanya berisi baris halaman itu, sedangkan sheet Pengecekan tetap berisi semua baris. Baris yang centangnya dihilangkan di DocuFlow ditulis *tidak ikut*.

Di menu ekspor Excel ada centang **Sertakan hasil Hitung** (hanya muncul kalau dokumen punya cek, dan aktif dari awal). Hilangkan centangnya kalau mau data polos tanpa sheet Pengecekan dan tanpa kolom rumus. Ekspor dari daftar Riwayat selalu menyertakan cek yang tersimpan.

Hitung belum ada di Multi-document. Untuk mengecek salah satu dokumennya, buka dokumen itu di Single PDF.

## 6. Salin dan ekspor

- **Salin ▾**: pilih *Semua tabel di halaman ini* atau *Baris terpilih* (centang barisnya dulu), lalu tempel langsung di Excel.
- **Ekspor ▾** di atas tabel: hanya halaman yang sedang dibuka. Pilihannya CSV, Excel yang mirip dokumen (ditambah sheet data), atau *Excel baris terpilih*. Kalau dokumen punya cek Hitung, Excel-nya ikut berisi hasil Hitung (lihat bagian 5).
- **Ekspor dokumen** (Single PDF dan Riwayat): Excel dengan sheet *Daftar Isi* dan satu sheet per halaman. Untuk CSV, setiap halaman menjadi satu file yang dikemas dalam ZIP.
- **Ekspor hasil gabungan** (Multi-document): satu sheet per dokumen, dinamai sesuai nama filenya.
- **⤢ Perbesar** membuka tabel dalam popup selebar setengah layar, berdampingan dengan halaman PDF-nya. Tabel digital terbuka di kiri dan tabel scan di kanan; di Multi-document, tabel terbuka di sisi kartunya. Di layar yang lebarnya di bawah 1100 px hanya tabelnya yang terbuka. Tutup dengan ✕, ⤡ Kecilkan, atau Esc.
- **Zoom tabel** ada di kanan bawah panel tabel, seperti di Excel: **−** dan **+** mengubah ukurannya, klik angka persennya untuk kembali ke 100%, dan **Pas** menampilkan semua kolom sekaligus. Ctrl + scroll di atas tabel juga bisa. Di popup ⤢ Perbesar, tabel yang terlalu lebar otomatis dikecilkan sampai semua kolomnya terlihat (paling kecil 70%; klik *Pas* kalau masih harus digeser). Zoom hanya mengubah tampilan, tidak mengubah hasil salin dan ekspor.
- **Layar penuh** di kanan atas memakai seluruh layar tanpa bar browser. Ikon yang sama ada di popup ⤢ Perbesar; kalau dipakai bersama, PDF dan tabel masing-masing mendapat setengah layar. Klik lagi atau tahan Esc untuk keluar. Browser bisa keluar sendiri dari layar penuh saat jendela pilih file dibuka.

## 7. Pratinjau dan keyboard

Klik pratinjau atau tabel untuk memilih panel. Panel yang aktif diberi garis biru, dan tombol keyboard bekerja di panel itu seperti di Adobe Acrobat. Tombol ini tidak aktif saat sedang mengetik di kotak Cari, kotak nomor halaman, atau saat mengubah sel. Kalau tabel sedang dibuka dengan ⤢ Perbesar, tombolnya bekerja di popup itu.

| Tombol | Fungsi |
| --- | --- |
| ← / → (atau Page Up / Page Down) | halaman sebelumnya / berikutnya |
| Home / End | halaman pertama / terakhir di kelompok itu (digital, scan, atau dokumen) |
| Ctrl + = / Ctrl + − | perbesar / perkecil pratinjau (25%–800%) |
| Ctrl + 0 | kembali pas selebar panel (100%) |
| Ctrl + Z / Ctrl + Y | urungkan / ulangi perubahan di tabel; selama Hitung atau Atur garis aktif, langkah di mode itu |
| Esc | menutup menu atau popup ⤢ Perbesar; di layar penuh, tahan untuk keluar |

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

- **Tulisan tangan** sering salah baca, karena OCR-nya dibuat untuk teks cetak. Bentuk tabelnya bisa mengikuti kertas, tetapi isinya, terutama nominal, harus dicocokkan satu per satu. Salah baca bisa menghasilkan angka yang kelihatan wajar (misalnya 750.000 menjadi 150.000) tanpa tanda kuning. Di kolom Paraf/TTD, aplikasi biasanya hanya menandai ada (✓) atau tidaknya coretan.
- **Teks yang tertutup stempel atau coretan** bisa tidak terbaca. Stempel biru atau merah pada scan berwarna dihapus sebelum dibaca, tetapi pada scan hitam-putih atau grayscale stempel menyatu dengan teks. Baris yang terkena stempel atau coretan selalu ditandai kuning, dan nomor barangnya tetap muncul walaupun isinya tidak terbaca.
- **Tabel tanpa garis yang barisnya diawali teks biasa** (bukan nomor atau kode) hanya terdeteksi kalau header-nya bergaris bawah atau berwarna latar. Kalau header-nya juga polos, tabel seperti itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- **Sisa deskripsi yang hanya satu baris di awal halaman** kadang tidak bisa dibedakan dari judul kelompok (misalnya "DECK STORES"). Kalau tidak ada petunjuk lain di dokumennya, barisnya tetap ditampilkan di tempatnya sebagai baris sendiri. Pindahkan sendiri isinya kalau memang milik barang di halaman sebelumnya. Sebaliknya, judul kelompok yang tercetak di baris paling bawah halaman bisa terbaca sebagai baris terakhir deskripsi barang di atasnya.
- **Barang yang angkanya tercetak di tengah deskripsi dan terpotong pergantian halaman** bisa kehilangan baris deskripsi yang ada di halaman sebelumnya.
- **Scan yang buram atau miring** bisa menghasilkan salah ketik, misalnya huruf O tertukar dengan angka 0, atau angka 1 dengan huruf l.
- **Angka pendek di scan** (misalnya "1" yang berdiri sendiri) kadang tidak terbaca atau menempel ke angka di sebelahnya. Biasanya sel itu ditandai kuning, tetapi tetap cocokkan jumlah barang dan totalnya dengan dokumen.
- **Tanda baca di deskripsi panjang** pada scan yang jelek (100 DPI, buram, atau JPEG yang sangat terkompresi) bisa salah baca tanpa tanda kuning, misalnya koma terbaca titik, spasi hilang, atau tanda inci (") terbaca derajat (°). Qty, harga, jumlah, dan kode tetap dicek silang, tetapi tanda baca tidak bisa dicek otomatis.
- **PDF atau Word berpassword** tidak bisa dibuka. Format Word lama (.doc) belum didukung, jadi simpan ulang sebagai .docx.
- **Foto HP** yang diambil dari samping, gelap, atau kertasnya melengkung bisa berantakan hasilnya.
- **Word dengan font khusus** bisa sedikit bergeser tata letaknya setelah diubah ke PDF, tetapi isi tabelnya tetap terbaca.

## 10. Tips scan dan foto

- Scan dalam mode **berwarna**, 200–300 DPI.
- Letakkan kertas lurus di pemindai, miringnya tidak lebih dari 1°. Pada tabel yang tidak punya garis kolom, scan yang miring 2–3° masih bisa salah di sebagian selnya, dan tidak semuanya bertanda kuning. Tabel bergaris hampir tidak terpengaruh.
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
