# Gelombang 5 — Fitur Could (F-06, F-07)

**Status: F-06 dan F-07 selesai** · **Skema: ya (`0014` governance, `0027`–`0028` analytics, `0009` core)** · **Pemilik: Kevin**

Dua fitur prioritas **Could** dari proposal §3.2. Keduanya dikerjakan **hanya setelah
semua Must selesai** (Gelombang 2–4) dan hanya kalau ada sisa waktu sebelum UAT.

Melewatkan gelombang ini tidak menggagalkan kriteria keberhasilan §6. Melewatkan
Gelombang 7 (UAT) menggagalkannya.

---

## F-06 — Lease dan pemulihan job koleksi

**Janji proposal:** *Job gagal dapat diklaim ulang setelah masa sewa berakhir.*

**Status: selesai.** Migrasi `governance/0014_scheduledjob_lease`, 13 test di
`apps/governance/tests/test_lease_recovery.py`, dibuktikan lewat mutasi (dua mutasi,
7 test gagal) dan lewat probe pada database nyata.

### Koreksi terhadap rencana awal

Rencana ini semula menyebut **satu** masalah: lock transaksi ditahan selama job
berjalan. Saat dikerjakan, ada **dua** masalah, dan yang kedua lebih parah:

| | Masalah | Akibat | Ditangani oleh |
|---|---|---|---|
| 1 | Lock `select_for_update` ditahan selama job | Koneksi tertahan 4 menit, autovacuum melambat di Postgres | Klaim dipindah ke dalam transaksi, `run_job` dijalankan di luarnya |
| 2 | `CollectionRun` tertinggal `running` saat worker mati | **Sumber berhenti permanen** — `_is_overlapping` membaca status itu selamanya | `_reclaim_abandoned_runs` berbasis umur |

Masalah 2 tidak ada di rencana awal sama sekali. Ia ditemukan Gelombang 6, dan
`test_data_survives_a_worker_that_dies_mid_run` sudah mendokumentasikannya sebagai
lubang — bukan sebagai perilaku yang benar.

Bedanya penting: masalah 1 memperlambat, masalah 2 **mematikan**. Satu `kill -9`, satu
OOM kill, satu container eviction, dan sumber itu tidak pernah terkumpul lagi. Tidak ada
error yang muncul; siklus berikutnya menemukan baris basi, melewatinya, dan mencatat
`skipped` yang terlihat persis seperti backpressure biasa. Dasbor tetap menyala.

### Yang sudah ada dan tetap dipertahankan

`select_for_update(skip_locked=True)` sudah dipakai di `run_due` dan di
`run_pending_manual_collections`. **Tidak dihapus.** Sewa dan skip-locked menyelesaikan
masalah berbeda: skip-locked mencegah dua worker mengklaim baris yang sama **pada saat
yang sama**, sewa mencegah job dijalankan ulang **setelah worker mati**. Menghapus salah
satu membuka kembali bug yang ditutup yang lain.

### Yang dibangun

**Scheduler** (`scheduling.py`):

```python
leased_until = models.DateTimeField(null=True, blank=True, db_index=True)
leased_by    = models.CharField(max_length=100, blank=True)   # hostname:pid
```

Job bisa dijalankan bila `next_run_at <= sekarang` **dan**
(`leased_until IS NULL` **atau** `leased_until < sekarang`).

Klaim ditulis **di dalam** transaksi lock, pekerjaan dijalankan **di luar** transaksi.
Sewa dilepas di `finally`, karena ada tiga jalan keluar dari `run_job` — sukses,
exception handler, dan kill switch — dan sewa yang bocor di salah satunya menghentikan
job itu selamanya. `finally` adalah satu-satunya bentuk yang tidak bisa melewatkan jalur
yang ditambahkan nanti.

**Koleksi** (`orchestrator.py`):

```python
COLLECTION_LEASE_MINUTES = 30

def _reclaim_abandoned_runs(project, source, now=None):
    # running + started_at < now - 30 menit -> failed, dengan alasan tertulis
```

