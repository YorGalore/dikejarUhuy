# Rencana Kerja PANTAU

Rencana eksekusi untuk isi `Proposal Capstone.pdf`, dari fitur sampai pengujian
penerimaan. Delapan gelombang, berurutan, masing-masing dengan kriteria lulus yang
bisa diperiksa. Deployment berada di luar cakupan dan tidak dijadwalkan.

## Kondisi sekarang

| Hal | Nilai |
|---|---|
| Branch | `staging` (pekerjaan provenance sudah merge dari `feat/provenance-identity`) |
| Test suite | `Ran 886 tests`, 0 gagal |
| `apps.analytics` | `Ran 492 tests`, `OK` |
| Migrasi analytics | kode `0028`, database sinkron |
| Migrasi core | kode `0009`, database sinkron |
| Migrasi governance | kode `0014`, database sinkron |
| Perubahan skema tertunda | tidak ada |
| Berkas test | 85 (`test_*.py`) |
| Fungsi test | 811 |
| Template | 31 |
| App Django | 4 (`analytics`, `core`, `governance`, `coordination`) |
| `check --deploy` | 0 isu dengan `DJANGO_DEBUG=0 DJANGO_BEHIND_TLS=1` + `SECRET_KEY` acak |

Dua test yang tadinya gagal sengaja, di `apps/governance/tests/test_cross_project_dedup.py`,
sekarang **hijau** — Gelombang 2 sudah mendarat:

- `test_the_second_project_still_gets_a_mention`
- `test_the_second_project_is_not_treated_as_a_duplicate`

## Data yang ada

| Hal | Jumlah |
|---|---|
| Sebutan | 5.785 |
| Punya `external_id` | 122 — **semuanya berawalan `demo-`** |
| Punya `source_url` | 5 (hasil koleksi berita sungguhan) |
| Punya `collected_at` | 5 |
| Punya muatan mentah + checksum | 4 |
| Tanpa keduanya | 5.658 (97,7%) |
| `is_scraped = TRUE` | **5** (sebelumnya 0) |
| Baris `CollectionRun` | **105** (15 sumber × 7 siklus pemindaian) |
| Sebutan hasil koleksi sungguhan | **5** (sebelumnya 0) |
| `collected_at` terisi | **5** |
| `collector` terisi | **5** |
| Duplikat `(project, source_identity)` | **0** |

Lima baris sebutan berubah pada 21 Oktober 2026, setelah Gelombang 2 mendarat dan
jalur berita dijalankan sungguhan tanpa Apify:

```
news:www.prolimannews.id           items=4  completed
news:kominfo.kulonprogokab.go.id   items=1  completed
```

### Koreksi 22 Oktober 2026 — satu duplikat nyata, dan ia memang harus hilang

Verifikasi ulang terhadap backup `db.sqlite3.bak-20261022-001654` menemukan bahwa
database **sekarang berisi 5.785 sebutan, sedangkan backup berisi 5.786**. Satu baris
hilang, dan itu perlu dijelaskan, bukan diabaikan:

```
#5781  posted_at 16:25:45  identity hash:04dcdc85…  <- masih ada
#5786  posted_at 16:57:26  identity hash:ed0c60b3…  <- hilang
```

Keduanya artikel kominfo Kulon Progo yang **sama**: URL identik, potongan konten
identik. Yang berbeda hanya `posted_at` — selisih 32 menit, yaitu selisih waktu dua
pemindaian, bukan selisih waktu terbit.

Penyebabnya persis bug yang diperbaiki Gelombang 2: artikel itu tidak mencantumkan
tanggal terbit, `portal_crawler._parse_date` mengisinya dengan `timezone.now()`, dan
karena `source_identity` menghitung `posted_at`, setiap pemindaian menghasilkan
identitas baru untuk artikel yang sama. Dedup bekerja sempurna pada nilai yang berubah
sendiri.

