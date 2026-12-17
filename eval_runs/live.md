# Local reviewer check · 16 December 2026

The typed viewer ran against Groq and the public US EspoCRM demo using scripts.check_agent. No save was requested.

| Step | Result | Input to verified draft |
| --- | --- | --- |
| Create Ava Example with ava@example.com | First attempt returned email only and asked for the first name | Failed |
| Repeat after adding literal field checks | Form values verified | 11,164 ms |
| Change first name to Maya | Maya Example verified with original email | 1,820 ms |
| Cancel draft | Draft cleared | Not timed |

These are individual wall-clock observations. The first successful turn includes browser startup and CRM navigation. Times exclude speech recognition and synthesis. The seven regression tests cover browser isolation, voice interruption with simulated events, model-argument validation, fallback and confirmation handling. The ten offline cases in local.json use a scripted model and an intercepted CRM page. Only the earlier standalone Phase 1 run verified a public save. A hosted release still needs real microphone and network latency measurements, testing from another network, concurrent load checks and an approved end-to-end public save.

## Docker review on 17 December 2026

The local Docker Compose service passed its browser health check on ARM64. The non-root container had both provider settings at runtime and no /srv/.env file. A synthetic correction returned the expected first name in separate live calls to Groq and NVIDIA. These checks do not measure provider availability over time.

- All 90 tests passed, including 60 variations of field requests interrupted by a question. Those variations use a mocked form. The Chromium tests use simulated speech callbacks.
- All 10 offline scenarios passed in [local.json](local.json). The provider outage case uses an ambiguous nickname request because literal name replacements now run locally.
- The live typed check reached a verified unsaved draft in 23.4 seconds and corrected it in 0.2 seconds. A later run with navigation overlapping the conversation reached the verified draft 13.5 seconds after the simulated voice test started. These are single observations under different network conditions.
- The live simulated voice check asked about Accounts, supplied an email, added a birthday and corrected the name. Refresh restored the draft and invalidated approval. Cancellation cleared the draft. Neither live check clicked Save.
- Missing cookies and a mismatched origin were denied. A matching viewer was accepted. Four simultaneous empty viewers connected and a fifth received HTTP 503. This was a capacity check, not a concurrent browser workload benchmark.

Public HTTPS hosting, physical microphone and speaker timing, sustained concurrent CRM workloads and an approved live save with extended fields remain unverified.
