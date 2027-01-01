# Part 2: plan of work

1 January 2027. How the [Part 2 spec](rest-gauntlet-legacy-api-spec.md) gets built: what exists, who builds what, what
each piece may see, and what it should cost. The spec decides the experiment. Where this plan differs, section 2
says so.

Part 2 is built on the branch `pt2`, which starts at `e181157`. The spec names `2be4d23`. The only commit between them
adds the spec itself. `pt2` merges into `main` when the article is ready.

## 1. What exists now

| Part | Where | What it does |
|---|---|---|
| Fixture copies | `legacy/fixture.py`, `fixture/legacy/` | Two copies of the pinned snapshot, `original` (API 8618, SQL 55442) and `modified` (API 8628, SQL 55452), each with its own volumes, passwords and token. Part 1's fixture is only read |
| Facade | `legacy/facade.py` | Sits behind Part 1's gateway. One public request becomes one upstream GET, with a private trace |
| Contract seam | `legacy/contract.py` | The `Translator` interface. The original contract passes through |
| Shared types | `legacy/profiles.py`, `study.py`, `cases.py` | The four profiles, study keys and directories, paired questions, and four keys for each question |
| Commands | `legacy/__main__.py` | The spec's command names. Each loads a module when it exists, so no piece edits this file |

Python paths are under `src/rest_gauntlet/`.

```
uv run python -m rest_gauntlet.legacy build original   # about 30 seconds. Replaces that copy's data
uv run python -m rest_gauntlet.legacy verify original  # start if stopped, and compare every table's fingerprint
uv run pytest tests/legacy                             # offline
uv run pytest -m live tests/legacy --ignore=tests/legacy/records   # Part 1's fixture and `original`
uv run pytest -m live tests/legacy/records             # needs `modified` too. See section 5
```

**Checked on 1 January 2027.** Through the facade, the 141 operations that have a record to read gave the same text as Part 1's
fixture, with a second page where there is one. The other nine are detail endpoints of empty lists. Two endpoints that list a Python set gave the same items in another order. The tools
that the model sees are identical. Part 1's fixture still matches its lock file. The sealed copies also restart cleanly, and their read-only SQL user works.

**Three servers fit.** With Part 1's fixture and both copies running, the six containers used about 1.6 GB of Docker's
2.9 GB. Under a deliberately heavy burst, 16 large lists at once, the slowest response took 4.7 seconds against a limit
of 5. So paid runs need a load check before the concurrency is fixed, and nothing else may use the copies meanwhile.

## 2. What checking the spec turned up

### Will the questions fail more often?

This is the purpose of Part 2, and **the spec does not guarantee it**. It says that a flat result is valid and
forbids choosing questions because models fail them. That is right for a fair test, but three things follow.

1. **Problems that announce themselves will probably not be enough.** In Part 1 the five smaller models passed 179 of 180 runs where a
   lookup visibly returned several matches. The failures came where nothing looked wrong: units listed on a
   return but not received, and a "biggest" with two meanings. So the record changes should mostly be **silent but
   discoverable**: one plausible match is returned, and only another field or endpoint shows that it is incomplete.
   Each change in the recipe is labelled visible or silent. This uses Part 1's published causes, not
   Part 2's results.
2. **Renamed parameters alone may do little.** The model reads the new names in the tool definitions.
   Response fields are different: generated tools do not show response schemas, so the model meets renamed fields
   and changed formats without documentation.
3. **The headline is diluted by design.** It averages all 80 questions, and 48 of them are controls or routine. If
   those stay at 97% and the other 32 fall to 60%, the headline is 82%. The report will show the 32 focal
   questions outside the routine group beside it, fixed in the analysis plan before the run.

**Agreed addition: replay Part 1's 40 questions in all four profiles**, once for each model, as development material.
The spec keeps them for smoke tests. They are public and can never count as sealed, but they show directly
whether the original questions now fail, and they say more about difficulty than 16 development questions can. The owner
agreed to this on 1 January 2027, before any Part 2 run. Its results are reported apart from the 80 new questions.

### What could make a comparison unfair

