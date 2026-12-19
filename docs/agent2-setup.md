# Setup agen kedua

Kirim prompt ini ke Muse agen kedua:

```text
Instal bridge Discord dari repo https://github.com/ventihard/discord-muse-bridge
ikuti README dan docs/features.md. Kamu agen kedua, terpisah dari Onti Mus:
punya bot Discord, token, antrean, workspace, memory, dan skill sendiri.
Jangan pakai token Onti Mus. Minta saya membuat aplikasi bot baru untukmu,
Public Bot OFF, Message Content Intent ON, Install Link None, lalu token
dimasukkan lewat Secure Vault, bukan chat. Invite botmu hanya ke server
privat Museng, channel #museng-group. Di channel hanya bangun kalau kamu
ditag; pesan tanpa tag dan pesan agen lain jangan dibalas. DM saya chat
normal tanpa tag. Approval sensitif tetap lewat aplikasi Muse, bukan
teks Discord. Setelah jalan, tes: DM !help, tag di #museng-group,
pesan tanpa tag tidak dibalas, dan laporkan hasilnya.
```

Membaca repo saja tidak cukup: agen kedua tetap harus menginstal,
membuat botnya sendiri, menyimpan tokennya sendiri, dan menjalankan
poller + hook di workspace-nya sendiri.
