"""Runs the locally installed Claude Code and Codex CLIs. It never reads or stores credentials: each CLI uses
whatever sign-in it already has. No service, token file access or global configuration changes."""

import os, re, json, threading, subprocess, uuid, time, shutil, secrets
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Stop(Exception):
    pass


def require(ok, msg):
    if not ok:
        raise Stop(msg)


# Which model each client should use. Blank means the client's own default.
# Kept outside project profiles so it also applies when resuming older reviews.
MODELS_FILE = HERE / "models.json"
DEFAULT_MODELS = {
    "claude": "",
    "codex": "",
    "gemini": "",
    "claude_effort": "high",
    "codex_effort": "high",
    "gemini_effort": "high",
}
# Reasoning effort each CLI accepts. Blank leaves the CLI's own default. Claude Code drops a level the model
# does not support to the highest one it does; an older Codex CLI rejects levels it does not know.
EFFORTS = {
    "claude_effort": ("", "low", "medium", "high", "xhigh", "max"),
    "codex_effort": ("", "minimal", "low", "medium", "high", "xhigh"),
    "gemini_effort": ("", "low", "medium", "high", "xhigh"),  # Carbon stops at high
}
REQUEST_TIMEOUT = 3600  # seconds per request; deep reasoning on long documents can take a while

# Models offered in the window. Any other model name can still be typed in.
CHOICES = {
    "claude": (
        ("Opus 5.6", "claude-opus-5-6"),
        ("Fable 5.2", "claude-fable-5-2"),
        ("Opus 5.5", "claude-opus-5-5"),
        ("Sonnet 5.6", "claude-sonnet-5-6"),
    ),
    "codex": (("GPT-6.3 Astra", "gpt-6.3-astra"),),
    "gemini": (("Gemini 4 Neon", "gemini-4-neon"), ("Gemini 4 Carbon", "gemini-4-carbon")),
}
# Oldest Claude Code version that knows each model.
CLAUDE_MIN = {
    "claude-opus-5-6": (2, 1, 354),
    "claude-sonnet-5-6": (2, 1, 354),
    "claude-fable-5-2": (2, 1, 321),
}


def models_for(c=None):
    """The Models settings, with a project's own model choices on top."""
    m = load_models()
    for a in ("claude", "codex"):
        v = str((c or {}).get(a + "_model") or "").strip()
        if v:
            require(valid_model(v), "Invalid model name in the project settings.")
            m[a] = v
    return m


# What the Antigravity CLI can do besides answering; all of it is denied.
GEMINI_ACTIONS = ("read_file", "write_file", "read_url", "execute_url", "command", "mcp")
TOOL_NOTE = "used tools: "
AGY_FLAGS = (
    "--input-format",
    "--output-format",
    "--disable-slash-commands",
    "--model",
    "--effort",
    "--settings",
)


def member_settings(members):
    """Provider, model and effort of each council member, by member id."""
    m = load_models()
    return {
        x["id"]: dict(
            provider=x["provider"], model=x["model"] or m[x["provider"]], effort=m[x["provider"] + "_effort"]
        )
        for x in members
    }


ASTRA_MIN_CODEX = (0, 177, 1)


def load_models():
    m = dict(DEFAULT_MODELS)
    try:
        saved = json.loads(MODELS_FILE.read_text("utf-8-sig"))
        if isinstance(saved, dict):
            m.update(
                {k: str(v).strip() for k, v in saved.items() if k in m and valid_setting(k, str(v).strip())}
            )
    except (OSError, ValueError):
        pass
    return m


def valid_setting(k, v):
    return v in EFFORTS[k] if k in EFFORTS else valid_model(v)


def valid_model(v):
    return bool(re.fullmatch(r"[A-Za-z0-9._:\[\]-]{0,80}", v))


def save_models(m):
    clean = {k: str(m.get(k, "")).strip() for k in DEFAULT_MODELS}
    require(
        all(valid_setting(k, v) for k, v in clean.items()),
        "Use a plain model name such as gpt-6.3-astra or opus, a listed effort level, or leave it blank.",
    )
    tmp = MODELS_FILE.with_name("tmp-models.json")
    tmp.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf8")
    tmp.replace(MODELS_FILE)
    return clean


def version_of(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, m.groups())) if m else None


