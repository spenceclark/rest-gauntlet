# Runbook for the scored run

40 sealed questions, 6 strategies, 5 models and 3 attempts: 3,600 runs. The forecast is about $23 and 4.5 hours, made
with the lower limits of the pilot, so both may be a little higher. Commands are for PowerShell, from the root of the checkout.

**The sealed questions are passed by path only.** Whoever runs this does not open, list or search the sealed folder. Until the
run is finished they also do not read `records.jsonl`, `manifest.json` or the log, which show the questions' IDs and the
agents' answers. `scripts/schedule_status.py` shows progress without them.

## 1. Freeze

| Step | Who |
|---|---|
| Spencer has approved the limits, the spend and the start, and knows that waiting for a busy provider no longer counts as run time | Spencer |
| Every branch is merged to `main`, including `cases/sealed.sha256`, and CI passes | Coordinator |
| At that commit, `evaluation check` on the sealed set gives the hash in `cases/sealed.sha256`, and every reference route fits `config/limits.toml` | Owner of the keys |
| The `needed` file is made and completed by hand, and its hash is given for the tag | Owner of the keys |
| `~/.rest-gauntlet/fixture`, the sealed folder and `~/.rest-gauntlet/runs` are backed up | Spencer |
| Tests, tag and everything below | Whoever runs it |

Take one checkout to the merged commit. **Nobody edits it until the run is finished**, because a changed file stops a resume.

```powershell
git fetch origin main; git switch --detach origin/main; git status --short
```

```powershell
uv sync --locked; npm --prefix worker ci; npm --prefix worker run build
```

```powershell
uv run pytest -q; uv run pytest -q -m live
```

`git status --short` must print nothing. Then tag, with both hashes in the message, and push the tag:

```powershell
git tag -a scored-freeze -m "Freeze for the scored run. Sealed set HASH, needed file HASH"
```

```powershell
git push origin scored-freeze
```

## 2. Fixture

After the live tests, restore the snapshot. Never use `build` or `import`.

```powershell
uv run python fixture/fixture.py reset
```

It must report that the content matches `lock.json`. During the run, no other thread uses the fixture. Keep the computer awake and
hold back Windows updates.

## 3. Preflight

One easy question that is not sealed, on all 30 pairs. It costs about $0.17.

```powershell
$env:ANTHROPIC_API_KEY = [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY','User'); uv run python -m rest_gauntlet.benchmark preflight $HOME/.rest-gauntlet/runs/preflight-scored --cases tests/data/smoke-cases.yaml --case smoke-ipn --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b,mistral-5-flash,haiku-5.5,luna-6 --ceiling 0.50
```

Go on only if:

- the three OpenRouter models say "listing and prices match". For Mistral that means **the 50% offer still holds**. If it has ended, stop
  and tell Spencer: the scored run would cost about $4 more, and `config/prices.toml` and the tag must change first
- all 30 pairs are `supported`, including **Mistral in E, with its 150 tools**. An `inconclusive` pair was an outage. Try that pair again in a
  new directory, with a ceiling of 0.20. Stop for `unsupported` or `failed`.

Also look at the credit left with OpenRouter, Anthropic and OpenAI. The forecast needs about $11 at Anthropic, $3 at OpenAI and $10 at
OpenRouter, and half as much again is safer.

## 4. Ceiling

| | By the ledger |
|---|---:|
| Spencer's total | $50.00 |
| Harder pilot, preflight and pilot on 150 operations | $5.74 |
| **Left** | **$44.26** |
| Ceiling for this preflight | $0.50 |
| **Ceiling for the scored run, replacements included** | **$43.50** |

That leaves $0.26 unused, which covers a repeated preflight and the two small checks of the 60-call limit ($0.03). The ledger reserves
each request's highest possible cost before sending it, and counts everything ever spent in the directory. **Never raise the ceiling, and
never use a second directory for the scored run.**

$43.50 is the hard stop, not the plan. If `schedule_status.py` projects more than $35 after 300 runs, use `stop` and tell Spencer.

## 5. Start

The keys' owner gives the path of the public case file. It goes in `$cases`, and is not opened.

```powershell
$env:ANTHROPIC_API_KEY = [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY','User'); $cases = 'PATH'; uv run python -m rest_gauntlet.benchmark run $HOME/.rest-gauntlet/runs/scored --cases $cases --strategies A,B,C,D,E,F --models deepseek-v4.1-flash,qwen4-35b,mistral-5-flash,haiku-5.5,luna-6 --attempts 3 --seed 20261229 --concurrency 4 --ceiling 43.50 2>> $HOME/.rest-gauntlet/runs/scored.err | Out-File -Append -Encoding utf8 $HOME/.rest-gauntlet/runs/scored.log; exit $LASTEXITCODE
```

Run it as a background task that reports when it ends. A finished schedule exits with 0, and so does one stopped by `stop`. Any other stop exits with 1.

`scored.err` gets any crash report. It can hold a question, so do not print all of it. This shows only the kind of error:

```powershell
Select-String -Path $HOME/.rest-gauntlet/runs/scored.err -Pattern '^(uv : )?[\w.]+(Error|Exception)\b' | ForEach-Object { $_.Matches.Value }
```

**The first status check must show 3,600 runs in the schedule.** If it shows anything else, the wrong file or options were used: stop, and tell the coordinator.

## 6. Watch

```powershell
uv run python scripts/schedule_status.py $HOME/.rest-gauntlet/runs/scored
```

Check after 2 minutes, then after 15, then every hour, and whenever the task ends. The last line gives the reason for a stop. To
pause, which lets the runs in progress finish:

```powershell
uv run python -m rest_gauntlet.benchmark stop $HOME/.rest-gauntlet/runs/scored
```

| Reason | What to do |
|---|---|
| `finished` | Go to step 7 |
| `requested` | Resume when ready |
| `provider_failures`: five in a row for one model | See below |
| `spend_ceiling` | Do not resume. Tell Spencer what is done and what is missing |
| No `stopped` line, and the task has ended | It crashed or the computer restarted. Resume. The runs in progress start again, and what they cost still counts |

**After five failures in a row,** the status shows the errors. The five runs are recorded as outages and wait for step 7.

1. A 429 or 5xx: wait 15 minutes. Bad key or no credit: Spencer fixes it at the provider.
2. Check that `git status --short` prints nothing, that `git describe --tags` says `scored-freeze`, and that `uv run python fixture/fixture.py check` passes.
3. Give the start command again, unchanged. It goes on with the runs that have no record.

If one model stops the run three times in a row, tell Spencer instead of trying again. Do not drop a model or change a setting.

If it refuses to resume, it names what changed. Put that back. Do not delete `manifest.json`.

## 7. Replace outages

Only when every scheduled run has a record. Give the start command again with `--replace-outages` before the `|`. It reruns the outages
and nothing else, never a wrong answer.

Repeat while outages are left, and **stop as soon as the status shows 3 as the most replacements of one still failing**, since
[analysis-plan.md](analysis-plan.md) allows three for each run. What is still an outage then is reported as missing.

## 8. Afterwards

1. `uv run python fixture/fixture.py check` must still match.
2. Copy `~/.rest-gauntlet/runs/scored` somewhere safe. It is the only copy.
3. The owner of the keys grades the records and makes the report with the frozen commit, as in [analysis.md](analysis.md).
4. Tell Spencer: runs, outages and replacements, missing attempts, spend, and anything that was done differently from this page.
