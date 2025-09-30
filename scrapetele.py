import csv
import asyncio
import time
from telethon import TelegramClient, errors
from telethon.tl.functions.channels import GetParticipantsRequest, JoinChannelRequest
from telethon.tl.types import ChannelParticipantsSearch

# === KONFIGURASI ===
API_ID = 10741622
API_HASH = 'bdef4715c4bb47886ff8b2ff50d91130'
PHONE = '+6287776888700'
SESSION_NAME = 'percobaan'
# ===================

BATCH_LIMIT = 200       # jumlah per request (maksimum aman: 200)
MAX_MEMBERS = 1000      # limit maksimal ambil member per grup
SLEEP_BETWEEN_BATCH = 1 # detik jeda antar batch

async def safe_get_participants(client, entity):
    """Ambil member dengan batas MAX_MEMBERS."""
    all_participants = []
    offset = 0
    limit = BATCH_LIMIT

    while len(all_participants) < MAX_MEMBERS:
        print(f'➡️ Request offset={offset}, limit={limit}...')
        try:
            participants = await client(GetParticipantsRequest(
                entity, ChannelParticipantsSearch(''), offset, limit, hash=0
            ))
        except errors.FloodWaitError as e:
            wait = int(e.seconds) + 5
            print(f'⚠️ FloodWaitError, tunggu {wait} detik...')
            await asyncio.sleep(wait)
            continue
        except Exception as e:
            print(f'⚠️ Error saat ambil member: {e}')
            break

        if not participants.users:
            print('ℹ️ Tidak ada lagi user yang dikembalikan.')
            break

        all_participants.extend(participants.users)
        offset += len(participants.users)
        print(f'👥 Total member terkumpul sementara: {len(all_participants)}')

        if len(all_participants) >= MAX_MEMBERS:
            print(f'⛔ Batas {MAX_MEMBERS} member tercapai.')
            break

        await asyncio.sleep(SLEEP_BETWEEN_BATCH)

    return all_participants[:MAX_MEMBERS]

async def scrape_group(client, group_link, writer):
    group_username = group_link.replace('https://', '').replace('http://', '')
    group_username = group_username.replace('t.me/', '').lstrip('@').strip()

    try:
        print(f'🔎 Mencoba get_entity("{group_username}")...')
        group = await client.get_entity(group_username)
        print(f'✅ Grup ditemukan: {getattr(group, "title", group_username)}')
    except Exception:
        try:
            print('ℹ️ Belum join grup, mencoba join otomatis...')
            await client(JoinChannelRequest(group_username))
            await asyncio.sleep(2)
            group = await client.get_entity(group_username)
            print('✅ Berhasil join grup publik.')
        except Exception as e2:
            print(f'❌ Gagal mendapatkan/bergabung ke grup: {e2}')
            return

    print(f'📥 Mengambil member dari grup: {getattr(group, "title", group_username)}')

    all_participants = await safe_get_participants(client, group)

    if all_participants:
        for user in all_participants:
            writer.writerow([
                group_username,
                getattr(user, 'id', ''),
                getattr(user, 'username', '') or '',
                getattr(user, 'first_name', '') or '',
                getattr(user, 'last_name', '') or '',
                getattr(user, 'phone', '') or ''
            ])
        print(f'✅ {len(all_participants)} member dari {group_username} ditulis ke result.csv')
    else:
        print(f'⚠️ Tidak ada member yang berhasil diambil dari {group_username}.')

async def main():
    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)

    try:
        await client.start(phone=PHONE)
        print('✅ Login berhasil (akun user).')
    except Exception as e:
        print(f'❌ Gagal login: {e}')
        return

    try:
        with open("target.txt", "r", encoding="utf-8") as f:
            links = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        print("❌ File target.txt tidak ditemukan.")
        return

    with open("result.csv", "w", newline='', encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(['group', 'user_id', 'username', 'first_name', 'last_name', 'phone'])

        for link in links:
            print(f'\n==============================')
            print(f'🚀 Proses grup: {link}')
            await scrape_group(client, link, writer)

    await client.disconnect()
    print("\n🎉 Semua grup selesai diproses, hasil ada di result.csv")

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print('\n⛔ Dihentikan oleh user.')
