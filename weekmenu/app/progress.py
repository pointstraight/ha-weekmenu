"""What a running job tells the screen.

A job is a list of steps. Each step is waiting, busy or done; the busy one may count
(49 of 74) or just run (an AI call, a download). The UI draws this as a checklist with
a bar on the busy step, so it is always visible what the app is doing and what comes next.

Progress is a dict, so older code that writes progress["done"] += 1 keeps working and the
whole thing goes to the browser as JSON. Functions that may get a plain dict (tests, other
callers) use begin() and friends from this module instead of the methods.
"""
import time

WAIT, BUSY, DONE, SKIPPED, STOPPED, FAILED = "wacht", "bezig", "klaar", "overgeslagen", "gestopt", "mislukt"


class Progress(dict):
    def __init__(self, title=""):
        super().__init__(title=title, step="start", steps=[], done=0, total=0, last="", step_started=time.time())
        self._current = None

    def plan(self, *labels):
        """Announce the steps of this job, so the screen shows what is still to come. AI steps end in '(AI)'."""
        for label in labels:
            if label:
                self["steps"].append(self._entry(label, WAIT))
        return self

    @staticmethod
    def _entry(label, state):
        return {"label": label, "state": state, "ai": label.endswith("(AI)"), "done": 0, "total": 0, "seconds": None, "note": ""}

    def _close(self, state=DONE, note=""):
        cur = self._current
        if cur is not None and cur["state"] == BUSY:
            cur.update(state=state, done=self.get("done") or 0, total=self.get("total") or 0,
                       seconds=round(time.time() - self["step_started"], 1), note=note or cur["note"])
        self._current = None

    def begin(self, label, total=0):
        """Start a step: the first waiting one with this label, or a new one (a second search round)."""
        self._close()
        entry = next((s for s in self["steps"] if s["label"] == label and s["state"] == WAIT), None)
        if entry is None:
            entry = self._entry(label, WAIT)
            self["steps"].append(entry)
        entry["state"] = BUSY
        self._current = entry
        self.update(step=label, done=0, total=total, last="", step_started=time.time())
        return self

    def note(self, text):
        """A short result for the step that is running, shown once it is done ("5 nieuw")."""
        if self._current is not None:
            self._current["note"] = text

    def fail(self, why=""):
        """The running step went wrong, but the job goes on with the next one."""
        self._close(FAILED, why)

    def skip(self, label, why=""):
        for s in self["steps"]:
            if s["label"] == label and s["state"] == WAIT:
                s.update(state=SKIPPED, note=why)
                return

    def finish(self, state=DONE):
        """End of the job: close the busy step; steps that never started are marked skipped."""
        self._close(state)
        for s in self["steps"]:
            if s["state"] == WAIT:
                s["state"] = SKIPPED
        self["step"] = state


def begin(progress, label, total=0):
    """Start a step on a Progress, or do the nearest thing on a plain dict."""
    if isinstance(progress, Progress):
        progress.begin(label, total)
    elif progress is not None:
        progress.update(step=label, done=0, total=total, last="")


def note(progress, text):
    if isinstance(progress, Progress):
        progress.note(text)


def skip(progress, label, why=""):
    if isinstance(progress, Progress):
        progress.skip(label, why)


def tick(progress, last=None):
    if progress is not None:
        progress["done"] = (progress.get("done") or 0) + 1
        if last is not None:
            progress["last"] = last