Dipanggil di **kedua** jalur koleksi — Apify dan berita — sebelum `_is_overlapping`.
Baris yang ditinggalkan ditandai `failed`, bukan dihapus: ledger adalah catatan tentang
apa yang terjadi, dan "seorang worker mati di sini" adalah sesuatu yang terjadi.

### Masa sewa, dan mengapa asimetris

Dua angka, dan perbedaannya disengaja:

| Konstanta | Nilai | Alasan |
|---|---|---|
| `JOB_LEASE_MINUTES` | 15 | Diambil **sebelum** handler jalan, jadi harus melewati durasi koleksi |
| `COLLECTION_LEASE_MINUTES` | 30 | ~7× anggaran 4 menit di `docker-compose.yml` |

**Jebakan:** sewa terlalu pendek → job yang masih berjalan diklaim worker lain, dan
Apify dibayar dua kali. Sewa terlalu panjang → job yang mati baru bisa dijalankan ulang
setelah sewa habis. Asimetri dipilih sadar: memulihkan terlambat berbiaya satu siklus
tertunda, memulihkan terlalu cepat berbiaya tagihan Apify ganda dan dua penulis pada
satu sumber.

### Bukti

| Test | Invarian |
|---|---|
| `test_a_due_job_without_a_lease_is_still_claimable` | perilaku dasar tetap jalan |
| `test_a_job_with_a_live_lease_is_not_due` | worker kedua tidak bisa klaim |
| `test_an_expired_lease_makes_the_job_due_again` | pemulihan setelah worker mati |
| `test_claiming_a_job_records_the_holder_and_the_expiry` | sewa terbaca **selama** job jalan |
| `test_finishing_a_job_releases_its_lease` | sewa dilepas saat selesai |
| `test_a_failing_job_releases_its_lease_too` | sewa dilepas saat gagal |
| `test_a_kill_switch_skip_releases_its_lease` | jalur keluar ketiga juga |
| `test_each_due_job_runs_once_per_pass` | skip-locked tidak rusak |
| `test_a_run_still_in_flight_still_blocks_a_second_collection` | penjaga masih menjaga |
| `test_a_run_abandoned_by_a_dead_worker_stops_blocking_the_source` | **bug utamanya** |
| `test_an_abandoned_run_is_closed_as_failed_rather_than_left_running` | pemulihan tercatat |
| `test_the_news_path_recovers_abandoned_runs_the_same_way` | kedua jalur, bukan satu |
| `test_a_reclaimed_run_is_not_rescanned_into_duplicates` | pemulihan ≠ duplikasi |

Dua mutasi membuktikan test bisa gagal:

1. Filter lease di `due_jobs` dihapus + panggilan reclaim dihapus → **4 test gagal**.
2. Pelepasan lease di `finally` diganti `pass` → **7 test gagal**.

Probe pada database nyata (5.785 sebutan, 105 run): menanam run hantu berumur 35 menit
membuat `_is_overlapping` mengembalikan **True** (sumber terkunci); setelah reclaim
mengembalikan **False**, baris menjadi `failed` dengan pesan
*"Ditinggalkan: worker berhenti sebelum mencatat status, dan masa sewa 30 menit sudah
lewat."* `run_scheduler --once` menjalankan 17 job nyata dan meninggalkan **nol** lease
terbuka.

---

## F-07 — Location enrichment + confidence

**Janji proposal:** *Lokasi yang dihasilkan menyertakan skor keyakinan.*

**Status: selesai.** Migrasi `analytics/0027` + `analytics/0028` + `core/0009`, 18 test
di `apps/analytics/tests/test_location_confidence.py`, 2 test seed di
`apps/core/tests/test_seed.py`. Dibuktikan lewat empat mutasi dan lewat pengukuran pada
seluruh korpus nyata.

### Masalahnya

`Mention` punya `province` dan `regency` (`models.py:119-124`) tetapi tanpa skor
keyakinan. Artinya lokasi yang ditebak dari teks tidak bisa dibedakan dari lokasi yang
dinyatakan eksplisit.

Untuk alat yang seluruh nilainya bertumpu pada ketertelusuran, ini masalah yang sama
bentuknya dengan `is_scraped`: nilai yang terlihat pasti tetapi asalnya tidak diketahui.

