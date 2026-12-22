"""The searchable record of every frame. SQLite, because every question we get is about time, place or object,
and that is what an ordinary database index is good at. A vector database would add cost and lose exact times."""
import json
import sqlite3

from gapwatch.memory import LOOK_LASTS_S
from gapwatch.reader import KIND, MAKES, SAME
from gapwatch.site import LABELS, ZONES, clock, parse_clock

SCHEMA = """
create table watches(id text primary key, night text, title text, t0 real, t1 real);
create table frames(id text primary key, watch text, t real, clock text, zone text, view text, text text, lat real, lon real, alt real, battery real, wind real, note text);
create table events(watch text, t real, clock text, zone text, frame text, text text);
create table sightings(frame text, watch text, t real, zone text, kind text, label text, colour text, make text, activity text, role text, says text);
create table alerts(id text primary key, watch text, t real, clock text, zone text, severity text, rule text, says text, title text, why text, frames text, incident text, advice text, withdrawn text);
create table visits(watch text, t real, clock text, last real, zone text, kind text, label text, colour text, make text, role text, activity text, name text, frame text);
create index f_time on frames(watch, t); create index f_zone on frames(zone, t);
create index s_label on sightings(label, t); create index s_kind on sightings(kind, t);
"""


class Index:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.runs = {}      # watch id -> the full result, for overviews
        self.has_fts = False
        try:
            self.db.execute("create virtual table frames_fts using fts5(frame unindexed, watch unindexed, text)")
            self.has_fts = True
        except sqlite3.OperationalError:
            self.has_fts = False

    def add(self, r):
        d, w = self.db, r["watch"]
        d.execute("insert into watches values(?,?,?,?,?)", (w, r["night"], r["title"], r["start"], r["end"]))
        self.runs[w] = r
        for s in r["steps"]:
            d.executemany("insert into events values(?,?,?,?,?,?)", [(w, s["t"], s["clock"], s["zone"], s["id"], line) for line in s["log"] if "still there" not in line])
            if not s["id"] or not s["zone"]:
                continue
            x = s["telemetry"]
            d.execute("insert into frames values(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (s["id"], w, s["t"], s["clock"], s["zone"], s["view"], s["text"], x["lat"], x["lon"], x["alt"], x["battery"], x["wind"], self._outcome(r, s)))
            if self.has_fts:
                d.execute("insert into frames_fts values(?,?,?)", (s["id"], w, s["text"]))
            d.executemany("insert into sightings values(?,?,?,?,?,?,?,?,?,?,?)",
                          [(s["id"], w, s["t"], s["zone"], q["kind"], q.get("label", ""), q.get("colour"), q.get("make"), q.get("activity"),
                            q.get("role"), q["says"]) for q in s["readings"]])
        d.executemany("insert into alerts values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(a["id"], w, a["t"], a["clock"], a["zone"], a["severity"], a["rule"], a["says"], a["title"], "; ".join(a["why"]), json.dumps(a["frames"]),
                        a["incident"], a["advice"], a["withdrawn"]) for a in r["alerts"]])
        for e in r["entities"]:
            for t, frame, last in e["arrivals"]:
                d.execute("insert into visits values(?,?,?,?,?,?,?,?,?,?,?,?,?)", (w, t, clock(t), last, e["zone"], e["kind"], e["label"], e["colour"],
                                                                            e["make"], e["role"], e["activity"], e["name"], frame))
        d.commit()
        return self

    @staticmethod
    def _outcome(r, s):
        """A high night view is only a first impression. Say what the closer look found, so nobody quotes the impression as fact."""
        if not s.get("weak") or all(q["kind"] == "object" or q.get("role") == "guard" for q in s["readings"]):
            return None
        q = next((q for q in r["questions"] if q["zone"] == s["zone"] and q["opened"] <= s["t"] <= (q["closed"] or r["end"])), None)
        return f"first impression from high up, not confirmed. Closer look: {q['answer']}" if q else None

    def search_text(self, query, watch=None, limit=20):
        """Fast full-text lookup using SQLite FTS5 when available, falling back to LIKE."""
        tokens = [t for t in query.lower().split() if t.isalnum()]
        if not tokens:
            return []
        if self.has_fts:
            fts_q = " AND ".join(f'"{t}"*' for t in tokens[:6])
            sql = "select f.id, f.watch, f.clock, f.zone, f.view, f.text from frames_fts idx join frames f on f.id = idx.frame where frames_fts match ?"
            args = [fts_q]
            if watch:
                sql += " and f.watch = ?"
                args.append(watch)
            sql += " order by f.watch, f.t limit ?"
            args.append(limit)
            rows = self._rows(sql, args)
        else:
            sql = "select id, watch, clock, zone, view, text from frames where 1=1"
            args = []
            for t in tokens[:6]:
                sql += " and lower(text) like ?"
                args.append(f"%{t}%")
            if watch:
                sql += " and watch = ?"
                args.append(watch)
            sql += " order by watch, t limit ?"
            args.append(limit)
            rows = self._rows(sql, args)
        for r in rows:
            r["place"] = LABELS[r["zone"]]
        return rows

    def _rows(self, sql, args):
        return [dict(x) for x in self.db.execute(sql, args)]

    def _span(self, watch, time_from, time_to):
        w = self.db.execute("select t0, t1 from watches where id = ?", (watch,)).fetchone()
        if not w:
            raise ValueError(f"unknown watch {watch!r}, use one of {', '.join(self.runs)}")
        t0 = parse_clock(time_from, w["t0"]) if time_from else w["t0"]
        t1 = parse_clock(time_to, w["t0"]) if time_to else w["t1"]
        ran = f"this watch only ran from {clock(w['t0'])} to {clock(w['t1'])}"
        if time_from and t0 > w["t1"]:      # e.g. 18:00 on a watch that started at 20:00
            if not time_to or t1 > w["t1"]:
                raise ValueError(f"{time_from} is outside the records: {ran}")
            t0 = w["t0"]
        if time_to and not time_from and t1 > w["t1"]:
            t1 = w["t1"]
        return max(t0, w["t0"]), min(max(t1, t0), w["t1"])

    # ---- the lookups; people, the offline answerer and the LLM all use these same ones ----
    def find(self, thing=None, zone=None, watch=None, time_from=None, time_to=None, limit=12):
        """Frames where something was seen. thing can be an object ("truck"), a colour, a make, an action or any word."""
        sql, args = "select f.id, f.watch, f.clock, f.zone, f.view, f.text, f.note, group_concat(s.says, '; ') says from frames f join sightings s on s.frame = f.id where 1=1", []
        for word in (thing or "").lower().replace("-", "").split():
            if word in ("down", "over", "around", "about", "there", "here", "the", "a", "an", "with", "carrying", "holding", "seen", "found"):
                continue
            word = {"people": "person", "anyone": "person", "someone": "person", "anybody": "person", "vehicles": "vehicle", "animals": "animal", "collapsed": "lying", "unconscious": "lying", "fallen": "lying"}.get(word, word)
            word = word[:-1] if word.endswith("s") and word[:-1] in KIND else word
            label = SAME.get(word, word)
            if word in MAKES:       # "f150" means that make, not every truck
                sql, args = sql + " and lower(coalesce(s.make,'')) like ?", args + [f"%{word}%"]
            elif word in ("person", "vehicle", "animal", "fire", "gate", "object", "unclear"):
                sql, args = sql + " and s.kind = ?", args + [word]
            elif word in KIND and KIND[word] == "person" and word not in ("guard", "staff", "courier"):
                sql, args = sql + " and s.kind = 'person'", args
            else:
                sql += " and (s.label = ? or s.colour = ? or s.role = ? or s.activity = ? or lower(coalesce(s.make,'')) like ? or lower(f.text) like ?)"
                args += [label, word, word, word, f"%{word}%", f"%{word}%"]
        if zone:
            sql, args = sql + " and f.zone = ?", args + [zone]
        if watch:
            t0, t1 = self._span(watch, time_from, time_to)
            sql, args = sql + " and f.watch = ? and f.t between ? and ?", args + [watch, t0, t1]
        rows = self._rows(sql + " group by f.id order by f.watch, f.t", args)
        for r in rows:
            r["place"] = LABELS[r["zone"]]
            if not r["note"]:
                del r["note"]
        step = max(1, len(rows) // max(1, limit))
        return dict(total=len(rows), nights=sorted({r["watch"] for r in rows}), frames=rows[::step][:limit])

    def visits(self, thing=None, zone=None, watch=None):
        """How many times something came. A new visit counts only after the drone saw the place without it."""
        sql, args = "select * from visits where kind != 'object'", []
        for word in (thing or "").lower().replace("-", "").split():
            word = word[:-1] if word.endswith("s") and word[:-1] in KIND else word
            word = {"people": "person", "anyone": "person", "anybody": "person", "vehicles": "vehicle", "animals": "animal"}.get(word, word)
            if word in MAKES:
                sql, args = sql + " and lower(coalesce(make,'')) like ?", args + [f"%{word}%"]
            elif word in ("person", "vehicle", "animal", "fire", "gate") or KIND.get(word) == "person" and word not in ("guard", "staff", "courier"):
                sql, args = sql + " and kind = ?", args + [KIND.get(word, word)]
            else:
                sql, args = sql + " and ? in (label, colour, role, activity)", args + [SAME.get(word, word)]
        for col, v in (("zone", zone), ("watch", watch)):
            if v:
                sql, args = sql + f" and {col} = ?", args + [v]
        out = []
        for r in self._rows(sql + " order by watch, t", args):
            # the drone can lose sight of one thing for a while; under 30 minutes that is the same visit
            same = next((v for v in out if (v["watch"], v["zone"], v["kind"], v["colour"], v["make"]) == (r["watch"], r["zone"], r["kind"], r["colour"], r["make"])
                         and r["t"] - v["last"] <= 1800), None)
            if same:
                same["last"] = max(same["last"], r["last"])
            else:
                out.append(r)
        # vehicles can be told apart by colour and make; people cannot, so no claim is made about how many different people came
        kinds = {(v["kind"], v["colour"], v["make"], v["label"]) for v in out}
        return dict(total=len(out), different=None if any(v["kind"] == "person" for v in out) else len(kinds),
                    visits=[dict(name=v["name"], place=LABELS[v["zone"]], clock=v["clock"], watch=v["watch"], frame=v["frame"]) for v in out[:12]])

    def alerts(self, watch=None, severity=None, zone=None):
        """Alerts with the rule that fired and the evidence."""
        sql, args = "select id, watch, clock, zone, severity, rule, says, title, why, frames, incident, advice, withdrawn from alerts where 1=1", []
        for col, v in (("watch", watch), ("severity", severity), ("zone", zone)):
            if v:
                sql, args = sql + f" and {col} = ?", args + [v]
        rows = self._rows(sql + " order by watch, t", args)
        for r in rows:
            r["frames"] = json.loads(r["frames"])
        return dict(total=len(rows), alerts=rows)

    def coverage(self, watch, zone=None, time_from=None, time_to=None):
        """When the drone was looking at a zone, and when nobody was. This is what separates "nothing there" from "not looked"."""
        t0, t1 = self._span(watch, time_from, time_to)
        out = []
        for z in [zone] if zone else LABELS:
            looks = [x["t"] for x in self._rows("select t from frames where watch=? and zone=? and t between ? and ? order by t", (watch, z, t0 - LOOK_LASTS_S, t1))]
            gaps, cursor = [], t0
            for t in looks:
                if t > cursor:
                    gaps.append((cursor, t))
                cursor = max(cursor, t + LOOK_LASTS_S)
            if cursor < t1:
                gaps.append((cursor, t1))
            gaps.sort(key=lambda g: g[0] - g[1])
            out.append(dict(zone=z, place=LABELS[z], looks=len([t for t in looks if t >= t0]), unwatched_min=round(sum(b - a for a, b in gaps) / 60),
                            longest_gaps=[dict(start=clock(a), end=clock(b), minutes=round((b - a) / 60)) for a, b in gaps[:3]]))
        return dict(watch=watch, start=clock(t0), end=clock(t1), zones=out)

    def objects(self, watch=None):
        """Everything seen, with counts of frames."""
        sql = "select kind, label, colour, make, count(distinct frame) frames from sightings where kind != 'unclear' and frame in (select id from frames where note is null)"
        rows = self._rows(sql + (" and watch = ?" if watch else "") + " group by kind, label, colour, make order by frames desc limit 25", [watch] if watch else [])
        return dict(total=len(rows), things=rows)

    def overview(self, watch):
        """One watch at a glance: incidents with advice, what stayed unclear, and what was not seen."""
        self._span(watch, None, None)
        r = self.runs[watch]
        alerts = {a["id"]: a for a in r["alerts"]}
        incidents = [dict(title=i["title"], severity=i["severity"], started=clock(i["first"]), place=LABELS[i["zone"]],
                          status="withdrawn: " + i["withdrawn"] if i.get("withdrawn") else i.get("verdict", "open"),
                          alerts=[dict(clock=alerts[a]["clock"], says=alerts[a]["says"], rule=alerts[a]["rule"], what=alerts[a]["title"],
                                       why=alerts[a]["why"][1:], frame=alerts[a]["frames"][-1]) for a in i["alerts"]],
                          within_an_hour_of=[x["title"] for x in r["incidents"] if x["id"] in i["related"]], advice=i["advice"]) for i in r["incidents"]]
        unclear = [dict(clock=q["clock"], place=LABELS[q["zone"]], text=q["text"], result=q["answer"], frame=q["frame"]) for q in r["questions"] if q["status"] == "unresolved"]
        places = [dict(place=LABELS[z], alerts=sum(a["zone"] == z and not a["withdrawn"] for a in r["alerts"]), looks=len(c["looks"]),
                       unwatched_min=c["unwatched_min"], longest_gap_min=c["longest_min"], risk_weight=ZONES[z]["risk"]) for z, c in r["coverage"].items()]
        frames = [s for s in r["steps"] if s["id"]]
        top = min(places, key=lambda p: (-p["alerts"], -p["unwatched_min"] * p["risk_weight"]))
        return dict(watch=watch, title=r["title"], night=r["night"], start=clock(r["start"]), end=clock(r["end"]), looks=len(frames),
                    incidents=incidents, unclear_sightings=unclear, places=places,
                    riskiest_place=dict(place=top["place"], why=f"{top['alerts']} alerts, unwatched for {top['unwatched_min']} min in total. Alerts count first, then unwatched time x risk"), max_wind=max((s["telemetry"]["wind"] for s in frames), default=None),
                    grounded_by_wind_min=r["grounded_min"], times_charged=sum(s["view"] == "dock" for s in r["steps"]))

    def timeline(self, watch, time_from=None, time_to=None, zone=None):
        """What the agent logged, in order. Routine "still there" lines are left out."""
        t0, t1 = self._span(watch, time_from, time_to)
        sql, args = "select clock, zone, frame, text from events where watch = ? and t between ? and ?", [watch, t0, t1]
        if zone:
            sql, args = sql + " and zone = ?", args + [zone]
        rows = self._rows(sql + " order by t", args)
        if len(rows) > 30:      # keep what matters when the window is long
            rows = [r for r in rows if not r["text"].startswith(("Not clear enough", "Battery low"))]
        for r in rows:
            r["place"] = LABELS.get(r.pop("zone"), "Dock")
        return dict(watch=watch, start=clock(t0), end=clock(t1), total=len(rows), events=rows[:40])

    def frame(self, id):
        """One look by its number: when, where, what the camera described and what was understood."""
        rows = self._rows("select f.id, f.watch, f.clock, f.zone, f.view, f.text, f.alt height_m, f.battery battery_pct, group_concat(s.says, '; ') understood "
                          "from frames f left join sightings s on s.frame = f.id where f.id = ? group by f.id", (str(id).strip().strip("[]").upper(),))
        if not rows:
            raise ValueError(f"there is no frame {id}")
        r = rows[0]
        r["place"] = LABELS[r.pop("zone")]
        return dict(r, understood=r["understood"] or "nothing there", total=1)

    def telemetry(self, watch, time=None):
        """Drone readings: at one time (the nearest look), or the range over the whole watch."""
        t0, t1 = self._span(watch, time, None)
        cols = "id frame, clock, zone, view, alt height_m, battery battery_pct, wind wind_ms, lat, lon"
        if time:
            row = self._rows(f"select {cols} from frames where watch = ? order by abs(t - ?) limit 1", (watch, t0))[0]
            row["place"] = LABELS[row.pop("zone")]
            near = next((s for s in self.runs[watch]["steps"] if s["view"] == "dock" and s["t"] <= t0 < s["until"]), None)
            return dict(asked=time, nearest_look=row, charging_then=dict(start=clock(near["t"]), end=clock(near["until"])) if near else None)
        row = self._rows("select min(battery) lowest_battery, max(battery) highest_battery, min(wind) lowest_wind, max(wind) highest_wind, round(avg(wind),1) average_wind "
                         "from frames where watch = ?", (watch,))[0]
        docked = [s for s in self.runs[watch]["steps"] if s["view"] == "dock" and not s.get("grounded")]
        return dict(watch=watch, units="battery in %, wind in m/s", **row,
                    charging=[dict(start=clock(s["t"]), end=clock(s["until"]), minutes=round((s["until"] - s["t"]) / 60)) for s in docked if s["until"] > s["t"]])
