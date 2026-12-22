"""Local one-time Telegram QR pairing. No plaintext session is written to disk."""

import asyncio
import logging
import os
import re
import sys
import tkinter as tk
from tkinter import simpledialog

import qrcode
import requests
from PIL import ImageTk
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

from access import Staff, seal_credentials, secondary, tertiary
from catalog import Store


class PairError(Exception):
    pass


def service_key():
    url = os.environ["PAIR_SERVICE_URL"].rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9.-]+", url):
        raise PairError("Render xizmatining HTTPS manzilini tekshiring.")
    response = requests.get(
        url + "/api/pair-key", timeout=(8, 90), allow_redirects=False
    )
    if response.status_code != 200:
        raise PairError(
            "Render ulanishga tayyor emas. Deploy va WEBHOOK_SECRET ni tekshiring."
        )
    key = response.json()["public_key"]
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise PairError("Render kaliti aniqlanmadi.")
    return key


def save(db, recipient, sealed, second=None, third=None):
    with db.cursor() as cur:
        if third:
            cur.execute("SELECT enabled FROM gm_direct_control WHERE id=1 FOR UPDATE")
            row = cur.fetchone()
            if row and row["enabled"]:
                raise PairError("Avval 3-hisob (kinolar.tv) yuklashini to‘xtating.")
            other = secondary(db, db.staff)
            if third.owner != db.staff.owner or third.admin in (
                db.staff.admin,
                db.staff.owner,
                other.admin if other else None,
            ):
                raise PairError("Uchinchi hisob 1 va 2-hisoblardan boshqa bo‘lishi kerak.")
            cur.execute(
                """INSERT INTO gm_import_tertiary(owner_id,admin_id,sealed,recipient)
                VALUES(%s,%s,%s,%s) ON CONFLICT (owner_id) DO UPDATE
                SET admin_id=excluded.admin_id, sealed=excluded.sealed,
                    recipient=excluded.recipient, paired_at=now()
                RETURNING owner_id""",
                (third.owner, third.admin, sealed, recipient),
            )
            if not cur.fetchone():
                raise PairError("Uchinchi hisob saqlanmadi.")
            return
        cur.execute("SELECT enabled FROM gm_import_control WHERE id=1 FOR UPDATE")
        if cur.fetchone()["enabled"]:
            raise PairError("Avval importni to‘xtating.")
        if second:
            if second.owner != db.staff.owner or second.admin in (
                db.staff.admin,
                db.staff.owner,
            ):
                raise PairError("Ikkinchi hisob boshqa bo‘lishi kerak.")
            cur.execute(
                """INSERT INTO gm_import_secondary(owner_id,admin_id,sealed,recipient)
                VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING owner_id""",
                (second.owner, second.admin, sealed, recipient),
            )
            if not cur.fetchone():
                raise PairError("Ikkinchi hisob allaqachon ulangan.")
            return
        cur.execute(
            """UPDATE gm_import_account SET sealed=%s,recipient=%s,paired_at=now()
                     WHERE owner_id=%s AND admin_id=%s AND sealed IS NULL
                     AND NOT EXISTS(SELECT 1 FROM gm_import_control WHERE enabled)
                     RETURNING owner_id""",
            (sealed, recipient, db.staff.owner, db.staff.admin),
        )
        if not cur.fetchone():
            raise PairError(
                "Ulanish mavjud yoki import faol. Owner panelidan holatni tekshiring."
            )


