"""Counts the looks, gives the verdict, and writes the one-page report.

The report holds totals and the names the program gives its controls: no times of single acts, no titles, no content.
"""

from __future__ import annotations

import json
import math
import re
import textwrap
import threading
import time
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

from . import VERSION
from .look import CLEAR, KIND, NO_ANSWER, NOTHING, ROW, Look
from .names import class_name, shape, shown
from .watch import AFTER_CLICK, Answer

ENOUGH = 20  # looks: fewer say nothing about a program
GOOD, PARTIAL = 0.8, 0.4  # share of the looks where we could tell which control it was
A_SCREEN = 5  # looks: from there, a screen that tells too little is weak on its own
A_LIST = 10  # looks: from there, so is one where most of them were in a list or a grid
TOO_SILENT = 0.1  # share of the looks without an answer
MOSTLY_ROWS = 0.5  # share of the looks that only told a list or a grid: above, that is the weak part
PLACES = 3  # the same answer from so many places in a window: it does not say which control it is
SLOW_MS = 200
# Windows onto another computer
REMOTE = frozenset(("mstsc.exe", "msrdc.exe", "wfica32.exe", "cdviewer.exe", "vmware-view.exe", "vmconnect.exe"))
WIDTH = 92


class Tally:
    """Every look of one test, in memory. Used by the thread that watches and by the window."""

    def __init__(self, clock=time.monotonic):
        self._clock, self._start, self._lock = clock, clock(), threading.Lock()
        self._looks: list[tuple[str, int, Answer]] = []
        self._screens: dict[tuple, tuple[int, float]] = {}  # (class, identifier, title): number, first seen
        self._known: dict[tuple, tuple] = {}  # the same without identifier: with it
        self._missed = 0

    def miss(self) -> None:
        """A click that could not be looked up, because it was too short or its window has closed."""
        with self._lock:
            self._missed += 1

    def missed(self) -> int:
        with self._lock:
            return self._missed

    def add(self, how: str, answer: Answer) -> None:
        """`how`: "clicked", "focused", or AFTER_CLICK, which does not count and does not open a screen."""
        window = answer.job.window
        with self._lock:
            if how == AFTER_CLICK:
                self._looks.append((how, 0, answer))
                return
            cls, identifier, title = answer.screen or (window.class_name, None, window.title)
            title = title.replace("*", "")  # many programs mark unsaved work with a star
            nameless = (cls, None, title)
            if identifier is None:  # no answer about the window: an earlier look may know its identifier
                screen = self._known.get(nameless, nameless)
            else:
                screen = self._known[nameless] = (cls, identifier, title)
                if nameless in self._screens:  # first seen without an answer
                    self._screens.setdefault(screen, self._screens.pop(nameless))
            number, _ = self._screens.setdefault(screen, (len(self._screens) + 1, self._clock() - self._start))
            self._looks.append((how, number, answer))

    def progress(self) -> tuple[int, int]:
        """(looks so far, number of the last screen)"""
        with self._lock:
            screens = [screen for _, screen, _ in self._looks if screen]
            return len(screens), screens[-1] if screens else 0

    def looks(self) -> list[tuple[str, Look]]:
        with self._lock:
            return [(how, answer.look) for how, _, answer in self._looks]

    def problems(self) -> dict[str, int]:
        with self._lock:
            return dict(Counter(answer.problem for _, _, answer in self._looks if answer.problem))

    def everything(self) -> tuple[list[tuple[str, int, Answer]], dict[tuple, tuple[int, float]]]:
        with self._lock:
            return list(self._looks), dict(self._screens)


# -- the figures ------------------------------------------------------------------------------------------


def _count(looks: list[Look]) -> dict[str, int]:
    outcomes = Counter(look.outcome for look in looks)
    return {
        "looks": len(looks),
        "name": sum(look.has_name for look in looks),
        "identifier": sum(look.has_id for look in looks),
        "type": sum(look.has_type for look in looks),
        **{outcome: outcomes[outcome] for outcome in (CLEAR, ROW, KIND, NOTHING, NO_ANSWER)},
    }


def _under(times: list[float], share: float) -> float | None:
    return round(sorted(times)[math.ceil(share * len(times)) - 1], 1) if times else None


def _group(looks: list[tuple[str, int, Answer]], *fields: str) -> list[dict]:
    """The same controls together, the most used first."""
    groups: dict[tuple, list[int]] = defaultdict(list)
    for _, screen, answer in looks:
        groups[tuple(getattr(answer.look, name) for name in fields)].append(screen)
    rows = [
        {"times": len(on), **dict(zip(fields, key, strict=True)), "screens": sorted(set(on))}
        for key, on in groups.items()
    ]
    return sorted(rows, key=lambda row: -row["times"])


