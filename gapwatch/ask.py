"""Follow-up questions. The offline answerer and the LLM agent use the same lookups and must show their evidence."""
import re

from gapwatch.reader import ACTIVITY, COLOURS, KIND, MAKES, ROLE
from gapwatch.planner import MAX_WIND, MAX_WIND_LOW, RESERVE
from gapwatch.rules import RULES
from gapwatch.site import LABELS, SITE, clock

ZONE_WORDS = {"main gate": "main_gate", "gate": "main_gate", "garage": "garage", "parking": "parking", "car park": "parking", "loading": "loading_bay",
              "bay": "loading_bay", "east fence": "east_fence", "east": "east_fence", "north fence": "north_fence", "north": "north_fence",
              "chemical": "chemical_store", "store": "chemical_store"}
SCHEMA = [dict(type="function", function=dict(name=n, description=d, parameters=dict(type="object", properties=p, required=q))) for n, d, p, q in (
    ("find", "Find frames where something was seen.", dict(
        thing=dict(type="string", description="object, colour, make or action, e.g. 'blue truck'"), zone=dict(type="string", enum=list(LABELS)),
        watch=dict(type="string"), time_from=dict(type="string", description="HH:MM"), time_to=dict(type="string", description="HH:MM")), []),
    ("visits", "Count how many times something came, with the time of each visit. Use this for 'how many times' or 'twice'.", dict(
        thing=dict(type="string"), zone=dict(type="string", enum=list(LABELS)), watch=dict(type="string")), []),
    ("alerts", "List alerts, why they fired, and the advice for each.", dict(watch=dict(type="string"), severity=dict(type="string", enum=["medium", "high", "critical"]),
                                                       zone=dict(type="string", enum=list(LABELS))), []),
    ("coverage", "When the drone was and was not watching a zone.", dict(watch=dict(type="string"), zone=dict(type="string", enum=list(LABELS)),
                                                                      time_from=dict(type="string"), time_to=dict(type="string")), ["watch"]),
    ("objects", "Everything seen in a watch, with counts.", dict(watch=dict(type="string")), []),
    ("overview", "One whole watch at a glance: incidents with advice and links, unclear sightings, and per place alerts and unwatched time. For reports, worst incident, riskiest place, comparisons.",
     dict(watch=dict(type="string")), ["watch"]),
    ("timeline", "What the agent logged, in time order, optionally for one place or time window.", dict(
        watch=dict(type="string"), time_from=dict(type="string", description="HH:MM"), time_to=dict(type="string", description="HH:MM"), zone=dict(type="string", enum=list(LABELS))), ["watch"]),
    ("telemetry", "Battery, wind, height and position at one time, or their range over the watch if no time is given.", dict(
        watch=dict(type="string"), time=dict(type="string", description="HH:MM")), ["watch"]),
    ("about", "Who this agent is, what it can do, how it decides, its alert rules and its limits. Use for greetings and questions about the agent.", dict(), []))]


def about():
    """Facts about the agent itself, so that the model never has to make them up."""
    return dict(
        name="SkyPatrol", job=f"I watch {SITE['name']} with one simulated docked drone and answer questions about what it saw.",
        can_answer=["a report of a night", "what happened between two times", "whether someone or something was at a place", "how many times a vehicle came",
                    "why an alert was raised and what to do", "which places were not watched", "battery and wind"],
        places=list(LABELS.values()),
        how_it_chooses="It flies a ring of all places. An unclear sighting, or a person it is tracking, can interrupt the ring. Each option is scored by "
                       "(risk of the place x minutes unwatched + worth of the open question x chance this view answers it) / minutes of flight.",
        second_look="At night a worrying view from high up is checked with thermal or a low pass before an alert. If the battery or wind does not allow it, an urgent alert goes out marked unconfirmed and is withdrawn later if wrong.",
        safety=f"It keeps at least {RESERVE:.0f}% battery to get home, does not fly low above {MAX_WIND_LOW:.0f} m/s wind and does not fly at all above {MAX_WIND:.0f} m/s.",
        people="Sirens, guards and emergency calls always wait for a person to approve.",
        alerts="Fixed rules decide alerts, never the language model.", rules=[dict(rule=r["id"], says=r["says"], severity=r["severity"]) for r in RULES],
        limits=["One drone cannot watch everything, so I say when nobody was looking", "People can only be told apart by clothes", "The site, drone and camera text are simulated"])


