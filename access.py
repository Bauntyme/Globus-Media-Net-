"""Separate the bot owner from the Telegram account that forwards videos."""

import hashlib
import json
import os
from dataclasses import dataclass

from nacl.public import PrivateKey, PublicKey, SealedBox

SCHEMA = """
CREATE TABLE IF NOT EXISTS gm_import_account (
    owner_id bigint PRIMARY KEY,
    admin_id bigint NOT NULL CHECK(admin_id>0 AND admin_id<>owner_id),
    sealed bytea,
    recipient text,
    paired_at timestamptz
);
CREATE TABLE IF NOT EXISTS gm_import_secondary (
    owner_id bigint PRIMARY KEY,
    admin_id bigint NOT NULL CHECK(admin_id>0 AND admin_id<>owner_id),
    sealed bytea NOT NULL,
    recipient text NOT NULL,
    paired_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS gm_import_tertiary (
    owner_id bigint PRIMARY KEY,
    admin_id bigint NOT NULL CHECK(admin_id>0 AND admin_id<>owner_id),
    sealed bytea NOT NULL,
    recipient text NOT NULL,
    paired_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS gm_admins (
    owner_id bigint NOT NULL,
    admin_id bigint NOT NULL CHECK(admin_id>0 AND admin_id<>owner_id),
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id, admin_id)
);
"""


@dataclass(frozen=True)
class Staff:
    owner: int
    admin: int | None = None
    admins: tuple[int, ...] = ()

    def editor(self, user_id):
        return user_id == self.owner or user_id == self.admin or user_id in self.admins

    def all_admins(self):
        return tuple(
            dict.fromkeys(
                uid for uid in (self.admin, *self.admins) if uid and uid != self.owner
            )
        )


def owner_id():
    # ADMIN_ID was the owner setting in the first Render release.
    return int(os.environ.get("OWNER_ID") or os.environ["ADMIN_ID"])


def _extra_admin_ids(owner):
    ids = []
    for raw in os.getenv("EXTRA_ADMIN_IDS", "").split(","):
        item = raw.strip()
        if not item:
            continue
        try:
            uid = int(item)
        except ValueError as exc:
            raise ValueError("Admin ID noto‘g‘ri.") from exc
        if uid <= 0 or uid == owner:
            raise ValueError("Owner va admin alohida hisoblar bo‘lishi kerak.")
        if uid not in ids:
            ids.append(uid)
    return ids


def load_staff(db):
    owner = owner_id()
    rows = db.read("SELECT admin_id FROM gm_import_account WHERE owner_id=%s", (owner,))
    admin = int(os.getenv("IMPORT_ADMIN_ID") or 0)
    if not rows and owner > 0 and admin > 0 and admin != owner:
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO gm_import_account(owner_id,admin_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (owner, admin),
            )
        rows = db.read(
            "SELECT admin_id FROM gm_import_account WHERE owner_id=%s", (owner,)
        )
    if rows:
        registered = rows[0]["admin_id"]
        if admin and admin != registered:
            raise ValueError("Import admini Neon bilan mos kelmadi.")
        admin = registered
    if owner <= 0 or admin == owner or admin < 0:
        raise ValueError("Owner va admin alohida hisoblar bo‘lishi kerak.")
    extra = _extra_admin_ids(owner)
    if extra:
        with db.cursor() as cur:
            for uid in extra:
                cur.execute(
                    "INSERT INTO gm_admins(owner_id,admin_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (owner, uid),
                )
    extra_rows = db.read(
        "SELECT admin_id FROM gm_admins WHERE owner_id=%s ORDER BY added_at, admin_id",
        (owner,),
    )
    admins = tuple(
        dict.fromkeys(
            r["admin_id"]
            for r in extra_rows
            if r["admin_id"] > 0 and r["admin_id"] != owner and r["admin_id"] != admin
        )
    )
    return Staff(owner, admin or None, admins)


def recipient_key():
    # Only Render has the webhook secret. Domain separation keeps the session
    # encryption key distinct. Rotation requires a new Telegram pairing.
    secret = os.getenv("IMPORT_KEY") or os.getenv("WEBHOOK_SECRET", "")
    if len(secret) < 24:
        return None
    return PrivateKey(
        hashlib.blake2b(
            secret.encode(), digest_size=32, person=b"gm-import-v1"
        ).digest()
    )


def public_key():
    key = recipient_key()
    return bytes(key.public_key).hex() if key else None


def seal_credentials(public, staff, api_id, api_hash, session):
    payload = json.dumps([staff.owner, staff.admin, api_id, api_hash, session]).encode()
    return SealedBox(PublicKey(bytes.fromhex(public))).encrypt(payload)


def ready(db, staff):
    if not staff.admin:
        return False
    if all(
        os.getenv(k, "").strip() for k in ("TG_API_ID", "TG_API_HASH", "TG_SESSION")
    ):
        return True
    recipient = public_key()
    return bool(
        recipient
        and db.read(
            "SELECT 1 FROM gm_import_account WHERE owner_id=%s AND admin_id=%s AND recipient=%s AND sealed IS NOT NULL",
            (staff.owner, staff.admin, recipient),
        )
    )


def secondary(db, staff):
    rows = db.read(
        "SELECT admin_id FROM gm_import_secondary WHERE owner_id=%s", (staff.owner,)
    )
    if rows and rows[0]["admin_id"] != staff.admin:
        return Staff(staff.owner, rows[0]["admin_id"])
    return None


def tertiary(db, staff):
    rows = db.read(
        "SELECT admin_id FROM gm_import_tertiary WHERE owner_id=%s", (staff.owner,)
    )
    if not rows:
        return None
    uid = rows[0]["admin_id"]
    other = secondary(db, staff)
    if uid in (staff.owner, staff.admin) or (other and uid == other.admin):
        return None
    return Staff(staff.owner, uid)


def credentials(db, staff, *, second=False, third=False):
    if second and third:
        raise ValueError("Faqat bitta qo‘shimcha hisob tanlanadi.")
    if not staff.admin:
        raise ValueError("Import uchun alohida admin kerak.")
    if (
        not second
        and not third
        and all(
            os.getenv(k, "").strip() for k in ("TG_API_ID", "TG_API_HASH", "TG_SESSION")
        )
    ):
        return (
            int(os.environ["TG_API_ID"]),
            os.environ["TG_API_HASH"].strip(),
            os.environ["TG_SESSION"].strip(),
        )
    key = recipient_key()
    if not key:
        raise ValueError("Import kaliti yo‘q.")
    table = (
        "gm_import_tertiary"
        if third
        else "gm_import_secondary"
        if second
        else "gm_import_account"
    )
    rows = db.read(
        f"SELECT sealed FROM {table} WHERE owner_id=%s AND admin_id=%s AND recipient=%s AND sealed IS NOT NULL",
        (staff.owner, staff.admin, public_key()),
    )
    if not rows:
        raise ValueError("Telegram ulanishi kerak.")
    owner, admin, api_id, api_hash, session = json.loads(
        SealedBox(key).decrypt(bytes(rows[0]["sealed"]))
    )
    if (owner, admin) != (staff.owner, staff.admin):
        raise ValueError("Admin mos emas.")
    return int(api_id), api_hash, session
