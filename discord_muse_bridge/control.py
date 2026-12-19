from __future__ import annotations

from .features import FeatureStore
from .queue import BridgeQueue

CONTROL_COMMANDS = {
    "help",
    "status",
    "queue",
    "pause",
    "resume",
    "cancel",
    "retry",
    "history",
    "relay", "relays", "settings", "undo", "remind", "watch", "watches",
    "plugins", "handoffs",
}

HELP_TEXT = """**Control bridge Discord**
`!status` — status bridge dan antrean
`!queue` — pesan yang menunggu / sedang dikerjakan
`!pause` — tahan pengerjaan pesan baru (pesan tetap masuk antrean)
`!resume` — lanjutkan pengerjaan
`!cancel` — batalkan pesan pending terakhir
`!cancel all` — batalkan semua pesan pending
`!cancel <message_id>` — batalkan pesan pending tertentu
`!retry <message_id>` — coba lagi pekerjaan / pengiriman balasan yang gagal
`!history` — 5 pesan terakhir
`!help` — bantuan ini
`!cek <link>` — minta Muse membuka dan memeriksa link pakai browser Muse
`!relay <sequential|parallel> <rounds> @Agen1 @Agen2 <topik>` — buat relay multi-agen
`!relays` — daftar relay dan statusnya
`!settings show` / `!settings <key> <value>` — pengaturan channel ini
`!undo` — batalkan perubahan setting terakhir di channel ini
`!remind <menit> <teks>` — pengingat
`!watch <kata kunci>` / `!watches` — pantau kata kunci di channel ini
`!plugins` — daftar plugin lokal (manifest saja, tidak menjalankan kode)
`!handoffs` — paket video dari agen 2 yang menunggu

Di channel group privat dua agen:
`!baca @NamaAgen` — suruh agen itu membaca chat group sejak terakhir dibaca
`!baca @NamaAgen 50 ringkas dan tanggapi` — baca maksimal 50 pesan + instruksi
`!baca semua-agen` — suruh kedua agen membaca
`!tanya @NamaAgen <tugas>` — tugas langsung ke satu agen di group
`!group @NamaAgen` — status group agen itu
Agen tidak membaca atau membalas chat agen lain secara realtime.

Di DM, chat normal tanpa tanda ! langsung dibalas Muse. Di channel
server Museng, tag agennya dulu, misalnya @Onti Mus halo. Pesan channel
tanpa tag tidak membangunkan agen mana pun, biar dua agen tidak tabrakan.
Link juga dikenali otomatis, misalnya “cek harga di link ini …”.
Approval pembayaran, login, dan izin sensitif tetap lewat aplikasi Muse."""


def parse_control_command(content: str) -> tuple[str, list[str]] | None:
    """Return (command, args) for a known control command, else None.

    Both `!status` and `/status` work as plain DM text. Unknown slash text
    such as `/remind besok` is not intercepted; it goes to Muse as a task.
    """
    text = content.strip()
    if len(text) < 2 or text[0] not in {"!", "/"}:
        return None
    parts = text[1:].split()
    if not parts:
        return None
    command = parts[0].lower()
    if command not in CONTROL_COMMANDS:
        return None
    return command, parts[1:]


def _preview(text: str, limit: int = 80) -> str:
    one_line = " ".join(text.split())
    if len(one_line) > limit:
        return one_line[: limit - 1] + "…"
    return one_line or "(lampiran saja)"


