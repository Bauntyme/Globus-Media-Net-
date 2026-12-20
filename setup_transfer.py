"""Interactive local sign-in. Do not run in a remote build or bot process."""

import os
import sys
from getpass import getpass
from pathlib import Path

from dotenv import load_dotenv
from telethon.sessions import StringSession
from telethon.sync import TelegramClient


def main():
    if not sys.stdin.isatty() or os.getenv("RENDER"):
        raise SystemExit("O‘z kompyuteringizdagi terminalda ishga tushiring.")
    load_dotenv(Path(__file__).with_name(".env"), interpolate=False)
    folder = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "GlobusMedia"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "tg-session.txt"
    if path.exists():
        raise SystemExit(f"Avvalgi sessiya fayli bor. Uni himoyalang. {path}")
    admin = int(os.getenv("ADMIN_ID") or input("Admin ID: "))
    api_id = int(os.getenv("TG_API_ID") or input("Telegram API ID: "))
    api_hash = os.getenv("TG_API_HASH") or getpass("Telegram API hash: ")
    client = TelegramClient(
        StringSession(), api_id, api_hash, device_model="Globus Media Import"
    )
    try:
        client.start(code_callback=lambda: getpass("Telegram tasdiqlash kodi: "))
        if client.get_me().id != admin:
            client.log_out()
            raise SystemExit("Hisob admin ID bilan mos kelmadi.")
        with path.open("x", encoding="utf-8") as file:
            path.chmod(0o600)
            file.write(client.session.save())
        print(f"Maxfiy TG_SESSION fayli — {path}")
        print(
            "Qiymatni faqat o‘zingiz boshqaradigan Render Web Service ichidagi TG_SESSION maydoniga kiriting."
        )
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
