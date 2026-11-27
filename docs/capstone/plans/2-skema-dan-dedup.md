# Gelombang 2 — Skema Provenance dan Dedup per Proyek

Menyelesaikan F-01 (provenance koleksi), F-03 (dedup per proyek), dan F-05
(backfill data lama) sekaligus, dalam satu commit.

**Status: Selesai (21 Oktober 2026)** · **Skema: ya (`0025`)** · **Pemilik: Kevin**

**Satu commit, bukan tiga.** Kalau dipecah, ada jeda waktu di mana dua jalur
ingestion memakai aturan dedup berbeda — `scraping.py` sudah sadar-proyek sementara
`ingestion.py` masih global, atau sebaliknya. Pada jeda itu data bisa terduplikasi
atau hilang, dan tidak ada test yang menangkapnya karena tiap jalur diuji terpisah.

---

## Revisi 21 Oktober 2026 — apa yang berubah dan mengapa

Rencana ini diverifikasi ulang terhadap kode dan database sebelum dikerjakan. Tiga
hal di versi pertama **salah**, dan ketiganya akan menggigit tepat saat migrasi
dijalankan. Semuanya sudah diperbaiki di bawah, dengan bukti.

| # | Versi pertama | Masalah | Perbaikan |
|---|---|---|---|
| 1 | `source_identity` `blank=True` tanpa `null=True`, `unique_together` | `''` masuk index → setiap `Mention` kedua dalam satu proyek `IntegrityError` | `null=True` + `UniqueConstraint` kondisional |
| 2 | hash dari `platform\|author\|posted_at\|content` | migrasi dan ingestion tidak bisa menghasilkan nilai sama | fungsi bersama atas kolom tersimpan saja |
| 3 | "karena field nullable, seeder aman" | hanya benar untuk `collected_at`, tidak untuk field ber-constraint | seeder menghasilkan `NULL`, bukan `''` |

**Temuan tambahan:** daftar titik tulis di versi pertama tidak lengkap (hanya 2 dari 6),
dan urutan operasi migrasi tidak disebut padahal menentukan.

### Bukti 1 — `blank=True` bukan `NULL`

```
blank=True only        -> default = ''
null=True, blank=True  -> default = None
```

Di SQLite, dengan index unik pada `(project_id, source_identity)`:

```
INSERT (1,'') lalu INSERT (1,'')   ->  IntegrityError: UNIQUE constraint failed
INSERT (1,NULL) tiga kali          ->  OK, count = 3
```

Artinya `blank=True` saja membuat **setiap sebutan kedua dalam satu proyek gagal
disimpan**. Yang langsung kena: `seed.py:186` (4.000 baris `bulk_create`),
`demo_kulon_progo.py:653,944`, `test_feed.py` setUp, dan **41 titik pembuatan
`Mention` di test suite**.

Dengan `null=True` + constraint kondisional:

```
3 baris NULL dalam proyek sama   ->  OK
duplikat 'hash:abc' proyek sama  ->  ditolak
'hash:abc' di proyek lain        ->  OK
```

**Konsekuensi penting: 41 titik di test suite tidak perlu disentuh sama sekali.**

### Bukti 2 — rumus hash lama tidak bisa direproduksi

`author` berarti dua hal berbeda: FK `author_id` (bisa `NULL`) saat migrasi membaca
baris, tetapi string handle di `item["author"]` saat ingestion berjalan
(`ingestion.py:21`). `content` juga berbeda panjang: `ingestion.py:44` memegang teks
penuh, yang tersimpan `content_snippet=content[:500]` (`ingestion.py:59`), sedangkan
`scraping.py:173` memotong di `[:8000]`.

Untuk post lebih dari 500 karakter, hash migrasi dan hash ingestion **tidak akan
pernah sama** — dan hasilnya dua identitas untuk satu sebutan, yaitu duplikasi yang
justru ingin dicegah rencana ini.

Rumus pengganti di §2a hanya membaca kolom yang tersimpan. Dijalankan pada 5.780 baris
asli:

```
rows = 5780 | distinct = 5780 | collisions = 0 | rows affected = 0
```

Backfill aman. Yang salah rumusnya, bukan datanya.

### Bukti 4 — 5.780 baris itu seluruhnya data demo

Ini tidak mengubah satu baris pun di rencana, tetapi mengubah **cara membaca
hasilnya**. Verifikasi terhadap database:

```
sentiment_model:  (kosong) 5400 | demo-social-v1 220 | demo-narrative-v1 96
                  demo-incident-v1 38 | demo-curated-v1 26      = 5780
external_id:      122, SEMUANYA berawalan "demo-"
external_id bukan demo:  0
CollectionRun:    0
```

