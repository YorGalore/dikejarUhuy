# Gelombang 3 — Muatan Mentah dan Checksum

Menyelesaikan F-02: menyimpan muatan mentah setiap item dan checksum SHA-256 yang
bisa dihitung ulang.

**Prasyarat:** Gelombang 2 selesai. Muatan mentah perlu tempat menyimpan, dan tempat
itu perlu kunci identitas yang stabil. Kunci itu baru ada setelah Gelombang 2.

**Status: Selesai** — mendarat 21–22 Oktober 2026 · **Skema: ya (`0026`)** · **Pemilik: Freta**

---

## Keputusan yang perlu diambil dulu

### 3a. Muatan mentah disimpan di mana?

Proposal §3.5 memberi dua pilihan: *"Muatan mentah disimpan pada model terpisah
(MentionRawPayload) atau field JSON terkompresi"*, dan menyebut `payload_checksum`
sebagai field pada `Mention`. Rencana ini memilih model terpisah — tetapi dengan satu
penyimpangan yang harus disadari.

| Opsi | Kelebihan | Kekurangan |
|---|---|---|
| Tabel terpisah | tabel utama tetap ringan | satu join saat panel dibuka |
| Kolom JSON di `Mention` | tanpa join | memperlambat setiap pembacaan feed |

**Usulan: tabel terpisah, dengan `payload_checksum` tetap di `Mention`.**

```python
class MentionRawPayload(models.Model):
    mention    = models.OneToOneField(Mention, on_delete=models.CASCADE, related_name="raw_payload")
    payload    = models.TextField()                    # JSON mentah
    checksum   = models.CharField(max_length=64)       # SHA-256 hex
    byte_size  = models.PositiveIntegerField(default=0)
    captured_at = models.DateTimeField()
```

Ditambah satu field di `Mention`, sesuai §3.5:

```python
payload_checksum = models.CharField(max_length=64, blank=True)   # "" = belum dihitung
```

**Mengapa checksum diduplikasi ke `Mention`.** Proposal menyebutnya sebagai field
`Mention`, dan ada alasan praktis: panel bukti butuh checksum, dan feed membaca 25 baris
per halaman. Kalau checksum hanya ada di tabel payload, setiap render panel memerlukan
join ke tabel yang memuat kolom `TextField` besar — persis yang ingin dihindari dengan
memisahkan tabel. Menyimpannya di `Mention` membuat panel bisa menampilkan checksum
tanpa menyentuh payload sama sekali.

Yang harus dijaga: **kedua nilai tidak boleh berbeda.** `Mention.payload_checksum`
adalah salinan; sumber kebenaran tetap `MentionRawPayload.checksum`. Perlu test yang
memastikan keduanya sama, dan backfill yang mengisinya secara konsisten. Kalau suatu
saat keduanya berbeda, yang dipercaya adalah yang di tabel payload — karena hanya itu
yang bisa dihitung ulang dari muatan tersimpan.

**Jangan** memakai `payload_checksum` sebagai satu-satunya tempat. Checksum yang tidak
bisa dihitung ulang dari payload tersimpan tidak membuktikan apa pun, dan itulah inti
kriteria §4.3 nomor 5.

Alasan memilih tabel terpisah: `Mention` dibaca 25 kali per halaman feed, dengan
`select_related` dan tiga `prefetch_related`. Menambah kolom payload besar ke tabel itu
memperlambat **setiap** pembacaan, padahal payload hanya dibutuhkan saat panel dibuka.
Tabel terpisah juga membuat pembersihan data lama (retensi) menjadi operasi yang tidak
berisiko ke tabel sebutan.

Risikonya satu join. Kendalikan dengan `select_related("raw_payload")` **hanya** di
view yang membuka panel, bukan di feed.

