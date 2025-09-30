import tkinter as tk
from tkinter import messagebox, ttk
import asyncio
import threading
import csv
import time

from telethon import TelegramClient, errors
from telethon.tl.functions.channels import GetParticipantsRequest, JoinChannelRequest
from telethon.tl.types import ChannelParticipantsSearch
from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError, PhoneCodeExpiredError

# === KONFIGURASI ===
API_ID = 10741622
API_HASH = 'bdef4715c4bb47886ff8b2ff50d91130'
PHONE = '+6287776888700'
SESSION_NAME = 'percobaan'
# ===================

BATCH_LIMIT = 200
MAX_MEMBERS = 1000
SLEEP_BETWEEN_BATCH = 1

TARGET_FILE = "target.txt"

# Shared vars OTP / password
otp_event = threading.Event()
otp_value = None
pwd_event = threading.Event()
pwd_value = None
resend_event = threading.Event()


# ---------- Scraper Core ----------
async def safe_get_participants(client, entity, log_callback):
    all_participants = []
    offset = 0
    limit = BATCH_LIMIT

    while len(all_participants) < MAX_MEMBERS:
        log_callback(f'➡️ Request offset={offset}, limit={limit}...')
        try:
            participants = await client(GetParticipantsRequest(
                entity, ChannelParticipantsSearch(''), offset, limit, hash=0
            ))
        except errors.FloodWaitError as e:
            wait = int(e.seconds) + 5
            log_callback(f'⚠️ FloodWaitError, tunggu {wait} detik...')
            await asyncio.sleep(wait)
            continue
        except Exception as e:
            log_callback(f'⚠️ Error saat ambil member: {e}')
            break

        if not participants.users:
            log_callback('ℹ️ Tidak ada lagi user yang dikembalikan.')
            break

        all_participants.extend(participants.users)
        offset += len(participants.users)
        log_callback(f'👥 Total member terkumpul sementara: {len(all_participants)}')

        if len(all_participants) >= MAX_MEMBERS:
            log_callback(f'⛔ Batas {MAX_MEMBERS} member tercapai.')
            break

        await asyncio.sleep(SLEEP_BETWEEN_BATCH)

    return all_participants[:MAX_MEMBERS]


async def scrape_group(client, group_link, writer, log_callback):
    group_username = group_link.replace('https://', '').replace('http://', '')
    group_username = group_username.replace('t.me/', '').lstrip('@').strip()

    try:
        log_callback(f'🔎 Mencoba get_entity("{group_username}")...')
        group = await client.get_entity(group_username)
        log_callback(f'✅ Grup ditemukan: {getattr(group, "title", group_username)}')
    except Exception:
        try:
            log_callback('ℹ️ Belum join grup, mencoba join otomatis...')
            await client(JoinChannelRequest(group_username))
            await asyncio.sleep(2)
            group = await client.get_entity(group_username)
            log_callback('✅ Berhasil join grup publik.')
        except Exception as e2:
            log_callback(f'❌ Gagal mendapatkan/bergabung ke grup: {e2}')
            return

    log_callback(f'📥 Mengambil member dari grup: {getattr(group, "title", group_username)}')

    all_participants = await safe_get_participants(client, group, log_callback)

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
        log_callback(f'✅ {len(all_participants)} member dari {group_username} ditulis ke result.csv')
    else:
        log_callback(f'⚠️ Tidak ada member yang berhasil diambil dari {group_username}.')