Seluruh korpus berasal dari `seed_demo_data` (`seed_analytics` 5.400 +
`seed_kulon_progo_demo` 380). **Tidak ada satu pun sebutan hasil koleksi sungguhan.**

Dua akibat untuk gelombang ini:

1. **Backfill mengisi identitas untuk data demo.** Itu tetap benar dan tetap perlu —
   `source_identity` berguna untuk dedup apa pun asal datanya. Tetapi
   `collected_at` tetap `NULL` untuk semuanya, dan `collector` tetap diturunkan dari
   `Platform.method` meskipun tidak ada koleksi yang pernah terjadi. Nilai
   `collector` untuk data demo karena itu **tidak bermakna** — pertimbangkan
   membiarkannya `''` untuk baris yang `sentiment_model` berawalan `demo`, alih-alih
   menurunkan nilai yang terlihat seperti fakta.

2. **Kriteria "nol tabrakan setelah backfill" jadi lebih lemah dari yang terlihat.**
   Nol tabrakan pada 5.780 baris demo tidak membuktikan dedup bekerja pada data
   sungguhan, karena seeder memakai RNG dengan seed tetap dan variasi teksnya
   terbatas. Test `test_cross_project_dedup` tetap jadi bukti utamanya, bukan angka
   ini.

### Bukti 3 — `unique_together` bukan pilihan yang salah karena usang

`unique_together` **tidak** deprecated di Django 6.0.8 (dipakai proyek ini). Alasannya
memakai `UniqueConstraint` murni fungsional: constraint yang dibutuhkan **kondisional**
(`WHERE source_identity IS NOT NULL`), dan `unique_together` tidak bisa mengekspresikan
itu. SQLite mendukungnya — `supports_partial_indexes = True`, terverifikasi.

---

## Prasyarat: tiga keputusan yang harus dijawab dulu

Rencana ini tidak bisa dimulai sebelum ketiganya diputuskan. Masing-masing
menentukan bentuk data yang, setelah terisi, mahal diubah.

### 2a. Dari apa `source_identity` dibentuk?

| Opsi | Jangkauan baris | Catatan |
|---|---|---|
| dari `external_id` saja | 122 (2,1%) | 5.658 baris tetap tanpa identitas |
| hash dari isi saja | 5.780 (100%) | dua sebutan berbeda bisa bertabrakan |
| hibrida | 5.780 (100%) | awalan membedakan asal nilai |

**Usulan:** hibrida.

```
external_id ada  ->  "ext:"  + external_id
selain itu       ->  "hash:" + sha256(platform_slug|author_handle|posted_at_utc|content_snippet)[:32]
```

Awalan `ext:` dan `hash:` membuat asal setiap nilai bisa dibaca langsung dari
nilainya, jadi saat audit tidak perlu menebak mana yang dari provider dan mana yang
dihitung sendiri.

**Rumus harus satu fungsi, bukan dua implementasi.** Kalau migrasi backfill dan
`ingestion.py` masing-masing menulis ulang rumusnya, cepat atau lambat keduanya
menyimpang — dan penyimpangan itu tidak terlihat sampai ada duplikat. Karena itu:

```python
# apps/analytics/identity.py  (berkas baru)
import hashlib
from datetime import timezone as dt_timezone


def source_identity_for(*, external_id, platform_slug, author_handle,
                        posted_at, content_snippet):
    """Identity derived from persisted columns only, so the backfill migration
    and the live ingestion paths compute the same value for the same row."""
    if external_id:
        return "ext:" + external_id

    if posted_at is not None and posted_at.tzinfo is not None:
        posted_at = posted_at.astimezone(dt_timezone.utc)

    parts = [
        platform_slug or "",
        author_handle or "",
        posted_at.isoformat() if posted_at else "",
        content_snippet or "",
    ]
    return "hash:" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]
```

Empat pilihan di dalamnya, masing-masing menutup satu cara gagal:

| Pilihan | Mengapa |
|---|---|
| `author_handle`, bukan `author` FK | FK bisa `NULL`; `author_handle` `NOT NULL` dan 0 baris kosong |
| `content_snippet`, bukan `content` penuh | hanya `content_snippet` yang tersimpan di baris |
| `posted_at` dinormalisasi ke UTC | `USE_TZ=True`; tanpa ini, nilai bergantung zona proses |
| `platform_slug`, bukan objek `Platform` | migrasi bisa jalan sebelum cache relasi siap |