Jadi baris yang hilang itu **duplikat, dan kepergiannya adalah bukti perbaikannya
bekerja**. Angka `CollectionRun` juga berubah dari 15 menjadi 105 karena sebab yang
sama: 15 sumber × 7 siklus pemindaian, bukan 15 baris sekali jalan. Tidak ada duplikat
`(project, source_identity)` yang tersisa di database sekarang.

Empat angka ini menentukan bentuk seluruh rencana:

1. `source_url` hanya terisi di 5 baris → panel bukti masih kosong di hampir semua
   baris. Itu jujur, dan justru argumen terkuat untuk Gelombang 2 dan 3.
2. 5.658 baris tanpa identitas apa pun → backfill memberi mereka identitas turunan
   (`hash:`), yang sah untuk dedup tapi bukan identitas dari platform.
3. `is_scraped` baru `TRUE` di 5 baris → sebelum Gelombang 2, setiap laporan yang
   memakainya sebagai penanda "terkumpul" melaporkan angka yang tidak berarti.
4. `CollectionRun` berisi 105 baris dari 7 siklus pemindaian pada 21 Oktober 2026 →
   tidak ada riwayat koleksi lama yang perlu dimigrasikan, dan tidak ada run yang
   berakhir `running`.

### Koreksi 21 Oktober 2026 — korpus lama seluruhnya data demo

Verifikasi ulang sebelum Gelombang 2 dimulai menemukan satu hal yang mengubah cara
membaca seluruh rencana:

```
sentiment_model:  (kosong) 5400  <- seed_analytics(), tidak pernah diisi
                  demo-social-v1 220 | demo-narrative-v1 96
                  demo-incident-v1 38 | demo-curated-v1 26
external_id:      122, semuanya berawalan "demo-"
CollectionRun:    0
```

**5.780 baris itu seluruhnya berasal dari `seed_demo_data`**, yaitu
`seed_analytics()` (5.400) + `seed_kulon_progo_demo()` (380). Tidak ada satu pun
sebutan hasil koleksi sungguhan. Angka ini berlaku untuk korpus **sebelum**
21 Oktober 2026; setelah itu ada 5 baris tambahan yang benar-benar dikoleksi.

Yang berubah karenanya:

| Sebelumnya diasumsikan | Kenyataannya |
|---|---|
| "5.780 baris data lama" | 5.780 baris data **demo** |
| "97,9% baris tidak bisa di-backfill" | 97,9% baris adalah demo yang identitasnya bisa dihitung, tetapi **bukan** data historis |
| "5780 sebutan fixture/demo" salah | kalimat itu **benar** |
| UAT diuji pada data lama | UAT butuh minimal satu koleksi sungguhan lebih dulu |

Ini tidak membatalkan satu pun gelombang, tetapi mengubah dua hal: `collected_count`
yang bernilai 0 bukan bug melainkan fakta, dan UAT tidak bisa dijalankan pada database
sekarang tanpa koleksi sungguhan lebih dulu.

**Status per 21 Oktober 2026 malam:** syarat "minimal satu koleksi sungguhan" sudah
terpenuhi — 5 sebutan berita nyata masuk lewat jalur RSS tanpa Apify, dengan
`collected_at`, `collector`, dan `source_url` terisi. UAT tidak lagi diblokir oleh ini.

## Delapan gelombang yang dikerjakan

| # | Gelombang | Fitur | Skema | Status |
|---|---|---|---|---|
| 0 | [Fondasi](plans/0-fondasi.md) | — | tidak | **Selesai** |
| 1 | [Panel bukti](plans/1-panel-bukti.md) | F-04 | tidak | **Selesai** |
| 2 | [Skema dan dedup](plans/2-skema-dan-dedup.md) | F-01, F-03, F-05 | `0025` | **Selesai** |
| 3 | [Muatan mentah](plans/3-muatan-mentah.md) | F-02 | `0026` | **Selesai** |
| 4 | [Kejujuran data](plans/4-kejujuran-data.md) | — | tidak | **Selesai** |
| 5 | [Fitur Could](plans/5-fitur-could.md) | F-06, F-07 | `0014` (governance), `0027`–`0028` (analytics), `0009` (core) | **Selesai** |
| 6 | [Pengujian integrasi](plans/6-pengujian-integrasi.md) | — | tidak | **Selesai** |
| 7 | [UAT](plans/7-uat.md) | — | tidak | **Siap dikerjakan** |

