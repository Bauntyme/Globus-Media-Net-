import asyncio
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qsl

from aiohttp import web

from access import Staff, owner_id, public_key, tertiary
from bot import deliver, dispatch, parts, run
from broadcast import deliver_one
from catalog import GENRE_NAMES, ROOT, Store, valid_code
from direct_state import direct_status
from genres import update_top
from import_notice import import_state
from import_queue import ImportQueue, embedded
from sync_catalog import enrich, refresh_episodes
from telegram_api import Telegram, configure


def telegram_user(payload, token, now=None):
    try:
        if not isinstance(payload, str) or len(payload) > 8192:
            return None
        pairs = parse_qsl(
            payload, keep_blank_values=True, strict_parsing=True, max_num_fields=40
        )
        fields = dict(pairs)
        if len(pairs) != len(fields):
            return None
        signature = fields.pop("hash")
        check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        age = (time.time() if now is None else now) - int(fields["auth_date"])
        user = json.loads(fields["user"])["id"]
        if -30 <= age <= 3600 and type(user) is int and user > 0:
            return user
    except (ValueError, KeyError, TypeError):
        pass


def public(film, detail=False):
    data = {
        k: film[k]
        for k in ("code", "title", "poster", "banner", "ready", "parts", "holiday")
    }
    info = film["info"]
    facts = info.get("facts") or info.get("caption_facts", {})
    data.update(
        best=film.get("best"),
        rank=film.get("rank"),
        year=facts.get("Yili", ""),
        badges=info.get("badges", []),
    )
    if not detail:
        data.update(
            genre=(info.get("genres") or [""])[0],
            age=info.get("age", ""),
            duration=facts.get("Davomiyligi", ""),
            synopsis=info.get("about", "")[:250]
            if film.get("section") == "featured"
            else "",
        )
    if detail:
        versions = [
            [ep, q]
            for ep, q in film["versions"]
            if film.get("_media", {}).get((ep, q), {}).get("kind", "video") == "video"
        ]
        data.update(
            ready=bool(versions),
            has_metadata_source=bool(film["source"]),
            info=info,
            numbers=parts(film),
            versions=versions,
        )
    return data


@web.middleware
async def headers(req, handler):
    try:
        response = await handler(req)
    except web.HTTPException as exc:
        response = web.Response(status=exc.status, text=exc.reason)
    except Exception as exc:  # noqa: BLE001 - never expose credentials in HTTP errors
        print("So‘rov xatosi", type(exc).__name__, flush=True)
        response = web.json_response({"error": "Xizmat vaqtincha band."}, status=503)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; img-src 'self' https: data:; "
        "style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; object-src 'none'"
    )
    return response


