# VoiceCRM • Phase 0 walkthrough

16 December 2026 · Public demo · English (US)

## What the reviewer sees

[Cedric's sample](https://supercedric.com/demos/sample-crm) redirected to [Acme](https://supercedric.com/d/acme-2). The lobby offered language selection, Start the demo, Start without a microphone and a transcript disclosure. Inspection ended at the lobby. No conversation was initiated.

Offer voice and typed entry on the first screen. Explain microphone use before access. Show the actual browser alongside short spoken steps. Keep Stop visible. Avoid storing transcripts by default.

## Observed EspoCRM path

[EspoCRM](https://www.espocrm.com/demo/) describes this as demonstration only. The [US instance](https://demo.us.espocrm.com/) explicitly warns that it is shared. Use fictional data only. Isolated browser sessions still share CRM records.

| Action | Evidence before continuing | Guidance |
| --- | --- | --- |
| Open demo | Wait for Login or existing navigation. The footer appeared long before the app. | “I'm connecting to the shared demo. Please use fictional details.” |
| Click Login with preselected Administrator and English (US) | Dashboard navigation appears. No credentials entered. | “Contacts is where we’ll add the person.” |
| Choose Contacts in navigation | #Contact and the + Create Contact link. The first click during dashboard initialization did not transition. | “Let’s open the contact form.” |
| Follow + Create Contact | #Contact/create, Overview, Save and Cancel, First Name and Last Name textboxes | “Who would you like to add?” |

The walkthrough stopped at the blank form. Match links by role and name suffix because icons appear in accessible names. Scope Contacts to navigation to exclude the breadcrumb. Wait for actual controls at every transition.

## Field map

- Name carries the required star as a group. Neither input exposed native required. Use First Name and Last Name placeholders. Ask about ambiguous names. Verify single-name validation separately.
- Email has no star. Scope input[type=email] to .field[data-name="emailAddress"].
- Phone has no star. The Mobile control includes two text inputs. Target input.phone-number inside .field[data-name="phoneNumber"]. Compare normalized digits on readback.
- Accounts is a separate selector. Explain that it links a person to an organization. Leave it unchanged in this workflow.
- Ask for email once if missing to aid verification. Allow skipping unstarred fields subject to CRM validation.

## Phase 1 acceptance procedure (pending)

1. Use Python async Playwright with headed Chromium. Reconfirm the observed controls before filling VoiceCRM TestUser and a unique voicecrm.test+RUNID@example.com address. Replace RUNID per run to disambiguate shared records.
2. Read editable values back after blur. Present the exact draft and ask “Should I save this contact?” A change invalidates approval. Read again immediately before clicking Save once.
3. Capture the resulting record link if available. Reopen through the UI and match the approved name, email and any supplied phone. Leave the record visible. A toast alone cannot establish success.
4. On duplicate warnings stop. On timeout after submission inspect the record or search by unique email. If ambiguous report an unknown result and never automatically resubmit. Keep failure screenshots local and redact unrelated records before sharing.

## Interruptions and delivery

On speech onset stop playback and freeze queued actions. Discard stale model responses by turn ID. Keep a separate draft revision for confirmation. A question pauses the task. Answer from visible state and repeat the pending prompt. After Save dispatch, verify before describing the outcome even if interrupted.

Prototype locally without an API key. For hosted review, test an isolated Chromium context per session with a live view and an explicit way to reopen the record. Measure speech start to playback stop, end of utterance to first response and browser action to visible update. Streaming latency and hosting remain untested.
