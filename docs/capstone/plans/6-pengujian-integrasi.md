# Gelombang 6 — Pengujian Integrasi

**Status: Selesai (22 Oktober 2026)** · **Skema: tidak berubah** · **Pemilik: Freta**

Menguji alur penuh dari ingestion sampai panel bukti, termasuk isolasi tenant, hak
akses, dedup, kegagalan worker, timeout, dan retry.

Ini bukan menambah test unit. Ini menguji **sambungan** antar bagian, tempat bug yang
paling mahal biasanya bersembunyi.

---

## Mengapa perlu, padahal sudah 825 test

Test yang ada menguji setiap bagian secara terpisah: `ingestion.py` diuji, `scraping.py`
diuji, view feed diuji, panel diuji. Yang belum diuji adalah **rantainya**:

```
Apify/crawler -> orchestrator -> CollectionRun -> ingestion -> Mention
   -> metrics/evidence -> view feed -> panel bukti
```

Bug yang lolos dari test unit biasanya berbentuk "A dan B masing-masing benar, tetapi
sambungannya salah". Contoh nyata dari Gelombang 2 yang akan datang: `scraping.py`
sudah sadar-proyek tetapi `ingestion.py` masih global. Kedua modul lolos test
masing-masing, tetapi rantainya rusak.

---

## Delapan kriteria §4.3, dipetakan

Proposal §4.3 menetapkan **delapan** kriteria penyelesaian, bukan enam. Sebagian sudah
terpenuhi gelombang sebelumnya; gelombang ini menutup sisanya. Memetakan kedelapan
lebih aman daripada mengandalkan ingatan, karena kriteria yang tidak dipetakan
cenderung terlupa sampai akhir.

| # | Kriteria §4.3 | Ditutup di | Status |
|---|---|---|---|
| 1 | Tiap perilaku baru punya test unit **dan** integrasi | G2–G5, G6 | **selesai** |
| 2 | Endpoint berbasis ID diuji: tenant sendiri, tenant lain, tiap peran | **G6** | **selesai** |
| 3 | Dedup `(project, source_identity)` diuji pada sebutan sama di proyek berbeda | G2, diperkuat G6 | **selesai** |
| 4 | Migrasi maju **dan** mundur, data ≥2 tenant dan beberapa proyek | **G2**, diotomatiskan G6 | **selesai** |
| 5 | Checksum dapat dihitung ulang dan hasilnya sama; perubahan → beda | **G3**, diulang G6 | **selesai** |
| 6 | Ingestion diuji: berhasil, timeout, retry, kegagalan worker | **G6** | **selesai** |
| 7 | Data lama tanpa provenance tetap terbaca dan tampil | G2, **G6** | **selesai** |
| 8 | Panel menampilkan provenance sesuai data, tidak membocorkan info sensitif | G1, **G6** | **selesai** |

Kriteria 1 adalah yang paling mudah dianggap selesai padahal belum. Test unit hampir
selalu ada; test integrasi hampir selalu kurang. Itulah alasan gelombang ini ada.

---

## Skenario yang harus diuji

### 1. Alur berhasil, ujung ke ujung

Item masuk dari Apify, tersimpan sebagai `Mention` dengan provenance lengkap, muncul di
feed, panel menampilkan semua komponen yang tersedia.

**Yang dibuktikan:** tidak ada bagian yang putus. (kriteria 1, 6)

### 2. Timeout

Penyedia tidak menjawab dalam batas waktu. Yang harus terjadi: tidak ada `Mention`
setengah jadi, tidak ada `CollectionRun` yang menggantung di status "berjalan" selamanya.

**Yang dibuktikan:** kegagalan tidak meninggalkan data sampah. (kriteria 6)

### 3. Retry

Percobaan kedua setelah gagal. Yang harus terjadi: **tidak ada duplikat**. Ini yang
paling mudah salah, karena percobaan pertama mungkin sudah menyimpan sebagian data
sebelum gagal.