Terverifikasi pada data asli: `posted_at` 0 baris `NULL`, `author_handle` 0 baris
kosong, `content_snippet` 0 baris kosong. Jadi tidak ada cabang yang menghasilkan
`hash:` atas nilai kosong.

Yang perlu diterima: untuk 5.658 baris, `source_identity` adalah **turunan**, bukan
catatan asli platform. Boleh dipakai untuk dedup, tidak boleh disebut "identitas
dari sumber". Ini harus tertulis sebagai komentar di model.

### 2b. `external_id` unik global dilepas?

`apps/analytics/models.py:129` sekarang:

```python
external_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
```

`unique=True` inilah penyebab dua test yang gagal. Saat proyek B mengimpor sebutan
yang sama, `get_or_create` menemukannya lewat `external_id` dan mengembalikan baris
milik proyek A — proyek B tidak pernah dapat sebutannya.

**Usulan:** lepas `unique=True`, pindahkan ke constraint komposit **kondisional**.

```python
class Meta:
    constraints = [
        models.UniqueConstraint(
            fields=["project", "source_identity"],
            condition=Q(source_identity__isnull=False),
            name="uniq_mention_project_source_identity",
        ),
    ]
```

`external_id` tetap disimpan sebagai atribut untuk penelusuran balik ke provider,
hanya bukan lagi kunci keunikan.

**Mengapa kondisional, dan mengapa bukan `unique_together`.** Dua alasan, keduanya
sudah diuji:

1. `source_identity` harus `null=True` (lihat §Perubahan skema), sehingga baris tanpa
   identitas menyimpan `NULL`. Tanpa `condition=`, `NULL` tidak ikut dihuni index —
   jadi tidak berbahaya, tetapi constraint-nya jadi tidak menyatakan maksudnya.
   Dengan `condition=`, index hanya berisi baris yang memang punya identitas.
2. `unique_together` tidak bisa mengekspresikan `WHERE`, jadi tidak bisa dipakai di
   sini. Bukan karena usang — di Django 6.0.8 ia masih didukung penuh.

**`source_url` punya masalah sama** (`models.py:147`, `unique=True`). Meskipun saat
ini 0 baris memakainya, jalur berita (`scraping.py:166`) aktif dan akan terkena bug
yang sama. **Ubah keduanya di migrasi yang sama** — memisahkan berarti meninggalkan
bug yang sama di jalur lain.

### 2c. Baris lama yang tidak bisa di-backfill ditandai bagaimana?

**Usulan:** `NULL`.

```python
collected_at = models.DateTimeField(null=True, blank=True)
collector = models.CharField(max_length=50, blank=True)   # "" = tidak diketahui
```

Alasan: `NULL` sudah jadi idiom di model ini. `attributed_at` (`models.py:160`) dan
`toxicity_score` (`models.py:165`) memakai pola sama, dengan komentar di
`models.py:162-164` bahwa `NULL` berarti "belum dianalisis" dan itu berbeda dari
"dianalisis dan bersih".

Sentinel seperti `"1970-01-01"` terlihat rapi di query tetapi menciptakan masalah
lebih besar: setiap pembacaan harus ingat mengecualikannya, dan satu tempat yang
lupa akan menghitung 1970 sebagai tanggal koleksi sungguhan.

**Jangan** mengisi `collected_at` dengan `posted_at`. Itu dua fakta berbeda —
kapan konten tayang versus kapan PANTAU mengambilnya — dan menukarnya menghasilkan
catatan provenance palsu yang tidak bisa dibedakan pembaca dari yang asli.

---

## Perubahan skema

Migrasi `0025`, di `apps/analytics/models.py` pada class `Mention`:

```python
# Derived, not observed. For rows without an external_id this value is computed
# from the row's own columns; it is fit for deduplication and must not be
# presented as "the identity the platform gave us".
source_identity = models.CharField(max_length=80, null=True, blank=True)

collected_at = models.DateTimeField(null=True, blank=True)
collector    = models.CharField(max_length=50, blank=True)
```

**`source_identity` harus `null=True`, bukan hanya `blank=True`.** Ini koreksi
terhadap versi pertama rencana, dan alasannya bukan gaya:

```
blank=True only        -> default = ''
null=True, blank=True  -> default = None
```

`blank=True` adalah validasi form; kolomnya tetap `NOT NULL DEFAULT ''`. Karena
`source_identity` ikut di dalam index unik, `''` membuat baris kedua dalam proyek yang
sama gagal:

```
INSERT (1,'') lalu INSERT (1,'')  ->  IntegrityError: UNIQUE constraint failed
```

