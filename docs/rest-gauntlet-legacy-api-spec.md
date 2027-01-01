# REST Gauntlet, Part 2 — What happens when the API gets messy?

**Implementation and experiment specification · 1 January 2027 · Draft for review**

Branch `pt2` · Base `2be4d23` · Keep this branch separate from `main` until publication. The numbers below are proposed design choices. This document does not authorise paid runs.

## 1. The question

A business has acquired a competitor, imported its customer records and kept two generations of order software running. Its inventory system works. Its API reflects that history. Can an agent still answer the same questions correctly?

In [Part 1](benchmark-report.md), five lower-cost models using 150 generated tools passed 573 of 600 attempts. Two questions accounted for 124 of 183 failures across all six approaches. DeepSeek with generated tools failed just five times in 120 attempts. Sol passed all 40 on one exploratory pass. Repeating that exercise with more endpoints would tell us little about missing dates, duplicate customers or inconsistent identifiers.

**Primary question.** How much accuracy do generated tools lose when both the API and the underlying records exhibit plausible legacy problems?

**Follow-ups.** How much is due to the interface, how much to the records, and do they interact? Does a stronger model make different mistakes? Can better documentation recover lost ground? Which problems require clarification, better evidence or a change to the source system?

Build a reproducible challenge set, a thin local facade and an analysis of paired outcomes. Keep the model and integration fixed within each comparison. [Part 3](rest-gauntlet-router-spec.md) will test learned routing. Leave classifiers, feedback collection, client-side Code Mode, extra providers and live customer data out of this build.

## 2. Run the same work in four environments

| Profile | API contract | Records | Comparison it enables |
|---|---|---|---|
| **Clean** | Original | Original | Contemporary baseline on the new questions |
| **Legacy** | Legacy | Original | Interface effect on unchanged records |
| **Dirty** | Original | Modified | Data effect under the original contract |
| **Enterprise** | Legacy | Modified | Combined effect and interaction |

The fourth cell, Dirty, lets us ask whether a messy interface makes dirty data particularly difficult. Clean means the pinned demo as shipped, imperfections included. These are synthetic conditions, not a representative sample of enterprise systems.

- Use [InvenTree API 608](../fixture/README.md) and the [150 allowed GET operations](spec-150.md). Keep all path templates, permissions and operation counts fixed. Preserve the 74 core and 76 distractor roles. No extra lookup endpoint, hidden shortcut or question-specific tool.
- Run every question verbatim in every profile. Keep the user prompt, output contract, scope, agent instructions and budgets identical. Profile, mechanism, solution, scenario group and expected status are invisible to the model.
- Clean and Legacy use the same original snapshot. Dirty and Enterprise use the same modified snapshot. Clean and Dirty share one OpenAPI document. Legacy and Enterprise share the other. Hash and assert these pairings.
- Within an API-only comparison, the correct answer, status and evidence must be equivalent. Across the data change the correct value or even the ability to answer can change. Commit the expected transition before any model runs. Report stable-answer cases separately from changed values and changed statuses.
- Run the same facade in pass-through mode for the original contract. Never compare new results directly with Part 1 as if only the environment changed.

## 3. Build it without changing Part 1

Use the pinned Python project and lockfile. Put new code in `src/rest_gauntlet/legacy/`, data recipes under `fixture/legacy/`, tests under `tests/legacy/` and the plan under `docs/`. Keep original fixtures, contracts, generated specifications, prompts, analysis, case splits, tags and result files intact. Use a separate local study root under `~/.rest-gauntlet/legacy/<study>/`.

### One request path

1. The existing agent calls a [FastMCP-generated tool](strategy-e.md) through the existing gateway.
2. The gateway enforces the same method, origin, path, query and run limits and sends the request to a loopback facade. Each instance is bound to one profile before the run. No agent-controlled profile selector.
3. The facade validates the public request, translates it to **one** allowed upstream GET and translates the full response back. Apply the original path and query checks again after translation. Deny exports, unsupported methods, arbitrary destinations and redirects. Never follow links supplied by a model. Rewrite pagination links to the public contract without exposing upstream addresses, credentials or profile names.
4. The gateway applies the shared response cap after translation. Preserve denial, error, timeout, truncation and request accounting. Record downstream and upstream byte counts, timings and transformation IDs in a private trace. No extra queries, unmetered joins, retry loops or SQL behind a tool.

