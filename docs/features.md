# Paket fitur lokal

Terinspirasi muse2gate dan cszach/muse-discord, tanpa auto-approve/YOLO,
tanpa cookie sesi Muse, tanpa konsol publik, tanpa telemetri, dan tanpa
interaksi komunitas publik. Approval sensitif tetap manual di Muse.

## Relay multi-agen
- Discord: `!relay <sequential|parallel> <rounds> @Agen1 @Agen2 <topik>`, `!relays`
- CLI: `relay-create`, `relay-turn`, `relay-summary`, `relays`
- Sequential menegakkan giliran agen; parallel bebas urutan dalam ronde.
- `relay-summary` membuat ringkasan moderator dari turn yang tercatat.

## Handoff video agen 2
Paket terstruktur: title, caption, hashtags, cover, video_path, platforms,
schedule, status, created_by.
- CLI: `handoff-create`, `handoff-list`, `handoff-claim`,
  `handoff-complete`, `handoff-fail`
- Discord: `!handoffs`
- API lokal: `python -m discord_muse_bridge.local_api --data-dir data`
  hanya bind `127.0.0.1`, wajib bearer `BRIDGE_API_KEY` dari environment,
  endpoint `GET /health`, `POST/GET /handoffs`. Bind publik ditolak.

## Settings per channel + undo
`!settings show`, `!settings <key> <value>`, `!undo`.
CLI: `settings-set`, `settings-show`, `settings-undo`.

## Reminder dan watch
`!remind <menit> <teks>`, `!watch <kata kunci>`, `!watches`.
Poller REST mengirim reminder yang jatuh tempo ke channel asalnya.

## Konsol status lokal
CLI `console` menulis `data/console.html` statis berisi hitungan antrean,
handoff, relay, reminder, watch, dan setting tersamar. File lokal saja,
tidak ada server dan tidak ada secret.

## Plugin registry
Manifest JSON di `data/plugins/*.json` (contoh di `plugins/` repo).
CLI `plugins`, `plugin-set --name X --enabled true|false`; Discord `!plugins`.
Manifest hanya data, kode plugin tidak pernah dijalankan.

## Backup, restore, update
- CLI `backup` membuat zip di `data/backups/` tanpa `*.env`, token, secret,
  credential, dan log. `backups` daftar, `restore --backup <zip>` restore
  dengan penolakan path traversal.
- CLI `update-check --latest 0.3.0` atau `--latest-file VERSION.latest`
  membandingkan versi lokal (`VERSION`) tanpa jaringan.
