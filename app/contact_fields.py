"""Supported contact details, local validation and spoken field commands."""
import re
from datetime import date, datetime

TEXT = {"birthday":"birthday", "street":"addressStreet", "city":"addressCity",
        "state":"addressState", "postal":"addressPostalCode", "country":"addressCountry",
        "description":"description"}
LINK = {"accounts":"accounts", "assigned":"assignedUser", "teams":"teams"}
LABELS = {**{key:key for key in (*TEXT,*LINK)}, "assigned":"assigned user", "postal":"postal code"}
LIMITS = {"street":250,"postal":30,"description":2000,"birthday":60}
ALIASES = {"date of birth":"birthday","birth date":"birthday","birthday":"birthday",
           "address":"street","street address":"street","street":"street","city":"city",
           "state":"state","province":"state","zip code":"postal","postal code":"postal",
           "postcode":"postal","pin code":"postal","country":"country","description":"description",
           "assigned user":"assigned","assignee":"assigned","team":"teams","teams":"teams",
           "account":"accounts","accounts":"accounts"}


class DetailError(ValueError):
    pass


def birthday(raw):
    value = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "",raw,flags=re.I)
    value = re.sub(r"\b(?:the|of)\b|,", " ",value,flags=re.I)
    value = " ".join(value.split())
    formats = ["%Y-%m-%d","%B %d %Y","%b %d %Y","%d %B %Y","%d %b %Y"]
    numeric = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})",value)
    if numeric:
        a,b = map(int,numeric.groups()[:2])
        if a!=b and max(a,b)<=12:
            raise DetailError("Which month did you mean? Say the birthday with the month name and year.")
        value = "/".join(numeric.groups())
        formats.append("%d/%m/%Y" if a>12 else "%m/%d/%Y")
    for fmt in formats:
        try:
            result=datetime.strptime(value,fmt).date()
        except ValueError:
            continue
        if result>date.today():
            raise DetailError("The birthday is in the future. What date should I use?")
        return result.isoformat()
    raise DetailError("Please give a valid birthday with a year, like August 15, 1998.")


def validate(key,value):
    if key not in LABELS:
        raise DetailError("Please specify a supported field.")
    if key in LINK and key!="assigned":
        entries=value if isinstance(value,(list,tuple)) else re.split(r"\s*(?:,|\band\b)\s*",value,flags=re.I)
        if not 1<=len(entries)<=6 or any(not x.strip() or len(x)>120 for x in entries):
            raise DetailError("Please give one to six exact names.")
        return tuple(dict.fromkeys(x.strip() for x in entries))
    if not isinstance(value,str) or not value.strip() or len(value)>LIMITS.get(key,120):
        raise DetailError(f"Please give a shorter, nonempty {LABELS[key]}.")
    return birthday(value) if key=="birthday" else value.strip()


def summary(fields):
    return ", ".join(f"{label}: {', '.join(fields[k]) if isinstance(fields[k],(list,tuple)) else fields[k]}"
                     for k,label in LABELS.items() if fields.get(k))


def parse_details(text):
    """Single commands and explicitly labelled corrections. Leave free prose to extraction."""
    raw = re.sub(r"^(?:please |can you |could you |and then )+", "", text.strip(" .!?"),flags=re.I)
    if re.fullmatch(r"(?:set|change|update|add) (?:the |a )?("+"|".join(ALIASES)+r")",raw,re.I):
        raise DetailError("Please include the field and its value, for example “set city to Bangalore”.")
    assign=re.fullmatch(r"assign (?:this contact |him |her |it |them )?to (?:the )?(.+?)( team)?",raw,re.I)
    if assign:
        return {"teams" if assign[2] else "assigned":assign[1]}
    link=re.fullmatch(r"(?:link|associate) (?:him|her|this contact|it) (?:with|to) (?:the account )?(.+)",raw,re.I)
    if link:
        return {"accounts":link[1]}
    team=re.fullmatch(r"add (?:him|her|this contact|it) to (?:the )?(.+?) teams?",raw,re.I)
    if team:
        return {"teams":team[1]}
    pattern = (r"(?:(?:set|change|update|correct|add|replace|enter) )?(?:(?:the|a|his|her|their|my) )?"
               r"("+ "|".join(ALIASES)+r") (?:is |to |as |would be |saying |of )?(.+)")
    parts=re.split(r"(?:,\s*|\s+and\s+)(?=(?:then )?(?:set |change |update |add )?(?:a |the |his |her )?(?:"+
                   "|".join(ALIASES)+r") )",raw,flags=re.I)
    result={}
    for part in parts:
        match=re.fullmatch(pattern,re.sub("^then ","",part,flags=re.I),re.I)
        if not match:
            return {}
        key=ALIASES[match[1].lower()]
        if key in result:
            raise DetailError(f"I heard two values for {LABELS[key]}. Which should I use?")
        value=match[2]
        if key!="description" and re.search(r"\band (?:then |change |set |add |update |save|delete|cancel)",value,re.I):
            return {}
        if match[1].lower()=="address" and value.count(",")==4:
            result.update(zip(("street","city","state","country","postal"),map(str.strip,value.split(","))))
        else:
            result[key]=value
    return result
