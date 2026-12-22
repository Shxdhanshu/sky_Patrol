"""Nothing a model says is used until it passes these checks."""
import json
import re

from pydantic import ValidationError

from gapwatch.models import FrameReading, Reading
from gapwatch.reader import CLOTHES, COLOURS, ORDERS

FRAME_ID = re.compile(r"\b[DNR]\d+-\d+\b")
CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")
NUMBER = re.compile(r"\d+")
QUIET = re.compile(r"\b(nothing|empty|deserted|quiet|nobody|no one|no movement|no activity|calm|vacant|unoccupied|in order|all clear|normal)\b", re.I)
NON_TOOLS = {"lock", "door", "gate", "fence", "mesh", "wall", "wire", "ground", "floor", "bag", "box"}


def _plain(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _normalize(r: Reading) -> Reading:
    """Drop obvious attribute slips returned by LLMs (e.g. clothing words placed in colour)."""
    if r.colour:
        words = r.colour.lower().split()
        colour = next((w for w in words if w in COLOURS), None)
        garment = next((w for w in words if w in CLOTHES and w != "gloves"), None)
        if garment and not r.clothing:
            r.clothing = garment
        r.colour = colour
    if r.tools:
        r.tools = [t for t in r.tools if t.strip().lower() not in NON_TOOLS]
    return r


def frame_reading(raw, text, offline):
    """Valid records only, and only if the words they quote are really in the frame text. None = reject everything."""
    try:
        items = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M))["readings"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    if not isinstance(items, list):
        return None
    good = []
    for item in items[:8]:
        try:
            r = Reading(**{k: v for k, v in item.items() if v is not None})
        except (ValidationError, TypeError, AttributeError):
            continue
        if r.quote and _plain(r.quote) in _plain(text):
            r.vague = r.vague or r.kind == "unclear"
            good.append(_normalize(r))
    if items and not good:
        return None
    # "nothing there" needs words that say so. A model once read "Explosion near chemical store" as an empty scene
    if not good and any(r.kind == "unclear" for r in offline.readings) and not QUIET.search(text):
        return None
    if not good and ORDERS.search(text):      # a caption that gives orders is not proof of an empty place
        return None
    # the model may add a danger but never remove one that the offline reader found
    for r in offline.readings:
        danger = r.kind in ("fire", "hazard") or r.activity in ("cutting", "climbing", "forcing", "lying", "fighting")
        if danger and not any(g.kind == r.kind and (r.kind in ("fire", "hazard") or g.activity == r.activity) for g in good):
            return None
    return FrameReading(readings=good, source="llm")


DECLINES = re.compile(r"\b(cannot|can't|can not|unable|not able|outside|only (answer|help|talk)|don't have|do not have|no (access|record)|unrelated|not something)\b|\u0928\u0939\u0940\u0902|\bnahi\b", re.I)


HEALTH = re.compile(r"\b(dead|died|alive|killed|injured|hurt|conscious|breathing)\b", re.I)
LINKED = re.compile(r"\b(is|are|was|were|be|presence|clearly|directly) (also )?(linked|connected|related|tied|involved|responsible)\b", re.I)
UNSURE = re.compile(r"\b(possibl[ey]|possibility|may|might|could|cannot|can't|can not|unknown|not (know|proof|proven|confirmed|certain|clear)|no (proof|evidence)|unclear|suggests?|nahi|shayad|pata)\b", re.I)
ABOUT_ME = re.compile(r"\b(accura\w*|(your|photo|camera|vision) (model|score|limits?|rules?|tests?)|how do you|who are you|which (ai|model|llm))\b", re.I)


def polite_refusal(answer):
    """True for "I cannot help with that". Such an answer needs no lookup, as long as it states no numbers and claims nothing at length."""
    return len(answer) < 400 and not re.search(r"\d", answer) and bool(DECLINES.search(answer))


def answer_problem(answer, evidence, question=""):
    """Why an answer must not be shown, or None if every frame id and time in it came from the tools or the question."""
    text = json.dumps(evidence) + "\n" + (question or "")
    if not answer.strip():
        return "empty answer"
    for pattern, what in ((FRAME_ID, "frame"), (CLOCK, "time")):
        extra = {x.zfill(5) for x in pattern.findall(answer)} - {x.zfill(5) for x in pattern.findall(text)}
        if extra:
            return f"mentions a {what} that is not in the evidence: {', '.join(sorted(extra))}"
    if HEALTH.search(question or "") and (re.match(r"\W*(yes|no)\b", answer, re.I) or not UNSURE.search(answer)):
        return "claims to know a person's condition. Say you cannot tell whether they are alive or hurt, then what was seen and the advice"
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", answer):
        if LINKED.search(sentence) and not UNSURE.search(sentence):
            return "states a link between events as proven. Say it is a possible link, not proof"
    return None


def summary_problem(summary, facts):
    extra = set(NUMBER.findall(summary)) - set(NUMBER.findall(facts))
    if extra:
        return f"contains numbers that are not in the facts: {', '.join(sorted(extra))}"
    if len(summary.split()) > 60 or "\n" in summary.strip():
        return "not one short sentence"
    for word in ("fire", "smoke", "police", "weapon", "gun", "injur", "arrest", "stolen"):
        if word in summary.lower() and word not in facts.lower():
            return f"mentions '{word}', which is not in the facts"
    return None