Yang langsung patah tanpa koreksi ini: `seed.py:186` (`bulk_create` 4.000 baris),
`demo_kulon_progo.py:653,944`, `test_feed.py` setUp (dua sebutan di `project_a`), dan
total **41 titik pembuatan `Mention` di test suite**.

Dengan `null=True`, keempat puluh satu titik itu tidak perlu disentuh. Terverifikasi:

```
3 baris NULL dalam proyek sama   ->  OK
duplikat 'hash:abc' proyek sama  ->  ditolak
'hash:abc' di proyek lain        ->  OK
```

`collected_at` dan `collector` tetap `blank=True` tanpa `null=True` untuk `collector`
karena keduanya **tidak** ikut constraint; `''` pada `collector` berarti "tidak
diketahui" dan aman berulang.

**Ketiga field harus nullable atau berdefault.** `analytics/seed.py:173,244` dan
`core/demo_kulon_progo.py:633,873,914` memakai `bulk_create` tanpa field-field ini.
Kalau dibuat wajib, semua seeder itu patah.

Ubah juga:

```python
# models.py:129
external_id = models.CharField(max_length=64, null=True, blank=True)   # unique dilepas

# models.py:147
source_url = models.URLField(max_length=500, null=True, blank=True)    # unique dilepas

# class Meta  (models.py:180)
constraints = [
    models.UniqueConstraint(
        fields=["project", "source_identity"],
        condition=Q(source_identity__isnull=False),
        name="uniq_mention_project_source_identity",
    ),
]
```

`Q` perlu diimpor: `from django.db.models import Q`.

---

## Backfill dalam migrasi

### Urutan operasi — tidak boleh ditukar

Versi pertama rencana tidak menyebut urutan, padahal urutannya yang menentukan:

```
0025  1. AddField  source_identity / collected_at / collector   (semua nullable)
      2. RunPython backfill: isi source_identity untuk 5.780 baris
      3. AddConstraint uniq_mention_project_source_identity
```

Constraint **setelah** backfill, bukan sebelumnya. Kalau dibalik, index dibangun di
atas 5.780 `NULL` (tidak berguna sebagai jaring pengaman), lalu backfill berjalan
tanpa perlindungan apa pun — dan tabrakan baru ketahuan setelah 5.780 baris ditulis.

`reverse_code` membalik urutan itu: drop constraint → drop fields.

### Tiga kelompok baris, tiga perlakuan

| Kelompok | Jumlah | `source_identity` | `collected_at` | `collector` |
|---|---|---|---|---|
| Punya `external_id` | 122 | `"ext:" + external_id` | `NULL` | `""` |
| Punya `source_url` saja | 0 | `"hash:" + sha256(...)` | `NULL` | `""` |
| Tanpa keduanya | 5.658 | `"hash:" + sha256(...)` | `NULL` | `""` |

**`collected_at` selalu `NULL` untuk data lama.** Tidak ada pengecualian. Data itu
tidak pernah disimpan, jadi tidak bisa dipulihkan, dan mengisinya dengan nilai
apa pun adalah mengarang.

**Koreksi 21 Oktober 2026 — `collector` juga harus `""`, bukan dari `platform.method`.**

Rencana awal menulis "`collector` bisa diturunkan dari `Platform.method`". Itu salah,
dan implementasi pertama saya sempat melakukannya sebelum diperbaiki. Hasilnya:
4.581 baris mendapat `collector='apify'` dan 819 mendapat `collector='internal'`, di
database yang `CollectionRun.objects.count() == 0`. Tidak ada satu pun baris itu yang
pernah dikoleksi.

Alasannya lebih dalam daripada "deteksi demo-nya kurang tepat":

> `Platform.method` menjawab **bagaimana platform ini *akan* dikoleksi**. Ia tidak
> menjawab **bagaimana baris ini *dulu* dikoleksi**. Dua fakta berbeda, dan menukar
> yang satu dengan yang lain menghasilkan catatan provenance yang tidak bisa dibedakan
> pembaca dari yang asli.

Deteksi lewat `sentiment_model.startswith("demo")` juga tidak menolong: 5.400 baris
`seed_analytics` punya `sentiment_model` kosong, jadi lolos sebagai "bukan demo"
padahal juga bukan hasil koleksi.

Karena itu: `collector` **hanya** diisi oleh jalur ingestion, pada saat baris benar-benar
dikoleksi. Backfill tidak menyentuhnya.

### Backfill harus memanggil fungsi yang sama dengan ingestion

