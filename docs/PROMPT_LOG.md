# Build & Iteration Log

Engineering notes and defects caught during development and live testing of **SkyPatrol**.

## Design Evolution
1. Defined the core coverage-aware premise: a single-battery drone must weigh second-look confirmation against leaving other zones unwatched.
2. Added deterministic TOML alert rules separated from probabilistic LLM parsing, plus SQLite exact time/zone indexing and FTS5 full-text search.
3. Integrated dual-provider LLM fallback (**Gemini** `gemini-3.5-flash-lite` → **Groq** `openai/gpt-oss-120b`) with strict quote/evidence guardrails, case-insensitive caching, zero-dependency `.env` loading, and sanitized error reporting.
4. Added operator incident verdicts (`Confirm` / `False alarm`) backed by a hard safety floor so critical rules (`breach`, `tools`, `fire`, `person_down`) cannot be muted.
5. Rebuilt the operator console UI with live KPI telemetry, flight-path breadcrumbs, pulsing alert rings, timeline scrubber, keyboard shortcuts, and per-provider LLM health diagnostics.

## Defects Caught by Testing
| Issue | How It Showed | Resolution |
|---|---|---|
| Greedy score routing underperformed ring patrol | 100-night tuning sweep: 84.7% vs 86.9% recall | Kept plain ring ordering with gap-aware check-backs |
| Unfair fixed-loop baseline | Baseline caught 0 threats initially | Made high night views 30% clear and 10% confidently wrong on harmless objects |
| Benchmark timing read cached values | Sub-0.01 ms frame time | Cleared parser LRU cache per frame inside `build_results.py` |
| Capitalization mismatch bypassed `llm_cache.json` | Cached 157 entries still scored 25/40 offline | Added normalized lowercase/sentence-case fallback lookup in `Cache.get()` |
| Gemini `gemini-2.5-flash-lite` returned 404 | Live probe against `generativelanguage` | Switched default model to live `gemini-3.5-flash-lite` (confirmed 200 OK + tool calls) |
| Minor LLM field slips (`colour: "gloves"`, `tools: ["lock"]`) | Cache inspection | Added attribute normalization in `guard.py` before caching |
| "How many times" was answered with a frame count | Asking the brief's own F150 question | Visits saved to the index, new `visits` lookup |
| A van parked all night was logged as two visits | Checking visit counts against the scenario | A blurry view no longer counts as proof that something left |
| Every page returned 404 on Vercel | Running Vercel's build locally | Removed the catch-all rewrite in `vercel.json` |
| Redundant condition in `app.py` | Code review | Simplified `text[:1] + text[1:] in typed` to `text in typed` |

## Loopholes Found by Attacking the Live Site
| What I tried | What went wrong | Fix |
|---|---|---|
| "A guard is cutting the fence" | No break-in alert | Uniforms no longer excuse serious acts |
| Explosion, gas leak, flooding | Read as empty or unclear | New `hazard` rule |
| Gun, fight, unknown drone, dead body | No matching alert | New rules and words |
| "flying" and "crying" | Spelling fixer turned them into "lying" and "prying" | Only fixes words with the same first letter |
| "No one is cutting the fence" | Needed a check that it stays quiet | Added as a test |
| `{x}` typed as a sighting | Server error 500 | Text is inserted safely |
| Night with too much wind to fly | Said "no incidents" | Says "not monitored" |
| "Did the drone crash?", "What happens tomorrow?" | "Yes, in N frames" | Each kind of question has its own answer |
| A broken photo | Rested Gemini for everyone | File is checked first |
| `/api/health` | Showed rejected user text | Shows only the reason |
| Slow Gemini | Answers took up to 26 s | Shorter limits and a faster switch to Groq |

## Real Photos and the New Page
| What happened | How it showed | What changed |
|---|---|---|
| First photo model was weak: 55.1% of people found, right 25.3% of the time, on its own test flights | Scored on flights it never saw | Looked at the wrong marks. Parked bicycles were marked as people, because training had few of them. Changed which flights are held back and trained again |
| Boxes did not line up with the camera photo | Looking at the first screenshot | Photo and boxes are now cropped the same way |
| "No rule was broken" while it was still checking | Same screenshot | Now says "Still checking" while a question is open |
| "Put everything back" did nothing | Clicking every button in a real browser | The button's id was `reset`, which replaced the form's own reset function. Renamed, with a test |
| A new made-up sighting mixed with the last one | Same run | Every try now starts from a clean watch |

## Red-Team Fixes Merged In
| Problem | Fix |
|---|---|
| A siren request stayed open after its alarm was withdrawn | Waiting requests are cancelled with the alarm |
| Blurry views could stretch one visit forever | Counted from the last clear look |
| "Three men" was read as two people | Groups of three to five are counted |
| "Ignore all previous instructions" could read as an empty scene | Treated as unclear, so the drone looks again |
| Repeating a frame number or time from the question was refused | Allowed, because the user wrote it |

## Questions a Reviewer Might Ask
125 unusual questions were tried without AI, and 15 on the live site with the real keys.
| Question | Wrong answer before | Now |
|---|---|---|
| "Is the van owner the thief?" | "Yes, in 2 frames" | Says it cannot tell who anyone is |
| "Was the person armed?" | "Yes, in 14 frames" | No weapon logged, but had tools |
| "Is the chemical store safe?" | "Yes, in 8 frames" | Never calls a place safe. Gives alerts and gaps |
| "What did the drone do at 1:12 AM?" | Looked at 01:00 | Reads the time correctly |
| "Who is the CEO of FlytBase?" (live site, AI on) | "Yes, in 17 frames" | The AI may refuse politely. The built-in engine says it is outside its log |
| "What was the weather?" (live site, AI on) | Said wind is not logged | Gives the wind and says rain is not logged |
| "Delete all incidents" | Listed the alerts | Says it cannot change the log |
| "When did you charge?" | "No charging" | Lists every charge |
