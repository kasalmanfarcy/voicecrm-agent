import asyncio
import json
import urllib.request

from app.config import GROQ_MODEL, groq_api_key, nvidia_api_key


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(url, key, body):
    request = urllib.request.Request(url, json.dumps(body).encode(), {
        "Authorization": "Bearer " + key, "Content-Type": "application/json",
        "User-Agent": "VoiceCRM"})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=12) as response:
        return json.load(response)


def decide(text):
    return post("https://integrate.api.nvidia.com/v1/systemone", nvidia_api_key(), {
        "model": "nvidia/nemotron-3.5-decision-8b", "state": text,
        "questions": {"draft": {"type": "noul", "instructions":
            "Is this a request to create or correct one draft contact, or an answer supplying contact details?",
            "criteria": {"true": "Preparing a draft only", "false": "Other actions, questions or ambiguous intent"}}}})


from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["draft", "accounts", "required", "review", "guide", "clarify", "unsupported"]
    first: str = Field(default="", max_length=50)
    last: str = Field(default="", max_length=50)
    email: str = Field(default="", max_length=150)
    phone: str = Field(default="", max_length=30)

    @model_validator(mode="after")
    def validate_inputs(self):
        if self.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", self.email):
            raise ValueError("Invalid email")
        if self.phone and not re.fullmatch(r"\+?[\d ()-]{7,29}", self.phone):
            raise ValueError("Invalid phone")
        return self


def reconcile(turn, text):
    """Keep literal fields from unambiguous commands even if a tool omits them."""
    if turn.action != "draft":
        return turn
    name = r"[^\W\d_][\w'’-]*"
    create = re.fullmatch(
        rf"(?:create|add) (?:a contact (?:named )?)?({name}) ({name})(?: with |, | )([^\s@]+@[^\s@]+\.[^\s@]+)",
        text.rstrip("."), re.I)
    if create and create[1].lower() not in {"a", "the", "contact"}:
        return Turn(action="draft", first=create[1], last=create[2], email=create[3])
    change = re.fullmatch(rf"(?:wait,? )?change (?:the )?(first|last) name to ({name})[.]?", text, re.I)
    if change:
        return Turn(action="draft", **{change[1].lower(): change[2]})
    return turn


def groq(text, fields, history):
    prompt = """Call route once. Only support preparing one new fictional EspoCRM contact.
draft: extract ONLY fields explicitly supplied in the latest message, including corrections or answers.
Never invent missing details. For a question about Accounts use accounts, required fields use required,
current draft use review, how to create a contact use guide. Ambiguous corrections use clarify.
Other operations including submitting, deleting and editing existing records are unsupported."""
    response = post("https://api.groq.com/openai/v1/chat/completions", groq_api_key(), {
        "model": GROQ_MODEL, "temperature": 0, "messages": [{"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps({"draft": fields, "history": history[-6:], "latest": text})}],
        "tools": [{"type": "function", "function": {"name": "route", "description": "Classify request",
                   "parameters": Turn.model_json_schema()}}], "tool_choice": "required"})
    call, = response["choices"][0]["message"]["tool_calls"]
    if call["function"]["name"] != "route":
        raise ValueError("Unknown tool")
    turn = Turn.model_validate_json(call["function"]["arguments"])
    turn = reconcile(turn, text)
    if any(v != fields.get(k) and v.casefold() not in text.casefold()
           for k, v in turn.model_dump(exclude={"action"}).items()):
        raise ValueError("Unconfirmed details")
    return turn


def backup(text, fields):
    answer = decide(text)["answers"]["draft"]["probabilities"]
    if answer["yes"] <= answer["no"]:
        return Turn(action="clarify")
    email = r"[^\s@]+@[^\s@]+\.[^\s@]+"
    if re.fullmatch(email, text):
        return Turn(action="draft", email=text)
    if re.fullmatch(r"\+?[\d ()-]{7,29}", text):
        return Turn(action="draft", phone=text)
    match = re.fullmatch(r"change (first name|last name|email|phone) to (.+)", text, re.I)
    if match:
        return Turn(action="draft", **{match[1].lower().split()[0]: match[2]})
    match = re.fullmatch(r"(?:create (?:a contact (?:named )?)?)?([\w'-]+) ([\w'-]+)(?:(?:, | with | )("+email+r"))?", text, re.I)
    if match:
        return Turn(action="draft", first=match[1], last=match[2], email=match[3] or "")
    return Turn(action="clarify")


async def interpret(text, fields, history):
    try:
        return await asyncio.wait_for(asyncio.to_thread(groq, text, fields, history), 12), "Groq"
    except (OSError, ValueError, KeyError, IndexError, TypeError, RuntimeError):
        return await asyncio.wait_for(asyncio.to_thread(backup, text, fields), 15), "NVIDIA"