```python
from apps.analytics.identity import source_identity_for

for mention in Mention.objects.select_related("platform").iterator():
    mention.source_identity = source_identity_for(
        external_id=mention.external_id,
        platform_slug=mention.platform.slug,
        author_handle=mention.author_handle,
        posted_at=mention.posted_at,
        content_snippet=mention.content_snippet,
    )
    Mention.objects.filter(pk=mention.pk).update(
        source_identity=mention.source_identity
    )
```

Dua catatan implementasi:

- **`.iterator()` + `.update()` per baris**, bukan `bulk_update` seluruh tabel.
  5.780 baris masih nyaman, tetapi pola ini tetap benar untuk database yang lebih
  besar dan tidak menahan seluruh tabel di memori.
- **Jangan impor model langsung di dalam migrasi** kalau migrasi perlu hidup lama —
  gunakan `apps.get_model("analytics", "Mention")`. Untuk fungsi murni
  `source_identity_for` impor biasa aman, karena ia tidak menyentuh ORM.

**Migrasi harus reversibel.** Sediakan `reverse_code` yang menghapus ketiga field.
Pola test dua arah ada di
`apps/governance/tests/test_actor_reference_migration.py`.

**Migrasi harus idempoten untuk data baru.** Setelah `0025` berjalan, ingestion
baru mengisi ketiga field sendiri. Kalau migrasi dijalankan ulang (misalnya di
lingkungan lain), baris yang sudah punya `source_identity` tidak boleh ditimpa —
tambahkan `filter(source_identity__isnull=True)` pada queryset backfill.

---

## Perubahan kode ingestion

Versi pertama rencana hanya menyebut dua berkas. Titik tulis sebenarnya ada enam.
Daftar lengkap, terverifikasi terhadap kode:

| Berkas:baris | Sekarang | Harus jadi |
|---|---|---|
| `ingestion.py:40` | `filter(external_id=...)` global | `filter(project=project, source_identity=...)` |
| `ingestion.py:53-76` | `create(...)` tanpa provenance | isi `source_identity`, `collected_at=timezone.now()`, `collector` |
| `scraping.py:166-187` | `get_or_create(source_url=...)` global | `get_or_create(project=project, source_identity=...)` |
| `scraping.py:185` | `"is_scraped": True` | **tetap** — lihat catatan di bawah |
| `seed.py:173-186`, `244-261` | `bulk_create` tanpa identity | biarkan `NULL`; data demo jujur sebagai demo |
| `demo_kulon_progo.py:564` | `get_or_create(external_id=...)` global | sadar-proyek, atau biarkan `NULL` |

### `apps/governance/ingestion.py`

| Baris | Sekarang | Harus jadi |
|---|---|---|
| L40 | predikat dedup global | predikat `(project, source_identity)` |
| L53-76 | `Mention.objects.create(...)` | isi `source_identity`, `collected_at`, `collector` |

`collected_at` diisi `timezone.now()` untuk baris baru — waktu koleksi sesungguhnya,
bukan `posted_at` dari platform.

`source_identity` dihitung dengan `source_identity_for(...)`, memakai
`content_snippet=content[:500]` — **nilai yang benar-benar disimpan**, bukan `content`
penuh. Ini yang membuat hash ingestion sama dengan hash backfill.

`collector` diisi dari `platform.method`.

### `apps/governance/scraping.py`

| Baris | Sekarang | Harus jadi |
|---|---|---|
| L166 | `get_or_create(source_url=...)` global | sadar-proyek, kunci `source_identity` |

**Jebakan:** `comment_crawler.py:167-173` sengaja menambahkan fragmen
`#pantau-comment-{hash}` ke `source_url` untuk membedakan komentar dari post
induknya. Setiap kanonikalisasi URL untuk dedup **tidak boleh menghapus fragmen
itu** — kalau dihapus, semua komentar bertabrakan dengan post induknya dan saling
menimpa.

### `is_scraped` tetap ditulis, berhenti dibaca

`scraping.py:185` dan `ingestion.py:70` menulis `is_scraped=True`. **Jangan hapus
kedua baris itu di gelombang ini.** Tiga assert yang ada membacanya:

```
apps/governance/tests/test_ingestion.py:44   assertTrue(mention.is_scraped)
apps/governance/tests/test_scraping.py:49    assertTrue(mention.is_scraped)
apps/governance/tests/test_views.py:163      filter(is_scraped=True).count() == 0
```

Aturan gelombang "tidak ada baris assert lama yang terhapus" akan dilanggar oleh
gelombang ini sendiri kalau penulisannya dicabut sekarang. Yang berhenti memakai
`is_scraped` adalah **pembacaan** — itu pekerjaan Gelombang 4, dan hanya bisa
dilakukan setelah `collected_at` ada.