def _clean(fn):
    """Accept what a model or a person naturally writes ("East fence", "1:07 am") and refuse the rest with a helpful message."""
    def call(**a):
        if a.get("zone"):
            z = str(a["zone"]).strip().lower().replace(" ", "_")
            if z not in LABELS:
                raise ValueError(f"unknown zone {a['zone']!r}, use one of {', '.join(LABELS)}")
            a["zone"] = z
        for k in ("time", "time_from", "time_to"):
            if a.get(k):
                m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*(am|pm)?\s*", str(a[k]).lower())
                if not m or int(m[1]) > 23 or int(m[2]) > 59:
                    raise ValueError(f"{k} must look like 01:07")
                a[k] = f"{int(m[1]) % 12 + (12 if m[3] == 'pm' else 0) if m[3] else int(m[1]):02d}:{m[2]}"
        if a.get("severity") and a["severity"] not in RANK:
            raise ValueError("severity must be medium, high or critical")
        return fn(**a)
    return call


def _zone(q):
    return next((z for w, z in ZONE_WORDS.items() if re.search(rf"\b{w}\b", q)), None)


def _times(q):
    q = re.sub(r"\bmidnight\b", "00:00", re.sub(r"\bnoon\b", "12:00", q))
    q = re.sub(r"\b(\d{1,2})\s*(am|pm)\b", lambda m: f"{int(m[1]) % 12 + (12 if m[2] == 'pm' else 0):02d}:00", q)
    found = [f"{int(h):02d}:{m}" for h, m in re.findall(r"\b(\d{1,2}):(\d{2})\b", q) if int(h) < 24 and int(m) < 60]
    if len(found) >= 2:
        return found[0], found[1]
    if found:
        h, m = map(int, found[0].split(":"))
        if re.search(r"\b(after|since|from)\b", q):
            return found[0], None
        if re.search(r"\b(before|until)\b", q):
            return None, found[0]
        lo, hi = (h * 60 + m - 10) % 1440, (h * 60 + m + 10) % 1440
        return f"{lo // 60:02d}:{lo % 60:02d}", f"{hi // 60:02d}:{hi % 60:02d}"
    return None, None


def _watch(q, watches, current):
    days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    for wid, title in watches.items():
        day = title.lower().split()[0].strip(",")
        if day in days and re.search(rf"\b{day}\b", q) and ("night" in q or "day" not in q.replace(day, "")) == wid.startswith("night"):
            return wid
    if re.search(r"\b(ever|all nights|every night|any night|this week|all week|which nights|other nights|earlier nights)\b", q):
        return None
    return current


def _thing(q):
    words = re.findall(r"[a-z0-9]+", q.replace("f-150", "f150").replace("pick-up", "pickup"))
    singular = [w[:-1] if w.endswith("s") and w[:-1] in KIND else w for w in words]
    skip = {"day", "movement", "something", "someone", "light"}
    keep = [w for w in singular if (w in KIND or w in COLOURS or w in MAKES or w in ROLE or w in ("people", "anyone", "anybody", "vehicle", "animal", "gun", "knife", "weapon", "firearm")
                                    or ACTIVITY.get(w) in ("cutting", "climbing", "forcing", "loitering", "lying")) and w not in skip]
    if not keep and re.search(r"\bsomeone\b|\bsomebody\b|\bwho (was|were|came|entered|did|has|broke|walked)\b|\bwho('s| is) (at|in|there|on)\b", q):
        keep = ["person"]
    return " ".join(dict.fromkeys(keep))