**Yang dibuktikan:** dedup bekerja pada percobaan ulang, bukan hanya pada data baru.
(kriteria 6)

### 4. Kegagalan worker

Proses mati di tengah job. Yang harus terjadi: data yang sudah tersimpan tetap utuh, dan
job bisa dijalankan ulang tanpa menggandakan.

**Yang dibuktikan:** tidak ada kehilangan maupun duplikasi. (kriteria 6)

Jaminan "tidak menggandakan" di sini datang dari **dedup (Gelombang 2)**, bukan dari
lease (Gelombang 5). Menjalankan ulang job yang sama harus menghasilkan nol baris baru
karena `(project, source_identity)` sudah ada — bukan karena ada sewa yang mencegahnya.
Itulah sebabnya skenario ini bisa diuji meskipun Gelombang 5 dilewati.

Lease menyelesaikan masalah berbeda: mencegah dua worker menjalankan job yang sama
**secara bersamaan**. Itu diuji di Gelombang 5, bukan di sini.

### 5. Isolasi tenant per endpoint ID

Tenant A tidak bisa melihat sebutan tenant B lewat jalur mana pun. Ini harus diuji
**per endpoint**, bukan sekali di feed: detail sebutan, ekspor, panel, koreksi sentimen,
dan API.

**Yang dibuktikan:** `scope_to_tenant` dipakai di semua jalur, bukan hanya di feed.
(kriteria 2, 8)

> **Catatan 21 Oktober 2026 — cakupan isolasi tenant saat ini lebih sempit dari yang
> diasumsikan.** Dari 74 berkas test, hanya **satu** yang menyebut `scope_to_tenant`
> secara eksplisit: `apps/core/tests/test_tenant_isolation.py`. Artinya isolasi tenant
> saat ini diuji di tingkat helper, bukan di tiap endpoint.
>
> Ini memperkuat alasan gelombang ini ada, dan menaikkan bobotnya: skenario 5 dan 6
> bukan "memperkuat test yang sudah ada", melainkan **menutup celah yang belum pernah
> diuji per endpoint sama sekali**. Perkirakan waktu lebih banyak untuk dua skenario
> ini daripada enam skenario lainnya.

### 6. Matriks peran

Untuk setiap endpoint berbasis ID, uji dengan setiap peran: analis, administrator data,
peninjau. Bukan hanya "ditolak untuk tenant lain", tetapi juga **diizinkan untuk peran
yang berhak** — test yang hanya menguji penolakan akan lolos meskipun endpoint-nya
menolak semua orang.

**Yang dibuktikan:** hak akses bekerja dua arah. (kriteria 2, 8)

### 7. Checksum dihitung ulang

Dua arah, dan keduanya wajib:

| Arah | Harapan |
|---|---|
| Hitung ulang dari payload tersimpan | hasilnya **sama** dengan yang tersimpan |
| Ubah satu byte, hitung ulang | hasilnya **berbeda** |

**Yang dibuktikan:** checksum benar-benar mendeteksi perubahan. Test yang hanya
membuktikan "hash stabil" tidak membuktikan apa pun tentang integritas, dan test yang
hanya membuktikan "berubah → beda" tidak membuktikan nilainya bisa direproduksi.
(kriteria 5)

### 8. Migrasi maju dan mundur pada data dua tenant

Jalankan `0025`/`0026`/`0027` maju, periksa data, lalu **mundur**, periksa lagi, lalu
maju sekali lagi. Pada data yang memuat ≥2 tenant dan beberapa proyek.

**Yang dibuktikan:** migrasi bisa dibalik tanpa kehilangan data. Migrasi mundur yang
tidak pernah diuji adalah migrasi mundur yang tidak berfungsi — dan baru diketahui
justru saat dibutuhkan untuk rollback. (kriteria 4)

### 9. Data lama tanpa provenance tetap terbaca

