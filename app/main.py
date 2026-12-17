import asyncio
import logging
import time
from collections import deque, OrderedDict
from urllib.parse import urlsplit
from contextlib import asynccontextmanager, suppress
from secrets import token_urlsafe

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from playwright.async_api import async_playwright, Error
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.browser.contacts import Contact, open_list, open_form, fill, DEMO
from app.config import ROOT, PUBLIC_ORIGIN
from app.agent import Conversation

sessions = {}
# Landing-page requests from link scanners must not reserve browser slots.
invitations = OrderedDict()
INVITATION_LIMIT = 256
GRACE = 120
LIMIT = 4
log = logging.getLogger("uvicorn.error")


class Session:
    def __init__(self):
        self.context = self.page = self.job = self.expiry = None
        self.warming = None
        self.pending = []
        self.requests = deque()
        self.last_action = time.monotonic()
        self.available = asyncio.Lock()
        self.events = []
        self.owned = {}
        self.selected = None
        self.status = "Ready"
        self.chat = Conversation()

    def allow_action(self, now):
        while self.requests and now - self.requests[0] >= 60:
            self.requests.popleft()
        if len(self.requests) >= 45:
            return False
        self.requests.append(now)
        return True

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

    async def prefetch_form(self):
        # Navigation only. This task never fills or submits a form.
        try:
            await self.open_browser(background=True)
        except Exception:
            self.record("Form loading failed · Will retry on review")
            if self.context:
                await self.context.close()
                self.context = self.page = None

    async def stop_prefetch(self):
        if self.warming:
            self.warming.cancel()
            with suppress(asyncio.CancelledError):
                await self.warming
            self.warming = None

    async def open_browser(self, list_only=False, background=False):
        if not background:
            await self.stop_prefetch()
            self.status = "Opening EspoCRM"
        if self.context:
            await self.context.close()
        self.context = await app.state.browser.new_context(viewport={"width": 1280, "height": 800})
        self.page = await self.context.new_page()
        self.page.set_default_timeout(30000)
        def navigated(frame):
            if frame == self.page.main_frame and frame.url.partition("#")[2] == "Contact":
                self.record("Contacts selected")
        self.page.on("framenavigated", navigated)
        if list_only:
            await open_list(self.page)
            return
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
            log.warning("Draft preparation failed")
            self.status = "Could not prepare draft · Retry"

    async def process_turns(self):
        while self.pending:
            text = self.pending.pop(0)
            if text.lower().strip(" .!?") in {"resume", "continue", "review", "yes", "yes please"} and self.chat.operation=="create" and self.chat.draft and self.chat.pending_create is None and self.chat.pending_email is None and self.chat.pending_last is None:
                self.chat.history = self.chat.history[-22:] + [("You", text)]
                await self.chat.review(self)
            else:
                try:
                    async with asyncio.timeout(60):
                        await self.chat.respond(text, self)
                    if (self.chat.operation == "create" and self.chat.awaiting_name
                            and not self.page and not self.warming and self.available.locked()):
                        self.record("Opening the contact form")
                        self.warming = asyncio.create_task(self.prefetch_form())
                except TimeoutError:
                    self.chat.ticket = None
                    self.status = "Request timed out"
                    self.chat.say("That took too long. Nothing was submitted. Say review to resume or cancel to discard.")
                except Exception:
                    self.chat.ticket = None
                    self.status = "Action paused"
                    self.chat.say("I couldn’t verify that contact or action. No changes were submitted. Cancel and try the exact name again.")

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
        await self.stop_prefetch()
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
            invitations.clear()
            await app.state.browser.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
hosts = ["localhost", "127.0.0.1"]
if PUBLIC_ORIGIN:
    hosts.append(urlsplit(PUBLIC_ORIGIN).hostname)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts, www_redirect=False)


@app.get("/healthz")
async def health():
    from fastapi.responses import JSONResponse
    ready = app.state.browser.is_connected()
    return JSONResponse({"ready":ready}, status_code=200 if ready else 503)