**"Direvisi"** berarti rencananya sudah diperiksa ulang terhadap kode dan database
pada 21 Oktober 2026, dan bagian yang salah sudah dikoreksi dengan bukti tertulis di
dalam masing-masing berkas. Lihat §"Koreksi 21 Oktober 2026" di tiap plan.

## Di luar cakupan: deployment

Deployment **tidak** termasuk lingkup capstone. Produk diserahkan sebagai sistem yang
berjalan di lingkungan pengembangan; menegakkan reverse proxy TLS di infrastruktur
produksi adalah langkah operasional pihak yang menjalankannya, bukan hasil kerja yang
dinilai. Karena itu permintaan deployment dicabut dari proposal dan issue #11–#14
ditutup sebagai `not planned`.

Sebagai gantinya, lingkup bukti diperluas ke permukaan yang **sudah ada** di produk:

| Pengganti deployment | Fitur | Permukaan yang sudah ada |
|---|---|---|
| Ekspor membawa provenance | F-08 | `apps/analytics/exports.py` |
| Laporan cetak membawa provenance | F-08 | halaman laporan |
| Rantai bukti insiden | F-09 | `Incident`, `IncidentEvent` |

[8-deployment.md](plans/8-deployment.md) tetap disimpan, tetapi statusnya berubah jadi
**rujukan operator, bukan deliverable** — berisi urutan rehearsal migrasi dan jebakan
yang tetap benar bila kelak sistem ini benar-benar dipasang. Tidak ada yang dijadwalkan
dari berkas itu.

## Mengapa urutannya begini

**Gelombang 0 sebelum apa pun.** Database tertinggal 13 migrasi dari kode. Menulis
fitur di atas skema yang tidak sinkron berarti setiap hasil test lokal tidak bisa
dipercaya, dan setiap bug yang ditemukan ambigu: bug kode atau bug skema.

**Gelombang 1 lebih dulu, padahal F-04 bukan fitur pertama.** Ia satu-satunya
pekerjaan Must yang nol perubahan skema. Jadi bisa mendarat tanpa menunggu keputusan
desain apa pun, dan langsung menghasilkan sesuatu yang bisa ditunjukkan. Ia juga
membuktikan bahwa panel bukti bisa dibangun dengan data yang ada — dan bahwa
kekosongannya terlihat.

**Gelombang 2 harus satu commit.** Migrasi `0025` + `ingestion.py` + `scraping.py`
bersamaan. Kalau dipecah, ada jeda waktu di mana dua jalur ingestion memakai aturan
dedup berbeda. Pada jeda itu data bisa terduplikasi atau hilang, dan tidak ada test
yang menangkapnya karena tiap jalur diuji terpisah.

**Gelombang 3 setelah 2.** Muatan mentah perlu kunci identitas yang stabil. Kunci itu
baru ada setelah Gelombang 2.

> **Catatan 22 Oktober 2026.** G3 sudah mendarat. Dua hal yang ditemukan saat
> implementasi mengubah gambaran di atas:
>
> 1. **Deduplikasi G2 ternyata belum benar-benar bekerja.** Ditemukan dua baris untuk
>    satu artikel kominfo, karena `_parse_date` mengarang `timezone.now()` saat sumber
>    tidak menyebut tanggal, sehingga identitas berubah tiap pemindaian. Diperbaiki di
>    G3 (tiga parser), dan duplikatnya dibersihkan. Angka "irisan 5" di catatan atas
>    benar, tetapi tidak membuktikan dedup bekerja — yang membuktikannya adalah
>    pemindaian berulang, dan itu baru diuji sekarang.
> 2. **Payload hanya bisa diisi untuk baris lama selama sumbernya masih menyajikan byte
>    yang sama.** Empat dari lima sebutan berhasil diisi lewat rescan; yang kelima
>    (kominfo) tidak, karena situsnya menolak permintaan berulang. Baris itu tetap
>    "Tidak tersimpan", dan itu jawaban yang benar.

