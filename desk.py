"""Areopagus desktop window (Tkinter): set up projects, run reviews, answer checkpoints and read results."""

import sys, os, threading, queue, datetime, re, time, subprocess
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from tkinter.scrolledtext import ScrolledText

sys.path.insert(0, str(Path(__file__).resolve().parent))
import team as T
import peer as P
import scan, kinds
from team import clients, require

NAVY = "#152b42"
BG = "#f1f5f8"
PAPER = "#ffffff"
SUB = "#486178"
GREEN = "#007760"
LINE = "#cedbe4"
SKY = "#d8fff4"
AMBER = "#894512"
FONT = {"win32": "Segoe UI", "darwin": "Helvetica Neue"}.get(sys.platform, "Sans")
APP = "Areopagus"
INTS = ("calls", "share", "wait", "budget")
KEEP = "Keep mine as…"  # last entry of the template list


def label(p, text, size=10, bold=False, fg=NAVY, bg=PAPER, **k):
    return tk.Label(
        p, text=text, font=(FONT, size, "bold" if bold else "normal"), fg=fg, bg=bg, anchor="w", **k
    )


def panel(p, bg=PAPER, **k):
    return tk.Frame(p, bg=bg, **k)


def button(p, text, fn, primary=False):
    return tk.Button(
        p,
        text=text,
        command=fn,
        fg="white" if primary else NAVY,
        bg=GREEN if primary else "#e4edf2",
        activebackground="#095b50" if primary else "#cfdee8",
        activeforeground="white" if primary else NAVY,
        font=(FONT, 10, "bold"),
        cursor="hand2",
        padx=12,
        pady=5,
        borderwidth=0,
        highlightthickness=0,
        relief="flat",
    )


def field(p, h=3):
    return ScrolledText(
        p,
        height=h,
        width=20,
        wrap=tk.WORD,
        font=(FONT, 10),
        padx=7,
        pady=5,
        borderwidth=0,
        highlightthickness=1,
        highlightbackground=LINE,
        highlightcolor=GREEN,
        undo=True,
    )


def put(w, s):
    w.delete("1.0", tk.END)
    w.insert("1.0", s)
    w.see("1.0")


def read(w):
    return w.get("1.0", "end-1c").strip()


def showerr(e):
    messagebox.showerror(APP, str(e) or type(e).__name__)


DEFAULT_MODEL = "Default"  # the project uses the Models setting


def model_label(a, value, blank=DEFAULT_MODEL):
    """Show a model id by its friendly name where it is one of the offered choices."""
    for name, ident in clients.CHOICES[a]:
        if ident == value:
            return name
    return value or blank


def model_id(a, text, blank=DEFAULT_MODEL):
    text = text.strip()
    if not text or text == blank:
        return ""
    for name, ident in clients.CHOICES[a]:
        if text == name:
            return ident
    return text


def models_line(c=None):
    m = clients.models_for(c)
    say = lambda a: model_label(a, m[a], "default") + (
        " at " + m[a + "_effort"] + " effort" if m[a + "_effort"] else ""
    )
    return "Models: Claude " + say("claude") + ", Codex " + say("codex")


def council_text(c):
    """One line per review on who takes part, with model effort."""
    members = T.council(c)
    use = clients.member_settings(members)
    say = lambda m: (
        m["name"]
        + (f" ({use[m['id']]['model']})" if not m["model"] and use[m["id"]]["model"] else "")
        + (" at " + use[m["id"]]["effort"] + " effort" if use[m["id"]]["effort"] else "")
        + ("" if m["role"] == "draft" else ", advises only")
    )
    return "Council: " + "; ".join(say(m) for m in members)