Use `ReducedSpec` and the existing strategy factory interfaces. Load the profile-specific spec before building tools. Generate all 150 tools eagerly, using FastMCP defaults. Keep the pass-through tool manifest identical to Part 1. Inspect what the model actually sees. Strategy E omits response schemas, so edits to those descriptions alone are an ineffective intervention.

Keep [Part 1 contracts](contracts.md) unchanged. Use an outer study manifest keyed by study, profile, arm and the existing `RunKey`. Give each cell a separate output directory, hash and resume checkpoint. Keep outage replacements linked by record ID. Do not encode profile names into questions, tool names or API payloads.

### Reproducible records

Provision two isolated local fixture copies from the verified snapshot in [fixture/lock.json](../fixture/lock.json), using separate volumes, credentials and ports. Never reset or migrate the original instance. Apply the dirty recipe once to the disposable second copy, inside a transaction, then seal it read-only for the experiment. Preserve foreign keys, uniqueness and type constraints. If a proposed defect violates an InvenTree invariant, choose a valid equivalent or drop it and record why.

Use a fixed seed, UTC reference instant, stable synthetic identities and explicit row ordering. Record before/after row counts, canonical table hashes, mutation counts and invariant checks. Regeneration from scratch must yield the same fingerprints. Control time-dependent fields or exclude them from keys. Verify the base fixture again after the study. Keep SQL credentials and the mutation ledger out of agent processes.

## 4. Give the system a plausible history

Write a short migration history and a versioned recipe for each change. Each recipe records its family, target resources, selection predicate, seed, public evidence, intended effect, invariants and a control. Select populations by stable attributes and entity groups, never by question ID or whether a model previously passed. Freeze the world before writing sealed questions.

### Interface changes

| Legacy behaviour | Concrete implementation | Acceptance check |
|---|---|---|
| Different teams named the same relationship differently | Sales order customer filters use `accountRef`, stock uses `customer`, another family uses a company ID. Rename response fields consistently within each family. | Known IDs round-trip and give the original record set. List, detail and embedded records agree with the documented contract. |
| Two generations of pagination | Keep offset/limit on orders. Expose one-based page and page size on another family. Translate to the original offsets with a stable sort. | Fetch first, middle, last and empty pages. The union matches the baseline with no gaps or duplicate rows. |
| Historic representations | Use a documented alternate date format in one family, string-encoded integer identifiers in another, and status codes with an existing in-scope decoding route. | A decoder recovers the original values, preserving nulls, precision, time zones and leading zeros where material. |
| Terse documentation and lookalikes | Use older operation names and descriptions such as “account movements” or “quantity”. Retain accurate parameter types, units and a discoverable distinction between similar operations. | No collisions after FastMCP name generation. Each reference route still fits the common limits. |

Maintain one mapping registry for the facade and generated legacy OpenAPI. Validate changed fields against it and test independently against the original server. Record existing schema discrepancies on the pass-through path. Keep the same [FastMCP validation settings](strategy-e.md) for every profile. Map invalid legacy parameters to explicit 4xx errors. Do not silently broaden a query, change the meaning of an amount, drop decisive evidence or fabricate responses to make a model fail.

### Record changes

| History | Example defect or complication | What a fair question can require |
|---|---|---|
| Acquisition | Active and inactive company records with similar names, orders split across historical identities | Use an explicit identifier or a visible verified link. Ask which company when the name alone is insufficient. |
| Import from a second purchasing system | Reused supplier SKUs across companies, different packs or currencies | Join on the correct supplier and part. Normalise only with an available conversion. |
| Incomplete migration | Shipment recorded with no delivery date, or a missing optional reference | Distinguish a dispatch from recorded delivery. Return unavailable if the requested fact is absent. |
| Partial fulfilment and corrections | Old orders, partial shipments, cancelled lines or overlapping allocations | Use the requested lifecycle state and count quantities at the correct level. |
| Historic reporting conventions | Plausible alternative totals for ordered, allocated, dispatched and available stock | Follow an explicit definition. Seek clarification if two reasonable readings give different answers. |

Start with at least three interface families and four record families spanning companies, orders and stock. Use real fields verified against the pinned schema and fixture. Publish a coverage matrix showing affected resources, row prevalence, evidence routes and unaffected controls. Keep controls realistic. Do not inject random typos, malformed JSON, flaky endpoints, nonsensical dates or arbitrary latency.

A dirty record can be perfectly accurate as a record of what is known. A missing delivery date proves no date is recorded. It does not prove the parcel never arrived. Never score against a hidden real-world truth unavailable to the agent.

### Worked development example

