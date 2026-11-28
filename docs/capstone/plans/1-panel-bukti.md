# Gelombang 1 — Panel Bukti (F-04)

**Status: Selesai (21 Oktober 2026)** · **Skema: tidak berubah** · **Pemilik: Hafidz**

Panel bukti di umpan sebutan. Enam komponen, tiga di antaranya dinyatakan belum
tersedia secara eksplisit alih-alih diisi nilai pengganti.

---

## Hasil

| Berkas | Perubahan |
|---|---|
| `templates/analytics/_mention_provenance.html` | **baru**, partial panel |
| `templates/analytics/feed.html` | include panel + blok `<script>` clipboard |
| `apps/analytics/models.py` | property `analysis_models` (L200+) |
| `static/core/css/base.css` | +192 baris, prefiks `.feed-provenance` |
| `apps/analytics/tests/test_models.py` | +5 test |
| `apps/analytics/tests/test_feed.py` | +8 test |

```
baseline : Ran 744 tests, FAILED (failures=2)
sesudah  : Ran 757 tests, FAILED (failures=2)   -> +13 test, 0 regresi
analytics: Ran 404 tests, OK
makemigrations --check: No changes detected      -> nol perubahan skema
```

## Enam komponen

| Komponen | Keadaan | Sumber |
|---|---|---|
| Sumber | **Tersedia** | `m.platform.display_name`, `channel_type`, `method` |
| Waktu koleksi | **Belum** — ditulis "Tidak tercatat" | field belum ada (G2) |
| URL asli | **Tersedia**, sebagai teks dan tautan | `m.source_url` |
| Ringkasan payload | **Tersedia**, berlabel jelas sebagai ringkasan | `m.content_snippet` |
| Checksum | **Belum** — ditulis "Belum dihitung" | field belum ada (G3) |
| Model analisis | **Tersedia** | property `Mention.analysis_models` |

Dua yang kosong itu akan terisi di Gelombang 2 dan 3. Panelnya tidak perlu dibongkar,
hanya diisi.

---

## Tiga keputusan desain dan alasannya

### 1. Panel di dalam `.feed-mention`, bukan anak keempat `article.feed-item`

Kartu adalah CSS grid 3 kolom (`base.css:1024-1035`):

```css
grid-template-columns: 70px minmax(0, 1fr) minmax(185px, 220px);
```

Anak keempat akan jatuh ke baris kedua kolom pertama dan terjepit selebar 70px.
Karena itu include dipasang **setelah** penutup `.feed-meta` dan **sebelum** penutup
`.feed-mention`, masih di dalam kolom kedua.

### 2. Panel tidak pernah menyentuh `m.project`

`project` tidak ada di `select_related` (`apps/analytics/views.py:152` — hanya
`platform`, `author`, `parent`). Satu referensi saja menambah satu query per baris:
25 query per halaman.

Dikunci oleh `test_panel_adds_no_queries_per_row`.

### 3. Clipboard punya fallback

`navigator.clipboard` hanya ada di secure context, sedangkan deployment bisa berjalan
di HTTP polos lewat `DJANGO_BEHIND_TLS` (`pantau/settings.py:176`). Tanpa fallback,
tombol salin diam-diam gagal di lingkungan yang justru paling mungkin dipakai instansi.

Fallback memakai `document.execCommand("copy")` lewat textarea tersembunyi.

---

## Mutation check yang dijalankan

Bukan sekadar "test lulus", tetapi "test bisa gagal". Ini yang membuktikannya.

### Jebakan `m.project`

Disuntikkan ke panel:

```django
{{ m.platform.display_name }} {{ m.project.name }}
```

Hasil:

```
FAIL: test_panel_adds_no_queries_per_row
AssertionError: 22 != 26
```

Persis 1 query per baris (1 baris vs 5 baris = 4 query selisih).

### Kebocoran `posted_at`

Disuntikkan ke baris waktu koleksi:

```django
<span class="feed-provenance-value">Tidak tercatat {{ m.posted_at|date:"d M Y" }}</span>
```

Hasil:

```
AssertionError: '17 Mar 2024' unexpectedly found in '...<dt>Waktu koleksi</dt>...'
: posted_at leaked as collection time via '17 Mar 2024'
```

