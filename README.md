# VoiceCRM

Create, find, update and remove individual EspoCRM contacts by voice or text. The browser view streams live from Playwright. Use fictional data only.

## Docker quick start

Put the provider settings from [.env.example](.env.example) in a private local `.env` file. Compose passes the provider settings to the server at runtime. Keep `PUBLIC_ORIGIN` empty for local HTTP. Use either Compose or the Python command below on port 8016.

```sh
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:8016/healthz
```

Open [VoiceCRM](http://127.0.0.1:8016/). Select **Headphones** for spoken interruptions or **Speakers** for turn-taking. With speakers, press **Stop** or **Esc** to interrupt. Try “Create a contact”, give a name, then ask “What is Accounts for?” before giving an email. Say “Change the city”, give a city, and ask to review. Stop with `docker compose down` after ending your sessions.

## Hosting

- Build the Dockerfile as one always-on Linux service with one worker. Route HTTPS and secure WebSocket upgrades for `/live` to the same instance. Preserve the original Host and Origin headers. The container listens on `PORT` (default 8080). Use `/healthz` for health checks. It tests the browser connection without allocating a visitor session.
- Set `PUBLIC_ORIGIN` to the exact HTTPS origin, for example `https://voice.example.org`. Use the host's secret manager for `GROQ_API_KEY` and `NVIDIA_API_KEY`. Do not include keys in URLs, images or public build logs. Require TLS at the proxy and restrict direct access to the container.
- Four in-memory sessions share one Chromium process. A slot is reserved when the live viewer connects. Fetching the landing page alone does not use a slot. Each has a separate browser context. Idle viewers disconnect after 15 minutes. Refresh within two minutes to resume. Restarting the container clears sessions. The app limits each session to 45 requests for conversation turns, walkthroughs or review per rolling minute. Configure the hosting edge to limit new connections and requests to the landing page to protect visitor slots.
- Use a separate staging hostname to run the [public release checks](REQUIREMENTS.md#public-release-checks). Never share a localhost URL as the application link.

## Local Python quick start

Use Python 3.12. Set server keys as described in Phase 3. The sample walkthrough works without credentials.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/playwright install chromium
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8016
```

Open [the local viewer](http://127.0.0.1:8016/). Choose voice or text, or select Start walkthrough for a sample draft.

## Voice commands

Use the same session throughout. Spoken approvals have a two-second interruption window and expire 15 seconds after speech starts. The expanded browser panel also has a Stop control. The buttons submit immediately. Commands are in English.

| Goal | What to say | Separate spoken approval |
| --- | --- | --- |
| Create | Create Ava Example with ava at example dot com | Confirm save |
| Read | Read this contact, or Find Ava Example | None |
| Update | Change first name to Maya, or Update Ava Example email to maya at example dot com | Confirm update |
| Delete | Delete this contact, or Delete Maya Example | Confirm delete |
| Pause or discard | Stop, Review, Cancel | None |

The shared demo allows exact full-name lookup. Use the full email to distinguish two contacts created in this session. Update and delete require an exact ID from a creation verified by this session. A contact selected by name alone never grants write access. Cancel clears the selection. Session expiry or a server restart loses the in-memory ID list. Contact readouts can be audible to people nearby.

The local lifecycle test uses Chromium with synthetic voice events and an intercepted browser fixture. It tests creating, reading, correcting, updating, cancelling, deleting, wrong approvals and cross-session denial. Live lookup was exercised without modifying the public CRM. Before public release, test updates, deletion dialogs and post-delete verification on an isolated CRM tenant. Browser readback cannot provide atomic concurrency protection. Do not use this local demo with production data.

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
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8016
```

Open [VoiceCRM](http://127.0.0.1:8016/) and select **Start walkthrough**. The server streams compressed screenshots of a real Playwright page. The walkthrough fills a fictional draft. Only explicit confirmation can submit it. Stop interrupts automation. Restart replaces the draft. End session releases the browser context.

Use separate browser profiles for independent viewers. Each session accepts one viewer at a time. Reload within two minutes to recover the page after disconnect. An interrupted automation job stays paused and must be restarted. Up to four sessions share one local process. Restarting the server clears all sessions. EspoCRM itself is public and shared. Keep this development server on loopback.

## Phase 3 · Typed assistant

Groq is the primary tool-calling provider. Set GROQ_API_KEY in the local .env file or server environment. The legacy grokapikey name is accepted. GROQ_MODEL defaults to openai/gpt-oss-20b via Groq. The Start walkthrough button requires no model calls. The Docker configuration is described above.

Set NVIDIA_API_KEY (legacy name nvidia) for fallback. Groq receives the latest message, recent conversation and draft. If Groq fails, only the current message goes to NVIDIA’s nemotron-3.5-decision-8b systemone endpoint. Its binary decision gates a local parser for simple names, emails, phone numbers and explicit field corrections. Use fictional data only.

Type “Create Ava Example with ava@example.com”, then “Change first name to Maya”. Questions pause approval. Review checks the draft again. Cancel discards it. Confirmation is consumed once. A verified save returns to the contact view. An uncertain write stops further changes in the session. Run `.venv/bin/python -m scripts.check_agent` for typed input or `.venv/bin/python -m scripts.check_conversation` for simulated speech on the live CRM. Both cancel the draft before saving.

## Phase 4 · Voice

Open http://127.0.0.1:8016 in a browser with Web Speech recognition and synthesis (try desktop Chrome). The default **Speakers** mode pauses recognition during replies and resumes after a 450 ms echo buffer. Press Stop or Esc to interrupt and wait for Listening. Select **Headphones** before starting voice for hands-free interruptions with headphones. Select **Start voice**, grant microphone access and wait for Listening. The browser may process audio through its speech provider. Only fictional details belong in this shared demo.

1. Say “Create Ava Example with ava at example dot com.” Watch the form and check the transcript.
2. With headphones, interrupt a reply with “Change first name to Maya.” Ask “What is Accounts?” and say “Review” to resume.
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

### Pauses and new contacts

Speech fragments ending in cues such as “can you create” get an extra 1.5 seconds for a continuation. Stop and Cancel remain immediate. If a draft is open, a new creation request asks before discarding it. Say “No” to keep it or “Yes, John Smith” to start fresh. This answer cannot save a contact. The new draft requires separate review and confirmation.

### Contact fields and spoken numbers

On the US public demo the Name group has a required marker. Client-side validation specifically requires Last Name. First Name, Accounts, Email, Phone, Address, Birthday, Description, Assigned User and Teams can be left at their defaults. VoiceCRM supports these fields plus the primary mobile number. See the examples below. Say “Last name is Example” and “skip email” to use only the required field.

Try “Add a mobile number, our number is 235467”, then “I want to change phone” and “five four six three two seven”. The assistant retains the draft and revokes the earlier approval while waiting for the replacement. Review the digits before saving. The CRM accepted six digits in a client-side check with the network write blocked. Server acceptance and real-world number validity were not tested.

### Full contact form

Use the Fields and voice examples menu under the draft. Try these commands one at a time or combine explicitly labeled fields.

- “Set birthday to August 15, 1998.” Numeric dates with two possible interpretations require a month name.
- “Set street to 24 Example Road, city Bangalore, state Karnataka, country India, postal code 560001.”
- “Change city to Mumbai and set description to Interested in training.”
- “Set account to BFQA Acme Corp.”
- “Set assigned user to Jack Adams.”
- “Set teams to Sales and Marketing.” Use “Add team Sales” to extend the draft list. Setting a list replaces it.

Linked names must match existing records. The shared demo changes over time. If a match fails, repeat the field with the full name. Check the entire draft, including any assignment, before confirming. The app reads the form back before approval and reopens edit mode to verify requested extra fields after a write. No live write with extended fields has been performed. Browser tests use simulated speech and an isolated CRM fixture. The live form check used blocked writes. Arbitrary speech recognition errors, pagination and alternative locales remain limitations.

## Vercel deployment check

The repository selects the container runtime in `vercel.json` so the Dockerfile installs Chromium and its libraries. Deploy from the repository root. Set `PUBLIC_ORIGIN` to the exact production HTTPS origin and configure the two provider keys in Vercel's production environment. Leave install, build and output overrides unset.

After deployment verify `/healthz` returns HTTP 200 with `ready` true, then open the production domain and check that the viewer connects to `/live`. Preview domains will fail host validation when the production origin is configured. Test reconnects and a full draft before sharing. Browser state is local to one process and cannot follow a connection to a different instance.

## Unsaved contact corrections

Say “Change first name to Mia and set city to Leeds” to apply a combined edit. “Undo that” restores the preceding draft and “Redo” reapplies the whole turn. “Use the previous city” restores just the city. “Clear birthday” removes an optional value. The server keeps up to 20 earlier drafts in memory for one new contact. Start a new contact to reset that history. Undo cannot reverse a submitted write.

Ask “List the fields on this form” or “What phone types are available?” to query the current browser controls. Dropdown discovery is read-only. The server checks supported controls for native validation errors and length limits before approval. Linked records still require an exact match.

After a lost viewer connection, the client attempts to reconnect three times without replaying commands. Resume voice manually and review the draft before confirming. A changed server instance can lose the in-memory session. A transient browser error during a create-form fill can trigger one fresh form attempt. Submitted writes are never automatically retried.

Run the expanded no-save smoke test with the current local Docker viewer running. It uses simulated recognition callbacks against the live public CRM.

```sh
CHECK_REVISIONS=1 .venv/bin/python -m scripts.check_conversation
```
