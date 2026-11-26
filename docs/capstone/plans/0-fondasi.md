# Gelombang 0 — Fondasi

**Status: Selesai (21 Oktober 2026)** · **Skema: tidak berubah** · **Pemilik: Kevin**

Sebelum satu baris fitur ditulis, tiga hal harus dipastikan: data lama tidak bisa
hilang, skema kode dan database sinkron, dan ada angka acuan untuk mengukur pekerjaan
berikutnya.

Gelombang ini tidak menghasilkan fitur. Ia menghasilkan **izin untuk bekerja**.

---

## Mengapa perlu

`db.sqlite3` tertinggal **13 migrasi** di belakang kode:

```
analytics.0011            <- database berhenti di sini
analytics.0012 s.d. 0024  <- kode sudah di sini
```

Database pengembangan menjalankan skema yang tidak sama dengan skema yang diuji test
suite. Dalam keadaan itu setiap hasil test lokal tidak bisa dipercaya, dan setiap bug
yang ditemukan ambigu: bug kode, atau bug skema tertinggal.

---

## Langkah 1 — Cadangkan database

```powershell
cd G:\Project\Kuliah\Capstone\pantau
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item "db.sqlite3" "db.sqlite3.bak-$ts"
Get-Item "db.sqlite3.bak-$ts" | Select-Object Name,Length,LastWriteTime
```

**Hasil:** `db.sqlite3.bak-20261021-221528`, 4.288.512 byte.

Migrasi yang mengubah `unique_together` tidak selalu bisa dibalik bersih. Backup
adalah satu-satunya jalan pulang.

Pola `db.sqlite3.bak-*` sudah ditambahkan ke `.gitignore` (L28) supaya backup tidak
ikut ter-commit — file itu berisi data sebutan sungguhan.

---

## Langkah 2 — Jalankan migrasi tertunda

```powershell
$env:PYTHONIOENCODING="utf-8"; $env:DJANGO_DEBUG="1"
.\.venv\Scripts\python.exe manage.py migrate
```

**Hasil: 13 migrasi, semua OK.**

```
analytics.0012_project_scoped_alerts                                    OK
analytics.0013_notificationdelivery                                     OK
analytics.0014_incident                                                 OK
analytics.0015_incident_severity_rank                                   OK
analytics.0016_alter_notificationdelivery_kind                          OK
analytics.0017_incident_evidence_image                                  OK
analytics.0018_incident_draft_response_and_more                         OK
analytics.0019_mention_comment_linkage                                  OK
analytics.0020_actor_sentiment_assessment                               OK
analytics.0021_browser_push_subscription                                OK
analytics.0022_mention_attributed_at_mention_attribution_model_and_more OK
analytics.0023_mention_comment_intel_model_mention_stance_and_more      OK
analytics.0024_escalationassessment                                     OK
```

---

## Langkah 3 — Verifikasi data utuh

Jangan percaya bahwa migrasi berhasil hanya karena tidak ada error. Hitung datanya.

```powershell
.\.venv\Scripts\python.exe -c @"
import django, os
os.environ.setdefault('DJANGO_SETTINGS_MODULE','pantau.settings')
django.setup()
from apps.analytics.models import Mention
from apps.governance.models import CollectionRun
from django.db.models import Q
print('total         =', Mention.objects.count())
print('ext non-empty =', Mention.objects.exclude(Q(external_id__isnull=True)|Q(external_id='')).count())
print('url non-empty =', Mention.objects.exclude(Q(source_url__isnull=True)|Q(source_url='')).count())
print('neither       =', Mention.objects.filter(Q(external_id__isnull=True)|Q(external_id='')).filter(Q(source_url__isnull=True)|Q(source_url='')).count())
print('is_scraped T  =', Mention.objects.filter(is_scraped=True).count())
print('collectionruns=', CollectionRun.objects.count())
"@
```

**Hasil:**

```
total         = 5780
ext non-empty = 122
url non-empty = 0
neither       = 5658
is_scraped T  = 0
collectionruns= 0
```

### Perangkap yang sempat kena

Percobaan pertama memakai `Mention.objects.exclude(external_id='')` dan hasilnya
**5780** — terlihat seperti semua baris punya `external_id`. Itu salah.

Di Django, `exclude(field='')` **tidak** mengecualikan `NULL`. `NULL` bukan string
kosong, jadi baris ber-`NULL` tetap ikut terhitung. Cara benar:

```python
.exclude(Q(external_id__isnull=True) | Q(external_id=''))
```

Ini bukan detail gaya. Angka 5780 versus 122 adalah perbedaan antara "kita punya data
lengkap" dan "kita punya data untuk 2,1% baris" — dan seluruh Gelombang 2 bergantung
pada yang kedua.

---

## Langkah 4 — Catat baseline test

```powershell
.\.venv\Scripts\python.exe manage.py test
```

**Hasil:**

```
Ran 744 tests in 259.565s
FAILED (failures=2)
```

```
FAIL: test_the_second_project_is_not_treated_as_a_duplicate
      (apps.governance.tests.test_cross_project_dedup.IngestionAcrossTwoProjectsTest)
FAIL: test_the_second_project_still_gets_a_mention
      (apps.governance.tests.test_cross_project_dedup.NewsScanAcrossTwoProjectsTest)
```

**Keduanya disengaja.** Test TDD yang ditulis lebih dulu untuk F-03. Kegagalannya
adalah spesifikasi bug, bukan regresi.

Angka ini jadi pembanding semua gelombang berikutnya:

```
Baseline: Ran 744 tests, FAILED (failures=2)
Aturan:   gelombang berikutnya tidak boleh menambah kegagalan di luar 2 ini
```

---

## Empat angka yang harus diingat

| Angka | Artinya |
|---|---|
| 0 dari 5.780 punya `source_url` | panel bukti akan kosong hampir di mana-mana — dan itu jujur |
| 5.658 tanpa `external_id` maupun `source_url` | backfill F-05 hanya menjangkau 122 baris |
| 0 baris `is_scraped = TRUE` | laporan berbasis `is_scraped` melaporkan angka tak bermakna (G4) |
| 0 baris `CollectionRun` | ledger kosong, jadi tidak ada riwayat koleksi yang perlu dimigrasikan |

Angka keempat kabar baik yang mudah terlewat: karena `CollectionRun` kosong, tidak ada
riwayat koleksi yang harus dimigrasikan. Ini mengurangi pekerjaan Gelombang 2 nyata.

---

## Kriteria lulus — terpenuhi

- [x] Backup ada dan ukurannya wajar (4,28 MB)
- [x] Semua migrasi tertunda diterapkan tanpa error
- [x] Jumlah sebutan tidak berubah setelah migrasi (5.780)
- [x] Baseline test tercatat sebagai angka
- [x] Dua kegagalan disengaja teridentifikasi dan dijelaskan

## Kalau perlu mengulang

1. **Selalu backup dulu.** Tidak ada pengecualian.
2. **Hitung data sebelum dan sesudah**, bukan hanya sesudah.
3. **Jangan pakai `exclude(field='')`** untuk mengukur kelengkapan.
4. **Catat angka test**, karena tanpa itu tidak ada cara membedakan regresi baru dari
   kegagalan yang sudah ada.
