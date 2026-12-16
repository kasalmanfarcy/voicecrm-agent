import asyncio
import logging
import time
from contextlib import asynccontextmanager, suppress
from secrets import token_urlsafe

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from playwright.async_api import async_playwright, Error
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.browser.contacts import Contact, open_form, fill, DEMO
from app.config import ROOT
from app.agent import Conversation

sessions = {}
GRACE = 120
LIMIT = 4
log = logging.getLogger("uvicorn.error")


class Session:
    def __init__(self):
        self.context = self.page = self.job = self.expiry = None
        self.pending = []
        self.available = asyncio.Lock()
        self.events = []
        self.status = "Ready"
        self.chat = Conversation()

    @property
    def status(self):
        return self._status

    @status.setter
    def status(self, value):
        self._status = value
        if value not in {"Listening", "Understanding request", "Ready"}:
            self.record(value)

    def record(self, label):
        self.events = (self.events + [{"time": round(time.time()*1000), "label": label}])[-20:]

    async def open_browser(self):
        self.status = "Opening EspoCRM"
        if self.context:
            await self.context.close()
        self.context = await app.state.browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = await self.context.new_page()
        self.page.set_default_timeout(120000)
        def navigated(frame):
            if frame == self.page.main_frame and frame.url.partition("#")[2] == "Contact":
                self.record("Contacts selected")
        self.page.on("framenavigated", navigated)
        await open_form(self.page)
        self.record("Contact form opened")

    async def prepare(self):
        try:
            await self.open_browser()
            self.status = "Checking draft"
            draft = Contact.synthetic()
            await fill(self.page, draft)
            self.chat.fields = vars(draft).copy()
            self.chat.draft = draft
            self.chat.say("Example draft prepared. Edit it here or choose Review to check it before saving.")
            self.status = "Draft verified · Unsaved"
        except Exception:
            log.exception("Draft preparation failed")
            self.status = "Could not prepare draft · Retry"

    async def process_turns(self):
        while self.pending:
            text = self.pending.pop(0)
            if text.lower().strip(" .!?") in {"resume", "continue", "review", "yes", "yes please"} and self.chat.draft:
                self.chat.history.append(("You", text))
                await self.chat.review(self)
            else:
                await self.chat.respond(text, self)

    async def pause(self):
        self.pending.clear()
        self.chat.ticket = None
        if self.chat.locked:
            return
        if self.job and not self.job.done():
            self.job.cancel()
            with suppress(asyncio.CancelledError):
                await self.job
            if self.chat.history and self.chat.history[-1][0] == "You":
                self.chat.say("I paused this request. Check the draft before continuing.")
            self.status = "Paused"

    async def close(self):
        await self.pause()
        if self.chat.locked and self.job:
            await self.job
        if self.context:
            await self.context.close()


async def expire(key, session):
    await asyncio.sleep(GRACE)
    if sessions.get(key) is session and not session.available.locked():
        sessions.pop(key)
        await session.close()


@asynccontextmanager
async def lifespan(app):
    async with async_playwright() as driver:
        app.state.browser = await driver.chromium.launch()
        try:
            yield
        finally:
            for session in list(sessions.values()):
                if session.expiry:
                    session.expiry.cancel()
                await session.close()
            sessions.clear()
            await app.state.browser.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.get("/voice.js")
async def voice_script():
    return FileResponse(ROOT / "frontend/voice.js", media_type="text/javascript")