def _judge(looks: list[tuple[str, int, Answer]]) -> tuple[list[tuple[str, int, Answer]], int]:
    """Takes "clear" back where several controls gave the same answer: nobody can say which one it was.

    Gives the looks, and how many answers were the same for several controls.
    """
    groups = defaultdict(list)
    for i, (_, _, answer) in enumerate(looks):
        look = answer.look
        # A line of a drop-down field has neither: it is known by its field, wherever it is
        if look.outcome == CLEAR and (look.has_name or look.has_id or look.type != "list_item"):
            groups[answer.job.window.hwnd, look.type, look.name, look.automation_id, look.parent].append(i)
    looks = list(looks)
    shared = [group for group in groups.values() if _several([looks[i][2] for i in group])]
    for i in (i for group in shared for i in group):
        how, screen, answer = looks[i]
        looks[i] = how, screen, replace(answer, look=replace(answer.look, outcome=answer.look.otherwise, shared=True))
    return looks, len(shared)


def _several(answers: list[Answer]) -> bool:
    """Did these come from several controls, or from a single one that moves to the field in use?

    A place alone proves little: a form scrolls, a window grows, a page that is opened again makes its controls anew.
    """
    places, seen = [], {}
    for i, answer in enumerate(answers):
        if answer.place:
            if all(_apart(answer.place, other) for other in places):
                places.append(answer.place)
            seen.setdefault(answer.token, [i, i, answer.place])[1] = i
    if len(places) >= PLACES:
        return True
    # one control seen between two looks at another one: both were there
    return any(a[0] < b[0] < a[1] and _apart(a[2], b[2]) for a in seen.values() for b in seen.values())


def _apart(one: tuple, other: tuple) -> bool:
    """Two rectangles (left, top, right, bottom) without a common part."""
    return one[2] <= other[0] or other[2] <= one[0] or one[3] <= other[1] or other[3] <= one[1]


def _hide(answer: Answer, titles: list[str]) -> Answer:
    """The same, with only the shape of the names that look like data."""
    look = answer.look
    name = look.name and shown(look.type, look.name, titles)
    identifiers = {
        key: text and shown("identifier", text, titles)
        for key in ("automation_id", "parent", "area")
        for text in [getattr(look, key)]
    }
    return replace(answer, look=replace(look, name=name, name_is_shape=name != look.name, **identifiers))


def build(
    tally: Tally, app: str, name: str, *, seconds: float, day: date, blocked: bool = False, gave_up: bool = False,
    windows: str = "", first_ms: float | None = None,
) -> dict:  # fmt: skip
    """The report as data. `blocked`: the program runs as administrator and the probe does not."""
    looks, screens = tally.everything()
    looks, shared = _judge(looks)
    titles = [title for _, _, title in screens]
    looks = [(how, screen, _hide(answer, titles)) for how, screen, answer in looks]
    after_click = _count([answer.look for how, _, answer in looks if how == AFTER_CLICK])
    looks = [row for row in looks if row[0] != AFTER_CLICK]
    missed = tally.missed()
    everything = _count([answer.look for _, _, answer in looks])
    answered = [answer for _, _, answer in looks if answer.ms is not None and not answer.problem]
    screen_rows = [
        {
            "number": number,
            "first_seen_s": round(first),
            "class_name": class_name(cls),
            "identifier_of_window": identifier and shown("identifier", identifier, titles),
            "title_shape": shape(title),
            **_count([answer.look for _, on, answer in looks if on == number]),
        }
        for (cls, identifier, title), (number, first) in sorted(screens.items(), key=lambda item: item[1])
    ]
    weak = [
        row["number"]
        for row in screen_rows
        if (row["looks"] >= A_SCREEN and _known(row) < PARTIAL) or (row["looks"] >= A_LIST and _mostly_rows(row))
    ]
    verdict = _verdict(everything, weak, missed, blocked)
    times = [a.ms + (a.holder_ms or 0) for a in answered]
    return {
        "format": "taskmining.control-probe",
        "format_version": 1,
        "probe_version": VERSION,
        "windows": windows,
        "program": {"file": app, "name": name},
        "date": day.isoformat(),
        "seconds": round(seconds),
        "verdict": verdict,
        "meaning": _meaning(verdict, everything, weak, missed),
        "all": everything,
        "clicked": _count([answer.look for how, _, answer in looks if how == "clicked"]),
        "focused": _count([answer.look for how, _, answer in looks if how == "focused"]),
        "clicks_missed": missed,
        "focus_moved_by_click": after_click,  # not in "all"
        "screens": screen_rows,
        "speed": {
            "first_ms": first_ms and round(first_ms, 1),
            "measured": len(answered),
            "half_under_ms": _under(times, 0.5),
            "nine_in_ten_under_ms": _under(times, 0.9),
            "slowest_ms": _under(times, 1),
            "holder_half_under_ms": _under([a.holder_ms for a in answered if a.holder_ms is not None], 0.5),
            "no_answer": tally.problems(),
        },
        "toolkits": dict(Counter(a.look.framework for a in answered if a.look.framework).most_common()),
        "one_step_up": sum(answer.look.up > 0 for _, _, answer in looks),
        "names_not_kept": dict(Counter(a.look.why_no_name for a in answered if a.look.why_no_name not in (None, "none"))),
        "cautions": _cautions(app, shared, missed, times, gave_up),
        "weak": _group(
            [row for row in looks if row[2].look.outcome in (KIND, NOTHING) or row[2].look.shared],
            "outcome", "type", "shared", "name", "name_is_shape", "automation_id", "class_name", "framework", "parent", "area",
        ),
        "controls": _group(
            [row for row in looks if row[2].look.outcome in (CLEAR, ROW) and not row[2].look.shared],
            "outcome", "type", "name", "name_is_shape", "automation_id", "parent", "framework",
        ),
    }  # fmt: skip


