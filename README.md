# SkyPatrol

**A security drone that knows what it has not seen.** One drone, one battery, seven places to watch.

**[Live demo](https://skypatrol-rho.vercel.app)** · [Results](#core-results) · [Photo model](#photo-model) · [Architecture](#architecture) · [Quick start](#quick-start) · [API](#api-reference)

1. **It says what nobody was watching.** "No one seen, and the garage was unwatched from 00:10 to 00:22" is a different answer from "nobody was there".
2. **It checks again before it raises an alarm.** Unclear views from high up lead to a lower or thermal look first.

Every extra look costs battery and time that another place goes unwatched. SkyPatrol weighs both on one scale and measures the result over 200 simulated nights.

| Page | What you can do there |
|---|---|
| Tonight | Watch the patrol: a camera view drawn in 3D from any angle, or a real stand-in photo, what it is thinking, and how long each place has gone unseen |
| Drone eyes | Real thermal drone video, 229 photos of 14 places by height and camera angle, photos from four other datasets, and your own photo through our model |
| Ask | Questions in plain English, answered with pictures and frame numbers |
| Try to fool it | Type a sighting, hide the truth, fly the drone, or switch its skills off |
| Handover | What happened, and what we cannot promise. Also a practice screen for the guard's phone |
| Proof | Scores, failures, costs and rules |

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Vercel-000000?logo=vercel&logoColor=white)](https://skypatrol-rho.vercel.app)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![SQLite FTS5](https://img.shields.io/badge/SQLite-FTS5%20Search-003B57?logo=sqlite&logoColor=white)
![Gemini + Groq](https://img.shields.io/badge/LLM-Gemini%20%E2%86%92%20Groq%20Fallback-f59e0b)
![CI](https://img.shields.io/badge/tests-215%20passing-10b981)

---

## Core Results

Evaluated on **200 simulated nights** (606 planted threats, seeds `9000–9199`, not used to choose settings). Rebuild anytime with:

```bash
python scripts/build_results.py
```

### Standard wording (200 nights)

| Policy | Threats caught | False alarms / night | Handed to human / night | Max blind gap |
|---|---:|---:|---:|---:|
| Fixed loop | 65.2% | 1.64 | 26.39 | 29.0 min |
| + Second look | 80.7% | 0.02 | 0.75 | 30.1 min |
| + Blind-spot handling | 67.8% | 1.69 | 28.80 | 14.4 min |
| **Both (SkyPatrol)** | **92.4%** | **0.10** | **0.46** | **16.0 min** |
| Both, with fence sensors on | 93.2% | 0.12 | 0.46 | 16.5 min |

### Held-out wording (unseen phrasing, 200 nights)

| Configuration | Sentences understood | Recall | False alarms / night | Handed to human / night | Max blind gap |
|---|---:|---:|---:|---:|---:|
| Offline parser only | `25 / 40` (0 unsafe) | 62.2% | 0.38 | 3.13 | 17.5 min |
| **+ LLM (Gemini → Groq)** | **`37 / 40` (0 unsafe)** | **78.4%** | 0.94 | **1.79** | **16.7 min** |

With the LLM, threats caught on new wording go up by **16.2 points** and cases handed to a person drop from 3.13 to 1.79 a night. The cost is more false alarms (0.38 to 0.94). LLM readings are saved in `data/llm_cache.json`, so these scores can be rebuilt without spending quota.

These nights are computer-made, so the scores compare the versions with each other. They do not predict results at a real site. The scores were rebuilt after the last round of fixes, on the same seeds. See [docs/DECISIONS.md](docs/DECISIONS.md) for what changed.

---

## Key Features

- **Cheap-first hybrid parsing:** Fast deterministic parser handles known phrasing in <1 ms; unfamiliar wording routes to **Gemini** with automatic failover to **Groq** on `429`/`5xx`/timeouts, then to three spare models with their own free limits.
- **Evidence-checked LLM guardrails:** LLM outputs must pass Pydantic schema validation, exact substring quoting, and cannot erase a danger found offline. Q&A answers must cite real frame IDs and timestamps returned by SQLite tools.
- **Deterministic alert rules (`data/rules.toml`):** Models only describe frames — fixed rules decide severity, incidents, and required human approvals.
- **Operator verdicts with a hard safety floor:** Operators can confirm incidents or dismiss suppressible `medium`/`high` alerts as false alarms. Critical rules (such as `breach`, `tools`, `fire`, `weapon`, `hazard`, `person_down`) can never be silenced.
- **Agent loop with 10 lookup tools:** the model chooses lookups (`frame`, `overview`, `timeline`, `find`, `visits`, `alerts`, `coverage`, `telemetry`, `objects`, `about`), can look again, remembers the last three questions, and gets one chance to correct an answer that fails the evidence check. One provider handles a question from start to end; if it fails, the next one restarts it.
- **Uniforms do not excuse serious acts:** a person in a guard uniform cutting the fence still raises a critical alert.
- **Visitor list:** expected vehicles for a watch are listed in its file. Unlisted ones get no free pass.
- **Fence sensors (optional):** a trip on the fence sends the drone to look. The sensor alone never raises an alert.
- **Honest about bad weather:** if wind keeps the drone on the ground, the answer is "not monitored", never "no incidents".
- **Visit counting and recommendations:** "How many times did the F150 come?" returns visits with times, not frames. Every rule carries fixed advice, shown on each incident and used in answers; the LLM may only repeat it.
- **SQLite exact index + FTS5 search:** Exact time/zone/coverage queries combined with `/api/search` FTS5 full-text lookup (automatic `LIKE` fallback if FTS5 is absent).

---

## Photo Model

A small model (668,443 numbers, 2.7 MB) that marks people, vehicles and bicycles in thermal drone photos. It was trained from scratch on [HIT-UAV](https://github.com/suojiashun/HIT-UAV-Infrared-Thermal-Dataset), real photos taken from 60 to 130 m. It runs in the visitor's browser, so photos are not uploaded.

Tested on 415 photos from flights it never trained on (2,483 photos were used for training):

| | Found | Right when it marked one | Real ones in the test |
|---|---:|---:|---:|
| People | 42.8% | 29.6% | 325 |
| Vehicles | 69.9% | 65.0% | 1,163 |
| Bicycles | 27.3% | 58.4% | 1,787 |

**It found 73% of people from 60 to 80 m, but only 31% from 100 to 130 m.** These are weak scores for a finished product. They also show why the drone should fly lower before it raises an alarm.

- **How it was tested.** The dataset's own split puts photos of one flight in both training and test, which makes scores look better. We held back whole flights instead. The same places can still appear in training from another height.
- **First try.** Holding back the last flight at every height left almost no bicycles or daytime cars to learn from. We changed which flights are held back and trained again. On the same test photos, vehicles found went from 48.8% to 69.9% and false "person" marks fell from 436 to 330, while people found went from 47.4% to 42.8%.
- **Labels.** Some small warm dots in the photos have no label. A few "mistakes" may be real people.
- **It mistakes deer for people.** On 131 thermal photos of deer from another dataset it called 78 of 206 deer (37.9%) a person. This is why it never raises an alarm.
- **What it does not do.** It cannot tell what someone is doing. The patrol runs on simulated camera descriptions. A photo joins it only when you press "Show this to the patrol".

The camera view on Tonight has two modes. "Drawn scene" is a 3D picture made in the browser from what each look describes. "Real photo" is a stand-in from another place. The page says which is which.

```bash
pip install torch opencv-python onnx numpy     # only to train again, not to run the site
python scripts/train_spotter.py HIT-UAV/normal_json out 60
python scripts/make_photos.py HIT-UAV out
python scripts/make_places.py HIT-UAV out extras      # needs samples from the other datasets, listed in the script
```

---

## Architecture

```mermaid
flowchart LR
  T["Telemetry (GPS, alt, battery, wind)"] --> Z["Zone Localization"]
  F["Frame Text / Uploaded Photo"] --> R["Offline Parser"]
  R -- "unknown words" --> L["Gemini -> Groq + Guardrails"]
  R --> M["Memory (entities, coverage gaps, open checks)"]
  L --> M
  Z --> M
  M --> J["Deterministic Rules (TOML)"]
  J --> I["Incidents + Safety Floor Verdicts"]
  I --> A1["Auto: track, save evidence"]
  I --> A2["Approval: siren, guard, fire, medic"]
  M --> P["Planner (ring + second look + check-backs)"]
  P --> D(("Drone")) --> T & F
  M & I --> S[("SQLite + FTS5 Index")] --> Q["Grounded Q&A + Search + Summary"]
```

---

## Quick Start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

cp .env.example .env   # optional: add GEMINI_API_KEY and/or GROQ_API_KEY
uvicorn app:app --reload   # http://localhost:8000
pytest -q                  # 215 tests, runs fully offline
```

`.env` is automatically loaded by `gapwatch/llm/client.py` (zero extra dependencies) and ignored by `.gitignore`. **Never commit API keys.**

To refresh the committed LLM cache and benchmark JSON with live keys:

```bash
python scripts/warm_llm.py
python scripts/build_results.py
```

---

## API Reference

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/site` | Site zones, watches, rules, and LLM online status |
| `POST` | `/api/run` | Replay a watch with optional injected alarms, drone commands, ablation flags, approvals, and operator verdicts |
| `POST` | `/api/ask` | Grounded Q&A over SQLite tools with verified frame citations |
| `GET` | `/api/search?q=...` | SQLite FTS5 full-text search across recorded frames |
| `POST` | `/api/summary` | One-sentence fact-checked watch summary |
| `POST` | `/api/picture` | Describe an uploaded JPEG/PNG/WebP image via Gemini Vision |
| `GET` | `/api/results` | Precomputed 200-night ablation, held-out LLM, charge-sweep, and cost benchmarks |
| `GET` | `/api/llm-check` | Really calls Gemini and Groq once each and reports whether each key works |
| `GET` | `/api/health` | Health probe + per-provider LLM call stats, latency, cost, and guardrail rejections |

---

## Deployment

Included configs support one-click hosting on **Render** (`render.yaml`), **Docker / Cloud Run / Fly.io / Railway** (`Dockerfile`), and **Vercel** (`vercel.json` + `.vercelignore`).

Set these environment variables in your host's dashboard (never in Git):

- `GEMINI_API_KEY` *(optional)* — primary provider (`gemini-3.5-flash-lite`, supports image analysis)
- `GROQ_API_KEY` *(optional)* — automatic fallback (`openai/gpt-oss-120b`)
- `LLM_ORDER` — defaults to `gemini,groq`. Spare models (`openai/gpt-oss-20b`, `gemini-3.1-flash-lite`, `qwen/qwen3.8-27b`) follow by themselves
- `LLM_DAILY_CAP` — defaults to `400`

---

## Real vs. Simulated

- **Real:** frame parsing, LLM failover & guardrails, entity memory, gap tracking, TOML rule engine, incident grouping & safety floor, SQLite/FTS5 index, grounded Q&A, evaluation harness, FastAPI backend, web page, and the photo model with its photos and videos.
- **Simulated:** site layout, drone kinematics, battery/wind dynamics, camera captions, siren/guard dispatch actions.

## Known Limits

- Three held-out sentences pass the offline dictionary with zero `unknown` words, so the LLM fallback is not triggered on them.
- Night sightings are matched by description; two identically dressed people in the same zone within 12 minutes can merge.
- Uniforms are still trusted for ordinary behaviour, such as walking around at night.
- Tools carried in daytime raise no alert unless the person is doing something with them.
- A crying child has no rule of its own. It only shows up as someone staying too long.
- On the Friday watch (wording the reader never saw) the replay misses a lock being forced and raises one false alarm about haze.
- Offline, text in other languages goes to a person instead of being read.
- Free Gemini and Groq limits can still run out. Three spare models on the same keys make this rarer. After that the site gives simpler built-in answers, in English only.
- Without AI, unusual questions are matched by word patterns. A question worded in a new way can still get a general answer.
- Rate limiting (`app.py`) is in-memory per server process.

## How AI Was Used

AI tools were allowed for this assignment. Claude wrote most of the first version of the code, the tests and these documents from my prompts. It also attacked the live site to look for loopholes and wrote the fixes. It then designed and wrote the current page, and wrote and trained the photo model. My prompts, what broke and what changed are in [docs/PROMPT_LOG.md](docs/PROMPT_LOG.md).

At run time, Gemini and Groq read unfamiliar wording, describe uploaded photos and answer questions. They never decide an alert. The rules file does.

## Third-Party Work

FastAPI, Uvicorn, Pydantic and httpx (Python packages), pytest for tests, the Barlow font (SIL Open Font License), ONNX Runtime Web (loaded from jsDelivr) and shields.io badges. three.js (MIT) draws the 3D scene. PyTorch, OpenCV and ONNX were used for training. Photos and videos come from five open datasets, all listed with their licences in [web/photos/SOURCE.txt](web/photos/SOURCE.txt). The simulated site, watches, frame captions and scores were made for this project. No code was copied from other submissions. The READMEs of public submissions were checked only to see which ideas were already common.