| Finding | What we do |
|---|---|
| FastMCP drops an argument that a tool does not have, and InvenTree ignores a parameter it does not know. A model that uses an old filter name gets an **unfiltered list**, not an error. Confirmed offline | Treat it as a real hazard of this design, the same in all four profiles. With generated tools, the facade's 4xx for a bad name can never be reached. With B, C and D it can, so an error there may help the model more than InvenTree would. Count both in the traces |
| The 24,000-character cap applies after translation. Longer names or quoted IDs leave room for fewer rows | Part of the interface effect. Report shortened responses by profile, and keep new names about as long as the old |
| Responses contain absolute links, whose port would show the profile | The gateway keeps Part 1's address in all four profiles, and the facade rewrites links to it |
| SQL changes bypass InvenTree's own code, which also stores totals, pricing and counts | The records piece recalculates or checks every stored value that depends on a changed row |
| `overdue`, `expired` and `stale` depend on today's date, and keys and runs will be days apart | No question may depend on them or on "today". Questions name their dates. `check-cases` warns about these words in a question, its SQL or its route |
| `/api/generic/status/` lists its classes in an order that changes at each server start | Cannot be fixed from outside. Disclose it. Do not restart a copy during a run |
| Part 1 comparisons | Never compare a Part 2 figure with Part 1's. Clean is the baseline |

### Where the build differs from the spec

| Spec | Here | Why |
|---|---|---|
| A loopback facade | In the same process, as the gateway's transport | The gateway's time limit and cancellation then cover translation, and no port can reveal a profile |
| The second copy is sealed read-only | Triggers refuse writes to every table except the eight that InvenTree changes by itself. Fingerprints are compared before and after | InvenTree records when a token was last used, so a fully read-only database would break its requests |
| Development cases and keys | Kept outside git, like the sealed ones | The repository is public. Part 1's was not at this stage |
| Part 1's set checks | A validator for pairs, and a grader-only copy of each case | Part 1's fixed counts and its rule on categories reject this design, as the spec expects |
| C and D reuse Part 1's facts | A new register with its own hash | The locked 48 facts describe the original names and formats |

## 3. The pieces

Each piece has its own worktree, `.claude/worktrees/<piece>`, and its own branch from `pt2`, `pt2-<piece>`. In a new worktree
run `uv sync`, and `npm ci` and `npm run build` in `worker/`. Merge into `pt2` with a merge commit once Ruff, mypy and
the offline tests pass. Make that merge commit in the piece's own worktree and push it to `origin/pt2`, without touching
the main checkout, which only follows by fast-forward. A piece edits only the files it owns. To change a shared type, ask first, because every
piece uses them.

### Can start now

| Piece | Goal | Owns | Live fixture | Done when |
|---|---|---|---|---|
| **interface** | The legacy contract: at least three families of change, one mapping registry for both the facade and the generated document | `legacy/interface/`, `tests/legacy/interface/`, `docs/legacy-interface.md` | Reads `original` | Every changed field round-trips against the original server. First, middle, last and empty pages join up with no gap or repeat. 150 tools with no name clash. Invalid requests give a 4xx |
| **records** | The migration history and a versioned recipe with at least four families of change, each labelled visible or silent, with a control | `fixture/legacy/recipe.sql`, `fixture/legacy/recipe/`, `fixture/legacy/lock.json`, `tests/legacy/records/`, `docs/legacy-history.md` | **Sole user of `modified`**, and rebuilds it | Two rebuilds give the same fingerprints. `lock.json` records the changed tables. Constraints and stored totals hold. A coverage matrix shows what is affected and what is not |
| **runner** | `pilot`, `freeze` and `run`: interleaved profiles, one directory for each profile, one spend journal shared by all studies, resume, replacements | `legacy/runs.py` and helpers named `legacy/run_*.py`, `tests/legacy/runs/` | None | With scripted models, a stopped study resumes without repeats, a changed input is refused, and a sealed run cannot start without its freeze. Its code hash leaves out grading and reporting |
| **grading** | `check-cases`, `grade`, `report` and `demo`: pair checks, the five estimates with intervals, the draft analysis plan | `legacy/case_checks.py`, `grading.py`, `report.py`, `demo.py`, `legacy/analysis/`, `tests/legacy/grading/`, `docs/legacy-analysis-plan.md` | None | The spec's worked example gives −20 and −6 points. Identical cells give exactly zero. The demo runs with no credentials |

`interface` and `records` shape the difficulty, so they should agree on one written migration history. `records` writes it in
`docs/legacy-history.md` first and merges that alone, early. `interface` then follows it.

### Have to wait