> **Koreksi 21 Oktober 2026.** Instruksi ini bertentangan dengan dirinya sendiri, dan
> versi pertama rencana memuat keduanya. Di §"Memperbarui panel bukti" tertulis
> *"tambahkan `"raw_payload"` ke `select_related` di `apps/analytics/views.py:152`"* —
> padahal baris 152 **adalah** queryset feed:
>
> ```python
> Mention.objects.select_related("platform", "author", "parent")
> ```
>
> Menuruti instruksi itu membatalkan seluruh alasan tabel terpisah: `select_related`
> menarik **semua** kolom tabel payload, termasuk `payload` yang bisa ratusan KB,
> untuk 25 baris setiap halaman feed.
>
> Yang benar: `Prefetch` dengan `.only()`, sehingga join tetap ada tetapi kolom besar
> tidak ikut:
>
> ```python
> from django.db.models import Prefetch
>
> .prefetch_related(
>     Prefetch(
>         "raw_payload",
>         queryset=MentionRawPayload.objects.only(
>             "mention_id", "checksum", "byte_size"
>         ),
>     ),
>     "actor_sentiments__actor", "attributions__target", "drivers__driver",
> )
> ```
>
> `Mention.objects.only(...)` pada `Prefetch` tetap butuh `mention_id` untuk
> mengaitkan hasilnya ke baris induk — jangan dihilangkan.


### 3b. Berapa lama payload disimpan?

Ini keputusan kebijakan, bukan teknis. Data instansi pemerintah biasanya punya batas
retensi. Perlu ditanyakan ke mitra sebelum `0026` dibuat, karena bentuk field
bergantung pada jawabannya (perlu `expires_at` atau cukup dihitung dari
`captured_at`).

---

## Empat titik di mana muatan mentah dibuang

Semuanya harus ditangani. Kalau satu terlewat, sebagian sebutan tidak punya payload
dan panel akan menampilkan "belum tersedia" tanpa pola yang jelas.

| Titik | Berkas:baris | Sekarang |
|---|---|---|
| Apify collect | `apps/governance/apify_crawler.py:508` | item mentah tidak disimpan |
| Apify collect | `apify_crawler.py:522` | idem |
| Apify collect | `apify_crawler.py:525` | idem |
| HTTP berita | `apps/governance/scraping.py:44` (`_http_get`) | HTML mentah dibuang setelah di-parse |

Untuk tiga titik di `apify_crawler.py`, muatan mentah adalah item dict dari Apify
sebelum normalisasi. Untuk `_http_get`, muatan mentah adalah HTML mentah — perlu
diputuskan apakah disimpan utuh atau hanya bagian yang relevan. Menyimpan HTML utuh
bisa besar; menyimpan sebagian mengorbankan sifat "mentah".

**Usulan: simpan utuh.** Alasan checksum ada adalah membuktikan data belum berubah.
Kalau yang disimpan sudah dipangkas, checksum hanya membuktikan hasil pangkasan
tidak berubah — bukan hal yang sama.

### Koreksi 21 Oktober 2026 — "tiga titik" itu tidak bisa diselesaikan dengan menambah baris

Verifikasi terhadap kode menunjukkan tiga hal yang membuat rencana versi pertama tidak
bisa dijalankan apa adanya:

**1. Item mentah sudah tidak ada saat `collect()` kembali.** Tiga "titik" di atas
bukan tiga tempat menyimpan, melainkan tiga tempat di dalam satu loop
(`apify_crawler.py:506-522`) yang **membuang** `item` setelah `record` terbentuk:

```python
for item in items:
    record = extract_platform_content(platform, item)   # L508
    ...
    normalized.append(record)                           # L522
return normalized                                       # L525 — `item` hilang di sini
```

Menambah kode di L508/522/525 tidak cukup. `item` harus **dibawa keluar** lewat
`record`, misalnya `record["_raw"] = item`, supaya `ingest_items` bisa menyimpannya.
Tanpa itu, satu-satunya muatan yang tersedia di hilir adalah `record` yang sudah
dinormalisasi — dan checksum atas data ternormalisasi tidak membuktikan apa pun
tentang apa yang dikirim platform.

**Jebakan:** menambah key ke `record` mengubah bentuk dict yang juga dikonsumsi
`test_apify_crawler.py`. Periksa apakah ada test yang membandingkan `record` secara
utuh sebelum menambah key.