class Desk:
    def __init__(self, w):
        self.w = w
        w.title(APP + "   /   Claude + Codex reviews")
        w.configure(bg=BG)
        w.geometry(f"1050x{min(813,w.winfo_screenheight()-100)}")
        w.minsize(885, 635)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.report_callback_exception = lambda cls, e, tb: showerr(e)
        self.busy = False
        self.folder = None
        self.root = None
        self.profile = None
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.queue = []
        self.dialogs = []
        self.v = {
            k: (tk.BooleanVar() if type(val) == bool else tk.StringVar())
            for k, val in T.defaults().items()
            if k not in ("files", "brief", "claude", "codex", "stages", "criteria", "members")
        }
        self.inputs = []
        self.members = []  # council of a Peer review; empty means Claude and Codex as in older projects
        self.fields = {}
        self.caps = {}
        self.active = []
        self.always = []
        self.baseline = ""
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            font=(FONT, 10, "bold"),
            padding=(18, 7),
            background=BG,
            foreground=SUB,
            borderwidth=0,
        )
        style.map("TNotebook.Tab", background=[("selected", PAPER)], foreground=[("selected", GREEN)])
        style.configure("TEntry", padding=5, bordercolor=LINE)
        style.configure("TCombobox", padding=4, bordercolor=LINE, arrowsize=13)
        style.map("TCombobox", fieldbackground=[("readonly", PAPER)], foreground=[("readonly", NAVY)])
        style.configure("TSpinbox", padding=4, bordercolor=LINE)
        style.configure("TProgressbar", background=GREEN, troughcolor=LINE, thickness=5)
        head = panel(w, NAVY)
        head.pack(fill="x")
        label(head, APP, 16, True, "white", NAVY).pack(side="left", padx=(19, 12), pady=13)
        label(head, "CLAUDE + CODEX", 9, True, "#9eb8cb", NAVY).pack(side="left")
        for cap, fn in (
            ("New project", self.new),
            ("Continue", self.continue_ui),
            ("Open profile", self.openprof),
            ("Check accounts", self.check),
            ("Models", self.models),
        ):
            b = self.action(head, cap, fn)
            b.pack(side="right", padx=(0, 10))
            if cap in ("New project", "Continue", "Open profile"):
                self.always.append(b)
        footer = panel(w, BG)
        footer.pack(side="bottom", fill="x", padx=18, pady=12)
        self.status = label(footer, "Local draft", 10, True, SUB, BG)
        self.status.pack(side="left", fill="x", expand=True)
        self.halt = button(footer, "Stop", self.stop)
        self.halt.pack(side="right", padx=(9, 0))
        self.halt["state"] = "disabled"
        self.launch = self.action(footer, "Preview & run", self.preview, True)
        self.launch.pack(side="right")
        self.always.append(self.launch)
        b = self.action(footer, "Save profile", self.saveprofile)
        b.pack(side="right", padx=9)
        self.always.append(b)
        self.qbutton = self.action(footer, "Run queue", self.runqueue)
        self.book = ttk.Notebook(w)
        self.book.pack(fill="both", expand=True, padx=17, pady=(12, 0))
        self.setup = panel(self.book)
        self.history = panel(self.book)
        self.book.add(self.setup, text="Project & roles")
        self.book.add(self.history, text="Reviews & results")
        self.setup.rowconfigure(1, weight=1)
        for j in range(2):
            self.setup.columnconfigure(j, weight=1, uniform="a")
        band = panel(self.setup)
        band.grid(row=0, column=0, columnspan=2, padx=17, pady=(12, 5), sticky="ew")
        self.path = label(band, "", 9, False, SUB)
        b = self.action(band, "Choose folder", self.pickroot)
        b.pack(side="right")
        self.always.append(b)
        self.modelrow = panel(band)  # turn modes: this project's two models; Default uses the Models setting
        for a in T.AGENTS:
            label(self.modelrow, a.title(), 10, True).pack(side="left")
            ttk.Combobox(
                self.modelrow,
                values=[DEFAULT_MODEL] + [n for n, _ in clients.CHOICES[a]],
                textvariable=self.v[a + "_model"],
                font=(FONT, 10),
                width=12,
            ).pack(side="left", padx=(4, 14))
        self.councilrow = panel(band)  # Peer mode: who sits on the council
        b = self.action(self.councilrow, "Council", self.council)
        b.pack(side="right", padx=(8, 14))
        self.always.append(b)
        self.counciltext = label(self.councilrow, "", 9, True, GREEN)
        self.counciltext.pack(side="right")
        self.band = band
        self.path.pack(side="left", expand=True, fill="x")
        a = panel(self.setup)
        a.grid(row=1, column=0, sticky="nsew", padx=(18, 12), pady=(3, 12))
        b = panel(self.setup)
        b.grid(row=1, column=1, sticky="nsew", padx=(12, 18), pady=(3, 12))
        label(a, "Project name", 10, True).pack(fill="x")
        ttk.Entry(a, textvariable=self.v["title"], font=(FONT, 11)).pack(fill="x", pady=(3, 6))
        self.textfield(a, "brief", "Task and expected deliverable", 4, True)
        row = panel(a)
        row.pack(fill="x", pady=(6, 3))
        label(row, "Shared files", 10, True).pack(side="left")
        for cap, fn in (("Remove", self.remove), ("Add files", self.add)):
            x = self.action(row, cap, fn)
            x.pack(side="right", padx=(7, 0))
            self.always.append(x)
        self.list = tk.Listbox(
            a,
            height=2,
            selectmode="extended",
            font=(FONT, 10),
            bg="#f6f9fb",
            fg=NAVY,
            selectbackground=GREEN,
            highlightbackground=LINE,
            highlightthickness=1,
            relief="flat",
            borderwidth=0,
        )
        self.list.pack(fill="both", expand=True)
        label(
            a,
            "Selected text only. DOCX imports the body and tables. No drawings.",
            9,
            False,
            SUB,
            wraplength=400,
            justify="left",
        ).pack(fill="x", pady=2)
        self.seedrow = panel(a)
        label(self.seedrow, "Starts from a saved first reply", 9, True, GREEN).pack(side="left")
        self.action(self.seedrow, "Clear", self.clearseed).pack(side="right")
        self.tick(a, "briefing", "Start with a briefing: read, then ask me (Peer mode)")
        self.tick(a, "folder", "Let Claude and Codex read the project folder (Peer mode)")
        self.tick(a, "web", "Allow web searches and public web pages")
        self.tick(a, "native", "Resume each client session by ID (turn modes)")
        self.tick(a, "early", "Finish early when both are ready (turn modes)")
        r = panel(b)
        r.pack(fill="x")
        self.editorcap = tk.StringVar(value="Final editor")
        for j, (key, cap, vals) in enumerate(
            (("mode", "Mode", T.ALL_MODES), ("editor", None, ("auto", "claude", "codex")))
        ):
            r.columnconfigure(j, weight=1)
            (
                label(r, cap, 10, True)
                if cap
                else tk.Label(
                    r, textvariable=self.editorcap, font=(FONT, 10, "bold"), fg=NAVY, bg=PAPER, anchor="w"
                )
            ).grid(row=0, column=j, sticky="ew")
            box = ttk.Combobox(
                r, values=vals, state="readonly", textvariable=self.v[key], font=(FONT, 10), width=15
            )
            box.grid(row=1, column=j, sticky="ew", padx=(0, 9 if j == 0 else 0), pady=3)
            if j == 0:
                box.bind("<<ComboboxSelected>>", self.mode)
        self.textfield(b, "claude", "Claude’s role", 2, False)
        self.textfield(b, "codex", "Codex’s role", 2, False)
        # Turn-based controls
        self.turnbox = panel(b)
        r = panel(self.turnbox)
        r.pack(fill="x", pady=(10, 6))
        for j, (key, cap, lo, hi, inc) in enumerate(
            (("calls", "Max turns", 2, 10, 1), ("share", "Claude %", 0, 100, 5))
        ):
            label(r, cap, 10, True).pack(side="left", padx=(0 if not j else 14, 6))
            ttk.Spinbox(
                r, from_=lo, to=hi, increment=inc, width=4, font=(FONT, 10), textvariable=self.v[key]
            ).pack(side="left")
        self.action(r, "70 / 30", self.preset).pack(side="right")
        self.alloc = label(
            self.turnbox, "", 10, True, GREEN, "#eaf6f2", padx=10, pady=8, justify="left", wraplength=400
        )
        self.alloc.pack(fill="x")
        self.chain = label(self.turnbox, "", 9, False, NAVY, wraplength=397, justify="left")
        self.chain.pack(fill="x", pady=(5, 0))
        label(
            self.turnbox,
            "Shares apply to turns. Quotas and token costs vary. A retry can use additional allowance.",
            9,
            False,
            SUB,
            wraplength=392,
            justify="left",
        ).pack(fill="x", pady=(3, 0))
        # Peer controls
        self.peerbox = panel(b)
        r = panel(self.peerbox)
        r.pack(fill="x", pady=(6, 0))
        label(r, "Template", 10, True).pack(side="left")
        box = ttk.Combobox(
            r,
            values=self.kinds_list(),
            state="readonly",
            textvariable=self.v["template"],
            font=(FONT, 10),
            width=17,
            postcommand=lambda: box.configure(values=self.kinds_list()),
        )
        box.pack(side="left", padx=8)
        box.bind("<<ComboboxSelected>>", self.template)
        label(r, "Level", 10, True).pack(side="left", padx=(6, 0))
        ttk.Combobox(
            r,
            values=T.QUALITY_LEVELS,
            state="readonly",
            textvariable=self.v["quality"],
            font=(FONT, 10),
            width=9,
        ).pack(side="left", padx=8)
        self.textfield(
            self.peerbox,
            "stages",
            "Stages, one per line as Title: task. (quick) is cheaper.",
            3,
            True,
        )
        self.fields["stages"].bind("<KeyRelease>", lambda e: self.refresh())
        self.textfield(self.peerbox, "criteria", "Quality criteria", 2, False)
        r = panel(self.peerbox)
        r.pack(fill="x", pady=(6, 2))
        label(r, "Ask me", 10, True).pack(side="left")
        ttk.Combobox(
            r,
            values=T.CHECKPOINTS,
            state="readonly",
            textvariable=self.v["checkpoints"],
            font=(FONT, 10),
            width=27,
        ).pack(side="left", padx=8)
        r = panel(self.peerbox)
        r.pack(fill="x", pady=(2, 4))
        label(r, "Auto-continue (min)", 10, True).pack(side="left")
        ttk.Spinbox(
            r, from_=0, to=720, increment=5, width=4, font=(FONT, 10), textvariable=self.v["wait"]
        ).pack(side="left", padx=(6, 14))
        label(r, "Budget", 10, True).pack(side="left")
        ttk.Spinbox(
            r, from_=3, to=300, increment=1, width=4, font=(FONT, 10), textvariable=self.v["budget"]
        ).pack(side="left", padx=6)
        self.peerinfo = label(
            self.peerbox, "", 9, True, GREEN, "#eaf6f2", padx=10, pady=6, justify="left", wraplength=400
        )
        self.peerinfo.pack(fill="x")
        for k in (
            "calls",
            "share",
            "editor",
            "mode",
            "seed",
            "wait",
            "budget",
            "checkpoints",
            "folder",
            "briefing",
            "web",
            "quality",
        ):
            self.v[k].trace_add("write", self.refresh)
        self.results_ui()
        self.w.after(200, self.poll)
        self.startup()

    def action(self, p, cap, fn, primary=False):
        b = button(p, cap, fn, primary)
        self.active.append(b)
        return b

    def tick(self, p, key, cap):
        tk.Checkbutton(
            p,
            text=cap,
            variable=self.v[key],
            bg=PAPER,
            activebackground=PAPER,
            fg=NAVY,
            font=(FONT, 10),
            anchor="w",
            highlightthickness=0,
            padx=0,
            pady=0,
        ).pack(fill="x")

    def textfield(self, p, key, title, height, expand):
        self.caps[key] = label(p, title, 10, True, wraplength=400, justify="left")
        self.caps[key].pack(fill="x", pady=(5, 2))
        self.fields[key] = field(p, height)
        self.fields[key].pack(fill="both", expand=expand)

    def startup(self):
        last = T.HOME / "last_profile.txt"
        try:
            self.loadprofile(Path(last.read_text("utf8").strip()))
        except Exception:
            self.fill(T.defaults(), None, None)

    def peer(self):
        return self.v["mode"].get() == T.PEER

    def showmode(self):
        peer = self.peer()
        self.modelrow.pack_forget()
        self.councilrow.pack_forget()
        (self.councilrow if peer else self.modelrow).pack(side="right", before=self.path)
        if peer:
            self.turnbox.pack_forget()
            self.peerbox.pack(fill="both", expand=True)
        else:
            self.peerbox.pack_forget()
            self.turnbox.pack(fill="x")
        self.editorcap.set("Lead (ties, quick stages)" if peer else "Final editor")
        for a in T.AGENTS:
            self.fields[a].configure(height=1 if peer else 2)
            self.caps[a]["text"] = (
                f"Extra focus for {a.title()} members (optional)" if peer else f"{a.title()}’s role"
            )

    def mode(self, event=None):
        peer = self.peer()
        for a in T.AGENTS:
            text = read(self.fields[a])
            if peer and text == T.V1_ROLES[a]:
                put(self.fields[a], "")
            if not peer and not text:
                put(self.fields[a], T.V1_ROLES[a])
        if not peer:
            self.v["calls"].set(3 if self.v["mode"].get() == "Quick review" else 6)
        self.showmode()
        self.refresh()

    @staticmethod
    def kinds_list():
        return list(kinds.every()) + ["Custom", KEEP]

    def template(self, event=None):
        name = self.v["template"].get()
        if name == KEEP:
            return self.keepkind()
        every = kinds.every()
        if name not in every:
            return
        now = read(self.fields["stages"])
        if now and now not in [x["stages"] for x in every.values()]:
            if not messagebox.askyesno(
                "Use template", "Replace your stages and criteria with the " + name + " template?"
            ):
                return
        put(self.fields["stages"], every[name]["stages"])
        put(self.fields["criteria"], every[name]["criteria"])
        self.refresh()

    def keepkind(self):
        """Save the stages and criteria on this page as a kind of work for every project."""
        self.v["template"].set("Custom")
        name = simpledialog.askstring(
            "Keep these stages", "Name this kind of work. It joins the list for every project.", parent=self.w
        )
        if name:
            self.v["template"].set(
                kinds.save(name, read(self.fields["stages"]), read(self.fields["criteria"]))
            )

    def clearseed(self):
        self.v["seed"].set("")
        self.seedrow.pack_forget()

    def preset(self):
        self.clearseed()
        self.v["calls"].set(10)
        self.v["share"].set(70)
        self.v["editor"].set("auto")
        self.v["early"].set(False)
        self.status["text"] = "Seven Claude turns, three Codex turns. No saved opening."

    def current(self):
        c = {k: v.get() for k, v in self.v.items()}
        c.update({k: read(v) for k, v in self.fields.items()})
        c["files"] = list(self.inputs)
        c["members"] = [dict(m) for m in self.members]
        for a in T.AGENTS:
            c[a + "_model"] = model_id(a, c[a + "_model"])
        try:
            for k in INTS:
                c[k] = int(c[k])
        except ValueError:
            raise T.Stop("Enter whole numbers for turns, share, auto-continue and budget.")
        return c

    def refresh(self, *args):
        if not hasattr(self, "peerinfo"):
            return
        try:
            c = self.current()
            if c["mode"] == T.PEER:
                self.counciltext["text"] = f"{len(T.council(c))} members"
                self.peerinfo["text"] = P.describe(c).replace(
                    f"Peer, {P.level(c)}   •   ", f"{P.level(c)} level   •   Stages: ", 1
                )
            else:
                s = T.plan(c)
                n = s.count("claude")
                self.alloc["text"] = (
                    f"Claude   {n}    •    Codex   {len(s)-n}     |     {s[-1].title()} writes the final"
                )
                self.chain["text"] = "  →  ".join(a.title() for a in s)
        except Exception as e:
            (self.peerinfo if self.peer() else self.alloc)["text"] = str(e)
            if not self.peer():
                self.chain["text"] = ""

    def fill(self, c, root, profile):
        c = T.upgrade(c)
        self.root = root
        self.profile = profile
        for k, v in self.v.items():
            v.set(c[k])
        for a in T.AGENTS:
            self.v[a + "_model"].set(model_label(a, c[a + "_model"]))
        for k, w in self.fields.items():
            put(w, c[k])
        self.inputs = list(c["files"])
        self.members = [dict(m) for m in c["members"]]
        self.files()
        if c["seed"]:
            self.seedrow.pack(fill="x", pady=2)
        else:
            self.seedrow.pack_forget()
        self.path["text"] = str(root or "Select a project folder to start")
        if not self.busy:
            self.status["text"] = "Ready to preview. No requests sent."
        self.book.select(self.setup)
        self.showmode()
        self.refresh()
        if not self.busy:
            self.reload()
        self.baseline = T.signature(self.current())

    def discard(self):
        try:
            if self.baseline == T.signature(self.current()):
                return True
        except Exception:
            pass
        return messagebox.askyesno("Unsaved edits", "Discard the current profile edits?")

    def loadprofile(self, f):
        require(f.parent.name == "Team_Reviews", "Open a profile saved directly under Team_Reviews.")
        c = T.upgrade(T.load(f))
        if c["mode"] == T.PEER:
            P.validate(c)
        else:
            T.plan(c)
        self.fill(c, f.parent.parent, f)

    def openprof(self):
        if not self.discard():
            return
        f = filedialog.askopenfilename(
            title="Choose a saved project profile",
            initialdir=str(self.root or T.HOME.parent),
            filetypes=[("Project profile", "*.json")],
        )
        if f:
            self.loadprofile(Path(f))

    def new(self):
        if not self.discard():
            return
        dest = filedialog.askdirectory(title="Choose a project folder", initialdir=str(T.HOME.parent))
        if dest:
            self.fill(T.defaults() | {"title": Path(dest).name}, Path(dest).resolve(), None)

    def continue_ui(self):
        """Open a project folder and set up a review that continues from its latest work and handovers."""
        if not self.discard():
            return
        dest = filedialog.askdirectory(
            title="Choose the project folder to continue", initialdir=str(self.root or T.HOME.parent)
        )
        if dest:
            self.continue_from(Path(dest).resolve())

    def continue_from(self, root):
        found = scan.scan(root)
        files = [f["file"] for k in ("results", "handovers", "latest") for f in found[k] if f.get("tick")]
        self.fill(scan.settings(root, files), root, None)
        self.status["text"] = (
            f"Found {len(files)} files to continue from. Check the list, add your goal to the task, then Preview & run."
            if files
            else "No handover or recent work found. Add the files to start from."
        )

    def pickroot(self):
        dest = filedialog.askdirectory(initialdir=str(self.root or T.HOME.parent))
        if not dest:
            return
        root = Path(dest).resolve()
        if root == self.root:
            return
        if self.root and not messagebox.askyesno(
            "Switch project", "Keep the roles and brief? The current files and saved opening will be cleared."
        ):
            return
        self.fill(
            self.current() | {"files": [], "seed": "", "title": root.name, "continuing": False}, root, None
        )

    def files(self):
        self.list.delete(0, tk.END)
        for s in self.inputs:
            self.list.insert(tk.END, s)

    def add(self):
        require(self.root, "Choose a project folder first.")
        fs = filedialog.askopenfilenames(
            initialdir=str(self.root),
            filetypes=[("Project text", " ".join("*" + s for s in sorted(T.ALLOWED))), ("All", "*")],
        )
        for f in fs:
            p = Path(f).resolve()
            require(p.is_relative_to(self.root), "Choose files under the current project.")
            s = p.relative_to(self.root).as_posix()
            T.source(self.root, s)
            if s not in self.inputs:
                self.inputs.append(s)
                self.files()

    def remove(self):
        for i in reversed(self.list.curselection()):
            self.inputs.pop(i)
        self.files()

    def saveprofile(self):
        require(self.root, "Select a project folder.")
        c = self.current()
        if c["mode"] == T.PEER:
            P.prepare(self.root, c)
        else:
            T.prepare(self.root, c)
        store = T.project(self.root)
        store.mkdir(exist_ok=True)
        base = re.sub(r"[^\w-]+", "_", c["title"]).strip("_")[:55] or "Project"
        dest = filedialog.asksaveasfilename(
            initialdir=str(store),
            title="Save a profile in this project's Team_Reviews folder",
            initialfile=base + ".json",
            defaultextension=".json",
            filetypes=[("Project profile", "*.json")],
        )
        if not dest:
            return
        p = Path(dest).resolve()
        require(
            p.parent == store and p.suffix.lower() == ".json", "Save under Team_Reviews as a JSON profile."
        )
        require(
            not p.exists() or set(T.load(p)) <= set(T.defaults()),
            "Choose another filename. That file is not a profile.",
        )
        T.save(p, c)
        T.write(T.HOME / "last_profile.txt", str(p))
        self.baseline = T.signature(c)
        self.profile = p
        self.status["text"] = "Profile saved   •   " + p.name

    def models(self):
        m = clients.load_models()
        win = tk.Toplevel(self.w)
        win.title("Models")
        win.configure(bg=PAPER)
        win.transient(self.w)
        label(win, "Default models and effort", 13, True).pack(fill="x", padx=17, pady=(14, 4))
        label(
            win,
            "The model is used where a project says Default. The effort applies to every model of that company. "
            "Opus 5.6 needs Claude Code 2.1.354 or later and Fable 5.2 needs 2.1.321 or later; on some plans Fable uses usage credits. "
            "GPT-6.3 Astra needs Codex CLI 0.177.1 or later with a ChatGPT sign-in. Gemini needs the Antigravity CLI.",
            9,
            False,
            SUB,
            wraplength=440,
            justify="left",
        ).pack(fill="x", padx=17)
        label(
            win,
            "Reasoning effort: higher levels think longer and usually give better results. Claude Code uses the "
            "highest level the model supports at or below the one you choose. An older Codex CLI may reject xhigh.",
            9,
            False,
            SUB,
            wraplength=440,
            justify="left",
        ).pack(fill="x", padx=17, pady=(6, 0))
        vars = {}
        for a in clients.CHOICES:
            label(win, a.title(), 10, True).pack(fill="x", padx=17, pady=(8, 2))
            row = panel(win)
            row.pack(fill="x", padx=17)
            vars[a] = tk.StringVar(value=model_label(a, m[a], "Client default"))
            ttk.Combobox(
                row,
                values=["Client default"] + [n for n, _ in clients.CHOICES[a]],
                textvariable=vars[a],
                font=(FONT, 11),
            ).pack(side="left", fill="x", expand=True)
            label(row, "Effort", 10, True).pack(side="left", padx=(10, 4))
            vars[a + "_effort"] = tk.StringVar(value=m[a + "_effort"])
            ttk.Combobox(
                row,
                values=clients.EFFORTS[a + "_effort"],
                state="readonly",
                textvariable=vars[a + "_effort"],
                font=(FONT, 10),
                width=8,
            ).pack(side="left")

        def save():
            clients.save_models(
                {
                    k: (model_id(k, v.get(), "Client default") if k in clients.CHOICES else v.get())
                    for k, v in vars.items()
                }
            )
            win.destroy()
            self.status["text"] = models_line()

        r = panel(win)
        r.pack(fill="x", padx=17, pady=14)
        button(r, "Save", save, True).pack(side="right")
        button(r, "Cancel", win.destroy).pack(side="right", padx=10)
        win.bind("<Escape>", lambda e: win.destroy())

    def council(self):
        """Choose two to five members. Each drafts and votes, or only reviews and advises."""
        labels = {}
        for a in T.COMPANIES:
            for n, v in clients.CHOICES[a]:
                labels[n] = (a, v)
        for a in T.COMPANIES:
            labels[a.title() + " (default model)"] = (a, "")
        names = {pair: n for n, pair in labels.items()}
        roles = {"draft": "Drafts and votes", "advise": "Reviews and advises"}
        now = T.council(self.current())
        win = tk.Toplevel(self.w)
        win.title("Council")
        win.configure(bg=PAPER)
        win.transient(self.w)
        label(win, "Who sits on the council", 13, True).pack(fill="x", padx=17, pady=(14, 4))
        label(
            win,
            "Every member ranks the versions blind, checks the final and audits it. Members who only review and advise "
            "write no version, which costs fewer requests. At least two members draft. For another model, type it as "
            "claude: name, codex: name or gemini: name.",
            9,
            False,
            SUB,
            wraplength=470,
            justify="left",
        ).pack(fill="x", padx=17)
        rows = []
        for i in range(T.MAX_MEMBERS):
            m = now[i] if i < len(now) else None
            row = panel(win)
            row.pack(fill="x", padx=17, pady=(8, 0))
            who = tk.StringVar(
                value=names.get((m["provider"], m["model"]), f"{m['provider']}: {m['model']}") if m else ""
            )
            role = tk.StringVar(value=roles[m["role"] if m else "draft"])
            ttk.Combobox(row, values=[""] + list(labels), textvariable=who, font=(FONT, 10), width=26).pack(
                side="left", fill="x", expand=True
            )
            ttk.Combobox(
                row,
                values=list(roles.values()),
                state="readonly",
                textvariable=role,
                font=(FONT, 10),
                width=20,
            ).pack(side="left", padx=(8, 0))
            rows.append((who, role, m))
        label(
            win,
            "Gemini runs through the Antigravity CLI (agy) on your Google sign-in and sees only the text it is sent.",
            9,
            False,
            SUB,
            wraplength=470,
            justify="left",
        ).pack(fill="x", padx=17, pady=(8, 0))

        def chosen():
            out = []
            for who, role, m in rows:
                text = who.get().strip()
                if not text:
                    continue
                provider, _, model = text.partition(":")
                pair = labels.get(text) or (provider.strip().lower(), model.strip())
                require(
                    pair[0] in T.COMPANIES, "Choose a model from the list, or type it as claude: model-name."
                )
                out.append(
                    dict(
                        provider=pair[0],
                        model=pair[1],
                        role="draft" if role.get() == roles["draft"] else "advise",
                        focus=(m or {}).get("focus", "") if m and m["provider"] == pair[0] else "",
                    )
                )
            return out

        def preset(everyone):
            seen = set()
            for who, role, _ in rows:
                text = who.get().strip()
                firm = labels[text][0] if text in labels else text.partition(":")[0].strip().lower()
                role.set(roles["draft" if everyone or firm not in seen else "advise"])
                if text:
                    seen.add(firm)

        def save():
            members = T.name_members(chosen())
            P.validate(T.defaults() | dict(brief="-", members=members))
            self.members = members
            win.destroy()
            self.refresh()

        r = panel(win)
        r.pack(fill="x", padx=17, pady=(12, 0))
        button(r, "Everyone drafts", lambda: preset(True)).pack(side="left")
        button(r, "One draft per company", lambda: preset(False)).pack(side="left", padx=8)
        r = panel(win)
        r.pack(fill="x", padx=17, pady=14)
        button(r, "Save", save, True).pack(side="right")
        button(r, "Cancel", win.destroy).pack(side="right", padx=10)
        win.bind("<Escape>", lambda e: win.destroy())
        self.councilform = dict(win=win, rows=rows, preset=preset, save=save)

    def results_ui(self):
        p = self.history
        r = panel(p)
        r.pack(fill="x", padx=15, pady=(15, 8))
        self.selector = ttk.Combobox(r, state="readonly", width=36, font=(FONT, 10))
        self.selector.pack(side="left", fill="x", expand=True)
        self.selector.bind("<<ComboboxSelected>>", lambda e: self.inspect())
        for cap, fn in (
            ("Refresh", self.reload),
            ("Open folder", self.openfolder),
            ("Follow up", self.followup),
            ("Resume", self.resume),
        ):
            self.action(r, cap, fn).pack(side="left", padx=(7, 0))
        r = panel(p)
        r.pack(fill="x", padx=15, pady=(0, 5))
        self.recover = tk.BooleanVar(value=False)
        tk.Checkbutton(
            r,
            text="Replay the saved transcript if sessions are unavailable (turn modes)",
            variable=self.recover,
            font=(FONT, 10),
            fg=SUB,
            bg=PAPER,
            activebackground=PAPER,
            highlightthickness=0,
        ).pack(side="left")
        self.guide = button(r, "Guide them", self.comment)
        self.guide.pack(side="right")
        self.guide["state"] = "disabled"
        self.bar = ttk.Progressbar(p, maximum=1, value=0)
        self.bar.pack(fill="x", padx=15, pady=4)
        self.log = field(p, 10)
        self.log.pack(fill="both", expand=True, padx=15, pady=(6, 15))
        self.log.configure(state="disabled")
        self.runs = []

    def record(self, s, clear=False):
        self.log.configure(state="normal")
        if clear:
            self.log.delete("1.0", "end")
        self.log.insert("end", s + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def reload(self, focus=None):
        self.runs = []
        entries = []
        self.folder = None
        self.selector.set("")
        self.bar["value"] = 0
        self.bar["maximum"] = 1
        if self.root:
            store = T.project(self.root)
            if store.is_dir():
                for f in sorted(
                    store.glob("*/status.json"), key=lambda x: x.stat().st_mtime_ns, reverse=True
                ):
                    try:
                        if f.parent.resolve().parent != store:
                            continue
                        s = T.load(f)
                        k, n = P.progress(s) if P.is_peer(s) else (len(s["results"]), len(s["order"]))
                        kind = "peer" if P.is_peer(s) else "turns"
                        entries.append(
                            f"{f.parent.name}   ·   {s['status']}   ·   {k}/{n} {kind}   ·   "
                            + s["settings"]["title"]
                        )
                        self.runs.append(f.parent)
                    except Exception:
                        continue
        self.selector["values"] = entries
        if self.runs:
            self.selector.current(self.runs.index(focus) if focus in self.runs else 0)
            self.inspect()
        else:
            self.record("No reviews in this project yet.", True)

    def inspect(self):
        i = self.selector.current()
        if i < 0:
            return
        self.folder = self.runs[i]
        if P.is_peer(T.load(self.folder / "status.json")):
            text, done, planned = P.summary(self.folder)
            self.bar.configure(maximum=planned, value=done)
            self.record(text, True)
            self.log.see("1.0")
            return
        s, h, text = T.readrun(self.folder)
        self.bar.configure(maximum=len(s["order"]), value=len(h))
        lines = [
            s["settings"]["title"] + "   •   " + s["status"].upper(),
            T.describe(s["settings"], s["order"]),
        ]
        for a in T.AGENTS:
            done = [r for r in s["results"] if r["name"] == a and r["origin"] == "client"]
            count = sum(t["name"] == a for t in s["attempts"])
            used = [t["usage"].get("output_tokens") for t in done]
            ins = [t["usage"].get("input_tokens") for t in done]
            models = sorted({r.get("model") or "unknown" for r in done})
            if count:
                lines.append(
                    f"{a.title()}   {len(done)} replies / {count} attempts   •   "
                    + (
                        f"{sum(ins):,} input, {sum(used):,} output tokens reported"
                        if used and None not in used + ins
                        else "usage unavailable"
                    )
                    + ("   •   " + ", ".join(models) if models else "")
                )
        if s.get("reason"):
            lines.extend(["", s["reason"]])
        if s["status"] == "complete":
            lines.extend(["", "FINAL RECOMMENDATION", h[-1]["body"]])
        for n, r in enumerate(h):
            if n == len(h) - 1 and s["status"] == "complete":
                continue
            lines.extend(["", f"TURN {n+1}    {r['name'].upper()}", r["body"]])
        self.record("\n".join(lines), True)
        self.log.see("1.0")

    def followup(self):
        require(self.folder, "Choose a completed run.")
        folder = self.folder
        root = folder.parent.parent
        if P.is_peer(T.load(folder / "status.json")):
            s, _ = P.readrun(folder)
            require(s["status"] == "complete", "Resume this run to finish it first.")
            paths = [folder / "Materials.md", folder / "Final.md"]
        else:
            s, h, text = T.readrun(folder)
            require(s["status"] == "complete", "Resume this run to finish it first.")
            paths = [folder / "Materials.md", folder / s["results"][-1]["file"]]
        if not self.discard():
            return
        c = T.upgrade(s["settings"]) | dict(
            seed="",
            title=s["settings"]["title"] + " follow-up",
            brief="",
            files=[
                p.relative_to(root).as_posix() for p in paths if p.is_file() and p.read_text("utf8").strip()
            ],
            web=False,
        )
        self.fill(c, root, None)
        self.status["text"] = (
            "Enter your follow-up. A fresh review will use the previous sources and final answer."
        )
        self.fields["brief"].focus_set()

    def openfolder(self):
        require(self.folder, "Choose a saved run first.")
        if sys.platform == "win32":
            os.startfile(str(self.folder))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(self.folder)])

    def dialog(self, title, detail, warning, footnote, content, go="Run live"):
        win = tk.Toplevel(self.w)
        win.title(title)
        win.configure(bg=PAPER)
        win.geometry(f"805x{min(690,self.w.winfo_screenheight()-110)}")
        win.transient(self.w)
        label(win, "Review before sending", 15, True).pack(fill="x", padx=17, pady=(14, 5))
        label(win, detail, 10, True, GREEN, wraplength=745, justify="left").pack(fill="x", padx=17)
        label(win, warning, 10, False, AMBER, wraplength=745, justify="left").pack(fill="x", padx=17, pady=7)
        ok = []

        def accept():
            ok.append(True)
            win.destroy()

        r = panel(win)
        r.pack(side="bottom", fill="x", padx=17, pady=15)
        button(r, go, accept, True).pack(side="right")
        button(r, "Cancel", win.destroy).pack(side="right", padx=10)
        label(r, footnote, 10, True).pack(side="left")
        box = field(win)
        box.pack(fill="both", expand=True, padx=17)
        put(box, content)
        box.configure(state="disabled")
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        self.w.wait_window(win)
        return bool(ok)

    def confirm(self, c, seq, text, seed, done=0, recovery=False):
        remaining = seq[done:]
        detail = f"Up to {remaining.count('claude')} Claude and {remaining.count('codex')} Codex requests. "
        detail += (
            "Client sessions saved in the apps’ normal locations."
            if c["native"] and not recovery
            else "History replayed from this project."
        )
        detail += "\n" + models_line(c)
        warning = "Materials and replies go to the participating providers on your signed-in accounts. Usage limits and enabled credits apply. Check for confidential data and credentials."
        if c["web"]:
            warning += " Web search is ON. Search queries may disclose information to other services."
        if done:
            warning += " Saved turns stay intact. A retry can consume extra allowance."
        content = "\n\n".join(
            [
                T.describe(c, seq),
                c["title"],
                c["brief"],
                "CLAUDE\n" + c["claude"],
                "CODEX\n" + c["codex"],
                "SOURCES",
                text or "(brief only)",
                "SAVED TURNS",
                seed or "(none)",
            ]
        )
        return self.dialog(
            "Confirm the review",
            detail,
            warning,
            f"{len(text):,} source characters  •  Web {'on' if c['web'] else 'off'}",
            content,
            "Queue" if self.busy else "Run live",
        )

    def confirm_peer(self, c, text, done=0):
        lo, hi = P.estimate(c)
        detail = f"Peer mode, {P.level(c)} level: about {lo}–{hi} requests" + (
            f", {done} already made" if done else ""
        ) + f". Stops at {c['budget']} unless you allow more. " "Every request is a fresh client session.\n" + council_text(
            c
        )
        warning = " ".join(P.recipients(c))
        if c["folder"]:
            warning += (
                f" Folder access is ON: the Claude and Codex members can read any file in {self.root or 'the project folder'}. Codex reads it with shell commands "
                "inside its read-only sandbox. Keep secrets and unfiled material you do not want to send out of this folder."
            )
        if c["web"]:
            warning += " Web search is ON. Search queries may disclose information to other services."
        if c["checkpoints"] != "Off":
            warning += " The review pauses for you at checkpoints" + (
                f" and continues with the recommended option after {c['wait']} minutes." if c["wait"] else "."
            )
        focus = [
            f"EXTRA FOCUS FOR {x['name'].upper()}\n{x['focus']}" for x in T.council(c) if x["focus"].strip()
        ]
        content = "\n\n".join(
            [
                P.describe(c),
                c["title"],
                "TASK\n" + c["brief"],
                "QUALITY CRITERIA\n" + c["criteria"],
                "STAGES\n" + c["stages"],
            ]
            + focus
            + ["SOURCES", text or "(brief only)"]
        )
        return self.dialog(
            "Confirm the Peer review",
            detail,
            warning,
            f"{len(text):,} source characters  •  Web {'on' if c['web'] else 'off'}  •  Folder {'on' if c['folder'] else 'off'}",
            content,
            "Queue" if self.busy else "Run live",
        )

    def preview(self):
        require(self.root, "Choose a project folder.")
        c = self.current()
        store = T.project(self.root)
        if c["mode"] == T.PEER:
            stages, text = P.prepare(self.root, c)
            if not self.confirm_peer(c, text):
                return
            store.mkdir(exist_ok=True)
            folder = P.newrun(store, c)
            s, snap = P.readrun(folder)
            require(snap == text, "Materials changed. Preview again.")
        else:
            seq, text, seed = T.prepare(self.root, c)
            if not self.confirm(c, seq, text, seed, int(bool(seed))):
                return
            store.mkdir(exist_ok=True)
            folder = T.newrun(store, c)
            s, h, snap = T.readrun(folder)
            require(snap == text and (h[0]["body"] if h else "") == seed, "Materials changed. Preview again.")
        self.submit(folder, s, False)

    def resume(self):
        require(self.folder, "Choose a saved run.")
        folder = self.folder
        if P.is_peer(T.load(folder / "status.json")):
            s, t = P.readrun(folder)
            require(
                s["status"] != "complete",
                "This run is complete. Use Follow up to continue from its Final.md.",
            )
            if (s.get("reason") or "").startswith("Request budget reached"):
                n = simpledialog.askinteger(
                    "Allow more requests",
                    "How many more requests may this review use?",
                    initialvalue=6,
                    minvalue=1,
                    maxvalue=100,
                    parent=self.w,
                )
                if not n:
                    return
                P.allow_more(folder, n)
                s, t = P.readrun(folder)
            if self.confirm_peer(s["settings"], t, P.progress(s)[0]):
                self.submit(folder, s, False)
            return
        s, h, t = T.readrun(folder)
        require(
            s["status"] != "complete",
            "This run is complete. To follow up, add its Recommendation.md as a source for another review.",
        )
        recovery = self.recover.get() or s.get("replay", False)
        hist = "\n\n".join(r["name"].upper() + "\n" + r["body"] for r in h)
        if self.confirm(s["settings"], s["order"], t, hist, len(h), recovery):
            self.submit(folder, s, recovery)

    def submit(self, folder, s, recover):
        if self.busy:
            self.queue.append((folder, recover))
            self.status["text"] = f"Added to the queue   •   {len(self.queue)} waiting"
            return
        self.start(folder, recover)

    def start(self, folder, recover):
        s = T.load(folder / "status.json")
        self.reload(folder)
        if P.is_peer(s):
            done, planned = P.progress(s)
            self.bar.configure(maximum=planned, value=done)
            self.launchjob(
                "Peer review in progress",
                lambda log, stop: P.run(folder, log, stop, ask=self.ask_owner, expected=T.signature(s)),
                folder,
            )
        else:
            self.bar.configure(maximum=len(s["order"]), value=len(s["results"]))
            self.launchjob(
                "Review in progress",
                lambda log, stop: T.run(folder, log, stop, recover, expected=T.signature(s)),
                folder,
            )

    def runqueue(self):
        require(self.queue and not self.busy, "Nothing is waiting in the queue.")
        folder, recover = self.queue.pop(0)
        self.queueui()
        self.start(folder, recover)

    def queueui(self):
        if self.queue and not self.busy:
            self.qbutton["text"] = f"Run queue ({len(self.queue)})"
            self.qbutton.pack(side="right", padx=(0, 9))
        else:
            self.qbutton.pack_forget()

    def check(self):
        members = T.council(self.current() if self.peer() else {})

        def work(log, stop):
            clients.check_council(clients.member_settings(members), log)
            if clients.managed_offline():
                log("Network disabled in this environment.")
            log("Local sign-in check only. No model request or live connection test.")

        self.launchjob("Checking local clients", work, None)

    def launchjob(self, title, fn, folder):
        require(not self.busy, "A task is already running.")
        self.book.select(self.history)
        self.busy = True
        self.cancel = threading.Event()
        self.status["text"] = title
        for b in self.active:
            if b not in self.always:
                b["state"] = "disabled"
        self.launch["text"] = "Preview & queue"
        self.selector["state"] = "disabled"
        self.halt["state"] = "normal"
        self.running = folder
        self.guide["state"] = "normal" if folder and (folder / "status.json").is_file() else "disabled"
        self.queueui()
        self.record(title, True)

        def worker():
            err = None
            try:
                fn(lambda msg: self.events.put(("line", msg)), self.cancel)
            except Exception as ex:
                err = str(ex) or type(ex).__name__
            finally:
                self.events.put(("done", (folder, err)))

        threading.Thread(target=worker, daemon=True).start()

    def comment(self):
        """Guide the council while it works. The next request carries the comment."""
        require(self.busy and self.running, "Comments go to a review that is running.")
        text = simpledialog.askstring(
            "Guide them", "Your comment goes with the next request and every one after it:", parent=self.w
        )
        if text and text.strip():
            P.add_note(self.running, text)
            self.record("Your comment goes with the next request   •   " + text.strip()[:200])

    def stop(self):
        if self.busy:
            self.cancel.set()
            self.status["text"] = "Stopping safely…"

    # ----- owner checkpoints -----
    def ask_owner(self, cp):
        """Called from the review thread. Blocks until the owner answers, the wait ends or Stop is pressed."""
        box = dict(event=threading.Event(), answer=None)
        self.events.put(("ask", (cp, box)))
        deadline = time.monotonic() + cp["wait"] * 60 if cp.get("wait") else None
        while not box["event"].wait(0.5):
            if self.cancel.is_set():
                box["event"].set()
                return None
            if deadline and time.monotonic() > deadline:
                box["answer"] = dict(choice=cp["recommended"], comment="", auto=True)
                box["event"].set()
                break
        return box["answer"]

    def checkpoint(self, cp, box):
        win = tk.Toplevel(self.w)
        win.title("Your review   /   " + APP)
        win.configure(bg=PAPER)
        win.geometry(f"860x{min(720,self.w.winfo_screenheight()-110)}")
        win.transient(self.w)
        label(win, cp["title"], 14, True, wraplength=800, justify="left").pack(
            fill="x", padx=17, pady=(14, 4)
        )
        label(win, cp["lead"], 10, True, GREEN, wraplength=800, justify="left").pack(fill="x", padx=17)
        if cp.get("wait"):
            label(
                win,
                f"If you do not answer within {cp['wait']} minutes, the recommended option is used and the review continues.",
                9,
                False,
                AMBER,
                wraplength=800,
                justify="left",
            ).pack(fill="x", padx=17, pady=(4, 0))
        r = panel(win)
        r.pack(side="bottom", fill="x", padx=17, pady=14)
        comment = field(win, 4)

        def answer(choice):
            text = read(comment)
            if choice == "revise" and not text:
                messagebox.showinfo("Revise", "Write what should change in the comments box.", parent=win)
                return
            files = [f["file"] for f in cp.get("files") or [] if f["fits"]]
            if files and choice != "revise":
                listing = "\n".join(files[:12]) + (f"\nand {len(files) - 12} more" if len(files) > 12 else "")
                if not messagebox.askyesno(
                    "Share these files",
                    "They ask to give every member these files in full:\n\n" + listing,
                    parent=win,
                ):
                    files = []
            if not box["event"].is_set():
                box["answer"] = dict(choice=choice, comment=text, files=files)
                box["event"].set()
            win.destroy()

        for choice, caption in reversed(cp["options"]):
            button(r, caption, lambda ch=choice: answer(ch), choice == cp["recommended"]).pack(
                side="right", padx=(8, 0)
            )
        comment.pack(side="bottom", fill="x", padx=17)
        label(
            win,
            "Your comments, answers to their questions or opinions (optional; required for a revision)",
            10,
            True,
        ).pack(side="bottom", fill="x", padx=17, pady=(8, 2))
        body = field(win, 12)
        body.pack(fill="both", expand=True, padx=17, pady=(8, 0))
        put(body, cp["summary"])
        body.configure(state="disabled")

        def later():
            if messagebox.askyesno(
                "Answer later",
                "Pause the review here? Use Resume on the results tab to answer later.",
                parent=win,
            ):
                box["event"].set()
                win.destroy()

        win.protocol("WM_DELETE_WINDOW", later)

        def watch():
            if not win.winfo_exists():
                return
            if box["event"].is_set():
                win.destroy()
                return
            win.after(800, watch)

        win.after(800, watch)
        self.dialogs.append(win)
        self.attention()
        comment.focus_set()

    def attention(self):
        try:
            self.w.deiconify()
            self.w.lift()
            self.w.bell()
            if sys.platform == "win32":
                import ctypes

                class FLASHWINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", ctypes.c_uint),
                        ("hwnd", ctypes.c_void_p),
                        ("dwFlags", ctypes.c_uint),
                        ("uCount", ctypes.c_uint),
                        ("dwTimeout", ctypes.c_uint),
                    ]

                info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), int(self.w.frame(), 16), 3 | 12, 5, 0)
                ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        except Exception:
            pass

    def poll(self):
        try:
            while True:
                event, body = self.events.get_nowait()
                if event == "line":
                    self.record(body)
                    if re.match(r"^Saved [0-9]{2}_", body):
                        self.bar["value"] = float(self.bar["value"]) + 1
                    if body.startswith(("Turn ", "Request ", "Your review")):
                        self.status["text"] = body[:70]
                elif event == "ask":
                    self.checkpoint(*body)
                else:
                    folder, err = body
                    self.busy = False
                    for b in self.active:
                        b["state"] = "normal"
                    self.launch["text"] = "Preview & run"
                    self.selector["state"] = "readonly"
                    self.halt["state"] = "disabled"
                    self.guide["state"] = "disabled"
                    if folder:
                        self.reload(folder)
                    if err:
                        self.record("\n" + err)
                        self.status["text"] = "Stopped   •   See the results panel"
                        if self.queue:
                            self.status["text"] += f"   •   queue paused, {len(self.queue)} waiting"
                    else:
                        self.status["text"] = "Review complete." if folder else "Account checks finished."
                    if folder:
                        self.attention()
                    if self.queue and not err:
                        nxt, rec = self.queue.pop(0)
                        self.start(nxt, rec)
                    self.queueui()
        except queue.Empty:
            pass
        finally:
            self.w.after(220, self.poll)

    def close(self):
        if self.busy:
            if messagebox.askyesno(
                "Review running", "Stop this review? The current request may still count."
            ):
                self.stop()
            return
        if self.discard():
            self.w.destroy()


if __name__ == "__main__":
    w = tk.Tk()
    try:
        app = Desk(w)
        w.mainloop()
    except Exception as ex:
        showerr(ex)
        raise
