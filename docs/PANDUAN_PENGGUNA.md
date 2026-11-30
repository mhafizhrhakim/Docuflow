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
- **Saran penggantian**: usulan koreksi OCR. *Lihat sumber* menyorot lokasinya di pratinjau, *Ganti* menerapkan usulan, *Abaikan* membiarkan nilai apa adanya.
- Tanda kuning bukan berarti datanya salah, tetapi harus dicek sebelum dipakai.

## 3. Koreksi dan nama tabel

- **Ubah sel atau header**: klik dua kali, ketik, lalu tekan Enter. Esc membatalkan.
- **Ganti nama tabel**: klik tombol ✎ di judul tabel, lalu tekan Enter. Kosongkan untuk kembali ke nama otomatis.
- **Nama otomatis**: judul yang tercetak di atas tabel (label *dari dokumen*). Kalau tidak ada judul, nama dibentuk dari nama kolom (label *dari nama kolom*). Sistem tidak pernah mengarang nama.
- Koreksi dan nama ikut ke ekspor dan ke Riwayat.

## 4. Ekspor

- **Salin**: tempel langsung ke Excel.
- **Ekspor di atas tabel**: hanya halaman yang sedang dibuka. Pilihannya CSV, atau Excel yang mirip dokumen plus sheet data.
- **Ekspor semua halaman** (Single PDF dan Riwayat): Excel dengan sheet *Daftar Isi* dan satu sheet per halaman. CSV berupa satu file per halaman, dikemas dalam ZIP.
- **Ekspor hasil gabungan** (Multi-document): satu sheet per dokumen, dinamai sesuai nama file.

## 5. Riwayat

- Setiap ekstraksi yang berhasil otomatis tersimpan, lalu terhapus 24 jam setelah diekstrak.
- Riwayat hanya ada di browser dan PC tempat dokumen diekstrak. Kalau satu akun Windows dipakai bersama, hapus dokumen rahasia setelah selesai.
- **Hapus** membuang dokumen dari browser sekaligus dari cache server.

## 6. Batasan: selalu cek manual

- **Tulisan tangan** tidak dibaca.
- **Angka tertutup stempel** atau coretan bisa tidak terbaca. Biasanya sel seperti ini ditandai kuning.
- **Tabel tanpa garis yang barisnya diawali teks biasa** (bukan nomor atau kode) hanya terdeteksi kalau header-nya diberi garis bawah atau latar berwarna. Kalau header-nya polos juga, tabel itu tidak bisa dibedakan dari teks biasa yang kebetulan sejajar.
- **Scan buram atau miring parah** bisa menghasilkan typo, misalnya O tertukar 0, atau 1 tertukar l.
- **PDF atau Word berpassword** tidak bisa dibuka. Format Word lama (.doc) belum didukung; simpan ulang sebagai .docx.
- **Foto HP yang miring perspektif** (difoto dari samping), gelap, atau kertasnya melengkung bisa berantakan.
- **Word dengan font khusus** bisa sedikit bergeser tata letaknya setelah diubah ke PDF; isi tabel tetap terbaca.

## 7. Tips scan dan foto

Scan di 200 DPI dengan kertas lurus, pakai grayscale atau hitam-putih, dan usahakan stempel tidak menutupi angka. Untuk foto HP: taruh kertas di permukaan rata, foto tegak lurus dari atas, cari tempat terang tanpa bayangan, dan pastikan seluruh tabel masuk ke foto.