| Piece | Waits for | Goal and owner's rule | Done when |
|---|---|---|---|
| **dev-questions** | `interface` and `records` merged | 16 questions in eight pairs, with keys for four profiles. Written by a thread that built neither | `check-cases` passes, and every answer was reproduced through each profile's API within the limits |
| **replay** | The same | Part 1's 40 questions, with keys worked out again on the changed records. Part 1's files stay as they are | Each key is stable, changed or dropped, with a reason |
| **facts** (for C and D) | `interface` and `records` merged | A new register from the documentation and history, without seeing any question | C and D carry the same facts, each tested live |
| **pilot** | `runner`, `grading`, `dev-questions`, `replay` | 128 runs, plus the replay. One documented redesign at most | Exposure checked in the traces, and the cost forecast again |
| **sealed-questions** | The pilot, and the recipe and contract frozen after any redesign | 80 questions in 40 pairs. **Isolated**, see section 4 | A second isolated thread has reviewed every key. Only the hash is committed |
| **scored run** | Everything above, and the freeze | 1,920 runs, and 720 more if C and D stay in | No missing attempts, no facade fault in the traces, fingerprints unchanged |
| **report and article** | Grades | `docs/`, then the article | Questions and keys published, then `pt2` merged |

## 4. Who may see what

Every thread runs on the same computer with the same access, so this separation is a rule, not a lock.

| Thread | May read | Must not read |
|---|---|---|
| interface, records, runner, grading, facts | This repository | Any Part 2 question or key |
| dev-questions, replay | The above, and development questions | Sealed questions |
| sealed-questions | `docs/legacy-history.md`, the public API documents, SQL and HTTP on both copies | The recipe, the mapping registry, pilot results, model outputs |
| sealed review | The same, and the sealed set | The same |
| pilot and scored run | Public question files, traces, spend | Sealed keys |

- Sealed work goes in `~/.rest-gauntlet-legacy-sealed`, a local git repository with no remote. **No other thread opens it.**
- Development questions and keys go in `~/.rest-gauntlet/legacy/dev-cases`, and runs in `~/.rest-gauntlet/legacy/studies`.
- **Never push or put in memory** a question, a key, a trace, a credential or the list of changed rows. The recipe is public,
  so it describes populations and not the rows that a question uses.

## 5. Sharing the fixture

There is one pair of copies for all worktrees.

- **`original`:** any number of readers. Nobody rebuilds it while another piece is using it.
- **`modified`:** only `records` uses it, until it is merged. After that, readers only. Each branch checks it against its own
  `lock.json`, so the tests in `tests/legacy/records` fail in any worktree without the current recipe. **Never "fix" that
  by rebuilding.** Merge `pt2` first.
- **Part 1's fixture:** the parity test reads it. Nobody resets or rebuilds it.
- **Paid runs have both copies to themselves**, because other load would change times and could cause timeouts.

## 6. Cost

Part 1's mean cost for one run, worked out again from its records. The prices of both models were the same on 1 January 2027.

| One run | Generated tools (E) | B | C | D |
|---|---:|---:|---:|---:|
| DeepSeek V4.1 Flash | $0.00165 | $0.00250 | $0.00252 | $0.00267 |
| GPT-6.2 Sol | $0.01818 | | | |

Sol's figure covers the 36 of 40 runs whose cost is fully known. The spec has $0.01746.

| Stage | Runs | At Part 1's cost | If runs cost twice as much |
|---|---:|---:|---:|
| Pilot, 16 questions | 128 | $1.27 | $2.54 |
| Replay of Part 1's questions | 320 | $3.17 | $6.34 |
| One redesign and recheck, if needed | 128 | $1.27 | $2.54 |
| Scored core | 1,920 | $19.03 | $38.06 |
| B, C and D with DeepSeek | 720 | $1.85 | $3.69 |
| Preflights, a guess | | $1.00 | $2.00 |
| **Everything** | | **$27.58** | **$55.17** |
| **Without the replay, or B, C and D** | | **$22.57** | **$45.14** |

- Messier APIs should need more requests, so the last column is a planning case and not a limit.
- **Sol is about 92% of the scored core.** Its cost depends on caching: with none at all, its 960 runs would be about $132. Part 1's
  runs read most of their input from cache, so this is a risk to watch and not a forecast.
- **The cap is $50 for every Part 2 model run together**, set by the owner on 1 January 2027. It covers preflights, the pilot,
  the replay, any redesign, the scored run and replacements. After the pilot, forecast again from real costs. If it does not fit, B, C and D go first.
- **One spend journal for all studies**, `~/.rest-gauntlet/legacy/spend.jsonl`, because the cap covers every stage.
- Nothing paid runs until everything that the pilot waits for is merged.
- **No redesign.** On 1 January 2027, after the pilot, the owner chose to keep the legacy contract and the modified records as they
  are, and to go on to the 80 sealed questions. Neither may change before the scored run ends.