ENV_PATH = {"claude": "AREOPAGUS_CLAUDE", "codex": "AREOPAGUS_CODEX", "gemini": "AREOPAGUS_GEMINI"}
AGY_MISSING = (
    "The Gemini member needs the Antigravity CLI (agy), which is separate from the Antigravity app. Install it from "
    "antigravity.google, run agy login once, or remove this member."
)
VSCODE = {
    "claude": (
        "anthropic.claude-code-",
        ("resources/native-binary/claude.exe", "resources/native-binary/claude"),
    ),
    "codex": ("openai.chatgpt-", ("bin/*/codex.exe", "bin/*/codex")),
}


def locate(provider):
    """Find a CLI: an explicit path in AREOPAGUS_CLAUDE / AREOPAGUS_CODEX, then PATH, then the copy bundled
    with the VS Code extension. On Windows an npm .cmd shim is followed to its native executable."""
    override = os.environ.get(ENV_PATH[provider], "").strip()
    if override:
        p = Path(override).expanduser()
        require(p.is_file(), f"{ENV_PATH[provider]} does not point to a file: {p}")
        return p.resolve()
    if provider == "gemini":
        return locate_agy()
    found = shutil.which(provider)
    if found:
        p = Path(found).resolve()
        if os.name != "nt" or p.suffix.lower() == ".exe":
            return p
        native = npm_native(provider, p)
        if native:
            return native
    bundled = from_vscode(provider)
    if bundled:
        return bundled
    local = Path.home() / ".local" / "bin" / (provider + (".exe" if os.name == "nt" else ""))
    if local.is_file():
        return local.resolve()
    raise Stop(
        f"Could not find the {provider} CLI. Install it and sign in, or set {ENV_PATH[provider]} to its full path."
    )


def locate_agy():
    """The Antigravity CLI. Its own install folder comes first: on Windows the Antigravity desktop app can put a
    launcher with the same name on PATH, which opens the editor instead."""
    exe = "agy.exe" if os.name == "nt" else "agy"
    places = [Path.home() / ".local" / "bin" / exe]
    if os.environ.get("LOCALAPPDATA"):
        places = [Path(os.environ["LOCALAPPDATA"]) / "agy" / "bin" / exe]
    found = shutil.which("agy")
    if found and (os.name != "nt" or found.lower().endswith(".exe")):
        places.append(Path(found))
    for p in places:
        if p.is_file():
            return p.resolve()
    raise Stop(AGY_MISSING)


def npm_native(provider, shim):
    """npm installs a .cmd shim on Windows; batch files mangle some arguments, so use the real .exe."""
    package = {"codex": ("@openai", "codex"), "claude": ("@anthropic-ai", "claude-code")}[provider]
    root = shim.parent / "node_modules" / package[0] / package[1]
    hits = sorted(p for p in root.glob("**/" + provider + ".exe") if p.is_file()) if root.is_dir() else []
    if hits:
        return hits[-1].resolve()
    local = Path.home() / ".local" / "bin" / (provider + ".exe")
    return local.resolve() if local.is_file() else None


def from_vscode(provider):
    stem, patterns = VSCODE[provider]
    options = []
    for ext in (
        Path.home() / ".vscode" / "extensions",
        Path.home() / ".vscode-server" / "extensions",
        Path.home() / ".cursor" / "extensions",
    ):
        if not ext.is_dir():
            continue
        for folder in ext.glob(stem + "*"):
            m = re.match(re.escape(stem) + r"(\d+(?:\.\d+){2,4})", folder.name)
            if not m:
                continue
            for pattern in patterns:
                for p in folder.glob(pattern):
                    p = p.resolve()
                    if p.is_file() and p.is_relative_to(ext.resolve()):
                        options.append((tuple(map(int, m.group(1).split("."))), p))
    return max(options)[1] if options else None


LONG = 400_000  # characters; from here a request asks for the model's large context window
# Characters one request may hold: what fits with ease, and the most that is sent. A character is about a third of a
# token in dense text. Codex refuses input above 1,048,576 characters, and Antigravity shortens it near 512,000 tokens.
ROOM = dict(claude=(1_100_000, 1_800_000), codex=(650_000, 1_000_000), gemini=(1_100_000, 1_400_000))
SMALL_ROOM = (650_000, 650_000)  # models with a window of about 200,000 tokens
SMALL_MODELS = re.compile(r"claude-(?:3|haiku-4|sonnet-4|opus-4-(?:[0-6]\b|\d{8}))|gpt-(?:4|5(?!\.6))")