def application(db, api, token, webhook_secret=None):
    app = web.Application(
        middlewares=[headers], client_max_size=512 * 1024 if webhook_secret else 12288
    )
    cache = {}
    pending = {}
    by_user = {}
    inflight = set()
    sem = asyncio.Semaphore(2)

    async def cached(key, loader, seconds=45):
        now = time.monotonic()
        if key in cache and cache[key][0] > now:
            return cache[key][1]
        if key not in pending:
            pending[key] = asyncio.create_task(asyncio.to_thread(loader))
        try:
            result = await asyncio.shield(pending[key])
            if len(cache) >= 500:
                cache.pop(next(iter(cache)))
            cache[key] = (now + seconds, result)
            return result
        finally:
            pending.pop(key, None)

    async def listing(req):
        tab = req.query.get("tab", "all")
        genre = req.query.get("genre", "")
        if genre and genre not in GENRE_NAMES:
            raise web.HTTPBadRequest()
        start = req.query.get("offset", "0")
        if tab not in (
            "winter",
            "series",
            "ready",
            "movies",
            "all",
            "featured",
            "popular",
        ) or not valid_code(start):
            raise web.HTTPBadRequest()
        start = min(int(start), 100000)
        q = req.query.get("q", "").strip()[:100]
        count = 24
        rows = await cached(
            (tab, q, start, genre, db.revision),
            lambda: db.list(tab, q, start, count + 1, genre),
            25,
        )
        return web.json_response(
            {"items": [public(f) for f in rows[:count]], "more": len(rows) > count}
        )

    async def home(req):
        result = await cached(("home", db.revision), db.home, 25)
        data = {k: [public(f) for f in films] for k, films in result.items()}
        ready = result["ready"]
        data["total"] = ready[0].get("total", len(ready)) if ready else 0
        return web.json_response(data)

    async def movie(req):
        code = req.match_info["code"]
        if not valid_code(code):
            raise web.HTTPNotFound()
        film = await asyncio.to_thread(db.get, code)
        if not film or not film["versions"]:
            raise web.HTTPNotFound()
        if (
            req.query.get("info") == "1"
            and film["source"]
            and "facts" not in film["info"]
        ):
            async with sem:
                full = await cached(
                    ("info", film["code"]), lambda: enrich(db, dict(film)), 60
                )
                film = dict(
                    film, info=full["info"], title=full["title"], poster=full["poster"]
                )
        return web.json_response(public(film, True))

    async def send(req):
        if req.content_type != "application/json":
            raise web.HTTPBadRequest()
        try:
            data = await req.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        uid = telegram_user(data.get("auth"), token)
        if not uid:
            raise web.HTTPUnauthorized()
        code, ep, q = data.get("code"), data.get("part"), data.get("q")
        if (
            not valid_code(code)
            or type(ep) != int
            or type(q) != int
            or not 1 <= ep <= 99999
            or not 0 <= q <= 2160
        ):
            raise web.HTTPBadRequest()
        now = time.monotonic()
        if uid in inflight or now - by_user.get(uid, -10) < 1.2:
            raise web.HTTPTooManyRequests()
        if len(by_user) > 2000:
            for key in list(by_user):
                if now - by_user[key] > 60:
                    by_user.pop(key)
        inflight.add(uid)
        by_user[uid] = now
        try:
            f = await asyncio.to_thread(db.get, code)
            if not f or not await asyncio.to_thread(deliver, db, api, uid, f, ep, q):
                raise web.HTTPNotFound()
            return web.json_response({"ok": True})
        finally:
            inflight.discard(uid)

    async def static(req):
        return web.FileResponse(
            ROOT / "web" / (req.path.lstrip("/") or "index.html"),
            headers={"Cache-Control": "no-cache"},
        )

    async def local_poster(req):
        name = req.match_info["name"]
        if not re.fullmatch(r"[0-9]{1,12}\.(?:jpg|jpeg|png|webp)", name):
            raise web.HTTPNotFound()
        path = ROOT / "web" / "posters" / name
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(
            path, headers={"Cache-Control": "public, max-age=86400"}
        )

    async def health(req):
        result = web.json_response({"status": "ok"})
        revision = os.getenv("RENDER_GIT_COMMIT", "")
        if re.fullmatch("[0-9a-f]{40,64}", revision):
            result.headers["X-Revision"] = revision[:12]
        return result

    if webhook_secret:
        processed = set()
        staff = db.staff if isinstance(db.staff, Staff) else Staff(owner_id())

        async def pairing_key(req):
            recipient = public_key()
            if not recipient:
                raise web.HTTPServiceUnavailable()
            return web.json_response(
                {"public_key": recipient}, headers={"Cache-Control": "no-store"}
            )

        app.router.add_get("/api/pair-key", pairing_key)

        async def receive(req):
            secret = req.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(secret.encode(), webhook_secret.encode()):
                raise web.HTTPForbidden()
            update = await req.json()
            update_id = update["update_id"]
            if update_id not in processed:
                await asyncio.to_thread(dispatch, db, update, staff, api)
                if len(processed) > 2000:
                    processed.clear()
                processed.add(update_id)
            return web.Response(text="ok")

        app.router.add_post("/telegram", receive)

    for path in [
        "/",
        "/app.js",
        "/music.js",
        "/style.css",
        "/manrope.woff2",
        "/font-license.txt",
    ]:
        app.router.add_get(path, static)
    app.router.add_get("/posters/{name}", local_poster)
    app.router.add_get("/health", health)
    app.router.add_get("/api/list", listing)
    app.router.add_get("/api/home", home)
    app.router.add_get("/api/film/{code}", movie)
    app.router.add_post("/api/send", send)
    return app