---

## Test yang harus ditulis

### Yang harus jadi hijau (sudah ada, jangan diubah assertion-nya)

```
apps/governance/tests/test_cross_project_dedup.py
  test_the_second_project_still_gets_a_mention
  test_the_second_project_is_not_treated_as_a_duplicate
```

Kedua test ini merah hari ini. Kalau jadi hijau tanpa perubahan skema, ada yang
menambal gejala — periksa.

### Yang harus ditambah

| Test | Invarian |
|---|---|
| `test_source_identity_prefers_external_id_when_present` | baris dengan `external_id` dapat awalan `ext:` |
| `test_source_identity_falls_back_to_content_hash` | baris tanpa `external_id` dapat awalan `hash:` |
| `test_source_identity_is_stable_across_runs` | dua kali hitung, hasil sama |
| `test_collected_at_is_set_for_new_mentions` | baris baru punya `collected_at`, bukan `NULL` |
| `test_collected_at_is_not_backfilled_from_posted_at` | baris lama tetap `NULL` setelah migrasi |
| `test_comment_url_fragment_survives_dedup` | komentar tetap terpisah dari post induk |
| `test_migration_forward_and_backward` | migrasi dua arah lulus pada data 2 tenant |

Lima test tambahan, lahir dari revisi ini:

| Test | Invarian | Menangkap bug apa |
|---|---|---|
| `test_two_mentions_without_identity_coexist_in_one_project` | dua baris `NULL` di proyek sama bisa hidup berdampingan | `blank=True` tanpa `null=True` |
| `test_backfill_and_live_ingestion_agree_on_identity` | fungsi yang sama menghasilkan nilai sama untuk baris yang sama | dua implementasi rumus yang menyimpang |
| `test_identity_uses_stored_snippet_not_full_content` | post >500 char: hash migrasi = hash ingestion | `content` penuh vs `content_snippet` |
| `test_identity_is_stable_across_timezones` | `posted_at` naive vs aware → nilai sama | normalisasi UTC yang lupa |
| `test_demo_seed_rows_have_null_identity` | seeder tidak mengarang identitas | seeder mengisi `''` alih-alih `NULL` |

Test pertama di tabel kedua adalah yang paling murah dan paling menentukan. Ia gagal
dalam hitungan detik kalau `source_identity` dibuat `blank=True` saja, dan
kegagalannya menjelaskan dirinya sendiri — jauh lebih baik daripada 41 test lain yang
gagal bersamaan dengan pesan `IntegrityError` tanpa konteks.

Test terakhir butuh fixture dua tenant dengan beberapa proyek, sesuai kebutuhan
pengujian migrasi.

---

## Jebakan yang sudah teridentifikasi

**`blank=True` bukan `NULL`.** Jebakan yang paling mahal di gelombang ini, dan versi
pertama rencana sempat salah di sini. `blank=True` hanya memengaruhi validasi form;
kolomnya tetap `NOT NULL DEFAULT ''`. Untuk field yang ikut di dalam index unik,
`''` berarti setiap baris kedua dalam satu proyek gagal disimpan. Selalu `null=True`
untuk field ber-constraint yang boleh kosong.

**Rumus hash harus satu fungsi.** Kalau migrasi dan `ingestion.py` menulis rumusnya
masing-masing, keduanya akan menyimpang tanpa ada yang menyadari. Gejalanya bukan
error, tetapi duplikat yang muncul berbulan-bulan kemudian. Semua jalur memanggil
`source_identity_for(...)`.

**`bulk_create` di seeder.** `analytics/seed.py:173,244` dan
`core/demo_kulon_progo.py:633,873,914` membuat `Mention` tanpa field baru. Karena
field nullable, ini aman — **dan harus tetap `NULL`, bukan `''`**. Seeder yang mengisi
`source_identity` akan membuat data demo terlihat seperti hasil koleksi sungguhan.
Kalau ingin seeder menghasilkan data berprovenance, itu perubahan terpisah.

**`_external_id` di `apify_crawler.py:244-247`** membangun ID dari MD5 dipotong 48
bit. Test di `apps/governance/tests/test_apify_crawler.py:83-88` mengunci awalan dan
stabilitasnya. Rencana ini **tidak** mengubahnya, jadi test itu harus tetap hijau
tanpa disentuh. Kalau gagal, ada yang berubah di luar rencana.