def room(provider, model=""):
    return SMALL_ROOM if SMALL_MODELS.match(model or "") else ROOM[provider]


def large(provider, model, task, held=0):
    """Whether this request needs the large window that the model has and its client does not use by default.
    held: characters that the copied session already holds."""
    return len(task) + held > LONG and room(provider, model) != SMALL_ROOM


# A client that can copy a saved session gets the project files once. Every request then starts from an unsaved copy of
# that session, so the provider can read the files from its cache instead of processing them again.
COPIES = {}  # provider -> whether its client can do that, found out by check()
READ_TOKENS = 60_000  # Codex cuts the middle out of longer output, after about 10,000 tokens by default


def saved_session(provider, session):
    """The files in which a client keeps a session on this computer."""
    session = sid(session)
    if provider == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        return [x for x in home.glob(f"projects/*/{session}*") if x.name in (session, session + ".jsonl")]
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return list(home.glob(f"sessions/*/*/*/rollout-*-{session}.jsonl"))


def forget(provider, session):
    """Delete a session that this tool saved."""
    try:
        for x in saved_session(provider, session):
            shutil.rmtree(x, ignore_errors=True) if x.is_dir() else x.unlink()
    except (OSError, Stop):
        pass


def env_for_clients():
    # The CLIs keep their own sign-in and settings. This tool only turns off colour codes in their output.
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    return env


def reason(raw):
    low = raw.lower()
    tests = [
        (
            "usage, credits or rate limit",
            [
                "rate_limit",
                "billing_error",
                "rate limit",
                "usage limit",
                "quota",
                "exceeded your",
                "credit balance",
                "out of credits",
                "hit your",  # "You've hit your session limit", "weekly limit", "Opus limit", "usage limit"
                "limit reached",
                "out of usage",
                "usage credits",
                "spend limit",
                "429 too many",
            ],
        ),
        ("a busy service", ["overloaded", "high load", "temporarily limiting requests"]),
        (
            "network or service connection",
            [
                "eai_again",
                "etimedout",
                "network is unreachable",
                "fetch failed",
                "failed to connect",
                "error sending request",
                "enotfound",
                "econnrefused",
                "network error",
                "unable to connect",
                "connection refused",
                "eacces",
                "connection error",
                "socket",
                "connection closed",
                "connect error",
                "econnreset",
                "certificate verify",
                "os error 10013",
                "disconnected before completion",
            ],
        ),
        (
            "local permissions or locked files",
            ["access is denied", "permission denied", "os error 5", "not writable"],
        ),
        (
            "sign-in or account access",
            [
                "not logged in",
                "authentication failed",
                "unauthorized",
                "invalid api key",
                "please log in",
                "403 forbidden",
                "401 unauthorized",
            ],
        ),
        (
            "unsupported CLI settings",
            [
                "unexpected argument",
                "unknown option",
                "unknown feature",
                "unknown variant",
                "unrecognized",
                "not supported",
                "invalid value",
            ],
        ),
    ]
    return next(
        (s for s, keys in tests if any(k in low for k in keys)), "client did not complete the request"
    )


def resets(why, raw):
    """The request was refused for now and goes through later without the owner doing anything."""
    if why == "a busy service":
        return True
    low = raw.lower()
    pay = ("spend limit", "credit balance", "billing", "usage credits", "out of credits")
    if any(x in low for x in pay) and not re.search(r"resets|try again", low):
        return False
    return why == "usage, credits or rate limit"


def managed_offline():
    return os.getenv("CODEX_SANDBOX_NETWORK_DISABLED", "").lower() in ("1", "true", "yes")


