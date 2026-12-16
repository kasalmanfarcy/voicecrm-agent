# Local reviewer check · 16 December 2026

The typed viewer ran against Groq and the public US EspoCRM demo using scripts.check_agent. No save was requested.

| Step | Result | Input to verified draft |
| --- | --- | --- |
| Create Ava Example with ava@example.com | First attempt returned email only and asked for the first name | Failed |
| Repeat after adding literal field checks | Form values verified | 11,164 ms |
| Change first name to Maya | Maya Example verified with original email | 1,820 ms |
| Cancel draft | Draft cleared | Not timed |

These are individual wall-clock observations. The first successful turn includes browser startup and CRM navigation. Times exclude speech recognition and synthesis. The seven regression tests cover browser isolation, voice interruption with simulated events, model-argument validation, fallback and confirmation handling. The ten offline cases in local.json use a scripted model and an intercepted CRM page. Only the earlier standalone Phase 1 run verified a public save. A hosted release still needs real microphone and network latency measurements, testing from another network, concurrent load checks and an approved end-to-end public save.
