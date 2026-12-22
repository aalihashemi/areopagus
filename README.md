# Areopagus

![Areopagus: great minds don't think alike. Four AI agents stand around a voting urn on a hill at night, and an owl tosses in the deciding pebble.](docs/banner.png)

**A council of AI agents for work that takes real thinking. You break the ties.** Areopagus makes AI agents work on the same document as peers. Each writes its own complete version, they review all the versions without knowing who wrote which, and one final is agreed, merged and checked. You step in only when they disagree or need a decision.

It starts with two agents, Claude Code and OpenAI Codex. More are planned.

> **The name.** In Greek myth the Areopagus, the Hill of Ares in Athens, is where the gods held the first trial. In Aeschylus' *Eumenides*, Athena founds a court there to hear Orestes: Apollo and the Furies argue their sides, the jurors vote in secret with pebbles, the votes come out even, and Athena's vote decides. Here two models argue for their versions, vote blind, and you decide when they split.

## Why use it

- **Not just for code.** Many tools that pair AI agents are built for code review and debugging. Areopagus is for the thinking and writing you would normally do, review and revise yourself: brainstorming, articles and other content, system architecture, research papers, product specifications, proposals, technical reports, decision memos and test plans.
- **Independent work first.** The agents write complete versions separately before they see each other's, so you get different ideas instead of one idea with comments.
- **Blind judging.** Versions are reviewed with the authors hidden and in random order.
- **No agent is in charge.** The stronger version becomes the base, whoever wrote it, and the other agent has to check the result.
- **Evidence over confidence.** At the Quality level, a serious objection must quote the passage and its evidence, or it counts as minor.
- **You break the ties.** When the agents split or have a question, you see the options with a recommendation. You can also let it continue on its own.
- **Long work in stages.** A paper or a design moves from outline to draft to revision, and each stage builds on the agreed results before it.
- **A record you can read.** Every draft, vote, objection and answer is saved as Markdown, and a stopped run resumes where it left off.

It can also discuss or draft code inside a document, but it never edits your source files or runs code. For changes inside a repository, use a coding agent. For a short post or a quick question, a single chat is faster.

## About the app

Areopagus is a small desktop app (Python and Tkinter, no other dependencies), with an optional page that runs it as a Claude desktop app. It drives the official Claude Code and Codex command-line tools you already have installed and signed in. It never handles your credentials.

> Status: early. Both CLIs change their command-line options often. Areopagus checks for every option it needs and stops before sending anything if one is missing. Please open an issue when that happens.

## How a stage works (Peer mode)

```
  Claude draft ─┐                     ┌─ Claude review ─┐
                ├─ versions A and B ──┤  (authors hidden) ├─ base vote ─ merge ─ check ─ (answer objections)
  Codex draft  ─┘                     └─ Codex review  ─┘        │
                                                                 └─ you decide if the votes split
```

1. **Two drafts.** Both models get the same task and write a complete version independently.
2. **Blind cross-review.** Each reviews both versions, labelled A and B in random order. Problems are marked MUST-FIX or MINOR, and each model votes for the better base. Models tend to favour their own writing, so neither is told which version is its own, and every request is a fresh session.
3. **Base.** If both votes agree, that version is the base. If they split, the version with fewer must-fix problems is recommended, and you choose if checkpoints are on.
4. **Merge.** The base author fixes valid problems and merges the best details of the other version, with a decision log.
5. **Check.** The other model checks the merged result. If it objects, the base author concedes or answers each objection once.

A stage marked `(quick)` is cheaper: one model drafts, the other reviews, and the drafter finalizes. Nothing more is sent when the reviewer agrees.

At the Standard level a full stage uses 6 or 7 requests and a quick stage 2 or 3.

### Quality level (default)

Peer mode has two levels, set with **Level**. **Quality** spends more work on each stage, because research on multi-agent debate found that most of the gain comes from independent attempts and a good choice between them rather than from long back-and-forth ([Choi et al., NeurIPS 2025](https://arxiv.org/abs/2508.17536)):

1. **Four independent versions.** Each model writes two; the second deliberately takes a different approach. Each draft ends with a self-check against the quality criteria, which reviewers do not see.
2. **Blind ranking of all four.** Both models rank every version, authors hidden. The best combined ranking becomes the base.
3. **Evidence-backed problems.** Every must-fix has to quote the passage and its evidence. Without both it counts as minor, and no one changes correct text because a point sounds confident.
4. **Up to three rounds** of objections and answers, until the checking model agrees.
5. **Fresh final audits.** Both models score the final against each criterion in new sessions. If either finds a remaining must-fix, the base author makes one correction round.

Quick stages at the Quality level also get the final audits. A full Quality stage uses 10 to 16 requests and a quick one 4 to 6. **Standard** is the lighter protocol above: 6 or 7 requests per full stage. Runs saved before levels existed stay Standard.

### Stages and templates

Long work runs in stages. Each stage sees the agreed results of the earlier ones. Write one stage per line as `Title: what it must deliver`.

Templates fill in stages and quality criteria that you can edit:

| Template | Stages |
|---|---|
| General | Result |
| Brainstorm | Ideas → Shortlist |
| Content | Angles → Draft → Edit (quick) |
| System architecture | Requirements → Options → Architecture |
| Paper | Argument and outline → Full draft → Revision (quick) |
| Proposal | Outline → Full proposal → Requirements check (quick) |
| Product version | Current state and goals → Concepts → Specification |

**Brainstorm** keeps every distinct idea when versions are merged, then narrows them to a shortlist with a quick test for each. Different models can still think alike, so add your own ideas to the task as well. **Content** works best when you add a few samples of your own writing to the shared files and describe the audience and voice in the task; otherwise merged text can sound generic.

### Checkpoints

Choose when the review asks you:

- **Off**: no pauses. Questions go to `Open_Questions.md`, and later stages use the recommended options.
- **When they disagree or need me**: pauses when the blind votes split, when an objection remained, or when they have questions for you.
- **After every stage**: pauses after each stage.

A checkpoint shows their questions, each with a recommended option, the agreed result and how it was decided. You can accept (the recommended options are used unless your comments say otherwise), revise the stage with your comments, or finish with the current result. Your comments go to every later request.

**Auto-continue** takes the recommended option after the minutes you set, so an unattended run never waits all night. 0 waits for you. Closing the dialog pauses the review; **Resume** reopens it.

### Budget and queue

**Budget** (default 60) caps the number of requests in a review. When it is reached the review stops, and Resume asks how many more to allow. While one review runs you can prepare another and press **Preview & queue**. Queued reviews run one after another. If one stops, for example at a usage limit, the queue pauses and **Run queue** continues it.

## Turn modes

Three older modes give each model a fixed role and a planned turn split: **Collaborate**, **Quick review** and **Adversarial**. They keep client sessions between turns and end with a `Recommendation.md`.

## Requirements

- Python 3.10 or later with Tkinter. The python.org installers for Windows and macOS include it. On Linux install your distribution's `python3-tk`; with Homebrew, `brew install python-tk`.
- [Claude Code](https://docs.claude.com/en/docs/claude-code/overview), installed and signed in.
- [Codex CLI](https://github.com/openai/codex), installed and signed in.

Areopagus finds each CLI in this order: the path in `AREOPAGUS_CLAUDE` or `AREOPAGUS_CODEX`, your `PATH`, then the copy bundled with the VS Code extension. On Windows, an npm `.cmd` shim is followed to the real `.exe`.

## Start

There is nothing to build. Choose **Code > Download ZIP** on GitHub, unpack it anywhere, then use one of these.

### In its own window

Windows (double-click `start.cmd`, or use a terminal):

```
start.cmd          opens the window
start.cmd check    checks both CLIs, sign-ins, versions and options; sends no prompt
start.cmd test     runs the offline tests; no model calls
```

macOS and Linux:

```
sh start.sh
sh start.sh check
sh start.sh test
```

Set `PYTHON` to use a specific interpreter with `start.sh`.

### As a Claude desktop app

`app/index.html` is a finished app page for Claude's **Install as app** (beta, Claude for Mac or Windows 6.28899.0 or later). It shows each step of a review on the way up the hill and asks for your vote when the agents split.

1. In Claude, attach `app/index.html` and ask: *Publish this file unchanged as an artifact, with the `desktop` capability.*
2. Open the artifact, choose **Share > Install as app**, open the app and allow full access.
3. Enter the folder you unpacked. The app remembers it.

Everyone adds their own copy because Claude allows full access only to apps you made yourself or, on Team and Enterprise plans, apps made in your organization. Read the page first if you like: it is one plain file with no third-party scripts. It starts `bridge.py`, which runs the same engine as the window, so projects and reviews are shared between the two. It runs Peer reviews; the turn modes stay in the window. Keep the app open while a review runs. Closing it stops the review, and **Resume** continues it.

### First review

1. **New project** and choose a folder. Enter a name and the task.
2. **Add files** with the source material: text, Markdown, code, CSV, JSON, LaTeX or DOCX (body and tables). Export PDFs and scans to text first.
3. Pick a template, adjust the stages and criteria, and set checkpoints and the budget.
4. **Preview & run** shows exactly what will be sent. **Run live** starts it.
5. Read the results on **Reviews & results**, or open the run folder.

## What you get

Each review is saved under `Team_Reviews/<run>` in the project folder:

| File | Contents |
|---|---|
| `Final.md` | The agreed final result |
| `All_Stages.md`, `Stage_N_Result.md` | The agreed result of each stage |
| `Decisions.md` | Votes, must-fix counts, decision logs, objections and your answers |
| `Open_Questions.md` | Questions left for you, and the options that were used |
| `NN_*.md` | Every reply, numbered in order |
| `Materials.md`, `status.json` | The input snapshot and run state, with hashes that detect edits |

Runs can be resumed after any stop. Completed replies are never requested again.

## Access and privacy

- By default the models see only the files you add. They run with no tools, no shell and no web access.
- **Let both read the project folder** gives both models read-only access to the project folder so they can check facts. Claude is blocked from `Team_Reviews`. Codex reads with shell commands inside its read-only sandbox and is told not to open `Team_Reviews`. Keep secrets out of that folder.
- **Web search** allows public checks. Search queries leave your machine.
- Materials and replies go to Anthropic and OpenAI under your own accounts. Check what you share in the preview.
- Treat model output as untrusted. Areopagus never edits your source files or runs model output.

## Models and usage

**Models** sets the default model and reasoning effort for each CLI. The Claude and Codex pickers at the top of each project override the model for that project; **Default** uses the Models setting. The lists offer Opus 5.6, Fable 5.2, Opus 5.5 and Sonnet 5.6 for Claude and GPT-6.3 Astra for Codex, and you can type any other model name. **Check accounts** stops before sending if a CLI is too old for the chosen model (Opus 5.6 needs Claude Code 2.1.354 or later, Fable 5.2 needs 2.1.321 or later).

The Models setting applies to every review. Leave the model blank for the CLI's default. Effort defaults to `high` for both; for the best results choose `max` for Claude and `xhigh` for Codex, if your Codex CLI accepts it. Claude Code uses the highest level the model supports at or below the one you pick. Each reply records the model and effort used; for Codex the model is the one requested, because Codex does not report it. Each request may take up to 60 minutes.

Areopagus runs the CLIs exactly as installed. Each person signs in with their own accounts, and every request counts against their own plans and usage limits. Peer mode sends the materials in every request, so it uses more tokens than a single chat. Check each provider's terms for your use.

## Related projects

- [LLM Council](https://github.com/karpathy/llm-council): several models answer one question, rank each other anonymously and a chairman model writes the answer. A chat app that uses API keys through OpenRouter.
- [PAL MCP](https://github.com/BeehiveInnovations/pal-mcp-server): an MCP server that lets Claude Code consult other models and CLIs, including Codex, for consensus, code review and debugging.
- [Codex plugin for Claude Code](https://github.com/openai/codex-plugin-cc): OpenAI's plugin for Codex reviews and task handoff inside Claude Code.
- Debate tools such as [Duo](https://github.com/URounder/duo) and gptengage run structured debates between coding CLIs.

Use those for code and quick decisions. Areopagus is for longer documents built in stages, with blind full drafts and your decisions at checkpoints.

## Development

```
clients.py    CLI discovery, command lines, output parsing
team.py       settings, templates, turn modes, run records
peer.py       Peer mode: stages, blind review, merge, checkpoints, budget
desk.py       the window
selftest.py   offline tests with synthetic replies
```

Contributions are welcome. Please run `start.cmd test` or `sh start.sh test` before opening a pull request.

### Planned

- More agents, such as Gemini. Today the app assumes exactly two, so this needs a connection for each new CLI and voting, merging and checking steps that work with three or more.

## License

MIT. See [LICENSE](LICENSE).

Not affiliated with or endorsed by Anthropic or OpenAI. Claude and Claude Code are trademarks of Anthropic. Codex and ChatGPT are trademarks of OpenAI.