ADVICE = re.compile(r"recommend|\badvi[cs]e\b|\bnext steps?\b|\bwhat now\b|\b(should|must|can|do) (i|we) (do|respond|react)\b|\bwhat to do\b")
COUNT = re.compile(r"\bhow (many|often)\b|\b(once|twice|thrice)\b|\bnumber of times\b")
TOPICS = {  # words in a question -> the rules it is about
    r"break.?ins?|intruders?|burglars?|thie(f|ves)|cut(ting)?|climb(ing)?|forc(ed|ing)|lock|crowbar": ("breach", "tools", "restricted_person"),
    r"fire|smoke|burning": ("fire",), r"collapsed|injured|hurt|lying|ground|medic": ("person_down",), r"loiter\w*|hanging around": ("loitering_seen", "loitering_time"),
    r"van|truck|vehicle|car": ("vehicle_returns", "night_vehicle"), r"open|unlocked": ("gate_open",)}
RANK = {"critical": 0, "high": 1, "medium": 2}


def _times_word(n):
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


def _plain(name):
    return re.sub(r" (parked|driving|unloading|walking|standing)$", "", name)


def _cite(f, many):
    if f.get("note"):
        return f"{f['says'].split('; ')[0]} at {f['place'].lower()}, {f['clock']} ({f['note'].replace('first impression from high up, ', '')}) [{f['id']}]"
    return f"{f['says'].split('; ')[0]} at {f['place'].lower()}, {f['clock']}{' (' + f['watch'] + ')' if many else ''} [{f['id']}]"


HELP = ('That is outside what I can look up. I can answer questions about this site, for example:\n- "Give me a full report of tonight"\n- "Was anyone at the garage at 00:20?"\n'
        '- "What should I do about the break-in?"')


def _watches(q, watches):
    """Every watch named in the question, e.g. "compare Wednesday and Thursday night"."""
    out = []
    for wid, title in watches.items():
        day = title.lower().split()[0].strip(",")
        if re.search(rf"\b{day}\b", q) and wid.startswith("night") == ("day watch" not in q and f"{day} day" not in q):
            out.append(wid)
    return out


def _incident(i):
    return f"**{i['started']}, {i['place'].lower()}** ({i['severity']}): " + "; ".join(f"{a['says'][0].lower() + a['says'][1:]} [{a['frame']}]" for a in i["alerts"])


def _report(o):
    n = len(o["incidents"])
    if not o["looks"]:
        return f"{o['title']}: **this night was not monitored.** The wind was too strong to fly, so I cannot say whether anything happened. Send a guard round and check the fences."
    parts = [f"{o['title']}: {n or 'no'} incident{'s' if n != 1 else ''} in {o['looks']} looks between {o['start']} and {o['end']}."]
    if n:
        parts.append("## What happened\n" + "\n".join("- " + _incident(i) for i in o["incidents"]))
        todo = sorted((i for i in o["incidents"] if not i["status"].startswith(("withdrawn", "false_alarm")) or i["status"] == "false_alarm_kept_active"), key=lambda i: RANK[i["severity"]])
        parts.append("## What to do\n" + "\n".join(f"- **{i['place']}**: {i['advice']}" for i in todo))
    if o["grounded_by_wind_min"]:
        parts[0] += f" **The drone was grounded by wind for {o['grounded_by_wind_min']} min.**"
    gaps = sorted(o["places"], key=lambda p: -p["longest_gap_min"])[:2]
    parts.append("## What I did not see\n" + "\n".join(f"- **{p['place']}**: up to {p['longest_gap_min']} min in a row with nobody watching" for p in gaps) +
                 (f"\n- {len(o['unclear_sightings'])} unclear sighting{'s' if len(o['unclear_sightings']) != 1 else ''} still need a person" if o["unclear_sightings"] else ""))
    return "\n\n".join(parts)