@app.get("/")
async def home(request: Request):
    response = FileResponse(ROOT / "frontend/index.html", headers={
        "Cache-Control": "no-store", "Content-Security-Policy": "frame-ancestors 'none'"})
    key = request.cookies.get("voicecrm")
    if key not in sessions and len(sessions) < LIMIT:
        key = token_urlsafe(32)
        session = sessions[key] = Session()
        session.expiry = asyncio.create_task(expire(key, session))
        response.set_cookie("voicecrm", key, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
    return response


async def send_frame(ws, session):
    # One outstanding frame per viewer bounds buffering on slow connections.
    await asyncio.sleep(0.2)
    chat = session.chat
    frame = b""
    if session.page and not session.page.is_closed():
        with suppress(Error):
            frame = await session.page.screenshot(type="jpeg", quality=72, timeout=1500)
    busy = bool(session.pending or (session.job and not session.job.done()))
    status = session.status
    if status == "Opening EspoCRM" and busy and session.page and session.page.url.startswith(DEMO):
        route = session.page.url.partition("#")[2]
        status = {"Contact": "Contacts · Opening form",
                  "Contact/create": "Preparing contact details"}.get(route, status)
    if chat is not session.chat:
        frame = b""
        chat = session.chat
        status = session.status
    await ws.send_json({"events": session.events, "status": status, "busy": busy, "history": chat.history,
                        "fields": chat.fields, "provider": chat.provider,
                        "ticket": chat.ticket if frame and not busy else None,
                        "locked": chat.locked})
    await ws.send_bytes(frame)


@app.websocket("/live")
async def live(ws: WebSocket):
    key = ws.cookies.get("voicecrm")
    session = sessions.get(key)
    origin = ("https" if ws.url.scheme == "wss" else "http") + "://" + ws.headers["host"]
    if ws.headers.get("origin") != origin or not session:
        await ws.close()
        return
    # Refresh can arrive before the old WebSocket disconnects.
    try:
        await asyncio.wait_for(session.available.acquire(), timeout=3)
    except TimeoutError:
        await ws.close()
        return
    if sessions.get(key) is not session:
        session.available.release()
        await ws.close()
        return
    session.expiry.cancel()
    sender = None
    spoken_ticket = None
    try:
        await ws.accept()
        while True:
            command = await asyncio.wait_for(ws.receive_text(), timeout=30)
            chat = session.chat
            busy = bool(session.pending or (session.job and not session.job.done()))
            if command == "speech-start":
                spoken_ticket = chat.ticket if not busy and not chat.locked else None
                await session.pause()
                if not chat.locked:
                    session.status = "Listening"
                continue
            if command.startswith("spoken-save:"):
                if spoken_ticket and command[12:] == spoken_ticket and not busy and not chat.locked:
                    chat.ticket = spoken_ticket
                    command = "save:" + spoken_ticket
                    chat.history.append(("You", "Confirm save"))
                else:
                    command = "review"
            if command != "frame":
                spoken_ticket = None
            if command.startswith("ask:") and command[4:].strip().lower().rstrip(".!?") in {"cancel", "cancel draft", "stop", "don't save", "don't save it", "do not save", "do not save it"}:
                command = "cancel" if command[4:].strip().lower().rstrip(".!?") != "stop" else "stop"
            if command == "cancel" and not chat.locked:
                await session.close()
                session.page = session.context = None
                session.chat = Conversation()
                session.record("Draft discarded")
                session.chat.say("Draft cancelled. Nothing was saved.")
                session.status = "Ready"
            elif command.startswith("ask:") and not chat.locked:
                text = command[4:].strip()
                if text and len(text) <= 500:
                    chat.ticket = None
                    if len(session.pending) >= 4:
                        await session.pause()
                        chat.say("I paused because several requests arrived together. Please repeat the last change.")
                        continue
                    session.pending.append(text)
                    if not busy:
                        session.job = asyncio.create_task(session.process_turns())
            elif command == "review" and not chat.locked and not busy:
                session.job = asyncio.create_task(chat.review(session))
            elif command.startswith("save:") and not busy and not chat.locked and chat.ticket and command[5:] == chat.ticket:
                chat.ticket = None
                chat.locked = True
                session.status = "Submitting once"
                session.job = asyncio.create_task(chat.save(session))
            elif command == "start" and not busy and not chat.locked:
                session.chat = Conversation()
                session.job = asyncio.create_task(session.prepare())
            elif command == "stop":
                await session.pause()
                if not chat.locked:
                    session.status = "Paused"
            elif command == "end":
                await ws.close()
                sessions.pop(key)
                await session.close()
                return
            elif command == "frame":
                if session.pending and (not session.job or session.job.done()):
                    session.job = asyncio.create_task(session.process_turns())
                if sender is None or sender.done():
                    if sender:
                        sender.result()
                    sender = asyncio.create_task(send_frame(ws, session))
    except (WebSocketDisconnect, TimeoutError, OSError):
        pass
    finally:
        if sender:
            sender.cancel()
            with suppress(asyncio.CancelledError, WebSocketDisconnect, OSError, RuntimeError):
                await sender
        await session.pause()
        session.available.release()
        if sessions.get(key) is session:
            session.expiry = asyncio.create_task(expire(key, session))