# ---------- Auth helper ----------
async def ensure_connected_and_authorized(client, log_callback, gui_controls):
    await client.connect()
    if await client.is_user_authorized():
        log_callback("✅ Login sudah terautentikasi.")
        return True

    try:
        log_callback("📩 Mengirim kode OTP ke nomor...")
        await client.send_code_request(PHONE)
    except Exception as e:
        log_callback(f"❌ Gagal mengirim kode OTP: {e}")
        return False

    gui_controls["enable_otp"]()
    log_callback("🔔 Masukkan kode OTP yang dikirim ke nomor Anda.")

    while True:
        # tunggu OTP atau request resend
        await asyncio.to_thread(lambda: otp_event.wait(0.5) or resend_event.wait(0.5))
        if otp_event.is_set():
            code = otp_value
            otp_event.clear()
            try:
                log_callback("🔐 Mengirim kode OTP...")
                await client.sign_in(PHONE, code)
            except PhoneCodeInvalidError:
                log_callback("❌ Kode OTP tidak valid.")
                return False
            except PhoneCodeExpiredError:
                log_callback("❌ Kode OTP kadaluarsa.")
                return False
            except SessionPasswordNeededError:
                log_callback("🔒 Akun meminta password 2FA.")
                gui_controls["enable_pwd"]()
                await asyncio.to_thread(pwd_event.wait)
                pwd_event.clear()
                try:
                    await client.sign_in(password=pwd_value)
                except Exception as e:
                    log_callback(f"❌ Gagal sign in dengan password 2FA: {e}")
                    return False
            except Exception as e:
                log_callback(f"❌ Error sign_in: {e}")
                return False
            break
        elif resend_event.is_set():
            resend_event.clear()
            try:
                log_callback("📩 Meminta ulang kode OTP...")
                await client.send_code_request(PHONE)
            except Exception as e:
                log_callback(f"❌ Gagal kirim ulang OTP: {e}")

    gui_controls["disable_otp"]()
    gui_controls["disable_pwd"]()
    if await client.is_user_authorized():
        log_callback("✅ Login berhasil (akun user).")
        return True
    return False


