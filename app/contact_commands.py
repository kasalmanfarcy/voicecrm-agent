"""Explicit single-record commands. The model never selects a record or grants approval."""
import re
from secrets import token_urlsafe

from app.browser import records
from app.browser.contacts import DraftChanged, check_form, fill, submit, verify
from app.providers import Turn
from app.email_input import parse_email
from app.contact_fields import summary, DetailError

READ = re.compile(r"(?:find|show|read|look up|open|get|search for)(?: me)?(?: the)?(?: contact)? (.+)", re.I)
WRITE = re.compile(r"(delete|remove|edit|update|change)(?: the)?(?: contact)? (.+)", re.I)
PATCH = re.compile(r"(?:(?:change|update|set|correct) )?(?:(?:the|his|her|their) )?(first name|last name|email(?: address)?|(?:mobile|phone)(?: number)?) (?:to|is) (.+)",re.I)
CURRENT = {"it","this","this contact","that contact","the contact","current contact","the current contact","contact","this record"}


def describe(contact):
    return ", ".join(filter(None, (f"{contact.first} {contact.last}", contact.email, contact.phone, summary(vars(contact)))))


def resolve(session, target):
    if target.casefold() in CURRENT:
        return [session.selected] if session.selected in session.owned else []
    return [url for url,c in session.owned.items() if target.casefold() in {
        f"{c.first} {c.last}".strip().casefold(), c.email.casefold()}]


def question(chat, session, answer):
    chat.say(answer)
    session.status = "Waiting for details"


async def route(session, text):
    chat = session.chat
    clean = re.sub(r"^(?:please |can you |could you )+", "", text.strip(" .!?"), flags=re.I)
    if chat.operation=="update" and chat.pending_email:
        address, chat.pending_email = chat.pending_email, None
        if clean.lower() in {"yes","yes please","correct","use it"}:
            clean = "change email to " + address
        elif clean.lower() in {"no","keep it","no thanks"}:
            question(chat,session,"Email unchanged. Which detail should I edit?")
            return True
    if chat.operation == "create" and chat.fields:
        if re.match(r"^(delete|remove)\b",clean,re.I):
            question(chat,session,"I can only change one new contact draft at a time. Say Cancel to discard it before removing a saved record.")
            return True
        if READ.fullmatch(clean) and not re.search(r"\b(how|draft|details|field)\b", clean, re.I):
            question(chat, session, "Cancel or finish the draft first, then ask me to find a contact.")
            return True
        return False
    if chat.operation == "view" and re.match(r"^(?:create|add|make|start over)\b",clean,re.I):
        chat.reset_record()
        chat.history = [("You",text)]
        session.selected = None
        if clean.lower()=="start over":
            question(chat,session,"What’s the new contact’s name?")
            chat.awaiting_name=True
            return True
        return False
    if chat.operation in {"update","delete"} and clean.lower() in {"review","continue","yes","yes please"}:
        await chat.review(session)
        return True
    if chat.operation == "delete":
        chat.say("Deletion is paused. Say Review to check the contact again, or Cancel to keep it.")
        return True
    read = READ.fullmatch(clean)
    write = WRITE.fullmatch(clean)
    patch = PATCH.fullmatch(clean)
    if not (read or write or patch):
        if chat.operation in {"view","update"}:
            chat.say("Say “read this contact”, “change first name to Maya”, or “delete this contact”.")
            return True
        return False
    if read and re.search(r"\bhow\b",clean,re.I):
        return False
    if patch and chat.operation == "create":
        return False
    action, target = ("read",read[1]) if read else ("update","this") if patch else write.groups()
    action = action.lower()
    if not patch and action in {"change","edit","update"}:
        pair = re.fullmatch(r"(.+?)(?:'s|’s)? (?:and (?:set |change )?)?((?:first name|last name|mobile|phone|email) to .+)",target,re.I)
        if pair:
            target, patch = pair[1], PATCH.fullmatch(pair[2])
    if chat.operation=="update" and (not patch or target.lower() not in CURRENT):
        question(chat,session,"Finish or cancel the pending edit first.")
        return True
    if re.search(r"\b(all|every|everyone|everything|both|and|contacts)\b",target,re.I):
        question(chat, session, "I can only work with one contact at a time. Give me an exact full name.")
        return True
    urls = resolve(session,target)
    if not urls and action=="read" and target.lower() in CURRENT and session.selected:
        urls=[session.selected]
    if not urls and action=="read" and target.lower() not in CURRENT:
        if not re.fullmatch(r"[\w’' -]{2,100}",target):
            question(chat,session,"Please give me the exact full name to search the shared demo.")
            return True
        session.selected = None
        chat.reset_record()
        session.status="Searching Contacts"
        await session.open_browser(list_only=True)
        urls=await records.search(session.page,target)
    if len(urls)!=1:
        if len(urls)>1:
            msg="Several contacts match. Use the email of a contact you created here."
        elif action=="read":
            msg="I couldn’t find an exact match. Please check the full name."
        else:
            msg="I can only edit or remove contacts created and verified in this session. Give me the full name or email."
        question(chat,session,msg)
        return True
    url=urls[0]
    if not session.page or session.page.is_closed():
        await session.open_browser(list_only=True)
    page=session.page
    if action=="read":
        contact=await records.read(page,url)
        chat.reset_record()
        chat.operation="view"
        session.selected=url
        if url in session.owned:
            previous=session.owned[url]
            if summary(vars(previous)):
                await records.check_original(page,url,previous)
                contact=previous
        chat.fields=vars(contact).copy()
        session.status="Contact opened"
        chat.say("I found "+describe(contact)+".")
        return True
    original=session.owned[url]
    if action in {"delete","remove"}:
        chat.operation="delete"
        chat.draft=original
        chat.fields=vars(original).copy()
        session.selected=url
        await review(session)
        return True
    if chat.operation!="update":
        await records.edit(page,url,original)
        session.selected=url
        chat.operation="update"
        chat.fields=vars(original).copy()
        chat.draft=None
    if not patch:
        question(chat,session,"Which detail should I change? Say “change email to” followed by the address.")
        return True
    key=patch[1].lower().split()[0]
    if key=="mobile":
        key="phone"
    value=patch[2]
    if key=="email":
        parsed=parse_email(value)
        if parsed and parsed[1]:
            chat.pending_email = parsed[0]
            question(chat,session,f"Did you mean {parsed[0]}? Say yes to put it in the form or repeat the address.")
            return True
        if not parsed:
            question(chat,session,"Please repeat “change email to” and include the word at before the domain.")
            return True
        value=parsed[0]
    if key in {"first","last"} and not re.fullmatch(r"[^\W\d_][\w ’'-]{0,49}",value):
        question(chat,session,"Please spell the name again.")
        return True
    change=Turn(action="draft",**{key:value})
    draft=records.Contact(**(chat.fields|change.details()))
    await check_form(page,chat.draft or original,url)
    await fill(page,draft,url)
    chat.fields=vars(draft).copy()
    chat.draft=draft
    await review(session)
    return True


