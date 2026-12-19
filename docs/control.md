# Seberapa banyak yang bisa dikontrol dari Discord?

Jawaban singkat: hampir semua pekerjaan Muse bisa **dimulai dan dipantau**
dari DM Discord, tapi tidak semua keputusan bisa **diselesaikan** di Discord.

## Bisa penuh dari Discord

- Chat dan memberi tugas teks biasa
- Mengirim gambar, dokumen, dan file lain untuk dikerjakan Muse
- Menerima jawaban teks panjang dan file hasil
- Meminta Muse memakai memory, file workspace, browser, dan connector yang
  memang tersedia untuk worker Muse
- Meminta reminder, jadwal, riset, dokumen, gambar, video, atau pekerjaan
  lain yang normalnya bisa diminta lewat chat Muse
- Mengirim link dan meminta Muse memeriksanya dengan browser Muse, misalnya
  `!cek <link> cek harga dan stoknya`; Discord tidak membuka link itu
- Group privat berisi 2 agen Muse dan kamu: suruh satu agen membaca chat
  group dengan `!baca @NamaAgen`; agen tidak membaca atau membalas agen lain
  secara realtime
- Mengontrol bridge itu sendiri:
  - `!status`, `!queue`, `!history`
  - `!pause`, `!resume`
  - `!cancel`, `!cancel all`, `!cancel <message_id>`
  - `!retry <message_id>`
  - `!help`

## Bisa dimulai dari Discord, selesai di tempat lain

- Menghubungkan akun baru: Muse bisa mengirim link connect ke DM, tapi login
  dan consent tetap di browser/aplikasi resmi.
- Approval tindakan sensitif: kartu approval tetap di aplikasi Muse.
- Pembayaran dan checkout: persetujuan bayar tetap di permukaan resmi Muse
  atau merchant.
- Password, token, dan kode verifikasi: tetap lewat Secure Vault atau
  permukaan resmi, jangan pernah dikirim sebagai teks Discord.
- CAPTCHA atau ambil alih browser: tetap lewat live browser Muse.
- Artifact interaktif, widget, dan kartu pilihan: Discord hanya menerima
  ringkasan, link, screenshot, atau file hasil.

## Tidak bisa lewat bridge ini

- Mengubah pengaturan akun Muse dari Discord
- Menyetujui approval Muse hanya dengan teks atau tombol Discord
- Voice call Discord dengan Muse
- Melewati izin, batas connector, atau safeguard Muse
- Menjamin akses yang sama persis dengan aplikasi Muse, karena Discord bukan
  channel resmi Muse

## Kenapa batas itu sengaja dipertahankan

DM Discord adalah remote control. Kalau akun Discord diambil orang, batas
approval di aplikasi Muse adalah rem terakhir sebelum pembayaran, penghapusan,
login, atau perubahan akun terjadi. Bridge ini memperluas tempat memberi
perintah, bukan memindahkan kunci persetujuan ke Discord.
