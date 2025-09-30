import tkinter as tk
from tkinter import messagebox, ttk
import asyncio
import threading
import csv
import os
from telethon import TelegramClient, errors
from telethon.tl.functions.channels import GetParticipantsRequest, JoinChannelRequest
from telethon.tl.types import ChannelParticipantsSearch
from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError, PhoneCodeExpiredError
from PIL import Image, ImageTk

# ---------- Config ----------
BATCH_LIMIT = 200
MAX_MEMBERS = 1000
SLEEP_BETWEEN_BATCH = 1

# File paths relatif ke lokasi script
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TARGET_FILE = os.path.join(BASE_DIR, "target.txt")
SCRAPED_FILE = os.path.join(BASE_DIR, "scraped_users.csv")
RESULT_FILE = os.path.join(BASE_DIR, "result.csv")

# Shared vars OTP / password
otp_event = threading.Event()
otp_value = None
pwd_event = threading.Event()
pwd_value = None
resend_event = threading.Event()

# ---------- Database Scraped ----------
def load_scraped_users():
    scraped = set()
    try:
        with open(SCRAPED_FILE, "r", encoding="utf-8") as f:
            for line in f:
                scraped.add(line.strip())
    except FileNotFoundError:
        pass
    return scraped

def save_scraped_user(user_id):
    with open(SCRAPED_FILE, "a", encoding="utf-8") as f:
        f.write(str(user_id) + "\n")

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

async def scrape_group(client, group_link, writer, log_callback, scraped_users):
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
        skipped, saved = 0, 0
        for user in all_participants:
            if str(user.id) in scraped_users:
                skipped += 1
                continue
            writer.writerow([
                group_username,
                getattr(user, 'id', ''),
                getattr(user, 'username', '') or '',
                getattr(user, 'first_name', '') or '',
                getattr(user, 'last_name', '') or '',
                getattr(user, 'phone', '') or ''
            ])
            save_scraped_user(user.id)
            scraped_users.add(str(user.id))
            saved += 1
        log_callback(f'✅ {saved} user baru disimpan, {skipped} dilewati (sudah pernah).')
    else:
        log_callback(f'⚠️ Tidak ada member yang berhasil diambil dari {group_username}.')

# ---------- Auth helper ----------
async def ensure_connected_and_authorized(client, phone, log_callback, gui_controls):
    await client.connect()
    if await client.is_user_authorized():
        log_callback("✅ Login sudah terautentikasi.")
        return True
    try:
        log_callback("📩 Mengirim kode OTP ke nomor...")
        await client.send_code_request(phone)
    except Exception as e:
        log_callback(f"❌ Gagal mengirim kode OTP: {e}")
        return False

    gui_controls["enable_otp"]()
    log_callback("🔔 Masukkan kode OTP yang dikirim ke nomor Anda.")

    while True:
        await asyncio.to_thread(lambda: otp_event.wait(0.5) or resend_event.wait(0.5))
        if otp_event.is_set():
            code = otp_value
            otp_event.clear()
            try:
                log_callback("🔐 Mengirim kode OTP...")
                await client.sign_in(phone, code)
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
                await client.send_code_request(phone)
            except Exception as e:
                log_callback(f"❌ Gagal kirim ulang OTP: {e}")

    gui_controls["disable_otp"]()
    gui_controls["disable_pwd"]()
    if await client.is_user_authorized():
        log_callback("✅ Login berhasil (akun user).")
        return True
    return False