def _known(count: dict[str, int]) -> float:
    """The share of the looks that told which control it was, or at least which list it is in."""
    return (count[CLEAR] + count[ROW]) / count["looks"]


def _mostly_rows(count: dict[str, int]) -> bool:
    return count[ROW] > MOSTLY_ROWS * count["looks"]


def _verdict(count: dict[str, int], weak: list[int], missed: int, blocked: bool) -> str:
    looks = count["looks"]
    if blocked:
        return "not_measured"
    if looks < ENOUGH or missed > looks:
        return "not_enough"
    if _known(count) < PARTIAL:
        return "poor"
    if _known(count) < GOOD or weak or _mostly_rows(count) or count[NO_ANSWER] > TOO_SILENT * looks:
        return "partial"
    return "good"


# -- the words --------------------------------------------------------------------------------------------

HEADLINE = {
    "good": "GOOD", "partial": "PARTIAL", "poor": "POOR", "not_enough": "NOT ENOUGH TO SAY",
    "not_measured": "COULD NOT BE MEASURED",
}  # fmt: skip


def _meaning(verdict: str, count: dict[str, int], weak: list[int], missed: int) -> list[str]:
    told = f"Windows could say which button or field was used {count[CLEAR]} times out of {count['looks']}."
    if count[ROW]:
        told += f" For {count[ROW]} more, it only said which list or grid, not which line or cell."
    if verdict == "not_measured":
        return [
            "The program runs as administrator and the probe does not, so Windows hid its buttons and fields from the probe.",
            "This says nothing about the program. Ask the person who gave you the probe how to test it again.",
        ]
    if verdict == "not_enough" and missed > count["looks"]:
        return [
            f"Most clicks were too short to be looked up: {missed}.",
            "Test again with a mouse, or press the button of the touchpad instead of tapping.",
        ]
    if verdict == "not_enough":
        return [
            f"Too few buttons and fields were used: {count['looks']}. At least {ENOUGH} are needed.",
            "Test again, and use more of them." if count["looks"] else "Was it the right program?",
        ]
    if verdict == "good":
        return [told, "A recording of this program would show which steps were done. It is worth trying."]
    if verdict == "partial":
        lines = [
            told,
            "A recording of this program would have holes: some steps would only show as a click somewhere in the window.",
        ]
        if count[NO_ANSWER] > TOO_SILENT * count["looks"]:
            lines.append(f"The program gave no answer {count[NO_ANSWER]} times.")
        if weak:
            lines.append(f"The weak part is {_screens(weak)}. Ask the person who does the work what happens there.")
        elif count[KIND] or count[NOTHING]:
            lines.append("Compare the list below with the steps that matter before relying on it.")
        return lines
    return [
        told,
        "A recording of this program would show when it was used, not what was done in it. Do not build on recorded clicks here.",
        "Ask the person who does the work, or look for the program's own exports and logs.",
    ]


