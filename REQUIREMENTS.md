# VoiceCRM hosted demo requirements

These are acceptance criteria for the future hosted release. Phase 1 covers local contact automation only. Python packages remain in requirements.txt.

## Evaluator experience

- **R1 · Public access.** Serve a working Docker-hosted application at a public HTTPS URL. A fresh visitor can start without installing software, cloning the repository, supplying credentials or running a local process.
- **R2 · Voice.** Request microphone permission on user action. Support spoken instructions and audible replies throughout the workflow. Provide typed input, visible transcripts and recovery guidance if permission is denied. The voice path must work for release.
- **R3 · Live view.** Display the current session’s actual Playwright viewport through navigation, form entry, correction, submission and verification. Keep spoken claims synchronized with observed UI state. Label disconnected or stale views and suspend submission until synchronized.
- **R4 · Interruptions.** Detect speech during playback, stop speaking and pause queued actions before waiting for final transcription. Support Stop, cancellation, clarification and questions about the current screen. Resume from the retained draft only after resolving the interruption.
- **R5 · Save and verify.** Read back the form and request explicit approval for the displayed revision. Any edit requires fresh approval. Check the fields again before one UI submission. If interrupted after dispatch, explain that saving may have occurred and check the outcome without blindly retrying. Reopen the saved record, compare approved details and let the evaluator inspect it again from the session. Report uncertainty on mismatch or timeout.

## Session and deployment boundaries

- **R6 · Persistence.** Preserve the live page, cookies, conversation, draft and workflow state across turns, refresh and brief network loss within a documented timeout. Pause on disconnect and invalidate pending approval. On expiry close the context, clear state and explain that a new session is needed. Recovery across container restarts is outside the initial persistence target. Never replay a pending save on reconnect.
- **R7 · Isolation.** Assign each visitor an independent Playwright context and private state. Bind commands, frames, transcripts and reconnects to an opaque server-issued session using secure HTTP-only cookies and origin checks. Reject unauthorized stream access. Never expose browser debugging endpoints. EspoCRM records remain shared across demo users. Warn visitors to use fictional details.
- **R8 · Secrets.** Inject GROQ_API_KEY and NVIDIA_API_KEY server-side at runtime. Exclude credentials from frontend code, browser traffic to clients, image layers, version control, logs and screenshots. Avoid retaining raw audio and transcripts after session cleanup.
- **R9 · Hosting.** Support a reproducible Docker build, health checks, secure WebSockets, bounded concurrent sessions, request limits and cleanup on timeout or shutdown. Show an actionable busy or unavailable state when capacity is exhausted.
- **R10 · Provider fallback.** Use Groq for structured tool calls. If unavailable or invalid, use NVIDIA Nemotron Decision for limited draft classification and local extraction. Ask for clarification when ambiguous. Preserve drafts on failure. Neither provider can authorize saving.

## Public release checks

1. Open the HTTPS link from a clean browser on another network. Grant microphone permission, request contact creation and observe the CRM while listening to guidance.
2. Interrupt mid-sentence with a field question. Correct a name before Save. Verify the old approval cannot submit, then confirm by voice and reopen the corrected record.
3. Repeat with cancellation and duplicate confirmation. Verify zero and one submissions respectively. Simulate a lost save response and check for duplicate prevention.
4. Open two independent browser profiles with different drafts. Check separate frames, histories and controls. Attempt unauthorized stream access. Refresh one profile during a draft and verify continuity. Confirm expired sessions cannot reconnect.
5. Deny microphone permission, interrupt the stream and restart the service in separate tests. Verify clear recovery messages and no unintended submissions.
6. Inspect the delivered frontend, client network traffic, image layers and logs for leaked keys. Record the tested URL, browser versions, session timeout, observed delays and results before sharing the link.
7. Simulate a Groq outage during draft review. Verify the draft remains intact, Stop and Cancel still work and NVIDIA receives a simple correction without any automatic save. Then disable both and verify safe recovery.

## Contact lifecycle extension

The evaluator can create, reopen, correct, update and remove a single contact within one session. Keep UI navigation and model decisions separate. Bind each write to a distinct action, exact record and single-use approval. Restrict shared-demo mutations of existing records to verified session-created IDs. Reject bulk changes. Before public release validate stale-record behavior, identity and access control, data retention, isolation and write verification against a dedicated test tenant.