### Koreksi rencana: kolom saja tidak cukup

Rencana awal hanya menambah dua kolom. Itu salah, dan pengukuran yang menunjukkannya:
**tidak ada satu pun jalur koleksi yang pernah menulis `province` atau `regency`.**
Kedua kolom hanya diisi oleh seeder demo. Menambah kolom keyakinan tanpa ada yang
mengisinya berarti menambah dua kolom yang selamanya `NULL` — dekorasi, bukan fitur.

Jadi F-07 menjadi tiga bagian: kolom, **penurun lokasi yang benar-benar mengisi kolom
itu**, dan panel yang menampilkannya.

### Tiga kolom, bukan dua

```python
location_confidence = models.FloatField(null=True, blank=True)      # 0.0 - 1.0
location_source     = models.CharField(max_length=20, blank=True)   # explicit/inferred/manual
location_note       = models.CharField(max_length=255, blank=True)  # alasan, dalam kata
```

`location_note` tidak ada di rencana awal. Alasannya muncul saat pengukuran: angka
`0,8` tanpa penjelasan tidak bisa diperiksa siapa pun. Panel yang menjawab "0,8 itu
apa?" dengan kalimat yang bisa dicocokkan ke postingannya sendiri — *"Teks menyebut 5
kabupaten/kota; ini yang paling sering muncul (9 dari 11 sebutan, 82%)"* — jauh lebih
berguna daripada angka telanjang.

### `NULL`, bukan `0.0`

Ikuti pola yang sudah ada. `toxicity_score` (`models.py:165`) memakai `NULL` dengan
komentar eksplisit di `models.py:162-164`:

> *"Null rather than 0.0 by default: 'not analysed' and 'analysed and found clean' are
> different facts, and averaging the former as zero would understate toxicity across a
> partially-enriched corpus."*

Alasan yang sama berlaku. Lokasi yang belum dianalisis berbeda dari lokasi yang
dianalisis dengan keyakinan nol.

### Alias adalah data tenant, bukan konstanta kode

`Province` dan `Regency` mendapat kolom `aliases` (JSONField). "DIY" tidak bisa
diturunkan dari "DI Yogyakarta" oleh aturan mana pun yang layak ditulis; begitu juga
"Jogja", "Jateng", "Sulsel", dan "KP". Semuanya konvensi yang diketahui tenant dan tidak
diketahui kode — jadi tempatnya di baris database, bisa diedit tanpa deploy, dan terlihat
oleh siapa pun yang menanyakan kenapa sebuah postingan diletakkan di wilayah tertentu.

Seeder mengisi alias untuk 10 dari 13 provinsi dan 8 dari 14 kabupaten. Seeder **tidak
menimpa** alias yang sudah diedit admin — aturan yang sama dengan seluruh seed lainnya.

### Koreksi kedua: bukan yang terpanjang, tapi yang paling sering disebut

Versi pertama memilih nama yang **paling panjang** cocok. Itu salah pada teks berita
nyata, dan dua baris di korpus membuktikannya.

Baris 5782 berjudul *"Milad ke-29 IGABA, Bupati Kulon Progo"*, menyebut **Kulon Progo 9
kali**, dan menyebut "Kota Yogyakarta" **sekali** di akhir, dalam daftar lima
kabupaten/kota. Aturan longest-match mengarsipkan seluruh artikel di bawah **Kota
Yogyakarta** — karena string-nya lebih panjang. Panel bukti lalu akan menampilkan klaim
asal-usul yang bertentangan dengan postingannya sendiri.

**Daftar bukan subjek.** Matcher sekarang menghitung berapa kali tiap tempat disebut dan
mengambil yang paling sering; panjang hanya memutus seri. Rentang yang sudah cocok
dikonsumsi, sehingga `Kota Yogyakarta` tidak ikut terhitung sebagai `Yogyakarta`.

Dan karena teks yang menyebut lima kabupaten memang tidak punya satu lokasi, skornya
turun mengikuti panga pasar kemenangannya:

```
keyakinan = 0,6 + (1,0 − 0,6) × (sebutan pemenang / seluruh sebutan kabupaten)
```

Pemenang dengan 9 dari 11 sebutan → 0,93. Pemenang dengan 1 dari 5 → 0,68. Nama yang
cocok lewat alias dikali 0,9 lagi, karena "Jogja" lebih longgar daripada "DI Yogyakarta".

Hasil pada dua baris yang bermasalah: keduanya kini **Kulon Progo**, di 0,87 dan 0,80 —
bukan Kota Yogyakarta di 1,0.

### Yang sengaja tidak ada: tier fuzzy

Nama tempat Indonesia bertabrakan dengan kata dasar biasa (`Sleman`/`Slemanan`,
`Bantul`/`Bantulan`). Matcher fuzzy atas 5.785 postingan pendek akan menghasilkan omong
kosong yang percaya diri, dengan laju yang tidak bisa diaudit analis mana pun.

Lokasi yang terlewat adalah celah. Lokasi yang salah adalah **pernyataan palsu di panel
bukti**. Asimetri itu yang menentukan: cocokkan persis, atau diam.

### Menampilkan di panel bukti

Baris lokasi hanya muncul bila `location_confidence` tidak `NULL`. Menampilkan
"Keyakinan lokasi: belum dianalisis" untuk 5.785 baris lama akan memenuhi panel dengan
kebisingan.

Proposal §3.2 menyebut enam komponen, dan panel sudah menampilkan keenamnya plus satu
baris muatan mentah dari F-02. Baris kondisional lain tidak melanggar janji itu, karena
proposal tidak melarang informasi tambahan — dan baris yang tidak muncul untuk 5.785
baris lama tidak menambah kebisingan.

### Test

| Test | Invarian |
|---|---|
| `test_location_confidence_is_null_when_not_analysed` | bukan `0.0` |
| `test_location_source_records_how_the_location_was_derived` | `explicit`/`inferred`/`manual`, himpunan tertutup |
| `test_a_mention_states_its_own_location_at_full_confidence` | disebut teks → 1,0 |
| `test_a_named_regency_is_found` | pencocokan dasar |
| `test_a_regency_name_inside_a_longer_word_is_not_a_match` | `Slemanan` bukan `Sleman` |
| `test_a_province_without_a_regency_is_recorded_at_lower_confidence` | bukti lebih kasar → skor lebih rendah |
| `test_a_place_name_alias_is_matched_but_scores_below_the_real_name` | alias itu data, dan lebih lemah |
| `test_a_regency_alias_is_matched_to_its_regency` | `KP` → Kulon Progo |
| `test_a_regency_name_reused_across_provinces_does_not_raise` | `Jayapura` ada dua, tidak meledak |
| `test_a_place_named_once_in_a_list_does_not_beat_the_subject` | **cacat data nyata** |
| `test_naming_several_regencies_lowers_the_confidence` | ambigu → skor turun |
| `test_the_note_explains_why_in_words_a_reader_can_check` | angka butuh kalimat |
| `test_text_with_no_place_name_derives_nothing` | kasus terbanyak: tetap kosong |
| `test_an_existing_manual_decision_is_never_overwritten` | analis menang, permanen |
| `test_enrichment_failure_never_costs_the_mention` | gagal ≠ baris hilang |
| `test_panel_shows_location_confidence_when_present` | muncul kalau ada |
| `test_panel_omits_the_location_row_when_absent` | tidak muncul kalau `NULL` |
| `test_the_matcher_can_be_reused_across_a_batch` | satu muat nama per batch, hasil sama |

Dua test di `apps/core/tests/test_seed.py`:

| Test | Invarian |
|---|---|
| `test_seed_core_carries_the_aliases_people_actually_type` | `DIY`, `Jogja`, `KP` terisi |
| `test_seed_core_does_not_overwrite_aliases_an_admin_edited` | seed mengisi celah, bukan menimpa |

Tiga mutasi membuktikan test bisa gagal:

1. Penjaga `LOCATION_MANUAL` diganti `if False` → **1 test gagal**.
2. Batas kata dilepas (`re.escape(term)` saja) → **1 test gagal**.
3. Urutan peringkat dikembalikan ke longest-match → **1 test gagal**. Mutasi ini sempat
   **lolos** karena teks ujinya tidak menyebut `Kota Yogyakarta` sama sekali — tidak ada
   yang bisa menang. Test-nya diperbaiki lebih dulu, baru mutasinya tertangkap.
4. Skor dibuat rata (`base = 1.0`) → **1 test gagal**.

Probe pada database nyata: baris 5401 (`"PMI Kulon Progo Bersiap Gelar Muskab..."`)
di-enrich di dalam transaksi yang **di-rollback**, sehingga korpus tidak berubah. Panel
merender `<dt>Lokasi</dt>`, `Kulon Progo, DI Yogyakarta`, dan `Dinyatakan dalam teks ·
keyakinan 1,00`. Baris yang belum di-enrich tidak merender baris lokasi sama sekali.

### Pengukuran pada korpus nyata

`derive()` dijalankan atas seluruh 5.785 sebutan tanpa menulis apa pun:

| Hasil | Jumlah |
|---|---|
| tidak ada nama tempat | 5.679 |
| Kulon Progo, keyakinan 1,0 | 104 |
| Kulon Progo, keyakinan 0,87 | 1 |
| Kulon Progo, keyakinan 0,80 | 1 |

104 dari 5.785 (1,8%). Angka itu rendah dan **itu jawaban yang benar**: korpus demo
adalah teks sintetis yang tidak menyebut tempat. Yang 106 itu artikel nyata tentang
Kulon Progo. Backfill tidak dijalankan — pengukuran ini tidak menulis satu baris pun,
dan `location_confidence` tetap `NULL` untuk seluruh korpus sampai ada yang memutuskan
menjalankannya.

---

## Urutan pengerjaan

F-06 dikerjakan lebih dulu. Alasannya bukan prioritas, tetapi risiko: ia menyentuh
scheduler yang dipakai produksi, dan perubahan pada penjadwalan bisa menggagalkan
koleksi yang sedang berjalan.

F-07 semula diperkirakan "murni penambahan data, tanpa menyentuh jalur yang sudah
berjalan". Itu keliru — lihat koreksi di atas. Ia menambah satu tahap ke jalur ingestion
(`ingestion.py:161`), jadi ia menyentuh jalur yang sudah berjalan setelah semua.

Kalau waktu hanya cukup untuk satu: **kerjakan F-06**, karena job koleksi yang berjalan
ganda membuang biaya Apify nyata, sedangkan F-07 hanya menambah informasi.

---

## Kriteria selesai

1. `0027`/`0028` (analytics) dan `0009` (core) dibuat dan diterapkan; `makemigrations
   --check` bersih
2. Semua test baru hijau, masing-masing dibuktikan bisa gagal
3. Suite penuh tidak ada kegagalan baru
4. `select_for_update(skip_locked=True)` yang sudah ada **tidak dihapus**
5. Sewa dilepas baik saat job berhasil maupun gagal
6. Panel bukti menampilkan lokasi hanya bila ada
7. Angka test sebelum dan sesudah dicatat

Ketujuh kriteria terpenuhi. Angka test: **853 → 866** untuk F-06, lalu **866 → 886**
untuk F-07 (18 test lokasi + 2 test seed, sisanya dari gelombang lain di antaranya).
Suite penuh: `Ran 886 tests, OK`. `check --deploy` dengan `DJANGO_DEBUG=0
DJANGO_BEHIND_TLS=1` dan `SECRET_KEY` acak: 0 isu.

## Perkiraan

Satu minggu untuk keduanya, atau 3–4 hari untuk F-06 saja.

Kenyataannya: F-06 sekitar satu hari, F-07 sekitar satu hari. F-07 lebih cepat dari
perkiraan karena ternyata tidak butuh tier fuzzy — dan lebih lambat dari rencana karena
dua cacat baru (kolom tanpa penulis, longest-match salah pada teks berita) hanya
kelihatan setelah dijalankan atas data nyata, bukan atas data uji.