Baris hasil backfill (dan 5.658 baris yang tidak bisa di-backfill) harus tetap muncul di
feed, tetap bisa diekspor, dan panelnya tidak error — hanya menampilkan "tidak
tercatat".

**Yang dibuktikan:** F-05 tidak memecahkan tampilan data lama. (kriteria 7)

---

## Pola test yang dipakai

### Data dua tenant, beberapa proyek

Setiap skenario dijalankan pada data yang memuat sedikitnya dua tenant dan beberapa
proyek, sesuai proposal §4.3. Tanpa itu, bug dedup lintas proyek tidak akan muncul.

```python
def setUp(self):
    self.tenant_a = Tenant.objects.create(name="Instansi A")
    self.tenant_b = Tenant.objects.create(name="Instansi B")
    self.project_a1 = Project.objects.create(tenant=self.tenant_a, name="Proyek A1")
    self.project_a2 = Project.objects.create(tenant=self.tenant_a, name="Proyek A2")
    self.project_b1 = Project.objects.create(tenant=self.tenant_b, name="Proyek B1")
```

Perhatikan **dua proyek dalam satu tenant**. Banyak bug dedup hanya muncul pada
kombinasi itu: kode yang sadar-tenant tetapi tidak sadar-proyek akan lolos kalau hanya
ada satu proyek per tenant.

### Penyedia palsu yang bisa gagal

Jangan pakai jaringan sungguhan. Buat penyedia palsu yang bisa disuruh gagal, timeout,
atau berhasil pada percobaan ke-n:

```python
class FlakyProvider:
    def __init__(self, fail_times=0, timeout=False):
        self.fail_times = fail_times
        self.timeout = timeout
        self.calls = 0

    def fetch(self, query):
        self.calls += 1
        if self.timeout:
            raise TimeoutError("provider did not answer")
        if self.calls <= self.fail_times:
            raise RuntimeError("provider failed")
        return [{"id": "1", "text": "contoh"}]
```

### Pemeriksaan jumlah data, bukan hanya keberadaan

Setelah retry, jangan hanya cek "ada 1 sebutan". Cek **jumlahnya tepat 1**:

```python
self.assertEqual(Mention.objects.count(), 1)   # bukan assertTrue(exists())
```

`assertTrue(exists())` lolos meskipun ada 5 duplikat.

---

## Berkas test

**Dua berkas, bukan satu.** Rencana awal mengusulkan satu berkas terpusat di
`apps/governance`. Pemisahan yang dipakai di sini bukan menurut app, melainkan
menurut **pertanyaan yang dijawab**:

| Berkas | Pertanyaan | Isi |
|---|---|---|
| `apps/governance/tests/test_integration_pipeline.py` | Apakah rantainya utuh? | skenario 1–4, 7, jalur RSS |
| `apps/analytics/tests/test_endpoint_isolation.py` | Siapa yang boleh melihat dan menulis? | skenario 5, 6, 9 |
| `apps/analytics/tests/test_provenance_migration_rehearsal.py` | Apakah migrasi bisa dibalik? | skenario 8 |

Alasan berkas ketiga terpisah: ia memakai `TransactionTestCase` dan
`MigrationExecutor`, yang memindahkan skema untuk **seluruh database uji**, bukan
untuk satu test. Menaruhnya di tengah berkas lain berarti setiap kegagalan di sana
akan muncul sebagai kegagalan acak di test yang tidak berhubungan. Berkasnya
memulihkan skema di blok `finally`, dan itu didokumentasikan di docstring-nya.

Pemisahan dua berkas pertama juga disengaja: yang pertama menyentuh jaringan di
satu titik dan menguji rantai; yang kedua tidak menyentuh jaringan sama sekali dan
menguji batas wewenang. Menggabungkannya akan membuat satu berkas yang gagal
karena dua kelas sebab yang berbeda.