async def update_details(session,patch):
    chat=session.chat
    url=session.selected
    if url not in session.owned:
        raise DetailError("I can only edit contacts created in this session.")
    original=session.owned[url]
    if chat.operation=="view":
        await records.edit(session.page,url,original)
        chat.operation="update"
        chat.fields=vars(original).copy()
        chat.draft=None
    draft=records.Contact(**(chat.fields|patch))
    try:
        await check_form(session.page,chat.draft or original,url)
        await fill(session.page,draft,url)
    except DetailError:
        # Recover the last approved set of inputs after a partial link selection.
        await records.edit(session.page,url,original)
        if chat.draft:
            await fill(session.page,chat.draft,url)
        raise
    chat.draft=draft
    chat.fields=vars(draft).copy()
    await review(session)


async def review(session):
    chat=session.chat
    if chat.pending_field or chat.awaiting_phone or chat.pending_email or chat.detail_error:
        chat.ticket = None
        chat.ask(session, chat.follow_up())
        return
    url=session.selected
    original=session.owned[url]
    if chat.operation=="delete":
        await records.check_original(session.page,url,original)
        chat.say(f"Remove {describe(original)} from the shared CRM? Say “confirm delete” or cancel.")
    else:
        await check_form(session.page,chat.draft,url)
        if original==chat.draft:
            question(chat, session, "Nothing changed. What would you like to edit?")
            return
        chat.say(f"Change {describe(original)} to {describe(chat.draft)}? Say “confirm update” or cancel.")
    session.status="Review "+chat.operation
    chat.ticket=token_urlsafe(16)


async def commit(session):
    chat=session.chat
    if chat.pending_field or chat.awaiting_phone or chat.pending_email or chat.detail_error:
        chat.locked = False
        chat.ticket = None
        chat.ask(session, chat.follow_up())
        return
    url=session.selected
    original=session.owned[url]
    if chat.operation=="delete":
        await records.remove(session.page,url,original)
        del session.owned[url]
        session.selected=None
        chat.reset_record()
        session.status="Deletion verified"
        chat.say("I removed the contact and checked that the record is no longer available.")
    else:
        # Re-read the saved version on a separate page without disturbing the draft.
        probe=await session.context.new_page()
        try:
            await records.check_original(probe,url,original)
        finally:
            await probe.close()
        if not await submit(session.page,chat.draft,"save "+chat.draft.email,url):
            raise DraftChanged()
        if session.page.url!=url or await verify(session.page,chat.draft)!=url:
            raise RuntimeError("Unexpected record")
        session.owned[url]=chat.draft
        session.status="Update verified"
        chat.say("I reopened the updated contact and verified "+describe(chat.draft)+".")
        chat.operation="view"
        chat.draft=None
    chat.locked=False
