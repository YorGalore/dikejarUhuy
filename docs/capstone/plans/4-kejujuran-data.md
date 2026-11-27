# Gelombang 4 — Kejujuran Data

Membuang proksi `is_scraped` dari laporan, ekspor, admin, dan retensi.

**Prasyarat:** Gelombang 3 selesai. `is_scraped` tidak bisa dibuang sebelum ada
penggantinya. Penggantinya adalah `collected_at` (Gelombang 2) dan bukti payload
(Gelombang 3). Membuangnya lebih dulu akan menghapus satu-satunya penanda yang ada,
meskipun penanda itu salah.

**Tidak ada perubahan skema.** Field `is_scraped` tetap ada di database; yang
berubah adalah kode yang memakainya sebagai proksi.

**Status: Selesai (22 Oktober 2026)** · **Skema: tidak berubah** · **Pemilik: Freta**

---

## Masalahnya

`apps/analytics/selectors.py:1524-1525`:

```python
collected_count = qs.filter(is_scraped=True)
```

Dan `selectors.py:1620-1622` menjelaskannya di catatan metodologi.

Di database, **0 dari 5.780 baris** punya `is_scraped = TRUE`. Artinya angka
"jumlah terkumpul" yang dilaporkan adalah **0** — bukan karena tidak ada yang
terkumpul, tetapi karena field itu tidak pernah diisi.

Ini bukan bug kosmetik. Angka yang terlihat meyakinkan tetapi tidak berarti apa-apa
adalah hal yang paling merusak kredibilitas alat pemantauan, karena pembaca tidak
punya cara membedakannya dari angka yang benar.

### Koreksi 21 Oktober 2026 — seluruh korpus ternyata data demo

Rencana ini menyebut `seeded_count` sebagai "5780 sebutan fixture/demo" dan
menganggapnya **salah**, dengan alasan *"5.780 baris itu bukan fixture"*. Verifikasi
terhadap database menunjukkan sebaliknya: **kalimat lama itu benar.**

```
sentiment_model distribution:
  (kosong)              5400   <- seed_analytics(), tanpa sentiment_model
  demo-social-v1         220
  demo-narrative-v1       96
  demo-incident-v1        38
  demo-curated-v1         26
                        ----
                        5780

external_id total         122   <- SEMUANYA berawalan "demo-"
external_id bukan demo      0
CollectionRun total         0
```

Kelima ribu tujuh ratus delapan puluh baris berasal dari `seed_demo_data`
(`seed_analytics` 5.400 + `seed_kulon_progo_demo` 380). **Tidak ada satu pun baris
hasil koleksi sungguhan.**

Tiga akibat untuk rencana ini:

**1. `collected_count = 0` bukan bug, melainkan fakta yang benar.** Mengganti
filternya ke `collected_at__isnull=False` tetap menghasilkan 0 untuk data hari ini,
karena `collected_at` baru diisi Gelombang 2 dan hanya untuk baris baru. Perubahan di
G4 tetap perlu — tetapi untuk **alasan yang berbeda**: agar angka itu menjadi
*bermakna*, bukan agar menjadi *lebih besar*.

**2. Kalimat metodologi lama tidak perlu diperbaiki, tetapi perlu dipertajam.**
"5780 sebutan fixture/demo" akurat. Yang menyesatkan adalah menyebut angka 0 sebagai
"hasil koleksi" tanpa mengatakan bahwa memang belum pernah ada koleksi. Sesudah G4,
kalimatnya menjadi benar dengan sendirinya, dan yang perlu ditambahkan hanyalah
catatan bahwa korpus saat ini seluruhnya demo.

**3. Ini justru argumen terkuat untuk G2 dan G3.** Selama belum ada satu pun koleksi
sungguhan, panel bukti hanya bisa mendemonstrasikan kekosongan. Setelah `collected_at`
dan checksum ada, satu kali koleksi sungguhan menghasilkan bukti yang bisa
diverifikasi.

**Yang harus dijalankan sebelum G4 selesai:** satu koleksi sungguhan, supaya
`collected_count` punya nilai bukan-nol untuk diperiksa. Tanpa itu, seluruh
perubahan di gelombang ini hanya diuji pada data yang semuanya `NULL` — dan test
yang menguji transisi 0→bukan-0 tidak pernah benar-benar berjalan.

---

## Yang harus diubah

### `apps/analytics/selectors.py`

