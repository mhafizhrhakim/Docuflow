# Panduan singkat DocuFlow

> Versi ringkas panduan ini tampil di aplikasi lewat tombol **? Panduan** dan bisa dicetak dari sana. Kalau salah satunya diubah, sesuaikan juga yang lain (`frontend/index.html`, elemen `#guide-dialog`).

DocuFlow mengambil tabel dari PDF (digital maupun hasil scan), file Word (.docx), dan gambar PNG/JPG supaya bisa dicek dan dipakai di Excel. Hasilnya membantu membaca dokumen, tetapi angka penting tetap harus dicocokkan dengan dokumen aslinya.

## 1. Mode kerja dan format file

- **Single PDF**: satu dokumen. Halaman digital dan halaman scan ditampilkan terpisah.
- **Multi-document**: beberapa dokumen sekaligus, masing-masing dalam satu kartu.
- **Digital / Scan**: satu dokumen, tetapi hanya halaman digital (paling cepat, tanpa OCR) atau hanya halaman scan.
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

## 4. Salin dan ekspor

- **Salin ▾**: pilih *Semua tabel di halaman ini* atau *Baris terpilih* (centang barisnya dulu), lalu tempel langsung di Excel.
- **Ekspor ▾** di atas tabel: hanya halaman yang sedang dibuka. Pilihannya CSV, Excel yang mirip dokumen (ditambah sheet data), atau *Excel baris terpilih*.
- **Ekspor dokumen** (Single PDF dan Riwayat): Excel dengan sheet *Daftar Isi* dan satu sheet per halaman. Untuk CSV, setiap halaman menjadi satu file yang dikemas dalam ZIP.
- **Ekspor hasil gabungan** (Multi-document): satu sheet per dokumen, dinamai sesuai nama filenya.
- **⤢ Perbesar** membuka tabel dalam popup selebar setengah layar, berdampingan dengan halaman PDF-nya. Tabel digital terbuka di kiri dan tabel scan di kanan; di Multi-document, tabel terbuka di sisi kartunya. Di layar yang lebarnya di bawah 1100 px hanya tabelnya yang terbuka. Tutup dengan ✕, ⤡ Kecilkan, atau Esc.

## 5. Pratinjau dan keyboard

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

## 6. Riwayat

- Setiap ekstraksi yang berhasil tersimpan otomatis dan terhapus 24 jam setelah diekstrak.
- **Buka** menampilkan hasil di layar asalnya. Dokumen dari Single PDF atau Digital / Scan terbuka di Single PDF (digital di kiri, scan di kanan), dan dokumen dari Multi-document terbuka sebagai kartu. Dokumen tidak diekstrak ulang, dan perubahan sel ikut tersimpan.
- Riwayat hanya ada di browser dan komputer tempat dokumen diekstrak. Kalau satu akun Windows dipakai bergantian, hapus dokumen rahasia setelah selesai.
- **Hapus** membuang dokumen dari browser sekaligus dari cache di server.

## 7. Batasan yang perlu dicek manual

- **Tulisan tangan** tidak dibaca. Di kolom Paraf/TTD, aplikasi hanya menandai ada (✓) atau tidaknya coretan.
- **Teks yang tertutup stempel atau coretan** bisa tidak terbaca. Stempel biru atau merah pada scan berwarna dihapus sebelum dibaca, tetapi pada scan hitam-putih atau grayscale stempel menyatu dengan teks. Baris yang terkena stempel atau coretan selalu ditandai kuning, dan nomor barangnya tetap muncul walaupun isinya tidak terbaca.
- **Tabel tanpa garis yang barisnya diawali teks biasa** (bukan nomor atau kode) hanya terdeteksi kalau header-nya bergaris bawah atau berwarna latar. Kalau header-nya juga polos, tabel seperti itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- **Scan yang buram atau miring** bisa menghasilkan salah ketik, misalnya huruf O tertukar dengan angka 0, atau angka 1 dengan huruf l.
- **Tanda baca di deskripsi panjang** pada scan yang jelek (100 DPI, buram, atau JPEG yang sangat terkompresi) bisa salah baca tanpa tanda kuning, misalnya koma terbaca titik, spasi hilang, atau tanda inci (") terbaca derajat (°). Qty, harga, jumlah, dan kode tetap dicek silang, tetapi tanda baca tidak bisa dicek otomatis.
- **PDF atau Word berpassword** tidak bisa dibuka. Format Word lama (.doc) belum didukung, jadi simpan ulang sebagai .docx.
- **Foto HP** yang diambil dari samping, gelap, atau kertasnya melengkung bisa berantakan hasilnya.
- **Word dengan font khusus** bisa sedikit bergeser tata letaknya setelah diubah ke PDF, tetapi isi tabelnya tetap terbaca.

## 8. Tips scan dan foto

- Scan dalam mode **berwarna**, 200–300 DPI.
- Letakkan kertas lurus di pemindai, miringnya tidak lebih dari 1°. Pada tabel yang tidak punya garis kolom, scan yang miring 2–3° bisa membuat dua kolom tergabung tanpa tanda kuning. Tabel bergaris hampir tidak terpengaruh.
- Dengan scan berwarna, stempel biru atau merah bisa dihapus otomatis sehingga teks di bawahnya tetap terbaca. Kalau bisa, usahakan stempel tidak menutupi tabel.
- Di bawah 150 DPI, pada scan yang buram, atau pada JPEG yang sangat terkompresi, huruf dan tanda baca di deskripsi mulai sering salah baca.
- Untuk foto HP: taruh kertas di permukaan rata, foto tegak lurus dari atas di tempat terang tanpa bayangan, dan pastikan seluruh tabel masuk ke dalam foto.

## 9. Arti pesan di halaman

- **Halaman kosong**: halaman scan tanpa tulisan, misalnya sisi belakang kertas pada scan bolak-balik. Ini bukan kegagalan.
- **Halaman terputar**: halaman scan terbaca dalam posisi tidur (terputar 90°). Putar halaman itu di PDF (menu Rotate di Adobe Reader atau Microsoft Edge), simpan, lalu unggah lagi.
- **Tidak ada teks yang terbaca**: cetakan terlalu pudar atau terlalu gelap. Scan ulang dalam mode berwarna 200–300 DPI.
- **PERHATIAN: file PDF rusak/terpotong**: file belum terunduh dengan lengkap, misalnya lampiran email atau unduhan yang terputus. Yang tampil hanya bagian yang masih terbaca. Unduh ulang file aslinya sebelum hasilnya dipakai untuk audit. Di Multi-document, kartu file seperti ini gagal dengan pesan yang sama.
- **Gambar terlalu besar**: foto di atas sekitar 180 megapiksel, misalnya dari mode 200 MP di HP. Foto ulang dengan resolusi kamera biasa.
- **OCR gagal**: unggah ulang sekali. Kalau masih gagal, laporkan ke IT dengan menyebutkan nama file dan jamnya. Penyebabnya tercatat di log server.
