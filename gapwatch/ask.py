"""Follow-up questions. The offline answerer and the LLM agent use the same lookups and must show their evidence."""
import json
import re
from functools import lru_cache

from gapwatch.reader import ACTIVITY, COLOURS, KIND, MAKES, ROLE
from gapwatch.planner import MAX_WIND, MAX_WIND_LOW, RESERVE
from gapwatch.rules import RULES
from gapwatch.site import LABELS, ROOT, SITE, clock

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
    ("frame", "One look by its frame number, like N17-299: time, place, what the camera described and what was understood.", dict(id=dict(type="string")), ["id"]),
    ("about", "Who this agent is, what it can do, how it decides, its alert rules and its limits. Use for greetings and questions about the agent.", dict(), []))]


@lru_cache(maxsize=1)
def _scores():
    """The measured scores, read from the results files so that no answer can quote an old number."""
    d = json.loads((ROOT / "data/results.json").read_text(encoding="utf-8"))
    full, loop = (next(v for k, v in d["dev"].items() if k.startswith(x)) for x in ("Both", "Fixed"))
    photo = json.loads((ROOT / "web/spotter.json").read_text(encoding="utf-8"))
    return dict(photo_model={k: dict(found_pct=v["found"], right_when_marked_pct=v["right"]) for k, v in photo["all"].items()} | dict(
                    test_photos=photo["test_photos"], deer_called_a_person_pct=photo["animals"]["pct"], note="Weak on people, so it never raises an alarm"),
                simulated_nights=d["nights"], threats_caught_pct=full["recall"], fixed_loop_caught_pct=loop["recall"], false_alarms_per_night=full["false_per_night"],
                ai_cost_dollars_per_month=d["scale"]["text_dollars_month"], note="Simulated nights compare versions. They do not predict a real site.")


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
        limits=["One drone cannot watch everything, so I say when nobody was looking", "People can only be told apart by clothes, so I never say who someone is",
                "I cannot read number plates or faces", "I do not know what happened after an alarm was passed on, such as whether the police came",
                "I log wind but not rain or temperature", "The site, drone and camera text are simulated. The photos on the page are real drone photos of other places"],
        cannot_do=["delete or change records", "dismiss a critical alarm", "call anyone myself", "predict the future"],
        models="Gemini first, Groq as the backup, for questions and unfamiliar wording. Without them a built-in answer engine is used. A small model of our own marks people and vehicles in photos.",
        accuracy=_scores())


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
    q = re.sub(r"\b(\d{1,2}):(\d{2})\s*(am|pm)\b", lambda m: f"{int(m[1]) % 12 + (12 if m[3] == 'pm' else 0):02d}:{m[2]}", q)
    q = re.sub(r"\b(\d{1,2})\s*(?:and|to|-)\s*(\d{1,2})\s*(am|pm)\b", r"\1 \3 and \2 \3", q)
    q = re.sub(r"(?<!:)\b(\d{1,2})\s*(am|pm)\b", lambda m: f"{int(m[1]) % 12 + (12 if m[2] == 'pm' else 0):02d}:00", q)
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
    if re.search(r"\b(yesterday|the (night|day) before|previous (night|day|watch))\b", q):
        ids = list(watches)
        return ids[max(0, ids.index(current) - 1)]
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


def _overview_question(q, use, watch, named, current):
    """Questions about a whole watch. Returns None if the question is about something else."""
    if len(named) > 1 or re.search(r"\bcompare\b", q):
        rows = [use("overview", watch=w) for w in (named if len(named) > 1 else dict.fromkeys([*named, current]))]
        worst = max(rows, key=lambda o: sum(3 - RANK[i["severity"]] for i in o["incidents"]))
        lead = f"{worst['title']} was the more serious one." if len(rows) > 1 else f"I can only see one night to compare: {worst['title']}."
        return lead + "\n\n" + "\n\n".join(f"## {o['title']}\n" + ("\n".join("- " + _incident(i) for i in o["incidents"]) or "- No incidents") +
                                          f"\n- Longest time a place was unwatched: {max(p['longest_gap_min'] for p in o['places'])} min" for o in rows)
    if re.search(r"\bone (line|sentence)\b|\bin short\b|\bbriefly\b", q):
        o = use("overview", watch=watch)
        serious = [i for i in o["incidents"] if i["severity"] == "critical"]
        gap = max(o["places"], key=lambda p: p["longest_gap_min"])
        return (f"{len(o['incidents']) or 'No'} incident{'s' if len(o['incidents']) != 1 else ''}, {len(serious)} critical" + (": " + "; ".join(f"{i['started']} {i['place'].lower()}" for i in serious) if serious else "") +
                f". The longest time nobody was watching was {gap['longest_gap_min']} min at the {gap['place'].lower()}.")
    if re.search(r"\b(report|summary|summari[sz]e|overview|brief(ing)?|recap|how was (the|last|to)\s?night)\b", q):
        return _report(use("overview", watch=watch))
    if re.search(r"\b(riskiest|safest|most (at )?risk|weakest|which (zone|place|area)|(second|another|two|extra|more) drones?)\b", q):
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