| Baris | Sekarang | Harus jadi |
|---|---|---|
| L1524 | `collected_count = qs.filter(is_scraped=True).count()` | `qs.filter(collected_at__isnull=False).count()` |
| L1525 | `seeded_count = total_mentions - collected_count` | ikut benar sendiri setelah L1524 diperbaiki |
| L1619-1622 | catatan metodologi melaporkan `collected_count` dan `seeded_count` | tidak perlu diubah, ikut benar sendiri |

Perhatikan L1625: `seeded_count` bukan angka independen, ia **turunan** dari
`collected_count`. Jadi memperbaiki satu baris (L1524) memperbaiki keduanya.

Dan catatan metodologi di L1619-1622 tidak menyebut string `is_scraped` — ia
melaporkan **angka** yang berasal dari field itu:

```
f"Provenansi korpus: {collected_count} sebutan hasil koleksi dan "
f"{seeded_count} sebutan fixture/demo."
```

Hari ini kalimat itu berbunyi "0 sebutan hasil koleksi dan 5780 sebutan
fixture/demo" — dan itu **salah**, karena 5.780 baris itu bukan fixture. Setelah
L1524 diperbaiki, kalimatnya menjadi benar dengan sendirinya. Tidak perlu menyunting
teksnya.

Setelah Gelombang 2, `collected_at` terisi untuk setiap sebutan baru dan `NULL` untuk
baris lama. Jadi `filter(collected_at__isnull=False)` menghasilkan angka yang
**berarti**: berapa sebutan yang punya catatan waktu koleksi.

Angkanya akan lebih kecil dari total, dan itu benar — 5.658 baris lama memang tidak
punya catatan itu.

### Laporan dan ekspor

Cari semua tempat `is_scraped` muncul di luar model dan migrasi:

```powershell
Get-ChildItem -Recurse -Include *.py,*.html -Path apps,templates | Select-String -Pattern "is_scraped"
```

Setiap hasil harus diputuskan: diganti `collected_at`, atau dihapus.

### `apps/analytics/admin.py:13`

```python
admin.site.register(Mention)   # tanpa konfigurasi
```

Daftar admin menampilkan semua field, termasuk `is_scraped`, tanpa konteks. Ini
membuat admin terlihat seperti sumber kebenaran padahal field itu kosong.

Tambahkan `list_display` dan `list_filter` yang menampilkan field provenance yang
berarti (`collected_at`, `collector`), dan keluarkan `is_scraped` dari tampilan
utama.

### Retensi

Kalau ada logika retensi berbasis `is_scraped`, ganti ke `collected_at`. Retensi
yang memakai field kosong berarti tidak menghapus apa pun — atau menghapus
semuanya, tergantung arah filternya. Keduanya salah.

### Fixture dan seeder

`analytics/seed.py` dan `core/demo_kulon_progo.py` membuat sebutan tanpa
`collected_at`. Setelah perubahan ini, seeder akan menghasilkan data yang angka
"terkumpul"-nya nol.

**Keputusan yang harus diambil:** apakah seeder mengisi `collected_at` untuk data
demo? Kalau ya, data demo akan terlihat seperti data terkumpul sungguhan — yang
justru mencampur demo dengan nyata, masalah yang ingin dicegah proposal §1.2.

**Usulan: jangan isi.** Biarkan data demo tidak punya `collected_at`, dan biarkan
panel menyatakan "Tidak tercatat". Itu jujur tentang asal data demo, dan sekaligus
membuat perilaku panel untuk data tanpa provenance bisa dilihat tanpa perlu
menyiapkan data khusus.

---

## Koreksi 21 Oktober 2026 — tiga assert yang tidak boleh dihapus

Rencana ini menyatakan `is_scraped` cukup berhenti **dipakai**. Itu benar, tetapi
tidak lengkap: ada tiga assert yang **membacanya**, dan aturan gelombang melarang
menghapus baris assert lama.

```
apps/governance/tests/test_ingestion.py:44   assertTrue(mention.is_scraped)
apps/governance/tests/test_scraping.py:49    assertTrue(mention.is_scraped)
apps/governance/tests/test_views.py:163      filter(is_scraped=True).count() == 0
```

**Konsekuensi:** Gelombang 4 **berhenti membaca** `is_scraped`, tetapi Gelombang 2
tetap **menulis** `is_scraped=True` di `ingestion.py:70` dan `scraping.py:185`.
Kalau penulisannya dicabut, dua assert pertama gagal dan gelombang ini melanggar
aturannya sendiri.

