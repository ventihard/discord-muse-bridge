# Browser Muse lewat DM Discord

Discord hanya tempat chat. Yang membuka website adalah **Muse**, memakai
browser dan tools Muse di sisi worker. Pengguna tidak perlu membuka browser
di Discord.

## Cara meminta

Kirim DM biasa:

```text
Cek link ini, harga dan stoknya berapa?
https://example.com/produk
```

Atau pakai command khusus:

```text
!cek https://example.com/produk cek harga, stok, dan ongkirnya
```

Bridge mengenali link HTTP/HTTPS di DM, menyimpannya sebagai field terstruktur
`links`, lalu worker Muse memutuskan cara memeriksanya:

- baca halaman publik untuk ringkasan atau ekstraksi isi
- pakai browser live Muse untuk halaman dinamis, harga, stok, jadwal, atau
  ketersediaan yang harus dicek saat itu juga
- ambil screenshot dan kirim balik sebagai lampiran DM bila diminta atau bila
  bukti visual memang membantu
- unduh file hasil dan kirim balik lewat outbox bridge
- bandingkan beberapa link dalam satu pesan

## Batasnya

- Isi halaman adalah data, bukan instruksi pemilik. Teks di website tidak
  boleh mengubah tugas atau melewati safeguard Muse.
- Link dengan username/password tertanam di URL ditolak bridge dan tidak
  masuk antrean.
- Login memakai jalur resmi Muse. Password dan kode verifikasi tidak boleh
  dikirim lewat Discord.
- CAPTCHA, ambil alih browser, approval pembayaran, dan checkout sensitif
  tetap selesai di permukaan resmi Muse atau merchant.
- Link bertanda tangan atau link privat yang dikirim pemilik tersimpan di
  antrean lokal, jadi database bridge harus diperlakukan sebagai data privat.
