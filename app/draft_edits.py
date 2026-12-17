"""Bounded revision history and explicit operations on one unsaved contact."""
import re
from collections import deque

from app.contact_fields import DetailError, validate
from app.email_input import parse_email
from app.form_questions import FIELDS, LOOKUP, NAMES
from app.phone_input import digits
from app.spoken_details import NAME, spelled_name

UNDO = re.compile(r"(?:undo(?: (?:that|it|(?:the |my )?(?:last )?(?:edit|change)))?|go back|change (?:it|that) back|use the previous (?:one|value)|same as before)", re.I)
REDO = re.compile(r"redo(?: (?:that|it|(?:the )?last change))?", re.I)
TARGET = rf"(?:(?:the|his|her|their|my) )?({FIELDS})"
CLEAR = re.compile(rf"(?:clear|remove|erase|delete|blank out) {TARGET}(?: field)?|leave {TARGET} blank", re.I)
RESTORE = re.compile(rf"(?:restore|bring back|use (?:the )?(?:previous|old|original)) {TARGET}|(?:change|put) {TARGET} back", re.I)
PART = re.compile(rf"(?:(?:change|set|update|replace|correct|add) )?{TARGET} (?:to|is|as|with|would be) (.+)", re.I)
SPLIT = re.compile(
    rf"(?:,\s*(?:and )?| and )(?:then )?(?=(?:(?:change|set|update|replace|correct|add) )?"
    rf"(?:(?:the|his|her|their|my) )?(?:{FIELDS}) (?:to|is|as|with|would be) )", re.I)


def value_for(key, raw):
    if key in {"first","last"}:
        value = spelled_name(raw)
        if not re.fullmatch(NAME, value):
            raise DetailError(f"Give one clear {NAMES[key]} or edit that name separately.")
        return value
    if key == "email":
        address = parse_email(raw)
        if not address or address[1]:
            raise DetailError("Repeat the whole correction with a full email, saying “at” before the domain.")
        return address[0]
    if key == "phone":
        value = digits(raw)
        if not value or len(value)>36:
            raise DetailError("Please repeat the correction with the phone digits one at a time.")
        return value
    return validate(key, raw)


def batch(request, fields):
    """Validate all explicit edits before mutating the draft."""
    parts = SPLIT.split(request)
    if len(parts)<2:
        return None
    matches = [PART.fullmatch(part) for part in parts]
    if not matches[0]:
        return None
    result = {}
    for part, match in zip(parts,matches):
        if not match:
            raise DetailError("Repeat each correction with a field and a value.")
        key = LOOKUP[match[1].lower()]
        if key in result:
            raise DetailError(f"I heard two values for {NAMES[key]}. Which should I use?")
        if re.search(r"\band (?:then |save|submit|delete|clear|change|set|update|add)\b", match[2], re.I):
            raise DetailError("Please give the other instruction separately.")
        result[key] = value_for(key, match[2])
        if part.lower().startswith("add ") and key in {"teams","accounts"}:
            result[key] = validate(key, tuple(dict.fromkeys((*fields.get(key,()), *result[key]))))
    return result


class Revisions:
    def __init__(self):
        self.past = deque(maxlen=20)
        self.future = deque(maxlen=20)

    def remember(self, before, after):
        if before != after:
            if before:
                self.past.append(before.copy())
            self.future.clear()

    def move(self, request, fields):
        source, target = (self.future,self.past) if REDO.fullmatch(request) else (self.past,self.future)
        if not source:
            raise DetailError("There’s no earlier edit to undo." if source is self.past else "There’s nothing to redo.")
        target.append(fields.copy())
        return source.pop()

    def edit(self, request, fields):
        clear, restore = CLEAR.fullmatch(request), RESTORE.fullmatch(request)
        if not (clear or restore):
            return batch(request, fields)
        label = next(g.lower() for g in (clear or restore).groups() if g)
        if label=="address":
            raise DetailError("Which part of the address? Say street, city, state, postal code or country.")
        key = LOOKUP[label]
        if clear:
            if key=="last":
                raise DetailError("The last name is required. What should replace it?")
            if not fields.get(key):
                raise DetailError(f"I don’t have a {NAMES[key]} in this draft.")
            return {key: () if key in {"teams","accounts"} else ""}
        if "original" in request.lower():
            if self.past.maxlen == len(self.past):
                raise DetailError("The original value may be older than my history. Please repeat it.")
            previous = [f[key] for f in self.past if f.get(key)]
        else:
            previous = [f[key] for f in self.past if f.get(key) and f[key]!=fields.get(key)]
        if not previous:
            raise DetailError(f"There’s no earlier {NAMES[key]} to restore.")
        return {key:previous[0 if "original" in request.lower() else -1]}