**Gelombang 4 setelah 3.** `is_scraped` tidak bisa dibuang sebelum ada penggantinya.
Penggantinya `collected_at` (G2) dan bukti payload (G3). Membuangnya lebih dulu
menghapus satu-satunya penanda yang ada, meskipun penanda itu salah.

> **Catatan 21 Oktober 2026.** Urutan ini sempat terbalik dalam praktik: koleksi
> berita sungguhan dijalankan **setelah** `0025` tapi **sebelum** G3 dan G4. Itu aman
> dan justru yang diinginkan — `collected_at` dan `collector` langsung terisi di lima
> baris, dan `is_scraped` (yang masih ditulis) kini sepakat dengan `collected_at`
> (`is_scraped=True` 5 baris, `collected_at` terisi 5 baris, irisan 5). Yang **tidak**
> boleh adalah menjalankan koleksi sebelum `0025`: baris itu akan ikut ter-backfill
> sebagai data lama dan kehilangan fakta bahwa ia benar-benar dikoleksi.

**Gelombang 5 selesai keduanya.** F-06 ternyata bukan fitur opsional yang
manis-dipunyai — Gelombang 6 membuktikan `CollectionRun` yang tertinggal `running`
mematikan sebuah sumber **secara permanen**, tanpa error dan tanpa gejala selain data
yang berhenti datang. Itu cacat, bukan tambahan.

F-07 juga berubah bentuk saat dikerjakan. Rencananya hanya menambah kolom keyakinan;
pengukuran menunjukkan **tidak ada satu pun jalur koleksi yang pernah menulis
`province`/`regency`** — hanya seeder demo. Kolom keyakinan tanpa penulis adalah
dekorasi, jadi F-07 menjadi kolom + penurun lokasi + panel. Lalu dua baris nyata
menunjukkan aturan "nama terpanjang menang" salah pada teks berita: artikel berjudul
*Bupati Kulon Progo* yang menyebut Kulon Progo 9 kali terarsip di bawah *Kota
Yogyakarta* karena string-nya lebih panjang. Matcher sekarang menghitung sebutan, bukan
panjang. Kedua koreksi itu terdokumentasi di
[`plans/5-fitur-could.md`](plans/5-fitur-could.md).

**Gelombang 6 sebelum UAT.** UAT tidak boleh dipakai untuk menemukan bug integrasi
yang seharusnya sudah ditangkap test. Kalau UAT menemukan bug dasar, waktu analis
terbuang dan kesan pertama hilang.

**Gelombang 7 terakhir yang dikerjakan.** UAT adalah gerbang penerimaan. Setelahnya
tidak ada gelombang lain: deployment berada di luar cakupan, jadi tidak ada tahap
infrastruktur yang menunggu di belakangnya.

## Yang sudah ada, jangan dibangun ulang

Sebagian isi proposal sudah terpenuhi sebelum proyek ini dimulai. Ini penting
diketahui supaya waktu tidak terbuang:

| Sudah ada | Letak | Untuk proposal |
|---|---|---|
| `/healthz/` yang jujur | `pantau/health.py` | §4.4, §6 kriteria operasional |
| Docker Compose 3 layanan | `docker-compose.yml` | §4.4 |
| Gunicorn + WhiteNoise | `Dockerfile`, `gunicorn.conf.py` | §4.4 |
| Konfigurasi lewat env, gagal saat boot | `pantau/env.py` | §4.4 |
| Scheduler proses terpisah | `run_scheduler`, 9 job type | §3.7 |
| Klaim job dengan `select_for_update(skip_locked=True)` | `scheduling.py:400-440` | F-06 |
| Lease job yang bertahan melewati kematian proses | `ScheduledJob.leased_until`, migrasi `0014` | F-06 |
| Pemulihan `CollectionRun` yang ditinggalkan | `orchestrator._reclaim_abandoned_runs` | F-06 |
| Retensi data | `purge_retention`, `retention.py` | REQ-LC-01/02 |
| Kontrak evidence | `apps/analytics/metrics.py` (`EvidenceRef`, `resolve_evidence`) | §3.1, §3.6 |
| Test konformansi evidence | `test_evidence_conformance.py` (11 KB) | §6 kriteria keterlacakan |
| Isolasi tenant | `scope_to_tenant` + test di tiap app | §4.3 |
| `source_identity`, `collected_at`, `collector` | `apps/analytics/models.py`, migrasi `0025` | F-01 |
| Dedup per proyek | `ingestion.py`, `scraping.py` | F-03 |
| Backfill identitas 5.780 baris | `0025` (RunPython) | F-05 |
| Penyimpanan muatan mentah | `MentionRawPayload`, migrasi `0026` | F-02 |
| Checksum SHA-256 yang bisa dihitung ulang | `apps/analytics/payloads.py` | F-02 |
| Penurun lokasi + keyakinan | `apps/analytics/location.py`, migrasi `0027`–`0028` | F-07 |
| Alias wilayah yang bisa diedit tenant | `Province.aliases` / `Regency.aliases`, migrasi `0009` | F-07 |
| Baris lokasi kondisional di panel bukti | `_mention_provenance.html` | F-07 |

## Yang benar-benar belum ada

| Belum ada | Untuk proposal | Gelombang |
|---|---|---|
| Logbook mingguan terisi | §5.3 | sepanjang jalan |
| Materi UAT | §4.3 | 7 |

Beberapa baris yang sebelumnya ada di tabel ini sudah dicabut: *test isolasi tenant per
endpoint* ditutup Gelombang 6 (`test_endpoint_isolation.py`, 14 test); *checksum dihitung
ulang* ditutup Gelombang 3 lalu diperkuat Gelombang 6; *lease yang bertahan melewati
kematian proses* dicabut Gelombang 5 (F-06); *reverse proxy TLS* dicabut karena deployment
berada di luar cakupan, bukan karena sudah dikerjakan.

**Jalur Apify bukan celah F-02.** Kriteria F-02 adalah checksum bisa dihitung ulang dari
muatan mentah yang tersimpan, dan itu sudah terpenuhi lewat jalur berita: ada 4 baris
`MentionRawPayload` dengan `collector='internal'` dan checksum yang sah. Jalur Apify
sendiri teruji di tingkat unit dan integrasi, tetapi belum menghasilkan baris nyata karena
token penyedia tidak tersedia. Yang belum ada hanyalah baris dari penyedia Apify — bukan
kemampuan menyimpan dan membuktikan muatan mentah.

## Kriteria lulus yang berlaku di semua gelombang

Sebuah gelombang belum selesai sebelum keenamnya benar:

1. Test baru **gagal sebelum** implementasi (dibuktikan, bukan diasumsikan)
2. Test baru **lulus setelah** implementasi
3. Suite penuh tidak menambah kegagalan di luar yang sudah ada
4. `makemigrations --check --dry-run` sesuai harapan gelombang itu
5. Tidak ada baris `assert` lama yang terhapus
6. Angka test sebelum dan sesudah tercatat

Butir 1 yang paling sering dilewati. Test yang ditulis **setelah** implementasi tidak
membuktikan apa pun tentang apakah ia bisa gagal — dan test yang tidak bisa gagal
tidak menjaga apa pun.