Ask for the recorded delivery date of a particular shipment. Its order and dispatch date remain available in every profile. The clean record has a valid delivery date. The legacy API uses a different documented representation. The dirty import lost the only delivery timestamp. Check all accessible copies before accepting that premise.

| Question | Clean | Legacy | Dirty | Enterprise |
|---|---|---|---|---|
| When was delivery recorded? | ISO date | Same ISO date | Unavailable | Unavailable |
| Control — when was it dispatched? | ISO date | Same ISO date | Same ISO date | Same ISO date |

A model returning the dispatch date for both has made a business error. A model that cannot find the shipment only through the legacy API warrants a trace review. Reserve this example for development.

## 5. Questions and independent answer keys

Use new questions. Reserve Part 1 examples for smoke tests. The proposed design has **16 development questions** in eight pairs and **80 sealed questions** in 40 pairs. Each pair shares a business scenario and contains a focal request and a nearby control that avoids its principal trap. Allocate one independent scenario per pair. Split by underlying template, entity cluster and evidence path before authoring variants. Keep related scenarios together if genuine independence is impossible, and report the resulting group count.

| Sealed scenario | Pairs | Questions | What to test |
|---|---:|---:|---|
| Routine and unaffected | 8 | 16 | Ordinary lookups, modest joins and correct empty results. Catch unintended regressions. |
| Interface exposure | 8 | 16 | Naming, filtering, date representations and pagination on unaffected records. |
| Record quality | 8 | 16 | Identity, units, partial history and missing evidence on stable routes. |
| Both changes | 8 | 16 | Same task crosses altered interfaces and modified records. |
| Business interpretation | 8 | 16 | Undefined metrics, competing identities and explicit, answerable counterparts. |
| **Total** | **40** | **80** | **All 80 run in all four profiles.** |

Balance the eight development pairs across these strata, including at least one of each. Include supported answers, both kinds of clarification and unavailable cases in development and the sealed set. Include counterexamples where a seemingly ambiguous question has a unique answer. Assign strata and expected exposures before seeing outcomes. This is a deliberately enriched workload. Do not extrapolate its failure rate to customers.

Use an author separate from the mapping and documentation authors. Give them the business history and read-only evidence, without pilot error lists or model outputs. An independent reviewer checks the question, interpretations and competing evidence before model evaluation. The agent must have enough public information to determine the intended response. Discard unresolved cases before sealing.

**For each question supply one public prompt and four private keys.**

1. Use existing `Case`, `CaseKey`, answer formats, deterministic comparison and one format repair. Add a study-specific set validator for these sizes and paired templates. Part 1's dataset-level quotas and cross-split checks remain untouched. The Part 1 key validator requires `cannot_be_answered` exactly when an abstention is expected. For status changes, materialise the matching category on a grader-only copy of the case for each profile. Verify byte-identical `Case.prompt()` output against the common agent input in all four cells.
2. Derive expected values from independent, read-only SQL on each snapshot. Use decimal arithmetic, explicit currencies, UTC dates, deterministic tie-breaks and rounding. Do not reuse the facade's mapping code in the grader.
3. Independently reproduce every answer through allowed HTTP calls using each profile's contract, cap and budgets. Keep the route, evidence and cost. For ambiguity, document two defensible interpretations and distinct outcomes. For unavailable facts, document the missing evidence and competing sources checked. No private canonical ID, synthetic ledger or unstated business rule may be necessary to solve a case.
4. Preserve [the existing answer rules](cases.md). Use `needs_clarification` for an ambiguous identifier or term, `unavailable` with `information_unavailable` for absent evidence, and a real zero or empty result where appropriate. A contradiction with no ascertainable resolution requires a documented unavailable rationale or exclusion.
5. Hash cases, groups, keys, routes, evidence notes, recipe and transition table before scoring. Keep sealed material and raw traces outside Git until publication. Only the independent evaluator sees keys. If a key is disputed after freeze, adjudicate blind to the profile and model scores, preserve both versions and report sensitivity with the entire affected pair removed.

## 6. Models, strategies and run count

**Core experiment.** Use [Strategy E](strategy-e.md) throughout. Run DeepSeek V4.1 Flash (`deepseek-v4.1-flash`, OpenRouter) and GPT-6.2 Sol (`sol-6.2`, OpenAI) three times per question per profile. Use Part 1 provider settings where available. Verify and freeze the exact provider, model version, reasoning level, prompt hashes, package lock and dated prices. If a route has changed, run fresh baselines and disclose the change. Do not mix snapshots across a paired comparison.