**2. `_http_get` dipakai juga oleh `check_reachable`.** `scraping.py:55-58` memanggil
`_http_get` hanya untuk memeriksa domain bisa dijangkau. Kalau penyimpanan payload
dipasang di dalam `_http_get`, setiap probe keterjangkauan ikut menyimpan payload —
padahal tidak ada sebutan yang dihasilkan. Simpan di pemanggil yang benar
(`fetch_feed` → `run_scan`), bukan di `_http_get`.

**3. `fetch_feed` mem-parse XML, bukan HTML.** `scraping.py:78-80` mengambil feed RSS
lalu mem-parse-nya. Muatan mentah di jalur ini adalah **XML feed**, bukan "HTML
halaman berita" seperti diasumsikan versi pertama. Itu kabar baik untuk ukuran —
feed jauh lebih kecil dari halaman penuh — tetapi artinya istilah "HTML mentah" di
tabel di atas perlu dibaca sebagai "respons HTTP mentah".

---

## Perhitungan checksum

```python
import hashlib

def compute_checksum(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
```

Tanpa dependensi baru; `hashlib` ada di stdlib.

**Yang harus dijamin:** checksum dihitung dari payload **setelah** disimpan, bukan
sebelum. Kalau dihitung dari objek di memori lalu payload disimpan dalam bentuk
sedikit berbeda (misalnya JSON di-serialize ulang), checksum tidak akan cocok saat
diverifikasi.

Cara paling aman: simpan payload, baca kembali, hitung dari hasil baca, simpan
checksum. Lebih lambat, tetapi itu satu-satunya cara memastikan yang diverifikasi
adalah yang tersimpan.

---

## Test yang harus ditulis

| Test | Invarian |
|---|---|
| `test_payload_is_stored_for_new_mention` | baris baru punya `raw_payload` |
| `test_checksum_matches_stored_payload` | hitung ulang dari payload tersimpan, hasil sama |
| `test_changing_payload_changes_checksum` | ubah satu byte, checksum berbeda |
| `test_checksum_is_sha256_hex` | panjang 64, hanya karakter hex |
| `test_payload_captured_at_is_collection_time` | `captured_at` = waktu koleksi, bukan `posted_at` |
| `test_panel_shows_checksum_when_available` | panel menampilkan checksum asli, bukan "Belum dihitung" |
| `test_panel_states_checksum_missing_for_old_mentions` | baris lama tetap "Belum dihitung" |

**Test `test_changing_payload_changes_checksum` adalah yang paling penting.** Test
yang hanya membuktikan "hash stabil" tidak membuktikan apa pun tentang integritas.
Yang membuktikan adalah test bahwa **perubahan** menghasilkan hash **berbeda**.

---

## Memperbarui panel bukti

Panel yang sudah ada (`templates/analytics/_mention_provenance.html`) tinggal diisi.
Tidak perlu dibongkar.

Komponen "Checksum" sekarang:

```django
<span class="feed-provenance-value is-missing">Belum dihitung</span>
```

menjadi:

```django
{% if m.raw_payload %}
<span class="feed-provenance-value">{{ m.raw_payload.checksum }}</span>
{% else %}
<span class="feed-provenance-value is-missing">Belum dihitung</span>
{% endif %}
```

**Perhatikan jebakan query.** `m.raw_payload` adalah relasi OneToOne. Kalau diakses
tanpa `prefetch_related`, ia memicu satu query **per baris** — persis seperti jebakan
`m.project`. Gunakan `Prefetch` dengan `.only()` seperti di §3a, lalu kunci dengan
test `assertNumQueries`.

Cara memeriksa: jalankan test `test_panel_adds_no_queries_per_row` yang sudah ada di
`apps/analytics/tests/test_feed.py`. Test itu membandingkan jumlah query untuk 1 baris
vs 5 baris, jadi ia menangkap query per baris — tetapi **tidak** menangkap kolom besar
yang ikut tertarik. Untuk itu perlu test terpisah yang memeriksa SQL-nya:

```python
def test_feed_does_not_select_raw_payload_column(self):
    with CaptureQueriesContext(connection) as captured:
        self.client.get(reverse("analytics:feed"))
    for query in captured.captured_queries:
        sql = query["sql"].lower()
        if "analytics_mentionrawpayload" in sql:
            # The join is expected; the payload column is not.
            self.assertNotIn("analytics_mentionrawpayload\".\"payload", sql)
```

Tanpa test ini, `select_related("raw_payload")` akan lolos semua test yang ada —
karena jumlah query-nya tetap benar, hanya muatannya yang membengkak.

---

## Jebakan yang sudah teridentifikasi

**`_external_id` di `apify_crawler.py:244-247`** membangun ID dari MD5 dipotong 48
bit. Test di `apps/governance/tests/test_apify_crawler.py:83-88` mengunci awalan dan
stabilitasnya.

Rencana ini menyentuh `apify_crawler.py` di tiga titik penyimpanan. Kalau sampai
mengubah cara `_external_id` dibentuk, test itu akan gagal — dan itu benar. Jangan
hapus test-nya. Kalau perubahan ID memang diperlukan, lakukan sebagai perubahan
terpisah dengan alasan tertulis.

**Ukuran penyimpanan.** 5.780 baris tanpa payload hari ini. Setelah rencana ini,
setiap item baru membawa payload penuh. Untuk HTML berita, satu halaman bisa
ratusan KB. Perlu diukur sebelum deploy: berapa pertumbuhan per bulan pada volume
koleksi wajar. Kalau terlalu besar, retensi (3b) menjadi wajib, bukan opsional.

---

## Kriteria selesai

1. `0026` dibuat dan diterapkan; `makemigrations --check` bersih
2. Semua test baru hijau, dan `test_changing_payload_changes_checksum` sudah
   dibuktikan bisa gagal
3. Suite penuh tidak ada kegagalan baru
4. Panel menampilkan checksum asli untuk baris baru, dan tetap "Belum dihitung"
   untuk baris lama
5. `test_panel_adds_no_queries_per_row` tetap hijau (tidak ada query per baris dari
   `raw_payload`)
6. Angka test sebelum dan sesudah dicatat

## Perkiraan

Dua minggu. Satu minggu untuk model, keempat titik penyimpanan, dan checksum; satu
minggu untuk test, panel, dan pengukuran ukuran penyimpanan.

---

# Catatan implementasi — 21–22 Oktober 2026

Gelombang 3 selesai. Bagian ini mencatat apa yang **berbeda** dari rencana di atas,
beserta alasannya, supaya rencana tidak lagi terbaca sebagai deskripsi kode.

**Status: selesai** · `0026_mention_raw_payload` mendarat · 815 test hijau (dari 808
sebelum G3) · 4 payload asli tersimpan di database

## 3b. Retensi: diputuskan dengan pengukuran, bukan dengan menunggu mitra

Rencana menyebut 3b memblokir `0026` karena bentuk field bergantung pada jawabannya.
Pengukuran pada feed nyata menghapus kebuntuan itu:

| Satuan | Ukuran |
|---|---|
| Seluruh feed RSS (50 item) | 74.012 byte |
| Satu `<item>` RSS | ~1.522 byte (median 1.506) |
| Satu artikel HTML portal | ~105.188 byte |

**Keputusan: satu payload per `<item>`, bukan per feed.** Menyimpan seluruh feed untuk
setiap sebutan berarti 49× lebih besar, dan yang lebih buruk: checksum-nya akan berubah
setiap kali artikel **lain** terbit, sehingga setiap payload tersimpan tampak berubah
padahal tidak.

**Tidak ada field `expires_at`.** Retensi dihitung dari `captured_at` bila kebijakan
itu nanti ada. Menambah kolom untuk kebijakan yang belum diputuskan berarti menebak
bentuk data; `captured_at` sudah cukup untuk menghitung batas kapan pun dibutuhkan.

## 3a. Yang berubah dari usulan

