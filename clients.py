"""Runs the locally installed Claude Code and Codex CLIs. It never reads or stores credentials: each CLI uses
whatever sign-in it already has. No service, token file access or global configuration changes."""

import os, re, json, threading, subprocess, uuid, time, shutil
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
DEFAULT_MODELS = {"claude": "", "codex": "", "claude_effort": "high", "codex_effort": "high"}
# Reasoning effort each CLI accepts. Blank leaves the CLI's own default. Claude Code drops a level the model
# does not support to the highest one it does; an older Codex CLI rejects levels it does not know.
EFFORTS = {
    "claude_effort": ("", "low", "medium", "high", "xhigh", "max"),
    "codex_effort": ("", "minimal", "low", "medium", "high", "xhigh"),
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


ENV_PATH = {"claude": "AREOPAGUS_CLAUDE", "codex": "AREOPAGUS_CODEX"}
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
                "429 too many",
            ],
        ),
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


def managed_offline():
    return os.getenv("CODEX_SANDBOX_NETWORK_DISABLED", "").lower() in ("1", "true", "yes")


def invoke(argv, folder, body="", cancel=None, timeout=40):
    try:
        with subprocess.Popen(
            [str(a) for a in argv],
            cwd=folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env_for_clients(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            start = time.monotonic()
            msg = body.encode("utf-8")
            try:
                while True:
                    if cancel and cancel.is_set():
                        raise Stop("Stopped by user. The provider may count the interrupted request.")
                    if time.monotonic() - start > timeout:
                        raise Stop("Client timed out. Delivery is uncertain. No automatic retry.")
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


def check(names, log=print, models=None):
    bins = {}
    models = models or load_models()
    for name in dict.fromkeys(names):
        b = locate(name)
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
        version = ""
        if name == "claude":
            code, out, err = invoke([b, "--version"], HERE)
            v = version_of(out + err)
            version = ".".join(map(str, v)) if v else "unknown version"
            need = CLAUDE_MIN.get(models["claude"])
            if need and v:
                require(
                    v >= need,
                    f"Claude Code {version} is too old for {models['claude']} (needs {'.'.join(map(str, need))} or later). "
                    "Run claude update, or choose another Claude model.",
                )
        if name == "codex":
            code, out, err = invoke([b, "--version"], HERE)
            v = version_of(out + err)
            version = ".".join(map(str, v)) if v else "unknown version"
            if models["codex"].startswith("gpt-6.3") and v:
                require(
                    v >= ASTRA_MIN_CODEX,
                    f"Codex CLI {version} is too old for {models['codex']} with a ChatGPT sign-in (needs 0.177.1 or later). Update Codex, or clear the Codex model under Models.",
                )
        log(
            name.title()
            + "   •   "
            + how
            + "   •   "
            + str(b)
            + ("   •   CLI " + version if version else "")
            + "   •   model: "
            + (models[name] or "client default")
            + "   •   effort: "
            + (models[name + "_effort"] or "client default")
        )
        bins[name] = b
    return bins


def sid(value):
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise Stop("Missing or invalid session identifier. Use project transcript recovery.")


READ_TOOLS = ("Read", "Grep", "Glob")


def command(name, binary, folder, session, native, web, model="", root=None, effort=""):
    """root: a project folder both clients may read (read-only). None keeps them sealed to the prompt."""
    if session:
        session = sid(session)
    require(valid_model(model or ""), "Invalid model name.")
    if name == "claude":
        tools = (list(READ_TOOLS) if root else []) + (["WebSearch"] if web else [])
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
            "--no-subagents",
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
        if not native:
            a += ["--ephemeral"]
        elif session:
            a += ["resume", "--skip-git-repo-check", "--json", session]
        a += ["-"]
    return a


def decode(name, rc, out, err, native, session):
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
        if isinstance(event, dict):
            ok = event.get("subtype") == "success" and not event.get("is_error", True)
            body = event.get("result", "")
            key = event.get("session_id")
            usage = event.get("usage") or {}
            model = ", ".join((event.get("modelUsage") or {}).keys())[:180]
            if not ok:
                errors.extend([str(body), str(event.get("error", "")), str(event.get("subtype", ""))])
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
            )
        ):
            why = "saved session unavailable. Resume with project transcript recovery"
        raise Stop(f"{name.title()} stopped ({rc}) — {why}. No automatic retry.")
    if native:
        key = sid(key)
        require(not session or key == session, "Unexpected session change. Use project transcript recovery.")
    stats = {k: v for k, v in usage.items() if k.endswith("_tokens") and isinstance(v, int)}
    return body.strip(), (key if native else None), stats, model


class Service:
    def __init__(self, bins, cancel, models=None):
        self.bins = bins
        self.cancel = cancel
        self.models = models or load_models()

    def __call__(self, name, task, folder, session, native, web, root=None):
        require(
            not managed_offline(), "This managed shell disables networking. Start the launcher in Windows."
        )
        model = self.models.get(name, "")
        effort = self.models.get(name + "_effort", "")
        a = command(name, self.bins[name], folder, session, native, web, model, root, effort)
        result = invoke(a, root or folder, task, self.cancel, REQUEST_TIMEOUT)
        body, key, stats, used = decode(name, *result, native, session)
        # Codex does not report its model in exec output; record what was requested.
        used = used or (model + " (requested)" if model else name.title() + " default")
        return body, key, stats, used + (", effort " + effort if effort else "")
