import re
from playwright.async_api import expect
from app.browser.contacts import DEMO, Contact, DraftChanged, check_form, require_route, verify_details
from app.contact_fields import LABELS

ROUTE = r"Contact/view/[a-zA-Z0-9_-]+"


async def open_record(page, url):
    require_route(url, ROUTE)
    if page.url == url:
        await page.reload(wait_until="domcontentloaded")
    else:
        await page.goto(url, wait_until="domcontentloaded")
    await page.locator('#main [data-action="edit"]:visible').first.wait_for(timeout=15000)
    if page.url != url:
        raise DraftChanged("Wrong record")


async def search(page, query):
    require_route(page.url, "Contact")
    searchbox = page.locator('#main input[type=search][data-name=textFilter]')
    await searchbox.fill(query)
    # Observe completion of the UI filter before reading results. Never query the API directly.
    async with page.expect_response(lambda r: r.url.startswith(DEMO) and
                                    "/Contact?" in r.url and r.request.method == "GET",
                                    timeout=15000) as response:
        await searchbox.press("Enter")
    result = await response.value
    await result.finished()
    if not result.ok:
        raise RuntimeError("Search failed")
    links = page.locator('#main a[href^="#Contact/view/"]:visible')
    await links.first.or_(page.get_by_text(re.compile(r"^No (?:Data|Results)", re.I)).first).first.wait_for(timeout=8000)
    matches = {}
    for link in await links.all():
        name = (await link.inner_text()).strip()
        if name.casefold() == query.casefold():
            href = await link.get_attribute("href")
            url = page.url.split("#")[0] + href
            require_route(url, ROUTE)
            matches[url] = name
    return list(matches)


async def read(page, url):
    await open_record(page, url)
    async def field(name):
        node = page.locator(f'#main .field[data-name="{name}"]').first
        await node.wait_for(timeout=10000)
        value = (await node.inner_text()).strip()
        return "" if value in {"None", "—", "-"} else value
    name = await field("name")
    first, _, last = name.partition(" ")
    if not last:
        first, last = "", first
    return Contact(first, last, await field("emailAddress"), await field("phoneNumber"))


async def check_original(page, url, original):
    actual = await read(page, url)
    if (actual.first+" "+actual.last != original.first+" "+original.last or
            actual.email != original.email or
            re.sub(r"\D", "", actual.phone) != re.sub(r"\D", "", original.phone)):
        raise DraftChanged("Record changed since last verification")
    if any(getattr(original,k) for k in LABELS):
        await verify_details(page,url,original)


async def edit(page, url, original):
    await check_original(page, url, original)
    await page.locator('#main [data-action="edit"]:visible').first.click()
    await page.get_by_placeholder("First Name", exact=True).wait_for(timeout=10000)
    await check_form(page, original, url)


async def remove(page, url, original):
    await check_original(page, url, original)
    await page.locator("#main button.dropdown-toggle.dropdown-item-list-button:visible").first.click()
    await page.locator("#main .dropdown-menu:visible").get_by_text("Remove", exact=True).click(timeout=4000)
    dialog = page.locator(".modal:visible")
    await expect(dialog).to_contain_text(re.compile("remove|delete", re.I))
    if page.url != url:
        raise DraftChanged("Record changed")
    await dialog.get_by_role("button", name=re.compile("^(Remove|Yes|Delete)$")).click(timeout=4000)
    await page.wait_for_url(re.compile("#Contact$"), timeout=15000)
    # Require explicit absence when reopening this exact ID, not an empty list.
    await page.goto(url, wait_until="domcontentloaded")
    await expect(page.get_by_text(re.compile(r"not found|does not exist|has been removed", re.I)).first).to_be_visible(timeout=12000)