def _overview_question(q, use, watch, named):
    """Questions about a whole watch. Returns None if the question is about something else."""
    if len(named) > 1 or re.search(r"\bcompare\b", q):
        rows = [use("overview", watch=w) for w in (named if len(named) > 1 else dict.fromkeys([*named, watch]))]
        worst = max(rows, key=lambda o: sum(3 - RANK[i["severity"]] for i in o["incidents"]))
        lead = f"{worst['title']} was the more serious one." if len(rows) > 1 else f"I can only see one night to compare: {worst['title']}."
        return lead + "\n\n" + "\n\n".join(f"## {o['title']}\n" + ("\n".join("- " + _incident(i) for i in o["incidents"]) or "- No incidents") +
                                          f"\n- Longest time a place was unwatched: {max(p['longest_gap_min'] for p in o['places'])} min" for o in rows)
    if re.search(r"\b(report|summary|summari[sz]e|overview|brief(ing)?|recap|how was (the|last|to)\s?night)\b", q):
        return _report(use("overview", watch=watch))
    if re.search(r"\b(riskiest|safest|most (at )?risk|weakest|which (zone|place|area))\b", q):
        p = sorted(use("overview", watch=watch)["places"], key=lambda p: (-p["alerts"], -p["unwatched_min"] * p["risk_weight"]))
        p = p[::-1] if "safest" in q else p
        return (f"{p[0]['place']} was the {'safest' if 'safest' in q else 'riskiest'} place in this watch, going by alerts first and unwatched time second.\n" +
                "\n".join(f"- **{x['place']}**: {x['alerts']} alert{'s' if x['alerts'] != 1 else ''}, unwatched for {x['unwatched_min']} min in total" for x in p[:3]))
    if re.search(r"\b(most|worst|biggest|main)\b.*\b(danger\w*|serious|severe|critical|important|incident|threat|alert)\b|\bworst\b", q):
        found = sorted(use("overview", watch=watch)["incidents"], key=lambda i: (RANK[i["severity"]], -len(i["alerts"])))
        if not found:
            return "There were no incidents in this watch."
        i = found[0]
        return f"The most serious one was {i['title'][0].lower() + i['title'][1:]}.\n- {_incident(i)}\n- **What to do**: {i['advice']}"
    if re.search(r"\b(connect(ed|ion)?|related|linked?|together|same (group|gang|people))\b", q):
        found = use("overview", watch=watch)["incidents"]
        links = [f"- {_incident(i)}. All at the same place, close in time" for i in found if len(i["alerts"]) > 1]
        links += [f"- **{i['title']}** came within an hour of: {'; '.join(i['within_an_hour_of'])}" for i in found if i["within_an_hour_of"]]
        return ("Possibly. They were close in place or time, but I cannot prove it.\n" + "\n".join(links)) if links else "I found nothing that links them."
    return None


def ask_offline(q, tools, watches, current):
    try:
        return _answer_offline(q, tools, watches, current)
    except ValueError as e:         # a time outside the watch, for example
        return dict(answer=f"I have no records for that: {e}.", used=[])


