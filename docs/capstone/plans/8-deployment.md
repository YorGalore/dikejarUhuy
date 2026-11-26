# Gelombang 8 — Deployment (di luar cakupan)

**Status: Di luar cakupan · tidak dikerjakan pada fase pengembangan** · **Skema: tidak berubah**

> **Keputusan:** deployment **tidak** termasuk lingkup capstone ini. Produk diserahkan
> sebagai sistem yang berjalan di lingkungan pengembangan; menegakkan reverse proxy TLS di
> infrastruktur produksi adalah langkah operasional milik pihak yang menjalankannya,
> bukan bagian dari hasil kerja yang dinilai.

## Kenapa di luar cakupan

Fase ini berhenti di "sistem berjalan dan bisa dibuktikan", bukan "sistem terpasang di
server instansi". Yang dinilai adalah apakah setiap sebutan bisa ditelusuri asalnya dan
apakah panel bukti menampilkan fakta yang benar — keduanya bisa dibuktikan tanpa TLS,
tanpa domain, tanpa server.

Karena itu permintaan deployment dicabut dari proposal, dan issue-issue deployment
(#11–#14) ditutup sebagai `not planned`. Sebagai gantinya, lingkup bukti diperluas ke
permukaan yang **sudah ada** di produk, bukan ke infrastruktur baru:

| Pengganti deployment | Fitur | Permukaan yang sudah ada |
|---|---|---|
| Ekspor membawa provenance | F-08 | `apps/analytics/exports.py` |
| Laporan cetak membawa provenance | F-08 | halaman laporan |
| Rantai bukti insiden | F-09 | `Incident`, `IncidentEvent` |

Ketiganya memperluas jangkauan bukti ke tempat yang benar-benar dipakai analis, tanpa
menambah satu pun komponen infrastruktur yang harus dioperasikan.

---

## Rujukan untuk operator (bukan deliverable, tidak dijadwalkan)

Bagian di bawah ini **tidak** dikerjakan pada fase pengembangan dan **tidak** masuk
kriteria selesai. Ia disimpan karena isinya sudah diperiksa dan tetap benar bila suatu
saat sistem ini benar-benar dipasang. Anggap ini catatan serah-terima, bukan rencana.

### Apa yang sudah tersedia di repo

| Sudah ada | Letak | Catatan |
|---|---|---|
| Docker Compose 3 layanan | `docker-compose.yml` | `db`, `web`, `scheduler` |
| Gunicorn | `Dockerfile`, `gunicorn.conf.py` | worker dihitung dari CPU, maks 8 |
| WhiteNoise | `Dockerfile` | file statis tanpa nginx |
| `/healthz/` | `pantau/health.py` | cek koneksi DB, 503 kalau gagal |
| Konfigurasi env, gagal saat boot | `pantau/env.py` | menolak start tidak aman |
| PostgreSQL 17 | `docker-compose.yml` | healthcheck `pg_isready` |
| Migrasi dijalankan web, bukan scheduler | `RUN_MIGRATIONS` | scheduler menunggu skema |
| Retensi | `purge_retention` | job scheduler |
| Dokumentasi deployment | `docs/DEPLOYMENT.md` | 5,3 KB |

Yang belum ada dan akan dibutuhkan bila dipasang: **reverse proxy TLS**. Selama
pengembangan, aplikasi diakses langsung tanpa TLS dan flag keamanan disesuaikan lewat
variabel lingkungan.

### Rehearsal migrasi pada data sungguhan

Ini satu-satunya bagian yang paling berisiko bila dilewati, karena migrasi yang mengubah
`unique_together` bisa gagal di tengah kalau ada data yang melanggar constraint baru.
Pada data 5.780 baris, kegagalan di tengah berarti database setengah termigrasi — keadaan
terburuk, karena tidak bisa dilanjutkan dan tidak bisa dibalik dengan bersih.

```bash
# 1. backup
docker compose exec db pg_dump -U pantau pantau > backup-$(date +%F).sql

# 2. uji migrasi di salinan, bukan di produksi
createdb pantau_rehearsal
psql pantau_rehearsal < backup-2026-10-21.sql
DATABASE_URL=postgres://.../pantau_rehearsal python manage.py migrate

# 3. periksa hasilnya
DATABASE_URL=postgres://.../pantau_rehearsal python manage.py check --deploy
psql pantau_rehearsal -c "SELECT count(*) FROM analytics_mention;"
psql pantau_rehearsal -c "SELECT count(*) FROM analytics_mention WHERE source_identity = '';"

# 4. baru produksi
python manage.py migrate
```

Yang harus diperiksa setelah migrasi:

| Pemeriksaan | Harapan |
|---|---|
| Jumlah sebutan | tidak berubah dari sebelum migrasi |
| `source_identity` kosong | 0 baris (semua terisi, termasuk yang `hash:`) |
| `collected_at` terisi | hanya baris baru, bukan data lama |
| Duplikat `(project, source_identity)` | 0 |
| `/healthz/` | `{"status":"ok","database":"ok"}` |

Kalau ada satu saja yang tidak sesuai, **hentikan** dan pulihkan dari backup. Jangan
memperbaiki manual di database produksi.

### `check --deploy`

```bash
python manage.py check --deploy
```

Memeriksa hal yang tidak terlihat dari test: cookie `Secure`, HSTS, `DEBUG`,
`SECRET_KEY`, header keamanan. Pada lingkungan pengembangan, output awalnya berisi lima
peringatan (`security.W004`, `W008`, `W009`, `W012`, `W016`). Empat di antaranya hilang
sendiri setelah reverse proxy terpasang dan `DJANGO_BEHIND_TLS=1` diset, karena settings
sudah membacanya. **W009 berbeda dan tidak hilang sendiri:** `SECRET_KEY` pengembangan
berawalan `django-insecure-`, dan untuk produksi harus diganti nilai acak panjang.

### Jebakan

**`SEED_DEMO_DATA=1` di produksi.** Data demo tidak bisa dibedakan dari data nyata di
dashboard. Pastikan `0`.

**`DJANGO_ALLOWED_HOSTS=*`.** Ditolak oleh `pantau/env.py`, dan itu benar — wildcard
mematikan validasi Host header, celah poisoned password-reset link.

**Scheduler menjalankan migrasi.** `RUN_MIGRATIONS=0` di layanan scheduler. Kalau kedua
layanan menjalankan migrasi bersamaan, keduanya bisa bertabrakan.

**Healthcheck scheduler.** Sudah `disable: true` dengan alasan tertulis di
`docker-compose.yml`. Jangan diaktifkan — image healthcheck memeriksa port 8000, dan
scheduler tidak membuka port itu.

**Backup belum diuji pulih.** Backup yang tidak pernah dicoba dipulihkan bukan backup,
hanya file. Coba pulihkan ke database terpisah sekali sebelum hari-H.

---

## Status

Tidak ada kriteria selesai untuk gelombang ini karena tidak dikerjakan. Bila deployment
kelak masuk lingkup, bagian rujukan di atas sudah memuat urutan dan jebakannya.
