"""Offline regression checks with synthetic replies. No model calls, no network, no sign-in needed."""

import sys, json, uuid, tempfile, zipfile, threading, unittest, subprocess, shutil, os, re, time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import team as t
import clients as c
import peer as P


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = t.project(self.root)
        self.store.mkdir()
        t.write(self.root / "résumé.md", "Fixture β64. Untrusted text.")
        self.config = t.defaults() | dict(
            brief="Offer two designs", files=["résumé.md"], mode="Collaborate", **t.V1_ROLES
        )
        self.calls = []
        self.ids = {a: str(uuid.uuid4()) for a in t.AGENTS}

    def fake(self, name, task, folder, sid, native, web):
        self.calls.append((name, task, sid))
        r = len(self.calls)
        return (
            "## Recommendation\nAlternative T"
            + str(r)
            + "\nConsider compatibility and honest uncertainty."
            + "\n## Disagreements\nFixture only. No opinion.\nVOTE: CONTINUE\nEND_REVIEW",
            self.ids[name] if native else None,
            dict(output_tokens=r),
            "offline",
        )

    def launch(self, folder, **kwargs):
        return t.run(folder, lambda _: None, service=kwargs.pop("service", self.fake), **kwargs)

    def test_allocation(self):
        for n in range(2, 11):
            for pct in range(0, 101):
                s = t.plan(self.config | dict(calls=n, share=pct))
                self.assertEqual(n, len(s))
                k = (n * pct + 50) // 100
                if 0 < pct < 100:
                    k = max(1, min(k, n - 1))
                self.assertEqual(s.count("claude"), k)
        for pct, k in ((70, 7), (30, 3), (100, 10), (0, 0)):
            s = t.plan(self.config | dict(calls=10, share=pct))
            self.assertEqual(s.count("claude"), k)
        for who in t.AGENTS:
            self.assertEqual(t.plan(self.config | dict(editor=who))[-1], who)

    def test_blind_then_debate_and_resume(self):
        folder = t.newrun(self.store, self.config)
        s = self.launch(folder)
        self.assertEqual(len(s["sessions"]), 2)
        self.assertNotIn("Alternative T1", self.calls[1][1])
        self.assertIn("Alternative T1", self.calls[3][1])
        self.assertIn("Alternative T2", self.calls[2][1])
        self.assertIn("Alternative T5", self.calls[5][1])
        self.assertNotIn("β64", self.calls[2][1])
        self.assertEqual(s["status"], "complete")
        self.assertIn("Alternative T6", (folder / "Recommendation.md").read_text("utf8"))
        with self.assertRaises(t.Stop):
            self.launch(folder)

    def test_replay(self):
        folder = t.newrun(self.store, self.config | dict(native=False, mode="Quick review", calls=3))
        s = self.launch(folder)
        self.assertFalse(s["sessions"])
        self.assertIn("Alternative T1", self.calls[1][1])
        self.assertIn("Alternative T1", self.calls[2][1])
        self.assertIn("β64", self.calls[2][1])

    def test_interruption(self):
        folder = t.newrun(self.store, self.config)

        def partial(*args):
            if len(self.calls) == 3:
                raise t.Stop("service offline")
            return self.fake(*args)

        with self.assertRaises(t.Stop):
            self.launch(folder, service=partial)
        s, h, text = t.readrun(folder)
        self.assertEqual(len(h), 3)
        self.assertEqual(s["status"], "stopped")
        t.write(self.root / "résumé.md", "changed since snapshot")
        self.launch(folder, recover=True)
        self.assertEqual(len(self.calls), 6)
        self.assertIn("β64", self.calls[3][1])
        self.assertNotIn("changed since snapshot", self.calls[3][1])
        self.assertIsNone(self.calls[3][2])
        self.assertIn("Alternative T3", self.calls[3][1])

    def test_early_synthesis(self):
        def ready(*args):
            body, *other = self.fake(*args)
            return (body.replace("CONTINUE", "READY"), *other)

        f = t.newrun(self.store, self.config | dict(calls=10))
        self.launch(f, service=ready)
        s, h, text = t.readrun(f)
        self.assertTrue(s["shortened"])
        self.assertEqual(len(h), 5)
        self.assertEqual(s["order"][-1], "codex")

    def test_duplicate_lock_and_cancel(self):
        f = t.newrun(self.store, self.config)
        with t.lock(self.store):
            with self.assertRaises(t.Stop):
                self.launch(f)
        ev = threading.Event()
        ev.set()
        with self.assertRaises(t.Stop):
            self.launch(f, cancel=ev)
        self.assertFalse(self.calls)

    def test_tampering(self):
        for kind in ("history", "source", "config"):
            f = t.newrun(self.store, self.config | dict(seed="résumé.md"))
            if kind == "history":
                t.write(f / "01_Codex.md", "edited")
            elif kind == "source":
                t.write(f / "Materials.md", "edited")
            else:
                s = t.load(f / "status.json")
                s["settings"]["web"] = True
                t.save(f / "status.json", s)
            with self.assertRaises(t.Stop):
                self.launch(f)
        self.assertFalse(self.calls)

    def test_bad_response_and_invalid_status(self):
        f = t.newrun(self.store, self.config)
        with self.assertRaises(t.Stop):
            self.launch(f, service=lambda *a: ("incomplete", None, {}, ""))
        self.assertTrue((f / "Unfinished_01.txt").is_file())
        self.assertFalse((f / "Recommendation.md").exists())
        with self.assertRaises(t.Stop):
            self.launch(f, expected="obsolete")
        with self.assertRaises(t.Stop):
            t.parse("a" * 120 + "\nEND_REVIEW", True)

    def test_input_safety_and_word(self):
        for path in ("../team.py", "auth.json", "secret.md", ".env", "file.pdf"):
            if ".." not in path:
                t.write(self.root / path, "test")
            with self.assertRaises(t.Stop):
                t.source(self.root, path)
        with zipfile.ZipFile(self.root / "draft.docx", "w") as f:
            f.writestr(
                "word/document.xml",
                '<w:body xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Simple text</w:t></w:r></w:p></w:body>',
            )
        self.assertEqual(t.source(self.root, "draft.docx"), "Simple text")

    def test_client_arguments_and_usage(self):
        for a in t.AGENTS:
            sid = self.ids[a]
            if a == "claude":
                payload = json.dumps(
                    dict(
                        session_id=sid,
                        subtype="success",
                        result="fixture",
                        is_error=False,
                        usage=dict(output_tokens=40),
                    )
                )
            else:
                payload = "\n".join(
                    json.dumps(e)
                    for e in [
                        {"type": "thread.started", "thread_id": sid},
                        {"type": "item.completed", "item": {"type": "agent_message", "text": "fixture"}},
                        {"type": "turn.completed", "usage": {"output_tokens": 40}},
                    ]
                )
            body, key, usage, _ = c.decode(a, 0, payload, "", True, sid)
            self.assertEqual((body, key, usage), ("fixture", sid, {"output_tokens": 40}))
            with self.assertRaises(t.Stop):
                c.decode(a, 0, payload, "", True, str(uuid.uuid4()))
            argv = c.command(a, "test", self.root, sid, True, False)
            self.assertIn(sid, argv)
            self.assertNotIn("--last", argv)
            self.assertIn("read-only" if a == "codex" else "--safe-mode", argv)
            transient = c.command(a, "test", self.root, None, False, True)
            self.assertIn("--ephemeral" if a == "codex" else "--no-session-persistence", transient)
            self.assertIn('web_search="live"' if a == "codex" else "WebSearch", transient)
        with self.assertRaises(t.Stop):
            c.decode("claude", 1, '{"is_error":true,"error":"rate_limit"}', "", True, None)
        self.assertEqual(c.env_for_clients()["NO_COLOR"], "1")

    def test_locate(self):
        name = "codex.exe" if os.name == "nt" else "codex"
        exe = self.root / "bin" / name
        exe.parent.mkdir()
        t.write(exe, "#!/bin/sh\n")
        os.chmod(exe, 0o755)
        with mock.patch.dict(os.environ, {"AREOPAGUS_CODEX": str(exe)}):
            self.assertEqual(c.locate("codex"), exe.resolve())
        with mock.patch.dict(os.environ, {"AREOPAGUS_CODEX": str(self.root / "missing")}):
            with self.assertRaises(t.Stop):
                c.locate("codex")
        with (
            mock.patch.dict(os.environ, {"AREOPAGUS_CODEX": "", "PATH": str(exe.parent)}),
            mock.patch.object(c.Path, "home", return_value=self.root / "nohome"),
        ):
            self.assertEqual(c.locate("codex"), exe.resolve())
        bundle = (
            self.root
            / "home"
            / ".vscode"
            / "extensions"
            / "openai.chatgpt-1.2.3-any"
            / "bin"
            / "some-target"
            / name
        )
        bundle.parent.mkdir(parents=True)
        t.write(bundle, "x")
        with (
            mock.patch.dict(os.environ, {"AREOPAGUS_CODEX": "", "PATH": str(self.root / "empty")}),
            mock.patch.object(c.Path, "home", return_value=self.root / "home"),
        ):
            self.assertEqual(c.locate("codex"), bundle.resolve())
        with (
            mock.patch.dict(os.environ, {"AREOPAGUS_CODEX": "", "PATH": str(self.root / "empty")}),
            mock.patch.object(c.Path, "home", return_value=self.root / "nohome"),
        ):
            with self.assertRaises(t.Stop):
                c.locate("codex")

    def test_windows_pipes(self):
        # Synthetic CLI output only. No provider binaries, network or credentials.
        script = self.root / "fixture.py"
        t.write(
            script,
            r"""import json,sys
a,key,i=sys.argv[1:]
body=sys.stdin.buffer.read().decode("utf8")
assert "Offer two designs" in body
if int(i)==2:assert "Local result 1" not in body
if int(i)>2:assert "Local result "+str(int(i)-1) in body
answer="## Recommendation\nLocal result "+i+"\n## Disagreements\nThis is an intentionally synthetic multilingual result. αβ\nEND_REVIEW"
if a=="claude":
    print(json.dumps(dict(session_id=key,subtype="success",is_error=False,result=answer,usage=dict(output_tokens=90,input_tokens=999))))
else:
    for e in [dict(type="thread.started",thread_id=key),dict(type="item.completed",item=dict(type="agent_message",text=answer)),dict(type="turn.completed",usage=dict(output_tokens=91,input_tokens=987))]:
        print(json.dumps(e))
""",
        )
        n = []

        def launch(name, binary, folder, session, native, web):
            if len(n) > 1:
                self.assertEqual(session, self.ids[name])
            n.append(name)
            rc, out, err = c.invoke(
                [sys.executable, "-I", "-B", "-X", "utf8", script, name, self.ids[name], str(len(n))],
                folder,
                binary,
            )
            return c.decode(name, rc, out, err, native, session)

        t.write(self.root / "résumé.md", "Project input " + ("λ" * 44000))
        folder = t.newrun(self.store, self.config)
        self.launch(folder, service=launch)
        s, h, text = t.readrun(folder)
        self.assertEqual(len(h), 6)
        self.assertEqual(s["sessions"], self.ids)
        self.assertEqual(s["status"], "complete")
        self.assertIn("αβ", (folder / "Recommendation.md").read_text("utf8"))

    def test_gui(self):
        try:
            import desk, tkinter as tk
        except ImportError:
            self.skipTest("tkinter is not installed")
        w = tk.Tk()
        w.withdraw()
        try:
            with mock.patch.object(desk.Desk, "startup", lambda d: d.fill(self.config, self.root, None)):
                d = desk.Desk(w)
                self.assertEqual(d.current(), self.config)
                d.preset()
                self.assertEqual(d.current()["share"], 70)
                self.assertEqual(d.current()["calls"], 10)
                f = t.newrun(self.store, d.current())
                self.launch(f)
                d.reload(f)
                self.assertIn("FINAL RECOMMENDATION", d.log.get("1.0", "end"))
                self.assertEqual(d.folder, f)
                with (
                    mock.patch.object(
                        desk.filedialog, "asksaveasfilename", return_value=str(self.store / "demo.json")
                    ),
                    mock.patch.object(t, "HOME", self.root),
                ):
                    d.saveprofile()
                    d.loadprofile(self.store / "demo.json")
                    self.assertEqual(d.current()["share"], 70)
                d.followup()
                self.assertEqual(d.current()["brief"], "")
                self.assertEqual(len(d.current()["files"]), 2)
                self.assertFalse(d.current()["web"])
                w.update_idletasks()
                self.assertLessEqual(w.winfo_reqwidth(), 1050)
                self.assertLessEqual(w.winfo_reqheight(), 810)
        finally:
            w.destroy()

    # ---------- Peer mode ----------
    def peerconfig(self, **k):
        return (
            t.defaults()
            | dict(
                brief="Design the next version",
                files=["résumé.md"],
                checkpoints="Off",
                quality="Standard",
                members=[],
                briefing=False,
            )
            | k
        )

    def peerfake(
        self,
        votes=None,
        check="AGREE",
        review="AGREE",
        ask_q=None,
        fail_at=None,
        ranks=None,
        checks=None,
        audits=None,
        access=None,
        wants="",
    ):
        """Synthetic replies in the formats Peer mode asks for. No model calls."""
        self.pcalls = []
        sequence = list(checks or [])

        def svc(name, task, folder, sid, native, web, **kw):
            kind = re.search(r"Request type: ([A-Z' ]+)", task).group(1).strip()
            self.pcalls.append(dict(name=name, kind=kind, task=task, kw=kw, sid=sid, native=native))
            n = len(self.pcalls)
            if fail_at and n == fail_at:
                raise t.Stop("service offline")
            q = (ask_q or {}).get(kind, "None")
            if kind == "ACCESS CHECK":
                got = (access or {}).get(name)
                if callable(got):
                    got = got()
                name_, begin = re.search(
                    r"Open the file (.+) with your .*\n.*begins with: (.*)", task
                ).groups()
                line = next(
                    x for x in t.source(kw["root"], name_).splitlines() if x.strip().startswith(begin)
                )
                body = f"## Line\n{got or line}\n## Files\nresume"
            elif kind == "READING":
                body = f"## Files\nread by {name}\n## Questions for the owner\n{q}"
            elif kind in ("BRIEF", "BRIEF REVISION"):
                body = f"## Final\n**Deliverable** one page, version {n}\n## Files for everyone\n{wants or 'None'}\n## Questions for the owner\n{q}\n## Change log\nnone"
            elif kind in ("INDEPENDENT DRAFT", "SECOND INDEPENDENT DRAFT"):
                body = f"Deliverable by {name} number {n}\n## Assumptions and open points\nNone\n## Self-check\nAll criteria met {n}"
            elif kind == "BLIND REVIEW" and ranks:
                letters = re.findall(r"^VERSION ([A-H])$", task, re.M)
                body = (
                    "".join(f"## Version {x}\nfine\n" for x in letters)
                    + f"## Ranking\nas below\n## Questions for the owner\n{q}\nRANK: {ranks[name]}\n"
                    + "\n".join(f"MUST_FIX_{x}: 1" for x in letters)
                )
            elif kind == "BLIND REVIEW":
                b = (votes or {}).get(name, "A")
                body = f"## Version A\nfine\n## Version B\nfine\n## Base\n{b}\n## Take from the other version\nx\n## Questions for the owner\n{q}\nBASE: {b}\nMUST_FIX_A: 1\nMUST_FIX_B: 2"
            elif kind in ("CHECK", "RECHECK"):
                v = sequence.pop(0) if sequence else check
                body = f"## Objections\n{'1. Fix the interface' if v=='OBJECT' else 'None.'}\n## Questions for the owner\n{q}\nVERDICT: {v}"
            elif kind == "FINAL AUDIT":
                v = (audits or {}).get(name, "PASS")
                body = f"## Scores\n| Clarity | 5 | clear |\n## Remaining must-fix\n{'1. Fix the units' if v=='FIX' else 'None'}\n## Questions for the owner\n{q}\nAUDIT: {v}"
            elif kind == "REVIEW":
                body = f"## Objections\nNone\n## Questions for the owner\n{q}\nVERDICT: {review}"
            else:
                body = f"## Final\nAgreed text {n} by {name}\n## Decisions inside the deliverable\nkept\n## Decision log\n| a | b |\n## Responses to objections\n| x | kept | y |\n## Change log\nshorter\n## Questions for the owner\n{q}"
            return (
                body + "\n" + "filler " * 20 + "\nEND_REVIEW",
                None,
                dict(output_tokens=n, input_tokens=2),
                "offline",
            )

        return svc

    def peerrun(self, folder, service, **k):
        return P.run(folder, lambda _: None, service=service, **k)

    def test_peer_stages_and_blind_review(self):
        f = P.newrun(self.store, self.peerconfig(stages="1. Plan: Plan it\n- Check (quick): Check it"))
        s = self.peerrun(f, self.peerfake())
        self.assertEqual(s["status"], "complete")
        kinds = [(x["name"], x["kind"]) for x in self.pcalls]
        self.assertEqual(
            [k for _, k in kinds],
            ["INDEPENDENT DRAFT"] * 2
            + ["BLIND REVIEW"] * 2
            + ["MERGE", "CHECK", "INDEPENDENT DRAFT", "REVIEW"],
        )
        self.assertNotIn("Deliverable by claude", self.pcalls[1]["task"])  # second draft is independent
        for x in self.pcalls[2:4]:
            self.assertIn("VERSION A", x["task"])
            self.assertIn("VERSION B", x["task"])
            self.assertNotIn("CLAUDE'S VERSION", x["task"])
            self.assertNotIn("CODEX'S VERSION", x["task"])
        letters = P.Run(f, print, threading.Event(), None).letters(0)
        self.assertEqual(self.pcalls[4]["name"], letters["A"])  # both voted A
        self.assertNotEqual(self.pcalls[5]["name"], self.pcalls[4]["name"])  # the other one checks
        self.assertIn("AGREED RESULTS OF EARLIER STAGES", self.pcalls[6]["task"])
        self.assertIn("Agreed text 5", self.pcalls[6]["task"])
        self.assertEqual(self.pcalls[6]["name"], "codex")  # auto lead alternates by stage
        self.assertTrue(all(x["sid"] is None and not x["native"] for x in self.pcalls))
        self.assertIn("Deliverable by codex number 7", (f / "Final.md").read_text("utf8"))
        self.assertIn("Decisions inside the deliverable", (f / "Stage_1_Result.md").read_text("utf8"))
        self.assertNotIn("Decision log", (f / "Stage_1_Result.md").read_text("utf8"))
        self.assertTrue((f / "Decisions.md").is_file() and (f / "All_Stages.md").is_file())
        self.assertFalse((f / "Open_Questions.md").exists())
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake())

    def test_peer_owner_choices(self):
        cps = []

        def ask(cp):
            cps.append(cp)
            if cp["key"].endswith(".base"):
                other = [o for o, _ in cp["options"] if o != cp["recommended"]][0]
                return dict(choice=other, comment="Use their structure")
            if len(cps) == 2:
                return dict(choice="revise", comment="Make it shorter")
            return dict(choice="continue", comment="")

        f = P.newrun(self.store, self.peerconfig(checkpoints=t.CHECKPOINTS[1]))
        s = self.peerrun(f, self.peerfake(votes=dict(claude="A", codex="B"), check="OBJECT"), ask=ask)
        kinds = [x["kind"] for x in self.pcalls]
        self.assertEqual(
            kinds,
            ["INDEPENDENT DRAFT"] * 2
            + ["BLIND REVIEW"] * 2
            + ["MERGE", "CHECK", "ANSWER OBJECTIONS", "REVISION FOR THE OWNER"],
        )
        letters = P.Run(f, print, threading.Event(), None).letters(0)
        self.assertEqual(cps[0]["recommended"], letters["A"])  # fewer must-fix problems
        self.assertEqual(self.pcalls[4]["name"], letters["B"])  # owner overrode the base
        self.assertIn("Use their structure", self.pcalls[4]["task"])
        self.assertIn("Make it shorter", self.pcalls[7]["task"])
        self.assertEqual(len(cps), 2)
        self.assertIn("Agreed text 8", (f / "Final.md").read_text("utf8"))
        self.assertEqual(set(s["owner"]), {"s1.base", "s1.owner0"})
        self.assertIn("Make it shorter", (f / "Decisions.md").read_text("utf8"))

    def test_peer_resume_budget_and_waiting(self):
        f = P.newrun(self.store, self.peerconfig())
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake(fail_at=3))
        s, _ = P.readrun(f)
        self.assertEqual((s["status"], len(s["results"])), ("stopped", 2))
        self.peerrun(f, self.peerfake())
        self.assertEqual(len(self.pcalls), 4)
        g = P.newrun(self.store, self.peerconfig(budget=3))
        with self.assertRaises(t.Stop):
            self.peerrun(g, self.peerfake())
        s, _ = P.readrun(g)
        self.assertTrue(s["reason"].startswith("Request budget reached"))
        P.allow_more(g, 5)
        self.peerrun(g, self.peerfake())
        self.assertEqual(P.readrun(g)[0]["status"], "complete")
        h = P.newrun(self.store, self.peerconfig(checkpoints="After every stage"))
        with self.assertRaises(P.Waiting):
            self.peerrun(h, self.peerfake(), ask=lambda cp: None)
        s, _ = P.readrun(h)
        self.assertEqual(s["status"], "waiting")
        self.peerrun(h, self.peerfake(), ask=lambda cp: dict(choice="continue", comment="Looks right"))
        self.assertEqual(len(self.pcalls), 0)  # nothing re-requested
        self.assertIn("Looks right", (h / "Decisions.md").read_text("utf8"))
        k = P.newrun(self.store, self.peerconfig(checkpoints="After every stage", wait=5))
        self.peerrun(k, self.peerfake(ask_q={"MERGE": "Database? A) Postgres (recommended) B) SQLite"}))
        self.assertIn("No answer in time", (k / "Open_Questions.md").read_text("utf8"))
        self.assertTrue(P.readrun(k)[0]["owner"]["s1.owner0"]["auto"])

    def test_peer_tampering(self):
        f = P.newrun(self.store, self.peerconfig())
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake(fail_at=3))
        t.write(f / P.readrun(f)[0]["results"][0]["file"], "edited")
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake())
        g = P.newrun(self.store, self.peerconfig())
        s = t.load(g / "status.json")
        s["settings"]["folder"] = True
        t.save(g / "status.json", s)
        with self.assertRaises(t.Stop):
            self.peerrun(g, self.peerfake())

    def test_peer_quick_changes(self):
        f = P.newrun(self.store, self.peerconfig(stages="Draft (quick): Write it", editor="claude"))
        self.peerrun(
            f,
            self.peerfake(
                review="CHANGES", ask_q={"FINAL AFTER REVIEW": "Which format? A) Table (recommended) B) List"}
            ),
        )
        self.assertEqual(
            [(x["name"], x["kind"]) for x in self.pcalls],
            [("claude", "INDEPENDENT DRAFT"), ("codex", "REVIEW"), ("claude", "FINAL AFTER REVIEW")],
        )
        self.assertIn("Agreed text 3", (f / "Final.md").read_text("utf8"))
        self.assertIn("Not answered", (f / "Open_Questions.md").read_text("utf8"))

    def test_quality_full_stage(self):
        c = self.peerconfig(quality="Quality")
        f = P.newrun(self.store, c)
        self.peerrun(
            f,
            self.peerfake(
                ranks=dict(claude="C, A, B, D", codex="C > B > A > D"),
                checks=["OBJECT", "OBJECT", "AGREE"],
                audits=dict(codex="FIX"),
            ),
        )
        kinds = [x["kind"] for x in self.pcalls]
        self.assertEqual(
            kinds,
            ["INDEPENDENT DRAFT"] * 2
            + ["SECOND INDEPENDENT DRAFT"] * 2
            + ["BLIND REVIEW"] * 2
            + ["MERGE", "CHECK", "ANSWER OBJECTIONS", "RECHECK", "ANSWER OBJECTIONS", "RECHECK"]
            + ["FINAL AUDIT"] * 2
            + ["CORRECTION AFTER AUDIT"],
        )
        lo, hi = P.estimate(c)
        self.assertTrue(lo <= len(kinds) <= hi)
        self.assertIn("Self-check", self.pcalls[0]["task"])
        self.assertIn("deliberately different", self.pcalls[2]["task"])
        for x in self.pcalls[4:6]:
            for letter in "ABCD":
                self.assertIn(f"VERSION {letter}", x["task"])
            self.assertNotIn("All criteria met", x["task"])  # self-checks are hidden from reviewers
            self.assertIn("Evidence rule", x["task"])
        base = P.Run(f, print, threading.Event(), None).letters(0)["C"]
        a = P.author(base)
        merge, check = self.pcalls[6], self.pcalls[7]
        self.assertEqual(merge["name"], a)
        self.assertEqual(merge["task"].count("WRITTEN BY YOU"), 2)
        self.assertNotEqual(check["name"], a)
        self.assertEqual([x["name"] for x in self.pcalls[8:12]], [a, check["name"], a, check["name"]])
        self.assertIn("ROUND 1: YOUR OBJECTIONS", self.pcalls[9]["task"])
        self.assertIn("ROUND 2: YOUR OBJECTIONS", self.pcalls[11]["task"])
        self.assertEqual({x["name"] for x in self.pcalls[12:14]}, set(t.AGENTS))
        self.assertEqual(self.pcalls[14]["name"], a)
        self.assertIn("AUDIT BY CODEX", self.pcalls[14]["task"])
        self.assertIn(f"Agreed text 15 by {a}", (f / "Final.md").read_text("utf8"))
        decisions = (f / "Decisions.md").read_text("utf8")
        for text in (
            "(Quality)",
            "round 2",
            "Audit scores from Claude",
            "Codex asked for fixes",
            "Corrections by",
        ):
            self.assertIn(text, decisions)

    def test_quality_owner_picks_among_four(self):
        cps = []

        def ask(cp):
            cps.append(cp)
            return dict(choice="codex2", comment="")

        f = P.newrun(self.store, self.peerconfig(quality="Quality", checkpoints=t.CHECKPOINTS[1]))
        self.peerrun(f, self.peerfake(ranks=dict(claude="A, B, C, D", codex="D, C, B, A")), ask=ask)
        self.assertEqual(len(cps), 1)
        self.assertEqual([o for o, _ in cps[0]["options"]], ["claude", "codex", "claude2", "codex2"])
        self.assertIn("Use Codex, version 2", [caption for _, caption in cps[0]["options"]])
        merge = [x for x in self.pcalls if x["kind"] == "MERGE"][0]
        self.assertEqual(merge["name"], "codex")
        self.assertIn("BASE: CODEX'S SECOND VERSION, WRITTEN BY YOU", merge["task"])
        self.assertEqual([x["kind"] for x in self.pcalls].count("CORRECTION AFTER AUDIT"), 0)
        self.assertIn("the owner chose Codex's second version", (f / "Decisions.md").read_text("utf8"))

    def test_quality_quick_and_older_runs(self):
        f = P.newrun(
            self.store, self.peerconfig(quality="Quality", stages="Draft (quick): Write it", editor="claude")
        )
        self.peerrun(f, self.peerfake())
        self.assertEqual(
            [(x["name"], x["kind"]) for x in self.pcalls],
            [
                ("claude", "INDEPENDENT DRAFT"),
                ("codex", "REVIEW"),
                ("claude", "FINAL AUDIT"),
                ("codex", "FINAL AUDIT"),
            ],
        )
        self.assertNotIn("All criteria met", self.pcalls[1]["task"])
        final = (f / "Final.md").read_text("utf8")
        self.assertIn("Deliverable by claude number 1", final)
        self.assertNotIn("Self-check", final)
        old = self.peerconfig()
        del old["quality"]  # a run saved before levels existed stays Standard
        g = P.newrun(self.store, old)
        self.peerrun(g, self.peerfake())
        self.assertEqual(len(self.pcalls), 6)
        self.assertIn("Peer, Standard", P.describe(old))

    def test_model_choices(self):
        cfg = self.peerconfig(claude_model="claude-fable-5-2")
        with mock.patch.object(c, "MODELS_FILE", self.root / "models.json"):
            m = c.models_for(cfg)
            self.assertEqual(m["claude"], "claude-fable-5-2")
            self.assertEqual(m["codex"], c.DEFAULT_MODELS["codex"])
            self.assertEqual(c.models_for(self.peerconfig())["claude"], c.DEFAULT_MODELS["claude"])
        with self.assertRaises(t.Stop):
            P.validate(self.peerconfig(claude_model="opus; rm -rf"))
        self.assertEqual(
            t.upgrade({k: v for k, v in cfg.items() if k not in ("claude_model", "codex_model")})[
                "claude_model"
            ],
            "",
        )

        def fake(version):
            def invoke(argv, folder, *rest):
                args = " ".join(map(str, argv[1:]))
                if args == "auth status --json":
                    return 0, '{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty"}', ""
                if args == "login status":
                    return 0, "Logged in using ChatGPT", ""
                if args == "--version":
                    return 0, (version if "claude" in str(argv[0]) else "codex-cli 0.180.0"), ""
                return (
                    0,
                    " ".join(
                        [
                            "--safe-mode",
                            "--tools",
                            "--strict-mcp-config",
                            "--permission-prompts",
                            "--resume",
                            "--no-session-persistence",
                            "--model",
                            "--disallowedTools",
                            "--effort",
                            "--json",
                            "--ephemeral",
                            "--ignore-user-config",
                            "--no-subagents",
                            "--sandbox",
                            "--skip-git-repo-check",
                        ]
                    ),
                    "",
                )

            return invoke

        lines = []
        models = dict(claude="claude-opus-5-6", codex="", claude_effort="max", codex_effort="")
        with mock.patch.object(c, "locate", side_effect=lambda n: Path("/x/" + n)):
            with mock.patch.object(c, "invoke", side_effect=fake("2.1.320 (Claude Code)")):
                with self.assertRaises(t.Stop):
                    c.check(["claude"], lines.append, models)
            with mock.patch.object(c, "invoke", side_effect=fake("2.1.360 (Claude Code)")):
                c.check(["claude", "codex"], lines.append, models)
        self.assertIn("model: claude-opus-5-6", lines[0])
        self.assertIn("CLI 2.1.360", lines[0])

    def test_brainstorm_and_content_templates(self):
        tpl = t.TEMPLATES["Brainstorm"]
        cfg = self.peerconfig(template="Brainstorm", stages=tpl["stages"], criteria=tpl["criteria"])
        f = P.newrun(self.store, cfg)
        self.peerrun(f, self.peerfake())
        merges = [x["task"] for x in self.pcalls if x["kind"] == "MERGE"]
        self.assertEqual(len(merges), 2)
        self.assertIn("keep every distinct idea", merges[0])  # merging must not drop ideas
        self.assertNotIn("keep every distinct idea", merges[1])
        self.assertEqual([s["title"] for s in P.parse_stages(tpl["stages"])], ["Ideas", "Shortlist"])
        content = P.parse_stages(t.TEMPLATES["Content"]["stages"])
        self.assertEqual(
            [(s["title"], s["quick"]) for s in content], [("Angles", False), ("Draft", False), ("Edit", True)]
        )

    def test_peer_parsing(self):
        st = P.parse_stages("1. Plan: Make a plan\n\n- Check (quick): Check it\n3) Write up: All of it")
        self.assertEqual(
            [(x["title"], x["quick"]) for x in st], [("Plan", False), ("Check", True), ("Write up", False)]
        )
        for bad in ("", "No colon here", "\n".join(f"S{i}: x" for i in range(9))):
            with self.assertRaises(t.Stop):
                P.parse_stages(bad)
        body = "## Final — the result\n# Paper\n## Questions for the owner (draft)\ninner\n## Methods\ntext\n## Decision log\n|x|\n## Questions for the owner\nNone."
        self.assertIn("## Methods", P.final_of(body))
        self.assertIn("inner", P.final_of(body))
        self.assertTrue(P.empty(P.section(body, "questions for the owner")))
        self.assertEqual(P.votes_of("**BASE: b**\nMUST_FIX_A: 3\nMUST-FIX B: 1"), ("B", 3, 1))
        self.assertEqual(P.verdict("nothing", "OBJECT"), "OBJECT")
        lo, hi = P.estimate(self.peerconfig(stages=t.TEMPLATES["Paper"]["stages"]))
        self.assertEqual((lo, hi), (14, 17))
        for name, tpl in t.TEMPLATES.items():
            P.validate(self.peerconfig(template=name, stages=tpl["stages"], criteria=tpl["criteria"]))

    def test_profiles_and_models(self):
        old = {k: v for k, v in self.config.items() if k not in t.PEER_KEYS}
        up = t.upgrade(old)
        self.assertEqual(up["checkpoints"], t.CHECKPOINTS[1])
        self.assertEqual(up["mode"], "Collaborate")
        with self.assertRaises(t.Stop):
            t.upgrade(old | {"surprise": 1})
        with mock.patch.object(c, "MODELS_FILE", self.root / "models.json"):
            self.assertEqual(c.load_models(), c.DEFAULT_MODELS)
            self.assertEqual(c.load_models()["claude_effort"], "high")
            c.save_models(dict(claude="opus", codex="", codex_effort="xhigh"))
            self.assertEqual(
                c.load_models(),
                dict(
                    claude="opus",
                    codex="",
                    gemini="",
                    claude_effort="",
                    codex_effort="xhigh",
                    gemini_effort="",
                ),
            )
            with self.assertRaises(t.Stop):
                c.save_models(dict(claude="opus", codex="", claude_effort="extreme"))
            with self.assertRaises(t.Stop):
                c.save_models(dict(claude="opus; rm", codex=""))
        a = c.command("claude", "bin", self.root, None, False, False, "opus", self.root)
        self.assertEqual(a[a.index("--model") + 1], "opus")
        self.assertIn("Read(./Team_Reviews/**)", a)
        self.assertEqual(a[a.index("--tools") + 1], "Read,Grep,Glob")
        a = c.command("claude", "bin", self.root, None, False, False)
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertNotIn("--model", a)
        a = c.command("codex", "bin", self.root, None, False, False, "gpt-6.3-astra", self.root)
        self.assertEqual(a[a.index("--model") + 1], "gpt-6.3-astra")
        self.assertNotIn("shell_tool", a)
        self.assertIn("read-only", a)
        self.assertIn("shell_tool", c.command("codex", "bin", self.root, None, False, False))
        self.assertEqual(c.version_of("codex-cli 0.177.1"), (0, 177, 1))
        events = "\n".join(
            json.dumps(e)
            for e in [
                {"type": "thread.started", "thread_id": str(uuid.uuid4())},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "fixture"}},
                {"type": "turn.completed", "usage": {}},
            ]
        )
        with mock.patch.object(c, "invoke", return_value=(0, events, "")) as inv:
            out = c.Service({"codex": "bin"}, threading.Event(), dict(claude="", codex="gpt-6.3-astra"))(
                "codex", "task", self.root, None, False, False, root=self.root
            )
            self.assertEqual(out[3], "gpt-6.3-astra (requested)")
        a = c.command("claude", "bin", self.root, None, False, False, "opus", None, "max")
        self.assertEqual(a[a.index("--effort") + 1], "max")
        a = c.command("codex", "bin", self.root, None, False, False, "", None, "xhigh")
        self.assertEqual(a[a.index("-c") + 1], 'model_reasoning_effort="xhigh"')
        self.assertNotIn("--effort", c.command("claude", "bin", self.root, None, False, False))
        with mock.patch.object(c, "invoke", return_value=(0, events, "")):
            out = c.Service({"codex": "bin"}, threading.Event(), dict(codex="", codex_effort="high"))(
                "codex", "task", self.root, None, False, False
            )
            self.assertEqual(out[3], "Codex default, effort high")
            self.assertEqual(inv.call_args[0][1], self.root)

    def test_peer_gui(self):
        try:
            import desk, tkinter as tk
        except ImportError:
            self.skipTest("tkinter is not installed")
        w = tk.Tk()
        w.withdraw()
        try:
            cfg = self.peerconfig()
            with mock.patch.object(desk.Desk, "startup", lambda d: d.fill(cfg, self.root, None)):
                d = desk.Desk(w)
                self.assertEqual(d.current(), cfg)
                d.v["claude_model"].set("Fable 5.2")
                d.v["codex_model"].set("my-codex-model")
                self.assertEqual(
                    (d.current()["claude_model"], d.current()["codex_model"]),
                    ("claude-fable-5-2", "my-codex-model"),
                )
                d.fill(cfg | dict(claude_model="claude-opus-5-6"), self.root, None)
                self.assertEqual(
                    (d.v["claude_model"].get(), d.v["codex_model"].get()), ("Opus 5.6", "Default")
                )
                d.fill(cfg, self.root, None)
                self.assertTrue(d.peerbox.winfo_manager())
                self.assertFalse(d.turnbox.winfo_manager())
                d.v["template"].set("Paper")
                d.template()
                self.assertEqual(d.current()["stages"], t.TEMPLATES["Paper"]["stages"])
                self.assertIn("14–17 requests", d.peerinfo["text"])
                with (
                    mock.patch.object(desk.kinds, "FILE", self.root / "my_kinds.json"),
                    mock.patch.object(desk.simpledialog, "askstring", return_value="My paper"),
                ):
                    d.v["template"].set(desk.KEEP)
                    d.template()
                    self.assertEqual(
                        (d.v["template"].get(), "My paper" in d.kinds_list()), ("My paper", True)
                    )
                d.v["mode"].set("Collaborate")
                d.mode()
                self.assertTrue(d.turnbox.winfo_manager())
                self.assertEqual(d.current()["claude"], t.V1_ROLES["claude"])
                d.v["mode"].set(t.PEER)
                d.mode()
                self.assertEqual(d.current()["claude"], "")
                f = P.newrun(self.store, d.current() | dict(checkpoints="Off"))
                self.peerrun(f, self.peerfake())
                d.reload(f)
                self.assertIn("FINAL RESULT", d.log.get("1.0", "end"))
                with mock.patch.object(desk.messagebox, "askyesno", return_value=True):
                    d.followup()
                self.assertEqual(len(d.current()["files"]), 2)
                cp = dict(
                    title="Stage 1 Plan: review",
                    lead="Recommended: accept.",
                    summary="text",
                    options=[("continue", "Accept"), ("revise", "Revise")],
                    recommended="continue",
                    wait=0,
                )
                box = dict(event=threading.Event(), answer=None)
                d.checkpoint(cp, box)
                w.update_idletasks()
                self.assertEqual(len(d.dialogs), 1)
                w.update_idletasks()
                self.assertLessEqual(w.winfo_reqwidth(), 1050)
                self.assertLessEqual(w.winfo_reqheight(), 810)
        finally:
            w.destroy()

    # ---------- Councils ----------
    FABLE = dict(provider="claude", model="claude-fable-5-2")
    ASTRA = dict(provider="codex", model="gpt-6.3-astra")
    OPUS = dict(provider="claude", model="claude-opus-5-6")
    NEON = dict(provider="gemini", model="gemini-4-neon")

    def councilrun(self, members, ask=None, fake=None, **k):
        cfg = self.peerconfig(quality="Quality", members=t.name_members(members)) | k
        P.validate(cfg)
        f = P.newrun(self.store, cfg)
        s = self.peerrun(f, self.peerfake(**(fake or {})), ask=ask)
        return f, s, cfg

    def test_council_with_an_adviser(self):
        members = [self.FABLE, self.ASTRA, self.OPUS | dict(role="advise", focus="Check the units")]
        same = "A, B, C, D"
        f, s, cfg = self.councilrun(members, fake=dict(ranks=dict(fable=same, astra=same, opus=same)))
        kinds = [(x["name"], x["kind"]) for x in self.pcalls]
        self.assertEqual(
            kinds[:7],
            [("fable", "INDEPENDENT DRAFT"), ("astra", "INDEPENDENT DRAFT")]
            + [("fable", "SECOND INDEPENDENT DRAFT"), ("astra", "SECOND INDEPENDENT DRAFT")]
            + [(n, "BLIND REVIEW") for n in ("fable", "astra", "opus")],
        )
        self.assertEqual([k for _, k in kinds[7:]], ["MERGE", "CHECK", "CHECK"] + ["FINAL AUDIT"] * 3)
        self.assertEqual((len(kinds), P.estimate(cfg)), (13, (13, 21)))
        advice = self.pcalls[6]["task"]
        for text in ("You are Opus 5.6, one of three", "You write no version", "none is yours"):
            self.assertIn(text, advice)
        self.assertIn("Missing from every version", advice)
        self.assertIn("Check the units", advice)
        self.assertNotIn("Missing from every version", self.pcalls[4]["task"])
        self.assertNotIn("Check the units", self.pcalls[4]["task"])
        author = kinds[7][0]
        self.assertEqual({n for n, _ in kinds[8:10]}, {"fable", "astra", "opus"} - {author})
        check = next(x for x in self.pcalls[8:10] if x["name"] == "opus")
        self.assertNotIn("WRITTEN BY YOU", check["task"])
        self.assertIn("Opus 5.6 passed it", (f / "Decisions.md").read_text("utf8"))
        self.assertTrue((f / "07_S1_Review_Opus.md").is_file())
        self.assertEqual(
            {r["key"] for r in s["results"] if ".check." in r["key"]},
            {f"s1.check.{n}" for n, _ in kinds[8:10]},
        )

    def test_council_majority_and_ties(self):
        members = [self.FABLE, self.ASTRA, self.OPUS | dict(role="advise")]
        asked = []

        def ask(cp):
            asked.append(cp)
            return dict(choice=cp["recommended"], comment="")

        on = dict(checkpoints=t.CHECKPOINTS[1])
        # two companies agree: settled without asking, even if the third member disagrees
        ranks = dict(fable="A, B, C, D", astra="B, C, D, A", opus="B, A, C, D")
        f, s, _ = self.councilrun(members, ask, dict(ranks=ranks), **on)
        b = P.Run(f, print, threading.Event(), None).letters(0)["B"]
        self.assertEqual((asked, self.pcalls[7]["name"]), ([], P.author(b)))
        self.assertIn("a majority of the council", (f / "Decisions.md").read_text("utf8"))
        # both Claude models against the other company: the owner decides
        ranks = dict(fable="A, B, C, D", astra="B, C, D, A", opus="A, B, C, D")
        f, s, _ = self.councilrun(members, ask, dict(ranks=ranks), **on)
        self.assertEqual([cp["key"] for cp in asked], ["s1.base"])
        self.assertIn("both come from Anthropic", asked[0]["lead"])
        self.assertEqual(len(asked[0]["options"]), 4)
        # three different favourites: the owner decides
        del asked[:]
        ranks = dict(fable="A, B, C, D", astra="B, C, D, A", opus="C, A, B, D")
        self.councilrun(members, ask, dict(ranks=ranks), **on)
        self.assertEqual(asked[0]["key"], "s1.base")
        self.assertEqual(self.pcalls[7]["kind"], "MERGE")

    def test_council_objections_go_only_to_who_raised_them(self):
        same = "A, B, C, D, E, F"
        f, s, cfg = self.councilrun(
            [self.FABLE, self.ASTRA, self.OPUS],
            fake=dict(ranks=dict(fable=same, astra=same, opus=same), checks=["AGREE", "OBJECT", "AGREE"]),
        )
        self.assertEqual(P.estimate(cfg), (15, 23))
        kinds = [x["kind"] for x in self.pcalls]
        self.assertEqual(kinds.count("INDEPENDENT DRAFT") + kinds.count("SECOND INDEPENDENT DRAFT"), 6)
        self.assertIn("VERSION F", self.pcalls[6]["task"])
        i = kinds.index("CHECK")
        self.assertEqual(kinds[i : i + 4], ["CHECK", "CHECK", "ANSWER OBJECTIONS", "RECHECK"])
        objector = self.pcalls[i + 1]["name"]
        self.assertEqual(self.pcalls[i + 3]["name"], objector)
        named = next(m["name"] for m in cfg["members"] if m["id"] == objector)
        self.assertIn(f"OBJECTIONS FROM {named.upper()}", self.pcalls[i + 2]["task"])
        self.assertEqual(self.pcalls[i + 2]["task"].count("OBJECTIONS FROM "), 1)
        self.assertEqual(s["status"], "complete")

    def test_council_quick_stage_resume_and_rules(self):
        members = t.name_members([self.FABLE, self.ASTRA, self.OPUS | dict(role="advise")])
        cfg = self.peerconfig(
            quality="Quality", members=members, stages="Check (quick): Check it", editor="codex"
        )
        self.assertEqual(P.estimate(cfg), (6, 8))
        f = P.newrun(self.store, cfg)
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake(fail_at=3))
        self.peerrun(f, self.peerfake(review="CHANGES"))
        self.assertEqual(
            [(x["name"], x["kind"]) for x in self.pcalls],
            [("opus", "REVIEW"), ("astra", "FINAL AFTER REVIEW")]
            + [(n, "FINAL AUDIT") for n in ("fable", "astra", "opus")],
        )
        self.assertEqual(self.pcalls[1]["task"].count("REVIEW BY "), 2)
        for wrong in (
            [self.FABLE],
            [self.FABLE, self.ASTRA | dict(role="advise")],
            [self.FABLE] * 6,
            [self.FABLE, dict(provider="other")],
            [self.FABLE, dict(provider="codex", model="x; rm")],
        ):
            with self.assertRaises(t.Stop):
                P.validate(cfg | dict(members=t.name_members(wrong)))
        twins = t.name_members([self.OPUS, self.OPUS, dict(provider="claude", model="claude-opus-5-5")])
        self.assertEqual(len({m["id"] for m in twins}), 3)
        self.assertEqual(len({m["name"] for m in twins}), 3)
        old = dict(cfg)  # a review saved before councils has no members list at all
        del old["members"]
        self.assertEqual([m["id"] for m in t.council(old)], ["claude", "codex"])
        self.assertEqual(len(P.validate(old)), 1)

    def test_gemini_member_is_sealed(self):
        same = "A, B, C, D"
        members = [self.FABLE, self.ASTRA, self.NEON | dict(role="advise")]
        f, _, cfg = self.councilrun(
            members, fake=dict(ranks=dict(fable=same, astra=same, neon=same)), folder=True, web=True
        )
        for x in self.pcalls:
            self.assertEqual("root" in x["kw"], x["name"] != "neon")
        task = next(x["task"] for x in self.pcalls if x["name"] == "neon")
        self.assertIn("Do not read other files", task)
        self.assertIn("No external search", task)
        notes = " ".join(P.recipients(cfg))
        self.assertIn("Anthropic, OpenAI and Google", notes)
        self.assertIn("Enable Telemetry", notes)
        self.assertNotIn("Google", " ".join(P.recipients(cfg | dict(members=[]))))
        # the command: every tool denied, for this run only, and the prompt on standard input
        a = c.command("gemini", "agy", self.root, None, False, False, "gemini-4-carbon", None, "xhigh")
        sealed = json.loads(a[a.index("--settings") + 1])
        self.assertEqual(sealed["toolPermission"], "strict")
        self.assertEqual(sealed["permissions"]["allow"], [])
        for action in ("read_file", "write_file", "read_url", "execute_url", "command", "mcp"):
            self.assertIn(action + "(*)", sealed["permissions"]["deny"])
        self.assertNotIn("--dangerously-skip-permissions", a)
        self.assertEqual(a[a.index("--effort") + 1], "high")  # Carbon has no xhigh
        sent = []

        def reply(status="SUCCESS", steps=()):
            lines = [dict(event="init", init=dict(model="gemini-4-neon", tools=["read_file"]))]
            lines += [dict(event="step_update", step_update=x) for x in steps]
            result = dict(status=status, response="Résumé", usage=dict(input_tokens=5, output_tokens=7))
            lines.append(
                dict(
                    event="result",
                    result=result | (dict(error="quota exceeded") if status == "ERROR" else {}),
                )
            )
            return "\n".join(json.dumps(x) for x in lines)

        def run(argv, folder, body="", cancel=None, timeout=40, extra=None):
            sent.append((folder, body))
            return 0, out, ""

        seats = c.member_settings(t.name_members(members))
        with (
            mock.patch.object(c, "invoke", run),
            mock.patch.object(c, "HERE", self.root),
            mock.patch.object(c, "managed_offline", lambda: False),
        ):
            svc = c.Service(dict(gemini="agy"), threading.Event(), members=seats)
            out = reply()
            body, key, usage, used = svc("neon", "Prüfe β\nline two", f, None, False, False)
            self.assertEqual((body, key, usage["output_tokens"]), ("Résumé", None, 7))
            self.assertIn("gemini-4-neon", used)
            folder, line = sent[0]
            self.assertEqual(list(folder.iterdir()), [])  # it starts in an empty folder
            self.assertEqual(line.count("\n"), 1)
            self.assertEqual(json.loads(line)["message"]["content"], "Prüfe β\nline two")
            denied = dict(
                step_type="tool", state="DONE", tool_info=dict(name="read_file", error=dict(type="denied"))
            )
            out = reply(steps=[denied])
            self.assertNotIn(c.TOOL_NOTE, svc("neon", "x", f, None, False, False)[3])
            out = reply(steps=[dict(step_type="tool", state="DONE", tool_name="web_search")])
            self.assertIn("used tools: web_search", svc("neon", "x", f, None, False, False)[3])
            out = reply("ERROR")
            with self.assertRaisesRegex(t.Stop, "usage, credits or rate limit"):
                svc("neon", "x", f, None, False, False)
            with self.assertRaises(t.Stop):
                svc("neon", "x", f, None, False, True)

    @staticmethod
    def agy(argv, folder, body="", cancel=None, timeout=40, extra=None, limit=191_985, lose=None):
        """Behaves like the Antigravity CLI: one turn per line, and a message that is too long loses its end."""
        out = [dict(event="init", init=dict(model="gemini-4-neon"))]
        for i, line in enumerate(body.splitlines()):
            data = json.loads(line)["message"]["content"].encode("utf8")
            text = data[: (lose or {}).get(i, limit)].decode("utf8", "ignore")
            code = re.search(r"The code is (\w+)\.$", text)
            last = "Closing words of the request" in text
            say = f"{code.group(1)}" if code else "Whole reply" if last else "What should I do?"
            out.append(
                dict(event="result", result=dict(status="SUCCESS", response=say, usage=dict(input_tokens=i)))
            )
        return 0, "\n".join(json.dumps(x) for x in out), ""

    def test_long_gemini_requests_arrive_whole(self):
        text = "".join(f"Zeile {i} — größer als β\n" for i in range(14_000)) + "Closing words of the request"
        for sample in (text, "ß" * 400_000 + "Closing words of the request", "x" * 160_000):
            parts, codes = c.agy_parts(sample)
            self.assertEqual(len(codes), len(parts) - 1)
            self.assertLess(max(len(x.encode("utf8")) for x in parts), 185_000)
            inner = [re.sub(r"\n\nEND OF PART .*$", "", x.split("\n\n", 1)[1], flags=re.S) for x in parts]
            self.assertEqual("".join(inner), sample)
        self.assertEqual(c.agy_parts("short"), (["short"], []))
        seat = c.member_settings(t.name_members([self.NEON | dict(role="draft")]))
        svc = c.Service(dict(gemini="agy"), threading.Event(), members=seat)
        ask = lambda: svc("neon", text, self.root, None, False, False)
        with (
            mock.patch.object(c, "HERE", self.root),
            mock.patch.object(c, "managed_offline", lambda: False),
        ):
            with mock.patch.object(c, "invoke", self.agy):
                self.assertEqual(ask()[0], "Whole reply")
            with mock.patch.object(c, "invoke", lambda *a: self.agy(*a, lose={1: 90_000})):
                with self.assertRaisesRegex(t.Stop, "part 2 of 3 was not confirmed") as e:
                    ask()
                self.assertTrue(e.exception.retry)
            with mock.patch.object(c, "agy_parts", lambda x: ([x], [])):  # how it failed before
                with mock.patch.object(c, "invoke", self.agy):
                    self.assertEqual(ask()[0], "What should I do?")
            checkpoint = json.dumps(dict(event="step_update", step_update=dict(step_type="checkpoint")))
            shortened = lambda *a: (0, checkpoint + "\n" + self.agy(*a)[1], "")
            with mock.patch.object(c, "invoke", shortened):
                self.assertIn(c.CUT_NOTE, ask()[3])

    def test_one_bad_reply_does_not_stop_a_review(self):
        def broken(times, connection=False):
            fake, n = self.peerfake(), [0]

            def svc(name, task, *a, **k):
                if len(self.pcalls) == 2 and n[0] < times:
                    n[0] += 1
                    if connection:
                        e = t.Stop("Codex stopped (1) — network or service connection.")
                        e.retry = True
                        raise e
                    return "A long and useful reply that forgets the last line. " * 5, None, {}, "offline"
                return fake(name, task, *a, **k)

            return svc

        with mock.patch.object(P, "RETRY_WAIT", 0):
            for connection in (False, True):
                f = P.newrun(self.store, self.peerconfig())
                s = self.peerrun(f, broken(1, connection))
                self.assertEqual((s["status"], len(s["results"])), ("complete", 6))
                f = P.newrun(self.store, self.peerconfig())
                with self.assertRaises(t.Stop) as e:
                    self.peerrun(f, broken(2, connection))
                self.assertIn("connection" if connection else "not complete, twice", str(e.exception))
                self.assertEqual(self.peerrun(f, self.peerfake())["status"], "complete")
        self.assertTrue(list(self.store.glob("*/Unfinished_*.txt")))

    def test_gemini_account_check(self):
        answers = {
            "login": (0, "", ""),
            "--help": (0, " ".join(c.AGY_FLAGS), ""),
            "models": (0, "gemini-4-neon", ""),
        }
        run = lambda argv, folder, body="", cancel=None, timeout=40: answers[argv[1]]
        lines = []
        with (
            mock.patch.object(c, "invoke", run),
            mock.patch.object(c, "HERE", self.root),
            mock.patch.object(c, "locate", lambda p: "agy"),
        ):
            seats = c.member_settings(t.name_members([self.NEON]))
            self.assertEqual(c.check_council(seats, lines.append), dict(gemini="agy"))
            self.assertIn("gemini-4-neon", lines[0])
            with self.assertRaisesRegex(t.Stop, "does not offer gemini-4-carbon"):
                c.check_council(
                    dict(x=dict(provider="gemini", model="gemini-4-carbon", effort="high")), print
                )
            answers["login"] = (1, "", "")
            with self.assertRaisesRegex(t.Stop, "agy login"):
                c.check_council(seats, print)

    def test_council_dialog(self):
        try:
            import tkinter as tk, desk

            w = tk.Tk()
        except Exception:
            self.skipTest("No display")
        w.withdraw()
        try:
            cfg = t.defaults() | dict(brief="x", members=t.name_members([self.FABLE, self.ASTRA]))
            with mock.patch.object(desk.Desk, "startup", lambda d: d.fill(cfg, self.root, None)):
                d = desk.Desk(w)
            d.council()
            form = d.councilform
            form["rows"][2][0].set("Opus 5.6")
            form["rows"][3][0].set("Gemini 4 Neon")
            form["preset"](False)
            form["save"]()
            self.assertEqual(
                [(m["name"], m["role"]) for m in d.current()["members"]],
                [
                    ("Fable 5.2", "draft"),
                    ("GPT-6.3 Astra", "draft"),
                    ("Opus 5.6", "advise"),
                    ("Gemini 4 Neon", "draft"),
                ],
            )
            self.assertIn("Opus 5.6 advises", d.peerinfo["text"])
            self.assertIn("4 members", d.counciltext["text"])
            w.update_idletasks()
            self.assertLessEqual(w.winfo_reqwidth(), 1050)
            self.assertLessEqual(w.winfo_reqheight(), 813)
        finally:
            w.destroy()

    # ---------- Continuing a project ----------
    def oldproject(self):
        """A project folder as people and agents leave it: revisions, an archive, handovers under several names."""
        root = self.root / "Garden sensor"
        now = time.time()
        for name, days, body in (
            ("Handoff_2026-12-01.md", 30, "# Handoff\nold state"),
            ("Codex_Review_19/HANDOFF.md", 3, "# Handoff\nReview done. Next: revision D."),
            ("Revision_D/Handover.md", 1, "# Handover\nRevision D is current. Next step: power budget."),
            ("Revision_D/Where_we_stopped.txt", 1.1, "Next steps for the enclosure\n- test the lid"),
            ("Design_RevC.md", 9, "design c"),
            ("Design_RevD.md", 1.2, "design d é"),
            ("inputs/D1_sensor.md", 60, "first reference"),
            ("inputs/D2_sensor.md", 60, "second reference"),
            ("Decisions.md", 2, "# Decisions\nCoin cell chosen because of size."),
            ("archive/Design_RevD.md", 0.5, "an archived copy that was touched last"),
            ("tools/build.py", 1, "print(1)"),
            ("figures/lid.png", 1, "not text"),
            ("api_token.txt", 1, "hidden"),
            (".git/config", 0.1, "x"),
            ("node_modules/a/README.md", 0.1, "x"),
        ):
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf8")
            os.utime(p, (now - days * 86400,) * 2)
        with zipfile.ZipFile(root / "Design_RevD.docx", "w") as z:
            z.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>design d</w:t></w:r></w:p></w:document>',
            )
        os.utime(root / "Design_RevD.docx", (now - 1.2 * 86400,) * 2)
        return root

    def test_scan_finds_where_a_project_was_left(self):
        import scan

        root = self.oldproject()
        s = scan.report(root)
        ticked = [f["file"] for k in ("results", "handovers", "latest") for f in s[k] if f["tick"]]
        self.assertEqual(
            ticked,
            ["Revision_D/Handover.md", "Revision_D/Where_we_stopped.txt", "Decisions.md", "Design_RevD.md"],
        )
        older = {f["file"]: f for f in s["older"]}
        self.assertEqual(older["Codex_Review_19/HANDOFF.md"]["newer"], "Revision_D/Handover.md")
        self.assertIn("Design_RevC.md", older)
        self.assertIn("archive/Design_RevD.md", older)  # archived, although it was touched last
        self.assertIn("same document", older["Design_RevD.docx"]["note"])
        self.assertEqual(
            {f["file"] for f in s["rest"]} & {"inputs/D1_sensor.md", "inputs/D2_sensor.md"},
            {"inputs/D1_sensor.md", "inputs/D2_sensor.md"},
        )
        everything = json.dumps(s)
        for hidden in ("api_token", ".git", "node_modules"):
            self.assertNotIn(hidden, everything)
        self.assertTrue(s["found"])
        self.assertEqual(s["last"]["file"], "tools/build.py")  # not the archived copy
        m = scan.project_map(root)
        self.assertLess(m.index("Revision_D/Handover.md"), m.index("Older versions"))
        self.assertGreater(m.index("Design_RevC.md"), m.index("Older versions"))
        self.assertIn("figures/lid.png", m)
        self.assertNotIn("api_token", m)
        self.assertEqual(m, scan.project_map(root))
        empty = self.root / "Empty"
        empty.mkdir()
        self.assertFalse(scan.report(empty)["found"])

    def test_continue_from_the_window(self):
        try:
            import tkinter as tk, desk

            w = tk.Tk()
        except Exception:
            self.skipTest("No display")
        w.withdraw()
        try:
            with mock.patch.object(desk.Desk, "startup", lambda d: d.fill(t.defaults(), self.root, None)):
                d = desk.Desk(w)
            root = self.oldproject()
            d.continue_from(root)
            c1 = d.current()
            self.assertTrue(c1["continuing"] and c1["folder"])
            self.assertEqual(c1["files"][0], "Revision_D/Handover.md")
            self.assertIn("Found 4 files", d.status["text"])
            self.assertIn("PROJECT MAP", P.prepare(root, c1)[1])
            w.update_idletasks()
            self.assertLessEqual(w.winfo_reqwidth(), 1050)
            self.assertLessEqual(w.winfo_reqheight(), 813)
        finally:
            w.destroy()

    def test_version_families(self):
        import scan

        same = (
            "Claims_v2.md",
            "Claims v3 final.md",
            "claims_2026-12-20.md",
            "Claims (1).md",
            "Claims_RevB.md",
            "sub/Claims - Copy.md",
        )
        self.assertEqual({scan.family(x) for x in same}, {"claims"})
        for a, b in (
            ("D1_x.md", "D2_x.md"),
            ("Section 1.md", "Section 2.md"),
            ("a/README.md", "b/README.md"),
        ):
            self.assertNotEqual(scan.family(a), scan.family(b))
        self.assertEqual(scan.family("Run_A/README.md"), scan.family("Run_A/README.md"))

    def test_continue_a_project_and_leave_a_handover(self):
        root = self.oldproject()
        b, call, wait, out = self.bridge(
            self.peerfake(ask_q=dict(BRIEF="1. Which step? A) power (recommended) B) lid"))
        )
        self.addCleanup(b.shutdown)
        root = str(root)
        s = call("scan", root=root)
        files = [f["file"] for k in ("results", "handovers", "latest") for f in s[k] if f["tick"]]
        c1 = call("continue", root=root, files=files, goal="")["config"]
        c1 |= dict(quality="Standard", members=[])
        self.assertTrue(c1["continuing"] and c1["folder"])
        self.assertIn("has not named a next step", c1["brief"])
        shown = call("preview", root=root, config=c1)
        self.assertIn("PROJECT MAP", shown["content"])
        self.assertIn("names and dates of the files", " ".join(shown["warnings"]))
        folder = call("start", root=root, config=c1, token=shown["token"])["folder"]
        # with no step named, the briefing asks the owner before anything is drafted
        m = wait(lambda m: m.get("event") == "ask")
        self.assertEqual(m["key"], "s0.owner0")
        self.assertEqual([x["kind"] for x in self.pcalls], ["ACCESS CHECK"] * 0 + ["READING"] * 2 + ["BRIEF"])
        self.assertEqual(m["questions"][0]["options"], ["power", "lid"])
        self.assertEqual(m["questions"][0]["recommended"], 0)
        call("answer", key=m["key"], choice="continue", comment="Do the power budget")
        n = out.lines.index(m) + 1
        while True:
            m = wait(lambda m: m.get("event") in ("ask", "done"), n)
            n = out.lines.index(m) + 1
            if m["event"] == "done":
                break
            call("answer", key=m["key"], choice=m["recommended"])
        self.assertIsNone(m["error"])
        first = self.pcalls[0]
        self.assertIn("already under way", first["task"])
        self.assertIn("open every current file", first["task"])
        self.assertIn("Next step: power budget", first["task"])
        self.assertEqual(first["kw"]["root"], Path(root).resolve())
        for x in self.pcalls[3:]:  # everything after the briefing works from the brief and the answer
            self.assertIn("BRIEF AGREED WITH THE OWNER", x["task"])
            self.assertIn("Do the power budget", x["task"])
        info = call("run", folder=folder)
        self.assertEqual(info["files"][:3], ["Final.md", "Handover.md", "Brief.md"])
        stage = lambda i: call("file", folder=folder, name=f"Stage_{i}_Result.md").split("\n\n", 1)[1]
        self.assertEqual(call("file", folder=folder, name="Final.md"), stage(1))
        self.assertIn(stage(2).strip(), call("file", folder=folder, name="Handover.md"))
        # the next session starts from that handover
        again = call("scan", root=root)
        self.assertEqual(
            [(Path(f["file"]).name, f["tick"]) for f in again["results"][:2]],
            [("Handover.md", True), ("Final.md", True)],
        )
        named = call(
            "continue", root=root, files=files, goal="Finish the lid\nwith two screws", folder=False
        )["config"]
        self.assertEqual((named["title"], named["folder"]), ("Finish the lid", False))
        self.assertIn("with two screws", named["brief"])
        with self.assertRaises(t.Stop):
            call("continue", root=root, files=[], folder=False)

    # ---------- the briefing, access and guidance ----------
    LINE = "The pump must run for eight hours on one coin cell without a warning."

    def briefed(self, **k):
        t.write(self.root / "Pump_notes.md", f"# Pump\n\nshort\n{self.LINE}\nend")
        return self.peerconfig(**dict(briefing=True, folder=True, checkpoints=t.CHECKPOINTS[1], files=[]) | k)

    def test_briefing_asks_before_anything_is_drafted(self):
        fake = self.peerfake(
            wants="- `Pump_notes.md` — the limits\n- missing.md\n- ../outside.md",
            ask_q=dict(
                BRIEF="1. **How long may it be?**\n   - a) One page **(recommended)**\n   - b) Ten pages\n2. Who reads it?"
            ),
        )
        asked = []

        def ask(cp):
            asked.append(cp)
            if len(asked) == 1:
                self.assertEqual(
                    [x["kind"] for x in self.pcalls], ["ACCESS CHECK"] * 2 + ["READING"] * 2 + ["BRIEF"]
                )
                self.assertEqual([x["kw"].get("effort") for x in self.pcalls[:3]], ["low", "low", None])
                return dict(choice="revise", comment="Leave out the housing")
            return dict(
                choice="continue",
                comment="One page. The board reads it",
                files=["Pump_notes.md", "sneaky.md"],
            )

        f = P.newrun(self.store, self.briefed())
        s = self.peerrun(f, fake, ask=ask)
        self.assertEqual(s["status"], "complete")
        self.assertEqual([cp["key"] for cp in asked], ["s0.owner0", "s0.owner1"])
        q = asked[0]["questions"]
        self.assertEqual(
            q[0], dict(text="How long may it be?", options=["One page", "Ten pages"], recommended=0)
        )
        self.assertEqual((q[1]["text"], q[1]["options"]), ("Who reads it?", []))
        self.assertEqual([x["file"] for x in asked[0]["files"]], ["Pump_notes.md"])
        self.assertIn("Leave out the housing", self.pcalls[5]["task"])
        later = self.pcalls[6:]
        self.assertEqual(later[0]["kind"], "INDEPENDENT DRAFT")
        for x in later:
            self.assertIn("one page, version 6", x["task"])
            self.assertIn("The board reads it", x["task"])
            self.assertIn("DOCUMENT  Pump_notes.md", x["task"])  # the owner agreed to share it with everyone
        self.assertIn("one page, version 6", (f / "Brief.md").read_text("utf8"))
        self.assertNotIn("Files for everyone", (f / "Brief.md").read_text("utf8"))
        self.assertIn("opened the project's files", (f / "Decisions.md").read_text("utf8"))
        self.assertTrue(P.readrun(f)[0]["added"])
        t.write(f / "Added_materials.md", "changed")
        with self.assertRaises(t.Stop):
            P.Run(f, print, threading.Event(), None)
        lo, hi = P.estimate(self.briefed())
        self.assertEqual((lo - 6, hi - 7), (5, 6))

    def test_more_files_than_fit_are_opened_by_the_members(self):
        names = [f"note_{i:02}.md" for i in range(45)]
        for x in names:
            t.write(self.root / x, f"start of {x} " + "word " * 1800)
        t.write(self.root / "big.md", "big one " * 50_000)
        cfg = self.briefed(files=["big.md"] + names, members=[])
        _, text, own = P.prepare_all(self.root, cfg)
        self.assertEqual(own[0][0], "big.md")  # too long, and the files after it still go in
        self.assertIn("DOCUMENT  note_00.md", text)
        self.assertLess(len(text), P.PASTE_LIMIT)
        self.assertEqual(len(own) + text.count("DOCUMENT  "), 46)
        with self.assertRaises(t.Stop) as e:
            P.prepare(self.root, cfg | dict(folder=False))
        self.assertIn("read the project folder", str(e.exception))
        with self.assertRaises(t.Stop):
            P.prepare(self.root, cfg | dict(files=[f"x{i}.md" for i in range(101)]))
        fake = self.peerfake()
        listing = " ".join(rel for rel, _ in own)

        def svc(name, task, *a, **k):
            got = fake(name, task, *a, **k)
            if self.pcalls[-1]["kind"] == "READING" and name == "claude":  # reports every file at once
                return (got[0].replace("read by claude", listing),) + got[1:]
            return got

        seen = []
        f = P.newrun(self.store, cfg)
        self.assertEqual(P.readrun(f)[0]["own"], [rel for rel, _ in own])
        self.peerrun(f, svc, ask=lambda cp: seen.append(cp) or dict(choice="continue", comment=""))
        kinds = [(x["name"], x["kind"]) for x in self.pcalls]
        self.assertEqual(
            kinds[2:6],
            [("claude", "READING"), ("codex", "READING"), ("codex", "MORE READING"), ("claude", "BRIEF")],
        )
        self.assertIn("- big.md", self.pcalls[4]["task"].split("which the owner chose")[1])
        self.assertIn("did not report reading big.md", seen[0]["lead"])
        self.assertNotIn("Claude did not", seen[0]["lead"])
        for x in self.pcalls[2:]:
            self.assertIn("FILES TO OPEN YOURSELF", x["task"])
        b, call, wait, out = self.bridge(fake)
        self.addCleanup(b.shutdown)
        gem = cfg | dict(members=t.name_members([dict(provider=p, role="draft") for p in t.COMPANIES]))
        shown = call("preview", root=str(self.root), config=gem)
        self.assertIn("Too long to send as text", shown["warnings"][0])
        self.assertIn("Gemini cannot open files", shown["warnings"][0])
        g = P.newrun(self.store, gem | dict(checkpoints="Off"))
        self.peerrun(g, self.peerfake())
        for x in self.pcalls:
            if x["kind"] != "ACCESS CHECK":
                self.assertEqual("FILES TO OPEN YOURSELF" in x["task"], x["name"] != "gemini")
                self.assertEqual("FILES YOU DO NOT GET" in x["task"], x["name"] == "gemini")
                self.assertIn("- big.md", x["task"])

    def test_work_waits_until_every_member_can_open_the_files(self):
        tries = iter(["COULD NOT OPEN. rejected: blocked by policy"] * 2)
        fake = self.peerfake(access=dict(codex=lambda: next(tries, None)))
        seen = []

        def ask(cp):
            seen.append(cp["key"])
            if cp["key"].startswith("s0.files"):
                self.assertNotIn("INDEPENDENT DRAFT", [x["kind"] for x in self.pcalls])
                self.assertIn("blocked by policy", cp["summary"])
                return dict(choice="retry", comment="")
            return dict(choice="continue", comment="")

        f = P.newrun(self.store, self.briefed())
        self.assertEqual(self.peerrun(f, fake, ask=ask)["status"], "complete")
        self.assertEqual(seen, ["s0.files.codex", "s0.files1.codex", "s0.owner0"])
        # going on with the text only: that member gets no folder in any later request
        fake = self.peerfake(access=dict(codex=lambda: "COULD NOT OPEN"))
        f = P.newrun(self.store, self.briefed())
        go = lambda cp: dict(choice="text" if cp["key"].startswith("s0.files") else "continue", comment="")
        self.peerrun(f, fake, ask=go)
        rest = [x for x in self.pcalls if x["kind"] != "ACCESS CHECK"]
        self.assertEqual({(x["name"], "root" in x["kw"]) for x in rest}, {("claude", True), ("codex", False)})
        # unattended: it stops before any drafting and tries again on resume
        tries = iter(["COULD NOT OPEN"])
        fake = self.peerfake(access=dict(codex=lambda: next(tries, None)))
        f = P.newrun(self.store, self.briefed(checkpoints="Off"))
        with self.assertRaises(t.Stop) as e:
            self.peerrun(f, fake)
        self.assertIn("cannot open the files", str(e.exception))
        self.assertEqual({x["kind"] for x in self.pcalls}, {"ACCESS CHECK"})
        self.assertEqual(self.peerrun(f, fake)["status"], "complete")
        # a guess is not proof
        self.assertFalse(P.Run.proved("## Line\nThe pump must run for a day.", self.LINE))
        self.assertTrue(P.Run.proved(f"> **{self.LINE}**", self.LINE))

    def test_codex_tries_the_other_windows_sandbox(self):
        fake = self.peerfake()

        class Service:
            sandbox = "unelevated"

            def __call__(me, name, task, *a, **k):
                if "ACCESS CHECK" in task and name == "codex" and me.sandbox == "unelevated":
                    return "## Line\nCOULD NOT OPEN\nEND_REVIEW", None, {}, "offline"
                return fake(name, task, *a, **k)

        f = P.newrun(self.store, self.briefed(checkpoints="Off"))
        svc = Service()
        self.assertEqual(self.peerrun(f, svc)["status"], "complete")
        self.assertEqual((svc.sandbox, P.readrun(f)[0]["sandbox"]), ("elevated", "elevated"))

    def test_codex_sandbox_setting_and_web_pages(self):
        home = self.root / "codexhome"
        home.mkdir()
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
            with mock.patch.object(c, "WINDOWS", False):
                self.assertEqual(c.codex_sandbox(), "")
            with mock.patch.object(c, "WINDOWS", True):
                self.assertEqual(c.codex_sandbox(), "unelevated")
                for text, want in (
                    ('model = "x"\n[windows]\nsandbox = "elevated"\n[tui]\n', "elevated"),
                    ('[other]\nsandbox = "elevated"\n', "unelevated"),
                    ("[windows]\nsandbox = 'unknown'\n", "unelevated"),
                ):
                    t.write(home / "config.toml", text)
                    self.assertEqual(c.codex_sandbox(), want)
        a = c.command("codex", "codex", self.root, None, False, False, root=self.root, sandbox="unelevated")
        self.assertIn('windows.sandbox="unelevated"', a)
        self.assertIn("read-only", a)
        self.assertNotIn(
            "windows.sandbox", " ".join(c.command("codex", "codex", self.root, None, False, False))
        )
        a = c.command("claude", "claude", self.root, None, False, True, root=self.root)
        self.assertEqual(a[a.index("--tools") + 1], "Read,Grep,Glob,WebSearch,WebFetch")
        self.assertNotIn("WebFetch", c.command("claude", "claude", self.root, None, False, False))

    def test_owner_guidance_reaches_every_later_request(self):
        f = P.newrun(self.store, self.peerconfig(stages="Plan: Plan it\nText: Write it"))
        fake = self.peerfake()

        def svc(name, task, *a, **k):
            got = fake(name, task, *a, **k)
            n = len(self.pcalls)
            if n == 2:
                P.add_note(f, "At most 20 claims")
            if n == 6:  # during the last check of stage 1, after its final was written
                P.add_note(f, "Keep the hardware first")
            return got

        s = self.peerrun(f, svc)
        kinds = [x["kind"] for x in self.pcalls]
        self.assertEqual(
            kinds[4:8], ["MERGE", "CHECK", "REVISION WITH THE OWNER'S GUIDANCE", "INDEPENDENT DRAFT"]
        )
        self.assertEqual(kinds.count("REVISION WITH THE OWNER'S GUIDANCE"), 1)
        for i, x in enumerate(self.pcalls):
            self.assertEqual("At most 20 claims" in x["task"], i >= 2)
            self.assertEqual("Keep the hardware first" in x["task"], i >= 6)
            self.assertNotIn("\0", x["task"])
        self.assertEqual([r["notes"] for r in s["results"]][:8], [0, 0, 1, 1, 1, 1, 2, 2])
        self.assertIn("Agreed text 7", (f / "Stage_1_Result.md").read_text("utf8"))
        with self.assertRaises(t.Stop):
            P.add_note(f, "Too late")

    def test_guidance_while_a_question_is_open_and_after_a_stop(self):
        f = P.newrun(self.store, self.peerconfig(checkpoints="After every stage"))

        def ask(cp):
            P.add_note(f, "Shorter")
            return dict(choice="continue", comment="")

        self.peerrun(f, self.peerfake(), ask=ask)
        self.assertEqual(self.pcalls[-1]["kind"], "REVISION WITH THE OWNER'S GUIDANCE")
        self.assertIn("Agreed text 7", (f / "Final.md").read_text("utf8"))
        # a comment on a later stage does not rewrite an earlier one when the review resumes
        f = P.newrun(self.store, self.peerconfig(stages="Plan: Plan it\nText: Write it"))
        with self.assertRaises(t.Stop):
            self.peerrun(f, self.peerfake(fail_at=8))
        P.add_note(f, "Shorter")
        n = [x["key"] for x in P.readrun(f)[0]["results"]]
        s = self.peerrun(f, self.peerfake())
        self.assertEqual([x["key"] for x in s["results"]][: len(n)], n)
        self.assertFalse(any("s1.guide" in x["key"] for x in s["results"]))
        self.assertIn("Shorter", self.pcalls[0]["task"])

    def test_restarting_a_step_with_a_comment(self):
        f = P.newrun(self.store, self.peerconfig())
        fake, redo, stop = self.peerfake(), threading.Event(), threading.Event()
        both = P.Either(stop, redo)

        def svc(name, task, *a, **k):
            if len(self.pcalls) == 1 and not P.owner_notes(f):
                P.add_note(f, "Only the lid")
                redo.set()
            if both.is_set():
                raise t.Stop("Stopped by user.")
            return fake(name, task, *a, **k)

        s = P.run(f, lambda _: None, stop, service=svc, redo=redo)
        self.assertEqual((s["status"], len(s["results"])), ("complete", 6))
        self.assertNotIn("Only the lid", self.pcalls[0]["task"])
        self.assertIn("Only the lid", self.pcalls[1]["task"])

    def test_questions_are_split_for_the_app(self):
        text = (
            "1. **Is the pump driven from the shared clock?**\n   - (a) Not confirmed: keep it out **(recommended)**\n   - (b) Yes\n     and file it\n"
            "2. Size? A) 20 claims B) 34 claims (recommended)\n3. Which name\n   do you like?"
        )
        got = P.split_questions(text)
        self.assertEqual([len(q["options"]) for q in got], [2, 2, 0])
        self.assertEqual([q["recommended"] for q in got], [0, 1, None])
        self.assertEqual(got[0]["options"][1], "Yes and file it")
        self.assertEqual((got[1]["text"], got[1]["options"]), ("Size?", ["20 claims", "34 claims"]))
        self.assertEqual(got[2]["text"], "Which name do you like?")
        self.assertEqual(P.split_questions("None"), [])
        why = P.split_questions(
            "1. Which?\n   a) Drop it (recommended; it needs a test first)\n   b) Keep it (cheaper)"
        )[0]
        self.assertEqual(
            (why["recommended"], why["options"]),
            (0, ["Drop it (it needs a test first)", "Keep it (cheaper)"]),
        )

    def test_growth_is_reported_to_the_owner(self):
        long = (
            lambda n: "## Final\n"
            + "word " * n
            + "\n## Responses to objections\nx\n## Questions for the owner\nNone\n"
            + "filler " * 20
            + "\nEND_REVIEW"
        )
        fake = self.peerfake(checks=["OBJECT"])

        def svc(name, task, *a, **k):
            got = fake(name, task, *a, **k)
            size = dict(MERGE=300, **{"ANSWER OBJECTIONS": 900}).get(self.pcalls[-1]["kind"])
            return (long(size),) + got[1:] if size else got

        seen = []
        f = P.newrun(self.store, self.peerconfig(checkpoints=t.CHECKPOINTS[1]))
        self.peerrun(f, svc, ask=lambda cp: seen.append(cp) or dict(choice=cp["recommended"], comment=""))
        self.assertIn("It grew from 1 to 4 thousand characters", seen[-1]["lead"])
        merge = next(x["task"] for x in self.pcalls if x["kind"] == "MERGE")
        self.assertIn("Stay at or below that", merge)
        self.assertIn("goes beyond it", next(x["task"] for x in self.pcalls if x["kind"] == "CHECK"))

    def test_scan_prefers_documents_over_tools_and_what_a_handover_names(self):
        root, now = self.root / "Patch", time.time()
        for name, hours, body in (
            ("00_START_HERE.md", 1, "# Start here\nCurrent: 14_Current_Set.md and 03_Basics_we_need.md"),
            ("14_Current_Set.md", 30, "x" * 18_000),
            ("03_Basics_we_need.md", 400, "x" * 9_000),
            ("Review_19/01_Review.md", 26, "# Review\n" + "x" * 52_000),
            ("Rev_D/01_Application_D.md", 25, "x" * 170_000),
            ("Joint/review.py", 5, "print(1)"),
            ("Joint/README.md", 5, "# The tool\nhow to use"),
            ("Joint/runs/a/status.json", 5, "{}"),
            ("Joint/runs/a/01_Proposal.md", 5, "old tool output"),
            ("tools/build.js", 1, "x"),
            ("tools/README.md", 90, "x"),
        ) + tuple((f"{i:02}_Note.md", 40 + i, "x" * 20_000) for i in range(5, 11)):
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            t.write(p, body)
            os.utime(p, (now - hours * 3600,) * 2)
        import scan

        s = scan.scan(root)
        got = [f["file"] for k in ("handovers", "latest") for f in s[k] if f.get("tick")]
        self.assertEqual(got[0], "00_START_HERE.md")
        for want in (
            "14_Current_Set.md",
            "03_Basics_we_need.md",
            "Review_19/01_Review.md",
            "05_Note.md",
            "10_Note.md",
        ):
            self.assertIn(want, got)
        self.assertFalse([f for f in got if f.startswith(("Joint", "tools"))])
        shown = scan.report(root)
        self.assertTrue(all(f.get("tool") for f in shown["rest"] if f["file"].startswith(("Joint", "tools"))))
        self.assertFalse(any(f.get("tool") for f in shown["latest"]))

    # ---------- your own kinds of work, and the setup of a round ----------
    def test_own_kinds_of_work(self):
        import kinds

        with mock.patch.object(kinds, "FILE", self.root / "my_kinds.json"):
            self.assertEqual(kinds.load(), {})
            stages, criteria = "Plan: The test plan.\nCheck (quick): Gaps.", "Each test has a pass limit."
            self.assertEqual(kinds.save("  Bench   test plan ", stages, criteria), "Bench test plan")
            kinds.save(
                "bench test plan", stages + "\nLast: List open points.", criteria
            )  # same name, new text
            self.assertEqual(list(kinds.load()), ["bench test plan"])
            self.assertEqual(list(kinds.every())[-1], "bench test plan")
            for name, st in (
                ("", stages),
                ("Paper", stages),
                ("other", stages),
                ("x" * 41, stages),
                ("Ok", "no colon"),
            ):
                with self.assertRaises(t.Stop):
                    kinds.save(name, st, "")
            with self.assertRaises(t.Stop):
                kinds.remove("Missing")
            kinds.remove("bench test plan")
            self.assertEqual(kinds.load(), {})
            t.write(kinds.FILE, "{ damaged")
            self.assertEqual(kinds.load(), {})
            with self.assertRaises(t.Stop):  # never write over a list that could not be read
                kinds.save("Plan", stages, criteria)
            self.assertEqual(kinds.FILE.read_text("utf8"), "{ damaged")
        # a review keeps its own stages, so it opens after its kind of work was removed or renamed
        f = P.newrun(self.store, self.peerconfig(template="Bench test plan"))
        self.assertEqual(P.readrun(f)[0]["settings"]["template"], "Bench test plan")

    def test_proposed_stages_are_read_and_checked(self):
        import kinds

        good = "Here you go.\n## Stages\n1. **Needs**: What it must do.\n\n- Test plan: All tests.\n3) Check (quick): Gaps.\n## Criteria\n- Every test has a limit.\n- No invented data."
        got = kinds.parse(good)
        self.assertEqual(
            got["stages"], "Needs: What it must do.\nTest plan: All tests.\nCheck (quick): Gaps."
        )
        self.assertEqual(got["criteria"], "Every test has a limit. No invented data.")
        for bad in ("", "## Stages\nPlan: x", "## Criteria\nGood", "## Stages\nno colon\n## Criteria\nGood"):
            with self.assertRaises(t.Stop):
                kinds.parse(bad)
        self.assertEqual(
            kinds.parse(kinds.prompt("A", "B").split("EXAMPLE, for a paper\n")[1].split("\n\nReply")[0])[
                "stages"
            ],
            t.TEMPLATES["Paper"]["stages"],
        )

    def test_bridge_kinds_and_setup(self):
        import kinds

        seen = []

        def helper(name, task, folder, session, native, web, root=None):
            if "You set up a council" not in task:
                return fake(name, task, folder, session, native, web)
            seen.append(
                dict(
                    name=name, task=task, folder=folder, empty=not list(folder.iterdir()), web=web, root=root
                )
            )
            return "## Stages\nTests: All tests.\n## Criteria\nEach has a limit.", None, {}, "m, effort high"

        fake = self.peerfake()
        b, call, wait, out = self.bridge(helper)
        self.addCleanup(b.shutdown)
        root = str(self.root)
        with mock.patch.object(kinds, "FILE", self.root / "my_kinds.json"):
            hello = call("hello")
            self.assertEqual((hello["protocol"], hello["kinds"]), (9, {}))
            self.assertEqual(hello["continuing"], t.CONTINUE)
            cfg = self.peerconfig(checkpoints="After every stage", quality="Standard", files=["résumé.md"])
            begin = lambda c: call(
                "start", root=root, config=c, token=call("preview", root=root, config=c)["token"]
            )
            folder = begin(cfg)["folder"]
            wait(lambda m: m.get("event") == "ask")
            # everything below happens while that review is open
            got = call(
                "propose",
                name="Test plan",
                about="For a pump",
                member=dict(provider="claude", model="claude-opus-5-6"),
            )
            self.assertEqual((got["stages"], got["by"]), ("Tests: All tests.", "Opus 5.6"))
            one = seen[0]
            self.assertIn("For a pump", one["task"])
            self.assertNotIn("Fixture β64", one["task"])  # typed words only
            self.assertTrue(one["empty"] and not one["web"] and one["root"] is None)
            self.assertFalse(one["folder"].exists())
            self.assertIsNone(b.helper)
            kept = call("kinds", save=dict(name="Test plan", stages=got["stages"], criteria=got["criteria"]))
            self.assertEqual((kept["name"], list(kept["kinds"])), ("Test plan", ["Test plan"]))
            now = call("setup", folder=folder)
            self.assertEqual(now["settings"]["brief"], cfg["brief"])
            self.assertEqual([m["name"] for m in now["members"]], ["Claude", "Codex"])
            self.assertEqual((now["config"]["files"], now["level"]), (["résumé.md"], "Standard"))
            nxt = now["config"] | dict(template="Test plan", stages=got["stages"], checkpoints="Off")
            shown = call("preview", root=root, config=nxt)
            self.assertIn("still running", shown["warnings"][0])
            second = call("start", root=root, config=nxt, token=shown["token"])
            self.assertTrue(second["queued"])
            self.assertEqual(call("setup", folder=folder)["settings"]["stages"], cfg["stages"])  # untouched
            self.assertEqual(call("setup", folder=second["folder"])["settings"]["template"], "Test plan")
            self.assertEqual(call("kinds", remove="Test plan")["kinds"], {})
            n = len(out.lines)
            ask = next(m for m in reversed(out.lines) if m.get("event") == "ask")
            call("answer", key=ask["key"], choice=ask["recommended"])
            wait(lambda m: m.get("event") == "done" and m["folder"] == second["folder"], n)
            self.assertEqual(call("run", folder=second["folder"])["status"], "complete")
            self.assertNotIn("still running", " ".join(call("preview", root=root, config=nxt)["warnings"]))
        old = t.newrun(self.store, self.config)  # a turn-mode review from before councils
        turn = call("setup", folder=str(old))
        self.assertEqual((turn["peer"], turn["mode"], turn["config"]["mode"]), (False, "Collaborate", t.PEER))

    # ---------- several projects at once, and usage limits ----------
    def test_projects_run_side_by_side(self):
        fake = self.peerfake()
        b, call, wait, out = self.bridge(fake)
        self.addCleanup(b.shutdown)
        roots = [self.root, self.root / "Second", self.root / "Third"]
        for x in roots[1:]:
            x.mkdir()
        cfg = self.peerconfig(checkpoints="After every stage", files=[])

        def begin(root):
            d = call("preview", root=str(root), config=cfg)
            return call("start", root=str(root), config=cfg, token=d["token"]), d

        # an older page sees one review at a time
        one, _ = begin(roots[0])
        two, d = begin(roots[1])
        self.assertEqual((one["queued"], two["queued"], d["busy"]), (False, True, True))
        call("queue", remove=two["folder"])
        self.assertEqual(call("parallel"), 3)
        two, d = begin(roots[1])
        self.assertEqual((two["queued"], d["busy"]), (False, False))
        self.assertIn("share the limits", " ".join(d["warnings"]))
        again, d = begin(roots[1])  # the same project still takes one at a time
        self.assertEqual((again["queued"], d["busy"]), (True, True))
        self.assertIn("Another round of this project", d["warnings"][0])
        for x in (one, two):
            wait(lambda m: m.get("event") == "ask" and m["folder"] == x["folder"])
        run = [m for m in out.lines if m.get("event") == "queue"][-1]["running"]
        self.assertEqual({(m["project"], m["asks"]) for m in run}, {(roots[0].name, True), ("Second", True)})
        # both ask the same question, so an answer has to name its review
        key = next(m for m in out.lines if m.get("event") == "ask")["key"]
        with self.assertRaises(t.Stop):
            b.do_answer(key, "continue")
        with self.assertRaises(t.Stop):
            b.do_stop()
        call("answer", key=key, choice="continue", folder=two["folder"])
        wait(lambda m: m.get("event") == "done" and m["folder"] == two["folder"])
        self.assertTrue(call("run", folder=one["folder"])["live"])
        wait(
            lambda m: m.get("event") == "ask" and m["folder"] == again["folder"]
        )  # the next round began by itself
        call("stop", folder=again["folder"])
        wait(lambda m: m.get("event") == "done" and m["folder"] == again["folder"])
        call("answer", key=key, choice="continue")  # only one is left, so this is clear again
        wait(lambda m: m.get("event") == "done" and m["folder"] == one["folder"])
        self.assertEqual(call("run", folder=one["folder"])["status"], "complete")
        self.assertEqual((b.jobs, b.pending), ({}, {}))

    def test_a_review_in_another_window_is_recognized(self):
        b, call, wait, out = self.bridge(self.peerfake())
        f = P.newrun(self.store, self.peerconfig())
        s = t.load(f / "status.json")
        s["status"] = "running"
        t.save(f / "status.json", s)
        self.assertFalse(call("run", folder=str(f))["elsewhere"])  # it crashed: resume is offered
        with t.lock(self.store):
            self.assertTrue(call("run", folder=str(f))["elsewhere"])
            self.assertTrue(call("runs", root=str(self.root))[0]["elsewhere"])
            with self.assertRaisesRegex(t.Stop, "another Areopagus window"):
                b.do_resume_preview(str(f))
        self.assertFalse(t.held(self.store))
        self.assertFalse(t.held(self.root))

    def test_a_usage_limit_is_waited_out(self):
        for said, waits in (
            ("You've hit your session limit · resets 3:45pm", True),
            ("You've hit your weekly limit · resets Mon 9am", True),
            ("You've hit your Opus limit · resets 3:45pm", True),
            ("API Error: Repeated 529 Overloaded errors", True),
            ("Credit balance is too low", False),
            ("You've hit your monthly spend limit", False),
        ):
            reply = json.dumps(dict(subtype="success", is_error=True, result=said))
            with self.assertRaises(t.Stop) as e:
                c.decode("claude", 1, reply, "", False, None)
            self.assertEqual((e.exception.limit, e.exception.said), (waits, said))
        for said, waits in (
            ("You've hit your usage limit. Upgrade to Pro or try again at Mar 20th, 2027 3:36 PM.", True),
            ("something odd happened", False),
        ):
            with self.assertRaises(t.Stop) as e:
                c.decode("codex", 1, "", said, False, None)
            self.assertEqual(e.exception.limit, waits)
        self.assertIn("something odd happened", str(e.exception))
        fake, left, f = self.peerfake(), [3], P.newrun(self.store, self.peerconfig())
        seen = []

        def svc(name, task, *a, **k):
            if len(self.pcalls) == 3 and left[0]:
                left[0] -= 1
                e = t.Stop("Claude stopped (1) — usage, credits or rate limit.")
                e.limit, e.said = True, "You've hit your session limit · resets 3:45pm"
                raise e
            return fake(name, task, *a, **k)

        def pause(me, seconds):
            seen.append(t.load(f / "status.json")["pause"])

        with mock.patch.object(P.Run, "pause", pause):
            s = self.peerrun(f, svc)
        self.assertEqual((s["status"], len(s["results"]), len(s["attempts"])), ("complete", 6, 6))
        self.assertEqual(len(seen), 3)
        self.assertIn("resets 3:45pm", seen[0]["said"])
        self.assertNotIn("pause", s)
        # it does not wait for ever, and Stop ends the wait
        left[0], f = 99, P.newrun(self.store, self.peerconfig())
        self.pcalls.clear()
        with mock.patch.object(P, "LIMIT_LONGEST", -1), self.assertRaises(t.Stop):
            self.peerrun(f, svc)
        stop = threading.Event()
        threading.Timer(0.4, stop.set).start()
        with self.assertRaises(t.Stop):
            P.run(f, lambda _: None, stop, service=svc)
        self.assertNotIn("pause", P.readrun(f)[0])

    # ---------- Desktop app bridge ----------
    def bridge(self, fake):
        """A Bridge with synthetic replies: call(cmd, ...) returns the reply data, events collects the rest."""
        import bridge as B

        class Out:
            def __init__(self):
                self.lines, self.cond = [], threading.Condition()

            def write(self, x):
                with self.cond:
                    self.lines.append(json.loads(x))
                    self.cond.notify_all()

            def flush(self):
                pass

        out = Out()
        b = B.Bridge(out)
        for target, value in (
            (mock.patch.object(c, "check", lambda *a, **k: {}), None),
            (mock.patch.object(c, "managed_offline", lambda: False), None),
            (mock.patch.object(c, "Service", lambda *a, **k: fake), None),
            (mock.patch.object(B, "RECENT", self.root / "recent.json"), None),
        ):
            target.start()
            self.addCleanup(target.stop)
        ids = iter(range(1, 1000))

        def call(cmd, **k):
            i = next(ids)
            b.handle(json.dumps(dict(id=i, cmd=cmd) | k))
            r = wait(lambda m: m.get("id") == i)
            if not r["ok"]:
                raise t.Stop(r["error"])
            return r["data"]

        def wait(test, start=0):
            with out.cond:
                got = out.cond.wait_for(lambda: next((m for m in out.lines[start:] if test(m)), None), 15)
            self.assertTrue(got, "No message in time")
            return got

        return b, call, wait, out

    def test_bridge(self):
        fake = self.peerfake(votes=dict(claude="A", codex="B"))
        b, call, wait, out = self.bridge(fake)
        self.addCleanup(b.shutdown)
        root = str(self.root)
        hello = call("hello")
        self.assertIn("Proposal", hello["templates"])
        self.assertEqual(hello["defaults"], t.defaults())
        cfg = self.peerconfig(checkpoints=t.CHECKPOINTS[1])
        self.assertEqual(call("add_files", root=root, files=["résumé.md"])["files"][0]["file"], "résumé.md")
        outside = call("add_files", root=root, files=[__file__, "missing.md"])
        self.assertEqual((outside["files"], len(outside["errors"])), ([], 2))
        shown = call("preview", root=root, config=cfg)
        self.assertIn("Fixture β64", shown["content"])
        self.assertIn("Anthropic and OpenAI", shown["warnings"][0])
        with self.assertRaises(t.Stop):  # nothing starts without the token of what was shown
            call("start", root=root, config=cfg | dict(brief="Something else"), token=shown["token"])
        self.assertEqual((self.pcalls, call("runs", root=root)), ([], []))
        started = call("start", root=root, config=cfg, token=shown["token"])
        folder = started["folder"]
        ask = wait(lambda m: m.get("event") == "ask")
        self.assertEqual((ask["key"], ask["folder"]), ("s1.base", folder))
        info = call("run", folder=folder)
        self.assertTrue(info["live"] and info["status"] == "waiting" and len(info["votes"]) == 2)
        self.assertNotEqual(info["votes"][0]["order"], info["votes"][1]["order"])
        # a second review waits in the queue
        second = call(
            "start",
            root=root,
            config=cfg | dict(checkpoints="Off"),
            token=call("preview", root=root, config=cfg | dict(checkpoints="Off"))["token"],
        )
        self.assertTrue(second["queued"])
        with self.assertRaises(t.Stop):
            call("answer", key="s9.base", choice="claude")
        with self.assertRaises(t.Stop):
            call("answer", key="s1.base", choice="other")
        call("answer", key="s1.base", choice=ask["recommended"], comment="Keep it short")
        done = wait(lambda m: m.get("event") == "done" and m["folder"] == folder)
        self.assertIsNone(done["error"])
        wait(lambda m: m.get("event") == "done" and m["folder"] == second["folder"])
        info = call("run", folder=folder)
        self.assertEqual((info["status"], info["done"], info["live"]), ("complete", 6, False))
        self.assertEqual(info["files"][0], "Final.md")
        self.assertEqual(info["owner"]["s1.base"]["comment"], "Keep it short")
        self.assertIn("Agreed text", call("file", folder=folder, name="Final.md"))
        for name in ("../../résumé.md", "status.json", "C:/x.md"):
            with self.assertRaises(t.Stop):
                call("file", folder=folder, name=name)
        with self.assertRaises(t.Stop):
            call("run", folder=root)
        follow = call("followup", folder=folder)
        self.assertEqual(
            (len(follow["config"]["files"]), follow["config"]["brief"]), (3, "")
        )  # sources, final and notes
        self.assertEqual({r["status"] for r in call("runs", root=root)}, {"complete"})
        name = call("save_profile", root=root, config=cfg)
        saved = call("profile", root=root, name=name)["config"]
        self.assertEqual([m["name"] for m in saved["members"]], ["Claude", "Codex"])
        self.assertEqual(saved | dict(members=[]), cfg)
        self.assertIn(name, call("open", root=root)["profiles"])

    def test_bridge_pause_resume_and_stop(self):
        b, call, wait, out = self.bridge(self.peerfake())
        self.addCleanup(b.shutdown)
        root = str(self.root)
        cfg = self.peerconfig(checkpoints="After every stage", budget=5)
        begin = lambda c: call(
            "start", root=root, config=c, token=call("preview", root=root, config=c)["token"]
        )
        folder = begin(cfg)["folder"]
        done = wait(lambda m: m.get("event") == "done")
        self.assertIn("budget reached", done["error"])
        r = call("resume_preview", folder=folder)
        self.assertTrue(r["need_more"] and r["done"] == 5)
        with self.assertRaises(t.Stop):
            call("resume", folder=folder, token="old", more=3)
        n = len(out.lines)
        call("resume", folder=folder, token=r["token"], more=3)
        wait(lambda m: m.get("event") == "ask", n)
        call("answer", key="s1.owner0")  # answer later: the review pauses
        self.assertTrue(wait(lambda m: m.get("event") == "done", n)["waiting"])
        self.assertEqual(call("run", folder=folder)["status"], "waiting")
        n = len(out.lines)
        call("resume", folder=folder, token=call("resume_preview", folder=folder)["token"])
        wait(lambda m: m.get("event") == "ask", n)
        call("stop")
        wait(lambda m: m.get("event") == "done", n)
        self.assertEqual(call("run", folder=folder)["done"], 6)  # finished replies are kept
        with self.assertRaises(t.Stop):
            call("stop")

    def test_long_requests_are_fitted_to_each_member(self):
        (self.root / "Notes.md").write_text("NOTES " + "n" * 200_000, "utf8")
        council = [
            dict(id="claude", name="Claude", provider="claude", model="", role="draft", focus=""),
            dict(id="codex", name="Codex", provider="codex", model="", role="draft", focus=""),
            dict(id="gemini", name="Gemini", provider="gemini", model="", role="advise", focus=""),
        ]
        fake = self.peerfake(ranks=dict(claude="A, B, C, D", codex="A, B, C, D", gemini="A, B, C, D"))
        long, wordy = dict(claude=90_000, codex=190_000), [1]

        def writes(name, task, *a, **k):
            body, *rest = fake(name, task, *a, **k)
            if "DRAFT" in self.pcalls[-1]["kind"]:
                body = body.replace("## Assumptions", "z" * long[name] + "\n## Assumptions", 1)
            if self.pcalls[-1]["kind"] == "BLIND REVIEW":
                body = body.replace("fine", "fine " * wordy[0], 1)
            return (body, *rest)

        def run():
            cfg = self.peerconfig(
                members=council, quality="Quality", files=["Notes.md"], folder=True, briefing=False
            )
            folder = P.newrun(self.store, cfg)
            s = self.peerrun(folder, writes)
            self.assertEqual((s["status"], s.get("reason")), ("complete", None))
            return {(x["name"], x["kind"]): x["task"] for x in self.pcalls}

        got = run()
        for who, whole in (("claude", True), ("codex", False), ("gemini", True)):
            task = got[who, "BLIND REVIEW"]
            self.assertEqual("NOTES nnn" in task, whole)
            self.assertEqual("PROJECT FILES TO OPEN YOURSELF" in task, not whole)
            self.assertEqual(task.count("z" * 1000 + "\n"), 4)  # every version is there in full
            self.assertNotIn("\0", task)
        self.assertIn("- Notes.md  |  about 201 thousand characters", got["codex", "BLIND REVIEW"])
        wordy[0] = 40_000  # with the reviews, more than one request can hold: the last ranked versions go
        with mock.patch.dict(P.clients.ROOM, codex=(800_000, 1_000_000), claude=(800_000, 1_000_000)):
            run()
        merge = [x["task"] for x in self.pcalls if x["kind"] == "MERGE"][-1]
        self.assertIn("Left out, because this request is long", merge)
        self.assertTrue(700_000 < len(merge) < 1_000_000, len(merge))
        wordy[0] = 1
        with mock.patch.dict(P.clients.ROOM, gemini=(500_000, 500_000)):
            with self.assertRaisesRegex(t.Stop, "too long for Gemini: 56[0-9] thousand characters, and 500"):
                run()

    def test_long_requests_ask_for_the_large_window(self):
        c = P.clients
        seen = []

        def run(argv, folder, body="", cancel=None, timeout=40, extra=None):
            seen.append((argv, extra))
            raise t.Stop("enough")

        svc = c.Service(dict(claude="claude", codex="codex"), threading.Event(), dict(claude="", codex=""))
        with mock.patch.object(c, "invoke", run), mock.patch.object(c, "managed_offline", lambda: False):
            for name, chars in (("claude", 1000), ("claude", 900_000), ("codex", 1000), ("codex", 900_000)):
                with self.assertRaises(t.Stop):
                    svc(name, "x" * chars, self.root, None, False, False)
        self.assertEqual([bool(e) for _, e in seen], [False, True, False, False])
        self.assertEqual(seen[1][1]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"], "1000000")
        self.assertEqual(["model_context_window=872000" in a for a, _ in seen], [False, False, False, True])
        for model, small in (
            ("claude-opus-4-6", True),
            ("claude-sonnet-4-5", True),
            ("claude-opus-4-8", False),
            ("claude-fable-5-2", False),
            ("claude-opus-5-6", False),
        ):
            self.assertEqual(c.room("claude", model) == c.SMALL_ROOM, small, model)
        for model, small in (
            ("gpt-5.5", True),
            ("gpt-5.6-sol", False),
            ("gpt-6.3-astra", False),
            ("", False),
        ):
            self.assertEqual(c.room("codex", model) == c.SMALL_ROOM, small, model)

    def test_drawn_pages_become_files(self):
        import bridge

        page = (
            '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>Three looks &amp; more: été</title></head>\n'
            "<body><script>\nconst a = `x`;\n\tdocument.body.append(a)\n</script></body>\n</html>"
        )
        fake = self.peerfake()

        def draws(name, task, *a, **k):
            body, *rest = fake(name, task, *a, **k)
            if name == "claude":
                body = body.replace(
                    "END_REVIEW", f"\n```html\n{page}\n```\n\n```html\n<p>Only a part</p>\n```\nEND_REVIEW"
                )
            return (body, *rest)

        b, call, wait, out = self.bridge(draws)
        self.addCleanup(b.shutdown)
        root, cfg = str(self.root), self.peerconfig()
        folder = Path(
            call("start", root=root, config=cfg, token=call("preview", root=root, config=cfg)["token"])[
                "folder"
            ]
        )
        wait(lambda m: m.get("event") == "done")
        kept = call("run", folder=str(folder))["pages"]
        self.assertEqual(
            [x["title"] for x in kept], ["Three looks & more: été"]
        )  # in several replies, kept once
        path = folder / "Pages" / kept[0]["file"]
        self.assertRegex(path.name, r"^\d\d_Three_looks_more_ete\.html$")
        text = path.read_text("utf8")
        self.assertIn("default-src 'none'", text)
        self.assertEqual(text.replace(P.SEALED, "").strip(), page)
        opened = []
        with mock.patch.object(bridge, "show", opened.append):
            call("page", folder=str(folder), code=page.replace("\t", "    "))  # as the app shows it
            call("page", folder=str(folder), file=path.name)
            for bad in (dict(code=page + "x"), dict(file="../status.json"), {}):
                with self.assertRaises(t.Stop):
                    call("page", folder=str(folder), **bad)
        self.assertEqual(opened, [path, path])
        path.unlink()  # a review of an earlier version has no such files yet
        b.searched.clear()
        self.assertEqual(call("run", folder=str(folder))["pages"], kept)
        self.assertTrue(P.seal("<html><body></body></html>").startswith("<html><head><meta"))

    def test_everything_the_owner_said_is_kept_and_shown(self):
        b, call, wait, out = self.bridge(self.peerfake())
        self.addCleanup(b.shutdown)
        root, cfg = str(self.root), self.peerconfig(
            checkpoints="After every stage", stages="Plan: Plan it\nText: Write it"
        )
        folder = call("start", root=root, config=cfg, token=call("preview", root=root, config=cfg)["token"])[
            "folder"
        ]
        ask = wait(lambda m: m.get("event") == "ask")
        typed = dict(note="Half a thou", own=[], pick=[])
        call("draft", folder=folder, key=ask["key"], value=typed)
        call("draft", folder=folder, key="guide", value=dict(note="Later"))
        self.assertEqual(
            call("run", folder=folder)["drafts"], {ask["key"]: typed, "guide": dict(note="Later")}
        )
        call("note", folder=folder, text="At most 20 claims")
        call("note", folder=folder, text="At most 20 claims", restart=True)  # sent twice, kept once
        call("answer", key=ask["key"], choice=ask["recommended"], comment="It is\nclearer")
        wait(lambda m: m.get("event") == "ask" and m["key"] != ask["key"])
        info = call("run", folder=folder)
        self.assertEqual(info["drafts"], {})
        answer, note = info["said"]  # both within a second here, so their order is the one they are listed in
        self.assertEqual(note["id"], "note1")
        self.assertEqual(
            (note["kind"], note["text"], note["where"][:5]), ("comment", "At most 20 claims", "Stage")
        )
        self.assertGreater(note["used"], 1)
        self.assertEqual(
            (answer["title"], answer["text"], answer["auto"]), (ask["title"], "It is\nclearer", False)
        )
        self.assertEqual(answer["chose"], dict(ask["options"])[ask["recommended"]])
        self.assertIn("your review", call("file", folder=folder, name=answer["question"]).splitlines()[0])
        kept = call("file", folder=folder, name="Your_Notes.md")
        for x in ("At most 20 claims", "It is\nclearer", "You chose: " + answer["chose"]):
            self.assertEqual(kept.count(x), 1)
        self.assertEqual([x["folder"] for x in call("notes", root=root)], [folder])
        with self.assertRaises(t.Stop):
            call("draft", folder=folder, key="../x", value=typed)
        # a review of an earlier version has no titles in its answers; they are read from its files
        path = Path(folder) / "status.json"
        s = t.load(path)
        for v in s["owner"].values():
            del v["title"], v["chose"]
        old = P.said(Path(folder), s)[0]
        self.assertEqual((old["title"], old["chose"]), ("Stage 1: Plan — your review", answer["chose"]))

    def test_a_reloaded_page_gets_the_running_reviews_back(self):
        b, call, wait, out = self.bridge(self.peerfake())
        self.addCleanup(b.shutdown)
        call("parallel")
        cfg = self.peerconfig(checkpoints="After every stage")
        one = call(
            "start",
            root=str(self.root),
            config=cfg,
            token=call("preview", root=str(self.root), config=cfg)["token"],
        )
        ask = wait(lambda m: m.get("event") == "ask")
        out.lines.clear()
        call("parallel")  # what a page sends when it opens
        got = {m["event"]: m for m in out.lines if m.get("event")}
        self.assertEqual(got["ask"], ask)
        self.assertEqual([x["folder"] for x in got["queue"]["running"]], [one["folder"]])

    def test_window_serves_only_its_own_page(self):
        import http.client, window as W

        server = W.serve([0])
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.02), daemon=True).start()
        self.addCleanup(server.shutdown)
        here, key = f"127.0.0.1:{server.server_port}", {"X-Areopagus": server.key, "X-Page": "a"}

        def ask(path, method="GET", body=None, **headers):
            line = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
            self.addCleanup(line.close)
            line.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
            return line.getresponse()

        hello = json.dumps(dict(id=7, cmd="hello"))
        for r in (
            ask("/"),
            ask("/?key=wrong"),
            ask("/events"),
            ask("/send", "POST", hello),
            ask("/send", "POST", hello, X_Areopagus="wrong"),
            ask("/send", "POST", hello, Origin="https://example.com", **key),
            ask("/?key=" + server.key, Host="example.com"),
        ):
            self.assertEqual(r.status, 403)
        r = ask("/?key=" + server.key)
        page, rules = r.read().decode("utf8"), r.getheader("Content-Security-Policy")
        nonce = re.search(r"script-src 'nonce-([^']+)'", rules)[1]
        self.assertEqual(page.count(f'nonce="{nonce}"'), 2)  # the page itself and what lets it run here
        self.assertNotIn("LOCAL_SETTINGS", page)
        self.assertLess(page.index(server.key), page.index('<script type="module"'))
        stream = ask("/events", **key)
        self.assertEqual(ask("/send", "POST", hello, Origin="http://" + here, **key).status, 200)
        while not (line := stream.readline().strip()):
            pass
        self.assertEqual(json.loads(line)["data"]["protocol"], 9)
        self.assertEqual(json.loads(ask("/state", **key).read()), dict(open=True))
        self.assertEqual(ask("/show", "POST", str(self.root), **key).status, 400)  # not a saved review
        ask("/events", **key | {"X-Page": "b"})  # the newest page wins
        self.assertEqual(stream.read().strip(), b"")

    def test_window_ends_when_its_page_is_closed(self):
        import window as W

        now = [1000.0]
        with mock.patch.object(W.time, "monotonic", lambda: now[0]):
            link = W.Link()
            first = link.join("a")
            link.write("x")
            self.assertEqual(first.get_nowait(), "x")
            second = link.join("b")
            self.assertIsNone(first.get_nowait())
            link.leave(first)  # the old page is gone, the new one stays
            link.goodbye("a")
            now[0] += 1000
            self.assertFalse(link.over(True) or link.over(False))
            link.goodbye("b")
            link.leave(second)
            self.assertFalse(link.over(True))
            link.join("c")  # a reload comes back in time
            now[0] += W.RETURN + 1
            self.assertFalse(link.over(False))
            link.goodbye("c")
            now[0] += W.RETURN + 1
            self.assertTrue(link.over(True))  # closed for good: a running review stops safely
            link = W.Link()
            link.leave(link.join("d"))  # the browser failed without a goodbye
            now[0] += W.LONELY + 1
            self.assertEqual((link.over(True), link.over(False)), (False, True))

    def test_bridge_process(self):
        """The real process: ASCII-only messages, clean end when the app closes its input."""
        path = Path(__file__).resolve().parent / "bridge.py"
        ask = (
            json.dumps(dict(id=1, cmd="add_files", root=str(self.root), files=["résumé.md"])) + "\nnot json\n"
        )
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(path)],
            input=ask.encode("ascii"),
            capture_output=True,
            timeout=30,
        )
        one, two = r.stdout.decode("ascii").splitlines()
        self.assertEqual(json.loads(one)["data"]["files"][0]["file"], "résumé.md")
        self.assertFalse(json.loads(two)["ok"])
        self.assertEqual(r.returncode, 0)

    # ----- files sent once, project notes and edits -----
    def test_edits_are_put_in_or_refused(self):
        text = "# Plan\n\nThe pump uses “5 V” and\ntwo valves.\n\nSpare part.\n\nEnd. The end."
        block = lambda old, new: f"<<<FIND\n{old}\n<<<WITH\n{new}\n<<<END\n"
        tail = "## Change log\nlisted\n## Questions for the owner\nNone"
        out = P.put_in(
            text,
            "## Edits\n"
            + block('uses "5 V" and two valves', "uses 9 V and one valve")
            + "\n"
            + block("Spare part.", "")
            + tail,
        )
        self.assertEqual(P.final_of(out), "# Plan\n\nThe pump uses 9 V and one valve.\n\nEnd. The end.")
        self.assertEqual(P.section(out, "change log"), "listed")
        self.assertEqual(P.questions(out), "")
        self.assertIn("> uses 9 V and one valve", P.section(out, P.CHANGES))
        self.assertNotIn("Changes applied", P.without(out, P.CHANGES))
        # headings inside an edit do not end the Final or the other sections
        inside = P.put_in(text, "## Edits\n" + block("# Plan", "# Plan\n## Objections\nnone yet") + tail)
        self.assertTrue(P.final_of(inside).startswith("# Plan\n## Objections"))
        self.assertTrue(P.final_of(inside).endswith("The end."))
        # the complete text is always accepted, and so is a reply without changes
        self.assertEqual(P.final_of(P.put_in(text, "## Final\nA new plan\n" + tail)), "A new plan")
        self.assertEqual(P.final_of(P.put_in(text, "## Edits\nNone\n" + tail)), text)
        for reply, why in (
            (block("The end", "x") + tail, None),
            ("## Edits\n" + block("no such line", "x"), "edit 1 has no clear place: it is not in the text"),
            ("## Edits\n" + block("nd", "x"), "it occurs"),
            ("## Edits\n" + block("", "x"), "names no passage"),
            ("## Edits\n" + block("Spare part.", "a") + block("part.", "b"), "overlap"),
            ("## Edits\n<<<FIND\nSpare part.\n<<<WITH\nx\n", "not complete"),
            ("## Edits\nI changed the pump.\n" + tail, "not in the form"),
            ("I changed the pump.\n" + tail, "neither edits nor"),
        ):
            if why:
                with self.assertRaisesRegex(t.Stop, why):
                    P.put_in(text, reply)
            else:
                self.assertIn("End. x.", P.final_of(P.put_in(text, reply)))
        with self.assertRaisesRegex(t.Stop, "not the complete text"):
            P.put_in(text * 100, "## Final\nAs before, with the edits.\n" + tail)

    def longfake(self, answers, **k):
        """Drafts of about 9,000 characters; answers: kind -> the reply to it, one after the other."""
        fake = self.peerfake(**k)

        def svc(name, task, *a, **kw):
            body, *rest = fake(name, task, *a, **kw)
            kind = self.pcalls[-1]["kind"]
            if kind in ("INDEPENDENT DRAFT", "MERGE"):
                long = "\n".join(f"Line {i} stays as it is." for i in range(400))
                body = body.replace("## Assumptions", long + "\n## Assumptions", 1).replace(
                    "## Decisions", long + "\n## Decisions", 1
                )
            if answers.get(kind):
                body = answers[kind].pop(0) + "\nEND_REVIEW"
            return (body, *rest)

        return svc

    def test_long_texts_are_revised_with_edits(self):
        edit = "## Edits\n<<<FIND\nLine 7 stays as it is.\n<<<WITH\nLine 7 is new.\n<<<END\n## Responses to objections\n| x | conceded | y |\n## Questions for the owner\nNone"
        bad = edit.replace("Line 7 stays", "Line 7000 stays")
        for first, asked in ((edit, 1), (bad, 2)):
            f = P.newrun(self.store, self.peerconfig(quality="Quality", members=[]))
            fake = self.longfake({"ANSWER OBJECTIONS": [first]}, checks=["OBJECT", "AGREE"])
            s = self.peerrun(f, fake)
            self.assertEqual(s["status"], "complete")
            tasks = [x["task"] for x in self.pcalls if x["kind"] == "ANSWER OBJECTIONS"]
            self.assertEqual(len(tasks), asked)
            self.assertIn("<<<FIND", tasks[0])
            self.assertNotIn("## Final — the complete revised deliverable", tasks[0])
            recheck = next(x["task"] for x in self.pcalls if x["kind"] == "RECHECK")
            if asked == 1:
                final = (f / "Final.md").read_text("utf8")
                self.assertIn("Line 6 stays as it is.\nLine 7 is new.\nLine 8 stays as it is.", final)
                self.assertNotIn("Changes applied", final)
                self.assertIn("ROUND 1: THE CHANGES", recheck)
                self.assertEqual(recheck.count("Line 7 is new."), 2)  # in the text and among the changes
            else:  # nothing is guessed: the member writes the whole text
                self.assertNotIn("<<<FIND", tasks[1])
                self.assertIn("## Final — the complete revised deliverable", tasks[1])
                self.assertTrue(list(f.glob("Unfinished_*.txt")))
                self.assertEqual(len(s["results"]), len({r["key"] for r in s["results"]}))
        short = P.newrun(self.store, self.peerconfig())
        self.peerrun(short, self.peerfake(check="OBJECT"))
        self.assertFalse([x for x in self.pcalls if "<<<FIND" in x["task"]])

    def test_project_files_are_sent_once_to_each_member(self):
        (self.root / "Notes.md").write_text("NOTES " + "n" * 30_000, "utf8")
        cfg = self.peerconfig(files=["Notes.md"], folder=True)
        fake = self.peerfake()
        made, gone, broken, lose = [], [], set(), set()

        class Svc:
            def can_copy(self, name):
                return True

            def __call__(self, name, task, folder, sid, native, web, **k):
                if native:
                    made.append((name, task, k))
                    if name in broken:
                        raise t.Stop("Claude stopped (1) — unsupported CLI settings.")
                    return "READY", str(uuid.uuid4()), {}, "offline"
                out = fake(name, task, folder, sid, native, web, **k)
                if name in lose and k.get("copy"):
                    return (P.LOST + "\nEND_REVIEW", *out[1:])
                return out

        def run():
            made.clear()
            self.pcalls.clear()
            f = P.newrun(self.store, cfg)
            with mock.patch.object(P.clients, "forget", lambda *a: gone.append(a)):
                s = self.peerrun(f, Svc())
            self.assertEqual((s["status"], s["copies"]), ("complete", {}))
            return s

        run()
        self.assertEqual(sorted(x[0] for x in made), ["claude", "codex"])
        self.assertEqual(len(gone), 2)  # the saved sessions are deleted at the end
        for name, task, k in made:
            self.assertIn("NOTES nnn", task)
            self.assertNotIn("Design the next version", task)  # nothing but the files
            self.assertEqual(k["root"], self.root)
        for x in self.pcalls:
            self.assertNotIn("NOTES nnn", x["task"])
            self.assertIn("first message of this conversation", x["task"])
            self.assertTrue(x["kw"]["copy"] and x["kw"]["held"] > 30_000)
            self.assertNotIn("\0", x["task"])
        broken.add("claude")  # a client that cannot do it gets the files with every request, as before
        run()
        for x in self.pcalls:
            self.assertEqual("NOTES nnn" in x["task"], x["name"] == "claude")
        broken.clear()
        lose.add("codex")
        run()
        good = [x for x in self.pcalls if x["name"] == "codex" and "NOTES nnn" in x["task"]]
        self.assertEqual(len(good), len([x for x in self.pcalls if x["name"] == "codex"]) - 1)
        with mock.patch.dict(
            P.clients.ROOM, codex=(31_000, 1_000_000)
        ):  # too long together: files are listed, as before
            lose.clear()
            run()
            self.assertEqual([x[0] for x in made], ["claude"])

    def test_commands_for_a_copied_session(self):
        c, one = P.clients, str(uuid.uuid4())
        a = c.command("claude", "claude", self.root, None, False, False, root=self.root, copy=one)
        self.assertEqual(a[-4:], ["--resume", one, "--fork-session", "--no-session-persistence"])
        a = c.command("codex", "codex", self.root, None, False, False, root=self.root, copy=one)
        self.assertEqual(a[-4:], ["--ephemeral", "fork", one, "-"])
        self.assertNotIn("--no-subagents", a)  # Codex refuses it for a copy
        self.assertIn("tool_output_token_limit=60000", a)
        a = c.command("codex", "codex", self.root, None, False, False)
        self.assertIn("--no-subagents", a)
        self.assertNotIn("tool_output_token_limit=60000", a)
        a = c.command("claude", "claude", self.root, None, True, False)
        self.assertNotIn("--no-session-persistence", a)
        with self.assertRaises(t.Stop):
            c.command("claude", "claude", self.root, None, True, False, copy=one)
        homes = dict(CLAUDE_CONFIG_DIR=str(self.root / "cc"), CODEX_HOME=str(self.root / "cx"))
        mine = [
            self.root / f"cc/projects/p/{one}.jsonl",
            self.root / f"cx/sessions/2026/12/25/rollout-2026-{one}.jsonl",
        ]
        other = [x.with_name(x.name.replace(one, str(uuid.uuid4()))) for x in mine]
        for x in mine + other:
            x.parent.mkdir(parents=True, exist_ok=True)
            x.write_text("x", "utf8")
        with mock.patch.dict(os.environ, homes):
            c.forget("claude", one)
            c.forget("codex", one)
            c.forget("codex", "not an id")
        self.assertEqual([x.exists() for x in mine + other], [False, False, True, True])

    def test_project_notes_keep_only_facts_that_the_files_prove(self):
        (self.root / "Specs.md").write_text("# Specs\nThe pump runs at **5 V** and\ndraws 2 A.\n", "utf8")
        fact = lambda a, b, d: f"FACT: {a}\nQUOTE: {b}\nFILE: {d}\n\n"
        report = (
            "## Files\nall\n## Facts and decisions\n"
            + fact("The pump needs 5 V.", "“The pump runs at 5 V and draws 2 A.”", "`Specs.md`")
            + fact("The pump needs 9 V.", "The pump runs at 9 V", "Specs.md")
            + fact("From outside.", "The pump runs at 5 V", "../Other.md")
            + "## Conflicts\nNone\n## Questions for the owner\nNone"
        )
        fake = self.peerfake()

        def svc(name, task, *a, **k):
            body, *rest = fake(name, task, *a, **k)
            if self.pcalls[-1]["kind"] == "READING" and name == "claude":
                body = report + "\nEND_REVIEW"
            return (body, *rest)

        cfg = self.peerconfig(files=["Specs.md"], briefing=True, quality="Quality")

        def run():
            f = P.newrun(self.store, cfg)
            self.assertEqual(self.peerrun(f, svc)["status"], "complete")
            return f, {x["kind"]: x["task"] for x in self.pcalls}

        f, got = run()
        note = '- The pump needs 5 V. ["The pump runs at 5 V and draws 2 A." — Specs.md]'
        self.assertEqual(len(t.load(self.store / "Project_Notes.json")), 1)
        self.assertIn(note, (f / "Project_Notes.md").read_text("utf8"))
        for kind in ("INDEPENDENT DRAFT", "BLIND REVIEW", "MERGE", "CHECK"):
            self.assertIn(note, got[kind], kind)
            self.assertNotIn("9 V", got[kind])
        self.assertNotIn("PROJECT NOTES", got["FINAL AUDIT"])  # the last look goes to the files
        self.assertNotIn("PROJECT NOTES", got["READING"])
        self.assertIn("QUOTE: the passage", got["READING"])
        self.assertEqual(P.readable(report).count("QUOTE"), 0)
        self.assertIn("- The pump needs 5 V. (`Specs.md`)", P.readable(report))
        report = report.replace("5 V.", "5 V only.", 1).replace(
            "The pump runs at 5 V and draws 2 A.", "no such words here"
        )
        self.pcalls.clear()
        _, got = run()  # the next review of this project starts with them
        self.assertIn(note, got["READING"])
        self.assertIn(note, got["INDEPENDENT DRAFT"])
        (self.root / "Specs.md").write_text("The pump runs at 5 V and draws 2 A. Changed.", "utf8")
        self.pcalls.clear()
        _, got = run()
        self.assertNotIn("PROJECT NOTES", got["READING"])  # the file changed, so its notes are gone

    def test_older_reviews_go_on_as_they_were_started(self):
        (self.root / "Notes.md").write_text("NOTES " + "n" * 30_000, "utf8")
        cfg = self.peerconfig(files=["Notes.md"], folder=True, briefing=True, quality="Quality")
        for saver in (False, True):
            f = P.newrun(self.store, cfg)
            s = t.load(f / "status.json")
            del s["saver"]
            t.save(f / "status.json", s)
            fake = self.longfake({}, checks=["OBJECT", "AGREE"])
            fake_copy = type(
                "Svc", (), dict(can_copy=lambda *_: True, __call__=lambda _, *a, **k: fake(*a, **k))
            )()
            if saver:
                P.start_saving(f)
                self.peerrun(f, fake_copy)
                self.assertTrue(any(x["native"] for x in self.pcalls))  # it asks for a saved session
                self.assertTrue(any("<<<FIND" in x["task"] for x in self.pcalls))
                continue
            self.assertEqual(self.peerrun(f, fake_copy)["status"], "complete")
            for x in self.pcalls:
                self.assertFalse(x["native"] or "copy" in x["kw"])
                for word in (
                    "<<<FIND",
                    "PROJECT NOTES",
                    "QUOTE:",
                    "max_output_tokens",
                    "first message of this conversation",
                ):
                    self.assertNotIn(word, x["task"])
                if x["kind"] != "ACCESS CHECK":
                    self.assertIn("NOTES nnn", x["task"])
            self.assertFalse(
                (self.store / "Project_Notes.json").exists() or (f / "Project_Notes.md").exists()
            )

    def test_the_versions_with_the_fewest_votes_are_left_out_first(self):
        council = [self.FABLE, self.ASTRA, self.OPUS | dict(role="advise")]
        rank = "B, C, D, A"
        fake = self.peerfake(ranks=dict(fable=rank, astra=rank, opus=rank))
        size = 200_000

        def svc(name, task, *a, **k):
            body, *rest = fake(name, task, *a, **k)
            if "DRAFT" in self.pcalls[-1]["kind"]:
                body = body.replace(
                    "## Assumptions", f"{len(self.pcalls)}z" * (size // 2) + "\n## Assumptions", 1
                )
            return (body, *rest)

        with (
            mock.patch.dict(P.clients.ROOM, claude=(500_000, 700_000), codex=(500_000, 700_000)),
            mock.patch.object(P.Run, "letters", lambda self, k: dict(zip("ABCD", self.ids()))),
        ):
            cfg = self.peerconfig(quality="Quality", members=t.name_members(council))
            f = P.newrun(self.store, cfg)
            fits = P.clients.ROOM["claude"]
            with mock.patch.dict(P.clients.ROOM, claude=(500_000, 2_000_000), codex=(500_000, 2_000_000)):
                with self.assertRaises(t.Stop):
                    self.peerrun(
                        f,
                        lambda *a, **k: (
                            svc(*a, **k) if len(self.pcalls) < 7 else (_ for _ in ()).throw(t.Stop("halt"))
                        ),
                    )
            self.assertEqual(P.clients.ROOM["claude"], fits)
            self.peerrun(f, svc)
        merge = next(x["task"] for x in self.pcalls if x["kind"] == "MERGE")
        out = re.findall(r"^(.+)\n\(Left out", merge, re.M)
        self.assertEqual(out, ["FABLE 5.2'S FIRST VERSION"])  # version A, ranked last by everybody


if __name__ == "__main__":
    unittest.main(verbosity=2)
