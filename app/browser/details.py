"""EspoCRM US English form controls. Never resolve relationship names through an API."""
import re
from datetime import date
from weakref import WeakKeyDictionary
from playwright.async_api import expect, TimeoutError
from app.browser.form_state import cleared
from app.contact_fields import TEXT, LINK, LABELS, DetailError

# Bind approvals to the linked IDs, including equal display names.
_snapshots = WeakKeyDictionary()


def text_input(page,key):
    return page.locator(f'#main :is(input,textarea)[data-name="{TEXT[key]}"]')


def relation(page,key):
    return page.locator(f'#main .field[data-name="{LINK[key]}"]')


def display(key,value):
    return date.fromisoformat(value).strftime("%m/%d/%Y") if key=="birthday" and value else value


def normalize(text):
    return " ".join(text.split()).casefold()


async def selected(page,key):
    field=relation(page,key)
    if key=="assigned":
        name=await field.locator('input[data-name=assignedUserName]').input_value(timeout=4000)
        uid=await field.locator('input[data-name=assignedUserId]').input_value(timeout=4000)
        return [(normalize(name),uid)] if uid else []
    return await field.locator('.list-group-item[data-id]').evaluate_all(
        r"""items=>items.map(item=>[item.innerText.trim().replace(/\s+/g,' ').toLowerCase(),item.dataset.id])""")


async def select_exact(page,key,name):
    field=relation(page,key)
    modal=page.locator(".modal:visible")
    await field.locator('[data-action=selectLink]').click(timeout=5000)
    try:
        search=modal.locator('input[type=search][data-name=textFilter]')
        await search.wait_for(timeout=10000)
        rows=modal.locator('tbody tr[data-id]')
        await rows.first.or_(modal.get_by_text(re.compile("^No (Data|Results)",re.I)).first).first.wait_for(timeout=10000)
        await search.fill(name)
        entity={"teams":"Team","accounts":"Account","assigned":"User"}[key]
        async with page.expect_response(lambda r: r.request.method=="GET" and
                r.url.split("?")[0].endswith("/"+entity),timeout=12000) as reply:
            await search.press("Enter")
        response=await reply.value
        if not response.ok:
            raise DetailError(f"Couldn’t search {LABELS[key]}. Please try again.")
        await response.finished()
        exact=modal.locator('td[data-name=name] a').filter(has_text=re.compile(
            r"^\s*"+re.escape(name)+r"\s*$",re.I))
        try:
            await exact.first.wait_for(timeout=3500)
        except TimeoutError:
            raise DetailError(f"I couldn’t find an exact {LABELS[key]} match for {name}. Please give the full name.") from None
        if await exact.count()!=1 or await modal.get_by_text("Show more",exact=True).first.is_visible():
            raise DetailError(f"I can’t uniquely identify {name}. Please specify a unique {LABELS[key]} name.")
        uid=await exact.get_attribute("data-id")
        if not uid:
            raise DetailError("I couldn’t verify the selection.")
        await exact.click(timeout=4000)
        await modal.wait_for(state="hidden",timeout=5000)
        if key=="assigned":
            await expect(field.locator('input[data-name=assignedUserId]')).to_have_value(uid,timeout=5000)
        else:
            await expect(field.locator('.list-group-item[data-id]').filter(
                has_text=re.compile(re.escape(name),re.I)).first).to_be_visible(timeout=5000)
        if (normalize(name),uid) not in map(tuple,await selected(page,key)):
            raise DetailError("The selected record didn’t match. Please repeat its name.")
    finally:
        if await modal.count()==1:
            cancel=modal.locator('button[data-name=cancel]')
            if await cancel.is_visible():
                await cancel.click(timeout=3000)


async def apply(page,draft):
    _snapshots.pop(page,None)
    for key in TEXT:
        value=getattr(draft,key)
        if not value and not cleared(page,key):
            continue
        node=text_input(page,key)
        target=display(key,value)
        if await node.input_value(timeout=5000)!=target:
            if key=="birthday":
                await node.fill("")
                if target:
                    await node.press_sequentially(target)
            else:
                await node.fill(target)
            await node.blur()
    for key in LINK:
        value=getattr(draft,key)
        if not value and not cleared(page,key):
            continue
        wanted=(value,) if key=="assigned" and value else value
        names={normalize(item) for item in wanted}
        current=await selected(page,key)
        if key=="assigned" and not value and current:
            await relation(page,key).locator('[data-action=clearLink]').click(timeout=4000)
            await expect(relation(page,key).locator('input[data-name=assignedUserId]')).to_have_value("",timeout=4000)
        if key!="assigned":
            for old,uid in current:
                if old not in names:
                    if not re.fullmatch(r"[\w-]+",uid):
                        raise DetailError("Invalid linked record.")
                    row=relation(page,key).locator(f'.list-group-item[data-id="{uid}"]')
                    await row.locator('[data-action=clearLink]').click(timeout=4000)
                    await row.wait_for(state='detached',timeout=4000)
        for name in wanted:
            if normalize(name) not in {n for n,_ in current}:
                await select_exact(page,key,name)
    await check(page,draft,remember=True)


async def check(page,draft,remember=False):
    for key in TEXT:
        value=getattr(draft,key)
        if (value or cleared(page,key)) and await text_input(page,key).input_value(timeout=4000)!=display(key,value):
            raise DetailError(f"The {LABELS[key]} field doesn’t match. Please correct it.")
    ids={}
    for key in LINK:
        value=getattr(draft,key)
        if not value and not cleared(page,key):
            continue
        wanted=(value,) if key=="assigned" and value else value
        current=await selected(page,key)
        if sorted(normalize(n) for n in wanted)!=sorted(n for n,_ in current):
            raise DetailError(f"The {LABELS[key]} selection changed. Please check it.")
        ids[key]=sorted(uid for _,uid in current)
    if remember:
        _snapshots[page]=ids
    elif page in _snapshots and _snapshots[page]!=ids:
        raise DetailError("A linked record changed. Please check the selection.")
