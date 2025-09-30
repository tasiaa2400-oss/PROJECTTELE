import csv
from telethon.sync import TelegramClient
from telethon.tl.functions.channels import GetParticipantsRequest
from telethon.tl.types import ChannelParticipantsSearch
import asyncio

# ==========================
# === GANTI KONFIGURASI ====
# Masukkan API ID, API HASH, dan nomor telepon DI SINI
API_ID = 10741622                    # <-- ganti dengan API ID (integer)
API_HASH = 'bdef4715c4bb47886ff8b2ff50d91130'     # <-- ganti dengan API Hash (string)
PHONE = '+6287776888700'            # <-- ganti dengan nomor telepon Anda (string)
# ==========================

# --- Input: hanya username grup ---
group_username = input('Masukkan username grup publik (tanpa @): ').strip()

# --- Setup Client ---
client = TelegramClient('session_scraper', API_ID, API_HASH)

async def main():
    # Login (akan pakai session yang sama jika sudah pernah login)
    try:
        await client.start(phone=PHONE)
        print('✅ Login berhasil!')
    except Exception as e:
        print(f'❌ Gagal login: {e}')
        return

    # Ambil informasi grup
    try:
        group = await client.get_entity(group_username)
        print(f'📥 Mengambil member dari grup: {getattr(group, "title", group_username)}')
    except Exception as e:
        print(f'❌ Gagal mengambil grup: {e}')
        return

    # Ambil member secara batch
    all_participants = []
    offset = 0
    limit = 100

    while True:
        try:
            participants = await client(GetParticipantsRequest(
                group, ChannelParticipantsSearch(''), offset, limit, hash=0
            ))
        except Exception as e:
            print(f'⚠️ Error saat mengambil member: {e}')
            break

        if not participants.users:
            break

        all_participants.extend(participants.users)
        offset += len(participants.users)
        print(f'👥 Total member terkumpul: {len(all_participants)}')

    # Simpan ke CSV
    if all_participants:
        safe_group_name = group_username.replace('/', '_').replace('\\', '_')
        filename = f'{safe_group_name}_members.csv'
        try:
            with open(filename, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(['user_id', 'username', 'first_name', 'last_name', 'phone'])
                for user in all_participants:
                    writer.writerow([
                        user.id,
                        user.username or '',
                        user.first_name or '',
                        user.last_name or '',
                        user.phone or ''
                    ])
            print(f'✅ Selesai! Data member disimpan di {filename}')
        except Exception as e:
            print(f'❌ Gagal menyimpan CSV: {e}')
    else:
        print("⚠️ Tidak ada member yang berhasil diambil.")

# --- Jalankan ---
with client:
    client.loop.run_until_complete(main())