# ---------- Main ----------
async def main_async(log_callback, gui_controls, set_progress):
    client = TelegramClient(SESSION_NAME, API_ID, API_HASH)
    ok = await ensure_connected_and_authorized(client, log_callback, gui_controls)
    if not ok:
        await client.disconnect()
        return

    try:
        with open(TARGET_FILE, "r", encoding="utf-8") as f:
            links = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        log_callback("❌ File target.txt tidak ditemukan.")
        await client.disconnect()
        return

    with open("result.csv", "w", newline='', encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(['group', 'user_id', 'username', 'first_name', 'last_name', 'phone'])

        total = len(links)
        for idx, link in enumerate(links, 1):
            log_callback(f'\n==============================')
            log_callback(f'🚀 Proses grup ({idx}/{total}): {link}')
            set_progress(idx, total)
            await scrape_group(client, link, writer, log_callback)

    await client.disconnect()
    log_callback("\n🎉 Semua grup selesai diproses, hasil ada di result.csv")
    set_progress(0, 1)


def run_scraper_thread(log_callback, gui_controls, set_progress):
    try:
        asyncio.run(main_async(log_callback, gui_controls, set_progress))
    except Exception as e:
        log_callback(f"❌ Exception: {e}")


# ---------- GUI ----------
class ScraperGUI:
    def __init__(self, root):
        self.root = root
        root.title("Telegram Scraper GUI Final")
        root.geometry("750x600")

        lbl = tk.Label(root, text="Daftar Grup (satu link per baris):")
        lbl.pack(anchor="w", padx=10)

        self.target_input = tk.Text(root, height=8, width=90)
        self.target_input.pack(padx=10, pady=5)

        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=5)

        self.btn_save = tk.Button(btn_frame, text="Simpan Target", command=self.simpan_target)
        self.btn_save.pack(side=tk.LEFT, padx=5)

        self.btn_run = tk.Button(btn_frame, text="Mulai Scraping", command=self.mulai_scraping)
        self.btn_run.pack(side=tk.LEFT, padx=5)

        self.btn_clear = tk.Button(btn_frame, text="Clear", command=self.clear_target)
        self.btn_clear.pack(side=tk.LEFT, padx=5)

        # OTP area
        otp_frame = tk.Frame(root)
        otp_frame.pack(pady=5, fill=tk.X)
        self.otp_lbl = tk.Label(otp_frame, text="Kode OTP:")
        self.otp_entry = tk.Entry(otp_frame, width=20)
        self.otp_btn = tk.Button(otp_frame, text="Kirim OTP", command=self.submit_otp)
        self.otp_resend = tk.Button(otp_frame, text="Kirim Ulang OTP", command=self.resend_otp)
        self.otp_widgets = (otp_frame, self.otp_lbl, self.otp_entry, self.otp_btn, self.otp_resend)

        # Password area
        pwd_frame = tk.Frame(root)
        pwd_frame.pack(pady=2, fill=tk.X)
        self.pwd_lbl = tk.Label(pwd_frame, text="Password 2FA:")
        self.pwd_entry = tk.Entry(pwd_frame, width=20, show="*")
        self.pwd_btn = tk.Button(pwd_frame, text="Kirim Password", command=self.submit_pwd)
        self.pwd_widgets = (pwd_frame, self.pwd_lbl, self.pwd_entry, self.pwd_btn)

        # Progress bar
        self.progress = ttk.Progressbar(root, length=700, mode="determinate")
        self.progress.pack(pady=5)

        # Log box
        self.log_box = tk.Text(root, height=18, width=90)
        self.log_box.pack(padx=10, pady=10)

        self.hide_otp()
        self.hide_pwd()

    # GUI Helpers
    def simpan_target(self):
        teks = self.target_input.get("1.0", tk.END).strip()
        if not teks:
            messagebox.showerror("Error", "Isi daftar grup dulu!")
            return
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            f.write(teks)
        self.log(f"📂 Target disimpan ke {TARGET_FILE}")

    def clear_target(self):
        self.target_input.delete("1.0", tk.END)
        self.log("🧹 Input target dibersihkan.")

    def mulai_scraping(self):
        teks = self.target_input.get("1.0", tk.END).strip()
        if not teks:
            messagebox.showerror("Error", "Isi daftar grup dulu!")
            return
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            f.write(teks)
        self.log("📂 Target disimpan ke target.txt")
        self.log("🚀 Memulai scraping...")
        self.btn_run.config(state=tk.DISABLED)
        self.btn_save.config(state=tk.DISABLED)
        threading.Thread(
            target=run_scraper_thread,
            args=(self.log, self.get_gui_controls(), self.set_progress),
            daemon=True
        ).start()

    def log(self, msg):
        def append():
            self.log_box.insert(tk.END, msg + "\n")
            self.log_box.see(tk.END)
        self.root.after(0, append)

    # OTP
    def enable_otp(self):
        frame, lbl, entry, btn, resend = self.otp_widgets
        frame.pack(pady=2, fill=tk.X)
        lbl.pack(side=tk.LEFT, padx=5)
        entry.pack(side=tk.LEFT, padx=5)
        btn.pack(side=tk.LEFT, padx=5)
        resend.pack(side=tk.LEFT, padx=5)
        entry.config(state=tk.NORMAL)
        btn.config(state=tk.NORMAL)
        resend.config(state=tk.NORMAL)

    def hide_otp(self):
        frame, *_ = self.otp_widgets
        frame.pack_forget()

    def submit_otp(self):
        global otp_value
        code = self.otp_entry.get().strip()
        if not code:
            messagebox.showerror("Error", "Masukkan kode OTP!")
            return
        otp_value = code
        otp_event.set()
        self.log("🔐 OTP dikirim ke proses.")

    def resend_otp(self):
        resend_event.set()
        self.log("🔄 Permintaan kirim ulang OTP dikirim.")

    # Password
    def enable_pwd(self):
        frame, lbl, entry, btn = self.pwd_widgets
        frame.pack(pady=2, fill=tk.X)
        lbl.pack(side=tk.LEFT, padx=5)
        entry.pack(side=tk.LEFT, padx=5)
        btn.pack(side=tk.LEFT, padx=5)
        entry.config(state=tk.NORMAL)
        btn.config(state=tk.NORMAL)

    def hide_pwd(self):
        frame, *_ = self.pwd_widgets
        frame.pack_forget()

    def submit_pwd(self):
        global pwd_value
        pwd_value = self.pwd_entry.get().strip()
        if not pwd_value:
            messagebox.showerror("Error", "Masukkan password 2FA!")
            return
        pwd_event.set()
        self.log("🔐 Password 2FA dikirim ke proses.")

    def get_gui_controls(self):
        return {
            "enable_otp": lambda: self.root.after(0, self.enable_otp),
            "disable_otp": lambda: self.root.after(0, self.hide_otp),
            "enable_pwd": lambda: self.root.after(0, self.enable_pwd),
            "disable_pwd": lambda: self.root.after(0, self.hide_pwd),
        }

    # Progress
    def set_progress(self, value, maximum):
        def update():
            self.progress["value"] = value
            self.progress["maximum"] = maximum
        self.root.after(0, update)


if __name__ == "__main__":
    root = tk.Tk()
    app = ScraperGUI(root)
    root.mainloop()
