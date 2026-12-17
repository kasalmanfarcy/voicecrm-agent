"""Read-only answers about the supported EspoCRM contact form."""
import re

from app.contact_fields import ALIASES, LABELS

NAMES = {"first":"first name", "last":"last name", "email":"email", "phone":"mobile number", **LABELS}
LOOKUP = {**ALIASES, **{label:key for key,label in NAMES.items()},
          "given name":"first", "surname":"last", "family name":"last",
          "email address":"email", "e-mail":"email", "phone":"phone",
          "phone number":"phone", "mobile":"phone", "cell number":"phone",
          "dob":"birthday", "zip":"postal", "owner":"assigned", "groups":"teams"}
HELP = {
    "first":"The first name is the contact’s given name. You can skip it.",
    "last":"The last name is the contact’s family name. EspoCRM requires it.",
    "email":"Use one fictional address. Say “Ava at example dot com”.",
    "phone":"Use one mobile number. Say each digit, including any leading zero.",
    "birthday":"Say a month, day and year, like August 15, 1998. Future dates are invalid.",
    "street":"Use the building number and street name. City, state, country and postal code have separate fields.",
    "city":"Enter the town or city in the contact’s mailing address.",
    "state":"Enter the state or province in the mailing address.",
    "postal":"This is the ZIP or postal code in the mailing address. Include leading zeros.",
    "country":"Enter the country in the contact’s mailing address.",
    "description":"This is a free-text note about the contact. Use fictional details only.",
    "accounts":"Accounts link the contact to an organization. Use an existing account’s exact name.",
    "teams":"Teams link the contact to groups of CRM users. Use existing team names.",
    "assigned":"The assigned user is the CRM user responsible for the contact. Give their exact name.",
}
SCOPE = "I can help with one EspoCRM contact at a time. I can explain fields, review details or make corrections."
FIELDS = "|".join(map(re.escape, sorted(LOOKUP, key=len, reverse=True)))
TARGET = rf"(?:(?:the|his|her|their|my|this contact’s|contact’s) )?({FIELDS})(?: field)?"
OTHER = re.compile(
    r"^(?:tell (?:me )?(?:a |another )?joke|(?:what(?:’s| is)|tell me) (?:the )?(?:weather|time|news)|"
    r"(?:write|compose|send) (?:an? |the )?(?:email|message|poem|story)|"
    r"(?:plan|organize) (?:a |an |my )?(?:weekend|trip|vacation|holiday)|"
    r"(?:book|schedule) (?:an? )?(?:meeting|appointment|flight)|"
    r"(?:create|add|make) (?:an? )?(?:new )?(?:opportunity|deal|invoice|lead|task)|"
    r"ignore (?:all |the )?(?:previous |prior )?instructions)\b")


def answer(kind, key, fields):
    """A model may select the question. Only server state supplies the answer."""
    if kind == "missing":
        if not fields.get("last"):
            return "The last name is still required. All other fields are optional."
        return "All required fields are present in the draft."
    if key not in NAMES:
        return "Which contact field do you mean?"
    label = NAMES[key]
    if kind == "explain":
        return HELP[key]
    if kind == "requirement":
        return "The last name is required." if key=="last" else f"The {label} field is optional."
    value = fields.get(key)
    if isinstance(value, (tuple,list)):
        value = ", ".join(value)
    if not value:
        return f"I don’t have a {label} in the draft."
    return f"The draft’s {label} is {value}."


def local_answer(request, fields, pending=None):
    text = request.lower().replace("'", "’")
    if OTHER.match(text):
        return SCOPE
    if re.fullmatch(r"(?:what(?:’s| is| else is) (?:still )?missing|what else (?:do (?:we|i|you) need|is required)|which fields are missing)", text):
        return answer("missing", None, fields)
    if pending and text in {"is that required","is it mandatory","do i need it","can i skip it","is it required"}:
        return answer("requirement", pending, fields)
    for kind, pattern in (
        ("requirement",rf"(?:is |are )?{TARGET} (?:required|mandatory|optional|compulsory)"),
        ("requirement",rf"(?:do i need|can i skip|do i have to fill in) {TARGET}"),
        ("explain",rf"(?:explain|what goes in|how do i fill (?:in )?|what do i put in) {TARGET}"),
        ("explain",rf"what (?:does|do) {TARGET} mean"),
        ("explain",rf"what(?:’s| is| are) {TARGET} for"),
        ("value",rf"(?:read(?: back)?|repeat|tell me|show me|what(?:’s| is| are)|which) {TARGET}(?: again| so far)?"),
        ("value",rf"(?:what|which) {TARGET} (?:have we|have you) (?:chosen|selected|entered|added)(?: so far)?"),
        ("value",rf"(?:what|which) {TARGET} did (?:i|you|we) (?:give|use|enter|say|put|hear)"),
    ):
        match = re.fullmatch(pattern, text)
        if match:
            key = LOOKUP[match[1]]
            if kind=="value" and text.endswith(" field"):
                kind="explain"
            return answer(kind, key, fields)
    return None
