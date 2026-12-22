# Decision log

All on 2026-12-22. "Tuning nights" are random nights with seeds 1000 to 1099. Final numbers use seeds 9000 to 9199.

| Decision | Alternatives | Why |
|---|---|---|
| Combine second looks with tracking what was not seen | Only one of them; learning from dismissed alerts | They compete for the same battery, so together they make a real decision to study. In a rough keyword count of 35 public submissions' READMEs, none mentioned blind spots |
| Rules decide alerts, models only describe | Let the LLM judge severity | Same input, same alert, and every alert names its rule and frames |
| Not understood means "unclear", never "empty" | Treat unknown text as nothing | A wrong "unclear" costs a look. A wrong "empty" misses a break-in |
| Confirm high night views up close before alerting | Alert at once | On the final nights second looks cut false alarms from 1.64 to 0.02 a night |
| If a close look is impossible and it is urgent, alert as "not confirmed" and come back | Wait | Fire or a break-in cannot wait for a charge. The alert is withdrawn if it was wrong |
| Take off again at 50% battery | Charge to 95% | Same share of time in the air, half the longest blind spell. 40 to 60% score about the same |
| Plain ring route | Score picks any zone; plan several stops ahead | Both were tried and lost, see below |
| SQLite | Vector database | Questions are about time, place and object. Vectors lose exact times |
| No LangChain or LangGraph | Use one | The loop is short and the LLM has 4 jobs. A framework would hide what I need to explain |
| Plain HTTP to Gemini, then Groq | One vendor's SDK | Both speak the same format, so a backup provider needs no extra code |
| LLM only for unknown words | LLM on every frame | About 55% of unseen-wording frames need it |
| Browser sends its actions, server replays the watch | Store sessions on the server | Private to each visitor, survives restarts, suits serverless hosting |
| FastAPI and one plain web page | Streamlit | A live map and a clickable timeline are awkward in Streamlit |

## Changed after attacking the live site

I tried to break the live version on purpose. These choices changed:

| Now | Before | Why |
|---|---|---|
| Night is 18:00 to 06:00 | 21:00 to 05:30 | Loitering at 20:59 or 05:30 raised nothing |
| A uniform does not excuse cutting or climbing a fence | Guards and staff were exempt from the break-in rule | Anyone can wear a uniform |
| New rules for weapons, hazards (gas, explosion, flood), unknown drones and fights | None | These were read as "unclear" or empty |
| Expected vehicles come from a visitor list | Any van that looked like a courier was trusted | Trust should come from the site's plan, not from looks |
| Fence sensors can send the drone to a zone | Drone only | Shorter wait for threats at the fence. A trip alone never alerts |
| Nothing watched means "not monitored" | "No incidents" | Saying a storm night was quiet is false comfort |

**One answer key changed.** In the Friday watch, forcing a lock used to count only as `breach`. It now accepts `breach` or `tools`, the same as the random nights. It gave no extra points, because the replay still misses that event.

**Scores were rebuilt after these changes on the same seeds (9000 to 9199).** So they are no longer a first look at those nights. No setting was tuned on them. Before the changes the full version caught 89.8% with 0.07 false alarms a night. Now it is 92.4% with 0.10.

## Real photos

| Decision | Alternatives | Why |
|---|---|---|
| HIT-UAV thermal photos | VisDrone, AU-AIR, stock clips | Thermal, at night, from known heights. That is what the second look needs. CC BY 4.0 |
| Train a small model ourselves | A ready-made detector | Small enough to run in the browser, no licence limits, and we can explain every part |
| Hold back whole flights | The dataset's own split | Neighbouring frames of one flight are nearly the same photo |
| Photos are stand-ins | Pretend they show the incidents | The dataset has no break-ins. Saying otherwise would be false |
| Draw our own scene in 3D | Generate fake photos with AI | It shows the real event from any angle, and nobody can mistake it for evidence |
| Reject two datasets | Use everything found | One was computer-game pictures. Another had no clear photo licence |
| Show "no photo fits" for fires, animals and leaks | Show something close | A wrong picture is worse than none |

## Tried and dropped

100 tuning nights, second look on, measured before the changes above:

| Route idea | Threats caught |
|---|---|
| Best-scoring zone next, 60% charge | 84.7% |
| Same, thinking 1 / 2 / 3 stops ahead | 76.1% / 75.8% / 51.3% |
| Plain ring, 60% charge | 86.9% |
| Plain ring, 50% charge | 91.7% |

The "smart" route zigzagged and got fewer looks. Planning ahead kept putting off far zones. The gain came from shorter flights.

The first simulator was also unfair: high night views were never clear, so the fixed loop scored 0% by design. High views are now clear 30% of the time, and confidently wrong 10% of the time for harmless things.

The final nights were changed once. The first set (5000 to 5199) gave 61.3% and 90.7%. After that I raised the weight of open questions, so I moved to new seeds to keep the final set unseen.
