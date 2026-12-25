# Areopagus

![Areopagus: great minds don't think alike. Four AI agents stand around a voting urn on a hill at night, and an owl tosses in the deciding pebble.](docs/banner.png)

**A council of AI agents for work that takes real thinking. You break the ties.** Areopagus makes AI agents work on the same document as peers. Members write their own complete versions, everyone ranks all the versions without knowing who wrote which, and one final is agreed, merged and checked. You step in only when they disagree or need a decision.

A council has two to five members from Claude Code, OpenAI Codex and Google's Antigravity CLI (Gemini). Each member either drafts and votes, or only reviews and advises.

> **The name.** In Greek myth the Areopagus, the Hill of Ares in Athens, is where the gods held the first trial. In Aeschylus' *Eumenides*, Athena founds a court there to hear Orestes: Apollo and the Furies argue their sides, the jurors vote in secret with pebbles, the votes come out even, and Athena's vote decides. Here the models argue for their versions, vote blind, and you decide when they split.

## Why use it

- **Not just for code.** Many tools that pair AI agents are built for code review and debugging. Areopagus is for the thinking and writing you would normally do, review and revise yourself: brainstorming, articles and other content, system architecture, research papers, product specifications, proposals, technical reports, decision memos and test plans.
- **Independent work first.** The agents write complete versions separately before they see each other's, so you get different ideas instead of one idea with comments.
- **Blind judging.** Versions are reviewed with the authors hidden and in random order.
- **No agent is in charge.** The stronger version becomes the base, whoever wrote it, and every other member has to check the result.
- **Your council.** Mix companies and models, and choose who drafts and who only advises. An adviser has no version to defend.
- **Evidence over confidence.** At the Quality level, a serious objection must quote the passage and its evidence, or it counts as minor.
- **They ask before they write.** Every member first proves it can open your files, reads the project and agrees on a one-page brief with your answers to their questions.
- **You can steer.** Send a comment at any time. Every later request carries it, and it wins over their earlier decisions.
- **You break the ties.** When the agents split or have a question, you see the options with a recommendation. You can also let it continue on its own.
- **Picks up where you left off.** Open a project folder and it finds the latest versions, handovers and earlier results, then continues.
- **Long work in stages.** A paper or a design moves from outline to draft to revision, and each stage builds on the agreed results before it.
- **A record you can read.** Every draft, vote, objection and answer is saved as Markdown, and a stopped run resumes where it left off.

It can also discuss or draft code inside a document, but it never edits your source files or runs code. For changes inside a repository, use a coding agent. For a short post or a quick question, a single chat is faster.

## About the app

Areopagus is a small desktop app (Python, no other dependencies). It opens in its own window, and the same page can run as a Claude desktop app. It drives the official command-line tools of Claude Code, Codex and Antigravity that you already have installed and signed in. You need only the ones on your council. It never handles your credentials.

> Status: early. These CLIs change their command-line options often. Areopagus checks for every option it needs and stops before sending anything if one is missing. Please open an issue when that happens.

## The briefing

A new review starts with a briefing, so nobody drafts from a vague task or without your files:

1. **Access.** Each member with folder access must open one of your files and copy a line that only the file contains. If one cannot, nothing is drafted: you see the error and choose to try again or to let it work from the shared text only.
2. **Reading.** Every member reads the materials and, with folder access, the current files of the project. Each reports what it opened, the limits you set, the facts and decisions to respect, conflicts between files and what is missing.
3. **Brief and questions.** One member turns the reports into a brief of at most 600 words: the deliverable and its maximum size, what must be in it, what to leave out, and the checks the final has to pass. Repeated questions are merged, and at most seven remain.
4. **Your answers.** Pick an option for each question or write your own, correct the brief, and tick which extra files every member should get in full. Then the first stage starts.

Every later request carries the brief and your answers, and the checks and audits hold the result against them. The briefing takes about one request per member, one for the brief and a short one per member with folder access. Untick **Start with a briefing** to skip it. With checkpoints off, the recommended answers are used.

**Guide them** is open for the whole review. A comment goes with the next request and every one after it. **Send and restart the current step** applies it right away. If a stage's result was already written, it is revised with your comment.

**Pages.** When something has to be seen, such as screens, layouts or a diagram, a member draws it as a web page. The app saves it in the `Pages` folder of the review and shows **Open the page** next to the question about it. The page opens in your browser and cannot load or send anything.

**Your notes** lists everything you told the council, newest first: your answers to its questions, the versions you picked and your comments, with the request that first used each comment. It also shows the notes from other reviews of the project. The same list is kept as `Your_Notes.md` in the results folder, and a follow-up or **Continue project** can give it to the next council. Text you have typed but not sent is kept too, so you can close the window or answer later.

## How a stage works (Peer mode)

```
  members who draft ─ versions A, B, C… ─ everyone ranks them blind ─ merge ─ everyone else checks ─ audits ─ final
                                               │
                                               └─ you decide when there is no majority
```

1. **Drafts.** Every drafting member gets the same task and writes complete versions independently.
2. **Blind ranking.** Every member, advisers included, ranks all versions, labelled A, B, C and so on in random order with the authors hidden. Problems are marked MUST-FIX or MINOR. Models tend to favour their own writing, so nobody is told which version is theirs, and every request is a fresh session. Advisers also say what every version is missing.
3. **Base.** The version that a majority ranks first becomes the base. A majority counts only if members from more than one company are in it, because models from one company tend to like the same writing. Without such a majority the best combined ranking is recommended, and you choose if checkpoints are on.
4. **Merge.** The base author fixes valid problems and merges the best details of the other versions and the advice, with a decision log.
   Merging is choosing, not adding: the final has to stay within the size of the base and your limits.
5. **Check.** Every other member checks the merged result. The author concedes or answers each objection, and only the members who objected check again.

A final that misses the task, goes beyond it or breaks a size limit counts as a must-fix. If it still grows by more than a quarter while objections are answered, you are asked to look at it.

A stage marked `(quick)` is cheaper: one member drafts, the others review, and the drafter finalizes. Nothing more is sent when all reviewers agree.

### The council

Choose the members on the setup page. Two buttons cover the usual choices, and you can change each member separately:

- **Everyone drafts.** The most variety, and the most requests.
- **Some only advise.** For example two members draft and a third ranks, advises, checks and audits. An odd number of voters means fewer ties.

At least two members must draft. A new project starts with Claude and Codex, both drafting.

### Quality level (default)

Peer mode has two levels, set with **Level**. **Quality** spends more work on each stage, because research on multi-agent debate found that most of the gain comes from independent attempts and a good choice between them rather than from long back-and-forth ([Choi et al., NeurIPS 2025](https://arxiv.org/abs/2508.17536)):

1. **Two versions from each drafting member.** The second deliberately takes a different approach. Each draft ends with a self-check against the quality criteria, which reviewers do not see.
2. **Evidence-backed problems.** Every must-fix has to quote the passage and its evidence. Without both it counts as minor, and no one changes correct text because a point sounds confident.
3. **Up to three rounds** of objections and answers, until the checking members agree.
4. **Fresh final audits.** Every member scores the final against each criterion in a new session. If anyone finds a remaining must-fix, the base author makes one correction round.

**Standard** uses one version from each drafting member, one round of objections and no audits.

Requests per stage, after the briefing:

| Council | Quality, full | Quality, quick | Standard, full | Standard, quick |
|---|---|---|---|---|
| 2 members, both draft | 10–16 | 4–6 | 6–7 | 2–3 |
| 3 members, 2 draft | 13–21 | 6–8 | 8–9 | 3–4 |
| 3 members, all draft | 15–23 | 6–8 | 9–10 | 3–4 |
| 4 members, 2 draft | 16–26 | 8–10 | 10–11 | 4–5 |

Reviews started before councils existed keep their two members and resume as they were.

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

**Your own kind of work.** Choose **Other** when none of these fits. Write the stages yourself, or describe the work and let one member propose stages and criteria; that takes one request and sends only the words you typed. **Keep these stages as a kind of work** adds them to the list for every project. They are stored in `my_kinds.json` next to the engine and never leave your computer.

**Brainstorm** keeps every distinct idea when versions are merged, then narrows them to a shortlist with a quick test for each. Different models can still think alike, so add your own ideas to the task as well. **Content** works best when you add a few samples of your own writing to the shared files and describe the audience and voice in the task; otherwise merged text can sound generic.

### Continue a project

Open a folder that already has work in it and the council picks up where it was left. Choose the folder and press **Continue project**. It looks through the folder on your computer, without asking a model, for:

- **Handovers and records**: files such as `HANDOFF.md`, `Next_steps.md`, `Status` or `Decisions.md`, and recent documents that open like a handover.
- **The latest version of each document**: `Plan_RevD` over `Plan_RevC`, a new file over the same name in an older folder. Folders named archive, old, backup and similar are set aside, whatever their dates.
- **Earlier council results** in `Team_Reviews`, newest first, and any review that was not finished.

Files that a handover names come first, and texts that only describe a tool in the folder are left out.

Tick up to 100 files, or **Tick all current files**. About 300,000 characters go to every member as text. Claude and Codex members open the rest themselves with folder access and must report reading each one; a member that skips one is sent back to read it, and you see what is still missing. Gemini members see only the text.

Then say what to work on if you know. The briefing works out where the project stands and asks which step to do, unless you named one. Then they run two stages:

1. **Next step**: that step, done completely and nothing beyond it. Changes come as replacement text with the file and section they belong to.
2. **Handover**: saved as `Handover.md` with the result. The next time you continue, they start from it.

Every member gets a map of the folder: file names, dates and which files are older versions. **Folder access is on in this mode**, so Claude and Codex members can open other files, such as figures and PDFs, read-only. Hidden files and files named like a password or key are left out of the search and the map, but folder access itself does not block them, so keep secrets out of the folder. Your project files are never changed.

### Checkpoints

Choose when the review asks you:

- **Off**: no pauses. Questions go to `Open_Questions.md`, and later stages use the recommended options.
- **When they disagree or need me**: pauses when the blind votes give no majority, when an objection remained, or when they have questions for you.
- **After every stage**: pauses after each stage.

A checkpoint shows their questions, each with a recommended option, the agreed result and how it was decided. Under each question you can add a note to the option you pick, or choose none of them and write your own answer. The members get both, and your note wins where the two differ. You can accept (the recommended options are used unless your comments say otherwise), revise the stage with your comments, or finish with the current result. Your comments go to every later request.

**Auto-continue** takes the recommended option after the minutes you set, so an unattended run never waits all night. 0 waits for you. Closing the dialog pauses the review; **Resume** reopens it.

### The next round

Each review keeps its own copy of its setup. Open it at any time under **Setup** in the review, also while it runs. **Setup for the next round** is separate: change the task, the council, the stages or the limits while something runs, and start it now or later. Every project remembers its own. A round that you queue behind a running one uses the files as they are at that moment, so start it afterwards if it should build on the running one's result.

### Budget, queue and several projects

**Budget** (default 60) caps the number of requests in a review. When it is reached the review stops, and Resume asks how many more to allow. While one review runs you can prepare another for the same project and press **Preview and start**, then **Add to the queue**. Queued reviews of one project run one after another.

**Several projects at once.** One window runs up to three projects side by side. Open another project and start its review; **Other projects at work** lists the rest and shows which one needs your answer. Stopping one leaves the others running. You can also open more windows. A review that runs in another window is recognized and never started twice. All of them share the usage limits of your plans.

**Long documents.** A request can hold about 1 million characters. When the versions of a stage are long, each request is fitted to its member: the project files are listed for a member to open instead of included, and the client is asked for the model's large context window. If a merge is still too long, the versions with the fewest votes are left out, and the log says so. Long requests use more of your plan.

**Less repeated work.** Reviews use your plan sparingly, without giving a member less to work with:

- **Files are sent once.** Each Claude and Codex member gets the project files in a session of its own. Every later request starts from an unsaved copy of that session, so the provider can read the files from its cache. The caches last about an hour for Claude and half an hour for Codex. After a longer pause a request costs what it did before. The session holds nothing but the files, so versions and authors stay hidden.
- **Project notes.** In the briefing, members write down facts with an exact quote and the file it comes from. The program looks up every quote and drops a fact whose quote is not there. Later requests carry the notes, and the next review of the project starts with those whose files have not changed. The final audit does not get them, so it works from the files.
- **Edits instead of rewrites.** For a long text, the author sends only the passages that change, and the program puts them in. The rest stays exactly as it was, and the checkers see each change. If a passage is not found exactly once, nothing is guessed: the author is asked for the complete text.
- **Whole files for Codex.** Codex members read a long file in one piece, where they used to get it in parts.

If a client cannot copy a session, its member gets the files with every request. A review started with an older version goes on as it was started. When you resume it, you can tick **Use less of your plan for the rest of this review**. The activity log shows what each request read new, read from the cache and wrote.

**Usage limits.** When a member reaches a usage limit, or its service is overloaded, the review waits and tries again every 10 minutes, for up to 12 hours, as long as the window stays open. You can stop it meanwhile and resume later. A limit that waiting cannot fix, such as an empty credit balance, stops the review. When a review stops, the queue of its project pauses.

## Turn modes

Three older modes give Claude and Codex a fixed role each and a planned turn split: **Collaborate**, **Quick review** and **Adversarial**. They keep client sessions between turns and end with a `Recommendation.md`. They run in the classic window (`start.cmd classic` or `sh start.sh classic`).

## Requirements

- Edge, Chrome or another Chromium browser for a window of its own. Without one, Areopagus opens in a tab of your default browser.
- Python 3.10 or later with Tkinter, which opens the file dialogs. The python.org installers for Windows and macOS include it. On Linux install your distribution's `python3-tk`; with Homebrew, `brew install python-tk`.
- The CLIs of your council members, installed and signed in:
  - [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) for Claude members.
  - [Codex CLI](https://github.com/openai/codex) for OpenAI members.
  - [Antigravity CLI](https://antigravity.google/docs/cli/overview) (`agy`) for Gemini members. It is a separate install from the Antigravity app. Run `agy login` once.

Areopagus finds each CLI in this order: the path in `AREOPAGUS_CLAUDE`, `AREOPAGUS_CODEX` or `AREOPAGUS_GEMINI`, your `PATH`, then the copy bundled with the VS Code extension. On Windows, an npm `.cmd` shim is followed to the real `.exe`. For `agy` its own install folder comes before `PATH`, because the Antigravity app can add a launcher with the same name.

## Start

There is nothing to build. Choose **Code > Download ZIP** on GitHub, unpack it anywhere, then use one of these.

### In its own window

Windows (double-click `start.cmd`, or use a terminal):

```
start.cmd            opens Areopagus
start.cmd check      checks Claude and Codex: sign-ins, versions and options; sends no prompt
start.cmd test       runs the offline tests; no model calls
start.cmd classic    opens the older, simpler window (Tkinter), which also has the turn modes
```

macOS and Linux:

```
sh start.sh
sh start.sh check
sh start.sh test
sh start.sh classic
```

The page is served to your browser by `window.py`, on this computer only: it listens on 127.0.0.1 and every request needs a key that changes at each start. Closing the window stops a running review safely and **Resume** continues it. If only the browser fails, the review goes on, and starting Areopagus again returns to it.

Set `PYTHON` to use a specific interpreter with `start.sh`.

### As a Claude desktop app

The same page, `app/index.html`, works with Claude's **Install as app** (beta, Claude for Mac or Windows 6.28899.0 or later).

1. In Claude, attach `app/index.html` and ask: *Publish this file unchanged as an artifact, with the `desktop` capability.*
2. Open the artifact, choose **Share > Install as app**, open the app and allow full access.
3. Enter the folder you unpacked. The app remembers it.

Everyone adds their own copy because Claude allows full access only to apps you made yourself or, on Team and Enterprise plans, apps made in your organization. Read the page first if you like: it is one plain file with no third-party scripts. It starts `bridge.py`, which runs the same engine as the window, so projects and reviews are shared between the two. Keep the app open while a review runs. Closing or updating it stops the review, and **Resume** continues it.

### First review

1. Choose a project folder. For a project that has files already, **Continue project** suggests what the council should read.
2. For a new task, enter a name and the task, and add files with the source material: text, Markdown, code, CSV, JSON, LaTeX or DOCX (body and tables). Export PDFs and scans to text first.
3. Pick the kind of work, choose the council, adjust the stages and criteria, and set checkpoints and the budget.
4. The preview shows exactly what will be sent. **Start the review** starts it.
5. Follow it up the hill, answer when it asks, and read the result there or in the run folder.

## What you get

Each review is saved under `Team_Reviews/<run>` in the project folder:

| File | Contents |
|---|---|
| `Final.md` | The agreed final result |
| `All_Stages.md`, `Stage_N_Result.md` | The agreed result of each stage |
| `Brief.md` | The brief they worked from |
| `Handover.md` | What the next session starts from, when you continue a project |
| `Decisions.md` | Votes, must-fix counts, decision logs, objections and your answers |
| `Open_Questions.md` | Questions left for you, and the options that were used |
| `NN_*.md` | Every reply, numbered in order |
| `Pages/` | Web pages the members drew, such as screens, layouts and diagrams |
| `Your_Notes.md` | Everything you told the council: answers, choices and comments |
| `Owner_guidance.json` | Your comments during the review, as the engine reads them |
| `Project_Notes.md` | The facts from the briefing, each with its quote and file. The copy for later reviews is `Team_Reviews/Project_Notes.json`; delete it to start without them |
| `Materials.md`, `Added_materials.md`, `status.json` | The input snapshot and run state, with hashes that detect edits |

An incomplete reply or a dropped connection is asked for once more before a run stops. Runs can be resumed after any stop. Completed replies are never requested again.

## Access and privacy

- By default the models see only the files you add. They run with no tools, no shell and no web access. **Continue a project** turns folder access on; you can untick it.
- **Let Claude and Codex read the project folder** gives those members read-only access so they can check facts. Claude is blocked from `Team_Reviews`. Codex reads with shell commands inside its read-only sandbox and is told not to open `Team_Reviews`. On Windows, Areopagus tells Codex which of its sandboxes to use, because without one Codex refuses every command: your own choice from Codex's `config.toml`, or `unelevated`, which needs no administrator setup. Keep secrets out of that folder.
- **Web access** lets members search and open public pages. Search words and addresses leave your machine, and a page can try to mislead a member, so leave it off for unpublished work unless they need public sources.
- **Gemini members see only the text they are sent.** They never get folder or web access. Areopagus starts Antigravity CLI in an empty folder with a rule for that run that denies every tool, and warns you if a tool ran anyway. Your own Antigravity settings are not changed. The Antigravity CLI cuts a single message after about 190 KB without saying so, so Areopagus sends long requests in parts and checks that the end of every part arrived.
- Google may use what you send through Antigravity to improve its products unless you turn that off: run `agy`, type `/config` and switch off **Enable Telemetry**. Do this before you send confidential work.
- Materials and replies go to the companies of your council members under your own accounts. The preview names them and shows what is sent.
- While a review is unfinished, Claude Code and Codex each keep a saved session with the project files in their own folder on your computer, one for each member. Areopagus deletes it when the review is complete.
- Treat model output as untrusted. Areopagus never edits your source files or runs model output.

## Models and usage

Each council member has its own model. The lists offer Opus 5.6, Fable 5.2, Opus 5.5 and Sonnet 5.6 for Claude, GPT-6.3 Astra for Codex, and Gemini 4 Neon and Gemini 4 Carbon for Gemini, and you can type any other model name. **Models** sets the reasoning effort per company and the model a member uses when it is left on default. **Check accounts** stops before sending if a CLI is too old for the chosen model (Opus 5.6 needs Claude Code 2.1.354 or later, Fable 5.2 needs 2.1.321 or later) or your Google plan does not offer the chosen Gemini model.

Leave a default model blank for the CLI's own default. Effort defaults to `high`; for the best results choose `max` for Claude and `xhigh` for Codex, if your Codex CLI accepts it. Carbon stops at `high`. Claude Code uses the highest level the model supports at or below the one you pick. Each reply records the model and effort used; for Codex the model is the one requested, because Codex does not report it. Each request may take up to 60 minutes.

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
team.py       settings, templates, council members, turn modes, run records
peer.py       Peer mode: briefing, stages, blind review, merge, checkpoints, budget
kinds.py      your own kinds of work, and proposed stages
scan.py       finds the latest work and handovers of an existing project
window.py     opens the app page in its own window
bridge.py     messages between the page and the engine
app/          the page, and what lets it run outside the Claude desktop app
desk.py       the classic window
selftest.py   offline tests with synthetic replies
```

Contributions are welcome. Please run `start.cmd test` or `sh start.sh test` before opening a pull request.

### Adding another CLI

`clients.py` holds one branch per CLI in `locate`, `check`, `command` and `decode`. Add the company to `COMPANIES` in `team.py` and its models to `CHOICES`. Voting, merging and checking already work with any mix of two to five members.

## License

MIT. See [LICENSE](LICENSE).

Not affiliated with or endorsed by Anthropic, OpenAI or Google. Claude and Claude Code are trademarks of Anthropic. Codex and ChatGPT are trademarks of OpenAI. Gemini and Antigravity are trademarks of Google.
