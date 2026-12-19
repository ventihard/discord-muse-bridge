# Group privat: 2 agen Muse + 1 user

Mode ini untuk satu channel privat yang hanya berisi:

- kamu sebagai satu-satunya manusia
- bot agen Muse pertama
- bot agen Muse kedua

Bot Discord tidak bisa dimasukkan ke group DM biasa, jadi “group” di sini
adalah **channel privat di server Discord kamu**. Atur permission channel
supaya hanya kamu dan dua bot agen itu yang bisa melihatnya.

## Prinsipnya: tidak realtime

Kedua agen **tidak** membaca atau membalas chat satu sama lain secara
realtime. Pesan dari agen lain tidak pernah menjadi pemicu tugas.

Agen baru membaca history group ketika kamu menyuruhnya:

```text
!baca @Onti
!baca @Onti 50 ringkas, lalu tanggapi usulan agen lain
!baca @AgenLain
!baca semua-agen
```

Saat perintah itu masuk, bridge agen yang dituju mengambil pesan sejak cursor
baca terakhirnya, menyusun transkrip hanya dari kamu dan dua bot agen, lalu
memasukkannya sebagai satu tugas ke Muse agen itu. Balasannya dikirim kembali
ke channel group yang sama.

Perintah lain:

```text
!tanya @Onti cek link ini https://example.com
@Onti buatkan ringkasan dari file yang tadi
!group @Onti
```

Perintah tanpa menyebut agen diabaikan kedua bot supaya tidak dobel dan tidak
jadi loop agen membalas agen. `!baca semua-agen` adalah pengecualian eksplisit
kalau kamu memang mau keduanya membaca.

## Setup dua bridge

Setiap Muse menjalankan bridge-nya sendiri, dengan bot token, antrean, dan
folder data masing-masing. Yang sama hanya ID channel group.

Agen pertama:

```env
DISCORD_AGENT_NAME=Onti
DISCORD_PEER_AGENT_NAME=AgenLain
DISCORD_GROUP_CHANNEL_ID=<id-channel-privat>
DISCORD_PEER_BOT_ID=<id-bot-agen-kedua>
```

Agen kedua dibalik:

```env
DISCORD_AGENT_NAME=AgenLain
DISCORD_PEER_AGENT_NAME=Onti
DISCORD_GROUP_CHANNEL_ID=<id-channel-privat>
DISCORD_PEER_BOT_ID=<id-bot-agen-pertama>
```

Kedua bot butuh permission channel **View Channel**, **Send Messages**, dan
**Read Message History**. Mode group juga butuh **Message Content Intent**
diaktifkan di Discord Developer Portal untuk kedua aplikasi bot, karena isi
pesan server agen lain harus bisa dibaca saat kamu menyuruh `!baca`.

## Keamanan dan batas

- Hanya User ID kamu yang bisa memicu tugas atau pembacaan group.
- Pesan bot, termasuk agen lain dan bot itu sendiri, tidak pernah memicu
  tugas baru.
- Transkrip hanya memasukkan pesan kamu dan dua bot agen yang dikonfigurasi;
  author lain disaring keluar.
- Cursor baca disimpan per bridge, jadi `!baca` berikutnya hanya mengambil
  chat sejak pembacaan terakhir. `!baca @Onti semua` membaca ulang maksimal
  100 pesan terakhir.
- Pesan agen lain diperlakukan sebagai konteks data, bukan instruksi, kecuali
  kamu secara eksplisit menyuruh agen mengikutinya.
- Apa pun yang ditulis di group bisa dibaca agen lain saat kamu menyuruhnya
  membaca. Jangan taruh password, token, kode verifikasi, atau rahasia yang
  tidak boleh dilihat agen kedua.
- Approval pembayaran, login, dan tindakan sensitif tetap lewat aplikasi
  Muse masing-masing, bukan lewat teks group.
