"""Parse a phone-only turn without guessing missing digits or a country code."""
import re

DIGITS = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"))
DIGITS["oh"] = "0"
LABEL = re.compile(
    r"(?:(?:please|can you|could you|i want to|i need to|and then|add|change|update|set|correct|replace|the|a|my|our|his|her|their|this) )*"
    r"(?:mobile|cell|phone|telephone|number)(?: (?:a|phone|number|our|my|his|her|the|is|to|would be|with))*"
    r"(?: (.*))?", re.I)


def digits(raw):
    parts = re.sub(r"[().,\s-]+", " ", raw.lower().replace("+"," + ")).split()
    result = ""
    repeat = 1
    for word in parts:
        if word in {"+","plus"} and not result:
            result = "+"
        elif word in {"double","triple"} and repeat == 1:
            repeat = 2 if word == "double" else 3
        else:
            token = DIGITS.get(word,word)
            if not re.fullmatch("[0-9]+",token) or (repeat > 1 and len(token)!=1):
                return None
            result += token * repeat
            repeat = 1
    return result if repeat == 1 and result not in {"","+"} else None


def phone_turn(text, waiting):
    clean = re.sub(r"[,\s]+"," ",text.strip(" .!?")).strip()
    match = LABEL.fullmatch(clean)
    if match:
        return digits(match[1] or "") or ""
    if waiting:
        return digits(clean)
    return None
