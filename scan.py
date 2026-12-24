"""Finds where a project was left, so a council can continue it: handovers and status notes, the latest version of
each document, and earlier council results. Everything here runs on this computer from file names, dates and the
first lines of text files. No model is asked and nothing is changed."""

from __future__ import annotations
import os, re, datetime
from pathlib import Path
import team as T
import peer as P
from team import require

MAX_ENTRIES = 20_000
MAX_DEPTH = 10
SUGGEST_CHARS = 500_000  # what the suggestion fills; members open themselves what does not fit in a request
RECENT_DAYS = 21  # latest work: changed this close to the project's last change
HANDOVER_DAYS = 60

# Folders that never hold the project's own work.
SKIP = set(
    "node_modules __pycache__ venv env site-packages dist build target bin obj out vendor bower_components "
    "client_state team_reviews".split()
)
OLD = re.compile(
    r"(?i)(?:^|[^a-z])(?:archived?|old|backups?|superseded|obsolete|deprecated|previous|trash|to[ _-]?delete|unused)(?:$|[^a-z])"
)
DATE = re.compile(r"(?<!\d)(20\d\d)[-_. ]?(0[1-9]|1[0-2])[-_. ]?(0[1-9]|[12]\d|3[01])(?!\d)")
# Names people and agents give to notes that say where things stand, strongest first.
HANDOVER = re.compile(
    r"hand[ _-]?(?:over|off)|start[ _-]?here|resume[ _-]?here|next[ _-]?(?:steps?|session|actions?)|current[ _-]?(?:state|status)|(?:^|[^a-z])status(?:$|[^a-z])|session[ _-]?(?:notes?|summary|log)"
)
RECORD = re.compile(
    r"decisions?|open[ _-]?(?:questions|issues|items|points)|to[ _-]?do(?:$|[^a-z])|progress|change[ _-]?log|changes|road[ _-]?map|summary|review|findings|(?:^|[^a-z])plan(?:$|[^a-z])|readme|(?:^|[^a-z])notes?(?:$|[^a-z])|^agents$|^claude$"
)
OPENING = re.compile(
    r"(?im)^\W*(?:.{0,60}\b)?(?:hand[ -]?(?:over|off)|next steps?|current (?:state|status)|where (?:we|things|it) (?:are|stands?|left)|remaining work|open items|status as of)\b"
)
DOCS = set(".md .txt .rst .docx .tex".split())
CODE = set(".py .js .ts .mjs .sh .cmd .bat .ps1 .c .cpp .h .java .rs .go .m .ino".split())
DATA = set(".csv .tsv .json .yaml .yml .xml".split())
GENERIC = set("readme index main notes license init package config settings requirements".split())
SPACE = re.compile(r"[\s_.\-]+")
# Words that mark a version of a file rather than a different file.
VERSION = re.compile(
    r"\b(?:(?:v|ver|version|rev|revision|draft)\s?\d+(?:\s\d+)*[a-z]?|(?:rev|revision|version)\s?[a-z]|copy(?:\s\d+)?|draft|final|clean|new|latest|updated|edited|merged|corrected)\b|\(\d+\)"
)


def family(rel):
    """Files that are versions of each other share this name."""
    p = Path(rel)
    s = SPACE.sub(" ", DATE.sub(" ", p.stem.lower())).strip()
    s = SPACE.sub(" ", VERSION.sub(" ", s)).strip() or s
    s = re.sub(r"\bhand (?:over|off)\b|\bhandoff\b", "handover", s)
    if s in GENERIC:  # a README in another folder is another file, not an older version
        s = family(p.parent) + "/" + s if len(p.parts) > 1 else s
    return s


def is_old(rel):
    return any(OLD.search(x) for x in Path(rel).parts)