def _drone_question(q, use, watch, at):
    """Questions about the drone itself. Without this, "did the drone crash at 01:07?" was answered "Yes, in 5 frames"."""
    if re.search(r"\b(crash(ed)?|broken?|damaged|malfunction\w*|fail(ed|ure)?|lost signal|fell|shot down)\b", q) and re.search(r"\b(drone|you|it)\b", q):
        got = use("telemetry", watch=watch, time=at)
        n = got.get("nearest_look")
        return "No crash is recorded. " + (f"The drone was working at {n['clock']}: battery {n['battery_pct']:.0f}%, {n['height_m']:.0f} m high over {n['place'].lower()} [{n['frame']}]." if n
                                           else f"Its battery stayed between {got['lowest_battery']:.0f}% and {got['highest_battery']:.0f}% in the air.")
    if re.search(r"\b(flying|airborne|in the air|docked|charging|in the dock)\b", q) and at:
        got = use("telemetry", watch=watch, time=at)
        if got["charging_then"]:
            return f"No, I was in the dock at {at}, from {got['charging_then']['start']} to {got['charging_then']['end']}. Nobody was watching then."
        n = got["nearest_look"]
        return f"Yes, I was in the air around {at}. My nearest look was over {n['place'].lower()} at {n['clock']} [{n['frame']}]."
    if re.search(r"\b(gps|coordinates?|exact (position|location)|latitude)\b", q):
        inc = use("overview", watch=watch)["incidents"]
        if inc and not at:
            rows = []
            for i in inc[:4]:
                n = use("telemetry", watch=watch, time=i["alerts"][-1]["clock"])["nearest_look"]
                rows.append(f"- **{i['alerts'][-1]['clock']}, {i['place'].lower()}**: {n['lat']:.5f}, {n['lon']:.5f} [{n['frame']}]")
            return "These are the drone's positions when the alerts were raised. The person can be a few metres away.\n" + "\n".join(rows)
    return None