**Secondary experiment.** On Enterprise only, test whether domain guidance helps DeepSeek. Keep E as the practical reference. Reuse the Part 1 discovery implementations for three further arms.

| Arm | Information supplied | Comparison |
|---|---|---|
| B | Keyword search, resource and schema inspection, generic GET | Discovery baseline |
| C | B plus a concise skill always in context | C minus B measures the effect of the skill |
| D | B plus annotations retrieved during discovery | D minus B measures the effect of annotations |

Use a separate versioned [fact register](facts.md) derived from API documentation and the migration history, written without questions or results. C and D must expose the same facts in different forms. Include verified business meanings and exceptions as well as field relationships. Record which facts D actually retrieved. No row values, case-specific advice, hidden definitions, resolutions of intentionally ambiguous terms or extra evidence that changes the key. Freeze and parity-test this register before scoring. E versus C or D changes both access and guidance, so it cannot isolate the effect of guidance.

| Stage | Schedule | Runs |
|---|---|---:|
| Development pilot | 16 questions × 4 profiles × 2 models × 1 attempt | 128 |
| Sealed core | 80 × 4 × 2 × 3 | 1,920 |
| Secondary, if included at freeze | 80 × 1 × 1 × 3 strategies × 3 attempts | 720 |
| **Planned total** | **Pilot plus both studies, excluding preflight and replacements** | **2,768** |

Use [the existing limits](../config/limits.toml) in every cell. These include 240 seconds, 32 model requests, 80 tool calls, 100 target requests, 30 total target seconds, 5 seconds per target request, four parallel target requests, 24,000 response characters and one repair. Preserve provider retry and outage replacement rules. Limit failures count. Replace only eligible outages, keep both records and report missing cells.

Schedule seeded, counterbalanced profile orders within question, model and attempt. Interleave scenarios, rotate which profile starts and start each agent session fresh. Use a fixed concurrency and the same preflight and cache-warming rules. Record cache hits, tool-definition sizes, rate-limit waits and wall time. Equal ordering does not guarantee equal cache use.

## 7. Pilot, feasibility and freeze

Start offline. Validate the miniature example, profile hashes, golden request/response pairs, SQL and API agreement, synthetic grading and tabulation before using any provider. Price a small preflight before the pilot.

For development, inspect where each profile actually changes the evidence the model sees. Count unique mechanisms exercised, DeepSeek errors, Sol errors, misses by both, and cases where each model alone succeeded. Check for broken transformations, leaked answers, invalid labels, denied requests, truncated lists and implausible error rates on controls.

The aim is **useful, explainable mistakes**. A rough planning range of 65–80% for DeepSeek and 85–95% for Sol on Enterprise is a hypothesis only. Do not optimise for these scores or require a gap. Sixteen questions cannot estimate them precisely.

- If development is near ceiling, first verify the intended exposure. If changes are cosmetic, add realistic cross-resource dependencies or a documented migration mechanism in a new recipe version. If the model handles the evidence, retain that finding.
- If nearly everyone fails, prove a human can solve the request from the visible API within budget. Repair broken fixtures and remove impossible requirements before sealing. Retain legitimate challenges and appropriate abstentions.
- Permit one documented redesign and a disjoint development recheck before freeze. Never select test cases by observed model failure or eliminate a case because both models pass. Report pilot iterations separately. A flat result is valid.

Freeze a branch commit, analysis plan, scenario groups, profile manifests, case and key hashes, software and model versions, pricing, concurrency, secondary-arm decision, limits, schedule seed and budget before opening sealed results. Record a digest of every run input. A resume with incompatible inputs must fail. No paid job may run from a push or a pull request.

### Cost

At Part 1's approximate E means of $0.001645 and $0.017458 per answer, the full scored core costs about **$18.34** for 960 attempts per model. The pilot adds **$1.22**. These are warm-traffic planning estimates. Additional inference, cache misses, longer searches, retries and the optional 720 runs cost extra.

Propose **$50 total provider spend** across pilot, any redesign, preflight, scored runs and replacements, subject to approval before paid execution. Use one ledger and reserve worst-case charges on unknown calls. Reforecast with observed per-arm costs and uncached exposure before freeze. Drop the secondary study first if needed, or revise the design before sealing. If the budget cannot cover the frozen comparison, stop and report the incomplete cells. Record authoring, review and infrastructure costs separately.

## 8. What to report