def handle_control_command(queue: BridgeQueue, content: str, channel_id: str = "dm") -> str | None:
    """Handle a control command locally. None means: forward to Muse."""
    parsed = parse_control_command(content)
    if parsed is None:
        return None
    command, args = parsed

    if command == "help":
        return HELP_TEXT

    if command == "status":
        counts = queue.counts()
        state = "pause" if queue.is_paused() else "aktif"
        return (
            f"**Bridge {state}**\n"
            f"Pending: {counts['pending']} · Dikerjakan: {counts['claimed']} · "
            f"Selesai: {counts['done']} · Gagal: {counts['failed']} · "
            f"Dibatalkan: {counts['cancelled']}\n"
            f"Balasan menunggu terkirim: {counts['reply_pending']}"
        )

    if command == "queue":
        pending = queue.list_pending(limit=10)
        claimed = [m for m in queue.recent(limit=20) if m.status == "claimed"]
        lines = []
        for message in claimed:
            lines.append(f"• dikerjakan `{message.discord_message_id}` — {_preview(message.content)}")
        for message in pending:
            lines.append(f"• pending `{message.discord_message_id}` — {_preview(message.content)}")
        return "**Antrean**\n" + ("\n".join(lines) if lines else "Kosong, Bro.")

    if command == "pause":
        queue.set_paused(True)
        return "Bridge di-pause. DM baru tetap masuk antrean, tapi belum dikerjakan sampai lo kirim `!resume`."

    if command == "resume":
        queue.set_paused(False)
        return f"Bridge aktif lagi. Ada {queue.pending_count()} pesan pending yang akan dikerjakan."

    if command == "cancel":
        if args and args[0].lower() == "all":
            cancelled = queue.cancel_all_pending()
            return f"{cancelled} pesan pending dibatalkan."
        message = queue.cancel_pending(args[0] if args else None)
        if message is None:
            return (
                "Tidak ada pesan pending yang bisa dibatalkan. "
                "Kalau statusnya sudah dikerjakan, stop-nya lewat Muse."
            )
        return f"Dibatalkan: `{message.discord_message_id}` — {_preview(message.content)}"

    if command == "retry":
        if not args:
            return "Pakai `!retry <message_id>`. ID-nya bisa dilihat dari `!history`."
        message = queue.retry(args[0])
        if message is None:
            return "Pesan itu tidak dalam status gagal, jadi tidak ada yang di-retry."
        return f"Siap dicoba lagi: `{message.discord_message_id}`."

    if command == "history":
        recent = queue.recent(limit=5)
        if not recent:
            return "Belum ada riwayat pesan."
        lines = [
            f"• `{m.discord_message_id}` [{m.status}] {_preview(m.content)}"
            for m in recent
        ]
        return "**5 pesan terakhir**\n" + "\n".join(lines)

    
    store = FeatureStore(queue)
    if command == "relay":
        if len(args) < 4:
            return "Pakai `!relay <sequential|parallel> <rounds> @Agen1 @Agen2 <topik>`."
        agents = [a for a in args[2:] if a.startswith("@")]
        topic = " ".join(a for a in args[2:] if not a.startswith("@")) or "relay"
        try:
            relay = store.create_relay(topic, agents, args[0], int(args[1]))
        except ValueError as exc:
            return f"Relay gagal: {exc}"
        return f"Relay `{relay['id']}` dibuat ({relay['mode']}, {relay['rounds']} ronde): {', '.join(relay['agents'])} — {relay['topic']}"
    if command == "relays":
        relays = store.list_relays()
        if not relays:
            return "Belum ada relay."
        return "**Relay**\n" + "\n".join(
            f"• `{r['id']}` [{r['status']}] {r['mode']} {r['rounds']} ronde — {_preview(r['topic'])}"
            for r in relays)
    if command == "settings":
        if not args or args[0].lower() == "show":
            settings = store.get_settings(channel_id)
            if not settings:
                return "Belum ada setting di channel ini."
            return "**Settings channel ini**\n" + "\n".join(
                f"• `{k}` = {v}" for k, v in settings.items())
        if len(args) < 2:
            return "Pakai `!settings <key> <value>` atau `!settings show`."
        try:
            result = store.set_setting(channel_id, args[0], " ".join(args[1:]))
        except ValueError as exc:
            return f"Setting gagal: {exc}"
        return f"Setting `{result['key']}` = {result['value']} (undo: `!undo`)"
    if command == "undo":
        result = store.undo_setting(channel_id)
        if result is None:
            return "Tidak ada perubahan setting yang bisa di-undo di channel ini."
        return f"Undo: `{result['key']}` kembali ke {result['value'] or '(kosong)'}"
    if command == "remind":
        if len(args) < 2:
            return "Pakai `!remind <menit> <teks>`."
        try:
            reminder = store.create_reminder(channel_id, float(args[0]), " ".join(args[1:]))
        except ValueError as exc:
            return f"Reminder gagal: {exc}"
        return f"Pengingat `{reminder['id']}` untuk {reminder['due_at']}: {reminder['text']}"
    if command == "watch":
        if not args:
            return "Pakai `!watch <kata kunci>`."
        watch = store.create_watch(channel_id, " ".join(args))
        return f"Watch aktif: “{watch['keyword']}” di channel ini."
    if command == "watches":
        watches = store.list_watches(channel_id)
        if not watches:
            return "Belum ada watch di channel ini."
        return "**Watch channel ini**\n" + "\n".join(f"• {w['keyword']}" for w in watches)
    if command == "plugins":
        plugins = store.list_plugins()
        if not plugins:
            return "Belum ada plugin lokal di data/plugins/*.json."
        return "**Plugin lokal**\n" + "\n".join(
            f"• {p['name']} {p['version']} [{'aktif' if p['enabled'] else 'nonaktif'}] {p['description']}"
            for p in plugins)
    if command == "handoffs":
        handoffs = store.list_handoffs()
        if not handoffs:
            return "Belum ada paket video dari agen 2."
        return "**Handoff video**\n" + "\n".join(
            f"• `{h['id']}` [{h['status']}] {_preview(h['title'])} ({', '.join(h['platforms']) or '-'})"
            for h in handoffs)

    return None