Cara membuktikannya disebut **mutation check**: rusak kode dengan sengaja, pastikan
test gagal, pulihkan. Contoh nyata dari Gelombang 1 ada di
[plans/1-panel-bukti.md](plans/1-panel-bukti.md#mutation-check-yang-dijalankan), dan
versi yang bisa dijalankan ulang untuk Gelombang 6 ada di
`scripts/check_mutations_g6.py` (7 mutasi, 7 tertangkap).

## Perintah yang dipakai berulang

```powershell
cd G:\Project\Kuliah\Capstone\pantau
$env:PYTHONIOENCODING="utf-8"; $env:DJANGO_DEBUG="1"

# satu kelas test (cepat, detik)
.\.venv\Scripts\python.exe manage.py test apps.analytics.tests.test_feed.MentionEvidencePanelTest

# satu app (sedang, ~90 detik)
.\.venv\Scripts\python.exe manage.py test apps.analytics

# suite penuh (lambat, ~225 detik)
.\.venv\Scripts\python.exe manage.py test

# tidak ada perubahan skema
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# tidak ada test lama yang dilemahkan
git diff -U0 apps/analytics/tests/ | Select-String -Pattern "^-"

# tidak ada akses m.project di template
Get-ChildItem -Recurse -Filter "*.html" -Path templates/analytics | Select-String -Pattern "m\.project"
```

## Perkiraan waktu

Proposal §5.2 menempatkan pengerjaan di minggu 3–10 (8 minggu).

| Gelombang | Perkiraan |
|---|---|
| 0–1 | selesai |
| 2 | 2 minggu |
| 3 | 2 minggu |
| 4 | 1 minggu |
| 5 | 1 minggu |
| 6 | 1 minggu |
| 7 (UAT) | 2 minggu |

Total **9 minggu** untuk sisa pekerjaan, di luar minggu 1–2 perencanaan.

Dibandingkan jadwal proposal §5.2:

| Periode proposal | Minggu | Isi | Perkiraan di sini |
|---|---|---|---|
| Pengerjaan | 3–10 (8 minggu) | G2–G5 | 7 minggu |
| Pengujian | 11–12 (2 minggu) | G7 (UAT) | 2 minggu |

Minggu 13 pada jadwal proposal dialokasikan untuk deployment, yang kini di luar
cakupan — jadi tidak dihitung. Sembilan minggu muat dalam sepuluh minggu yang
tersedia (minggu 3–12), dengan **sisa satu minggu**. Itu tipis, bukan lapang. Yang
paling mungkin menggeser jadwal bukan fitur, melainkan Gelombang 6 (pengujian
integrasi): ia bergantung pada semua gelombang sebelumnya dan sering menemukan hal
yang belum terpikirkan.

**Realisasi:** Gelombang 2–4 dan 6 selesai jauh di bawah perkiraan (masing-masing
satu sesi), karena tiap gelombang mendarat dengan test yang baik sehingga gelombang
berikutnya lebih banyak menyambung daripada menemukan. Yang benar-benar menggeser
adalah hal lain: Gelombang 6 menemukan satu celah nyata (jalur RSS tidak diuji untuk
isolasi proyek) yang tidak terlihat dari membaca kode. Sisa anggaran 1 minggu itu sudah
dipakai untuk Gelombang 5 lengkap — F-06 dan F-07 keduanya selesai.

**Rekomendasi jujur:** jalur kritis adalah UAT (G7). Deployment tidak lagi bagian dari
jalur kritis karena di luar cakupan. F-06 sudah
selesai dan ternyata bukan fitur opsional — ia menutup cacat yang mematikan sumber
secara permanen. F-07 selesai dan ternyata juga bukan sekadar menambah kolom: ia
membuka fakta bahwa lokasi tidak pernah diisi oleh jalur koleksi sama sekali. Tapi
keduanya tetap Could: melewatkannya tidak menggagalkan kriteria §6, sedangkan melewatkan
UAT menggagalkannya.
