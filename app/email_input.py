"""Recognize a single spoken address and flag an inferred @ for confirmation."""
import re

COMMAND = re.compile(
    r"(?:update|change|set|replace|correct|add) (?:(?:the|my|his|her|their) )?"
    r"e-?mail(?: address)?(?: (?:to|with|is))?(?: (.*))?", re.I)
ADDRESS = re.compile(
    r"([a-z0-9_+-]+(?:\.[a-z0-9_+-]+)*)"
    r"(\s*@\s*| )"
    r"((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,})", re.I)


def parse_email(request):
    command = COMMAND.fullmatch(request)
    raw = (command[1] or "") if command else request
    # Some speech engines transcribe the spoken label "email" as "ML".
    raw = re.sub(r"^(?:(?:his|her|their|my|the) )?(?:e-?mail|mail|ml)(?: addresses| address)?(?: is| would be)?[, ]+(?=.+(?:@| at|[.]))", "", raw, flags=re.I)
    repaired = re.sub(r"(?<=\s)at(?=[a-z0-9-]+[.])", "at ", raw, flags=re.I)
    inferred = repaired != raw
    raw = re.sub(r"\s+at\s+", "@", repaired, flags=re.I)
    raw = re.sub(r"\s+dot\s+|\s*\.\s*", ".", raw, flags=re.I)
    match = ADDRESS.fullmatch(raw)
    if not match or len(match[1]) > 64 or len(raw) > 150:
        return ("", False) if command else None
    return f"{match[1]}@{match[3]}".lower(), inferred or "@" not in match[2]


# Split the name from an address before asking the model to interpret noisy speech.
SPOKEN_CREATE = re.compile(
    r"(?:create|add|make) "
    r"(?:(?:a |the )?(?:new )?contact[, ]+)?"
    r"(?:(?:my |our |the |their |his |her )?name (?:would be|is) |named |called |for )?"
    r"(?P<name>[^\W\d_][\w'’-]{0,49}(?: [^\W\d_][\w'’-]{0,49})?)"
    r"[, ]+(?:(?:and then |and )?(?:the |their |his |her )?"
    r"(?:e-?mail(?: address)?|even) (?:would be |is )?|with )"
    r"(?P<address>.+)", re.I)


def spoken_create(request):
    match = SPOKEN_CREATE.fullmatch(request)
    if not match:
        return None
    names = match["name"].split()
    if any(word.casefold() in {"a","the","new","contact","account","lead","opportunity","name","user","task","deal"} for word in names):
        return None
    raw = match["address"]
    if not re.fullmatch(r"[\w.+@' -]+", raw) or re.search(r"\b(?:and|phone|mobile|then|cancel|save)\b",raw,re.I):
        return None
    address = parse_email(raw)
    if address and not address[1]:
        return None  # Standard explicit addresses follow the normal extraction path.
    return dict(zip(("first", "last"), names)), address[0] if address else None
