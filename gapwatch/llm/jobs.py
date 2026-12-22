"""The four things a model does here. Each returns None (or the offline result) when it cannot be trusted."""
import base64
import json
import time

from gapwatch.llm import guard, prompts
from gapwatch.llm.client import LLMUnavailable
from gapwatch.models import FrameReading
from gapwatch.reader import read_offline


class Jobs:
    def __init__(self, client, cache):
        self.client, self.cache = client, cache
        self.rejected = []      # what the guard refused, shown on the "How it works" page

    # 1. read a frame ------------------------------------------------------------------------
    def read(self, text, live=True):
        """Cheap first: the model is asked only when the offline reader met words it does not know."""
        offline = read_offline(text)
        if not offline.unknown:
            return offline
        saved = self.cache.get("read", text)
        if saved is not None:
            return FrameReading(**saved, source="llm-cache")
        if not live:
            return offline
        try:
            raw = self.client.ask([{"role": "system", "content": prompts.READ_FRAME}, {"role": "user", "content": f"Frame text: {text}"}],
                                  "read a frame", as_json=True, deadline=time.time() + 9)["content"]
        except LLMUnavailable:
            return offline
        got = guard.frame_reading(raw or "", text, offline)
        if got is None:
            self._reject("read a frame", "did not match the frame text")
            return offline
        self.cache.put("read", text, got.model_dump(exclude={"source"}))
        return got

    def read_saved_only(self, text):
        """For replaying recorded watches: uses saved model answers, never the network."""
        return self.read(text, live=False)

    # 2. describe a picture ------------------------------------------------------------------
    def picture(self, data, mime):
        """Picture -> plain text. The text then goes through exactly the same reader as every other frame."""
        url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
        got = self.client.ask([{"role": "user", "content": [{"type": "text", "text": prompts.PICTURE},
                                                            {"type": "image_url", "image_url": {"url": url}}]}], "describe a picture", picture=True)
        return (got.get("content") or "").strip()[:300]

    # 3. answer a question -------------------------------------------------------------------
    def answer(self, question, tools, schema, watches, current, history=(), max_rounds=6, seconds=26):
        """The agent loop: the model picks lookups, reads the results, looks further if needed, then answers.

        One provider handles a question from start to end, because each has its own extra fields in tool calls.
        If it fails, the next provider starts the question afresh. If all fail, the caller answers offline."""
        end, names = time.time() + seconds, self.client.ready()
        for i, name in enumerate(names):
            deadline = end if i == len(names) - 1 else min(end, time.time() + seconds * 0.55)     # leave time for the backup
            try:
                got = self._converse(name, question, tools, schema, watches, current, history, max_rounds, deadline)
            except LLMUnavailable:
                continue
            if got:
                return dict(got, provider=name)
        return None

    def _converse(self, provider, question, tools, schema, watches, current, history, max_rounds, deadline):
        messages = [{"role": "system", "content": prompts.ANSWER.format(watches=watches, current=current)}]
        for h in history[-3:]:      # so "why?" or "and on Wednesday?" make sense
            messages += [{"role": "user", "content": h["q"][:300]}, {"role": "assistant", "content": h["a"][:900]}]
        messages.append({"role": "user", "content": question})
        used, corrected = [], False
        for turn in range(max_rounds):
            last = turn == max_rounds - 1
            got = self.client.ask(messages, "answer a question", tools=None if last and not used else schema, only=provider, deadline=deadline)
            calls = got.get("tool_calls") or []
            if calls and not last:
                messages.append({"role": "assistant", "content": got.get("content") or "", "tool_calls": calls})
                for c in calls:
                    name, args = "?", {}
                    try:
                        name = c["function"]["name"]
                        args = json.loads(c["function"].get("arguments") or "{}") or {}
                        args = {k: v for k, v in args.items() if v not in (None, "")}
                        result = tools[name](**args)
                    except (KeyError, TypeError, ValueError, AttributeError) as e:
                        result = {"error": f"{type(e).__name__}: {e}. Fix the call and try again."}
                    if "error" not in result:
                        used.append(dict(tool=name, args=args, result=result))
                    messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "name": name, "content": json.dumps(result, separators=(",", ":"))[:7000]})
                continue
            text = (got.get("content") or "").strip()
            problem = guard.answer_problem(text, [[u["args"], u["result"]] for u in used], question) if used else None if guard.polite_refusal(text) and not guard.ABOUT_ME.search(question) else "answered without looking anything up"
            if not problem:
                return dict(answer=text, used=used)
            self._reject("answer a question", problem)
            if corrected or last:
                return None
            corrected = True        # one chance to fix it, with the exact reason
            messages += [{"role": "assistant", "content": text or "(empty)"},
                         {"role": "user", "content": f"Your draft was refused by the evidence check: it {problem}. Use the tools (for greetings or questions about yourself call `about`), "
                                                     "then answer my question again using only what they return."}]
        return None

    # 4. polish the summary ------------------------------------------------------------------
    def summary(self, facts):
        saved = self.cache.get("summary", facts)
        if saved:
            return saved
        try:
            got = (self.client.ask([{"role": "user", "content": prompts.SUMMARY.format(facts=facts)}], "polish the summary")["content"] or "").strip()
        except LLMUnavailable:
            return None
        problem = guard.summary_problem(got, facts)
        if problem:
            self._reject("polish the summary", problem)
            return None
        self.cache.put("summary", facts, got)
        return got

    def _reject(self, job, what):
        """Only the reason is kept. This list is public, so it must not show what other visitors asked."""
        self.rejected = (self.rejected + [dict(job=job, what=str(what)[:300])])[-20:]