**`source_url` unik per proyek** berarti dua proyek bisa menyimpan URL yang sama.
Ini memang tujuannya, tetapi perlu diperiksa: apakah ada kode yang mengasumsikan
`source_url` unik global? Sudah dicari — tidak ada `get_or_create(source_url=...)`
selain di `scraping.py:166`, dan `selectors.py:1302` hanya membaca. Aman.

**`is_scraped` masih ditulis.** Lihat §"`is_scraped` tetap ditulis, berhenti dibaca".
Mencabut penulisannya sekarang akan mematahkan tiga assert lama dan melanggar aturan
gelombang.

---

## Kriteria selesai

1. `makemigrations --check --dry-run` menghasilkan "No changes detected" setelah
   `0025` dibuat dan diterapkan
2. Dua test `test_cross_project_dedup` hijau
3. Semua test baru hijau, dan masing-masing sudah dibuktikan bisa gagal
   (rusak kode dengan sengaja, test harus menangkap)
4. Suite penuh: tidak ada kegagalan baru
5. Migrasi maju dan mundur lulus pada data dua tenant
6. Tidak ada baris `assert` lama yang terhapus
7. Angka test sebelum dan sesudah dicatat
8. **`source_identity` `null=True`** dan constraint-nya kondisional — dibuktikan oleh
   `test_two_mentions_without_identity_coexist_in_one_project`
9. **Nol tabrakan** setelah backfill pada data asli:
   `SELECT project_id, source_identity, count(*) ... HAVING count(*) > 1` kosong
10. **41 titik pembuatan `Mention` di test suite tidak diubah** — kalau ada yang perlu
    diubah, `null=True` belum bekerja sebagaimana mestinya

---

## Catatan implementasi — 21 Oktober 2026

G2 sudah dikerjakan. Bagian ini mencatat apa yang **berbeda** dari rencana di atas,
supaya rencana tidak terbaca lebih rapi daripada kenyataannya.

### Yang berjalan sesuai rencana

| Kriteria | Hasil |
|---|---|
| `makemigrations --check --dry-run` | "No changes detected" |
| `test_cross_project_dedup` | 4/4 hijau (2 di antaranya tadinya merah) |
| Backfill pada data asli | 5.780 baris → 5.780 identitas, **0 tabrakan** |
| Distribusi prefix | `hash:` 5.658, `ext:` 122 |
| `collected_at` terisi setelah backfill | **0** (sesuai aturan) |
| `collector` terisi setelah backfill | **0** |
| Suite penuh | 757 → **779 test, 0 gagal** |
| Migrasi mundur lalu maju | lulus dua arah pada data asli |

Mutation check yang dijalankan, semuanya tertangkap:

| Mutasi | Test yang menangkap |
|---|---|
| Normalisasi UTC dihapus dari `identity.py` | `test_is_stable_across_timezones` |
| Hash memotong ulang snippet ke 500 | `test_uses_stored_snippet_not_full_content` |
| Cakupan `project` dihapus dari `get_or_create` (`scraping.py`) | 2 error di `test_cross_project_dedup` |
| Panel selalu menulis "Tidak tercatat" | `test_collected_at_is_rendered_when_recorded` |
| Panel memakai `platform.method` sebagai `collector` | 2 test collector |
| Salinan `_identity_for` di migrasi diubah 32 → 31 char | `test_migration_formula_matches_live_function` |

### Dua koreksi terhadap rencana

**1. `collector` tidak boleh di-backfill.** Sudah dijelaskan di
§"Tiga kelompok baris". Rencana awal salah; implementasi pertama sempat mengikutinya
dan menghasilkan 5.400 baris dengan `collector` karangan. Diperbaiki dengan
memundurkan migrasi ke `0024` lalu menjalankannya ulang.

**2. Regresi laten di seeder `demo_kulon_progo.py:564`.** Tidak ada di rencana, dan
baru terlihat saat memeriksa semua titik penulisan `Mention`:

```python
Mention.objects.get_or_create(external_id=f"demo-kulon-progo-news-{index:02d}", ...)
```

Dulu aman karena `external_id` unik **global** — satu-satunya baris yang mungkin
cocok adalah milik proyek itu sendiri. Setelah `0025` melepas keunikan global (inti
perbaikan F-03), lookup itu bisa mengenai baris **proyek lain**, lalu menempelkan
`IssueLabel` proyek ini ke sebutan yang bukan miliknya. Diperbaiki dengan menambahkan
`project=project` ke lookup.

Ini pelajaran yang berlaku umum untuk gelombang berikutnya: **setiap**
`get_or_create`/`filter` yang dulu bersandar pada keunikan global `external_id` atau
`source_url` harus diperiksa. Yang sudah diperiksa dan bersih: `ingestion.py:74`,
`scraping.py:182`, `seed.py` (tidak memakai `external_id`), `demo_kulon_progo.py`
(titik lain memakai `bulk_create`/`create`).

