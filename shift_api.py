"""Authenticated shift events from the Chrome extension."""
import asyncio
import hashlib
import logging
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web

MOSCOW = ZoneInfo("Europe/Moscow")
TRANSITIONS = {
    "start": ("off", "working", "Вышел в смену"),
    "break": ("working", "paused", "Ушёл на перерыв"),
    "return": ("paused", "working", "Вернулся с перерыва"),
    "finish": ("working", "off", "Закрыл смену"),
}
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class ShiftService:
    def __init__(self, path, send_message):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.send_message = send_message
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS operators (
                    id INTEGER PRIMARY KEY,
                    admin INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    team TEXT NOT NULL,
                    invitation TEXT UNIQUE,
                    expires REAL,
                    credential TEXT UNIQUE,
                    status TEXT NOT NULL DEFAULT 'off',
                    UNIQUE (admin, name, team)
                );
                CREATE TABLE IF NOT EXISTS shift_events (
                    id TEXT PRIMARY KEY,
                    operator INTEGER NOT NULL REFERENCES operators(id),
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    admin INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0
                );
            """)

    def issue_code(self, admin, name, team):
        code = secrets.token_urlsafe(32)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO operators (admin, name, team, invitation, expires)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(admin, name, team) DO UPDATE SET invitation=excluded.invitation,
                  expires=excluded.expires, credential=NULL
            """, (admin, name, team, digest(code), datetime.now().timestamp() + 86400))
        return code

    async def activate(self, request):
        body = await read_object(request)
        code, credential = body.get("code"), body.get("credential")
        if not all(isinstance(value, str) and TOKEN.fullmatch(value) for value in (code, credential)):
            raise web.HTTPBadRequest(text="Проверьте код подключения.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id, credential FROM operators WHERE invitation=? AND expires>?",
                (digest(code), datetime.now().timestamp()),
            ).fetchone()
            key = digest(credential)
            if not row or row[1] not in (None, key):
                raise web.HTTPUnauthorized(text="Код недействителен или уже использован.")
            db.execute("UPDATE operators SET credential=? WHERE id=?", (key, row[0]))
        return web.json_response({"connected": True})

    def operator(self, request, db):
        auth = request.headers.get("Authorization", "")
        credential = auth.removeprefix("Bearer ")
        if auth == credential or not TOKEN.fullmatch(credential):
            raise web.HTTPUnauthorized(text="Подключите расширение по коду.")
        row = db.execute(
            "SELECT id, admin, name, team, status FROM operators WHERE credential=?",
            (digest(credential),),
        ).fetchone()
        if row is None:
            raise web.HTTPUnauthorized(text="Код доступа заменён. Подключитесь заново.")
        return row

    async def status(self, request):
        with closing(sqlite3.connect(self.path)) as db:
            _, _, name, team, status = self.operator(request, db)
        return web.json_response({"name": name, "team": team, "status": status})

    async def event(self, request):
        body = await read_object(request)
        event_id, action = body.get("id"), body.get("action")
        if (not isinstance(event_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", event_id)
                or not isinstance(action, str) or action not in TRANSITIONS):
            raise web.HTTPBadRequest(text="Неизвестная отметка.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            operator, admin, name, team, status = self.operator(request, db)
            existing = db.execute(
                "SELECT operator, action FROM shift_events WHERE id=?", (event_id,),
            ).fetchone()
            if existing:
                if existing != (operator, action):
                    raise web.HTTPConflict(text="Отметка уже используется.")
                return web.json_response({"status": status})
            required, next_status, label = TRANSITIONS[action]
            if status != required:
                raise web.HTTPConflict(text="Статус изменился. Проверьте доступные кнопки.")
            now = datetime.now(MOSCOW)
            message = f"{now:%d.%m %H:%M} МСК · {name} · группа {team}\n{label}"
            db.execute("UPDATE operators SET status=? WHERE id=?", (next_status, operator))
            db.execute("""
                INSERT INTO shift_events (id, operator, action, status, timestamp, admin, message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (event_id, operator, action, next_status, now.isoformat(), admin, message))
        return web.json_response({"status": next_status})

    async def deliver(self):
        while True:
            with closing(sqlite3.connect(self.path)) as db:
                pending = db.execute(
                    "SELECT id, admin, message FROM shift_events WHERE delivered=0 ORDER BY rowid LIMIT 20"
                ).fetchall()
            for event_id, admin, message in pending:
                try:
                    await self.send_message(admin, message)
                except Exception:
                    logging.exception("Could not deliver a shift notification")
                else:
                    with closing(sqlite3.connect(self.path)) as db, db:
                        db.execute("UPDATE shift_events SET delivered=1 WHERE id=?", (event_id,))
            await asyncio.sleep(3 if not pending else 1)

    def application(self):
        app = web.Application(client_max_size=2048)
        app.router.add_post("/shift/activate", self.activate)
        app.router.add_get("/shift/status", self.status)
        app.router.add_post("/shift/event", self.event)
        return app


async def read_object(request):
    try:
        body = await request.json()
    except ValueError as exc:
        raise web.HTTPBadRequest(text="Некорректный запрос.") from exc
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Некорректный запрос.")
    return body