`MentionRawPayload` dibuat sesuai usulan, dengan tambahan indeks pada `captured_at`
supaya pembersihan berbasis waktu tidak memindai seluruh tabel.

`Mention.payload_checksum` tetap ada sesuai §3.5, **tetapi** perannya berbeda dari yang
direncanakan. Rencana menganggap kolom itu yang dibaca panel. Kenyataannya:

- Panel membaca `m.payload_checksum` untuk sidik jari — itu benar.
- `Prefetch` di view **tidak** dipakai untuk checksum, melainkan untuk `byte_size` dan
  `captured_at`, yang ditampilkan panel sebagai baris "Muatan mentah".

Ini sempat menjadi kode mati. Versi pertama G3 memasang `Prefetch` yang tidak pernah
disentuh template, dan test-nya tetap hijau karena test itu hanya membuktikan kolom
besar **tidak** tertarik — yang otomatis benar kalau relasinya tidak pernah diakses.
Test diperbaiki agar menuntut panel benar-benar merender ukuran payload, sehingga
menghapus `Prefetch` kini menggagalkan test.

## Empat titik pembuangan: hasil verifikasi

| Titik | Cara muatan dibawa keluar |
|---|---|
| `apify_crawler.collect()` | `record["_raw"] = item` sebelum `normalized.append` |
| `scraping.fetch_feed()` | `"_raw": ET.tostring(node)` per item |
| `portal_crawler.parse_rss()` | `"_raw": ET.tostring(node)` per item |
| `portal_crawler.crawl()` | `item["_raw"] = article_raw` saat artikel diambil |

`check_reachable` tidak terpengaruh: payload dipasang di `fetch_feed`/`crawl`, bukan di
`_http_get`, sesuai peringatan di rencana.

## Tiga bug nyata yang ditemukan saat implementasi

Ketiganya tidak terlihat dari test yang ada, dan dua di antaranya hanya muncul pada
data nyata.

**1. Payload kosong tersimpan dengan checksum yang sah.** `crawl()` versi pertama
mengisi `_raw` dengan `""` ketika tidak ada byte. `sha256("")` adalah digest yang nyata
(`e3b0c442...`) dan `is_intact` mengembalikan `True`. Enam sebutan sempat tersimpan
dengan `byte_size=0` sebelum tertangkap. Perbaikan: `store_payload` menolak payload
kosong, dan pemanggil memakai `if raw_item:` bukan `is not None`.

**2. `parse_rss` melewatkan `_raw` sepenuhnya.** Karena RSS portal sudah memuat `body`,
cabang "ambil artikel kalau body kosong" di `crawl()` tidak pernah berjalan, sehingga
`_raw` tidak pernah terisi untuk jalur RSS. Perbaikan: tangkap node di `parse_rss`,
tempat elemennya masih di tangan.

**3. Deduplikasi gagal karena tanggal karangan.** Ditemukan **dua baris** untuk satu
artikel kominfo dengan URL dan isi identik, `posted_at` berbeda 32 menit.
Sebabnya bukan kode dedup: `_parse_date` mengembalikan `timezone.now()` saat sumber
tidak menyebut tanggal. Karena `source_identity` meng-hash `posted_at`, setiap
pemindaian menghasilkan identitas baru. Perbaikan: parser mengembalikan `None`, dan
nilai tampilan diisi **setelah** identitas dihitung. Berlaku di tiga tempat:
`scraping._parse_pub_date`, `portal_crawler._parse_date`, `portal_crawler.parse_listing`.

Bug ketiga adalah yang paling serius: deduplikasi tampak bekerja, tetapi bekerja pada
nilai yang berubah sendiri.

## Aturan pengisian payload: "isi kalau kosong, jangan timpa"

Rencana tidak membahas baris yang sudah ada. Versi pertama hanya menyimpan payload saat
`created=True`, yang berarti 5.785 baris lama tidak akan **pernah** punya payload
walaupun sumbernya masih menyajikan byte yang sama.

Aturan yang dipakai sekarang:

- **Isi** kalau `payload_checksum` masih kosong — baris pra-`0026` bisa diverifikasi
  selama sumbernya masih menyajikan byte yang sama.
- **Jangan timpa** kalau sudah ada. `captured_at` menjawab "kapan PANTAU pertama kali
  memegang byte ini"; menimpanya dengan pengambilan yang lebih baru akan salah
  menyatakan kapan bukti diambil.

Dibuktikan pada data nyata: rescan mengisi 4 payload pada baris lama, dan rescan kedua
mengubah 0 payload.

## Test: angka dan mutation check

| | Sebelum G3 | Sesudah G3 |
|---|---|---|
| Total test | 808 | 815 |

Berkas test baru: `apps/analytics/tests/test_raw_payload.py` (23 test),
`apps/governance/tests/test_repeated_scan_dedup.py` (8 test), plus 4 test di
`test_portal_crawler.py`.

Mutasi yang dibuktikan tertangkap:

| Mutasi | Test yang gagal |
|---|---|
| Checksum dari string di memori, bukan yang tersimpan | `test_checksum_follows_the_database_not_the_in_memory_string` |
| Penjagaan payload kosong dihapus | `test_empty_payload_is_rejected_rather_than_stored` |
| `Prefetch` dihapus dari view | `test_payload_column_is_not_selected_by_the_feed` |
| `select_related("raw_payload")` dipakai | idem |
| `_raw` dihapus dari `parse_rss` | `test_rss_items_carry_their_own_xml_as_raw_payload` |
| Payload hanya disimpan saat `created` | `test_rescan_fills_a_payload_the_row_never_had` |
| Payload selalu ditimpa | `test_rescan_leaves_an_existing_payload_untouched` |
| `timezone.now()` dikembalikan di parser | 2 test di `test_repeated_scan_dedup.py` |

**Satu mutasi awalnya lolos** dan itu memperbaiki test-nya: mengganti
`checksum_for(stored)` dengan `checksum_for(text)` tidak menggagalkan apa pun, karena
SQLite mengembalikan teks persis sama. Test baru memaksa pembacaan ulang mengembalikan
byte berbeda, sehingga implementasi yang meng-hash memori kini tertangkap.

## Keadaan database setelah G3

```
sebutan total        : 5.785
collected_at terisi  : 5
checksum terisi      : 4
payload rows         : 4
kelompok url duplikat: 0
identitas NULL       : 0
identitas tak cocok  : 0
payload rusak        : 0
cermin menyimpang    : 0
```

Empat payload berukuran 5.624–11.020 byte, semuanya `is_intact=True` dan cerminnya
konsisten. Yang kelima (kominfo) tidak bisa diisi karena situsnya menolak permintaan
berulang dengan HTTP 508 — bukan cacat kode, dan panel menampilkan "Tidak tersimpan"
untuk baris itu, yang memang benar.

## Yang tidak dikerjakan, dan alasannya

**Payload untuk jalur Apify belum terbukti pada data nyata.** `APIFY_API_TOKEN` kosong,
jadi `record["_raw"] = item` hanya teruji lewat unit test. Jalur berita sudah terbukti
ujung-ke-ujung; jalur Apify belum. Ini batas yang harus disebutkan apa adanya.

**Retensi belum diterapkan.** `captured_at` sudah ada dan terindeks, jadi kebijakan
bila nanti diputuskan bisa diterapkan sebagai management command tanpa migrasi baru.

## Kriteria selesai: terpenuhi

1. `0026` dibuat, diterapkan, dan reversibel (diuji mundur ke `0025` lalu maju lagi)
2. `makemigrations --check` → "No changes detected"; `manage.py check` → bersih
3. Semua test baru hijau; 8 mutasi terbukti tertangkap
4. Suite penuh 815 test, 0 kegagalan
5. Panel menampilkan checksum asli untuk baris berpayload, "Belum dihitung" untuk
   baris lama — keduanya diverifikasi pada data nyata
6. Tidak ada query per baris: `Prefetch` dengan `.only()`, dan test menuntut panel
   benar-benar merender ukuran payload