```python
"""Rantai ingestion sampai panel bukti, diuji sebagai satu alur.

Test per-app membuktikan tiap bagian benar. Berkas ini membuktikan sambungannya
benar — kelas bug yang paling mahal, karena A dan B masing-masing lulus test
tetapi rantainya rusak.
"""
```

---

## Jebakan

**`CollectionRun` kosong di database.** Di data asli ada 0 baris. Test integrasi harus
membuat `CollectionRun` sendiri, bukan mengandalkan data yang ada.

**`_external_id` dari MD5 48 bit.** `apify_crawler.py:244-247`. Kalau test integrasi
memakai dua item dengan isi yang sangat mirip, hash 48 bit bisa bertabrakan. Pakai isi
yang benar-benar berbeda antar item dalam satu test.

**Fragment `#pantau-comment-`.** `comment_crawler.py:167-173` menambahkan fragmen ke
`source_url`. Test dedup untuk komentar harus memakai URL dengan fragmen itu, kalau
tidak ia akan menguji jalur yang salah.

**Tanggal di panel dirender dalam zona Jakarta, bukan UTC.** `LANGUAGE_CODE="id"`
dan `TIME_ZONE="Asia/Jakarta"`, jadi `collected_at` pukul 01:15 UTC tampil sebagai
"22 Okt 2026 08:15 WIB". Test yang membandingkan `collected_at.strftime(...)` akan
gagal meskipun templatnya benar. Pakai `timezone.localtime(...)`, seperti yang
dilakukan `test_feed.py:343-356`.

**`assign_issue` menulis `IssueLabel`, bukan `Mention.issue`.** Label membawa
`source` dan `decided_by`; FK-nya tidak. Test yang meng-assert `mention.issue`
gagal pada kode yang benar. Ditemukan saat menulis test arah-izin di skenario 6.

---

## Hasil — 22 Oktober 2026

**Status: selesai.** Tiga berkas baru, **28 test**, suite penuh **853 test, 0 gagal**
(sebelumnya 825). Nol perubahan skema, nol assert lama dihapus.

| Berkas | Test | Cakupan |
|---|---|---|
| `test_integration_pipeline.py` | 13 | skenario 1–4, 7, jalur RSS |
| `test_endpoint_isolation.py` | 14 | skenario 5, 6, 9 |
| `test_provenance_migration_rehearsal.py` | 1 | skenario 8 |

Skenario 8 diotomatiskan, bukan dijalankan manual sekali. Rehearsal manual pada
salinan `db.sqlite3` sudah ada di rencana G2; yang ini berjalan di setiap suite dan
memakai data yang dibangunnya sendiri (2 tenant, 3 proyek, 6 baris).

### Mutation check: 7 mutasi, 7 tertangkap

Skrip: `scripts/check_mutations_g6.py`. Setiap mutasi merusak satu jaminan,
menjalankan test yang seharusnya menangkapnya, lalu memulihkan berkasnya.

| Mutasi | Test yang menangkap |
|---|---|
| `scope_to_tenant` dihapus dari `correct_sentiment` | `CrossTenantEndpointTest` |
| `require_writer_role` dihapus dari `correct_sentiment` | `RoleMatrixTest` (viewer) |
| `ingest_items` tidak menulis `collected_at` | `HappyPathTest` |
| `project=project` dihapus dari `scraping.run_scan` | `NewsCollectionPathTest` |
| payload berisi record hasil normalisasi, bukan item provider | `HappyPathTest` |
| backfill memakai `time.time()` sehingga tidak deterministik | `test_provenance_migration_rehearsal` |
| panel memakai `posted_at` sebagai waktu koleksi | `LegacyRowTest` |

### Satu celah yang ditemukan mutation check, bukan review

Mutasi keempat — menghapus `project=project` dari `get_or_create` di
`scraping.run_scan` — **lolos** pada percobaan pertama. Penyebabnya: seluruh test
dedup lintas proyek yang sudah ada memakai jalur Apify (`ingest_items`), sedangkan
`scraping.run_scan` adalah jalur kedua dengan `get_or_create` sendiri.

