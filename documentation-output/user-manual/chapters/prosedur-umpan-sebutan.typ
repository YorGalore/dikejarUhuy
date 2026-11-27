#import "/_shared/style.typ": *

= Prosedur: Umpan Sebutan

Umpan Sebutan (`/umpan/`) menampilkan daftar sebutan/mention media sosial dan berita yang terkumpul, dengan kolom Waktu, Platform, Penulis, Sentimen, Koreksi, Interaksi, dan Konten.

== Melihat dan memfilter Umpan Sebutan

*Tujuan.* Meninjau sebutan media sosial/berita yang masuk dan menyaringnya berdasarkan platform.

*Peran yang berlaku.* Tenant Admin, Platform Super Admin, Analis, Peninjau (seluruhnya memiliki akses baca bawaan).

*Prasyarat.* Login dengan akun yang memiliki akses ke halaman Umpan Sebutan.

*Langkah-langkah.*
1. Buka halaman *Umpan Sebutan* (`/umpan/`).
2. Amati daftar mention pada tabel utama.
3. Untuk menyaring, pilih salah satu platform pada dropdown "Semua platform".
4. Klik tombol *Saring*.

#screenshot("/testing-report/screenshots/feed_filter-platform_tenant-admin_02_hasil.png", [Hasil penyaringan Umpan Sebutan berdasarkan platform, tercermin pada parameter URL.])

*Hasil yang diharapkan.* Daftar mention terfilter sesuai platform yang dipilih; parameter `platform=` muncul pada URL dan dropdown tetap menampilkan pilihan Anda.

*Perubahan status.* Tidak ada perubahan status data; ini murni tampilan.

*Pemecahan masalah.*
- *Pencarian penulis tidak menemukan hasil:* halaman menampilkan pesan "Belum ada mention yang cocok." -- ini kondisi normal untuk pencarian tanpa hasil, bukan error.
- *Kontrol paginasi tidak muncul:* wajar bila jumlah mention pada tenant Anda tidak melebihi 25 baris.
- Belum ada kontrol pengurutan (sort) kolom di halaman ini -- lihat Bab 5.

== Mengoreksi sentimen mention

*Tujuan.* Mengoreksi label sentimen (Positif/Negatif/Netral) sebuah mention yang salah diklasifikasikan oleh sistem otomatis.

*Peran yang berlaku.* Tenant Admin, Platform Super Admin, Analis. (Peninjau dapat melihat Umpan Sebutan tetapi ditolak saat mencoba mengoreksi -- akses tulis dibatasi terpisah dari akses baca.)

*Prasyarat.* Anda berada di halaman Umpan Sebutan dan menemukan mention yang sentimennya perlu dikoreksi.

*Langkah-langkah.*
1. Buka halaman *Umpan Sebutan* (`/umpan/`).
2. Pada baris mention yang ingin dikoreksi, pilih nilai sentimen baru (mis. "Positif") pada kontrol Koreksi.
3. Klik tombol *Koreksi*.
4. Muat ulang halaman untuk memverifikasi perubahan tersimpan.

#screenshot("/testing-report/screenshots/feed_koreksi-sentimen_tenant-admin_02_sukses.png", [Pesan sukses setelah mengoreksi sentimen sebuah mention.])

*Hasil yang diharapkan.* Sentimen mention berubah dan pesan sukses tampil. Setelah memuat ulang halaman, label sentimen baru tetap tersimpan (perubahan bersifat permanen).

*Perubahan status.* Label sentimen mention berubah dari nilai lama ke nilai yang Anda pilih (mis. dari "Negatif" menjadi "Positif").

*Pemecahan masalah.*
- *Memilih nilai sentimen di luar pilihan yang valid:* ditolak oleh server dengan pesan error, dan data mention tidak berubah.
- *Menekan tombol "kembali" (back) setelah koreksi berhasil:* aman -- aplikasi menggunakan pola simpan-dan-muat-ulang sehingga tidak akan memicu pengiriman ulang data yang tidak disengaja (lihat Bab 5).
- *Mengoreksi mention yang tidak ada (mis. tautan lama/rusak):* server menolak permintaan; Anda tidak perlu khawatir data lain ikut berubah.

== Membaca panel bukti dan asal data

*Tujuan.* Menelusuri asal sebuah sebutan sebelum memakainya dalam laporan -- dari platform mana ia diambil, kapan, dari URL apa, dan model apa yang memberi label.

*Peran yang berlaku.* Seluruh peran yang dapat membuka Umpan Sebutan.

*Prasyarat.* Anda berada di halaman Umpan Sebutan.

*Langkah-langkah.*
1. Pada sebuah baris mention, klik *Bukti & asal data* untuk membuka panelnya.
2. Baca enam komponen yang diminta proposal: *Sumber*, *Waktu koleksi*, *URL asli*, *Ringkasan payload*, *Checksum*, dan *Model analisis*.
3. Bila muncul baris *Lokasi*, periksa angka keyakinannya (lihat di bawah).
4. Untuk menyalin seluruh isi panel sebagai teks, klik *Salin bukti sebagai teks*.

*Hasil yang diharapkan.* Panel terbuka dan menampilkan nilai sebenarnya, termasuk nilai yang tidak tersedia.

*Cara membaca nilai yang tidak tersedia.* Panel ini tidak pernah mengisi kekosongan dengan tebakan. Tiga nilai yang sering muncul:

- *"Tidak tercatat"* pada Waktu koleksi berarti sebutan itu dikoleksi sebelum metadata waktu pengambilan disimpan. Waktu tayang yang terlihat di tabel bukan waktu koleksi, dan keduanya tidak boleh dipertukarkan.
- *"Tidak tersimpan"* pada Muatan mentah berarti byte aslinya tidak pernah disimpan, dan sumbernya sudah tidak menyajikan byte yang sama. Yang hilang tidak bisa dibuat ulang tanpa mengarang.
- *"Belum dihitung"* pada Checksum adalah akibat langsung dari poin sebelumnya: tanpa muatan mentah, sidik jari SHA-256 tidak punya bahan.

*Tentang baris Lokasi.* Baris ini hanya muncul bila sistem benar-benar menurunkan lokasi dari teks sebutan. Bila tidak muncul, artinya lokasi belum pernah dianalisis untuk sebutan itu -- bukan berarti lokasinya tidak ada. Angka keyakinan bergerak dari 0 sampai 1 dan disertai satu kalimat yang menjelaskan dasarnya, misalnya *"Teks menyebut 5 kabupaten/kota; ini yang paling sering muncul (9 dari 11 sebutan, 82%)"*. Kalimat itu bisa Anda cocokkan sendiri dengan isi postingannya.

*Perubahan status.* Tidak ada. Panel ini murni baca.

*Pemecahan masalah.*
- *Baris Lokasi tidak muncul padahal teks menyebut nama daerah:* nama daerah harus terdaftar sebagai `Province`/`Regency`, atau tercantum sebagai alias pada baris wilayah itu. Singkatan seperti "DIY" atau "KP" hanya dikenali bila sudah didaftarkan sebagai alias oleh admin tenant.
- *Nilai keyakinan rendah padahal nama daerahnya jelas:* teksnya menyebut beberapa kabupaten/kota sekaligus, sehingga sistem tidak bisa memastikan yang mana subjeknya. Ini disengaja -- lebih baik angka rendah yang jujur daripada angka tinggi yang salah.
