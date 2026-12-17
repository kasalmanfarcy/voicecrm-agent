import unittest
from unittest.mock import AsyncMock, patch

from app import form_questions as form
from app.main import Session
from app.providers import Turn


class FormQuestions(unittest.IsolatedAsyncioTestCase):
    def test_every_supported_field(self):
        self.assertEqual(set(form.HELP), set(form.NAMES))
        for key, label in form.NAMES.items():
            with self.subTest(field=key):
                self.assertEqual(form.local_answer(f"Explain the {label} field", {}), form.HELP[key])
                reply = form.local_answer(f"Is {label} required", {})
                self.assertIn("required" if key == "last" else "optional", reply)
                self.assertIn("Example", form.local_answer(f"Read back the {label}", {key:"Example"}))

    async def test_interruptions_preserve_pending_field(self):
        session = Session()
        session.open_browser = AsyncMock()
        chat = session.chat
        with patch("app.agent.interpret") as model, patch("app.agent.fill", new_callable=AsyncMock) as fill:
            await chat.respond("Create Ava Example with ava@example.com", session)
            old = chat.ticket
            original = chat.fields.copy()
            await chat.respond("Change the city", session)
            for text, expected in [
                ("Is it required?", "optional"),
                ("Can you tell me a joke", "EspoCRM"),
                ("What email did you enter?", "ava@example.com"),
                ("What is the postal code for?", "ZIP"),
                ("Show me the mobile number", "don’t have"),
                ("What else is missing?", "required fields are present"),
                ("Send an email to Ava", "EspoCRM"),
                ("Plan a weekend getaway for me", "EspoCRM"),
                ("Which groups have we chosen so far?", "don’t have"),
                ("Create a new opportunity", "EspoCRM"),
            ]:
                await chat.respond(text,session)
                self.assertIn(expected, chat.history[-1][1])
                self.assertEqual(chat.fields, original)
                self.assertEqual(chat.pending_field,"city")
                self.assertIsNone(chat.ticket)
            fill.assert_awaited_once()
            await chat.respond("Bangalore",session)
            self.assertEqual(chat.fields,original | {"city":"Bangalore"})
            self.assertTrue(chat.ticket)
            self.assertNotEqual(old,chat.ticket)
            model.assert_not_called()

    async def test_model_cannot_edit_via_question(self):
        session = Session()
        chat = session.chat
        chat.fields = {"first":"Ava","last":"Example","teams":("Sales","Support")}
        result = Turn(action="form_question",question_type="value",question_field="teams",
                      first="Other",teams=("Finance",))
        with patch("app.agent.interpret",return_value=(result,"Groq")) as model:
            await chat.respond("Remind me which groups we picked",session)
            model.assert_awaited_once()
        self.assertIn("Sales, Support",chat.history[-1][1])
        self.assertEqual(chat.fields["first"],"Ava")
        self.assertIsNone(chat.ticket)