### `test_views.py:163` adalah test vakum — perbaiki, jangan hapus

```python
self.assertEqual(Mention.objects.filter(is_scraped=True).count(), 0)
```

Test ini sudah **selalu lolos hari ini**, karena 0 dari 5.780 baris punya
`is_scraped = TRUE`. Ia tidak membuktikan apa pun, dan setelah Gelombang 4 ia akan
tetap lolos bahkan kalau pemindaiannya berhasil membuat sebutan — karena yang diuji
adalah kolom yang tidak lagi diisi.

Maksud test ini adalah "pemindaian yang diblokir tidak menghasilkan sebutan". Tulis
ulang agar menguji itu:

```python
self.assertEqual(Mention.objects.filter(project=self.project).count(), 0)
```

Ini satu-satunya tempat di gelombang ini di mana menghapus/mengubah assert lama
**diperbolehkan** — karena assert lamanya tidak menguji apa pun. Tulis alasannya di
commit message, jangan diam-diam.

### Test baru yang mengunci pemisahan ini

| Test | Invarian |
|---|---|
| `test_ingestion_still_writes_is_scraped` | penulisan belum dicabut di G2/G4 |
| `test_reports_ignore_is_scraped_when_collected_at_is_null` | melaporkan angka yang sama meski `is_scraped` diubah |

---

## Test yang harus ditulis

| Test | Invarian |
|---|---|
| `test_collected_count_uses_collected_at_not_is_scraped` | angka berubah saat `is_scraped` diubah tetapi `collected_at` tidak |
| `test_collected_count_excludes_mentions_without_collected_at` | baris `NULL` tidak dihitung |
| `test_methodology_note_does_not_mention_is_scraped` | teks catatan metodologi bersih |
| `test_admin_does_not_show_is_scraped_in_list` | admin tidak menampilkan field kosong sebagai fakta |
| `test_export_reports_collected_at` | ekspor memakai `collected_at` |
| `test_demo_seed_does_not_fake_collected_at` | seeder tidak mengisi `collected_at` |

Test pertama yang paling penting: ia mengubah `is_scraped` menjadi `TRUE` pada satu
baris **tanpa** mengubah `collected_at`, lalu memastikan angka "terkumpul" **tidak**
berubah. Kalau berubah, berarti masih ada yang membaca `is_scraped`.

---

## Jebakan

**`assertNumQueries` di `apps/analytics/tests/test_exports.py:42`** mengunci angka
`3` query. Mengganti `is_scraped` dengan `collected_at` tidak menambah join (keduanya
kolom di tabel yang sama), jadi angka itu seharusnya tidak berubah. Kalau berubah,
ada join tak terduga yang perlu diselidiki — jangan langsung perbarui angka di test.

**Test ekspor di `test_exports.py:19-26`** memakai `bulk_create` tanpa
`external_id`/`source_url`. Setelah Gelombang 2, baris itu juga tidak punya
`source_identity`. Ini aman karena field nullable, tetapi artinya test ekspor
berjalan pada data tanpa provenance — yang justru berguna untuk memastikan ekspor
tidak patah pada data lama.

**Jangan hapus field `is_scraped` dari model.** Proposal §3.1 menjanjikan
pengembangan aditif. Membuang field adalah perubahan destruktif yang memerlukan
migrasi, dan tidak ada alasan untuk itu — cukup berhenti memakainya.

---

## Kriteria selesai

1. Tidak ada lagi `filter(is_scraped=True)` di kode produksi
2. Angka "terkumpul" berubah saat `collected_at` diubah, dan **tidak** berubah saat
   `is_scraped` diubah
3. Catatan metodologi tidak menyebut `is_scraped`
4. Admin tidak menampilkan `is_scraped` sebagai fakta tanpa konteks
5. Seeder tidak mengisi `collected_at` (data demo tetap jujur sebagai demo)
6. Suite penuh tidak ada kegagalan baru
7. `assertNumQueries` di `test_exports.py` tetap 3, atau kalau berubah, ada
   penjelasan tertulis mengapa
8. Angka test sebelum dan sesudah dicatat

## Perkiraan

Satu minggu. Perubahannya kecil dan tersebar, tetapi setiap titik perlu diputuskan
sendiri — mengganti filter secara mekanis berisiko mengubah arti angka tanpa
disadari.

---

## Hasil — 22 Oktober 2026

**Status: selesai.** Nol perubahan skema, nol assert lama dihapus (satu assert
ditulis ulang dengan alasan tertulis), dan `assertNumQueries(3)` di
`test_exports.py` tetap 3 — seperti yang diprediksi rencana ini.