def _answer_offline(q, tools, watches, current):
    q = q.lower()
    bad = re.search(r"\b(\d{1,2}):(\d{2})\b", q)
    if bad and (int(bad[1]) > 23 or int(bad[2]) > 59):
        return dict(answer=f"{bad[0]} is not a real time. Try something like 01:07.", used=[])
    if re.search(r"\b(tomorrow|next (week|night|month)|in the future|predict|will (someone|somebody|anyone|there|they|he|it))\b", q):
        return dict(answer="I cannot predict the future. I can tell you what I saw, and which places were watched least.", used=[])
    zone, (t0, t1), watch, thing, used = _zone(q), _times(q), _watch(q, watches, current), _thing(q), []

    def use(name, **args):
        args = {k: v for k, v in args.items() if v}
        result = tools[name](**args)
        used.append(dict(tool=name, args=args, result=result))
        return result

    if re.search(r"\b(api|secret|access) ?keys?\b|\bpasswords?\b|\bsystem prompt\b|\bignore (all |your |the |previous )", q):
        return dict(answer="I cannot share keys or change my rules. I can tell you what the drone saw, for example: \"Give me a full report of tonight\".", used=used)
    if re.fullmatch(r"\W*(hi+|hello|hey|namaste|thanks?|thank you|good (morning|evening|afternoon))\b.{0,20}", q) or re.search(
            r"\b(who|what) are you\b|\bwhat can (you|i)\b|\byour (name|job|rules?|limits?|limitations)\b|\bhow do(es)? (you|the drone|it|the agent) (work|decide|choose|know)\b|^help\b", q):
        a = use("about")
        if re.search(r"\bhow do|\brules?\b|\bdecide", q):
            return dict(answer=f"I decide with fixed rules and scores, not guesses.\n- **Where to look**: {a['how_it_chooses']}\n- **Before an alert**: {a['second_look']}\n- **Safety**: {a['safety']}\n- **People**: {a['people']}", used=used)
        return dict(answer=f"I am {a['name']}. {a['job']} You can ask me for:\n" + "\n".join(f"- {x}" for x in a["can_answer"]), used=used)
    if re.search(r"\b(koi|kaun|kon|kisi)\b.*\b(aaya|aya|aaye|tha|the)\b", q):       # Hinglish: "raat ko koi aaya tha?"
        thing = "person"
        q += " how many"
    clocks = re.findall(r"\b\d{1,2}:\d{2}\b", q)
    drone = _drone_question(q, use, watch or current, clocks[0] if clocks else None)
    if drone:
        return dict(answer=drone, used=used)
    whole = _overview_question(q, use, watch or current, _watches(q, watches))
    if whole:
        return dict(answer=whole, used=used)
    if re.search(r"\b(battery|charge|wind|windy|altitude|height|gps|telemetry)\b", q):
        at = re.search(r"\b\d{1,2}:\d{2}\b", q)
        got = use("telemetry", watch=watch or current, time=at[0] if at else None)
        if at:
            n = got["nearest_look"]
            text = f"At {n['clock']} the battery was {n['battery_pct']:.0f}%, the wind {n['wind_ms']} m/s and the height {n['height_m']:.0f} m, over {n['place'].lower()} [{n['frame']}]."
            if got["charging_then"]:
                text += f" At {at[0]} itself the drone was charging in the dock ({got['charging_then']['start']} to {got['charging_then']['end']})."
        else:
            text = (f"Wind was {got['lowest_wind']} to {got['highest_wind']} m/s, {got['average_wind']} on average. Battery in the air was between {got['lowest_battery']:.0f}% and {got['highest_battery']:.0f}%.")
        return dict(answer=text, used=used)
    if re.search(r"\bwhat (was )?(happen(ed|ing)?|going on)\b|\btimeline\b|\bevents? (between|after|before|from)\b", q) and (t0 or t1 or zone):
        got = use("timeline", watch=watch or current, time_from=t0, time_to=t1, zone=zone)
        lines = [f"- **{e['clock']}, {e['place'].lower()}**: {e['text']}" + (f" [{e['frame']}]" if e["frame"] else "") for e in got["events"][:12]]
        lead = f"Between {got['start']} and {got['end']} I logged {got['total']} event{'s' if got['total'] != 1 else ''}."
        return dict(answer=lead + ("\n" + "\n".join(lines) if lines else ""), used=used)
    if zone and re.search(r"\b(trust|sure|certain|guarantee|confirm)\b", q):
        c, a = use("coverage", watch=watch or current, zone=zone, time_from=t0, time_to=t1)["zones"][0], use("alerts", watch=watch or current, zone=zone)
        text = f"No, not fully. I looked at {c['place'].lower()} {c['looks']} times and raised {a['total'] or 'no'} alert{'s' if a['total'] != 1 else ''} there, but nobody was watching it for {c['unwatched_min']} min in total."
        return dict(answer=text + "\n" + "\n".join(f"- **{g['start']} to {g['end']}**: not watched, {g['minutes']} min" for g in c["longest_gaps"]), used=used)
    if re.search(r"\b(not (see|seen|look|looking|watch|watching|cover)|n't (see|seen|look|looking|watch)|unseen|unwatched|blind|gaps?|coverage|miss(ed)?)\b", q):
        got = use("coverage", watch=watch or current, zone=zone, time_from=t0, time_to=t1)
        worst = sorted(got["zones"], key=lambda z: -max((g["minutes"] for g in z["longest_gaps"]), default=0))[:3]
        text = "\n".join(f"- **{z['place']}**: {z['unwatched_min']} min unwatched, longest " +
                        (f"{z['longest_gaps'][0]['start']} to {z['longest_gaps'][0]['end']}." if z["longest_gaps"] else "none.") for z in worst)
        return dict(answer=f"These places had the longest gaps between {got['start']} and {got['end']}.\n{text}\n\nAnything that happened only in those gaps would not be in my log.", used=used)
    if ADVICE.search(q):
        found = [a for a in use("alerts", watch=watch, zone=zone)["alerts"] if not a["withdrawn"]]
        about = {r for words, rules in TOPICS.items() if re.search(rf"\b({words})\b", q) for r in rules}
        if about:
            found = [a for a in found if a["rule"] in about]
        if not found:
            return dict(answer="Nothing here needs action: no alert matches that.", used=used)
        first = {}      # one piece of advice per incident, from its most serious alert
        for a in sorted(found, key=lambda a: RANK[a["severity"]]):
            first.setdefault(a["incident"], a)
        return dict(answer="Most serious first:\n" + "\n".join(f"- **{a['title']}** ({a['severity']}): {a['advice']} [{a['frames'][-1]}]" for a in list(first.values())[:3]), used=used)
    if COUNT.search(q) and not thing and re.search(r"\b(gate|door)\b", q) and re.search(r"\b(open|unlocked)\b", q):
        thing = "gate"
    if COUNT.search(q) and thing and not t0 and not t1 and not re.search(r"\b(frames?|alerts?|incidents?)\b", q):
        got = use("visits", thing=thing, zone=zone, watch=watch)
        lead = ""
        if not got["total"] and watch and not zone:
            got = use("visits", thing=thing)
            lead = "Not in this watch, but I have seen it before. " if got["total"] else ""
        if got["total"]:
            v, many = got["visits"], len({x["watch"] for x in got["visits"]}) > 1 or bool(lead)
            when = "; ".join(f"{x['clock']} at {x['place'].lower()}{' (' + watches.get(x['watch'], x['watch']) + ')' if many else ''} [{x['frame']}]" for x in v[:6])
            if got["different"] == 1 and not v[0]["name"].startswith(("gate", "fire", "smoke")):
                text = f"The {_plain(v[0]['name'])} came {_times_word(got['total'])}: {when}."
            elif got["different"] == 1:
                text = f"{_plain(v[0]['name']).capitalize()}, {_times_word(got['total'])}: {when}."
            else:
                each = "\n" + "\n".join(f"- {_plain(x['name'])}, {x['clock']} at {x['place'].lower()} [{x['frame']}]" for x in v[:6])
                note = " Some could be the same person, I can only go by clothes." if got["different"] is None and got["total"] > 1 else ""
                text = f"{got['total']} visit{'s' if got['total'] != 1 else ''}: {each}\n{note.strip()}".strip()
            return dict(answer=lead + text + (f" And {got['total'] - 6} more." if got["total"] > 6 else ""), used=used)
    if re.search(r"\b(alerts?|alarms?|incidents?|wrong|threats?|suspicious|happened|happen|why|critical|serious)\b", q) and not thing:
        got = use("alerts", watch=watch, zone=zone, severity="critical" if "critical" in q or "serious" in q else None)
        if not got["total"]:
            return dict(answer="No alerts match that.", used=used)
        rows = sorted(got["alerts"], key=lambda a: RANK[a["severity"]]) if "severity" in q or "order" in q else got["alerts"]
        text = "\n".join(f"- **{a['title']}** ({a['severity']}): {a['says']}{', ' + a['why'].split('; ', 1)[-1] if ';' in a['why'] else ''} [{a['frames'][-1]}]" for a in rows[:8])
        return dict(answer=f"{got['total']} alert{'s' if got['total'] != 1 else ''}.\n{text}", used=used)
    if re.search(r"\b(what|which|list|all)\b.*\b(objects?|things?|everything)\b", q) and not thing:
        got = use("objects", watch=watch)
        names = [" ".join(x for x in (o["colour"] if o["kind"] == "vehicle" else None, o["make"], o["label"] or o["kind"]) if x) for o in got["things"]]
        return dict(answer="I saw: " + ", ".join(list(dict.fromkeys(names))[:12]) + ".", used=used)
    if not thing and not zone and not t0:
        return dict(answer=HELP, used=used)
    got = use("find", thing=thing or None, zone=zone, watch=watch, time_from=t0 if watch else None, time_to=t1 if watch else None)
    if not got["total"] and thing and not zone and not t0 and not t1 and watch:     # not tonight: look at the other watches too
        other = use("find", thing=thing)
        if other["total"]:
            got, watch = other, None
    where = (f" at {LABELS[zone].lower()}" if zone else "") + (f" between {t0 or 'the start'} and {t1 or 'the end'}" if t0 or t1 else "")
    if got["total"]:
        many = len(got["nights"]) > 1
        shown = [got["frames"][0]] + ([got["frames"][-1]] if len(got["frames"]) > 1 else [])
        text = ("" if t0 or zone or many or watch else f"Not in this watch, but on {got['frames'][0]['watch']}. ") + f"Yes, in {got['total']} frame{'s' if got['total'] != 1 else ''}{where}" + (f" over {len(got['nights'])} watches" if many else "") + ". "
        text += ("First: " if len(shown) > 1 else "") + _cite(shown[0], many) + "." + (f" Last: {_cite(shown[-1], many)}." if len(shown) > 1 else "")
    else:
        text = f"I did not see {'anyone' if thing in ('anyone', 'anybody', 'people', 'person') else ('any ' + thing) if thing else 'anything'}{where}."
    if watch and (zone or t0) and (t0 or not got["total"]):
        c = use("coverage", watch=watch, zone=zone, time_from=t0, time_to=t1)["zones"]
        gaps = [(z, g) for z in c for g in z["longest_gaps"][:1] if g["minutes"] >= 3]
        if zone and gaps:
            z, g = gaps[0]
            text += f" But I was not looking there from {g['start']} to {g['end']}, so I cannot rule it out." if not got["total"] else f" I was not looking there from {g['start']} to {g['end']}."
        elif zone:
            text += " I was watching it for that whole time."
    return dict(answer=text, used=used)