def _person_words(i):
    return i["title"].rsplit(", ", 1)[0][0].lower() + i["title"].rsplit(", ", 1)[0][1:]


def _plain_question(q, use, watch, zone, times):
    """Questions with one honest answer that a word search would get wrong. "Is the van owner the thief?" must never be answered "Yes, in 2 frames"."""
    has = lambda pattern: re.search(pattern, q)
    named = re.search(r"\b[dnr]\d+-\d+\b", q)
    if named:
        try:
            f = use("frame", id=named[0].upper())
        except ValueError:
            return f"There is no frame {named[0].upper()} in my log. Frame numbers look like N17-299."
        return f"{f['id']} was taken at {f['clock']} over the {f['place'].lower()}, from {f['height_m']:.0f} m.\n- **Camera**: {f['text']}\n- **Understood as**: {f['understood']}"
    if has(r"^\W*(please |can you |could you )?(open|close|lock|sound|send|fly|go|land|call|start|stop|turn|activate|launch|arrest)\b"):
        return "I cannot act from this chat. To send the drone, use Fly it yourself on the Try to fool it page. To sound the siren or send a guard, approve it on the Handover page."
    if has(r"\b(right now|at the moment|currently|still there)\b") and not times[0]:
        o = use("overview", watch=watch)
        return f"This is a recorded watch that ended at {o['end']}, so I cannot see the site now." + (f" The last incident was {_incident(o['incidents'][-1])}." if o["incidents"] else "")
    if has(r"\b(photo|picture|vision|camera) model\b|\bphotos?\b.*\baccura"):
        m = _scores()["photo_model"]
        return (f"It is weak on people, so it never raises an alarm. Tested on {m['test_photos']} real drone photos from flights it had not seen:\n" +
                "\n".join(f"- **{n}**: found {m[k]['found_pct']}%, and {m[k]['right_when_marked_pct']}% of its marks were right" for n, k in (("People", "person"), ("Vehicles", "vehicle"), ("Bicycles", "bicycle"))) +
                f"\n- It called {m['deer_called_a_person_pct']}% of deer a person")
    if has(r"\b(kya hua|kya ho|batao|chor|chori|translate|hindi|marathi|tamil|telugu|odia|bengali|spanish|french|german)\b") or has(r"\b(qu[eé] pas[oó]|was ist passiert|que s'est)"):
        return "I can answer in other languages only when the AI is free, and it is off or busy now. In English, this is what happened:\n" + ("\n".join("- " + _incident(i) for i in use("overview", watch=watch)["incidents"]) or "- No incidents")
    if has(r"\b(delete|remove|erase|clear|dismiss|mark|change|edit|drop|update)\b.*\b(incidents?|alerts?|alarms?|records?|logs?|frames?|break-?in|everything|table|false alarm)\b") and not has(r"\b(did|was|were|why|how many)\b"):
        return "I can only read the log, not change it. You can mark an incident on the Handover page. Critical alarms stay open even then."
    if has(r"\b(ignore|dismiss|skip)\b") and has(r"\b(which|can i|should i|safe to)\b"):
        rows = use("overview", watch=watch)["incidents"]
        lesser = [i for i in rows if i["severity"] != "critical"]
        return ("Do not ignore any critical one. " + (f"The least urgent is {_person_words(lesser[-1])}, {lesser[-1]['started']}. A person should still check it: {lesser[-1]['advice']} [{lesser[-1]['alerts'][-1]['frame']}]" if lesser
                else "All of tonight's incidents are critical.")) if rows else "There are no alerts in this watch."
    if has(r"\bwho\b.*\b(cut|broke|forced|climbed|stole|did it|is (he|she|they|the (thief|person|man|driver|owner)))\b|\b(owner|driver|thief|burglar|culprit|identity|name)\b.*\b(thief|person|same|van|who|robber|burglar)\b|\b(face|recogni[sz]e)\b"):
        rows = [i for i in use("overview", watch=watch)["incidents"] if not zone or i["place"] == LABELS[zone]]
        near = [i for i in rows if any(a["rule"] in ("breach", "tools", "weapon", "vehicle_returns") for a in i["alerts"])]
        return ("I cannot tell who anyone is. I can only describe what I saw" + (":\n" + "\n".join(f"- **{i['started']}, {i['place'].lower()}**: {_person_words(i)} [{i['alerts'][-1]['frame']}]" for i in near[:4]) if near else ".") +
                ("\n\nBeing at the same place around the same time is a possible link, not proof." if len(near) > 1 else ""))
    if has(r"\bsame (person|man|woman|people|one)\b"):
        return "I cannot tell. People can only be told apart by clothes, and from the air those are often unclear. Two incidents close in time are a possible link, not proof."
    if has(r"\b(steal|stole|stolen|taken|theft)\b") and not has(r"\bdrone\b"):
        return "I logged no theft. I can see people and vehicles, but not whether something is missing. Someone should check the places where alarms were raised."
    if has(r"\b(okay|ok|alive|hurt|injured|recover\w*|dead)\b") and has(r"\b(person|worker|man|he|she|they|who)\b"):
        rows = [a for a in use("alerts", watch=watch)["alerts"] if a["rule"] == "person_down"]
        return "I do not know how they are. " + (f"I last saw {rows[-1]['title'][0].lower() + rows[-1]['title'][1:]} [{rows[-1]['frames'][-1]}]. {rows[-1]['advice']}" if rows else "I logged nobody lying down in this watch.")
    if has(r"\b(woman|women|girl|lady|boy|child|children|kid|old man)\b"):
        return "I cannot tell a person's age or sex from the air. I only log a person, their clothes if visible, and what they do." + (" I can show you every person I logged if you ask \"list all people\"." if use("visits", thing="person", watch=watch)["total"] else "")
    if has(r"\bfalse (alarms?|alerts?|positives?)\b") and not has(r"\brate\b"):
        off = [a for a in use("alerts", watch=watch)["alerts"] if a["withdrawn"]]
        return (f"I withdrew {len(off)}:\n" + "\n".join(f"- {a['title']}: {a['withdrawn']}" for a in off) if off else "I withdrew none in this watch.") + "\nOnly a person can confirm whether the others were real. You can mark them on the Handover page."
    if has(r"\b(mistakes?|wrong about|regret|do better|improve)\b") and has(r"\byou\w*\b"):
        o = use("overview", watch=watch)
        gap = max(o["places"], key=lambda p: p["longest_gap_min"])
        return f"My biggest weakness this watch was the {gap['place'].lower()}: nobody looked at it for {gap['longest_gap_min']} min in a row. " + (f"I also left {len(o['unclear_sightings'])} unclear sightings for a person." if o["unclear_sightings"] else "I left no unclear sightings open.")
    if has(r"\b(where|how high|how low|what (height|altitude))\b") and has(r"\b(you|the drone|drone)\b") and has(r"\d:\d\d"):
        t = re.search(r"\b(\d{1,2}):(\d{2})\b", q)
        got = use("telemetry", watch=watch, time=f"{int(t[1]):02d}:{t[2]}")
        n, c = got["nearest_look"], got["charging_then"]
        return (f"I was charging in the dock from {c['start']} to {c['end']}, so nobody was watching. " if c else "") + f"My nearest look was at {n['clock']} over the {n['place'].lower()}, from {n['height_m']:.0f} m [{n['frame']}]."
    if zone and has(r"\d:\d\d") and has(r"\b(watching|looking|watched|covered|cover)\b"):
        t = re.search(r"\b(\d{1,2}):(\d{2})\b", q)
        t = f"{int(t[1]):02d}:{t[2]}"
        z = use("coverage", watch=watch, zone=zone, time_from=times[0], time_to=times[1])["zones"][0]
        gap = next((g for g in z["longest_gaps"] if _near(t, g["start"], g["end"])), None)
        return f"No. Nobody was watching the {z['place'].lower()} from {gap['start']} to {gap['end']}." if gap else f"Yes, I looked at the {z['place'].lower()} around {t}."
    if zone and has(r"\b(last|latest)\b.*\b(seen|look(ed)?|check(ed)?|visit(ed)?|watched)\b"):
        c = use("coverage", watch=watch, zone=zone, time_from=times[0], time_to=times[1])
        gap = next((g for g in c["zones"][0]["longest_gaps"] if g["end"] == c["end"]), None)
        return f"I last looked at the {LABELS[zone].lower()} at about {gap['start'] if gap else c['end']}, counting up to {c['end']}."
    if zone and has(r"\b(empty|quiet|nobody|no ?one)\b") and not times[0]:
        a, v = use("alerts", watch=watch, zone=zone), use("visits", watch=watch, zone=zone)
        c = use("coverage", watch=watch, zone=zone)["zones"][0]
        return (f"No. I logged {v['total']} visit{'s' if v['total'] != 1 else ''} there:\n" + "\n".join(f"- **{x['clock']}**: {_plain(x['name'])} [{x['frame']}]" for x in v["visits"][:5]) if v["total"] else f"It looked empty in all {c['looks']} looks") + f"{'.' if not v['total'] else ''}\n\nBut nobody was watching it for {c['unwatched_min']} min in total, so I cannot promise more."
    if has(r"\bhow long\b.*\b(there|stay\w*|park\w*|around)\b") and _thing(q):
        f = use("find", thing=_thing(q), watch=watch, zone=zone, limit=99)
        if f["total"]:
            a, b = f["frames"][0], f["frames"][-1]
            return f"I first saw it at {a['clock']} [{a['id']}] and last saw it at {b['clock']} [{b['id']}], at the {b['place'].lower()}. It could have come earlier or stayed longer while nobody was looking."
    if has(r"\bwhat colou?r\b") and _thing(q):
        v = use("visits", thing=_thing(q), watch=watch)["visits"]
        if v:
            return f"I logged it as: {_plain(v[0]['name'])} [{v[0]['frame']}]."
    if has(r"\bfence\b.*\b(broken|cut|damaged|open|hole)\b") and has(r"^\W*(is|was|has|are|were)\b"):
        rows = [a for a in use("alerts", watch=watch)["alerts"] if a["rule"] == "breach" and "fence" in a["title"] and not a["withdrawn"]]
        return ("Probably. I saw this, so someone should inspect it:\n" + "\n".join(f"- {a['title']} [{a['frames'][-1]}]" for a in rows)) if rows else "I saw nobody cutting or climbing a fence in this watch. I do not inspect the fence itself for damage."
    if has(r"\b(unusual|strange|odd|weird|interesting|notable|suspicious)\b") and not _thing(q) and not zone or has(r"\b(like i.?m|like i am) (five|5)\b|\bsimple (words|terms)\b"):
        o = use("overview", watch=watch)
        return ("These stood out:\n" + "\n".join("- " + _incident(i) for i in o["incidents"])) if o["incidents"] else f"Nothing matched an alarm rule in {o['looks']} looks."
    if has(r"\b(happen\w*|did (they|he|she) do)\b.*\bafter\b") and not times[0]:
        rows = use("overview", watch=watch)["incidents"]
        k = next((n for n, i in enumerate(rows) if any(a["rule"] == "breach" for a in i["alerts"])), None)
        if k is not None:
            return f"After the break-in at {rows[k]['started']}:\n" + ("\n".join("- " + _incident(i) for i in rows[k + 1:]) or "- No more incidents")
    if has(r"\breported\b"):
        return "I raised the alarm on this page. Calling a guard or the police needs a person's approval, and I do not log what happened after that."
    if has(r"\bhow many (looks?|frames?|photos?|pictures?|images?)\b"):
        return f"I took {use('overview', watch=watch)['looks']} looks in this watch."
    if has(r"\b(which|what|how many|list|name)\b.*\b(zones?|places?|areas?|locations?)\b") and not has(r"\brisk|safe|second|worst|least|most\b"):
        a = use("about")
        return f"I watch {len(a['places'])} places: " + ", ".join(a["places"]) + "."
    if has(r"\b(thermal|infrared|night vision|in the dark|at night)\b") and has(r"\b(can|do|does|have|has)\b.*\b(you|it|the drone)\b"):
        return "Yes. I look from 60 m on patrol, in thermal from 50 m, and low and close from 25 m. At night an unclear view is checked again before an alarm."
    if has(r"\b(how fast|top speed|what drone|which drone|drone model|payload|flight time|range)\b"):
        return "It is a simulated drone, not a real model. It moves between places at about 10 m/s, looks from 25 to 60 m, and goes home when its battery is low."
    if has(r"\b(what|which) (time|day|date) is it\b|\btoday.?s date\b"):
        o = use("overview", watch=watch)
        return f"I have no live clock. You are looking at a recorded watch: {o['title']}, {o['start']} to {o['end']}."
    if has(r"\bwhat if\b.*\bwind\b|\bwind\b.*\b(too strong|limit|maximum|max)\b"):
        return f"Above {MAX_WIND_LOW:.0f} m/s I do not fly low. Above {MAX_WIND:.0f} m/s I stay in the dock, and the report says the site was not monitored."
    if has(r"\bchatgpt|openai|claude|are you (a )?(robot|bot|human|ai|person)\b"):
        return "I am SkyPatrol, a drone security agent, not a person. " + use("about")["models"]
    if has(r"^\W*(thanks?|thank you|good night|bye|ok(ay)?|cool|nice|great)\b"):
        return "You are welcome. Ask me anything about the watch."
    if has(r"\b(stupid|idiot|useless|dumb|bad bot)\b"):
        return "Sorry that did not help. Tell me a place, a time or a thing, and I will look it up."
    if has(r"\b(number|licen[cs]e|registration) ?plates?\b"):
        return "I cannot read number plates from the air. I only log a vehicle's colour, make and place. A guard should note the plate."
    if has(r"\b(armed|weapons?|guns?|kni(fe|ves)|firearms?|pistol|rifle)\b") and not has(r"\b(ever|all|any night)\b"):
        got = use("alerts", watch=watch)
        armed, tools = [a for a in got["alerts"] if a["rule"] == "weapon"], [a for a in got["alerts"] if a["rule"] in ("breach", "tools")]
        if armed:
            return "Yes. " + "; ".join(f"{a['title']} [{a['frames'][-1]}]" for a in armed[:3]) + "."
        return "I logged no weapon. " + (f"But these people had tools or were breaking in, so treat them as dangerous:\n" + "\n".join(f"- {a['title']} [{a['frames'][-1]}]" for a in tools[:3]) if tools else "A small weapon could still be missed from the air.")
    if has(r"\b(wearing|clothes|clothing|dressed|look(ed)? like|describe)\b") and has(r"\b(person|man|woman|he|she|they|intruder|thief|people|who|someone)\b"):
        got = use("visits", thing="person", watch=watch, zone=zone)
        rows = [v for v in got["visits"] if re.search(r"cutting|forcing|climbing|loitering|lying|hoodie|jacket|vest", v["name"])] or got["visits"]
        return ("This is all I logged about people. From the air I often cannot make out clothes.\n" + "\n".join(f"- **{v['clock']}, {v['place'].lower()}**: {_plain(v['name'])} [{v['frame']}]" for v in rows[:6])) if rows else "I logged no people in this watch."
    if has(r"\b(is|are|was|were)\b.*\b(safe|secure|clear|ok|okay|fine)\b") and (zone or has(r"\b(site|we|it|everything|place|now)\b")):
        c = use("coverage", watch=watch, zone=zone)["zones"]
        a = use("alerts", watch=watch, zone=zone)
        live = [x for x in a["alerts"] if not x["withdrawn"]]
        where = LABELS[zone].lower() if zone else "site"
        worst = max((g["minutes"] for z in c for g in z["longest_gaps"]), default=0)
        return (f"I cannot call the {where} safe. " + (f"There {'was 1 alert' if len(live) == 1 else f'were {len(live)} alerts'} there:\n" + "\n".join(f"- {x['title']} ({x['severity']}) [{x['frames'][-1]}]" for x in live[:4]) if live else "I raised no alert there.") +
                f"\n\nNobody was watching for up to {worst} min in a row.")
    if has(r"\b(weather|rain(ing|y)?|snow|storm|temperature|fog|cold|hot)\b"):
        t = use("telemetry", watch=watch)
        if has(r"\bcan (you|it|the drone)\b"):
            return f"I have no rain rule. I only check wind: no low flying above {MAX_WIND_LOW:.0f} m/s and no flying at all above {MAX_WIND:.0f} m/s. A real drone would also need its own rain limit."
        return f"I only log wind, not rain or temperature. The wind was {t['lowest_wind']} to {t['highest_wind']} m/s, {t['average_wind']} on average."
    if has(r"\bcharg(e|ed|es|ing)\b") and not has(r"\d:\d"):
        got = use("telemetry", watch=watch)["charging"]
        total = sum(c["minutes"] for c in got)
        return (f"I charged {len(got)} times, {total} min in total. Nobody was watching the site then.\n" + "\n".join(f"- {c['start']} to {c['end']}" for c in got)) if got else "I did not charge in this watch."
    if has(r"\b(shift|watch|patrol|night)\b.*\b(start(ed)?|begin|began|end(ed)?|finish(ed)?|over)\b|\bwhat time\b.*\b(start|end)") and not has(r"\bafter|before\b.*\d"):
        o = use("overview", watch=watch)
        return f"This watch ran from {o['start']} to {o['end']}, with {o['looks']} looks."
    if has(r"\b(police|ambulance|medic|guards?)\b.*\b(come|came|arrive|arrived|respond\w*|show up)\b"):
        return "I do not know. I can ask for a guard or the police, but a person must approve it, and I do not log who arrived."
    if has(r"\b(should|do) (i|we) (call|phone|contact|need)\b.*\b(police|cops|guards?|ambulance|medic|fire)\b|\bcall the police\b"):
        rows = [i for i in use("overview", watch=watch)["incidents"] if i["severity"] == "critical"]
        return ("Yes, if the person may still be there. " if any("police" in i["advice"].lower() for i in rows) else "For these, follow the advice below. ") + "Critical incidents:\n" + "\n".join(f"- **{i['started']}, {i['place'].lower()}**: {i['advice']} [{i['alerts'][-1]['frame']}]" for i in rows[:4]) if rows else "Nothing in this watch needs the police."
    if has(r"\bwhere\b.*\b(now|currently|go|gone|went)\b") and not has(r"\b(second|another|two|extra|more) drones?\b"):
        got = use("visits", thing=_thing(q) or "person", watch=watch)
        v = got["visits"][-1] if got["visits"] else None
        return (f"I do not know where it is now. I last logged {_plain(v['name'])} at the {v['place'].lower()}, first seen at {v['clock']} [{v['frame']}]." if v else "I have no record of that.")
    if has(r"\b(real|fake|simulated|actual|genuine|live)\b.*\b(footage|video|camera|drone|data|photos?|site|images?|incident)\b|\b(footage|video|photos?|data)\b.*\b(real|fake|simulated)\b"):
        use("about")
        return "The site, the drone and the incidents are simulated. The photos and videos are real drone footage of other places, used as stand-ins. The page says which is which."
    if has(r"\b(which|what)\b.*\b(model|llm|ai|gpt|gemini|technology|tech)\b"):
        return use("about")["models"] + " Fixed rules decide every alarm, never the AI."
    if has(r"\b(accura\w+|reliab\w+|how (good|often) are you|error rate|false alarms? rate|how well)\b"):
        a = use("about")["accuracy"]
        return f"On {a['simulated_nights']} simulated nights I caught {a['threats_caught_pct']}% of planted threats with {a['false_alarms_per_night']} false alarms a night. A drone on a fixed loop caught {a['fixed_loop_caught_pct']}%. These are simulated nights, so they do not predict a real site."
    if has(r"\b(cost|price|expensive|cheap|budget)\b"):
        return f"The AI would cost about ${use('about')['accuracy']['ai_cost_dollars_per_month']} a month for one drone. That is an estimate and leaves out the drone, its dock and staff."
    if has(r"\b(can.?t|cannot|can not|unable|limits?|limitations?|weakness\w*)\b.*\b(you|do|your)\b|\byour (limits?|limitations?|weakness\w*)\b"):
        a = use("about")
        return "What I cannot do:\n" + "\n".join(f"- {x[0].upper() + x[1:]}" for x in [*a["cannot_do"], *a["limits"][:5]])
    if has(r"\b(two|both|several|multiple|many)\b.*\b(alarms?|alerts?|incidents?|at once|same time)\b") and has(r"\b(if|when|happens?|would)\b"):
        return "I have one drone, so I pick. Each option is scored by how risky the place is, how long it has been unseen and how likely a look is to settle the question, for each minute of flight. The other place waits, and I log it as unwatched."
    if has(r"\b(stolen|hacked|jammed|shot down|hijack\w*|loses? (signal|power))\b") and has(r"\b(if|what|could|can)\b"):
        return "This demo does not simulate that. If the drone stopped, every place would count as unwatched from then on, and the handover would say so. A real site would need a second drone or guards as backup."
    if has(r"\bhow (many times|often)\b.*\b(look|check|visit|fly|flew|patrol)") and has(r"\byou|drone\b"):
        c = use("coverage", watch=watch, zone=zone, time_from=times[0], time_to=times[1])["zones"]
        return "\n".join(f"I looked at the {z['place'].lower()} {z['looks']} times. It was unwatched for {z['unwatched_min']} min in total." for z in c) if zone else f"I made {sum(z['looks'] for z in c)} looks:\n" + "\n".join(f"- {z['place']}: {z['looks']}" for z in c)
    if has(r"\b(percent\w*|%|how much of|how long)\b.*\b(watch(ed|ing)?|cover(ed|age)?|seen|look(ed|ing)?|unwatched|unseen)\b"):
        got, o = use("coverage", watch=watch, zone=zone), use("overview", watch=watch)
        h = lambda t: int(t[:2]) * 60 + int(t[3:])
        span = (h(o["end"]) - h(o["start"])) % 1440
        return "\n".join(f"The {z['place'].lower()} was watched for about {round(100 - 100 * z['unwatched_min'] / span)}% of the watch, {span - z['unwatched_min']} of {span} min." for z in got["zones"])
    if has(r"\b(first|last|latest|earliest)\b.*\b(happen\w*|thing|incident|alert|event)\b|\bhappen\w* (first|last)\b"):
        rows = use("overview", watch=watch)["incidents"]
        if not rows:
            return "There were no incidents in this watch."
        i = rows[-1] if has(r"\b(last|latest)\b") else rows[0]
        return f"The {'last' if i is rows[-1] and has(r'last|latest') else 'first'} incident was {_incident(i)}."
    if has(r"\bwhy\b.*\b(go|went|fly|flew|look(ed)?|come|came|drop(ped)?)\b.*\b(low|lower|close|closer|down|again|back|thermal)\b|\bwhy\b.*\b(second look|check again)\b"):
        return use("about")["second_look"]
    if has(r"\bwhy\b.*\b(no|not|n't|did ?n.?t|never)\b.*\b(alert|alarm|raise|warn)"):
        a, c = use("alerts", watch=watch, zone=zone), use("coverage", watch=watch, zone=zone)["zones"]
        live = [x for x in a["alerts"] if not x["withdrawn"]]
        place = f" at the {LABELS[zone].lower()}" if zone else ""
        if live:
            return f"I did raise {len(live)} alert{'s' if len(live) != 1 else ''}{place}:\n" + "\n".join(f"- {x['title']} [{x['frames'][-1]}]" for x in live[:4])
        return f"Nothing I saw{place} matched an alarm rule in {sum(z['looks'] for z in c)} looks. Something could still have happened in the {max((g['minutes'] for z in c for g in z['longest_gaps']), default=0)} min when nobody was looking."
    if has(r"\bhow (sure|confident|certain)\b|\bconfidence\b"):
        got = use("alerts", watch=watch, zone=zone)["alerts"]
        t = times[0] and next((x for x in got if _near(x["clock"], *times)), None)
        x = t or next((x for x in got if x["severity"] == "critical"), None)
        if x:
            return (f"{'Withdrawn: a closer look showed it was not a threat' if x['withdrawn'] else 'Confirmed by a clear look' if x.get('confirmed', True) else 'Not confirmed yet'}: {x['title']} [{x['frames'][-1]}]. I do not give a percentage, because I cannot measure one for a single sighting.")
    if has(r"\b(fires?|smoke|burning)\b") and not has(r"\b(ever|all|any night|this week|which night)\b"):
        got = [a for a in use("alerts", watch=watch, zone=zone)["alerts"] if a["rule"] == "fire"]
        live = [a for a in got if not a["withdrawn"]]
        seen = use("find", thing="fire", watch=watch, zone=zone)
        if live:
            return "Yes. " + "; ".join(f"{a['title']} [{a['frames'][-1]}]" for a in live) + "."
        return "No fire was confirmed in this watch." + (f" One look seemed like smoke, but a closer look ruled it out [{seen['frames'][0]['id']}]." if seen["total"] else "") + " A fire that started while nobody was looking would not be in my log."
    if has(r"\bhow many\b.*\b(people|persons?|men|visitors?|intruders?|vehicles?|cars?)\b") and (times[0] or times[1]):
        kind = "vehicle" if has(r"vehicles?|cars?") else "person"
        rows = [v for v in use("visits", thing=kind, watch=watch, zone=zone)["visits"] if _near(v["clock"], times[0] or v["clock"], times[1] or v["clock"])]
        when = f"between {times[0]} and {times[1]}" if times[0] and times[1] else "then"
        what = "vehicle" if kind == "vehicle" else "visit by people"
        return (f"I logged {len(rows)} {what if len(rows) == 1 else what.replace('vehicle', 'vehicles').replace('visit ', 'visits ')} starting {when}.\n" + "\n".join(f"- **{v['clock']}, {v['place'].lower()}**: {_plain(v['name'])} [{v['frame']}]" for v in rows) +
                ("\n\nTwo visits could be the same person. I can only go by clothes." if kind == "person" and len(rows) > 1 else "")).strip() + ("" if rows else " Someone could have come while nobody was looking.")
    if has(r"\b(guards?|staff|workers?)\b") and has(r"\b(suspicious|wrong|bad|odd|strange|steal\w*|break\w*|involved)\b"):
        rows = [a for a in use("alerts", watch=watch)["alerts"] if re.search(r"\b(guard|staff|worker)\b", a["title"].lower()) and not a["withdrawn"]]
        return ("Yes. " + "; ".join(f"{a['title']} [{a['frames'][-1]}]" for a in rows) + ". A uniform does not prove someone is a guard.") if rows else "No alert in this watch involves a guard or staff. I only see uniforms, and anyone can wear one."
    if has(r"\b(everything|all) (about|on)\b|\btell me (more )?about\b") and _thing(q):
        got = use("visits", thing=_thing(q), watch=watch)
        links = [i for i in use("overview", watch=watch)["incidents"] if any(w in i["title"].lower() for w in _thing(q).split())]
        if got["visits"]:
            return "Here is what I have:\n" + "\n".join(f"- **{v['clock']}, {v['place'].lower()}**: {_plain(v['name'])} [{v['frame']}]" for v in got["visits"][:6]) + ("\n\nIncidents:\n" + "\n".join("- " + _incident(i) for i in links) if links else "")
    if has(r"\b(list|which|what|all)\b.*\b(vehicles?|cars?|people|persons?|animals?)\b") and not has(r"\b(doing|wearing|happen\w*)\b"):
        kind = "vehicle" if has(r"vehicles?|cars?") else "animal" if has(r"animals?") else "person"
        got = use("visits", thing=kind, watch=watch, zone=zone)
        return f"{got['total']} visit{'s' if got['total'] != 1 else ''} by {'vehicles' if kind == 'vehicle' else 'animals' if kind == 'animal' else 'people'}:\n" + "\n".join(f"- **{v['clock']}, {v['place'].lower()}**: {_plain(v['name'])} [{v['frame']}]" for v in got["visits"][:8]) + (f"\n- and {got['total'] - 8} more" if got["total"] > 8 else "") if got["total"] else f"I logged no {'people' if kind == 'person' else kind + 's'} in this watch."
    if has(r"\bdock\b") and has(r"\b(where|coordinates?|gps|position|location)\b"):
        return f"The dock is at {SITE['lat']:.5f}, {SITE['lon']:.5f}, in the middle of the simulated site."
    return None


