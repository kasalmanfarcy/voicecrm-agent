import re
from dataclasses import dataclass
from secrets import token_hex
from urllib.parse import urlsplit

from playwright.async_api import Page, expect

DEMO = "https://demo.us.espocrm.com/"


@dataclass(frozen=True)
class Contact:
    first: str
    last: str
    email: str
    phone: str = ""

    @classmethod
    def synthetic(cls):
        return cls("VoiceCRM", "TestUser", f"voicecrm.test+{token_hex(5)}@example.com")


def require_route(url, pattern):
    parts = urlsplit(url)
    if not url.startswith(DEMO) or not re.fullmatch(pattern, parts.fragment):
        raise RuntimeError(f"Unexpected CRM route: {url}")


async def open_form(page: Page):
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


async def check_form(page, draft):
    require_route(page.url, "Contact/create")
    values = [await field.input_value() for field in inputs(page, bool(draft.phone))]
    if draft.phone and re.sub(r"\D", "", values[-1]) == re.sub(r"\D", "", draft.phone):
        values[-1] = draft.phone
    actual = Contact(*values)
    if actual != draft:
        raise DraftChanged("Draft changed. Review the form again before saving.")


async def fill(page, draft):
    require_route(page.url, "Contact/create")
    fields = inputs(page, bool(draft.phone))
    for field, value in zip(fields, (draft.first, draft.last, draft.email, draft.phone)[:len(fields)], strict=True):
        await field.fill(value)
        await field.blur()
    await check_form(page, draft)


async def submit(page, draft, approval):
    if approval != f"save {draft.email}":
        return False
    save = page.get_by_role("button", name="Save", exact=True)
    await save.click(trial=True)
    await check_form(page, draft)
    await save.click(timeout=3000)
    return True


async def verify(page, draft):
    route = r"Contact/view/[a-zA-Z0-9_-]+"
    await page.wait_for_url(re.compile("#" + route + "$"), wait_until="domcontentloaded")
    record = page.url
    require_route(record, route)
    await page.reload(wait_until="domcontentloaded")
    main = page.locator("#main")
    for value in filter(None, (f"{draft.first} {draft.last}", draft.email)):
        await expect(main.get_by_text(value, exact=True).first).to_be_visible(timeout=60000)
    if draft.phone:
        phone = main.locator('.field[data-name="phoneNumber"]')
        await expect(phone).to_be_visible(timeout=15000)
        if re.sub(r"\D", "", draft.phone) != re.sub(r"\D", "", await phone.inner_text()):
            raise RuntimeError("Phone mismatch")
    if page.url != record:
        raise RuntimeError("Record changed during verification")
    return record