Ini persis kelas bug yang membuat gelombang ini ada. Dua jalur ingestion, satu
jaminan, dan jaminan itu hanya diuji pada satu jalur. Test
`test_the_news_path_is_scoped_to_the_project_too` ditambahkan setelahnya, dan mutasi
yang sama sekarang tertangkap.

Tanpa mutation check, 27 test akan hijau dan celahnya tetap terbuka.

### Dua koreksi terhadap rencana

**1. Satu berkas terpusat menjadi tiga berkas.** Alasan pemisahannya di §"Berkas
test": pertanyaan yang berbeda, dan satu di antaranya memindahkan skema seluruh
database uji sehingga tidak boleh bercampur.

**2. Lease tidak diuji, dan itu dinyatakan.** Skenario 4 menyebut "kegagalan
worker" dan rencana menyarankan melewati test lease bila G5 dilewati. Yang dipakai
bukan melewati, melainkan **menguji keadaan yang ada**: sebuah run yang mati di
tengah meninggalkan `CollectionRun` berstatus `running`, dan itu di-assert apa
adanya. Setelah baris itu dibersihkan seperti yang akan dilakukan operator, rerun
tidak menggandakan apa pun — jaminan yang datang dari dedup, bukan dari lease.
Menyembunyikan keadaan itu akan membuat test hijau untuk alasan yang salah.

### Yang tetap tidak bisa diuji otomatis

**Jalur Apify pada data sungguhan.** `APIFY_API_TOKEN` kosong, jadi seluruh
pengujian jalur Apify memakai `_run_and_fetch_items` yang di-stub. Yang terbukti
adalah kontrak di sekitar batas jaringan, bukan bahwa Apify mengembalikan bentuk
yang diasumsikan. Batas ini sudah dicatat di rencana G3 dan tetap berlaku.

---

## Kriteria selesai

| # | Kriteria | Status |
|---|---|---|
| 1 | Kesembilan skenario di atas punya test | **ya** — skenario 1–9 |
| 2 | Kedelapan kriteria §4.3 punya test; tabel pemetaan tanpa sel "belum" | **ya** |
| 3 | Setiap test dijalankan pada data dua tenant dengan beberapa proyek | **ya** — 2 tenant, 3 proyek, termasuk 2 proyek dalam satu tenant |
| 4 | Setiap test dibuktikan bisa gagal | **ya** — 7 mutasi, 7 tertangkap |
| 5 | Matriks peran menguji izin **dan** penolakan | **ya** — `RoleMatrixTest` |
| 6 | Checksum diuji dua arah | **ya** — `ChecksumIntegrityTest` |
| 7 | Migrasi diuji maju, mundur, lalu maju lagi | **ya** — `test_provenance_migration_rehearsal` |
| 8 | Tidak ada test yang memakai jaringan sungguhan | **ya** — `_run_and_fetch_items` dan `_http_get` di-stub |
| 9 | Suite penuh tidak ada kegagalan baru | **ya** — 853 test, `OK` |
| 10 | Angka test sebelum dan sesudah dicatat | **ya** — 825 → 853 |

## Perkiraan

Satu minggu. Kalau Gelombang 2–4 sudah mendarat dengan test yang baik, gelombang ini
lebih banyak menyambung daripada menemukan. Gelombang 5 tidak menjadi prasyarat: kalau
dilewati, cukup lewati juga test lease di skenario 4.

**Realisasi: satu sesi.** Gelombang 2–4 mendarat dengan test yang baik, jadi tebakan
"lebih banyak menyambung daripada menemukan" terbukti benar — dengan satu pengecualian
yang justru paling berharga: celah jalur RSS yang hanya terlihat lewat mutation check,
bukan lewat membaca kode.