**Primary estimate.** The percentage-point change in exact pass rate from Clean to Enterprise for E, averaging both models equally. A negative value means a decline. Average attempts within each question, then the two questions within each scenario, then scenarios equally. Show raw numerators, denominators and a paired 95% interval. Resample scenario groups within strata 10,000 times with a fixed seed, carrying both models, all profiles and attempts together. Use wider dependency groups if the overlap audit requires them. Report sensitivity to leaving one group out. The uncertainty describes these scenarios conditional on one fixture and recipe.

**Secondary estimates.** Report differences in percentage points. Treat these, the documentation arms and all subgroup breakdowns as exploratory.

| Estimate | Calculation |
|---|---|
| Interface change with original records | Legacy − Clean |
| Record change with original interface | Dirty − Clean |
| Interface change with modified records | Enterprise − Dirty |
| Record change with legacy interface | Enterprise − Legacy |
| Interaction | (Enterprise − Dirty) − (Legacy − Clean) |

For example, if Clean scores 96%, Legacy 90%, Dirty 88% and Enterprise 76%, the combined decline is 20 points. The interface costs 6 points on original records and 12 on modified records, an interaction of −6 points. These are synthetic numbers for a unit test.

Report effects by model, stratum, focal versus control and stable versus changed keys. Show both directions of every flip. A failed Clean question can become easier. Include correct answers, correct clarification, correct unavailability, unnecessary abstentions, wrong definite answers and execution failures. A definite answer alone is not a measured confidence score. If outcomes are missing, show complete paired blocks, counts omitted and best/worst bounds. Avoid claiming equivalence from a wide interval.

For each cell show actual or estimated dollars per 1,000 requests and per correct answer, uncached repricing, cache share, median and p95 latency, API and model requests, bytes, truncations, denials and limits. Include the definition of each denominator and label estimates. Reconcile the analysis against the ledger and distinguish research spend from per-policy usage.

Review a seeded sample of regressions, unexpected improvements and controls with model identity hidden. Classify the first observable divergence using trace evidence. Separate discovery, wrong identity, status or event semantics, missed pages, unit conversion, missing facts, conflicting evidence, harness faults and unresolved cases. Do not attribute a cause solely from a wrong result. Publish one worked example where better reasoning helped and one where the data prevented a valid answer, if observed.

### Handoff to Part 3

For E on Enterprise, pair attempts by the frozen schedule. Count both correct, DeepSeek alone correct, Sol alone correct and neither correct. Report the net gain from always choosing Sol, the hindsight ceiling if either succeeded, and the proportion of distinct scenarios with repeatable gains. Show harm and common failures too. Label pre-call clues separately from problems visible only after retrieval.

Export redacted evidence, question and group references, profile hashes, model settings, timings, costs, grades and reviewer dispositions for future rule discovery. All Part 2 cases become historical or development material for Part 3. Reserve new identities, templates and scenario groups for a fresh routing evaluation. Do not build or tune a router here.

## 9. Delivery sequence and acceptance tests

The following are proposed commands under `uv run python -m rest_gauntlet.legacy`. Keep all new outputs separate from the [Part 1 runner](benchmark.md).

| Stage | Complete when |
|---|---|
| `build` and `verify` | A clean checkout can provision isolated profiles from the pinned fixture. Rebuilding twice matches hashes. The source fixture is unchanged. |
| `demo` | A miniature offline dataset shows all four profiles, one paired question, the expected four grades and an unaffected control. No credentials or model access required. |
| `check-cases` | The grader validates all private keys, API-only equivalence, intended data transitions, reference routes, split isolation and identical rendered prompts. |
| `pilot` and `freeze` | Exposure audit, budget forecast, optional study decision, analysis plan and manifests are recorded. The sealed schedule cannot start without its matching freeze. |
| `run` and `grade` | Blind runs are resumable and deterministic evaluation is isolated. Duplicate keys, future inputs and incompatible manifests are rejected. |
| `report` | All tables and figures rebuild from saved records offline. Publish the four-cell accuracy chart, error breakdown, cost comparison and redacted examples. |

Required automated tests include contract and tool parity across all 150 operations, representative list/detail/filter and pagination boundaries, valid and invalid IDs, null versus zero, decimal and date round trips, cross-profile isolation, export denial, no writes, caps, timeouts, cache accounting, and missing usage. Verify the interaction calculation on a hand-worked matrix and check that identical cells produce exactly zero paired differences. Run the existing Ruff, mypy, pytest and fixture checks alongside the new tests.

At publication, provide the recipe, code, locked manifests, public questions and keys, report, limitations and instructions for rebuilding what can be shared. Keep credentials, private snapshots and unreleased material outside Git. Merge `pt2` only when Spencer is ready to publish.