def _cautions(app: str, shared: int, missed: int, times: list[float], gave_up: bool) -> list[str]:
    lines = []
    if gave_up:
        lines.append(
            "The test ended early: the program stopped answering several times, or Windows could not be asked."
        )
    if app in REMOTE:
        lines.append(
            "This program shows another computer. The result is about its window, not about the programs in it."
        )
    if shared:
        lines.append(
            f"The same label or identifier came back for several controls: {shared}. They count as controls we could not tell apart."
        )
    if missed:
        lines.append(f"Clicks left out, because they were too short or their window had closed: {missed}.")
    slow = _under(times, 0.9)
    if len(times) >= ENOUGH and slow > SLOW_MS:  # the very first one is always slow
        lines.append(
            f"One lookup in ten took more than {slow:.0f} ms. A recorder must never make the person wait for them."
        )
    return lines


def _screens(numbers: list[int], most: int = 6) -> str:
    more = f" and {len(numbers) - most} more" if len(numbers) > most else ""
    return ("screen " if len(numbers) == 1 else "screens ") + ", ".join(map(str, numbers[:most])) + more


def _share(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def _wrap(text: str, first: str = "  ", rest: str | None = None) -> list[str]:
    rest = first if rest is None else rest
    return textwrap.wrap(text, WIDTH, initial_indent=first, subsequent_indent=rest, break_on_hyphens=False)


def to_text(report: dict) -> str:
    """The page a person reads."""
    program, count, speed = report["program"], report["all"], report["speed"]
    minutes, seconds = divmod(report["seconds"], 60)
    name = f"{program['name']} ({program['file']})" if program["name"] else program["file"]
    out = [
        "CONTROL PROBE: does this program tell Windows the names of its buttons and fields?",
        "",
        *_wrap(f"Program:  {name}", "", "          "),
        f"Tested:   {report['date']}, for {minutes} min {seconds} s, with probe {report['probe_version']}",
        "",
        f"RESULT:   {HEADLINE[report['verdict']]}",
        "",
        *(line for sentence in report["meaning"] for line in _wrap(sentence)),
    ]
    if count["looks"]:
        out += ["", *_table(report), "", *_by_screen(report["screens"])]
    if report["weak"]:
        out += ["", *_weak(report["weak"])]
    if speed["measured"]:
        out += [
            "",
            "SPEED",
            f"  Half of the lookups took {speed['half_under_ms']:.0f} ms or less, nine in ten {speed['nine_in_ten_under_ms']:.0f} ms or less,"
            f" the slowest {speed['slowest_ms']:.0f} ms.",
        ]
        if (speed["first_ms"] or 0) >= 1000:
            out.append(f"  The first answer took {speed['first_ms'] / 1000:.1f} s, before the test began.")
    if notes := _notes(report):
        out += [
            "",
            "FOR WHOEVER BUILDS THE RECORDER",
            *(line for note in notes for line in _wrap(note, "  - ", "    ")),
        ]
    names = _names(report)
    out += [
        "",
        "PRIVACY",
        *_wrap(
            "This page and the .json file hold totals and the names below, and no window titles. Names that look like "
            "data are replaced by their shape, such as \"Aa, Aa\" for a person. The probe cannot recognize them all, so "
            "read the names before you send anything. The probe sent nothing: the two files are only on this PC."
        ),
        "",
        "NAMES IN THIS REPORT, and how often. Do not send it if one is a person or a client.",
        *(names or ["  None."]),
    ]  # fmt: skip
    return "\n".join(out) + "\n"


def _table(report: dict) -> list[str]:
    columns = [report["all"], report["clicked"], report["focused"]]
    rows = [
        ("Clicks and fields looked at", *(str(c["looks"]) for c in columns)),
        *(
            (words, *(_share(c[key], c["looks"]) for c in columns))
            for words, key in (
                ("We could tell which control it was", CLEAR),
                ("Only its list or grid, not which line", ROW),
                ("Only its type, not which one", KIND),
                ("Only the window, or a big part of it", NOTHING),
                ("No answer", NO_ANSWER),
                ("It has a label", "name"),
                ("It has an identifier", "identifier"),
                ("We know its type (button, field...)", "type"),
            )
        ),
    ]
    return [
        f"WHAT WINDOWS KNEW{'':<23}{'all':>8}{'clicked':>10}{'by keyboard':>14}",
        *(f"  {words:<38}{a:>8}{b:>10}{c:>14}" for words, a, b, c in rows),
    ]


def _by_screen(screens: list[dict], most: int = 10) -> list[str]:
    out = [
        "BY SCREEN (in the order they came up)",
        f"  {'no.':>3}{'first seen':>12}{'looked at':>11}{'which one':>11}{'its list':>10}{'label':>7}{'identifier':>12}{'type':>6}   window",
    ]
    busiest = sorted(sorted(screens, key=lambda s: -s["looks"])[:most], key=lambda s: s["number"])
    for s in busiest:
        first = f"{s['first_seen_s'] // 60}:{s['first_seen_s'] % 60:02d}"
        shares = [_share(s[key], s["looks"]) for key in (CLEAR, ROW, "name", "identifier", "type")]
        window = s["identifier_of_window"] or (s["title_shape"] and f'"{s["title_shape"]}"') or s["class_name"] or ""
        out.append(
            f"  {s['number']:>3}{first:>12}{s['looks']:>11}{shares[0]:>11}{shares[1]:>10}{shares[2]:>7}{shares[3]:>12}{shares[4]:>6}   {window[:17]}"
        )
    if len(screens) > most:
        out.append(f"  and {len(screens) - most} more, less used: see the .json file")
    return out


def _weak(weak: list[dict], most: int = 8) -> list[str]:
    out = ["CONTROLS WE COULD NOT TELL APART"]
    for row in weak[:most]:
        article = "the" if row["type"] == "window" else "a"
        parts = [
            f"{row['type']} called {(row['name'] or row['automation_id'] or row['parent'] or '?')[:24]}, the same for several controls"
            if row["shared"]
            else f"{row['type']} without label or identifier"
            if row["outcome"] == KIND
            else f"only {article} {row['type']}" + (f" called {row['area'][:24]}" if row["area"] else ""),
            row["parent"] and f"in {row['parent'][:24]}",
            row["class_name"] and not row["area"] and f"class {row['class_name'][:24]}",
        ]
        out += _wrap(
            f"{row['times']:>4} x  {', '.join(filter(None, parts))} ({_screens(row['screens'], 3)})", rest=" " * 10
        )
    if len(weak) > most:
        out.append(f"  and {len(weak) - most} more kinds: see the .json file")
    return out


def _names(report: dict) -> list[str]:
    """Every name of the .json file, so that the person who reads this page has seen them all."""
    labels, programmers = Counter(), Counter()
    for row in report["controls"] + report["weak"]:
        labels[row["name"]] += row["times"]
        for key in ("automation_id", "parent", "area", "class_name"):
            programmers[row.get(key)] += row["times"]
    for screen in report["screens"]:
        for key in ("identifier_of_window", "class_name"):
            programmers[screen[key]] += screen["looks"]
    out = []
    for words, names in (("Labels", labels), ("Given by the programmers", programmers)):
        found = ", ".join(f"{name} ({times})" for name, times in names.most_common() if name)
        out += _wrap(f"{words}: {found}", rest=" " * 4) if found else []
    return out


def _notes(report: dict) -> list[str]:
    notes = list(report["cautions"])
    after = report["focus_moved_by_click"]
    if after["looks"]:
        notes.append(
            f"Clicks that moved the keyboard to another field than the one under the mouse: {after['looks']}. "
            f"We could tell which field: {after[CLEAR]}. This is not in the result."
        )
    if inside := report["one_step_up"]:
        notes.append(
            f"Clicks where Windows gave the text or picture inside the control: {inside}. The recorder must look one step up."
        )
    if hidden := sum(report["names_not_kept"].get(why, 0) for why in ("content", "data")):
        notes.append(
            f"Names that are content (a row, a link, a file...), not a label: {hidden}. The recorder must not keep them."
        )
    if unread := report["names_not_kept"].get("not_checked"):
        notes.append(f"Names left out because the content of the field could not be read to compare: {unread}.")
    if toolkits := report["toolkits"]:
        notes.append("Made with: " + ", ".join(toolkits) + ".")
    return notes


# -- the files --------------------------------------------------------------------------------------------


def save(report: dict, folder: Path, now: str) -> tuple[Path, Path]:
    """Writes the page and the data, and returns both. `now`: the time, as in 1432."""
    program = re.sub(r"[^a-z0-9]+", "-", report["program"]["file"].lower().removesuffix(".exe")).strip("-") or "program"
    folder.mkdir(parents=True, exist_ok=True)
    page, data = (folder / f"probe-{program[:40]}-{report['date']}-{now}.{end}" for end in ("txt", "json"))
    page.write_text(to_text(report), encoding="utf-8")
    data.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return page, data
