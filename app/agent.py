import re
from secrets import token_urlsafe
import asyncio

from app.browser.contacts import Contact, DraftChanged, fill, submit, verify, check_form
from app.providers import interpret
from app.phone_input import phone_turn
from app.spoken_details import FORM_REQUEST, field_request, bare_answer, spelled_name, simple_creation, name_correction, NAME, strip_intro, SUBMIT, labelled_name, email_and_phone
from app import contact_commands, form_questions
from app.browser import form_state
from app.draft_edits import Revisions, UNDO, REDO
from playwright.async_api import Error as BrowserError
from app.contact_fields import DetailError, LABELS, parse_details, validate, summary
from app.email_input import parse_email, spoken_create

ANSWERS = {
    "accounts": "Accounts links a person to an organization. We can leave it blank.",
    "required": "Only the last name is required. First name, accounts, email, phone, address, birthday, description, assigned user and teams are optional.",
    "review": "Review the draft below. Nothing has been saved.",
    "guide": "Open Contacts, choose Create Contact and fill in the name and email. I can do that for you.",
    "clarify": "What would you like to do with this contact?",
    "unsupported": "I can manage one contact at a time. I can’t perform bulk operations."
}


class Conversation:
    def __init__(self):
        self.operation = "create"
        self.revisions = Revisions()
        self.cleared = set()
        self.fields = {}
        self.history = []
        self.ticket = self.draft = None
        self.locked = False
        self.provider = ""
        self.pending_last = None
        self.pending_email = None
        self.pending_create = None
        self.pending_field = None
        self.awaiting_name = False
        self.awaiting_phone = False
        self.detail_error = False

    @property
    def awaiting_birthday(self):
        return self.pending_field == "birthday"

    def follow_up(self):
        if self.pending_field:
            field = self.pending_field
            label = LABELS.get(field, {"first":"first name","last":"last name"}.get(field, field))
            hint = " Include the month, day and year." if field == "birthday" else ""
            return f"What {label} should I use?{hint} You can say “skip {label}”."
        if self.pending_email:
            return f"Did you mean {self.pending_email}?"
        if self.pending_last:
            return f"Should I change the last name to {self.pending_last}?"
        if self.awaiting_phone:
            return "What mobile number should I use? Say the digits one at a time."
        if self.detail_error:
            return "Please repeat the field and corrected value."
        if not self.fields.get("last"):
            return "What’s the last name?" if "first" in self.fields else "What’s the first and last name?"
        if "email" not in self.fields:
            return "What’s the email address? You can say “skip email”."
        return "Say review to check the draft."

    def readback(self):
        values = [self.fields.get(k) for k in ("first","last","email","phone")]
        details = ", ".join(filter(None, [*values, summary(self.fields)]))
        missing = [k for k,v in zip(("first name","last name","email","mobile number"),values) if not v]
        message = f"I have {details}." if details else "The draft is empty."
        if missing:
            message += " Still blank — " + ", ".join(missing) + "."
        return message

    def reset_record(self):
        history = self.history
        self.__init__()
        self.history = history

    def say(self, message):
        self.history = (self.history + [("Assistant", message)])[-24:]

    def prompt_review(self, changed=()):
        contact = self.draft
        details = f"{contact.first} {contact.last}, {contact.email or 'no email'}"
        if contact.phone:
            details += f", {contact.phone}"
        additional = summary(self.fields)
        if additional:
            details += ", " + additional
        lead = "I updated and checked the form for" if changed else "I checked the form for"
        self.say(f"{lead} {details}. Ready to save? You can correct the draft or approve it below.")

    def ask(self, session, question):
        self.say(question)
        session.status = "Waiting for details"

    async def respond(self, text, session):
        if self.locked:
            return
        revisions, before = self.revisions, self.fields.copy()
        request = strip_intro(" ".join(text.split()).strip(" .!?…"))
        moving = UNDO.fullmatch(request) or REDO.fullmatch(request)
        try:
            await self._respond(text, session)
        finally:
            # Snapshot even interrupted fills, but never cross a record reset.
            if self.operation == "create" and revisions is self.revisions and not moving:
                revisions.remember(before, self.fields)

    async def draft_command(self, request, session):
        moving = UNDO.fullmatch(request) or REDO.fullmatch(request)
        patch = {}
        if request.lower() in {"same as before","use the previous one","use the previous value"}:
            pending = self.pending_field or ("phone" if self.awaiting_phone else None)
            if pending:
                if not self.fields.get(pending):
                    self.ask(session, "There’s no current value to keep. " + self.follow_up())
                    return True
                self.pending_field = None
                if pending=="phone":
                    self.awaiting_phone = False
                await self.prepare(session, self.fields.copy())
                return True
            if self.pending_email or self.pending_last:
                self.pending_email = self.pending_last = None
                await self.prepare(session, self.fields.copy())
                return True
        try:
            if moving:
                if self.pending_create is not None:
                    self.ask(session, "Say no to keep this contact before undoing an edit.")
                    return True
                new = self.revisions.move(request, self.fields)
            else:
                patch = self.revisions.edit(request, self.fields)
                if patch is None:
                    return False
                new = self.fields | patch
        except DetailError as exc:
            self.ask(session, str(exc))
            return True
        previous = self.fields
        self.fields = new
        self.cleared.update(k for k,v in previous.items() if v and not new.get(k))
        if moving or self.pending_field in patch:
            self.pending_field = None
        if moving or "email" in patch:
            self.pending_email = None
        if moving or "last" in patch:
            self.pending_last = None
        if moving or "phone" in patch:
            self.awaiting_phone = False
        self.pending_create = None
        self.detail_error = False
        self.awaiting_name = not (new.get("first") or new.get("last"))
        await self.prepare(session, previous, show=bool(session.page))
        return True

    async def describe_form(self, session, request):
        try:
            await self.ensure_form(session)
            controls = await form_state.inspect_form(session.page)
        except Exception:
            self.ask(session, "I couldn’t inspect the form. Your draft is unchanged. Say open the form to retry.")
            return
        if "salutation" in request or "phone type" in request:
            key = "salutation" if "salutation" in request else "phone_type"
            options = controls.get(key, {}).get("options", [])
            answer = ("The form offers " + ", ".join(options) + ".") if options else "I couldn’t verify the dropdown options."
        elif "required" in request or "mandatory" in request:
            required = [label for key,label in form_questions.NAMES.items()
                        if key=="last" or controls.get(key, {}).get("required")]
            answer = "Required fields include " + ", ".join(required) + "."
        else:
            labels = [label for key,label in form_questions.NAMES.items() if key in controls]
            answer = "I found these contact fields on screen. " + ", ".join(labels) + "."
        self.ask(session, answer + " " + self.follow_up())

    async def _respond(self, text, session):
        self.ticket = None
        self.provider = ""
        self.history = self.history[-22:] + [("You", text)]
        session.status = "Understanding request"
        clean = re.sub(r"\s+", " ", text).strip(" .!?…")
        request = strip_intro(clean)
        if self.operation == "create":
            if re.fullmatch(r"(?:what|which|show|list|show me|read)(?: the)? (?:fields|salutations?|phone types?)(?: are (?:on (?:this|the) form|available|supported)| on (?:this|the) form| options)?", request, re.I) or (
                    session.page and re.fullmatch(r"(?:which|what) fields are (?:required|mandatory)", request, re.I)
                    and not session.page.is_closed() and session.page.url.endswith("#Contact/create")):
                await self.describe_form(session, request.lower())
                return
            if await self.draft_command(request, session):
                return
            pending = self.pending_field or ("phone" if self.awaiting_phone else None)
            response = form_questions.local_answer(request, self.fields, pending)
            if response:
                self.ask(session, response + " " + self.follow_up())
                return
        if re.search(r"\b(required|mandatory|compulsory)\b",clean,re.I) and re.search(r"\b(which|what|is|are)\b",clean,re.I):
            self.say(ANSWERS["required"])
            session.status = "Paused"
            return
        navigation = strip_intro(re.sub(r"^(?:nothing|okay|ok)[, ]+", "", clean, flags=re.I))
        if request.casefold() in {"hear me", "do you hear me"}:
            self.ask(session, "Yes, I heard you. What would you like to do next?")
            return
        if self.operation == "create":
            if re.fullmatch(r"(?:what(?:'s| is| are) |explain |tell me about )(?:the )?accounts?(?: field)?(?: for)?", request, re.I):
                self.ask(session, ANSWERS["accounts"] + " " + self.follow_up())
                return
            if re.fullmatch(r"(?:what(?:'s| is) |which )(?:the )?(?:current )?(?:page|screen|form)(?: am i on| are we on| is this)?", request, re.I):
                page = session.page
                on_form = page and not page.is_closed() and page.url.endswith("#Contact/create")
                self.ask(session, ("You’re on the new contact form. " if on_form else
                                   "The contact form isn’t open yet. Say open the form. ") + self.follow_up())
                return
            if FORM_REQUEST.fullmatch(navigation):
                self.pending_create = None
                await self.prepare(session, self.fields.copy(), show=True)
                return
            if re.fullmatch(r"you have those right|what do you have(?: so far)?|(?:its|it's|his|her) name last name email and my mobile number", request, re.I):
                self.ask(session, self.readback())
                return
            if self.fields and (re.fullmatch(r"[a-z0-9-]+(?:[.][a-z0-9-]+)+",request,re.I)
                                or re.search(r" at the (?:right|rate).*?[.][a-z]+$",request,re.I)):
                self.ask(session, "I’m unsure of the full email. Please repeat it like “Ava at example dot com”.")
                return
        if self.operation == "create" and self.fields and re.fullmatch(
                r"(?:create|start|make|add) (?:a |another )?(?:new )?contact", request, re.I):
            self.pending_create = ""
            self.ask(session, "Would you like to start a new contact and discard the unsaved draft?")
            return
        if self.operation != "delete":
            correction = strip_intro(re.sub(r"^no[, ]+", "", clean, flags=re.I))
            field = field_request(correction)
            if field and (self.operation == "create" or field in LABELS):
                self.pending_create = None
                self.pending_field = field
                if field == "email":
                    self.pending_email = None
                self.ask(session, self.follow_up())
                return
            if self.pending_field:
                label = LABELS.get(self.pending_field, self.pending_field)
                if request.casefold() in {"skip", "skip "+label, "skip "+label+" name", "keep it"}:
                    self.pending_field = None
                    self.ask(session, "I left that unchanged. " + self.follow_up())
                    return
        if self.operation != "delete" and self.pending_create is None:
            if self.operation == "create":
                if request.lower() in {"continue", "resume", "review", "finish the draft", "review the draft"}:
                    await self.review(session)
                    return
                if not self.fields and re.fullmatch(r"(?:show me |guide me through )?how (?:do i |to )(?:create|add) (?:a )?(?:new )?contact", request, re.I):
                    self.awaiting_name = True
                    await self.prepare(session, {}, show=True)
                    return
                if not self.fields and not re.match(r"add (?:city|country|state|street|description|birthday|postal|zip|assigned|province|assignee|teams|accounts) ", request, re.I):
                    creation = simple_creation(request)
                    if creation:
                        self.fields.update(creation)
                        self.awaiting_name = False
                        await self.prepare(session, {})
                        return
                if self.fields or self.awaiting_name or self.pending_field:
                    relative = name_correction(request, self.fields)
                    if relative:
                        request = f"change {relative[0]} name to {relative[1]}"
                    name = re.fullmatch(r"(?:(?:change|update|correct|set|replace) )?(?:(?:the|his|her|their|my) )?(first|last) name (?:to |is |would be )?(.+)", request, re.I)
                    if name or self.pending_field in {"first","last"} and bare_answer(request):
                        key, raw = (name[1].lower(), name[2]) if name else (self.pending_field, request)
                        value = spelled_name(raw)
                        if re.fullmatch(NAME, value) and bare_answer(value):
                            previous = self.fields.copy()
                            self.fields[key] = value
                            if key == "last":
                                self.fields.setdefault("first","")
                                self.pending_last = None
                            if self.pending_field == key:
                                self.pending_field = None
                            self.awaiting_name = False
                            await self.prepare(session, previous)
                            return
                if self.fields and re.fullmatch(r"(?:tell me |repeat )?(?:what|which)(?: is|’s|'s| are)? (?:the |his |her |their )?(?:name|email|phone|mobile number|birthday|details)(?: so far)?", request, re.I):
                    self.ask(session, self.readback())
                    return
            try:
                extra = parse_details(request)
                if (self.pending_field in LABELS and not extra and bare_answer(request)
                        and not text.endswith("?") and not labelled_name(request)
                        and not parse_email(request) and phone_turn(request, self.awaiting_phone) is None):
                    extra = {self.pending_field: re.sub(r"^it(?:’s|'s| is) ", "", request, flags=re.I)}
                if extra:
                    patch = {key: validate(key,value) for key,value in extra.items()}
                    if re.match(r"^(?:please )?add ",request,re.I):
                        for key in ("teams","accounts"):
                            if key in patch:
                                patch[key]=validate(key,tuple(dict.fromkeys((*self.fields.get(key,()),*patch[key]))))
                    if self.pending_field in patch:
                        self.pending_field = None
                    self.detail_error = False
                    if self.operation in {"view","update"}:
                        await contact_commands.update_details(session,patch)
                    else:
                        previous = self.fields.copy()
                        self.fields.update(patch)
                        await self.prepare(session,previous)
                    return
            except DetailError as exc:
                if not self.pending_field:
                    self.detail_error = True
                self.ask(session,str(exc))
                return
            if self.awaiting_phone and clean.casefold() in {"skip","skip phone","keep it","never mind"}:
                self.awaiting_phone = False
                if self.draft:
                    await self.review(session)
                else:
                    self.ask(session, "I left the phone unchanged. What would you like to do next?")
                return
            combined = email_and_phone(request) if self.operation == "create" else None
            if combined:
                previous = self.fields.copy()
                address, inferred, number = combined
                self.pending_email = address if inferred else None
                self.awaiting_phone = not number
                if number:
                    self.fields["phone"] = number
                if address and not inferred:
                    if self.pending_field == "email":
                        self.pending_field = None
                    self.fields["email"] = address
                if inferred:
                    prefix = f"I noted {number}. " if number else ""
                    self.ask(session, prefix + f"Did you mean {address}? Say yes or repeat the correct address.")
                elif not address:
                    self.ask(session, "Please repeat the email with the word “at” before the domain.")
                elif not number:
                    self.ask(session, "I kept the email. What phone number should I use?")
                else:
                    await self.prepare(session, previous)
                return
            number = phone_turn(request, self.awaiting_phone)
            if number is not None:
                if not number or len(number) > 36:
                    self.awaiting_phone = True
                    self.ask(session, "What mobile number should I use? Say the digits one at a time, or say skip phone.")
                    return
                self.awaiting_phone = False
                if self.operation == "create":
                    previous = self.fields.copy()
                    self.fields["phone"] = number
                    if self.pending_email or self.pending_last:
                        self.ask(session, "I noted the phone. Please confirm the pending name or email correction.")
                    else:
                        await self.prepare(session, previous)
                    return
                text = "change phone to " + number
        if await contact_commands.route(session, text):
            return
        clean = re.sub(r"\s+", " ", text).strip(" .!?…")
        request = strip_intro(clean)
        if self.pending_create is None:
            if self.pending_last:
                if clean.casefold() in {"yes", "correct", "yes please", self.pending_last.casefold()}:
                    previous = self.fields.copy()
                    self.fields["last"] = self.pending_last
                    self.pending_last = None
                    await self.prepare(session, previous)
                    return
                if clean.casefold() in {"no", "keep it", "keep the original", self.fields["last"].casefold()}:
                    self.pending_last = None
                    await self.prepare(session, self.fields.copy())
                    return
                if not labelled_name(request):
                    self.ask(session, f"Which last name should I use, {self.fields['last']} or {self.pending_last}?")
                    return
            if SUBMIT.fullmatch(request):
                if self.pending_email:
                    self.ask(session, f"Before reviewing, did you mean {self.pending_email}?")
                elif self.draft:
                    await self.review(session)
                else:
                    await self.prepare(session, self.fields.copy())
                return
            names = labelled_name(request)
            if names:
                first, last, same = names
                if not self.fields.get("last") and re.fullmatch(r"(?:[a-z]-){3,}[a-z]{2,}", last, re.I):
                    self.fields["first"] = first
                    self.awaiting_name = False
                    self.ask(session, f"I heard {first}, but the spelling was unclear. Please repeat the last name.")
                    return
                self.pending_last = None
                if same and self.fields.get("last") and last.casefold() != self.fields["last"].casefold():
                    self.pending_last = last.capitalize()
                    self.ask(session, f"I have {self.fields['last']}. Did you mean to change the last name to {self.pending_last}?")
                    return
                previous = self.fields.copy()
                if self.pending_field in {"first","last"}:
                    self.pending_field = None
                self.fields.update(first=spelled_name(first), last=spelled_name(last))
                self.awaiting_name = False
                if self.pending_email:
                    self.ask(session, f"Did you mean {self.pending_email}?")
                else:
                    await self.prepare(session, previous)
                return
        if self.pending_create is None:
            last_only = re.fullmatch(r"(?:last name|surname)(?: is| would be)? ([^\W\d_][\w’'-]{0,49})", request, re.I)
            if last_only or request.lower() in {"skip first name", "no first name"}:
                previous = self.fields.copy()
                self.fields.setdefault("first", "")
                if last_only:
                    self.fields["last"] = last_only[1]
                self.awaiting_name = False
                await self.prepare(session, previous)
                return
        # Let a speaker restate an incomplete request without treating it as a
        # request to discard a verified draft or carrying an old email forward.
        spoken = spoken_create(request)
        if spoken and not self.draft and self.pending_create is None and not self.fields.get("email") and (not self.fields or not self.fields.get("last") or self.pending_email):
            names, inferred = spoken
            self.fields.update(names)
            self.awaiting_name = False
            self.pending_email = inferred
            self.provider = ""
            person = " ".join(names.values())
            if inferred:
                self.ask(session, f"I heard {person}. Did you mean {inferred}? Say yes or repeat the email with “at”.")
            else:
                self.ask(session, f"I heard {person}, but couldn’t tell where the @ goes. Please repeat the email, saying “at” before the domain.")
            return
        if self.pending_create is None and self.fields.get("first") and not self.fields.get("last"):
            surname = re.fullmatch(r"(?:(?:the |my |his |her )?(?:last name|surname) (?:is |would be )?)?([^\W\d_][\w’'-]{0,49})", request, re.I)
            if surname and not self.awaiting_name and surname[1].lower() not in {"yes","no","skip","wait","cancel","stop","continue","review","hello","hi","hey","save","confirm","create","help","thanks","change","correct","okay","sure","please","update","delete","remove","read","find","new","email","phone","um","uh"}:
                self.fields["last"] = spelled_name(surname[1])
                if self.pending_email:
                    self.ask(session, f"Did you mean {self.pending_email}? Say yes or tell me the email address.")
                else:
                    await self.prepare(session, {})
                return
        if self.pending_create is None:
            pending = self.pending_email
            email_input = parse_email(request)
            if pending and clean.casefold() in {"yes", "yes please", "correct", "that's right", "use it"}:
                email_input = pending, False
            elif pending and clean.casefold() in {"no", "no thanks", "keep it", "keep the original"}:
                self.pending_email = None
                self.ask(session, "I left the email unchanged. What address should I use?")
                return
            if email_input is not None:
                self.pending_email = None
                email, inferred = email_input
                if not email:
                    self.ask(session, "What’s the full email address? You can say the word “at” before the domain.")
                elif inferred:
                    self.pending_email = email
                    self.ask(session, f"Did you mean {email}? Say yes to use it or tell me the correct address.")
                else:
                    previous = self.fields.copy()
                    if self.pending_field == "email":
                        self.pending_field = None
                    self.fields["email"] = email
                    await self.prepare(session, previous)
                return
        if self.pending_create is not None:
            if clean.casefold() in {"no", "no thanks", "keep it", "keep the draft", "continue", "review"}:
                self.pending_create = None
                self.say("I kept your original draft. What would you like to change?")
                session.status = "Paused"
                return
            approval = re.fullmatch(r"(?:yes|yes please|start over|new contact)(?:[, ]+(.+))?", clean, re.I)
            if not approval:
                self.ask(session, "Should I keep the current draft or start over? Say yes to start over or no to keep it.")
                return
            tail = approval[1] or ""
            if tail.lower() == "please":
                tail = ""
            if tail and re.search(r"\b(?:but|keep|save|wait|don't|not|cancel|stop|change|instead)\b", tail, re.I):
                self.ask(session, "I’ve kept the draft. Do you want to start over?")
                return
            request = tail or self.pending_create
            self.reset_record()
            self.awaiting_name = True
            if getattr(session, "warming", None):
                await session.stop_prefetch()
            if session.context:
                await session.context.close()
                session.page = session.context = None
            if not request:
                self.ask(session, "What’s the new contact’s first and last name?")
                return
            text = request
        elif clean.casefold() in {"hey", "hi", "hello", "hello there", "hey there", "um", "uh", "can you", "could you"}:
            self.ask(session, "Hi! Would you like to add a contact or ask a question?")
            return
        else:
            request = re.sub(r"^(create|add) a (new )?contact for me$", "create a contact", request, flags=re.I)
            create = re.fullmatch(r"(?:create|add|make)(?: (.*))?", request, re.I)
            if create and not re.match(r"(?:(?:a|an|the|his|her|their|my|this|new) )*(?:deal|account|lead|opportunity|task|meeting|note|report|user|phone|email|number|address|mobile)\b", create[1] or "", re.I):
                tail = re.sub(r"^(?:a |an )?(?:new |another )?contact(?: (?:named|called|for))?(?: |$)", "", create[1] or "", flags=re.I)
                if tail.casefold() in {"a", "a new", "new", "another", "an"}:
                    tail = ""
                if self.fields:
                    self.pending_create = tail
                    self.ask(session, "Would you like to start a new contact and discard the unsaved draft?")
                    return
                if not tail:
                    self.awaiting_name = True
                    self.ask(session, "Sure. What’s the new contact’s first and last name?")
                    return
            if self.awaiting_name:
                request = re.sub(r"^(?:yes|sure|a contact named|a contact|named|called)(?:[, ]+|$)", "", request, flags=re.I)
                if not request:
                    self.ask(session, "What’s their first and last name?")
                    return
                text = request
        if self.awaiting_name and re.fullmatch(r"[^\W\d_][\w’'-]{0,49} [^\W\d_][\w’'-]{0,49}", request) and not re.search(
                r"\b(?:no|yes|please|thank|thanks|never|don't|stop|cancel|save|wait|skip|what|how|who|change|create|add|delete|review|continue|show|tell|go|hold|um|uh)\b", request, re.I):
            first, last = request.split()
            self.awaiting_name = False
            self.fields.update(first=first, last=last)
            await self.prepare(session, {})
            return
        if text.casefold().strip(" .!?") in {"skip email", "skip", "no email"} and self.fields.get("last") and not self.fields.get("email"):
            self.fields["email"] = ""
            await self.prepare(session, {})
            return
        try:
            turn, self.provider = await interpret(text, self.fields.copy(), self.history[:-1])
        except Exception:
            self.provider = "Offline"
            self.say("I couldn’t interpret that. Your draft is unchanged. " + self.follow_up())
            session.status = "Paused"
            return
        if turn.action in {"form_question", "off_topic"}:
            answer = (form_questions.SCOPE if turn.action == "off_topic" else
                      form_questions.answer(turn.question_type, turn.question_field, self.fields))
            self.ask(session, answer + " " + self.follow_up())
            return
        try:
            extracted = {k:validate(k,v) if k in LABELS else v for k,v in turn.details().items()}
        except DetailError as exc:
            self.ask(session,str(exc))
            return
        if turn.action == "clarify" and turn.details() and not self.draft:
            # Keep grounded new details without overwriting previously accepted fields.
            additions = {k:v for k,v in extracted.items() if k not in self.fields}
            if additions:
                previous = self.fields.copy()
                self.fields.update(additions)
                self.awaiting_name = False
                await self.prepare(session, previous)
                return
        if turn.action == "guide" and not self.fields:
            try:
                await session.open_browser()
                self.awaiting_name = True
                session.status = "Waiting for details"
                self.say("I opened Contacts and selected Create Contact. What’s the person’s first and last name?")
            except Exception:
                session.status = "Form unavailable"
                self.say("I couldn’t open the contact form. Please try again.")
            return
        if turn.action != "draft":
            if turn.action == "clarify":
                if self.awaiting_name and not self.fields.get("last"):
                    self.ask(session, "I didn’t catch the full name. What’s the last name?" if self.fields.get("first")
                             else "I didn’t catch the name. Please say the first and last name together.")
                    return
                question = turn.question
                if not re.fullmatch(r"[^.!?\n]+\?", question) or re.search(
                        r"\b(save|saved|confirm|submit|delete|created|updated|password|key|approve)\b|https?://", question, re.I):
                    question = "Which detail would you like to change?" if self.fields else "What’s the contact’s first and last name?"
                if re.match(r"^(create|add|make)\b", request, re.I) and not self.fields:
                    self.awaiting_name = True
                    question = "I’m ready to add a contact. What’s their first and last name?"
                if self.pending_field or self.pending_email or self.awaiting_phone or (
                    self.fields.get("last") and re.search(r"first and last|email.*(?:phone|address)|phone.*email",question,re.I)
                ):
                    question = self.follow_up()
                self.ask(session, question)
                return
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
        self.fields.update(extracted)
        self.awaiting_name = False
        await self.prepare(session, previous)

    async def prepare(self, session, previous, *, show=False):
        self.draft = None
        self.ticket = None
        self.cleared.difference_update(k for k,v in self.fields.items() if v)
        pending = self.pending_field or self.awaiting_phone or self.pending_email or self.pending_last or self.detail_error
        if show and (pending or not self.fields.get("last") or not {"first","email"} <= self.fields.keys()):
            try:
                await self.fill_form(session, Contact(**({"first":"","last":"","email":""} | self.fields)))
            except Exception:
                self.ask(session, "I couldn’t display the draft. Nothing was submitted. Say open the form to retry.")
                return
            if pending:
                self.ask(session, "The form is open. " + self.follow_up())
                return
        for field, label in (("first","first name"),("last","last name"),("email","fictional email address")):
            if not self.fields.get(field) and not (field in {"email","first"} and field in self.fields):
                if field == "first" and not self.fields.get("last"):
                    self.awaiting_name = True
                    self.say("What’s the first and last name?")
                elif field == "email":
                    self.say(f"What fictional email should I use for {self.fields['first'] or self.fields['last']}? You can say “skip email”.")
                else:
                    if field == "last":
                        self.say(f"What’s {self.fields['first']}’s last name?" if self.fields["first"] else "What’s the last name?")
                    else:
                        self.say("What’s the first name? You can say “skip first name”.")
                session.status = "Waiting for details"
                return
        if pending:
            self.ask(session, self.follow_up())
            return
        draft = Contact(**self.fields)
        try:
            await self.fill_form(session, draft)
            self.draft = draft
            self.ticket = token_urlsafe(16)
            changed = [k for k in self.fields if k in previous and previous[k] != self.fields[k]]
            self.prompt_review(changed)
            session.status = "Draft verified · Unsaved"
        except DetailError as exc:
            self.ask(session,str(exc))
        except Exception:
            session.status = "Form unavailable"
            self.say("I couldn't verify the form. Nothing was submitted. Try again or cancel.")

    async def ensure_form(self, session):
        if isinstance(getattr(session, "warming", None), asyncio.Task):
            session.status = "Opening EspoCRM"
            await asyncio.shield(session.warming)
            session.warming = None
        if not session.page or session.page.is_closed() or not session.page.url.endswith("#Contact/create"):
            await session.open_browser()

    async def fill_form(self, session, draft):
        # Only retry an unsaved create form. Never replay Save, update or delete.
        for attempt in range(2):
            try:
                if attempt:
                    session.status = "Reopening contact form"
                    await session.open_browser()
                else:
                    await self.ensure_form(session)
                session.status = "Checking draft"
                form_state.track(session.page, self.cleared)
                await fill(session.page, draft)
                return
            except BrowserError:
                if attempt:
                    raise

    async def review(self, session):
        if self.pending_create is not None:
            self.ticket = None
            self.ask(session, "Should I start a new contact? Say no to keep the current draft.")
            return
        if self.pending_field:
            self.ticket = None
            self.ask(session, self.follow_up())
            return
        if self.detail_error:
            self.ticket = None
            self.ask(session,"Please repeat the field and corrected value before reviewing, or cancel.")
            return
        if self.awaiting_phone:
            self.ask(session, "Please say the mobile number or say skip phone.")
            return
        if self.pending_last or self.pending_email:
            self.ticket = None
            self.ask(session, "Please answer the pending correction before reviewing.")
            return
        self.pending_email = None
        self.pending_create = None
        self.ticket = None
        if self.operation in {"update","delete"} and self.draft:
            try:
                await contact_commands.review(session)
            except Exception:
                self.say("The record could not be verified. Cancel and reopen it.")
            return
        if not self.draft:
            if self.operation == "create" and self.fields:
                await self.prepare(session, self.fields.copy())
            else:
                self.ask(session, self.follow_up())
            return
        if self.operation=="create" and session.page and (
                session.page.is_closed() or not session.page.url.endswith("#Contact/create")):
            await self.prepare(session, self.fields.copy())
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
            if self.operation in {"update","delete"}:
                await contact_commands.commit(session)
                return
            if not await submit(session.page, self.draft, "save " + self.draft.email):
                raise RuntimeError()
            session.status = "Verifying saved record"
            url = await verify(session.page, self.draft)
            if isinstance(url,str):
                session.owned[url] = self.draft
                session.selected = url
                self.operation = "view"
                self.draft = None
                self.locked = False
            session.status = "Saved and verified"
            self.say("I reopened the record and verified the details. You can inspect it in the browser view.")
        except DraftChanged:
            self.locked = False
            self.ticket = None
            session.status = "Form changed"
            self.say("The form changed before Save. Nothing was submitted. Please correct the details and review again.")
        except Exception:
            if self.operation in {"update","delete"}:
                session.status = "Change unverified"
                self.say("I couldn't verify the change. Check the CRM manually. I won't retry.")
                return
            session.status = "Save unverified"
            self.say("I couldn't verify the save. Check Contacts before trying again. I won't retry.")