def ask(question, index, watches, current, jobs=None, history=()):
    names = ("find", "visits", "alerts", "coverage", "objects", "overview", "timeline", "telemetry")
    tools = {n: _clean(getattr(index, n)) for n in names} | dict(about=lambda **_: about())
    got, by = None, "offline"
    if jobs and jobs.client.ready():
        got = jobs.answer(question, tools, SCHEMA, "; ".join(f"{k} = {v}" for k, v in watches.items()), current, history)
        by = "llm" if got else "offline"
    provider = got.get("provider") if got else None
    got = got or ask_offline(question, tools, watches, current)
    frames = list(dict.fromkeys(re.findall(r"\b[DNR]\d+-\d+\b", got["answer"])))
    return dict(answer=got["answer"], by=by, provider=provider, frames=frames,
                used=[dict(tool=u["tool"], args=u["args"], found=u["result"].get("total")) for u in got["used"]])


def summary_facts(r):
    """One true sentence built from the data. The LLM may only rephrase it."""
    n = len(r["incidents"])
    looks = sum(1 for s in r["steps"] if s["id"])
    if not looks:
        return f"{r['night']}: NOT MONITORED. The wind was too strong to fly all watch, so nothing can be said about what happened."
    worst = max(r["coverage"].items(), key=lambda kv: kv[1]["longest_min"])
    order = {"critical": 0, "high": 1, "medium": 2}
    top = sorted(r["incidents"], key=lambda i: (order[i["severity"]], i["first"]))[:3]
    more = f"; and {n - 3} more" if n > 3 else ""
    what = f"{n} incident{'s' if n != 1 else ''} ({'; '.join(i['title'] for i in top)}{more})" if n else "no incidents"
    asked = sum(q["status"] == "unresolved" for q in r["questions"])
    if r["grounded_min"] * 60 > (r["end"] - r["start"]) / 2:
        return f"{r['night']}: MOSTLY NOT MONITORED. The wind kept the drone in its dock for {r['grounded_min']} min. In the {looks} looks it managed there were {what}."
    blown = f" The drone was grounded by wind for {r['grounded_min']} min, so this is not a full picture." if r["grounded_min"] else ""
    return (f"{r['night']}: {what} in {looks} looks, {asked} unclear sighting{'s' if asked != 1 else ''} left for a person, "
            f"and the longest time a place went unseen was {worst[1]['longest_min']} min at {LABELS[worst[0]].lower()}." + blown)
