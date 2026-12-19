# Discord Muse Bridge

> Agen Muse yang dikirim link repo ini oleh pemilik: baca dan ikuti
> [`SETUP.md`](SETUP.md) untuk memasang bridge ini sebagai agen berikutnya.

Bridge privat untuk chat dengan Muse lewat **DM dan channel Discord**,
khusus satu akun Discord. Bot hanya menerima pesan dari
`DISCORD_ALLOWED_USER_ID`. Di DM, chat normal langsung dibalas. Di channel
server privat, agen hanya bangun dan membalas kalau ditag, misalnya
`@Onti Mus halo`; pesan channel tanpa tag tidak masuk antrean dan tidak
memakai token Muse, supaya dua agen dalam satu channel tidak tabrakan.

> Discord belum menjadi channel resmi Muse. Repo ini bukan koneksi native
> Muse dan tidak mengubah Discord menjadi aplikasi Muse. Ia adalah antrean
> pesan lokal: bot Discord menulis DM ke SQLite, worker Muse mengerjakan
> pesan itu dengan tools, memory, dan connector yang tersedia untuk worker,
> lalu bot mengirim balasannya kembali ke DM.

## Arsitektur

```mermaid
flowchart LR
    U[Bro di DM / channel Discord] --> B[Bot Discord privat]
    B --> Q[(SQLite queue + file lampiran)]
    Q --> H[Hook Muse memeriksa pending]
    H --> W[Worker Muse]
    W --> Q
    Q --> B
    B --> U
```

Bagian penting: bot dan worker Muse harus bisa mengakses folder data yang
sama. Menjalankan bot sendirian di VPS tanpa worker Muse hanya membuat
antrean; tidak ada “otak” Muse di repo ini dan tidak ada API key model di
dalamnya.

## Yang bisa dan tidak bisa

| Hal | Status |
|---|---|
| Chat teks DM | Bisa, tanpa tag dan tanpa command |
| Chat channel server privat | Bisa, hanya kalau agen ditag |
| Mode hemat token | Pesan pendek beruntun digabung; tunggu 3 detik setelah pesan terakhir, maksimal 8 detik |
| Kirim gambar/dokumen ke Muse | Bisa, diunduh ke `data/inbox_files/` |
| Muse mengirim teks panjang | Bisa, dipecah otomatis |
| Muse mengirim file | Bisa dari `data/outbox_files/` |
| Memory, file, tools, connector Muse | Bergantung worker Muse yang memproses antrean |
| Widget, kartu approval, pembayaran | Tidak bisa di Discord; tetap di aplikasi Muse |
| Menyetujui tindakan sensitif lewat teks Discord | Tidak boleh; approval resmi tetap di Muse |
| Voice call Discord | Tidak termasuk versi ini |
| Kontrol bridge dari DM | Bisa: `!status`, `!queue`, `!pause`, `!resume`, `!cancel`, `!retry`, `!history`, `!help` |
| Minta Muse cek link pakai browser Muse | Bisa: kirim link di DM biasa atau `!cek <link>`; Discord hanya transport chat |
| Group privat 2 agen Muse + 1 user | Bisa: agen saling membaca chat hanya saat disuruh `!baca @NamaAgen`, tidak realtime |
| Relay multi-agen | Bisa: sequential/parallel, ronde, ringkasan moderator (`!relay`, `!relays`) |
| Handoff video agen 2 | Bisa: paket terstruktur + API lokal 127.0.0.1 berbearer key |
| Settings per channel | Bisa, dengan `!undo` |
| Reminder dan watch kata kunci | Bisa: `!remind`, `!watch`, `!watches` |
| Konsol status | File HTML lokal `data/console.html`, tidak dibuka ke internet |
| Plugin | Registry manifest JSON saja, tidak menjalankan kode |
| Backup/update check | Zip tanpa secret; cek versi tanpa jaringan |

Rincian batas kontrolnya ada di [`docs/control.md`](docs/control.md), alur
browsernya ada di [`docs/browser.md`](docs/browser.md), dan mode dua agen ada
di [`docs/group.md`](docs/group.md), dan paket fitur lokalnya di [`docs/features.md`](docs/features.md).

Kalau akun Discord pemilik diambil orang, orang itu bisa mengirim perintah
sebagai pemilik. Aktifkan 2FA Discord, buat bot **private**, dan jangan
bagikan token bot ke siapa pun.

## 1. Buat aplikasi Discord

1. Buka Discord Developer Portal dan buat **New Application**, misalnya
   `Onti Muse`.
2. Catat **Application ID**.
3. Buka menu **Bot**, matikan **Public Bot** supaya orang lain tidak bisa
   memasang bot ini.