### Bukti jalur nyata berjalan tanpa Apify

Setelah `0025`, jalur berita dijalankan sungguhan pada proyek Kulon Progo:

```
CollectionRun dibuat = 15
  news:www.prolimannews.id           items=4  completed
  news:kominfo.kulonprogokab.go.id   items=1  completed
  sisanya                            items=0  completed
sebutan dengan collected_at: sebelum = 0  sesudah = 5
```

Lima baris itu kini punya `collector='internal'`, `collected_at` terisi, dan
`source_url` asli. Kesepakatan `is_scraped` dengan `collected_at` juga diverifikasi:

```
is_scraped=True            = 5
collected_at terisi        = 5
is_scraped=True tapi collected_at NULL = 0
```

Angka itu penting untuk G4: `collected_count` di `selectors.py:1524` masih membaca
`is_scraped`, dan untuk sementara ia menghasilkan angka yang **sama** dengan
`collected_at`. G4 tetap harus memindahkannya, tapi sekarang ada bukti keduanya
sepakat sebelum pemindahan dilakukan.

### Yang belum dikerjakan

- G3 (payload mentah + checksum) belum. Karena itu panel masih menulis
  "Belum dihitung" pada baris checksum, dan itu **benar** — bukan bug.
- `collected_at` belum masuk `selectors.py`; G4 yang memindahkannya.
- Fixture Apify bertanda `demo-fixture` belum dibuat. Ia baru berguna setelah G3,
  karena tanpa payload tersimpan tidak ada checksum yang bisa ditampilkan.

### Verifikasi dua arah, 22 Oktober 2026 — dengan sidik jari

"Lulus dua arah" mudah diklaim dan sulit diperiksa. Yang dijalankan bukan sekadar
memundurkan lalu memajukan migrasi, tetapi membandingkan **isi korpus** sebelum dan
sesudah siklus penuh, lewat sidik jari atas seluruh pasangan `(project_id,
source_identity)`:

```powershell
Copy-Item db.sqlite3 db.rehearsal.sqlite3
$env:DATABASE_URL="sqlite:///db.rehearsal.sqlite3"
python manage.py migrate analytics 0024     # mundur
python manage.py migrate analytics          # maju lagi
```

Hasil:

```
MUNDUR
  Unapplying analytics.0026_mention_raw_payload                    OK
  Unapplying analytics.0025_mention_provenance_and_project_identity OK
  kolom baru masih ada?  source_identity False, collected_at False,
                         collector False, payload_checksum False
  mentions setelah mundur = 5785        <- tidak ada baris hilang

MAJU LAGI
  identity set = 5785   ext: 122   hash: 5663   duplikat = 0
  sidik jari korpus = 817c9e6d6bc80abd6d5b6379b15e914c

DB ASLI (sebelum siklus)
  sidik jari korpus = 817c9e6d6bc80abd6d5b6379b15e914c   <- identik
```

Dua hal yang dibuktikan angka ini, dan tidak dibuktikan oleh "migrasi OK":

1. **Backfill deterministik.** Menjalankan ulang formula atas 5.785 baris
   menghasilkan nilai yang sama persis, bukan sekadar tidak error.
2. **Tidak ada kehilangan data.** 5.785 baris masuk, 5.785 baris keluar, tanpa
   duplikat dan tanpa tabrakan constraint.

`clear_identity` juga terbukti bekerja: setelah mundur, `source_identity` benar-benar
kosong, jadi siklus berikutnya menguji backfill dari nol — bukan memakai nilai lama
yang kebetulan tertinggal.

Salinan rehearsal dihapus setelah pengukuran; database asli tidak pernah menjadi
sasaran percobaan.

## Perkiraan

**Satu minggu** (revisi dari dua minggu), karena tiga hal yang sebelumnya dianggap
risiko sudah diukur dan ternyata bersih:

| Pekerjaan | Perkiraan |
|---|---|
| `identity.py` + migrasi tiga langkah | 2 hari |
| Dua jalur ingestion + sadar-proyek | 3 hari |
| Test baru + mutation check + verifikasi dua arah | 2 hari |

Dua minggu di versi pertama mengasumsikan 41 titik test perlu disentuh dan backfill
mungkin bertabrakan. Keduanya terverifikasi tidak terjadi: `null=True` membebaskan
test suite, dan 5.780 baris menghasilkan 5.780 identitas unik tanpa tabrakan.