def walk(root):
    """Every file of the project with its date and size. Links, hidden files, tool folders and files named like a
    password or key are left out, so not even their names are shared."""
    out, stack, seen, cut = [], [(root, 0)], 0, False
    while stack:
        here, depth = stack.pop()
        try:
            entries = sorted(os.scandir(here), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            seen += 1
            if seen > MAX_ENTRIES:
                return out, True
            name = e.name
            if name.startswith((".", "~$", "tmp-")) or e.is_symlink():
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    p = Path(e.path)
                    if name.lower() in SKIP or p.resolve() != p:  # resolve: Windows junctions lead elsewhere
                        continue
                    if depth < MAX_DEPTH:
                        stack.append((p, depth + 1))
                    else:
                        cut = True
                elif e.is_file(follow_symlinks=False) and not T.SECRET_NAME.search(name):
                    st = e.stat(follow_symlinks=False)
                    rel = Path(e.path).relative_to(root).as_posix()
                    out.append(dict(file=rel, time=when(rel, st.st_mtime), size=st.st_size))
            except OSError:
                continue
    return out, cut


def when(rel, mtime):
    """The file's date, or the date in its name or folder if that is later (copying can keep an old file date)."""
    best = mtime
    for y, m, d in DATE.findall(rel):
        try:
            named = datetime.datetime(int(y), int(m), int(d)).timestamp()
        except ValueError:
            continue
        if best < named <= datetime.datetime.now().timestamp():
            best = named
    return best


def iso(t):
    return datetime.datetime.fromtimestamp(t).astimezone().isoformat(timespec="minutes")


def readable(rel):
    p = Path(rel)
    return p.suffix.lower() in T.ALLOWED and not T.SECRET_NAME.search(p.name)


def text_of(root, item):
    """The file's text, or None with the reason in item["note"]."""
    try:
        return T.source(root, item["file"])
    except Exception as e:
        item["note"] = str(e) or type(e).__name__
        return None


def council(root):
    """Earlier reviews of this project, newest first: finished ones with their result files, and unfinished ones."""
    store = T.project(root)
    done, open_ = [], []
    if not store.is_dir():
        return done, open_
    for f in store.glob("*/status.json"):
        try:
            if f.parent.resolve().parent != store:
                continue
            s = T.load(f)
            peer = P.is_peer(s)
            row = dict(
                folder=str(f.parent),
                name=f.parent.name,
                title=s["settings"]["title"],
                time=f.stat().st_mtime,
                peer=peer,
                status=s["status"],
            )
            if s["status"] == "complete":
                have = lambda n: (f.parent / n).is_file()
                names = (
                    "Handover.md",
                    "Final.md",
                    "Open_Questions.md",
                    P.SAID,
                    "Decisions.md",
                    "Recommendation.md",
                )
                row["files"] = [f"Team_Reviews/{f.parent.name}/{n}" for n in names if have(n)]
                done.append(row)
            else:
                open_.append(row)
        except Exception:
            continue
    key = lambda r: -r["time"]
    return sorted(done, key=key), sorted(open_, key=key)


def same_document(a, b):
    p, q = Path(a["file"]), Path(b["file"])
    return p.with_suffix("") == q.with_suffix("") and abs(a["time"] - b["time"]) < 3600


def scan(root):
    root = T.project(root).parent
    files, cut = walk(root)
    done, unfinished = council(root)
    text = [f for f in files if readable(f["file"])]
    others = [f for f in files if not readable(f["file"])]
    alive = [f for f in files if not is_old(f["file"])] or files  # a moved or archived copy is not new work
    last = max((f["time"] for f in alive), default=0)
    code_share = sum(Path(f["file"]).suffix.lower() not in DOCS | DATA for f in text) / max(1, len(text))

    # newest file of each family is current; the rest are older versions
    groups = {}
    for f in text:
        f["old"] = is_old(f["file"])
        kind = "doc" if Path(f["file"]).suffix.lower() in DOCS else Path(f["file"]).suffix.lower()
        groups.setdefault((family(f["file"]), kind), []).append(f)
    for fam in groups.values():
        fam.sort(key=lambda f: (f["old"], -f["time"], f["file"]))
        newest = fam[0]
        if (
            Path(newest["file"]).suffix.lower() == ".docx"
        ):  # its plain text twin, saved together, reads better
            twins = [f for f in fam if same_document(f, newest) and not f["old"]]
            newest = next((f for f in twins if Path(f["file"]).suffix.lower() != ".docx"), newest)
            fam.sort(key=lambda f: f is not newest)
        for f in fam[1:]:
            f["old"] = True
            f["newer"] = newest["file"]
            # the same document saved in two formats at the same time: the plain text one is enough
            if same_document(f, newest):
                f["note"] = "The same document as " + Path(newest["file"]).name
    current = sorted((f for f in text if not f["old"]), key=lambda f: -f["time"])

    # in a project of documents, a folder with scripts in it holds a tool, and its texts describe that tool
    tools = {
        str(Path(f["file"]).parent)
        for f in files
        if Path(f["file"]).suffix.lower() in CODE and len(Path(f["file"]).parts) > 1
    }
    for f in current:
        f["tool"] = code_share <= 0.5 and any(str(x) in tools for x in Path(f["file"]).parents)

    def rank(f):
        """3 handover, 2 record of decisions or status, 0 other work."""
        if Path(f["file"]).suffix.lower() not in DOCS or f["tool"]:
            return 0
        stem = Path(f["file"]).stem.lower()
        if HANDOVER.search(stem):
            return 3
        return 2 if RECORD.search(stem) else 0

    days = lambda f: (last - f["time"]) / 86400
    for f in current:
        f["rank"] = rank(f)
    # a handover can have any name, so look at how the recent documents begin
    for f in [
        f
        for f in current
        if Path(f["file"]).suffix.lower() in DOCS
        and not f["tool"]
        and f["rank"] < 3
        and days(f) <= HANDOVER_DAYS
    ][:40]:
        if f["size"] > 400_000:
            continue
        body = text_of(root, f)
        if body and OPENING.search("\n".join(body[:700].splitlines()[:6])):
            f["rank"] = 3
    # files that a recent handover names are the ones the next session needs
    named = ""
    for f in sorted((f for f in current if f["rank"] == 3), key=lambda f: -f["time"])[:4]:
        named += (text_of(root, f) or "").lower() + "\n"
    for f in current:
        p = Path(f["file"])
        f["named"] = p.name.lower() in named or (len(p.stem) > 8 and p.stem.lower() in named)

    handovers = sorted((f for f in current if f["rank"] >= 2), key=lambda f: (-f["rank"], -f["time"]))
    work = [f for f in current if f["rank"] < 2]
    weight = lambda f: (
        2 if f["tool"] else 0 if Path(f["file"]).suffix.lower() in DOCS else 1 if code_share > 0.5 else 2
    )
    work.sort(key=lambda f: (weight(f), -f["time"]))

    total = 0

    def suggest(f, limit, why):
        """Tick a file if it can be read and still fits."""
        nonlocal total
        f["why"] = why
        body = text_of(root, f)
        if body is None:
            return False
        f["chars"] = len(body)
        if f["chars"] > limit or total + f["chars"] > SUGGEST_CHARS:
            f["note"] = "Long, so not in the suggestion"
            return False
        f["tick"] = True
        total += f["chars"]
        return True

    results = []
    for i, r in enumerate(done[:5]):
        for rel in r["files"]:
            p = root / rel
            f = dict(file=rel, time=p.stat().st_mtime, size=p.stat().st_size, title=r["title"])
            results.append(f)
            name = Path(rel).name
            f["why"] = (
                {
                    "Handover.md": "Handover from",
                    "Final.md": "Result of",
                    "Recommendation.md": "Result of",
                    "Open_Questions.md": "Open questions from",
                    P.SAID: "Your notes in",
                }.get(name, "Decisions in")
                + " “"
                + r["title"]
                + "”"
            )
            if i == 0 and name != "Decisions.md":
                suggest(f, 90_000, f["why"])
    ticked = 0
    for f in handovers:
        fresh = days(f) <= HANDOVER_DAYS
        if f["rank"] == 3 and fresh and ticked < 6:
            ticked += suggest(f, 90_000, "Handover or status note")
        else:
            f["why"] = "Handover or status note" if f["rank"] == 3 else "Decisions, plan, review or notes"
    # then records and work together: what a handover names first, then the newest
    fresh = [f for f in handovers if f["rank"] == 2] + [f for f in work if weight(f) < 2]
    fresh = [f for f in fresh if days(f) <= RECENT_DAYS]
    ticked = 0
    for f in sorted(fresh, key=lambda f: (weight(f), not f["named"], -f["time"])):
        why = "Named in a handover" if f["named"] else "Latest version"
        why = "Decisions, plan, review or notes" if f["rank"] == 2 else why
        if ticked < 40:
            ticked += suggest(f, 200_000, why)
    latest = sorted((f for f in work if "why" in f), key=lambda f: (not f["named"], -f["time"]))
    rest = [f for f in work if "why" not in f]
    older = sorted((f for f in text if f["old"]), key=lambda f: -f["time"])
    return dict(
        root=str(root),
        name=root.name,
        count=len(files),
        cut=cut,
        last=max(alive, key=lambda f: f["time"]) if files else None,
        results=results,
        handovers=handovers,
        latest=latest,
        rest=rest,
        older=older,
        unreadable=sorted(others, key=lambda f: -f["time"]),
        unfinished=unfinished,
        chars=total,
    )


def show(f):
    """One file for the app."""
    out = dict(file=f["file"], when=iso(f["time"]), size=f["size"], tick=bool(f.get("tick")))
    return out | {k: f[k] for k in ("chars", "why", "note", "newer", "tool") if f.get(k)}


def report(root):
    s = scan(root)
    pick = lambda k, n: [show(f) for f in s[k][:n]]
    return dict(
        root=s["root"],
        name=s["name"],
        count=s["count"],
        cut=s["cut"],
        last=show(s["last"]) if s["last"] else None,
        results=pick("results", 20),
        handovers=pick("handovers", 30),
        latest=pick("latest", 30),
        rest=pick("rest", 60),
        older=pick("older", 60),
        more=dict(rest=max(0, len(s["rest"]) - 60), older=max(0, len(s["older"]) - 60)),
        unreadable=len(s["unreadable"]),
        unfinished=[{k: r[k] for k in ("folder", "title", "peer")} for r in s["unfinished"][:5]],
        paste=P.PASTE_LIMIT - len(project_map(root)) - 1000,  # room for the chosen files in every request
        found=bool(s["handovers"] or s["latest"] or s["results"]),
    )


def project_map(root):
    """A list of the project's files for the council. Reviews in progress are not listed."""
    root = Path(root)
    files, cut = walk(root)
    newest = {}
    for f in files:
        if readable(f["file"]):
            k = (family(f["file"]), Path(f["file"]).suffix.lower())
            better = lambda a, b: (is_old(a["file"]), -a["time"]) < (is_old(b["file"]), -b["time"])
            if k not in newest or better(f, newest[k]):
                newest[k] = f
    current, older, plain = [], [], []
    for f in sorted(files, key=lambda f: (-f["time"], f["file"])):
        if not readable(f["file"]):
            (older if is_old(f["file"]) else plain).append(f)
        elif is_old(f["file"]) or newest[(family(f["file"]), Path(f["file"]).suffix.lower())] is not f:
            older.append(f)
        else:
            current.append(f)
    line = (
        lambda f: f"- {f['file']}  |  {iso(f['time'])[:16].replace('T', ' ')}  |  {max(1, f['size'] // 1024)} KB"
    )
    out = ["PROJECT MAP  made by the app from file names and dates, newest first"]
    for title, items, most in (
        ("Current text files", current, 200),
        ("Figures, PDFs and other files", plain, 120),
        ("Older versions and archived files; do not work from these", older, 120),
    ):
        if items:
            out += ["", title] + [line(f) for f in items[:most]]
            if len(items) > most:
                out.append(f"- and {len(items) - most} more")
    if cut:
        out += ["", "The folder is larger than this list."]
    return "\n".join(out)


def settings(root, files, goal="", folder=True):
    """A ready review that continues the project with the chosen files."""
    root = T.project(root).parent
    goal = str(goal or "").strip()
    require(files or folder, "Tick at least one file, or let the council read the folder.")
    first = goal.splitlines()[0].strip() if goal else ""
    title = (first[:57].rstrip() + "…" if len(first) > 58 else first) or "Continue " + root.name
    brief = "Continue this project from where it was left.\n\n" + (
        "What the owner wants now:\n" + goal
        if goal
        else "The owner has not named a next step. Work out the current state, propose the best next steps and ask the owner which one to do."
    )
    return T.defaults() | dict(
        title=title,
        brief=brief,
        files=list(files),
        folder=bool(folder),
        continuing=True,
        template="Custom",
        stages=T.CONTINUE["stages"],
        criteria=T.CONTINUE["criteria"],
    )
