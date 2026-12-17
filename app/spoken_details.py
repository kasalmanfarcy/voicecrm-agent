"""Extract explicitly labelled name fields while preserving the user's spelling."""
import re

NAME = r"[^\W\d_][\w’'-]{0,49}"
PREFIX = r"(?:(?:my|his|her|their|the|our) )?"
IS = r"(?:(?:is|would be|will be) )?"
LABELS = re.compile(
    rf"{PREFIX}(?:first )?name {IS}({NAME})[, ]+(?:and )?{PREFIX}(?:last name|surname) {IS}({NAME})", re.I)
PAIR = re.compile(
    rf"{PREFIX}first and last names? (?:is |are |would be )?(?P<same>(?:the )?same[, ]+)?({NAME}) (?:and )?({NAME})", re.I)
FULL = re.compile(rf"{PREFIX}(?:full )?name (?:is|would be|will be) ({NAME}) ({NAME})", re.I)
SUBMIT = re.compile(r"(?:(?:and then|then|please|go ahead and) )*(?:submit|save)(?: (?:it|this|the contact|the form))?(?: please)?",re.I)


def labelled_name(text):
    text = re.sub(r"\bfirst name is first name is\b", "first name is", text, flags=re.I)
    text = re.sub(r"\band then last name\b", "and last name", text, flags=re.I)
    match = LABELS.fullmatch(text) or FULL.fullmatch(text)
    if match:
        return match[1], match[2], False
    short = re.fullmatch(rf"({NAME})[, ]+and {PREFIX}(?:last name|surname) {IS}({NAME})",text,re.I)
    if short:
        return tuple(word.capitalize() if word.islower() else word for word in short.groups()) + (False,)
    pair = PAIR.fullmatch(text)
    if pair:
        return pair[2], pair[3], bool(pair["same"])
    return None


def email_and_phone(text):
    """Split two labelled values in either order. Keep ambiguous email separate."""
    from app.email_input import parse_email
    from app.phone_input import digits

    labels = list(re.finditer(
        r"\b(?P<label>e-?mail(?: addresses| address)?|(?:mobile|cell|phone|telephone)(?: number)?)"
        r"\b(?: is| would be| to)?[,: ]+",text,re.I))
    if len(labels)!=2 or labels[0].start()!=0:
        return None
    values={}
    for match,end in zip(labels,(labels[1].start(),len(text))):
        key="email" if match["label"].lower().startswith("e") else "phone"
        values[key]=re.sub(r"[, ]+(?:and )?(?:then )?(?:his |her |the )?$","",text[match.end():end],flags=re.I)
    if len(values)!=2:
        return None
    raw = values["email"]
    # A speech recognizer can join “at” to the domain. Never silently strip it.
    repaired = re.sub(r"(?<=\s)at(?=[a-z0-9-]+\.)", "at ", raw, flags=re.I)
    address = parse_email(repaired)
    phone = digits(values["phone"])
    return (address[0] if address else None,
            bool(address and (address[1] or repaired!=raw)),
            phone if phone and len(phone)<=36 else None)


def strip_intro(text):
    return re.sub(
        r"^(?:(?:hi|hello|hey|actually|wait|sorry|um+|uh+|please|can you|could you|would you|help me|"
        r"i want to|i'd like to|(?:i|we) would like to|we want to)[, ]+)+",
        "", text, flags=re.I).strip()


FORM_REQUEST = re.compile(
    r"(?:create (?:a )?(?:new )?contact (?:so |and )?)?"
    r"(?:open|show(?: me)?|see|view|bring up) (?:(?:the|my|this|current|new) )*"
    r"(?:(?:contact )?(?:form|frm)(?: page)?|contact page(?: form)?|page|open i want to see|i want to see)", re.I)


def field_request(request):
    """Identify a request missing its value before matching generic 'add'."""
    from app.contact_fields import ALIASES
    match = re.fullmatch(
        r"(?:add|set|enter|update|change|correct|replace|edit|fill in) "
        r"(?:(?:a|an|the|his|her|their|my) )?(.+?)(?: to| please)?", request, re.I)
    if match:
        return {**ALIASES, "first name":"first", "last name":"last", "surname":"last",
                "email":"email", "email address":"email"}.get(match[1].lower())


def bare_answer(request):
    # Don't treat an interruption or another command as free-form field data.
    return not re.search(
        r"^(?:yes|no|ok|okay|thanks|stop|skip|wait|hold on|cancel|pause|resume|save|submit|"
        r"confirm|continue|review|repeat|start|create|new contact|add|edit|read|find|show|open|"
        r"change|update|correct|remove|delete|replace|set|what|which|how|who|why|where|can|"
        r"could|would|should|does|did|tell|explain|give me|do|is|are|help|first name|last name|email|mobile|phone|birthday)\b|@",
        request, re.I)


def spelled_name(value):
    if re.fullmatch(r"[a-z](?:[ -][a-z]){2,24}", value, re.I):
        return re.sub("[ -]", "", value).capitalize()
    return value


def simple_creation(request):
    """Unambiguous two-part names, optionally followed by a complete address."""
    from app.email_input import parse_email
    match = re.fullmatch(
        rf"(?:create|add|make) (?:(?:a )?(?:new )?contact (?:named |called |for )?)?"
        rf"({NAME}) ({NAME})(?:(?: with |, | )(?:(?:an )?email (?:of |is )?)?(.+))?", request, re.I)
    if not match or any(word.lower() in {
        "a","an","the","new","contact","contacts","for","me","my","his","her","their","name",
        "account","opportunity","task","team","lead","deal","phone","mobile","email","and","please",
        "first","last","another","with","is","to","all","user","meeting","note","report","address"
    } for word in match.groups()[:2]):
        return None
    values = {"first":match[1], "last":match[2]}
    if match[3]:
        address = parse_email(match[3])
        if not address or address[1]:
            return None
        values["email"] = address[0]
    return values


def name_correction(request, fields):
    """Resolve a relative correction only when the old value identifies one field."""
    match = re.fullmatch(
        rf"(?:(?:can|could|should) we )?(?:use|put|make it) ({NAME}) (?:as|for) "
        r"(?:(?:the|his|her|their) )?(first|last) name(?: instead)?", request, re.I)
    if match and bare_answer(match[1]):
        return match[2].lower(), match[1]
    match = re.fullmatch(rf"(?:change|replace) ({NAME}) (?:to|with) ({NAME})(?: instead)?", request, re.I)
    if match and bare_answer(match[2]):
        keys = [k for k in ("first","last") if fields.get(k,"").casefold()==match[1].casefold()]
        if len(keys) == 1:
            return keys[0], match[2]
    return None