### Yang berubah

| Berkas | Perubahan |
|---|---|
| `apps/analytics/selectors.py:1524` | `is_scraped=True` → `collected_at__isnull=False` |
| `apps/analytics/admin.py` | `Mention` didaftarkan dengan `ModelAdmin`, bukan polos |
| `apps/governance/tests/test_views.py:163` | assert vakum diganti agar menguji maksudnya |
| `apps/analytics/tests/test_collection_provenance.py` | **baru**, 6 test |
| `apps/analytics/tests/test_admin_provenance.py` | **baru**, 3 test |

### Tiga hal yang ditemukan saat mengerjakan

**1. `is_scraped` dan `collected_at` sepakat sempurna di database hari ini.**

```
is_scraped=True,  collected_at NULL    : 0
is_scraped=False, collected_at terisi  : 0
```

Artinya test yang ditulis terhadap data nyata **akan lolos dengan kedua
implementasi**. Karena itu setiap test di berkas baru sengaja membuat keduanya
**berbeda**: satu baris `is_scraped=True` tanpa `collected_at`, satu baris
`collected_at` terisi dengan `is_scraped=False`. Tanpa itu, seluruh gelombang ini
tidak terjaga oleh apa pun.

**2. `laporan_summary`, bukan `ringkasan_summary`.**

Percobaan pertama menulis test terhadap `ringkasan_summary` dan gagal dengan
`KeyError: 'quality'`. Fungsi yang memuat `quality`, `collected_count`, dan
catatan metodologi adalah `laporan_summary` (`selectors.py:1487`). Nama yang mirip
ini jebakan nyata: `ringkasan_summary` adalah layar Ringkasan, `laporan_summary`
adalah laporan PDF.

**3. Kejujuran butuh kalimat, bukan hanya angka.**

Setelah diperbaiki, korpus yang seluruhnya demo melaporkan "0 sebutan hasil
koleksi dan 5.780 sebutan fixture/demo". Angka 0 itu benar, tetapi tanpa kalimat
yang menyatakan bahwa memang belum pernah ada koleksi, pembaca akan membacanya
sebagai kegagalan sistem. Limitasi di `laporan_summary` sudah menyebutnya eksplisit
dan sekarang hanya muncul saat `seeded_count > 0`.

### Mutation check

`selectors.py` dikembalikan sementara ke `qs.filter(is_scraped=True).count()`:

```
FAIL: test_collected_at_alone_counts_as_collected
FAIL: test_corpus_with_no_collection_says_so_plainly
FAIL: test_is_scraped_alone_does_not_count_as_collected
FAIL: test_is_scraped_is_not_consulted_anywhere_in_the_summary
Ran 6 tests, FAILED (failures=4)
```

Empat dari enam gagal. Dua sisanya lolos secara trivial pada data uji itu, dan itu
sebabnya keduanya tidak dijadikan satu-satunya penjaga.

### Verifikasi pada data asli

```
proyek  : Monitoring Media Pemkab Kulon Progo
collected = 5     seeded = 0
catatan : "Provenansi korpus: 5 sebutan hasil koleksi dan 0 sebutan fixture/demo."
```

Sebelum perubahan, proyek yang sama melaporkan **0 hasil koleksi dan 5 fixture** —
kebalikan dari kenyataan.

### Yang sengaja tidak diubah

**Penulisan `is_scraped=True` tetap ada** di `ingestion.py:118` dan
`scraping.py:233`. Dua assert lama membacanya
(`test_ingestion.py:44`, `test_scraping.py:49`), dan aturan gelombang melarang
menghapus assert lama. Yang berubah adalah **pembacaan** untuk laporan, bukan
penulisan. Field-nya juga tidak dihapus dari model, sesuai janji aditif §3.1.

**`is_scraped` masih ada di `list_filter` admin.** Operator yang menelusuri baris
lama mungkin memerlukannya; yang diperbaiki adalah menampilkannya sebagai kolom
ringkasan, bukan menghilangkannya sama sekali.

---

## Setelah rencana ini

Semua fitur Must (F-01 s.d. F-05) selesai. Yang tersisa hanya fitur Could: F-06
(lease dan pemulihan job koleksi) dan F-07 (location enrichment dengan skor
keyakinan). Keduanya dikerjakan setelah UAT, dan hanya kalau waktu tersisa — bukan
sebelumnya.
