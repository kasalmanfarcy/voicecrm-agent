"""Read known controls from the current contact form, never execute page-provided instructions."""
from weakref import WeakKeyDictionary

from app.contact_fields import DetailError, TEXT, LINK
from app.form_questions import NAMES

# Track explicit removals through review and the last check immediately before Save.
_cleared = WeakKeyDictionary()


def track(page, keys):
    if page is not None:
        _cleared[page] = frozenset(keys)


def cleared(page, key):
    return key in _cleared.get(page, ())


async def inspect_form(page):
    names = {value:key for key,value in {**TEXT, **LINK}.items()}
    names.update(firstName="first", lastName="last", emailAddress="email", phoneNumber="phone",
                 salutationName="salutation", assignedUserName="assigned")
    return await page.locator("#main").evaluate("""(root, names) => {
      const controls = {};
      for (const el of root.querySelectorAll('input:not([type=hidden]), textarea, select')) {
        const group=el.closest('.field')?.dataset.name;
        let key=names[el.dataset.name] || names[group];
        if(el.placeholder==='First Name') key='first';
        if(el.placeholder==='Last Name') key='last';
        if(key==='phone' && el.tagName==='SELECT') key='phone_type';
        if(key==='phone' && !el.classList.contains('phone-number')) continue;
        if(!key || typeof key!=='string') continue;
        const select=el.tagName==='SELECT';
        controls[key]={
          required:el.required || el.getAttribute('aria-required')==='true',
          disabled:el.disabled || el.readOnly,
          limit:el.maxLength || -1,
          invalid:(el.willValidate && !el.validity.valid) || el.getAttribute('aria-invalid')==='true',
          options:select ? Array.from(el.options).filter(o=>o.value && !o.disabled)
              .map(o=>o.text.trim().slice(0,50)).slice(0,20) : []
        };
      }
      return controls;
    }""", names)


async def validate_form(page, draft, *, before=False):
    controls = await inspect_form(page)
    for key, state in controls.items():
        if key not in NAMES:
            continue
        value = getattr(draft,key)
        label = NAMES[key]
        if key not in LINK and state["disabled"] and (value or cleared(page,key)):
            raise DetailError(f"The {label} field is read-only on this form.")
        if key not in LINK and state["limit"]>0 and len(value)>state["limit"]:
            raise DetailError(f"The form allows {state['limit']} characters for {label}. Please shorten it.")
        if draft.last and key not in LINK and state["required"] and not value:
            raise DetailError(f"This form requires a {label}. What should I use?")
        if not before and draft.last and state["invalid"]:
            raise DetailError(f"EspoCRM flagged the {label} field. Please check that value.")