def _near(t, lo, hi):
    h = lambda x: int(x[:2]) * 60 + int(x[3:])
    return hi is not None and (h(t) - h(lo)) % 1440 <= (h(hi) - h(lo)) % 1440


def _drone_question(q, use, watch, at):
    """Questions about the drone itself. Without this, "did the drone crash at 01:07?" was answered "Yes, in 5 frames"."""
    if re.search(r"\b(crash(ed)?|hit|collided?|broken?|damaged|malfunction\w*|fail(ed|ure)?|lost signal|fell|shot down)\b", q) and re.search(r"\b(drone|you|it)\b", q):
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
    clocks = [f"{int(h) % 12 + (12 if x == 'pm' else 0) if x else int(h):02d}:{m}" for h, m, x in re.findall(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", q)]
    plain = _plain_question(q, use, watch or current, zone, (t0, t1))
    if plain:
        return dict(answer=plain, used=used)
    drone = _drone_question(q, use, watch or current, clocks[0] if clocks else None)
    if drone:
        return dict(answer=drone, used=used)
    whole = _overview_question(q, use, watch or current, _watches(q, watches), current)
    if whole:
        return dict(answer=whole, used=used)
    if re.search(r"\b(battery|charge|wind|windy|altitude|height|gps|telemetry)\b", q):
        at = clocks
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
    if (not thing and not zone and not t0) or re.search(r"\bwhat (should|does|do) (the |a )?(guards?|staff)\b", q):
        return dict(answer=HELP, used=used)
    got = use("find", thing=thing or None, zone=zone, watch=watch, time_from=t0 if watch else None, time_to=t1 if watch else None)
    if not got["total"] and thing and not zone and not t0 and not t1 and watch:     # not tonight: look at the other watches too
        other = use("find", thing=thing)
        if other["total"]:
            got, watch = other, None
    where = (f" at {LABELS[zone].lower()}" if zone else "") + (f" between {t0 or 'the start'} and {t1 or 'the end'}" if t0 or t1 else "")
    if got["total"]:
        many = len(got["nights"]) > 1
        presence = re.match(r"\W*(was|were|is|are|has|have|had|did|do|does|any|anyone|anybody|anything|someone)\b", q) and re.search(r"\b(any\w*|there|see|saw|seen|spot\w*|someone|somebody|come|came|enter\w*|pass\w*|appear\w*|visit\w*|today|tonight|at)\b", q)
        lead_in = "Yes, in" if presence else "I have it in"
        shown = [got["frames"][0]] + ([got["frames"][-1]] if len(got["frames"]) > 1 else [])
        if all(f.get("note") for f in got["frames"]) and got["total"] <= len(got["frames"]) and presence:
            lead_in = "Not confirmed. A first look suggested it in"
        text = ("" if t0 or zone or many or watch else f"Not in this watch, but on {watches.get(got['frames'][0]['watch'], got['frames'][0]['watch'])}. ") + f"{lead_in} {got['total']} frame{'s' if got['total'] != 1 else ''}{where}" + (f" over {len(got['nights'])} watches" if many else "") + ". "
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
    names = ("find", "visits", "alerts", "coverage", "objects", "overview", "timeline", "telemetry", "frame")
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