async def tunnel(port):
    exe = ROOT / ".tools" / "cloudflared.exe"
    process = await asyncio.create_subprocess_exec(
        str(exe),
        "tunnel",
        "--no-autoupdate",
        "--protocol",
        "http2",
        "--url",
        f"http://127.0.0.1:{port}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        while line := await asyncio.wait_for(process.stdout.readline(), timeout=40):
            match = re.search(rb"https://[-a-z0-9]+\.trycloudflare\.com", line)
            if match:
                url = match[0].decode()
                print("Mini App", url, flush=True)
                os.environ["WEBAPP_URL"] = url
                return process
            if b"ERR" in line:
                print(line.decode(errors="ignore")[:200])
    except TimeoutError:
        if process.returncode is None:
            process.terminate()
    raise RuntimeError("HTTPS tunnel ochilmadi.")


async def distribute(db, api, wake):
    while True:
        wake.clear()
        try:
            delay = await asyncio.to_thread(deliver_one, db, api, db.staff.owner)
            if delay is None:
                await wake.wait()
            else:
                await asyncio.sleep(delay)
        except Exception as error:  # noqa: BLE001 - isolate delivery failures
            print("Tarqatish xatosi", type(error).__name__, flush=True)
            await asyncio.sleep(10)


async def supervise_import(db, api, wake=None):
    """Run the importer within the existing Render Web Service, only on admin start."""
    queue = ImportQueue(db)
    while True:
        process = None
        try:
            if wake:
                wake.clear()
            state = await asyncio.to_thread(import_state, db, api)
            delay = state.get("tick") or (state["delay"] if state["enabled"] else 0)
            if delay and not (
                state["enabled"]
                and state.get("notice_kind") in ("source", "silent", "estimate")
            ):
                await asyncio.sleep(delay)
                continue
            if state["enabled"]:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-u",
                    str(ROOT / "import_worker.py"),
                    env={
                        **os.environ,
                        "IMPORT_CODES": os.getenv("IMPORT_CODES") or "all",
                        "IMPORT_EMBEDDED": "1",
                    },
                    stdin=asyncio.subprocess.DEVNULL,
                )
                if await process.wait():
                    await asyncio.to_thread(queue.failed)
                else:
                    continue
            elif wake:
                await wake.wait()
                continue
        except Exception as error:  # noqa: BLE001 - keep the web service independent
            print("Import xatosi", type(error).__name__, flush=True)
        finally:
            if process and process.returncode is None:
                process.terminate()
                await process.wait()
        await asyncio.sleep(10)


async def supervise_direct(db, wake=None):
    """Run the isolated 3rd-account kinolar.tv uploader independently of @Zakirovs_ai."""
    while True:
        process = None
        try:
            if wake:
                wake.clear()
            stats = await asyncio.to_thread(direct_status, db)
            third = await asyncio.to_thread(tertiary, db, db.staff)
            if stats["enabled"] and third:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-u",
                    str(ROOT / "kinolar_worker.py"),
                    stdin=asyncio.subprocess.DEVNULL,
                )
                await process.wait()
                wait_for_sec = 600
            else:
                if wake:
                    await wake.wait()
                    continue
                wait_for_sec = 60
        except Exception as error:  # noqa: BLE001 - isolate 3rd uploader failures
            print("Kinolar.tv xatosi", type(error).__name__, flush=True)
            wait_for_sec = 60
        finally:
            if process and process.returncode is None:
                process.terminate()
                await process.wait()
        if wake:
            try:
                await asyncio.wait_for(wake.wait(), timeout=wait_for_sec)
            except TimeoutError:
                pass
        else:
            await asyncio.sleep(wait_for_sec)


