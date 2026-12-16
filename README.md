# VoiceCRM

Guide a visitor through contact creation in EspoCRM by voice or text. The browser view streams live from Playwright. Use fictional data only.

## Local quick start

Use Python 3.12. Set server keys as described in Phase 3. The sample walkthrough works without credentials.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/playwright install chromium
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8006
```

Open [the local viewer](http://127.0.0.1:8006/). Choose voice or text, or select Start walkthrough for a sample draft.

## Phase 1 · Standalone browser automation

Python 3.12 and Playwright drive the shared US EspoCRM demo in a visible Chromium window. No model key is needed.

Run from the repository root.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/playwright install chromium
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m scripts.test_contact_creation
```

Tests intercept requests with a local form fixture. The final command uses the live public demo. Leave the browser untouched while it runs. Check the generated synthetic name and unique email. Press Enter to cancel or type the exact approval displayed in the terminal to create one public test record.

The script checks the draft again, clicks Save once and expects a contact detail route. It reloads that page to check the name and email. If verification fails, check Contacts for the generated email before trying again. Local failure screenshots in artifacts/ can include shared demo data. Keep them private.

See [workflow notes](docs/phase-0.md) for scope and assumptions.

## Phase 1 verification

On 16 December 2026 the headed script opened the US demo, filled a synthetic contact, checked the form values and submitted once after approval. It reloaded the resulting contact page and matched both the full name and email. The shared demo may reset, so each run uses a new email.

Three local Chromium tests cover cancellation, an edit after approval and a simulated save followed by reload. Voice and model integration are outside this milestone.

## Phase 2 · Local live viewer

Install the updated requirements and Chromium as above, then run one server process from the repository root.

```sh
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8006
```

Open [VoiceCRM](http://127.0.0.1:8006/) and select **Start walkthrough**. The server streams compressed screenshots of a real Playwright page. The walkthrough fills a fictional draft. Only explicit confirmation can submit it. Stop interrupts automation. Restart replaces the draft. End session releases the browser context.

Use separate browser profiles for independent viewers. Each session accepts one viewer at a time. Reload within two minutes to recover the page after disconnect. An interrupted automation job stays paused and must be restarted. Up to four sessions share one local process. Restarting the server clears all sessions. EspoCRM itself is public and shared. Keep this development server on loopback.

## Phase 3 · Typed assistant

Groq is the primary tool-calling provider. Set GROQ_API_KEY in the local .env file or server environment. The legacy grokapikey name is accepted. GROQ_MODEL defaults to openai/gpt-oss-20b via Groq. The Start walkthrough button requires no model calls. Hosted deployment remains a later phase.

Set NVIDIA_API_KEY (legacy name nvidia) for fallback. Groq receives the latest message, recent conversation and draft. If Groq fails, only the current message goes to NVIDIA’s nemotron-3.5-decision-8b systemone endpoint. Its binary decision gates a local parser for simple names, emails, phone numbers and explicit field corrections. Use fictional data only.

Type “Create Ava Example with ava@example.com”, then “Change first name to Maya”. Questions pause approval. Review checks the draft again. Cancel discards it. Confirm writes to the shared demo once and locks the session against repeat submissions. End the session and refresh to begin again. The live smoke test runs with `.venv/bin/python -m scripts.check_agent` and cancels the draft before saving.

## Phase 4 · Voice

Open http://127.0.0.1:8006 in a browser with Web Speech recognition and synthesis (try desktop Chrome). Use headphones. Select **Start voice**, grant microphone access and wait for Listening. The browser may process audio through its speech provider. Only fictional details belong in this shared demo.

1. Say “Create Ava Example with ava at example dot com.” Watch the form and check the transcript.
2. Interrupt a reply with “Change first name to Maya.” Ask “What is Accounts?” and say “Review” to resume.
3. Say “Cancel draft” to discard. To deliberately create a public test record, check all details and say exactly “Confirm save”. Speaking again or pressing Stop during the two-second countdown cancels the pending approval. After dispatch, the app verifies the outcome and cannot undo the write.
4. End voice releases recognition. Hiding the tab also turns voice off. Text input remains available if the browser lacks speech support or permission is denied.

Tests simulate recognition and synthesis. Real speech accuracy, echo handling, browser permissions and latency depend on the device. The local viewer test uses a fixture and mocks final submission and verification for voice.

## Phases 5 and 6 · Reviewer experience and evaluation

The welcome screen offers voice or text. The activity timeline tracks navigation, form checks, interruptions and verification. Select Expand for a larger view. Ask for guidance to open the blank form. When asked for an email, supply fictional data or say “skip email”.

Run the regression suite and offline scenarios separately from the live check.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m scripts.evaluate
```

The offline evaluator starts a temporary loopback server and intercepts CRM requests. It writes [scenario results](eval_runs/local.json), including measured times and Save clicks. The optional live command `.venv/bin/python -m scripts.check_agent` needs the local server and model credentials. It prepares, corrects and cancels a draft. See [live test notes and limits](eval_runs/live.md).
