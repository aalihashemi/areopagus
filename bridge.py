"""JSON bridge for the app page. The Claude desktop app starts this file, sends one JSON request per line on standard
input and reads one JSON message per line from standard output; window.py uses it for the page in a browser window. It
adds no review logic: every review runs through the same engine as the classic window, with the same checks, locks, records and limits. Peer mode only.

Request:  {"id": 1, "cmd": "hello", ...arguments}
Reply:    {"id": 1, "ok": true, "data": ...}  or  {"id": 1, "ok": false, "error": "..."}
Event:    {"event": "line" | "ask" | "closed" | "started" | "done" | "queue", ...}

The review stops safely when the app closes: finished replies are kept and Resume continues from there."""

import os, sys, json, re, subprocess, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import team as T
import peer as P
import scan, kinds
from team import clients, Stop, require

PROTOCOL = 9
RECENT = HERE / "recent_projects.json"
RUNFILE = re.compile(r"[A-Za-z0-9_]{1,80}\.(?:md|txt)")
READ_LIMIT = 6_000_000


def show(path):
    """Opens a file with the program this computer uses for it, which is the browser for a web page."""
    if os.name == "nt":
        os.startfile(str(path))
    else:
        program = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([program, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def is_profile(p):
    try:
        return set(T.load(p)) <= set(T.defaults()) and "brief" in T.load(p)
    except Exception:
        return False


def pick_dialog(kind, start):
    """Runs in its own short process, because a native dialog needs the main thread."""
    import tkinter as tk
    from tkinter import filedialog

    w = tk.Tk()
    w.withdraw()
    try:
        w.attributes("-topmost", True)
    except tk.TclError:
        pass
    start = start if start and Path(start).is_dir() else str(HERE.parent)
    if kind == "folder":
        got = filedialog.askdirectory(parent=w, title="Choose a project folder", initialdir=start)
        out = [got] if got else []
    else:
        types = [("Project text", " ".join("*" + s for s in sorted(T.ALLOWED))), ("All files", "*")]
        out = list(
            filedialog.askopenfilenames(parent=w, title="Add files", initialdir=start, filetypes=types)
        )
    w.destroy()
    sys.__stdout__.write(json.dumps(out) + "\n")
    sys.__stdout__.flush()


MOST_AT_ONCE = 3  # projects that may run side by side


class Bridge:
    def __init__(self, out):
        self.out = out
        self.write_lock = threading.Lock()
        self.state = threading.RLock()
        self.jobs = (
            {}
        )  # project folder -> dict(folder, cancel, redo, thread); one review at a time in each project
        self.searched = set()  # replies already searched for web pages
        self.most = 1  # an app page that can show several running projects raises this, see do_parallel
        self.queue = []
        self.pending = {}  # review folder -> dict(cp, event, answer)
        self.helper = None  # cancels a request for proposed stages
        self.closing = False

    # ---------- messages ----------
    def send(self, obj):
        line = json.dumps(obj, ensure_ascii=True) + "\n"
        with self.write_lock:
            try:
                self.out.write(line)
                self.out.flush()
            except (OSError, ValueError):
                self.closing = True

    def event(self, name, **k):
        self.send(dict(event=name) | k)

    def handle(self, line):
        rid = None
        try:
            q = json.loads(line)
            require(isinstance(q, dict), "Send one JSON object per line.")
            rid = q.pop("id", None)
            cmd = str(q.pop("cmd", ""))
            fn = getattr(self, "do_" + cmd, None) if re.fullmatch(r"[a-z_]{2,30}", cmd) else None
            require(fn, "Unknown command.")
            if cmd in (
                "pick",
                "accounts",
                "scan",
                "propose",
            ):  # these wait on a person, a client or a large folder
                threading.Thread(target=self.reply, args=(rid, fn, q), daemon=True).start()
            else:
                self.reply(rid, fn, q)
        except Exception as e:
            self.send(dict(id=rid, ok=False, error=str(e) or type(e).__name__))

    def reply(self, rid, fn, q):
        try:
            self.send(dict(id=rid, ok=True, data=fn(**q)))
        except TypeError as e:
            self.send(dict(id=rid, ok=False, error="Bad request: " + str(e)))
        except Exception as e:
            self.send(dict(id=rid, ok=False, error=str(e) or type(e).__name__))

    # ---------- paths ----------
    def root(self, root):
        require(isinstance(root, str) and root.strip(), "Choose a project folder.")
        try:
            return T.project(root).parent
        except OSError:
            raise Stop("That folder could not be opened: " + root)

    def folder(self, folder):
        p = Path(str(folder))
        require(p.is_absolute(), "Choose a saved review.")
        p = p.resolve(strict=True)
        require(
            p.parent.name == "Team_Reviews" and (p / "status.json").is_file(),
            "Choose a review saved in a project's Team_Reviews folder.",
        )
        return p

    def recent(self, add=None):
        try:
            items = [str(x) for x in json.loads(RECENT.read_text("utf8"))]
        except (OSError, ValueError, TypeError):
            items = []
        if add:
            items = [add] + [x for x in items if x != add]
            T.write(RECENT, json.dumps(items[:12], indent=2, ensure_ascii=False) + "\n")
        return [x for x in items[:12] if Path(x).is_dir()]

    def config(self, c):
        require(isinstance(c, dict), "The project settings are missing.")
        c = T.upgrade(T.defaults() | c)
        require(c["mode"] == T.PEER, "This app runs Peer reviews. Use the desktop window for the turn modes.")
        c["seed"] = ""
        c["members"] = T.name_members(c["members"])  # names and ids always follow the chosen models
        return c

    @staticmethod
    def home(folder):
        return folder.parent.parent

    def live(self, folder):
        job = self.jobs.get(self.home(folder))
        return bool(job and job["folder"] == folder)

    def elsewhere(self, folder, s):
        """It runs in another Areopagus window on this computer."""
        return s["status"] == "running" and not self.live(folder) and T.held(folder.parent)

    def full(self, root):
        """A new review of this project has to wait."""
        return root in self.jobs or len(self.jobs) >= self.most

    # ---------- settings and projects ----------
    def do_hello(self):
        return dict(
            protocol=PROTOCOL,
            engine=str(HERE),
            python=sys.version.split()[0],
            platform=sys.platform,
            defaults=T.defaults(),
            templates=T.TEMPLATES,
            kinds=kinds.load(),
            continuing=T.CONTINUE,
            companies=T.COMPANIES,
            max_members=T.MAX_MEMBERS,
            checkpoints=T.CHECKPOINTS,
            levels=T.QUALITY_LEVELS,
            choices=clients.CHOICES,
            efforts=clients.EFFORTS,
            models=clients.load_models(),
            types=sorted(T.ALLOWED),
            recent=self.recent(),
        )

    def do_pick(self, kind="folder", start=""):
        require(kind in ("folder", "files"), "Unknown dialog.")
        own = Path(sys.executable)  # the window runs without a console; the dialog has to answer in text
        own = own.with_name("python.exe") if own.name.lower() == "pythonw.exe" else own
        run = subprocess.run(
            [
                str(own),
                "-I",
                "-B",
                "-X",
                "utf8",
                str(HERE / "bridge.py"),
                "--pick",
                kind,
                str(start or ""),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            return json.loads(run.stdout.decode("utf8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise Stop("The file dialog could not be opened. Paste the path instead.")

    def do_open(self, root):
        root = self.root(root)
        self.recent(str(root))
        return dict(
            root=str(root), name=root.name, runs=self.do_runs(str(root)), profiles=self.profiles(root)
        )

    def do_scan(self, root):
        """What a council would continue from. Reads this project on this computer only."""
        root = self.root(root)
        self.recent(str(root))
        return scan.report(root)

    def do_continue(self, root, files, goal="", folder=True):
        return dict(config=scan.settings(self.root(root), files, goal, folder))

    def profiles(self, root):
        store = root / "Team_Reviews"
        return [p.name for p in sorted(store.glob("*.json")) if is_profile(p)] if store.is_dir() else []

    def do_runs(self, root):
        store = T.project(self.root(root))
        out = []
        if not store.is_dir():
            return out
        for f in sorted(store.glob("*/status.json"), key=lambda x: x.stat().st_mtime_ns, reverse=True):
            try:
                if f.parent.resolve().parent != store:
                    continue
                s = T.load(f)
                peer = P.is_peer(s)
                done, planned = P.progress(s) if peer else (len(s["results"]), len(s["order"]))
                out.append(
                    dict(
                        folder=str(f.parent),
                        name=f.parent.name,
                        title=s["settings"]["title"],
                        status=s["status"],
                        done=done,
                        planned=planned,
                        peer=peer,
                        created=s.get("created"),
                        live=self.live(f.parent),
                        queued=any(x == f.parent for x in self.queue),
                        elsewhere=self.elsewhere(f.parent, s),
                    )
                )
            except Exception:
                continue
        return out

    def do_profile(self, root, name):
        root = self.root(root)
        require(re.fullmatch(r"[^\\/:*?\"<>|]{1,120}\.json", str(name)), "Choose a saved profile.")
        c = T.upgrade(T.load(root / "Team_Reviews" / name))
        turned = c["mode"] != T.PEER
        if turned:
            c = self.as_peer(c)
        return dict(config=self.with_members(c), converted=turned)

    @staticmethod
    def as_peer(c):
        """A turn-mode setup keeps its task and files; its fixed roles do not apply here."""
        return c | dict(mode=T.PEER, seed="") | {a: "" for a in T.AGENTS if c[a] == T.V1_ROLES[a]}

    @staticmethod
    def with_members(c):
        """Setups from before councils had Claude and Codex, both drafting. Show them as members."""
        return c | dict(members=T.name_members(T.council(c)), claude="", codex="")

    def do_save_profile(self, root, config, name=""):
        root = self.root(root)
        c = self.config(config)
        P.prepare(root, c)
        store = T.project(root)
        base = (
            re.sub(r"[^\w-]+", "_", str(name or c["title"]).removesuffix(".json")).strip("_")[:55]
            or "Project"
        )
        p = store / (base + ".json")
        require(not p.exists() or is_profile(p), "Choose another name. That file is not a profile.")
        store.mkdir(exist_ok=True)
        T.save(p, c)
        return p.name

    def do_add_files(self, root, files):
        root = self.root(root)
        good, bad = [], []
        for f in files:
            try:
                p = Path(str(f))
                p = (p if p.is_absolute() else root / p).resolve(strict=True)
                require(p.is_relative_to(root), "it is outside the project folder")
                rel = p.relative_to(root).as_posix()
                good.append(dict(file=rel, chars=len(T.source(root, rel))))
            except OSError:
                bad.append(f"{Path(str(f)).name}: file not found")
            except Exception as e:
                bad.append(f"{Path(str(f)).name}: {e}")
        return dict(files=good, errors=bad)

    # ---------- your own kinds of work ----------
    def do_kinds(self, save=None, remove=""):
        name = ""
        if save is not None:
            require(isinstance(save, dict), "The kind of work is missing.")
            name = kinds.save(*(str(save.get(k) or "") for k in ("name", "stages", "criteria")))
        if remove:
            kinds.remove(str(remove))
        return dict(kinds=kinds.read(), name=name)

    def do_propose(self, name, about, member):
        """Ask one member for stages and criteria. It gets the typed words only and can run beside a review."""
        require(isinstance(member, dict), "Choose a council member.")
        with self.state:
            require(not self.helper, "Stages are already being proposed.")
            cancel = self.helper = threading.Event()
        try:
            return kinds.propose(name, about, member, cancel)
        finally:
            with self.state:
                self.helper = None

    def do_propose_stop(self):
        with self.state:
            if self.helper:
                self.helper.set()
        return True

    def do_models(self, save=None):
        if save is not None:
            require(isinstance(save, dict), "The model settings are missing.")
            clients.save_models(save)
        return clients.load_models()

    def do_accounts(self, config=None):
        lines = []
        c = self.config(config) if config else T.defaults()
        clients.check_council(clients.member_settings(T.council(c)), lines.append)
        if clients.managed_offline():
            lines.append("Network disabled in this environment.")
        return lines

    # ---------- previews: nothing is sent until the app returns the token of what it showed ----------
    def do_estimate(self, config):
        c = self.config(config)
        P.validate(c | dict(brief=c["brief"].strip() or "-", title=c["title"].strip() or "-"))
        lo, hi = P.estimate(c)
        return dict(
            lo=lo,
            hi=hi,
            stages=P.parse_stages(c["stages"]),
            council=T.council_line(T.council(c)),
            members=self.people(c),
        )

    def warnings(self, root, c):
        out = P.recipients(c)
        if c["folder"]:
            out.append(
                f"Folder access is on: the Claude and Codex members can read any file in {root}. Codex reads it with shell commands inside its "
                "read-only sandbox. Keep secrets and unfiled material you do not want to send out of this folder."
            )
        if c["web"]:
            out.append(
                "Web access is on: members may search and open public pages. Search words and addresses go to other services, and a page "
                "can try to mislead a member. Leave it off for unpublished work unless they need public sources."
            )
        if c["checkpoints"] != "Off":
            out.append(
                "The review pauses for you at checkpoints"
                + (
                    f" and continues with the recommended option after {c['wait']} minutes."
                    if c["wait"]
                    else "."
                )
            )
        return out

    def content(self, c, text):
        parts = [
            "PROJECT\n" + c["title"],
            "TASK\n" + c["brief"].strip(),
            "QUALITY CRITERIA\n" + (c["criteria"].strip() or "(none given)"),
            "STAGES\n" + c["stages"].strip(),
        ]
        parts += [
            f"EXTRA FOCUS FOR {m['name'].upper()}\n{m['focus'].strip()}"
            for m in T.council(c)
            if m["focus"].strip()
        ]
        return "\n\n".join(parts + ["SOURCES\n" + (text or "(brief only)")])

    def shown(self, root, c, text, token, done=0, own=()):
        lo, hi = P.estimate(c)
        extra = []
        if own:
            blind = [m["name"] for m in T.council(c) if not P.access_of(c, m)[0]]
            extra.append(
                "Too long to send as text with the rest: "
                + ", ".join(rel for rel, _ in own)
                + ". The Claude and Codex members open them themselves and must report reading them."
                + (f" {T.listed(blind)} cannot open files and will not see these." if blind else "")
            )
        return dict(
            lo=lo,
            hi=hi,
            budget=c["budget"],
            level=P.level(c),
            done=done,
            stages=P.parse_stages(c["stages"]),
            warnings=extra + self.warnings(root, c),
            content=self.content(c, text),
            chars=len(text),
            council=self.people(c, clients.member_settings(T.council(c))),
            web=c["web"],
            folder=c["folder"],
            busy=self.full(Path(root)),
            token=token,
        )

    @staticmethod
    def people(c, settings=None):
        """The members as the app shows them."""
        members = T.council(c)
        short = T.short_names(members)
        return [
            dict(id=m["id"], name=m["name"], short=short[m["id"]], provider=m["provider"], role=m["role"])
            | (settings[m["id"]] if settings else {})
            for m in members
        ]

    @staticmethod
    def token(c, text):
        return T.digest(T.signature(c) + T.digest(text))

    def do_preview(self, root, config):
        root = self.root(root)
        c = self.config(config)
        _, text, own = P.prepare_all(root, c)
        out = self.shown(root, c, text, self.token(c, text), own=own)
        with self.state:
            ahead = [j["folder"] for j in self.jobs.values()] + self.queue
        if any(self.home(f) != root for f in ahead):
            out["warnings"].append(
                "Another project is running or waiting too. They share the limits of your plans, so each may have to wait for a limit sooner."
            )
        if any(self.home(f) == root for f in ahead):
            out["warnings"].insert(
                0,
                "Another round of this project is still running or queued. This one waits for it, but uses the files as they are "
                "now: the other round's result and handover are not included. To build on them, start this round after it ends.",
            )
        return out

    def do_start(self, root, config, token):
        root = self.root(root)
        c = self.config(config)
        _, text = P.prepare(root, c)
        require(token == self.token(c, text), "The task or materials changed. Preview again.")
        store = T.project(root)
        store.mkdir(exist_ok=True)
        folder = P.newrun(store, c)
        s, snap = P.readrun(folder)
        require(snap == text, "Materials changed. Preview again.")
        self.recent(str(root))
        return self.submit(folder)

    def do_resume_preview(self, folder):
        folder = self.folder(folder)
        s, text = self.unfinished(folder)
        out = self.shown(folder.parent.parent, s["settings"], text, T.signature(s), P.progress(s)[0])
        used, limit = out["done"], s["settings"]["budget"] + s.get("extra", 0)
        return out | dict(
            budget=limit, need_more=used >= limit, reason=s.get("reason") or "", can_save=not s.get("saver")
        )

    def do_resume(self, folder, token, more=0, saver=False):
        folder = self.folder(folder)
        s, _ = self.unfinished(folder)
        require(token == T.signature(s), "The review changed since the preview. Open it again.")
        if more:
            P.allow_more(folder, more)
        if saver:
            P.start_saving(folder)
        return self.submit(folder)

    def unfinished(self, folder):
        require(P.is_peer(T.load(folder / "status.json")), "Resume turn-mode reviews in the desktop window.")
        s, text = P.readrun(folder)
        require(
            s["status"] != "complete", "This review is complete. Use Follow up to continue from its result."
        )
        require(not self.live(folder), "This review is already running.")
        require(not self.elsewhere(folder, s), "This review is running in another Areopagus window.")
        require(folder not in self.queue, "This review is already in the queue.")
        return s, text

    def do_followup(self, folder):
        folder = self.folder(folder)
        root = folder.parent.parent
        raw = T.load(folder / "status.json")
        if P.is_peer(raw):
            s, _ = P.readrun(folder)
            last = "Final.md"
            more = [folder / P.SAID]
        else:
            more = []
            s, _, _ = T.readrun(folder)
            last = s["results"][-1]["file"] if s["results"] else "Recommendation.md"
        require(s["status"] == "complete", "Resume this review to finish it first.")
        paths = [folder / "Materials.md", folder / last, *more]
        c = T.upgrade(s["settings"]) | dict(
            mode=T.PEER,
            seed="",
            title=s["settings"]["title"] + " follow-up",
            brief="",
            files=[
                p.relative_to(root).as_posix() for p in paths if p.is_file() and p.read_text("utf8").strip()
            ],
            web=False,
        )
        if not P.is_peer(raw):
            c |= {a: "" for a in T.AGENTS if c[a] == T.V1_ROLES[a]}
        return dict(root=str(root), config=self.with_members(c))

    # ---------- running ----------
    def do_parallel(self, on=True):
        """Projects may run side by side. Only a page that can show several running reviews asks for this."""
        with self.state:
            self.most = MOST_AT_ONCE if on else 1
            boxes = list(self.pending.values())
        if self.jobs or self.queue:  # the page was reloaded while something runs
            self.queued()
            for box in boxes:
                self.event("ask", **self.asking(box, box["end"]))
        return self.most

    def submit(self, folder):
        with self.state:
            if self.full(self.home(folder)):
                self.queue.append(folder)
                self.queued()
                return dict(folder=str(folder), queued=True)
            self.begin(folder)
            self.queued()
            return dict(folder=str(folder), queued=False)

    def running(self):
        out = []
        for root, job in self.jobs.items():
            out.append(
                dict(
                    folder=str(job["folder"]),
                    root=str(root),
                    project=root.name,
                    title=job["title"],
                    asks=job["folder"] in self.pending,
                )
            )
        return out

    def queued(self):
        self.event(
            "queue", waiting=[str(x) for x in self.queue], busy=bool(self.jobs), running=self.running()
        )

    def advance(self, skip=None):
        """Start what is waiting, in order, where its project is free. Returns whether anything started."""
        started = False
        for folder in list(self.queue):
            root = self.home(folder)
            if self.closing or root == skip or self.full(root):
                continue
            self.queue.remove(folder)
            self.begin(folder)
            started = True
        return started

    def begin(self, folder):
        cancel, redo = threading.Event(), threading.Event()
        raw = T.load(folder / "status.json")
        job = dict(folder=folder, cancel=cancel, redo=redo, title=raw["settings"]["title"])
        self.jobs[self.home(folder)] = job
        job["thread"] = threading.Thread(
            target=self.work, args=(folder, cancel, redo, T.signature(raw)), daemon=True
        )
        job["thread"].start()

    def work(self, folder, cancel, redo, expected):
        self.event("started", folder=str(folder))
        err, waiting = None, False
        try:
            P.run(
                folder,
                lambda m: self.event("line", folder=str(folder), text=str(m)),
                cancel,
                ask=lambda cp: self.ask(cp, cancel),
                expected=expected,
                redo=redo,
            )
        except P.Waiting as e:
            err, waiting = str(e), True
        except Exception as e:
            err = str(e) or type(e).__name__
        with self.state:
            root = self.home(folder)
            self.jobs.pop(root, None)
            self.event("done", folder=str(folder), error=err, waiting=waiting)
            # after a stop, the next round of the same project waits until the owner has looked
            self.advance(skip=root if err else None)
            self.queued()

    def ask(self, cp, cancel):
        """Blocks the review until the owner answers, the wait ends or the review is stopped."""
        end = time.time() + cp["wait"] * 60 if cp.get("wait") else None
        box = dict(cp=cp, event=threading.Event(), answer=None, end=end)
        folder = Path(cp["folder"])
        with self.state:
            self.pending[folder] = box
            self.queued()
        self.event("ask", **self.asking(box, end))
        while not box["event"].wait(0.3):
            if cancel.is_set():
                break
            if end and time.time() > end:
                box["answer"] = dict(choice=cp["recommended"], comment="", auto=True)
                break
        with self.state:
            self.pending.pop(folder, None)
            self.queued()
        self.event("closed", key=cp["key"], folder=cp["folder"])
        return box["answer"]

    @staticmethod
    def asking(box, end):
        cp = box["cp"]
        return {
            k: cp[k] for k in ("key", "folder", "title", "lead", "summary", "recommended", "wait")
        } | dict(
            options=[list(o) for o in cp["options"]],
            questions=cp.get("questions") or [],
            files=cp.get("files") or [],
            until=end,
        )

    def do_note(self, folder, text, restart=False):
        """The owner's comment to a review that is not finished. The next request carries it; restart ends the running
        request and asks it again with the comment."""
        folder = self.folder(folder)
        notes = P.add_note(folder, text)
        P.keep_draft(folder, "guide", None)
        restarted = False
        with self.state:
            if restart and self.live(folder) and folder not in self.pending:
                self.jobs[self.home(folder)]["redo"].set()
                restarted = True
        return dict(notes=notes, restarted=restarted)

    def do_draft(self, folder, key, value=None):
        """Keeps what the owner is typing until it is sent."""
        P.keep_draft(self.folder(folder), key, value)
        return True

    def do_notes(self, root):
        """What the owner told the council in every review of this project, newest review first."""
        out = []
        for row in self.do_runs(root):
            if row["peer"]:
                folder = Path(row["folder"])
                notes = P.said(folder, P.readrun(folder)[0])
                if notes:
                    out.append(
                        dict(folder=row["folder"], title=row["title"], created=row["created"], said=notes)
                    )
        return out

    def do_answer(self, key, choice="", comment="", files=(), folder=""):
        with self.state:
            open_ones = [
                b
                for f, b in self.pending.items()
                if b["cp"]["key"] == key and (not folder or f == Path(folder))
            ]
            require(len(open_ones) == 1, "That question is no longer open.")
            box = open_ones[0]
            if choice:
                require(choice in [o[0] for o in box["cp"]["options"]], "Unknown answer.")
                comment = str(comment or "").strip()
                require(choice != "revise" or comment, "Write what should change first.")
                box["answer"] = dict(choice=choice, comment=comment, files=[str(f) for f in files])
                P.keep_draft(next(f for f, b in self.pending.items() if b is box), key, None)
            box["event"].set()  # without a choice the review pauses here
        return True

    def do_stop(self, folder=""):
        with self.state:
            jobs = [j for j in self.jobs.values() if not folder or j["folder"] == Path(folder)]
            require(jobs, "Nothing is running.")
            require(len(jobs) == 1, "Choose which review to stop.")
            jobs[0]["cancel"].set()
        return True

    def do_queue(self, run=False, remove=""):
        with self.state:
            if remove:
                self.queue = [x for x in self.queue if str(x) != remove]
            if run:
                require(self.queue, "Nothing is waiting in the queue.")
                require(self.advance(), "It starts when the running review of that project ends.")
            self.queued()
            return dict(waiting=[str(x) for x in self.queue], busy=bool(self.jobs), running=self.running())

    # ---------- results ----------
    def do_run(self, folder):
        folder = self.folder(folder)
        raw = T.load(folder / "status.json")
        return self.peer_info(folder) if P.is_peer(raw) else self.turn_info(folder)

    def do_setup(self, folder):
        """The setup a review runs with. It never changes; the app shows it, or copies it for the next round."""
        folder = self.folder(folder)
        raw = T.load(folder / "status.json")
        peer = P.is_peer(raw)
        s = P.readrun(folder)[0] if peer else T.readrun(folder)[0]
        c = T.upgrade(s["settings"])
        next_one = c if peer else self.as_peer(c)
        members = self.people(c, clients.member_settings(T.council(c)))
        for m in members:  # effort is a setting of this computer; a saved reply says what was really used
            used = [str(r.get("model") or "") for r in s["results"] if r["name"] == m["id"]]
            got = re.search(r", effort (\w+)$", used[-1]) if used else None
            m["effort"] = got.group(1) if got else ("" if used else m["effort"])
            m["focus"] = next(x["focus"] for x in T.council(c) if x["id"] == m["id"])
        return dict(
            root=str(folder.parent.parent),
            peer=peer,
            mode=c["mode"],
            level=P.level(c),
            settings=c | dict(budget=c["budget"] + s.get("extra", 0)),
            stages=P.parse_stages(c["stages"]) if peer else [],
            members=members,
            config=self.with_members(next_one),
        )

    def files(self, folder):
        order = [
            "Final.md",
            "Handover.md",
            "Recommendation.md",
            "Brief.md",
            "All_Stages.md",
            "Decisions.md",
            "Open_Questions.md",
        ]
        have = [n for n in order if (folder / n).is_file()]
        return have + sorted(p.name for p in folder.glob("Stage_*_Result.md"))

    def base_info(self, folder, s, done, planned):
        c = s["settings"]
        return dict(
            folder=str(folder),
            name=folder.name,
            root=str(folder.parent.parent),
            title=c["title"],
            brief=c["brief"],
            status=s["status"],
            reason=s.get("reason") or "",
            created=s.get("created"),
            finished=s.get("finished"),
            live=self.live(folder),
            queued=folder in self.queue,
            elsewhere=self.elsewhere(folder, s),
            pause=s.get("pause") if self.live(folder) else None,
            done=done,
            planned=planned,
            files=self.files(folder),
        )

    def peer_info(self, folder):
        s, _ = P.readrun(folder)
        c = s["settings"]
        stages = P.parse_stages(c["stages"])
        done, planned = P.progress(s)
        eng = P.Run(folder, lambda m: None, threading.Event(), None)
        busy = s["attempts"][-1] if s["attempts"] and not s["attempts"][-1].get("done") else None
        info = self.base_info(folder, s, done, planned)
        return info | dict(
            peer=True,
            level=P.level(c),
            stages=stages,
            council=self.people(c),
            lead=[eng.lead(k) for k in range(len(stages))],
            budget=c["budget"] + s.get("extra", 0),
            checkpoints=c["checkpoints"],
            current=(
                dict(key=s["current"], name=busy["name"], started=busy["started"])
                if s.get("current") and busy and busy["key"] == s["current"]
                else None
            ),
            ended_after=s.get("ended_after"),
            briefing=bool(c.get("briefing")),
            folder_access=c["folder"],
            notes=[
                x
                | dict(used=next((i + 1 for i, r in enumerate(s["results"]) if r.get("notes", 0) > j), None))
                for j, x in enumerate(P.owner_notes(folder))
            ],
            replies=[
                dict(
                    key=r["key"],
                    name=r["name"],
                    file=r["file"],
                    label=P.label(r["key"], stages),
                    model=r.get("model") or "",
                    tokens_in=(r.get("usage") or {}).get("input_tokens"),
                    tokens_out=(r.get("usage") or {}).get("output_tokens"),
                )
                for r in s["results"]
            ],
            owner={
                k: dict(choice=v["choice"], comment=v["comment"], auto=v["auto"])
                for k, v in s["owner"].items()
            },
            votes=self.votes(eng),
            said=P.said(folder, s),
            pages=self.pages(folder, s),
            drafts=P.drafts(folder),
        )

    def votes(self, eng):
        """Each reviewer's blind order, with versions named again now that the reviews are saved."""
        out = []
        for k, st in enumerate(eng.stages):
            if st["quick"]:
                continue
            letters = eng.letters(k)
            for n in eng.seats:
                r = eng.done.get(f"s{k+1}.review.{n}")
                if r:
                    order, fixes = P.ranking_of((eng.folder / r["file"]).read_text("utf8"), list(letters))
                    out.append(
                        dict(
                            stage=k,
                            by=n,
                            order=[letters[x] for x in order],
                            fixes={letters[x]: f for x, f in fixes.items()},
                        )
                    )
        return out

    def turn_info(self, folder):
        s, h, _ = T.readrun(folder)
        info = self.base_info(folder, s, len(h), len(s["order"]))
        return info | dict(
            peer=False,
            council=self.people({}),
            stages=[],
            votes=[],
            owner={},
            current=None,
            replies=[
                dict(
                    key=f"t{i+1}",
                    name=r["name"],
                    file=r["file"],
                    label=f"Turn {i+1}",
                    model=r.get("model") or "",
                    tokens_in=(r.get("usage") or {}).get("input_tokens"),
                    tokens_out=(r.get("usage") or {}).get("output_tokens"),
                )
                for i, r in enumerate(s["results"])
            ],
        )

    def do_file(self, folder, name):
        folder = self.folder(folder)
        require(RUNFILE.fullmatch(str(name)), "Choose a file of this review.")
        p = (folder / name).resolve(strict=True)
        require(p.parent == folder and p.stat().st_size < READ_LIMIT, "Open this file from its folder.")
        return p.read_text("utf8")

    def pages(self, folder, s):
        """The web pages in this review's replies, newest first. Replies of older versions are searched once."""
        for r in s["results"]:
            if (folder, r["file"]) not in self.searched and (folder / r["file"]).is_file():
                self.searched.add((folder, r["file"]))
                P.keep_pages(folder, r["file"])
        return [{k: x[k] for k in ("file", "title")} for x in reversed(P.page_files(folder))]

    def do_page(self, folder, file="", code=""):
        """Opens a kept page in the browser: by its name, or by the code shown in the app."""
        folder = self.folder(folder)
        self.pages(folder, P.readrun(folder)[0])
        same = P.same_page(code) if code else ""
        x = next(
            (x for x in P.page_files(folder) if (x["same"] == same if same else x["file"] == file)), None
        )
        require(x, "This page was not found among the review's replies.")
        path = folder / P.PAGES / x["file"]
        show(path)
        return dict(file=x["file"], path=str(path))

    # ---------- life cycle ----------
    def shutdown(self):
        self.closing = True
        with self.state:
            jobs = list(self.jobs.values())
            for job in jobs:
                job["cancel"].set()
            if self.helper:
                self.helper.set()
        end = time.time() + 20
        for job in jobs:
            job["thread"].join(max(0.1, end - time.time()))
        end = time.time() + 5
        while self.helper and time.time() < end:  # let it close the client it started
            time.sleep(0.1)


def serve(source, out):
    b = Bridge(out)
    try:
        for line in source:
            if line.strip():
                b.handle(line)
            if b.closing:
                break
    finally:
        b.shutdown()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--pick":
        pick_dialog(sys.argv[2], sys.argv[3])
    else:
        out = sys.stdout
        sys.stdout = sys.stderr  # nothing else may write into the message stream
        serve(sys.stdin, out)