async def serve():
    db = Store()
    token = os.environ["BOT_TOKEN"]
    api = Telegram(token)
    port = int(os.getenv("PORT", "8765"))
    url = os.getenv("WEBAPP_URL") or os.getenv("RENDER_EXTERNAL_URL")
    hook = os.getenv("WEBHOOK_SECRET") if url else None
    runner = web.AppRunner(application(db, api, token, hook), access_log=None)
    await runner.setup()
    await web.TCPSite(
        runner, "0.0.0.0" if os.getenv("RENDER") else "127.0.0.1", port
    ).start()
    print("HTTP tayyor", port, flush=True)
    if os.getenv("LOCAL_PREVIEW") == "1":
        await asyncio.Event().wait()

    async def refresh_top():
        while True:
            try:
                await asyncio.to_thread(update_top, db)
            except Exception as exc:  # noqa: BLE001 - keep serving after a failed chart refresh
                print("TOP 10 yangilanmadi", type(exc).__name__, flush=True)
            try:
                added = await asyncio.to_thread(refresh_episodes, db)
                if added:
                    print("Yangi qismlar", added, flush=True)
            except Exception as exc:  # noqa: BLE001 - keep the previous catalog available
                print("Qismlar yangilanmadi", type(exc).__name__, flush=True)
            await asyncio.sleep(3600)

    chart_task = asyncio.create_task(refresh_top())
    loop = asyncio.get_running_loop()
    cast_event = asyncio.Event()
    import_event = asyncio.Event()
    direct_event = asyncio.Event()
    db.wake_broadcast = lambda: loop.call_soon_threadsafe(cast_event.set)
    db.wake_import = lambda: loop.call_soon_threadsafe(import_event.set)
    db.wake_direct = lambda: loop.call_soon_threadsafe(direct_event.set)
    cast_task = asyncio.create_task(distribute(db, api, cast_event))
    worker = None
    direct_worker = None
    process = None
    if url:
        os.environ["WEBAPP_URL"] = url
        if hook:
            await asyncio.to_thread(configure, api)
            await asyncio.to_thread(
                api,
                "setWebhook",
                url=url.rstrip("/") + "/telegram",
                secret_token=hook,
                max_connections=4,
                allowed_updates=["message", "callback_query"],
            )
            if embedded():
                worker = asyncio.create_task(supervise_import(db, api, import_event))
                direct_worker = asyncio.create_task(supervise_direct(db, direct_event))
            try:
                await asyncio.Event().wait()
            finally:
                chart_task.cancel()
                cast_task.cancel()
                for task in (worker, direct_worker):
                    if task:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                await runner.cleanup()
            return
    else:
        process = await tunnel(port)
    loop = asyncio.get_running_loop()
    work = loop.run_in_executor(ThreadPoolExecutor(max_workers=1), run, db, api)
    if embedded():
        worker = asyncio.create_task(supervise_import(db, api, import_event))
        direct_worker = asyncio.create_task(supervise_direct(db, direct_event))
    try:
        if process:
            while not work.done():
                try:
                    line = await asyncio.wait_for(process.stdout.readline(), 5)
                except TimeoutError:
                    continue
                if not line:
                    await asyncio.sleep(3)
                    process = await tunnel(port)
                    await asyncio.to_thread(
                        api,
                        "setChatMenuButton",
                        menu_button={
                            "type": "web_app",
                            "text": "Kinolar",
                            "web_app": {"url": os.environ["WEBAPP_URL"]},
                        },
                    )
        await work
    finally:
        chart_task.cancel()
        cast_task.cancel()
        for task in (worker, direct_worker):
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        if process and process.returncode is None:
            process.terminate()
        await runner.cleanup()


def main():
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