# ---------- Main ----------
async def main_async(api_id, api_hash, phone, session_name, log_callback, gui_controls, set_progress):
    client = TelegramClient(session_name, int(api_id), api_hash) if str(api_id).isdigit() else TelegramClient(session_name, api_id, api_hash)
    ok = await ensure_connected_and_authorized(client, phone, log_callback, gui_controls)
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

    scraped_users = load_scraped_users()

    # Append-safe CSV
    file_exists = os.path.exists(RESULT_FILE)
    with open(RESULT_FILE, "a", newline='', encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(['group', 'user_id', 'username', 'first_name', 'last_name', 'phone'])

        total = len(links)
        for idx, link in enumerate(links, 1):
            log_callback(f'\n==============================')
            log_callback(f'🚀 Proses grup ({idx}/{total}): {link}')
            set_progress(idx, total)
            await scrape_group(client, link, writer, log_callback, scraped_users)

    await client.disconnect()
    log_callback(f"\n🎉 Semua grup selesai diproses, hasil ada di {RESULT_FILE}")
    set_progress(0, 1)

def run_scraper_thread(api_id, api_hash, phone, session_name, log_callback, gui_controls, set_progress):
    try:
        asyncio.run(main_async(api_id, api_hash, phone, session_name, log_callback, gui_controls, set_progress))
    except Exception as e:
        log_callback(f"❌ Exception: {e}")

# ---------- GUI ----------
class ScraperGUI:
    def __init__(self, root):
        self.root = root
        root.title("Telegram Scraper GUI - Final")
        root.geometry("820x700")
        root.configure(bg="#1E3A8A")

        # Header
        header = tk.Frame(root, bg="#1E3A8A")
        header.pack(fill="x", pady=10)
        tk.Label(header, text="SCRAPING MEMBER TELEGRAM", bg="#1E3A8A", fg="white", font=("Segoe UI", 18, "bold")).pack(side="left", expand=True)

        # Credential Frame
        cred_frame = tk.LabelFrame(root, text="Credentials (API ID / API HASH / PHONE / Device)", bg="#1E3A8A", fg="white", padx=10, pady=8)
        cred_frame.pack(fill="x", padx=10, pady=6)

        tk.Label(cred_frame, text="API ID:", bg="#1E3A8A", fg="white").grid(row=0, column=0, sticky="w")
        self.api_id_entry = tk.Entry(cred_frame, width=25, bg="#1E40AF", fg="white", insertbackground="white")
        self.api_id_entry.grid(row=0, column=1, padx=5, pady=2)

        tk.Label(cred_frame, text="API HASH:", bg="#1E3A8A", fg="white").grid(row=0, column=2, sticky="w")
        self.api_hash_entry = tk.Entry(cred_frame, width=50, bg="#1E40AF", fg="white", insertbackground="white")
        self.api_hash_entry.grid(row=0, column=3, padx=5, pady=2)

        tk.Label(cred_frame, text="PHONE:", bg="#1E3A8A", fg="white").grid(row=1, column=0, sticky="w")
        self.phone_entry = tk.Entry(cred_frame, width=25, bg="#1E40AF", fg="white", insertbackground="white")
        self.phone_entry.grid(row=1, column=1, padx=5, pady=2)

        tk.Label(cred_frame, text="Device Name:", bg="#1E3A8A", fg="white").grid(row=1, column=2, sticky="w")
        self.session_entry = tk.Entry(cred_frame, width=25, bg="#1E40AF", fg="white", insertbackground="white")
        self.session_entry.grid(row=1, column=3, padx=5, pady=2)

        # Targets
        lbl = tk.Label(root, text="Daftar Grup (satu link per baris):", bg="#1E3A8A", fg="white")
        lbl.pack(anchor="w", padx=10)
        self.target_input = tk.Text(root, height=8, width=100, bg="#1E40AF", fg="white", insertbackground="white")
        self.target_input.pack(padx=10, pady=5)

        # Buttons
        btn_frame = tk.Frame(root, bg="#1E3A8A")
        btn_frame.pack(pady=5)
        self.btn_save = tk.Button(btn_frame, text="Simpan Target", command=self.simpan_target, bg="#2563EB", fg="white")
        self.btn_save.pack(side=tk.LEFT, padx=5)
        self.btn_run = tk.Button(btn_frame, text="Mulai Scraping", command=self.mulai_scraping, bg="#2563EB", fg="white")
        self.btn_run.pack(side=tk.LEFT, padx=5)
        self.btn_clear = tk.Button(btn_frame, text="Clear", command=self.clear_target, bg="#2563EB", fg="white")
        self.btn_clear.pack(side=tk.LEFT, padx=5)
        self.btn_open_csv = tk.Button(btn_frame, text="Buka CSV", command=self.buka_csv, bg="#10B981", fg="white")
        self.btn_open_csv.pack(side=tk.LEFT, padx=5)

        # OTP area
        otp_frame = tk.Frame(root, bg="#1E3A8A")
        otp_frame.pack(pady=5, fill=tk.X)
        self.otp_lbl = tk.Label(otp_frame, text="Kode OTP:", bg="#1E3A8A", fg="white")
        self.otp_entry = tk.Entry(otp_frame, width=20, bg="#1E40AF", fg="white", insertbackground="white")
        self.otp_btn = tk.Button(otp_frame, text="Kirim OTP", command=self.submit_otp, bg="#2563EB", fg="white")
        self.otp_resend = tk.Button(otp_frame, text="Kirim Ulang OTP", command=self.resend_otp, bg="#2563EB", fg="white")
        self.otp_widgets = (otp_frame, self.otp_lbl, self.otp_entry, self.otp_btn, self.otp_resend)

        # Password area
        pwd_frame = tk.Frame(root, bg="#1E3A8A")
        pwd_frame.pack(pady=2, fill=tk.X)
        self.pwd_lbl = tk.Label(pwd_frame, text="Password 2FA:", bg="#1E3A8A", fg="white")
        self.pwd_entry = tk.Entry(pwd_frame, width=20, show="*", bg="#1E40AF", fg="white", insertbackground="white")
        self.pwd_btn = tk.Button(pwd_frame, text="Kirim Password", command=self.submit_pwd, bg="#2563EB", fg="white")
        self.pwd_widgets = (pwd_frame, self.pwd_lbl, self.pwd_entry, self.pwd_btn)

        # Progress bar & log
        self.progress = ttk.Progressbar(root, length=760, mode="determinate")
        self.progress.pack(pady=5)
        self.log_box = tk.Text(root, height=18, width=100, bg="#1E40AF", fg="white", insertbackground="white")
        self.log_box.pack(padx=10, pady=10)

        self.hide_otp()
        self.hide_pwd()

    # --- GUI Helpers ---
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

        # ambil credential
        api_id = self.api_id_entry.get().strip()
        api_hash = self.api_hash_entry.get().strip()
        phone = self.phone_entry.get().strip()
        session_name = self.session_entry.get().strip() or "Device-" + phone[-4:]  # default nama device

        if not (api_id and api_hash and phone):
            messagebox.showerror("Error", "Isi API ID, API HASH, dan PHONE di bagian credential!")
            return

        self.log("🚀 Memulai scraping dengan credential yang diberikan...")
        self.btn_run.config(state=tk.DISABLED)
        self.btn_save.config(state=tk.DISABLED)

        threading.Thread(
            target=run_scraper_thread,
            args=(api_id, api_hash, phone, session_name, self.log, self.get_gui_controls(), self.set_progress),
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

    # Open CSV
    def buka_csv(self):
        try:
            if not os.path.exists(RESULT_FILE):
                messagebox.showwarning("File tidak ada", "File result.csv belum dibuat.")
                return
            os.startfile(RESULT_FILE)
            self.log(f"📂 Membuka file: {RESULT_FILE}")
        except Exception as e:
            messagebox.showerror("Error", f"Gagal membuka CSV: {e}")

# ---------- Run GUI ----------
if __name__ == "__main__":
    root = tk.Tk()
    app = ScraperGUI(root)
    root.mainloop()
