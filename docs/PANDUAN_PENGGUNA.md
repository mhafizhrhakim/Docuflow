# Panduan singkat DocuFlow

> Isi yang sama tampil di aplikasi lewat tombol **? Panduan** (bisa dicetak). Kalau salah satunya diubah, samakan yang lain (`frontend/index.html`, elemen `#guide-dialog`).

DocuFlow mengambil tabel dari PDF (digital maupun hasil scan), file Word (.docx), dan gambar PNG/JPG supaya bisa dicek dan dipakai di Excel. Hasilnya adalah bantuan baca, bukan pengganti pemeriksaan: angka penting tetap dicocokkan dengan dokumen asli.

## 1. Tiga cara kerja

- **Single PDF**: satu dokumen. Halaman digital dan scan ditampilkan terpisah.
- **Multi-document**: beberapa dokumen sekaligus, satu kartu per dokumen.
- **Riwayat**: buka lagi hasil 24 jam terakhir tanpa ekstraksi ulang.
- **Format**: PDF, Word (.docx), PNG, dan JPG. Word dan gambar otomatis diubah ke PDF dulu (beberapa detik), lalu diproses seperti PDF. Dari Google Docs: *File → Download → Microsoft Word (.docx)* atau PDF, lalu unggah hasilnya.

## 2. Arti tanda kuning

- **Baris berlatar kuning**: baris ini wajib dicocokkan dengan PDF.
- **Sel bergaris oranye**: sel ini yang diragukan. Contohnya angka yang dibaca ulang, sel kosong di kolom angka, atau hasil OCR yang kurang yakin.
- **Klik baris tabel**: lokasi baris itu disorot di pratinjau PDF, tanpa mengubah zoom.
- **Kolom Paraf / TTD / Tanda tangan / Signature**: berisi **✓** kalau ada coretan paraf atau tanda tangan di sel itu, kosong kalau tidak ada. Bacaan OCR aslinya (misalnya "WM") bisa dilihat dengan mengarahkan kursor ke sel. Kolom *Diketahui oleh* / *Disetujui oleh* tidak diubah karena kadang berisi nama.
- Tanda kuning bukan berarti datanya salah, tetapi harus dicek sebelum dipakai.

## 3. Koreksi dan nama tabel

- **Ubah sel atau header**: klik dua kali, ketik, lalu tekan Enter. Esc membatalkan.
- **Ganti nama tabel**: klik tombol ✎ di judul tabel, lalu tekan Enter. Kosongkan untuk kembali ke nama otomatis.
- **Nama otomatis**: judul yang tercetak di atas tabel (label *dari dokumen*). Kalau tidak ada judul, nama dibentuk dari nama kolom (label *dari nama kolom*). Sistem tidak pernah mengarang nama.
- **Saran (n)** di atas tabel scan: kata yang kemungkinan salah baca OCR, diambil dari teks yang berulang di dokumen yang sama. Contoh: 40 baris menulis *Ordered from catalog*, satu baris terbaca *Ordered trom catalog*, maka disarankan *trom → from*. Tombolnya hanya muncul kalau ada saran.
- Kata yang disarankan bergaris bawah ungu titik-titik di sel. Klik kata itu untuk *Ganti* (sel ini), *Ganti semua* (semua sel dengan saran yang sama, di semua halaman), atau *Abaikan*. Di daftar Saran, *Lihat* membuka sel berikutnya dan menyorot sumbernya di PDF supaya bisa dicek dulu.
- Angka tidak pernah disarankan: selisih angka bisa jadi temuan audit, jadi tetap dicek manual lewat tanda kuning. Tidak ada yang berubah sebelum kamu pilih Ganti. Penggantian kata yang kamu setujui diingat browser ini untuk dokumen berikutnya, di kolom yang sama.
- Koreksi dan nama ikut ke ekspor dan ke Riwayat.

## 4. Ekspor

- **Salin ▾**: *Semua tabel di halaman ini* atau *Baris terpilih* (centang barisnya dulu), lalu tempel langsung ke Excel.
- **Ekspor ▾** di atas tabel: hanya halaman yang sedang dibuka. Pilihannya CSV, Excel yang mirip dokumen plus sheet data, atau *Excel baris terpilih*.
- **⤢ Perbesar**: buka tabel hasil ekstraksi sebagai popup di separuh layar, tabel digital di kiri dan tabel scan di kanan (di Multi-document: di sisi kartunya). Pratinjau PDF halaman itu ikut terbuka di separuh lainnya (tabel scan di kanan, PDF-nya di kiri, dan sebaliknya) supaya mudah dicocokkan. Di layar di bawah 1100 px hanya tabelnya yang terbuka. Tutup dengan ✕, ⤡ Kecilkan, atau Esc.
- **Ekspor dokumen** (Single PDF dan Riwayat): Excel dengan sheet *Daftar Isi* dan satu sheet per halaman. CSV berupa satu file per halaman, dikemas dalam ZIP.
- **Ekspor hasil gabungan** (Multi-document): satu sheet per dokumen, dinamai sesuai nama file.

## 5. Pratinjau dan keyboard

Klik pratinjau atau tabel untuk memilih panel; panel yang aktif bergaris biru. Tombol keyboard bekerja di panel itu, sama seperti di Adobe Acrobat. Saat mengetik di kotak Cari, nomor halaman, atau mengubah sel, tombol ini tidak aktif. Kalau tabel sedang dibuka dengan ⤢ Perbesar, tombolnya bekerja di tabel dan pratinjau yang terbuka itu.

