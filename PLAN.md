# VoiceCRM delivery plan

The submission is a public HTTPS link that opens a working voice-guided EspoCRM session in an evaluator’s browser. A fresh visitor needs no installation, account setup or API key. See [release requirements](REQUIREMENTS.md).

## Milestones

| Phase | Work | Exit check |
| --- | --- | --- |
| 0 · Research | Map the public demo and contact form. | [Walkthrough](docs/phase-0.md) records the UI and shared-data constraints. |
| 1 · Local automation | Preserve the existing headed Python and Playwright workflow. | Completed locally. One approved synthetic contact was saved and verified after reload. |
| 2 · Remote browser visualization | Prototype locally with FastAPI, a per-session Playwright context and a live browser panel. | Two independent clients can follow their own CRM pages. Refresh resumes the same page during the reconnect window. |
| 3 · Conversation and tools | Add session state, typed input, test doubles for offline tests and a server-side Groq client. Replace terminal approval in the hosted flow with revision-bound confirmation. | Questions preserve the draft. Corrections invalidate approval. Duplicate confirmations trigger one submission. |
| 4 · Voice and interruptions | Add microphone capture, transcription, spoken guidance and interruption events. | Speaking during narration stops playback and pauses pending actions. The evaluator can correct the form and complete the task by voice. |
| 5 · Reviewer experience | Show the live CRM, current draft, transcript, listening status, Stop and confirmation controls. | A first-time visitor can start, understand what changed and reopen the saved record in the session. |
| 6 · Evaluation | Exercise the [conversation scenarios](evals/contact_creation.json), isolation, stream lag, permission denial, reconnects and uncertain saves. | Record results and timings, including speech onset to playback stop and CRM action to displayed frame. |
| 7 · Docker and cloud deployment | Package the app and Chromium, configure cloud secrets and expose the public URL. | Repeat the [release checks](REQUIREMENTS.md#public-release-checks) from an external network before submission. |

Phase 2 is runnable locally. Phases 3 and 4 have local typed and voice prototypes. Physical microphone testing is pending. Phase 5 and the local Phase 6 suite are implemented. See [test evidence](eval_runs/live.md) for remaining hosted checks. The Phase 7 Docker image and Compose service passed local health, origin, capacity and live form checks. Public HTTPS hosting and external release checks remain open. Phase 1 stays independently runnable with its current commands and dependencies.

## Proposed hosted design

- The evaluator’s browser captures speech after permission and plays responses. Start with browser speech APIs and test on supported browsers. If needed, route audio through the backend for speech services.
- Use Groq for tool calling. On failure, use NVIDIA Nemotron Decision to classify simple draft requests and parse fields locally. Configure GROQ_API_KEY and GROQ_MODEL on the server. Compare tool-calling models through Groq using the same correction, interruption and confirmation cases. Measure latency, accuracy and cost before selecting a model.
- FastAPI serves the UI and manages a secure WebSocket for conversation and control events. Use a separate session-authorized stream for live viewport frames. Start with compressed Playwright screenshots during activity and a fresh frame after each transition. Drop stale frames so a slow viewer cannot delay Stop.
- A session owns a browser context, page, draft revision, turn history and submission status. Route commands through one serialized browser worker per session. An interruption immediately invalidates queued work. Check the active revision and actual fields immediately before Save.
- Start with one long-running Docker service and one application worker holding live sessions in memory. Keep sessions through brief disconnects. On worker loss, report the interruption and reconcile any uncertain submission before allowing another save. Scaling later requires routing to the owning worker or a dedicated browser service.
- Build the image with pinned Python dependencies, matching Chromium and its OS libraries. Run as a non-root user. Choose a host supporting HTTPS, long-lived WebSockets, sufficient Chromium memory and no suspension during active demos. Inject secrets at runtime. Expose only the web service.
- Before launch, measure per-session resource use, cap concurrency and idle time, check readiness and rehearse cleanup. Use synthetic data because the underlying public CRM is shared.