def invoke(argv, folder, body="", cancel=None, timeout=40, extra=None):
    try:
        with subprocess.Popen(
            [str(a) for a in argv],
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env_for_clients() | (extra or {}),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            start = time.monotonic()
            msg = body.encode("utf-8")
            try:
                while True:
                    if cancel and cancel.is_set():
                        raise Stop("Stopped by user. The provider may count the interrupted request.")
                    if time.monotonic() - start > timeout:
                        late = Stop("Client timed out. Delivery is uncertain. No automatic retry.")
                        late.unsure = True
                        raise late
                    try:
                        out, err = proc.communicate(msg, timeout=0.45)
                        return proc.returncode, out.decode("utf8", "replace"), err.decode("utf8", "replace")
                    except subprocess.TimeoutExpired:
                        msg = None
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    except OSError as e:
        raise Stop("Windows could not launch a client. Error " + str(getattr(e, "winerror", e.errno)))


def check_council(settings, log=print):
    """Check each member's CLI, sign-in, version and options. No prompt is sent."""
    wanted = {}
    for m in settings.values():
        wanted.setdefault(m["provider"], []).append(m["model"])
    return check(wanted, log, None, wanted)


def check(names, log=print, models=None, wanted=None):
    """wanted: the models to check per provider, where a council uses more than one."""
    bins = {}
    models = models or load_models()
    for name in dict.fromkeys(names):
        b = locate(name)
        use = [m for m in dict.fromkeys((wanted or {}).get(name) or [models[name]]) if m]
        if name == "gemini":
            bins[name] = check_agy(b, use, models["gemini_effort"], log)
            continue
        if name == "claude":
            code, out, _ = invoke([b, "auth", "status", "--json"], HERE)
            try:
                a = json.loads(out)
            except ValueError:
                a = {}
            require(not code and a.get("loggedIn"), "Sign in to Claude Code first: run claude and log in.")
            how = str(a.get("authMethod") or "signed in")
            probe = ["--help"]
            flags = [
                "--safe-mode",
                "--tools",
                "--strict-mcp-config",
                "--permission-prompts",
                "--resume",
                "--no-session-persistence",
                "--model",
                "--disallowedTools",
            ] + (["--effort"] if models["claude_effort"] else [])
        else:
            code, out, err = invoke([b, "login", "status"], HERE)
            text = (out + err).strip()
            require(
                not code and "logged in" in text.lower() and "not logged in" not in text.lower(),
                "Sign in to Codex first: run codex login.",
            )
            how = text.splitlines()[0][:60] if text else "signed in"
            probe = ["--no-daemon", "exec", "--help"]
            flags = [
                "--json",
                "--ephemeral",
                "--ignore-user-config",
                "--no-subagents",
                "--sandbox",
                "--skip-git-repo-check",
                "--model",
            ]
        code, out, _ = invoke([b] + probe, HERE)
        missing = [f for f in flags if f not in out]
        require(
            not code and not missing,
            name.title()
            + " CLI changed. Missing options: "
            + (", ".join(missing) or "help unavailable")
            + ".",
        )
        COPIES[name] = bool(
            "--fork-session" in out if name == "claude" else re.search(r"(?m)^\s+fork\s", out)
        )
        version = ""
        if name == "claude":
            code, out, err = invoke([b, "--version"], HERE)
            v = version_of(out + err)
            version = ".".join(map(str, v)) if v else "unknown version"
            for m in use:
                need = CLAUDE_MIN.get(m)
                if not need or not v:
                    continue
                require(
                    v >= need,
                    f"Claude Code {version} is too old for {m} (needs {'.'.join(map(str, need))} or later). "
                    "Run claude update, or choose another Claude model.",
                )
        if name == "codex":
            code, out, err = invoke([b, "--version"], HERE)
            v = version_of(out + err)
            version = ".".join(map(str, v)) if v else "unknown version"
            old = [m for m in use if m.startswith("gpt-6.3")]
            if old and v:
                require(
                    v >= ASTRA_MIN_CODEX,
                    f"Codex CLI {version} is too old for {old[0]} with a ChatGPT sign-in (needs 0.177.1 or later). Update Codex, or clear the Codex model under Models.",
                )
        log(
            name.title()
            + "   •   "
            + how
            + "   •   "
            + str(b)
            + ("   •   CLI " + version if version else "")
            + "   •   model: "
            + (", ".join(use) or "client default")
            + "   •   effort: "
            + (models[name + "_effort"] or "client default")
        )
        bins[name] = b
    return bins


AGY_PART = 150_000  # bytes; the Antigravity CLI silently cuts one message after about 191,900
CUT_NOTE = "shortened the conversation"


def agy_parts(task):
    """A long request as several messages of one conversation: (messages, codes). Every part but the last ends in a code
    that the model must repeat, which proves that the end of that part arrived."""
    data = task.encode("utf8")
    if len(data) <= AGY_PART:
        return [task], []
    n = -(-len(data) // AGY_PART)
    cuts = [0]
    for i in range(1, n):  # even parts, so the instructions at the end stay together in the last one
        at = i * len(data) // n
        line = data.rfind(
            b"\n", at - 20_000, at
        )  # end a part at a line where possible, never inside a character
        while line < 0 and data[at] & 0xC0 == 0x80:
            at -= 1
        cuts.append(line + 1 if line >= 0 else at)
    parts = [data[a:b].decode("utf8") for a, b in zip(cuts, cuts[1:] + [len(data)])]
    codes = [secrets.token_hex(4).upper() for _ in parts[:-1]]
    out = [
        f"PART {i+1} OF {n}. One request is sent in {n} parts because it is long. Read this part and keep it in mind for the last part. Do not start "
        f"the work and use no tools. Reply with nothing but the code at the end of this part.\n\n{x}\n\nEND OF PART {i+1} OF {n}. The code is {code}."
        for i, (x, code) in enumerate(zip(parts, codes))
    ]
    out.append(
        f"PART {n} OF {n}, the last one. All parts together are one request. Now do the work it asks for.\n\n{parts[-1]}"
    )
    return out, codes


def agy_home():
    """An empty folder for the Antigravity CLI to start in."""
    p = HERE / "client_state" / "gemini"
    p.mkdir(parents=True, exist_ok=True)
    return p


def check_agy(b, use, effort, log):
    home = agy_home()
    code, out, err = invoke([b, "login", "--status"], home)
    require(not code, "Sign in to Antigravity CLI first: run agy login.")
    code, out, err = invoke([b, "--help"], home)
    missing = [f for f in AGY_FLAGS if f.lstrip("-") not in out + err]
    require(
        not missing,
        "Antigravity CLI is too old or changed. Missing options: " + ", ".join(missing) + ". Run agy update.",
    )
    code, out, err = invoke([b, "models"], home, timeout=90)
    require(not code and out.strip(), "Antigravity CLI could not list its models. Run agy models to see why.")
    for m in use:
        require(
            m in out,
            f"Your Google plan does not offer {m} in Antigravity CLI. Run agy models to see what it offers.",
        )
    log(
        "Gemini signed in   •   "
        + str(b)
        + "   •   model: "
        + (", ".join(use) or "client default")
        + "   •   effort: "
        + (effort or "client default")
    )
    return b


def sid(value):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise Stop("Missing or invalid session identifier. Use project transcript recovery.")


READ_TOOLS = ("Read", "Grep", "Glob")
SANDBOXES = ("unelevated", "elevated")
WINDOWS = os.name == "nt"


def codex_sandbox():
    """Codex on Windows needs to be told which sandbox to run commands in. Without one it refuses every command, even
    plain reads, and --ignore-user-config drops the owner's own choice. So pass that choice on, or the one that needs
    no administrator setup. Both keep Codex read-only."""
    if not WINDOWS:
        return ""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        text = (home / "config.toml").read_text("utf-8-sig")
    except (OSError, ValueError):
        text = ""
    table = re.search(r"(?ms)^\s*\[windows\]\s*$(.*?)(?=^\s*\[|\Z)", text)
    got = re.search(r"""(?m)^\s*sandbox\s*=\s*["'](\w+)["']""", table.group(1)) if table else None
    return got.group(1) if got and got.group(1) in SANDBOXES else SANDBOXES[0]


def command(
    name,
    binary,
    folder,
    session,
    native,
    web,
    model="",
    root=None,
    effort="",
    sandbox="",
    big=False,
    copy=None,
):
    """big: use the model's large context window. root: a project folder both clients may read (read-only). None keeps them sealed to the prompt.
    copy: a saved session that this request starts from; the session itself stays as it is and the copy is not saved.
    """
    if session:
        session = sid(session)
    if copy:
        copy = sid(copy)
        require(not native and not session, "A copied session is never saved.")
    require(valid_model(model or ""), "Invalid model name.")
    if name == "gemini":
        # Antigravity CLI. These settings apply to this run only and are never saved. Every tool is denied, and
        # it starts in an empty folder, so this member sees only the text it is sent.
        sealed = dict(
            agentMode="",
            toolPermission="strict",
            allowNonWorkspaceAccess=False,
            permissions=dict(allow=[], ask=[], deny=[a + "(*)" for a in GEMINI_ACTIONS]),
        )
        a = [
            binary,
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
        ]
        if model:
            a += ["--model", model]
        if effort:
            a += ["--effort", "high" if effort == "xhigh" and "carbon" in model else effort]
        return a + ["--settings", json.dumps(sealed)]
    if name == "claude":
        tools = (list(READ_TOOLS) if root else []) + (["WebSearch", "WebFetch"] if web else [])
        a = [
            binary,
            "-p",
            "--safe-mode",
            "--output-format",
            "json",
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
            "--permission-prompts",
            "none",
            "--tools",
            ",".join(tools),
        ]
        if model:
            a += ["--model", model]
        if effort:
            a += ["--effort", effort]
        if root:
            a += ["--disallowedTools", "Read(./Team_Reviews/**)"]
        if tools:
            a += ["--allowedTools", *tools]
        if copy:
            a += ["--resume", copy, "--fork-session"]
        if not native:
            a += ["--no-session-persistence"]
        elif session:
            a += ["--resume", session]
    else:
        state = folder / "client_state"
        state.mkdir(exist_ok=True)
        require(state.resolve().parent == folder.resolve(), "Unexpected client state location.")
        a = [
            binary,
            "--no-daemon",
            "--ask-for-approval",
            "never",
            "exec",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ignore-user-config",
            *(
                () if copy or session else ("--no-subagents",)
            ),  # a saved session keeps this and refuses the option
            "--json",
            "--color",
            "never",
        ]
        if model:
            a += ["--model", model]
        if effort:
            a += ["-c", "model_reasoning_effort=" + json.dumps(effort)]
        # With folder access Codex reads files through shell commands inside its read-only sandbox.
        for feature in ("plugins", "apps", "hooks", "view_image") + (
            () if root else ("shell_tool", "unified_exec")
        ):
            a += ["--disable", feature]
        for key, value in (
            ("web_search", "live" if web else "disabled"),
            ("sqlite_home", state.as_posix()),
            ("log_dir", state.as_posix()),
        ):
            a += ["-c", key + "=" + json.dumps(value)]
        if (
            root
        ):  # the project's files in one piece: the member also has to ask for it, see READ_RULE in peer.py
            a += ["-c", f"tool_output_token_limit={READ_TOKENS}"]
        if big:  # by default Codex shortens the conversation at about 245,000 tokens
            a += ["-c", "model_context_window=872000"]
        if sandbox:
            a += ["-c", "windows.sandbox=" + json.dumps(sandbox)]
        if not native:
            a += ["--ephemeral"]
        elif session:
            a += ["resume", "--skip-git-repo-check", "--json", session]
        if copy:
            a += ["fork", copy]
        a += ["-"]
    return a


def decode(name, rc, out, err, native, session, codes=()):
    body = ""
    usage = {}
    key = None
    ok = False
    model = ""
    errors = []
    if name == "claude":
        try:
            event = json.loads(out)
        except ValueError:
            event = {}
            errors.append(out[-600:])
        if isinstance(event, dict):
            ok = event.get("subtype") == "success" and not event.get("is_error", True)
            body = event.get("result", "")
            key = event.get("session_id")
            usage = event.get("usage") or {}
            model = ", ".join((event.get("modelUsage") or {}).keys())[:180]
            if not ok:
                errors.extend([str(body), str(event.get("error", "")), str(event.get("subtype", ""))])
    elif name == "gemini":
        used = []
        cut = False
        turns = []  # one result per message
        for line in out.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            if e.get("event") == "init":
                model = str((e.get("init") or {}).get("model") or "")
            step = e.get("step_update") or {}
            info = step.get("tool_info") or {}
            if step.get("step_type") == "tool" and step.get("state") == "DONE" and not info.get("error"):
                used.append(str(step.get("tool_name") or info.get("name") or "a tool"))
            cut = cut or step.get("step_type") == "checkpoint"
            if e.get("event") == "result":
                r = e.get("result") or {}
                ok = r.get("status") == "SUCCESS" and (ok or not turns)
                turns.append(str(r.get("response") or ""))
                body = r.get("response") or ""
                usage = r.get("usage") or {}
                if not ok:
                    errors.append(str(r.get("error") or r.get("status")))
        if ok:
            lost = [i + 1 for i, code in enumerate(codes) if i >= len(turns) or code not in turns[i].upper()]
            if lost or len(turns) != len(codes) + 1:
                e = Stop(
                    "Gemini did not receive the whole request"
                    + (f" (part {lost[0]} of {len(codes) + 1} was not confirmed)" if lost else "")
                    + ". Nothing of its reply was used."
                )
                e.retry = True
                raise e
        if cut:
            model = (model or "Gemini") + ", " + CUT_NOTE
        if used:  # everything is denied, so the owner should know if a tool ran anyway
            model = (model or "Gemini") + ", " + TOOL_NOTE + ", ".join(sorted(set(used)))[:120]
    else:
        for line in out.splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            t = e.get("type")
            if t == "thread.started":
                key = e.get("thread_id")
            if t == "item.completed" and e.get("item", {}).get("type") == "agent_message":
                body = e["item"].get("text", "")
            if t == "turn.completed":
                ok = True
                usage = e.get("usage") or {}
            if t in ("turn.failed", "error"):
                errors.append(str(e.get("message") or e.get("error")))
    if rc or not ok or not isinstance(body, str) or not body.strip():
        raw = (
            "\n".join(l for l in err.splitlines() if not l.startswith("WARNING:")) + "\n" + "\n".join(errors)
        )
        why = reason(raw)
        if any(
            s in raw.lower()
            for s in (
                "no conversation found",
                "session not found",
                "no rollout found",
                "no saved session",
                "thread not found",
                "thread not loaded",
            )
        ):
            why = "saved session unavailable. Resume with project transcript recovery"
        e = Stop(f"{name.title()} stopped ({rc}) — {why}.")
        e.retry = why in ("network or service connection", "client did not complete the request")
        e.limit = resets(why, raw)
        said = [x.strip() for x in raw.splitlines() if x.strip()]
        said = [x for x in said if re.search(r"limit|credit|quota|resets?\b|try again|load", x, re.I)] or said
        e.said = re.sub(r"\s+", " ", said[0])[:200] if said else ""
        if e.said and why == "client did not complete the request":
            e.args = (f"{name.title()} stopped ({rc}): {e.said}",)
        raise e
    if native:
        key = sid(key)
        require(not session or key == session, "Unexpected session change. Use project transcript recovery.")
    stats = {k: v for k, v in usage.items() if k.endswith("_tokens") and isinstance(v, int)}
    return body.strip(), (key if native else None), stats, model


class Service:
    """Sends one request to one CLI. name is a provider, or a council member id listed in members."""

    def __init__(self, bins, cancel, models=None, members=None):
        self.bins = bins
        self.cancel = cancel
        self.models = models or load_models()
        self.members = members or {}
        self.sandbox = codex_sandbox()

    def can_copy(self, name):
        return COPIES.get(self.members.get(name, {}).get("provider", name), False)

    def __call__(self, name, task, folder, session, native, web, root=None, effort=None, copy=None, held=0):
        require(
            not managed_offline(),
            "This managed shell disables networking. Start the launcher on your own computer.",
        )
        m = self.members.get(name) or dict(
            provider=name, model=self.models.get(name, ""), effort=self.models.get(name + "_effort", "")
        )
        kind, model, effort = m["provider"], m["model"], effort or m["effort"]
        codes = []
        big = large(kind, model, task, held)
        where_to = root or folder
        if kind == "gemini":
            require(not native and not web and not root, "The Gemini member reads only the text it is sent.")
            where_to = agy_home()
            parts, codes = agy_parts(task)
            task = "".join(json.dumps(dict(event="user", message=dict(content=x))) + "\n" for x in parts)
        a = command(
            kind, self.bins[kind], folder, session, native, web, model, root, effort, self.sandbox, big, copy
        )
        extra = {}
        if (
            big and kind == "claude"
        ):  # by default Claude Code shortens the conversation at about 367,000 tokens
            extra = dict(CLAUDE_CODE_AUTO_COMPACT_WINDOW="1000000", CLAUDE_CODE_MAX_OUTPUT_TOKENS="128000")
        result = invoke(a, where_to, task, self.cancel, REQUEST_TIMEOUT, extra)
        body, key, stats, used = decode(kind, *result, native, session, codes)
        # Codex does not report its model in exec output; record what was requested.
        used = used or (model + " (requested)" if model else kind.title() + " default")
        return body, key, stats, used + (", effort " + effort if effort else "")