@app.get("/technical-notes.pdf")
async def technical_notes():
    return FileResponse(
        ROOT / "frontend/technical-notes.pdf",
        media_type="application/pdf",
        filename="VoiceCRM-Technical-Notes.pdf",
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.get("/voice.js")
async def voice_script():
    return FileResponse(ROOT / "frontend/voice.js", media_type="text/javascript")


@app.get("/")
async def home(request: Request):
    response = FileResponse(ROOT / "frontend/index.html", headers={
        "Cache-Control": "no-store", "Content-Security-Policy": "frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        "Permissions-Policy":"microphone=(self), camera=(), geolocation=()",
        "Referrer-Policy":"no-referrer", "X-Content-Type-Options":"nosniff"})
    key = request.cookies.get("voicecrm")
    if key not in sessions and len(sessions) >= LIMIT:
        from fastapi.responses import HTMLResponse
        return HTMLResponse("""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
            <title>VoiceCRM · All sessions in use</title>
            <main style="margin:12vh auto;padding:24px;max-width:440px;color:#143e38;font:16px system-ui">
            <b>VoiceCRM</b><h1>All demo sessions are in use</h1>
            <p>Try again in a couple of minutes. If you have the demo open in another tab, return to that tab.</p>
            <a href="/">Try again</a></main>""",
                            status_code=503, headers={"Retry-After":"120","Cache-Control":"no-store"})
    if key not in sessions:
        if invitations.get(key, 0) <= time.monotonic():
            key = token_urlsafe(32)
            invitations[key] = time.monotonic() + GRACE
            if len(invitations) > INVITATION_LIMIT:
                invitations.popitem(last=False)
        response.set_cookie("voicecrm", key, httponly=True, samesite="strict",
                            secure=bool(PUBLIC_ORIGIN) or request.url.scheme == "https")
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
    await ws.send_json({"operation":chat.operation, "events": session.events, "status": status, "busy": busy, "history": chat.history,
                        "fields": chat.fields, "provider": chat.provider,
                        "canUndo": chat.operation=="create" and bool(chat.revisions.past),
                        "canRedo": chat.operation=="create" and bool(chat.revisions.future),
                        "ticket": chat.ticket if frame and not busy else None,
                        "locked": chat.locked})
    await ws.send_bytes(frame)


@app.websocket("/live")
async def live(ws: WebSocket):
    key = ws.cookies.get("voicecrm")
    session = sessions.get(key)
    origin = PUBLIC_ORIGIN or ("https" if ws.url.scheme == "wss" else "http") + "://" + ws.headers["host"]
    if ws.headers.get("origin") != origin or (PUBLIC_ORIGIN and ws.headers["host"] != urlsplit(origin).netloc):
        await ws.close()
        return
    if session is None:
        if invitations.pop(key, 0) <= time.monotonic() or len(sessions) >= LIMIT:
            await ws.close()
            return
        session = sessions[key] = Session()
        session.expiry = asyncio.create_task(expire(key, session))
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
    spoken_until = 0
    try:
        await ws.accept()
        session.last_action = time.monotonic()
        while True:
            message = await asyncio.wait_for(ws.receive(), timeout=30)
            if message["type"] == "websocket.disconnect":
                return
            command = message.get("text")
            if not isinstance(command, str):
                await ws.close(code=1003)
                return
            chat = session.chat
            busy = bool(session.pending or (session.job and not session.job.done()))
            now = time.monotonic()
            if len(command) > 520 or (not busy and now-session.last_action > 900):
                await ws.close(code=1008)
                return
            if command != "frame":
                session.last_action = now
            if command.startswith("ask:") and command[4:].strip().lower().rstrip(".!?") in {"cancel", "cancel draft", "cancel delete", "cancel update", "never mind", "stop", "don't save", "don't save it", "do not save", "do not save it"}:
                command = "cancel" if command[4:].strip().lower().rstrip(".!?") != "stop" else "stop"
            if command.startswith("ask:") or command in {"start","review"}:
                if not session.allow_action(now):
                    spoken_ticket = None
                    await session.pause()
                    session.status = "Request limit reached · Please wait one minute"
                    continue
            if command == "speech-start":
                spoken_ticket = chat.ticket if not busy and not chat.locked else None
                spoken_until = now + 15
                await session.pause()
                if not chat.locked:
                    session.status = "Listening"
                continue
            verb = {"create":"save", "update":"update", "delete":"delete"}.get(chat.operation, "none")
            if command.startswith(f"spoken-{verb}:"):
                token = command.partition(":")[2]
                if spoken_ticket and token == spoken_ticket and now <= spoken_until and not busy and not chat.locked:
                    chat.ticket = spoken_ticket
                    command = verb + ":" + spoken_ticket
                    chat.history.append(("You", "Confirm " + verb))
                else:
                    spoken_ticket = None
                    if not busy and not chat.locked:
                        chat.ticket = None
                        session.status = "Review required"
                        chat.say("That confirmation expired. Please review the current details again.")
                    continue
            if command != "frame":
                spoken_ticket = None
            if command == "cancel" and not chat.locked:
                await session.close()
                session.page = session.context = None
                session.chat = Conversation()
                session.selected = None
                if chat.operation == "view":
                    session.record("Record closed")
                    session.chat.say("I closed the record. The saved contact is unchanged.")
                elif chat.operation in {"update","delete"}:
                    session.record("Change cancelled")
                    session.chat.say("Change cancelled. The saved contact is unchanged.")
                else:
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
            elif chat.ticket and command == f"{verb}:{chat.ticket}" and not busy and not chat.locked:
                chat.ticket = None
                chat.locked = True
                session.status = "Submitting once"
                session.job = asyncio.create_task(chat.save(session))
            elif command == "start" and not busy and not chat.locked:
                session.selected = None
                session.chat = Conversation()
                session.job = asyncio.create_task(session.prepare())
            elif command == "stop":
                await session.pause()
                await session.stop_prefetch()
                if not chat.locked:
                    session.status = "Paused"
            elif command == "end":
                sessions.pop(key)
                await session.close()
                await ws.close()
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
        await session.stop_prefetch()
        session.available.release()
        if sessions.get(key) is session:
            session.expiry = asyncio.create_task(expire(key, session))