class Pairing:
    def __init__(self, second=False, third=False):
        self.second = second
        self.third = third
        self.root = tk.Tk()
        self.root.title("Globus Media • Telegram admin")
        self.root.configure(bg="#101116")
        self.root.resizable(False, False)
        self.running = True
        self.root.protocol("WM_DELETE_WINDOW", self.stop)
        self.label("Globus Media", 18, "#ffcf48")
        if third:
            raw = os.environ.get("IMPORT_THIRD_ID", "").strip()
            if not raw:
                raw = simpledialog.askstring(
                    "3-hisob ID",
                    "3-hisob (kinolar.tv) Telegram ID raqami:",
                    parent=self.root,
                )
            self.account = int((raw or "0").strip())
            title = f"3-hisob (kinolar.tv) · {self.account}"
        elif second:
            self.account = int(os.environ["IMPORT_SECOND_ID"])
            title = f"2-import hisobi · {self.account}"
        else:
            self.account = int(os.environ["IMPORT_ADMIN_ID"])
            title = f"Telegram admin · {self.account}"
        self.label(title, 12)
        self.label(
            "Telefonda shu akkauntni tanlang. Sozlamalar → Qurilmalar → Kompyuterni ulash orqali QR kodni skanerlang.",
            10,
        )
        self.qr = tk.Label(self.root, bg="#101116", borderwidth=0)
        self.qr.pack(pady=6)
        self.status = self.label("Render bilan bog‘lanmoqda…", 11, "#ffcf48")
        self.label(
            "Tasdiqlash Globus Media’ga Telegram hisobingizga kirish imkonini beradi. Sessiya shifrlanib Neon’da saqlanadi. Uni Render’dagi bot ishlatadi. QR kodni hech kimga yubormang.",
            10,
            "#bac0ce",
        )
        self.close = tk.Button(
            self.root,
            text="Yopish",
            font=("Segoe UI", 11),
            command=self.stop,
            bg="#ffcf48",
            fg="#15161a",
            relief="flat",
            padx=22,
            pady=4,
        )
        self.close.pack(pady=15)
        self.root.update()
        self.root.lift()

    def label(self, txt, size, color="white"):
        label = tk.Label(
            self.root,
            text=txt,
            font=("Segoe UI", size),
            fg=color,
            bg="#101116",
            wraplength=430,
            justify="center",
        )
        label.pack(padx=20, pady=5)
        return label

    def stop(self):
        self.running = False

    def display(self, login):
        qr = qrcode.QRCode(box_size=6, border=4)
        qr.add_data(login.url)
        self.picture = ImageTk.PhotoImage(qr.make_image().convert("RGB"))
        self.qr.configure(image=self.picture)
        self.status.configure(text="Telefondan tasdiqlang. QR avtomatik yangilanadi.")

    async def authorize(self, client):
        for _ in range(24):
            login = await client.qr_login()
            self.display(login)
            try:
                return await login.wait()
            except TimeoutError:
                continue
            except errors.SessionPasswordNeededError:
                self.qr.configure(image="")
                for _ in range(3):
                    password = simpledialog.askstring(
                        "Telegram",
                        "Ikki bosqichli himoya paroli",
                        show="*",
                        parent=self.root,
                    )
                    if not password:
                        raise PairError("Ulanish bekor qilindi.")
                    try:
                        return await client.sign_in(password=password)
                    except errors.PasswordHashInvalidError:
                        self.status.configure(text="Parol mos kelmadi.")
                    finally:
                        del password
                raise PairError("Ikki bosqichli himoya paroli mos kelmadi.")
        raise PairError("Vaqt tugadi. ImportSetup.cmd ni qayta oching.")

    async def pair(self):
        recipient = await asyncio.to_thread(service_key)
        db = await asyncio.to_thread(Store)
        api_id = int(os.environ["TG_API_ID"])
        api_hash = os.environ["TG_API_HASH"]
        admin = self.account
        if admin <= 0 or admin == db.staff.owner:
            raise PairError("Import hisobini tekshiring.")
        if self.third:
            if (
                await asyncio.to_thread(
                    db.read, "SELECT enabled FROM gm_direct_control WHERE id=1"
                )
            )[0]["enabled"]:
                raise PairError("Avval 3-hisob (kinolar.tv) yuklashini to‘xtating.")
            other = await asyncio.to_thread(secondary, db, db.staff)
            if admin == db.staff.admin or (other and admin == other.admin):
                raise PairError("Uchinchi hisob 1 va 2-hisoblardan boshqa bo‘lishi kerak.")
            if await asyncio.to_thread(tertiary, db, db.staff):
                raise PairError("Uchinchi hisob allaqachon ulangan.")
        else:
            if (
                await asyncio.to_thread(
                    db.read, "SELECT enabled FROM gm_import_control WHERE id=1"
                )
            )[0]["enabled"]:
                raise PairError("Avval importni to‘xtating.")
            if self.second:
                if admin == db.staff.admin:
                    raise PairError("Boshqa Telegram hisobini tanlang.")
                if await asyncio.to_thread(secondary, db, db.staff):
                    raise PairError("Ikkinchi hisob allaqachon ulangan.")
            elif admin != db.staff.admin:
                raise PairError("Admin ID mos kelmadi.")
            elif await asyncio.to_thread(
                db.read,
                "SELECT 1 FROM gm_import_account WHERE owner_id=%s AND admin_id=%s AND sealed IS NOT NULL",
                (db.staff.owner, admin),
            ):
                raise PairError("Admin allaqachon ulangan.")
        account = Staff(db.staff.owner, admin)
        self.status.configure(text="Telegram bilan bog‘lanmoqda…")
        client = TelegramClient(
            StringSession(),
            api_id,
            api_hash,
            device_model="Globus Media Import 3"
            if self.third
            else "Globus Media Import 2"
            if self.second
            else "Globus Media Import",
            connection_retries=2,
            flood_sleep_threshold=0,
        )
        authorized = False
        saved = False
        try:
            await client.connect()
            me = await self.authorize(client)
            authorized = True
            self.qr.configure(image="")
            if not me or me.id != admin or me.bot:
                raise PairError(
                    "Boshqa hisob tanlandi. Ulanish bekor qilindi. Admin bilan qayta oching."
                )
            self.status.configure(text="Admin tasdiqlandi. Sessiya shifrlanmoqda…")
            sealed = seal_credentials(
                recipient, account, api_id, api_hash, client.session.save()
            )
            # Do not interrupt a committed pairing with a simultaneous window close.
            self.root.protocol("WM_DELETE_WINDOW", lambda: None)
            self.close.configure(state="disabled")
            await asyncio.to_thread(
                save,
                db,
                recipient,
                sealed,
                account if self.second else None,
                account if self.third else None,
            )
            saved = True
        finally:
            self.root.protocol("WM_DELETE_WINDOW", self.stop)
            self.close.configure(state="normal")
            if authorized and not saved:
                await client.log_out()
            await client.disconnect()
            db.pool.closeall()
        if self.third:
            return "3-hisob ulandi! Owner Telegram’da /direct → Boshlash tugmasini bossin."
        return "Hisob ulandi! Owner Telegram’da /owner → Avto yuklash → Boshlash tugmasini bossin."

    async def run(self):
        task = asyncio.create_task(self.pair())
        try:
            while self.running and not task.done():
                self.root.update()
                await asyncio.sleep(0.05)
            if not self.running:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                return
            try:
                message = task.result()
            except PairError as exc:
                message = str(exc)
            except errors.FloodWaitError as exc:
                message = f"Telegram cheklovi. {exc.seconds} soniyadan so‘ng qayta urinib ko‘ring."
            except Exception as exc:  # noqa: BLE001 - do not disclose login details
                message = (
                    "Ulanish amalga oshmadi. Internet va sozlamalarni tekshiring. "
                    + type(exc).__name__
                )
            self.qr.configure(image="")
            self.status.configure(text=message)
            while self.running:
                self.root.update()
                await asyncio.sleep(0.12)
        finally:
            self.root.destroy()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    if os.getenv("RENDER"):
        raise SystemExit("Ulash dasturini kompyuterda ishga tushiring.")
    try:
        third = "--third" in sys.argv
        second = "--second" in sys.argv and not third
        asyncio.run(Pairing(second=second, third=third).run())
    except Exception as error:  # noqa: BLE001 - do not disclose login details
        raise SystemExit(
            "Ulanish oynasini ochib bo‘lmadi. " + type(error).__name__
        ) from None
