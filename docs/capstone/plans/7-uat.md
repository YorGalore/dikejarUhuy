# Gelombang 7 — User Acceptance Testing

**Status: Belum** · **Skema: tidak berubah** · **Pemilik: Freta (koordinasi), semua**

UAT bersama analis atau perwakilan pengguna, sesuai proposal §4.3 dan §5.2 (minggu 11–12).

Ini gelombang yang menentukan apakah produk benar-benar bisa dipakai orang lain selain
yang membangunnya. Melewatkannya berarti tidak ada satu pun orang di luar tim yang
pernah mencoba aplikasinya.

---

## Apa yang diuji, dan apa yang tidak

Proposal §4.3 membatasi fokus UAT pada tiga hal:

1. Pengguna dapat **menelusuri asal data**
2. Pengguna dapat **memverifikasi integritas muatan** lewat checksum
3. Pengguna **memahami informasi** yang ditampilkan panel bukti

**Yang tidak diuji di UAT:** apakah fitur berjalan. Itu tugas test. Kalau UAT dipakai
untuk menemukan bug dasar, waktu analis terbuang dan kesan pertama hilang.

Sebelum UAT dimulai, suite harus hijau dan semua Must selesai.

---

## Persiapan sebelum sesi

### 1. Data yang harus ada

UAT tidak bisa dilakukan pada database yang isinya 97,9% baris tanpa provenance. Perlu
data yang memuat kelima jenis, sesuai proposal §4.3:

| Jenis data | Cara menyiapkan |
|---|---|
| Sebutan baru **dengan** provenance lengkap | jalankan koleksi sungguhan setelah G2–G3 |
| Sebutan lama **tanpa** provenance | sudah ada (5.658 baris) |
| Data sama pada **proyek berbeda** | import manual dua proyek |
| Data **duplikat** dalam proyek yang sama | percobaan retry (G6) |
| Muatan yang **telah berubah** | ubah payload manual, checksum harus beda |

Baris terakhir penting: tanpa contoh muatan yang berubah, checksum hanya bisa
didemonstrasikan sebagai angka, bukan sebagai alat verifikasi.

> **Koreksi 21 Oktober 2026 — "data lama" itu data demo, bukan data koleksi lama.**
>
> Verifikasi database menunjukkan seluruh 5.780 baris berasal dari `seed_demo_data`
> (`seed_analytics` 5.400 + `seed_kulon_progo_demo` 380), dengan 122 `external_id`
> yang semuanya berawalan `demo-`, dan **0 baris `CollectionRun`**. Tidak ada satu pun
> sebutan hasil koleksi sungguhan.
>
> Akibatnya baris kedua di tabel di atas tidak bisa dibaca sebagai "data historis
> instansi". Yang akan diuji UAT adalah **"data demo tanpa provenance"**, dan itu
> berbeda secara politis maupun teknis:
>
> - Secara teknis: tidak masalah. Panel tetap menampilkan "Tidak tercatat", dan itu
>   yang ingin diuji.
> - Secara politis: analis bisa menyimpulkan sistemnya hanya berisi data karangan.
>   Itu temuan yang sah, dan harus diantisipasi sebelum sesi — bukan ditemukan di
>   tengah sesi.
>
> **Konsekuensi:** UAT wajib dijalankan pada lingkungan yang punya **minimal satu
> koleksi sungguhan** (lihat skenario A dan B di bawah), atau seluruh skenario A–C
> akan gagal karena alasan yang salah. Jalankan `manage.py collect` sekali sebelum
> sesi, dan verifikasi `CollectionRun.objects.count() > 0` serta
> `Mention.objects.filter(collected_at__isnull=False).exists()` sebelum analis masuk.

### 2. Akun untuk setiap peran

Proposal §4.3 mewajibkan pengujian dengan setiap peran yang berkaitan. Siapkan akun:

| Peran | Yang harus bisa dilakukan |
|---|---|
| Analis | melihat panel, menyalin checksum |
| Administrator data | melihat provenance, mengelola koleksi |
| Peninjau | melihat panel, **tidak** bisa mengoreksi |

Akun peninjau bukan formalitas. Kalau panel menampilkan tombol yang seharusnya tidak
bisa dipakai peninjau, itu temuan UAT.

### 3. Skenario tertulis

Analis harus punya daftar tugas, bukan diberi aplikasi lalu diminta "coba saja". Format
yang dipakai: satu tugas per baris, dengan kriteria berhasil yang bisa dinilai ya/tidak.

Contoh:

```
Tugas 1: Temukan sebutan tentang banjir di Kulon Progo.
Berhasil bila: sebutan ditemukan dan panel bukti terbuka.

Tugas 2: Dari panel itu, sebutkan platform apa yang dipakai dan kapan data dikoleksi.
Berhasil bila: analis menyebut platform dengan benar, DAN menyatakan waktu koleksi
tidak tercatat (bukan menebak dari tanggal tayang).
```

**Tugas 2 adalah inti UAT ini.** Kalau analis menebak tanggal tayang sebagai waktu
koleksi, itu bukan kesalahan analis — itu kegagalan desain panel, karena panel tidak
cukup jelas membedakan keduanya. Temuan itu harus dicatat sebagai bug, bukan sebagai
"pengguna kurang teliti".

### 4. Cara mencatat temuan