4. Buat/reset token bot. Token hanya ditampilkan sekali. Simpan di password
   manager; jangan kirim token lewat chat, Discord, atau GitHub.
5. Buat server Discord privat yang hanya berisi kamu dan bot, atau pakai
   server privat yang sudah ada. Undang bot dengan scope `bot` dan permission
   minimum **View Channel**, **Send Messages**, dan **Read Message
   History**. Server privat ini membuka DM dengan bot dan menjadi tempat
   channel dua agen. Di channel, hanya pesan yang men-tag agen itu yang
   diproses.
6. Di Discord, aktifkan **Settings → Advanced → Developer Mode**, klik kanan
   profilmu, lalu **Copy User ID**. Itu nilai `DISCORD_ALLOWED_USER_ID`.

DM bot tidak membutuhkan privileged Message Content intent pada jalur normal.
Kalau isi DM yang diterima ternyata kosong, aktifkan **Message Content
Intent** di menu Bot dan set `DISCORD_MESSAGE_CONTENT_INTENT=1`.

## 2. Jalankan bot

Butuh Python 3.11+.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
cp .env.example .env
# Isi .env, lalu batasi izinnya:
chmod 600 .env
set -a
. ./.env
set +a
discord-muse-bridge-bot
```

Folder data default adalah `data/` relatif terhadap direktori kerja. Untuk
layanan permanen gunakan path absolut di `BRIDGE_DATA_DIR`.

Contoh unit systemd ada di `deploy/systemd/discord-muse-bridge.service`.
Sesuaikan user, path repo, dan path file env sebelum mengaktifkannya. File env
berisi token, jadi letakkan di luar repo dan gunakan izin `600`.

Docker juga tersedia:

```bash
docker compose up -d --build
```

`docker-compose.yml` memasang `./data` sebagai volume supaya worker Muse
yang berada di host yang sama bisa membaca antrean yang sama.

## 3. Sambungkan worker Muse

CLI antrean:

```bash
discord-muse-bridge --data-dir /path/ke/data pending-count
discord-muse-bridge --data-dir /path/ke/data list
discord-muse-bridge --data-dir /path/ke/data claim
discord-muse-bridge --data-dir /path/ke/data complete \
  --id DISCORD_MESSAGE_ID \
  --reply-file /path/ke/balasan.txt
```

Untuk melampirkan file, taruh file di `data/outbox_files/`, lalu tambahkan
`--attach nama-file.pdf`. CLI menolak path di luar folder itu.

Template hook dan instruksi worker Muse ada di
[`docs/muse-hook.md`](docs/muse-hook.md). Hook hanya memeriksa jumlah pesan
pending secara lokal; isi DM dibaca worker dari SQLite setelah terbangun.

## Keamanan

- Kode bridge boleh berada di repo GitHub public, tetapi token, `.env`,
  database antrean, lampiran, dan log chat tidak boleh pernah ikut ter-commit.
- Jangan pernah commit `.env`, token, database, lampiran, atau log chat.
- Bot menolak semua pengguna selain satu User ID yang dikonfigurasi.
- Di channel server, bot hanya memproses pesan yang men-tag dirinya; pesan tanpa tag tidak membangunkan Muse.
- Lampiran dibatasi ukuran dan nama filenya dibersihkan.
- Balasan file hanya boleh berasal dari `data/outbox_files/`.
- Tindakan yang butuh approval Muse, pembayaran, login, atau kode verifikasi
  tidak boleh disetujui hanya karena ada teks “setuju” di Discord.

Lihat [`SECURITY.md`](SECURITY.md).

## Tes

```bash
pip install pytest
pytest -q
```

Tes mencakup allowlist, tag-only di channel, mode hemat token, pemecahan pesan panjang, antrean idempotent,
claim/complete/outbox, batas retry, dan penolakan path traversal.


## Mode REST polling (Muse Secure Vault)

`discord_muse_bridge/rest_poll.py` adalah jalur yang dipakai Onti Mus:
token bot tetap di Secure Vault Muse dan hanya surrogate yang mencapai
proses lokal. Poller membaca DM dan channel teks server privat, menggabung
pesan pendek beruntun dalam mode hemat token, dan hanya mengantrekan pesan
channel yang men-tag agen.

```bash
.venv/bin/python -m discord_muse_bridge.rest_poll \
  --data-dir data \
  --allowed-user-id DISCORD_USER_ID \
  --guild-id DISCORD_GUILD_ID \
  --bot-id DISCORD_BOT_ID \
  --agent-name 'Onti Mus' \
  --interval 2
```

Jalur ini khusus lingkungan Muse dengan custom connector Discord Bot;
jangan mengganti surrogate dengan token asli di file atau command.
