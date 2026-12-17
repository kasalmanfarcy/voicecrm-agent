import re
from dataclasses import dataclass
from secrets import token_hex
from urllib.parse import urlsplit

from playwright.async_api import Page, expect
from app.browser import details, form_state
from app.contact_fields import DetailError, LABELS

DEMO = "https://demo.us.espocrm.com/"


@dataclass(frozen=True)
class Contact:
    first: str
    last: str
    email: str
    phone: str = ""
    birthday: str = ""
    street: str = ""
    city: str = ""
    state: str = ""
    postal: str = ""
    country: str = ""
    description: str = ""
    assigned: str = ""
    accounts: tuple[str, ...] = ()
    teams: tuple[str, ...] = ()

    @classmethod
    def synthetic(cls):
        return cls("VoiceCRM", "TestUser", f"voicecrm.test+{token_hex(5)}@example.com")


def require_route(url, pattern):
    parts = urlsplit(url)
    if not url.startswith(DEMO) or not re.fullmatch(pattern, parts.fragment):
        raise RuntimeError(f"Unexpected CRM route: {url}")


async def open_list(page: Page):
    await page.goto(DEMO, wait_until="domcontentloaded")
    login = page.get_by_role("button", name="Login", exact=True)
    contacts = page.locator('a[href="#Contact"]:visible').first
    await login.or_(contacts).first.wait_for()
    if await login.is_visible():
        require_route(page.url, "")
        await login.click()
    await contacts.click()
    create = page.get_by_role("link", name=re.compile("Create Contact$"))
    await create.wait_for()
    require_route(page.url, "Contact")
    return create


async def open_form(page: Page):
    create = await open_list(page)
    await create.click()
    await page.get_by_placeholder("First Name", exact=True).wait_for()
    require_route(page.url, "Contact/create")


def inputs(page, phone=False):
    main = page.locator("#main")
    fields = (main.get_by_placeholder("First Name", exact=True),
            main.get_by_placeholder("Last Name", exact=True),
            main.locator('.field[data-name="emailAddress"] input[type=email]'))


    if phone:
        return fields + (main.locator('.field[data-name="phoneNumber"] input.phone-number'),)
    return fields


class DraftChanged(RuntimeError):
    pass


async def check_form(page, draft, record=None):
    if record:
        require_route(record, r"Contact/view/[a-zA-Z0-9_-]+")
        if page.url != record:
            raise DraftChanged("Record changed")
    else:
        require_route(page.url, "Contact/create")
    values = [await field.input_value() for field in inputs(page, bool(draft.phone) or form_state.cleared(page,"phone"))]
    if draft.phone and re.sub(r"\D", "", values[-1]) == re.sub(r"\D", "", draft.phone):
        values[-1] = draft.phone
    actual = Contact(*values)
    try:
        await form_state.validate_form(page, draft)
        await details.check(page,draft)
    except DetailError as exc:
        raise DraftChanged(str(exc)) from exc
    if actual != Contact(draft.first,draft.last,draft.email,draft.phone):
        raise DraftChanged("Draft changed. Review the form again before saving.")


async def fill(page, draft, record=None):
    if record:
        if page.url != record:
            raise DraftChanged("Record changed")
    else:
        require_route(page.url, "Contact/create")
    await form_state.validate_form(page, draft, before=True)
    fields = inputs(page, bool(draft.phone) or form_state.cleared(page,"phone"))
    for field, value in zip(fields, (draft.first, draft.last, draft.email, draft.phone)[:len(fields)], strict=True):
        if draft.phone and field is fields[-1]:
            await field.fill("")
            await field.press_sequentially(value)
        else:
            await field.fill(value)
        await field.blur()
    await details.apply(page,draft)
    await check_form(page, draft, record)


async def submit(page, draft, approval, record=None):
    if approval != f"save {draft.email}":
        return False
    save = page.get_by_role("button", name="Save", exact=True)
    await save.click(trial=True)
    await check_form(page, draft, record)
    await save.click(timeout=3000)
    if record:
        await save.wait_for(state="hidden", timeout=15000)
    return True


async def verify(page, draft):
    route = r"Contact/view/[a-zA-Z0-9_-]+"
    await page.wait_for_url(re.compile("#" + route + "$"), wait_until="domcontentloaded")
    record = page.url
    require_route(record, route)
    await page.reload(wait_until="domcontentloaded")
    main = page.locator("#main")
    for value in filter(None, (f"{draft.first} {draft.last}".strip(), draft.email)):
        await expect(main.get_by_text(value, exact=True).first).to_be_visible(timeout=60000)
    if draft.phone:
        phone = main.locator('.field[data-name="phoneNumber"]')
        await expect(phone).to_be_visible(timeout=15000)
        if re.sub(r"\D", "", draft.phone) != re.sub(r"\D", "", await phone.inner_text()):
            raise RuntimeError("Phone mismatch")
    if page.url != record:
        raise RuntimeError("Record changed during verification")
    if any(getattr(draft,k) for k in LABELS):
        await verify_details(page,record,draft)
    return record


async def verify_details(page,record,draft):
    # Reopening edit mode exposes all fields including collapsed address components.
    await page.locator('#main [data-action="edit"]:visible').first.click(timeout=10000)
    await page.get_by_placeholder("First Name",exact=True).wait_for(timeout=10000)
    try:
        await check_form(page,draft,record)
    finally:
        await page.get_by_role("button",name="Cancel",exact=True).first.click(timeout=5000)
        await page.locator('#main [data-action="edit"]:visible').first.wait_for(timeout=8000)
