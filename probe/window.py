"""What the tester sees: pick a program, a small window that stays in sight while it watches, then the report.

Nothing is looked at before Start or after Stop, and never without this window open.
"""

from __future__ import annotations

import os
import time
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from .report import Tally, build, save, to_text
from .watch import Asker, Watch

TITLE = "Control probe"
SECONDS = 5 * 60
RED = "#b3261e"
WHAT_IT_DOES = (
    "This tool checks whether a program tells Windows the names of its buttons and fields.\n\n"
    "Pick the program, press Start, and use it as you normally would for five minutes, with a made-up client. "
    "You will then get a one-page report."
)
WHAT_IT_NOTES = (
    "It notes the name and type of each button or field you click, or reach with Tab or Enter, in that program only.\n"
    "It never notes what you type or what a field contains. It sends nothing: the report stays on this PC."
)
ADMINISTRATOR = (
    "This program runs as administrator, so Windows hides its buttons from this tool. "
    "Ask the person who gave you the tool what to do."
)


class App:
    def __init__(self, desktop, make_reader: Callable, folder: Path, seconds: float = SECONDS):
        """`make_reader(desktop, app)` is called later, in the thread that asks Windows."""
        self.desktop, self.make_reader, self.folder, self.seconds = desktop, make_reader, folder, seconds
        self.page, self.watch, self.tally, self.files = "", None, None, ()
        self.programs, self.chosen, self.waiting, self.started, self._next = [], None, False, 0.0, None
        self.root = tk.Tk()
        self.root.title(TITLE)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.frame = ttk.Frame(self.root)
        self.choose()

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        """Closing the window stops everything and keeps nothing."""
        self._stop_watch()
        if self.page:
            self.page = ""
            self.root.destroy()

    def _show(self, page: str, width: int, height: int, corner: bool = False) -> ttk.Frame:
        """An empty page, in the middle of the screen or in the corner at the bottom right."""
        self.page = page
        self.frame.destroy()
        self.frame = ttk.Frame(self.root, padding=16)
        self.frame.pack(fill="both", expand=True)
        scale = self.root.winfo_fpixels("1i") / 96  # sizes are given for a screen without scaling
        free_x, free_y = self.root.winfo_screenwidth(), self.root.winfo_screenheight() - round(60 * scale)
        width, height = min(round(width * scale), free_x), min(round(height * scale), free_y)
        x, y = free_x - width - 16, free_y - height - 24
        self.root.attributes("-topmost", corner)
        self.root.update_idletasks()  # on Windows, a change of "-topmost" that comes later would undo the move
        self.root.geometry(f"{width}x{height}+{x if corner else x // 2}+{max(0, y if corner else y // 2)}")
        return self.frame

    def _text(self, text: str, width: int, **options) -> ttk.Label:
        scale = self.root.winfo_fpixels("1i") / 96
        label = ttk.Label(self.frame, text=text, wraplength=round(width * scale), justify="left", **options)
        label.pack(anchor="w", pady=(0, 10))
        return label

    # -- 1. pick a program --------------------------------------------------------------------------------

    def choose(self) -> None:
        self._show("choose", 560, 520)
        self._text(WHAT_IT_DOES, 520)
        ttk.Label(self.frame, text="Programs open now:").pack(anchor="w")
        buttons = ttk.Frame(self.frame)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Start", command=self.start, default="active").pack(side="right")
        ttk.Button(buttons, text="Look again", command=self.refresh).pack(side="left")
        self.problem = ttk.Label(self.frame, foreground=RED, wraplength=520, justify="left")
        self.problem.pack(side="bottom", anchor="w")
        ttk.Label(self.frame, text=WHAT_IT_NOTES, wraplength=520, justify="left").pack(
            side="bottom", anchor="w", pady=(10, 0)
        )
        self.list = tk.Listbox(self.frame, activestyle="none", exportselection=False, height=6)
        self.list.pack(fill="both", expand=True)
        self.list.bind("<Return>", lambda _: self.start())
        self.list.bind("<Double-Button-1>", lambda _: self.start())
        self.refresh()
        self.list.focus_set()

    def refresh(self) -> None:
        self.programs = self.desktop.programs()
        self.list.delete(0, "end")
        for program in self.programs:
            self.list.insert("end", program.name if program.name == program.app else f"{program.name}  ({program.app})")
        if self.programs:
            self._select(0)
        self.problem["text"] = "" if self.programs else "Open the program you want to test, then press Look again."

    def _select(self, row: int) -> None:
        self.list.selection_clear(0, "end")
        self.list.selection_set(row)
        self.list.activate(row)

    # -- 2. watch it --------------------------------------------------------------------------------------

    def start(self) -> None:
        if self.page != "choose" or not self.list.curselection():
            return
        self.chosen = self.programs[self.list.curselection()[0]]
        if self.desktop.blocked(self.chosen.app):
            self.problem["text"] = ADMINISTRATOR
            return
        self._show("watch", 330, 250, corner=True)
        self.state = ttk.Label(self.frame, text="Please wait...", foreground=RED, font=("", 12, "bold"))
        self.state.pack(anchor="w")
        self._text(self.chosen.name, 290, font=("", 11, "bold"))
        self.count = self._text("Getting ready. This can take a few seconds.", 290)
        self.left = self._text("", 290)
        self.stop_button = tk.Button(
            self.frame, text="Stop and show the report", command=self.stop, bg=RED, fg="white",
            activebackground="#8c1d18", activeforeground="white", font=("", 11, "bold"), pady=8,
        )  # fmt: skip
        self.stop_button.pack(side="bottom", fill="x")
        self.stop_button.bind("<Return>", lambda _: self.stop())
        self.stop_button.focus_set()

        app = self.chosen.app
        self.tally = Tally()
        self.asker = Asker(lambda: self.make_reader(self.desktop, app))
        self.watch = Watch(app, self.desktop, self.asker, self.tally)
        self.waiting, self.started = True, time.monotonic()
        self.watch.start()
        self._tick()

    def _tick(self) -> None:
        """Waits for the first answer of the program, then shows how far the test is."""
        if not self.watch.ready.is_set():
            self._next = self.root.after(100, self._tick)
            return
        if self.waiting:
            self.waiting, self.started = False, time.monotonic()
            self.state["text"] = "●  Watching"
        looks, screen = self.tally.progress()
        left = self.seconds - (time.monotonic() - self.started)
        self.count["text"] = f"Buttons and fields looked at: {looks}" + (f"   (screen {screen})" if screen else "")
        self.left["text"] = f"Stops by itself in {max(0, round(left)) // 60}:{max(0, round(left)) % 60:02d}"
        if left <= 0 or self.watch.gave_up:
            self.stop()
        else:
            self._next = self.root.after(200, self._tick)

    def _stop_watch(self) -> None:
        if self._next:
            self.root.after_cancel(self._next)
            self._next = None
        if self.watch and self.watch.is_alive():
            self.watch.stop()
            self.watch.join(1)

    # -- 3. show the report -------------------------------------------------------------------------------

    def stop(self) -> None:
        if self.page != "watch":
            return
        self._stop_watch()
        now, app = datetime.now(), self.chosen.app
        report = build(
            self.tally, app, "" if self.chosen.name == app else self.chosen.name,
            seconds=time.monotonic() - self.started, day=now.date(), blocked=bool(self.desktop.blocked(app)),
            gave_up=self.watch.gave_up, windows=windows_version(), first_ms=self.asker.first_ms,
        )  # fmt: skip
        try:
            self.files = save(report, self.folder, f"{now:%H%M%S}")
            where = (
                "Nothing was sent. Read the report, especially the names at the end. If none of them is a person or a "
                "client and you agree, send the two files to the person who asked for the test."
            )
        except OSError:
            self.files = ()
            where = "The report could not be saved. Copy the text below instead: click in it, Ctrl+A, then Ctrl+C."
        self._show("report", 840, 650)
        self.where = self._text(where, 800)
        buttons = ttk.Frame(self.frame)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        self.again_button = ttk.Button(buttons, text="Test again", command=self.choose)
        self.again_button.pack(side="right", padx=8)
        self.file_buttons = [
            ttk.Button(buttons, text="Open the folder", command=self.open_folder),
            ttk.Button(buttons, text="Delete the report", command=self.delete_report),
        ]
        for button in self.file_buttons if self.files else []:
            button.pack(side="left", padx=(0, 8))
        bar = ttk.Scrollbar(self.frame)
        bar.pack(side="right", fill="y")
        self.text = tk.Text(self.frame, font="TkFixedFont", wrap="none", yscrollcommand=bar.set)
        self.text.insert("1.0", to_text(report))
        self.text["state"] = "disabled"
        self.text.pack(fill="both", expand=True)
        bar["command"] = self.text.yview
        self.root.lift()

    def open_folder(self) -> None:
        os.startfile(self.folder)

    def delete_report(self) -> None:
        for file in self.files:
            file.unlink(missing_ok=True)
        self.files = ()
        for button in self.file_buttons:
            button.pack_forget()
        self.where["text"] = "The report was deleted. What you see below disappears when you close this window."


def windows_version() -> str:
    from . import desktop

    try:
        return desktop.windows_version()
    except AttributeError:
        return ""  # not on Windows: only in tests