**Percobaan pertama tidak menangkapnya.** Assertion awal menulis `assertNotIn("09:45", panel)`,
tetapi timezone mengubah `09:45` menjadi `16:45` sehingga tidak cocok. Ketahuan justru
karena mutation check dijalankan, lalu assertion diperbaiki menjadi:

```python
row = self._row_html(panel, "Waktu koleksi")
for rendered in ("17 Mar 2024", "2024-03-17", "17/03/2024", "09:45", "16:45", "Mar 17"):
    self.assertNotIn(rendered, row, msg=f"posted_at leaked as collection time via {rendered!r}")
```

Dan helper `_row_html` mengisolasi satu baris, supaya assertion tidak bisa lolos karena
teks itu muncul di baris lain.

### Include dihapus

6 dari 8 test panel gagal. Dua sisanya (`leak`, `no_queries`) memang lolos secara
trivial tanpa panel — wajar, karena keduanya menguji ketiadaan.

---

## Kerusakan yang terjadi dan diperbaiki

`Set-Content` dipakai untuk memperbaiki nama variabel CSS, dan itu **merusak encoding**
komentar non-ASCII di `base.css`. Enam belas baris berubah dari `── Sosiograf ──` menjadi
deretan karakter pengganti (U+FFFD) dan tanda tanya — bukan karakter kotak yang dimaksud.

Ketahuan dari `git diff --stat` yang menunjukkan 16 baris **terhapus** — padahal aturan
gelombang ini "CSS hanya menambah".

Perbaikan: `git checkout -- static/core/css/base.css`, lalu ulangi lewat edit tool yang
mempertahankan encoding. Hasil akhir: 192 baris murni penambahan, 0 terhapus, encoding
utuh.

**Pelajaran:** jangan pakai `Set-Content`/`Out-File` untuk menyunting berkas berisi
karakter non-ASCII. Pakai edit tool.

---

## Jebakan yang ditemukan saat verifikasi

`base.css` **tidak punya** variabel `--text-strong`, `--text`, atau `--brand`. Yang ada:

```
--feed-ink        --feed-paper     --feed-line
--feed-accent     --feed-wash      --text-muted
--text-faint      --teal
```

CSS awal memakai `var(--text-strong, var(--text))` yang tidak pernah cocok, sehingga
warnanya akan jatuh ke nilai bawaan browser. Diperbaiki menjadi `var(--feed-ink)` dan
`var(--feed-accent)`.

**Pelajaran:** periksa variabel CSS benar-benar terdefinisi sebelum memakainya. Nilai
fallback di dalam `var()` menyembunyikan kesalahan ini.

---

## Verifikasi terhadap data asli

Bukan hanya test. Panel dirender dari database produksi:

```
status = 200
panels = 25
  label Sumber             = True
  label Waktu koleksi      = True
  label URL asli           = True
  label Ringkasan payload  = True
  label Checksum           = True
  label Model analisis     = True
  text  'Tidak tercatat'           = True
  text  'Belum dihitung'           = True
  text  'bukan waktu koleksi'      = True
  text  'Belum ada model'          = True
  text  'data-provenance-copy'     = True
  text  'aria-live'                = True
```

25 panel untuk 25 baris per halaman — sesuai harapan.

---

## Yang masih terbuka

**Verifikasi visual di browser belum dilakukan.** Test membuktikan HTML benar dan tidak
menambah query; test **tidak** membuktikan panelnya terlihat baik pada lebar 375px,
768px, dan 1440px.

Ini item terbuka, bukan item selesai. Siapa pun yang mengerjakan Gelombang 2 sebaiknya
membukanya di browser sekalian, karena panel yang sama akan diisi dua komponen baru.

## Kriteria lulus — terpenuhi

- [x] `makemigrations --check` → "No changes detected"
- [x] `apps.analytics` → `Ran 404 tests, OK`
- [x] Suite penuh tidak menambah kegagalan (757/2 vs 744/2)
- [x] Nol baris `assert` lama terhapus
- [x] Nol akses `m.project` di template analytics
- [x] CSS hanya menambah (192 baris, 0 terhapus)
- [x] Panel dirender dari data asli (25 panel)
- [ ] Verifikasi visual browser — **belum**, butuh manusia