| Tombol | Fungsi |
| --- | --- |
| ← / → (juga Page Up / Page Down) | halaman sebelumnya / berikutnya |
| Home / End | halaman pertama / terakhir kelompok itu (digital, scan, atau dokumen) |
| Ctrl + = / Ctrl + − | perbesar / perkecil pratinjau (25%–800%) |
| Ctrl + 0 | pas lebar panel (100%) |
| Esc | tutup menu atau popup ⤢ Perbesar |

- **Mouse**: tarik pratinjau untuk menggeser; Ctrl + scroll untuk zoom di titik kursor.
- **Touchpad**: cubit (pinch) untuk zoom di titik jari, geser dua jari untuk menggeser.
- Zoom tetap sama saat pindah halaman atau saat sumber sel disorot, jadi bisa langsung pindah ke bagian lain tanpa mengecilkan dulu.
- Di zoom sangat besar gambar sedikit kurang tajam; ini disengaja supaya browser tidak kehabisan memori.

## 6. Riwayat

- **Buka** menampilkan hasil di layar asalnya: dokumen dari Single PDF atau Digital / Scan terbuka di Single PDF (digital kiri, scan kanan), dokumen dari Multi-document terbuka sebagai kartu. Tidak ada ekstraksi ulang; perubahan sel ikut tersimpan ke riwayatnya.
- Setiap ekstraksi yang berhasil otomatis tersimpan, lalu terhapus 24 jam setelah diekstrak.
- Riwayat hanya ada di browser dan PC tempat dokumen diekstrak. Kalau satu akun Windows dipakai bersama, hapus dokumen rahasia setelah selesai.
- **Hapus** membuang dokumen dari browser sekaligus dari cache server.

## 7. Batasan: selalu cek manual

- **Tulisan tangan** tidak dibaca. Paraf dan tanda tangan di kolom Paraf/TTD hanya ditandai ✓ (ada) atau kosong (tidak ada).
- **Teks tertutup stempel** atau coretan bisa tidak terbaca. Stempel biru/merah pada scan berwarna dihapus otomatis sebelum dibaca; pada scan hitam-putih/grayscale stempel menyatu dengan teks. Baris yang terkena stempel atau coretan selalu ditandai kuning, dan nomor barang tidak dihilangkan walaupun isinya tidak terbaca.
- **Tabel tanpa garis yang barisnya diawali teks biasa** (bukan nomor atau kode) hanya terdeteksi kalau header-nya diberi garis bawah atau latar berwarna. Kalau header-nya polos juga, tabel itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- **Scan buram atau miring parah** bisa menghasilkan typo, misalnya O tertukar 0, atau 1 tertukar l.
- **Tanda baca di deskripsi panjang** pada scan jelek (100 DPI, buram, atau JPEG yang sangat terkompresi) bisa salah baca tanpa tanda kuning: koma terbaca titik, spasi hilang, tanda inci (") terbaca derajat (°). Angka Qty, harga, jumlah, dan kode tetap dicek silang; tanda baca tidak bisa dicek otomatis.
- **PDF atau Word berpassword** tidak bisa dibuka. Format Word lama (.doc) belum didukung; simpan ulang sebagai .docx.
- **Foto HP yang miring perspektif** (difoto dari samping), gelap, atau kertasnya melengkung bisa berantakan.
- **Word dengan font khusus** bisa sedikit bergeser tata letaknya setelah diubah ke PDF; isi tabel tetap terbaca.

## 8. Tips scan dan foto

Scan **berwarna (color)** di 200–300 DPI dengan kertas lurus. Di uji v2.31, scan 150–300 DPI (termasuk miring sampai 3°, fotokopi gelap atau pudar, dan scan ber-noise) tidak menghasilkan baris hilang atau angka salah tanpa tanda kuning. Di bawah 150 DPI, scan buram, atau file JPEG yang sangat terkompresi, salah baca tanda baca dan huruf di deskripsi mulai muncul. Scan berwarna membuat stempel biru/merah bisa dihapus otomatis sehingga teks di bawahnya tetap terbaca; scan grayscale atau hitam-putih membuat stempel menyatu dengan teks. Kalau bisa, stempel jangan menutupi tabel. Untuk foto HP: taruh kertas di permukaan rata, foto tegak lurus dari atas, cari tempat terang tanpa bayangan, dan pastikan seluruh tabel masuk ke foto.

## 9. Arti pesan halaman

- **Halaman kosong**: halaman scan tanpa tulisan, misalnya sisi belakang kertas pada scan bolak-balik. Bukan kegagalan.
- **Halaman terputar**: halaman scan terbaca dalam posisi tidur (terputar 90°). Putar halaman itu di PDF (Rotate di Adobe Reader atau Microsoft Edge), simpan, lalu upload lagi.
- **Tidak ada teks yang terbaca**: cetakan terlalu pudar atau terlalu gelap. Scan ulang berwarna 200–300 DPI.
- **PERHATIAN: file PDF rusak/terpotong**: file belum terunduh lengkap (lampiran email atau unduhan terputus). Yang tampil hanya bagian yang masih terbaca. Unduh ulang file aslinya sebelum hasilnya dipakai untuk audit. Di Multi-document, kartu file seperti ini gagal dengan pesan yang sama.
- **Gambar terlalu besar**: foto di atas ±180 megapiksel (misalnya mode 200 MP di HP). Foto ulang dengan resolusi kamera biasa.
- **OCR gagal**: upload ulang sekali. Kalau tetap gagal, laporkan ke IT beserta nama file dan jamnya; penyebabnya tercatat di log server.
