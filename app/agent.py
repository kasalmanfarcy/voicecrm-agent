from secrets import token_urlsafe

from app.browser.contacts import Contact, DraftChanged, fill, submit, verify, check_form
from app.providers import interpret

ANSWERS = {
    "accounts": "Accounts links a person to an organization. We can leave it blank.",
    "required": "EspoCRM marks Name as required. Please give me a first and last name. Email and phone are optional.",
    "review": "Review the draft below. Nothing has been saved.",
    "guide": "Open Contacts, choose Create Contact and fill in the name and email. I can do that for you.",
    "clarify": "Try ‘Create Ava Example with ava@example.com’ or ‘Change first name to Maya’.",
    "unsupported": "I can prepare one new contact only. Use the confirmation button to save a reviewed draft."
}


class Conversation:
    def __init__(self):
        self.fields = {}
        self.history = []
        self.ticket = self.draft = None
        self.locked = False
        self.provider = ""

    def say(self, message):
        self.history = (self.history + [("Assistant", message)])[-24:]

    def prompt_review(self, changed=()):
        contact = self.draft
        details = f"{contact.first} {contact.last}, {contact.email or 'no email'}"
        if contact.phone:
            details += f", {contact.phone}"
        lead = "I updated and checked the form for" if changed else "I checked the form for"
        self.say(f"{lead} {details}. Ready to save? You can correct the draft or approve it below.")

    async def respond(self, text, session):
        self.ticket = None
        self.history.append(("You", text))
        session.status = "Understanding request"
        if text.casefold().strip(" .!?") in {"skip email", "skip", "no email"} and self.fields.get("last") and not self.fields.get("email"):
            self.fields["email"] = ""
            await self.prepare(session, {})
            return
        try:
            turn, self.provider = await interpret(text, self.fields.copy(), self.history[:-1])
        except Exception:
            self.provider = "Offline"
            self.say("I couldn't interpret that. Your draft is unchanged. Retry or cancel.")
            session.status = "Paused"
            return
        if turn.action == "guide" and not self.fields:
            try:
                await session.open_browser()
                session.status = "Waiting for details"
                self.say("I opened Contacts and selected Create Contact. What’s the person’s first and last name?")
            except Exception:
                session.status = "Form unavailable"
                self.say("I couldn’t open the contact form. Please try again.")
            return
        if turn.action != "draft":
            answer = ANSWERS[turn.action]
            if self.draft:
                answer += f" Ready to review {self.draft.first}’s draft? Say “continue” or select Review."
            elif self.fields:
                missing = next((label for key, label in (("first", "first name"), ("last", "last name"),
                                ("email", "email")) if not self.fields.get(key)), None)
                if missing:
                    answer += f" What’s the contact’s {missing}?"
            self.say(answer)
            session.status = "Paused"
            return
        previous = self.fields.copy()
        self.fields.update({k:v for k,v in turn.model_dump(exclude={"action"}).items() if v})
        await self.prepare(session, previous)

    async def prepare(self, session, previous):
        self.draft = None
        for field, label in (("first","first name"),("last","last name"),("email","fictional email address")):
            if not self.fields.get(field) and not (field == "email" and field in self.fields):
                if field == "email":
                    self.say(f"What fictional email should I use for {self.fields['first']}? You can say “skip email”.")
                else:
                    self.say(f"What is the contact’s {label}?")
                session.status = "Waiting for details"
                return
        draft = Contact(**self.fields)
        try:
            if not session.page or session.page.is_closed() or not session.page.url.endswith("#Contact/create"):
                await session.open_browser()
            session.status = "Checking draft"
            await fill(session.page, draft)
            self.draft = draft
            self.ticket = token_urlsafe(16)
            changed = [k for k in self.fields if k in previous and previous[k] != self.fields[k]]
            self.prompt_review(changed)
            session.status = "Draft verified · Unsaved"
        except Exception:
            session.status = "Form unavailable"
            self.say("I couldn't verify the form. Nothing was submitted. Try again or cancel.")

    async def review(self, session):
        self.ticket = None
        if not self.draft:
            self.say("Please supply the missing contact details.")
            return
        try:
            await check_form(session.page, self.draft)
            self.ticket = token_urlsafe(16)
            session.status = "Draft verified · Unsaved"
            self.prompt_review()
        except Exception:
            self.say("I couldn't confirm these values. Please correct the draft.")

    async def save(self, session):
        try:
            if not await submit(session.page, self.draft, "save " + self.draft.email):
                raise RuntimeError()
            session.status = "Verifying saved record"
            await verify(session.page, self.draft)
            session.status = "Saved and verified"
            self.say("I reopened the record and verified the details. You can inspect it in the browser view.")
        except DraftChanged:
            self.locked = False
            self.ticket = None
            session.status = "Form changed"
            self.say("The form changed before Save. Nothing was submitted. Please correct the details and review again.")
        except Exception:
            session.status = "Save unverified"
            self.say("I couldn't verify the save. Check Contacts before trying again. I won't retry.")