Setiap temuan dicatat dengan empat kolom:

| Kolom | Isi |
|---|---|
| Apa yang dilakukan | langkah yang memicu masalah |
| Apa yang diharapkan | menurut analis |
| Apa yang terjadi | kenyataan |
| Tingkat | menghalangi / mengganggu / kosmetik |

"Menghalangi" berarti analis tidak bisa menyelesaikan tugas. "Mengganggu" berarti bisa
selesai tetapi dengan kesulitan. "Kosmetik" berarti tidak mempengaruhi tugas.

Hanya tingkat "menghalangi" yang wajib diperbaiki sebelum UAT dinyatakan lulus.

---

## Skenario inti yang harus dicoba

### A. Menelusuri asal data

Analis membuka satu sebutan dan menjawab: dari platform apa, kapan dikoleksi, apa URL
aslinya, model apa yang menganalisisnya.

**Yang diuji:** panel cukup informatif tanpa perlu membuka halaman lain.

**Kegagalan yang mungkin:** analis tidak menemukan panel karena tertutup secara default
(`<details>`), atau tidak menyadari itu bisa diklik.

### B. Memverifikasi checksum

Analis menyalin checksum, lalu membandingkannya dengan payload tersimpan.

**Yang diuji:** tombol salin bekerja di lingkungan mereka, dan analis memahami apa yang
dibuktikan checksum.

**Kegagalan yang mungkin:** tombol salin gagal karena HTTP polos (inilah alasan fallback
di Gelombang 1), atau analis mengira checksum membuktikan kontennya *benar* padahal ia
hanya membuktikan kontennya *tidak berubah*.

Perbedaan itu penting dan harus dijelaskan di panel, bukan hanya di dokumen.

### C. Membedakan data demo dari data nyata

Analis melihat sebutan dan menyatakan apakah itu hasil koleksi atau data demo.

**Yang diuji:** `collected_at` `NULL` cukup jelas menandai data lama/demo.

**Kegagalan yang mungkin:** analis mengira semua yang tampil adalah data nyata. Ini
masalah yang disebut proposal §1.2 sebagai risiko utama — tercampurnya data demo dengan
data aktual.

### D. Memastikan duplikat tidak terjadi

Administrator data memeriksa bahwa sebutan yang sama tidak muncul dua kali dalam satu
proyek, dan **muncul** di dua proyek berbeda.

**Yang diuji:** F-03 bekerja dari sudut pandang pengguna, bukan hanya dari test.

### E. Batas peran

Peninjau mencoba mengakses koreksi sentimen. Harus ditolak.

**Yang diuji:** panel tidak menampilkan tombol yang tidak berhak dipakai.

---

## Setelah sesi

### 1. Klasifikasi temuan

| Tingkat | Tindakan |
|---|---|
| Menghalangi | perbaiki sebelum UAT dinyatakan lulus, wajib |
| Mengganggu | perbaiki kalau waktu cukup |
| Kosmetik | catat, tidak wajib |

### 2. Perbaiki, lalu ulangi skenario yang gagal

Jangan ulangi seluruh UAT. Ulangi skenario yang gagal saja, dengan analis yang sama
kalau memungkinkan — supaya ia bisa mengonfirmasi perbaikannya.

### 3. Tulis hasilnya

Proposal §5.2 menyebut luaran "Hasil UAT dan versi perbaikan". Dokumen itu berisi:

- daftar skenario dan hasilnya (lulus/tidak)
- daftar temuan beserta tingkatnya
- apa yang diperbaiki dan apa yang tidak
- untuk yang tidak diperbaiki: mengapa

**Bagian terakhir yang paling penting.** UAT yang melaporkan "semua lulus"
tidak kredibel. UAT yang melaporkan "lima temuan, tiga diperbaiki, dua ditunda karena
alasannya ini" menunjukkan proses yang sungguhan.

---

## Jebakan

**Jangan UAT pada data demo saja.** Data demo tidak punya provenance, jadi separuh panel
akan kosong dan analis akan menyimpulkan panelnya rusak. Perlu data hasil koleksi
sungguhan.

**Jangan UAT sebelum Gelombang 2 dan 3 selesai.** Tanpa `collected_at` dan checksum,
tiga dari lima skenario di atas tidak bisa diuji sama sekali.

**Jangan anggap "pengguna bingung" sebagai kegagalan pengguna.** Kalau analis salah
membaca panel, itu temuan desain. Panel yang benar tetapi tidak dipahami sama saja
dengan panel yang salah, dari sudut pandang tujuan F-04.

**Jangan lupa logbook.** UAT adalah bagian dari §5.2; hasilnya masuk logbook mingguan
sekaligus dokumen tersendiri.

---

## Kriteria selesai

1. Skenario A–E dijalankan dengan analis/perwakilan pengguna sungguhan
2. Setiap temuan "menghalangi" sudah diperbaiki dan diverifikasi ulang
3. Dokumen hasil UAT ada, memuat temuan yang **tidak** diperbaiki beserta alasannya
4. Logbook minggu UAT terisi
5. Suite penuh tetap hijau setelah perbaikan UAT

## Perkiraan

Dua minggu, sesuai proposal §5.2 (minggu 11–12). Satu minggu untuk sesi dan perbaikan,
satu minggu untuk verifikasi ulang.
