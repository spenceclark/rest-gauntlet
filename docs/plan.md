# REST Gauntlet build plan

Source: [rest-gauntlet-spec.md](rest-gauntlet-spec.md). Written 28 December 2026 (UTC). This plan covers the build, the pilot, the scored run and publication. Phases 0 to 5 are built and merged, and gate G1 passed on 28 December: see [integration.md](integration.md). The contracts are frozen and described in [contracts.md](contracts.md).

## Decisions

| Topic | Decision | Status |
|---|---|---|
| Sealed questions | A separate Claude thread writes the 40 cases and their SQL. Spencer spot-checks them. | Decided by Spencer |
| Models | Five models: DeepSeek, Qwen, Mistral, Claude and GPT. Muse is dropped, which departs from the spec's six. | Decided by Spencer |
| Claude and GPT tier | Haiku 5.5 and Luna, not Sonnet and Terra. | Decided by Spencer after pilot stage 1 |
| InvenTree image | Build from source at commit `0c74e31`, then pin the resulting digest. | Default, see finding 1 |
| Tool call limit | 80 for each run, not the spec's starting value of 40. It was 60 from pilot stage 2 to the pilot on 150 operations. | Decided by Spencer after the pilot on 150 operations |
| Model request limit | 32 for each run, not the spec's starting value of 24. | Decided by Spencer after the pilot on 150 operations |
| Run time limit | 240 seconds, not the spec's starting value of 180. The other limits are unchanged. | Decided by Spencer after the pilot of the harder questions |
| Lost connections | Retried once for each run, and counted apart from retries of 429 and 5xx. | Decided by Spencer after the pilot of the harder questions |
| Spend cap | $50 in total for all five models, covering the pilot of the harder questions and the scored run. | Set by Spencer, who gave the go-ahead to freeze and start the scored run on 28 December |

## Assessment

The spec is ready to build from. Its run counts and question totals add up. Reducing schema 608 by its rules gives exactly 74 GET operations: 33 order, 18 part, 12 company and 11 stock. (The scope later grew to [150](spec-150.md).) The Qwen 3.5 tokenizer gives 54,397 tokens, which confirms the spec's figure of roughly 54,400.

These points need handling. Each has a default, so none blocks the start.

1. **No tagged image serves API 608.** On 27 December, `latest` was commit `840e4db` (API 611) and `stable` was 1.7.8 (API 570). The demo export records its source as commit `0c74e31`, API 608. Build that commit. If the build fails, moving to another API version changes the spec's target, so ask Spencer.
2. **F has its own response cap.** Cloudflare's docs say `openApiMcpServer` limits final responses to about 6,000 tokens. The spec asks for comparable limits. Default: apply the same cap to API results in every strategy, log each truncation, and review it in the pilot. A's document in the prompt is exempt.
3. **Some answers depend on today's date.** Orders carry an `overdue` field and filter. Exclude these from the cases.
4. **Money can drift.** The dataset has automatic exchange-rate updates configured, and purchase lines in USD, AUD and EUR. Keep the background worker off, and require a stated currency in each money case.
5. **The scope excluded useful data.** BOM, build, pricing and parameter endpoints sat outside the four original prefixes. They are [in scope since the API grew to 150 operations](spec-150.md), so check that "information unavailable" cases still have no answer.
6. **Some fixture areas are thin.** There are 7 return orders, 5 transfer orders and no stock items with an expiry date. Avoid expiry questions.
7. **Abstention reasons are not fully defined.** Fix one short list of statuses and reasons, and show the same list in every strategy and question. Otherwise the format hints at which questions cannot be answered.
8. **`limit` is marked required on the main list endpoints checked.** The server does not enforce it. Without it, the purchase order list comes back as a bare array. Both are candidate facts.
9. **Claude is both builder and contestant.** Disclose this in the article. Sealing the cases reduces the risk but does not remove it.
10. **Code Mode is experimental, and FastMCP 4 changed its OpenAPI API.** Pin exact versions of both in Phase 0.

## Phase map

"Parallel with" means the phases can run at the same time in separate threads once their dependencies are met.

| Phase | Depends on | Parallel? | Parallel with |
|---|---|---|---|
| 0. Foundation and contracts | none | **No** | none |
| 1. InvenTree fixture | 0 | **Yes** | 2, 3, 4, 5 |
| 2. Reduced spec and manifest | 0 | **Yes** | 1, 3, 4, 5 |
| 3. API gateway | 0 | **Yes** | 1, 2, 4, 5 |
| 4. Run loop, providers and usage records | 0 | **Yes** | 1, 2, 3, 5 |
| 5. Case format and evaluators | 0 | **Yes** | 1, 2, 3, 4 |
| *G1. Integration gate* | 1 to 5 | **No** | none |
| 6A. Strategy A | G1 | **Yes** | 6B, 6E, 6F, 7, 8D, 8S |
| 6B. Strategy B | G1 | **Yes** | 6A, 6E, 6F, 7, 8D, 8S |
| 6E. Strategy E | G1 | **Yes** | 6A, 6B, 6F, 7, 8D, 8S |
| 6F. Strategy F | G1 | **Yes** | 6A, 6B, 6E, 7, 8D, 8S |
| 7. Fact register | G1 | **Yes** | all of 6 and 8 |
| 6C. Strategy C (skill) | 6B, 7 | **Yes** | 6D, and any of 6 or 8 still open |
| 6D. Strategy D (overlay) | 6B, 7 | **Yes** | 6C, and any of 6 or 8 still open |
| 8D. Ten development cases | G1 | **Yes** | all of 6, 7, 8S |
| 8S. Forty sealed cases | G1 | **Yes, isolated thread** | 6, 7, 8D, 9, 10, 11 |
| *G2. Preflight gate* | all of 6, 7, 8D | **No** | 8S may continue |
| 9. Development pilot | G2 | **No**, stage 1, tier decision, then stage 2 | 8S, 10, 11 |
| 10. Analysis and reporting code | G1 | **Yes** | 6 to 9 |
| 11. Postman AI Readiness | 6D | **Yes** | 9, 10 |
| *G3. Freeze and spend approval* | 8S, 9, 10 | **No** | none |
| 12. Scored benchmark | G3 | **No** | 11 |
| 13. Results and publication | 11, 12 | **No** | none |

```mermaid
flowchart LR
  P0[0 Foundation] --> P1[1 Fixture] & P2[2 Spec] & P3[3 Gateway] & P4[4 Run loop] & P5[5 Evaluators]
  P1 & P2 & P3 & P4 & P5 --> G1{G1}
  G1 --> A[6A] & B[6B] & E6[6E] & F6[6F] & P7[7 Facts] & D8[8D Dev cases] & S8[8S Sealed cases] & P10[10 Analysis]
  B & P7 --> C6[6C] & D6[6D]
  A & C6 & D6 & E6 & F6 & D8 --> G2{G2}
  G2 --> P9[9 Pilot]
  D6 --> P11[11 Postman]
  P9 & S8 & P10 --> G3{G3 Spencer approves}
  G3 --> P12[12 Scored run]
  P12 & P11 --> P13[13 Publish]
```

The two best points to split work are after Phase 0 (five tracks) and after G1 (up to eight). The longest chain is 0, then 1 to 5, G1, 6B and 7, 6C and 6D, G2, 9, G3, 12, 13.

## Phases

### 0. Foundation and contracts
- Create the uv project on Python 3.14 with pytest, linting and CI. Pin all dependency versions.
- Define the shared contracts that let later tracks work apart: strategy interface, gateway interface, final answer schema, case schema, run record, usage record and limits config.
- Provide a stub API and a stub model so tracks can test without InvenTree or paid calls.
- Start the effort log: hands-on time, agent time, changed lines and manual corrections, tagged as shared or by strategy.
- Confirm Docker, Node and the OpenAI, Anthropic and OpenRouter keys on Spencer's computer. The keys are read from Windows user environment variables, never from a file.

**Done when** the stubs complete one fake run end to end and the contracts are committed.

### 1. InvenTree fixture
- Build the image at `0c74e31`, import dataset `d3f0a9b`, and run migrations. Record the digest, import steps, time zone and hashes.
- Keep the background worker off. Create a dedicated read-only API user and a separate read-only database user for SQL.
- Script a reset that restores the same snapshot.

**Done when** the server reports API 608, two resets give identical hashes, and write requests are refused.

### 2. Reduced spec and manifest
- Vendor schema 608 with its hash. Filter to GET on the paths in scope, keeping path parameters, security definitions and all referenced components.
- Emit compact JSON and an operation manifest. Measure size per model tokenizer or provider count.

**Done when** a test confirms 150 operations and no unresolved references, and the output is byte-identical on each run.

### 3. API gateway
- Enforce allowed origin, method and paths. Reject redirects outside scope.
- Enforce per-run limits: 100 requests, 5 s each, 30 s cumulative and 4 at once. Reserve slots before dispatch and cancel outstanding work at a limit.
- Apply the shared response cap, log truncation and denied attempts, redact credentials and emit OpenTelemetry spans.

**Done when** tests cover every limit, including concurrent requests, against the stub API.

### 4. Run loop, providers and usage records
- Build one Pydantic AI loop for all strategies, with the 240 s, 32-request and 80-tool-call limits, one format repair, one retry on a transient 429 or 5xx, and one on a lost connection.
- Add OpenAI, Anthropic and OpenRouter routes. Pin upstreams and disable fallbacks. Add cache controls.
- Store one redacted usage record per model request. Map cached and reasoning tokens per provider so they are not counted twice.
- Add the seeded balanced scheduler, resume support and a hard spend ceiling.

**Done when** recorded provider responses produce correct costs, and an interrupted schedule resumes without repeating or losing runs.

### 5. Case format and evaluators
- Implement the Pydantic Evals dataset format and custom evaluators for exact values, decimal money, unordered multisets, rankings and abstentions.
- Fix the abstention list from finding 7.
- Build offline regrading from stored outputs.

**Done when** each evaluator passes tests with right answers, plausible wrong answers, missing data, extra records and wrong types.

### G1. Integration gate
- Run a scripted run through the real fixture, gateway, loop and evaluator.
- Compare the live server's schema and sample responses with the reduced spec. Record any mismatch.
- Freeze the contracts.

### 6. Strategies
Each strategy is an adapter only: no calculations, automatic pagination, joins or question-specific functions.

- **6A.** Full compact spec in the stable prompt prefix, plus one generic GET tool.
- **6B.** Resource list, keyword search, operation lookup and schema lookup, plus the same GET tool. Freeze tokenisation, fields, ranking, tie-breaks, result limits and reference expansion.
- **6C.** 6B plus an always-loaded SKILL.md generated from verified fact IDs.
- **6D.** 6B over the spec with an OpenAPI Overlay generated from the same fact IDs. Test that annotations survive lookup, and that search ranking is identical to 6B.
- **6E.** All 150 tools generated by FastMCP from the reduced spec, with no deferred loading.
- **6F.** Cloudflare Code Mode in a separate local Worker. Its host callback calls the gateway. Test that generated code has no direct network access.

**Done when** each strategy answers a simple lookup through the gateway, using a low-cost model.

### 7. Fact register
- Write facts from pinned docs, source and repeatable probes. Give each an ID, source, verification and affected fields.
- Check each against a second source or behaviour test. Drop disputed facts.
- Lock the register, then generate the inputs to 6C and 6D from it.

**Done when** every fact has two forms of support and a test confirms that C and D use the same fact IDs.

### 8D. Development cases
- Write 10 cases covering all seven categories, with SQL and a verified REST route for each.
- Publish the list of development templates first, before writing the cases, so 8S can start straight away and avoid them. Include the five `smoke-` templates in `tests/data/smoke-cases.yaml`, whose answers every build thread can read.

### 8S. Sealed cases (isolated thread)
- Give the thread only the fixture, reduced spec, case format, category counts, abstention list and development template list. It must not see strategy code or the fact register, and must not work on either.
- Give it the "Response cap and case design" section of [integration.md](integration.md) too.
- Write 40 cases to the spec's distribution: 6, 6, 8, 6, 6, 4 and 4. Write SQL independently, materialise answers, and verify a permitted REST route for each answerable case.
- Store everything outside this repository, in a folder no build thread opens. Commit only a hash of the sealed set.
- Spencer reviews a sample. Suggested: 10 cases, including all 4 abstentions and at least one per category.

**Done when** all 40 pass their own checks, Spencer has reviewed the sample and the hash is committed.

### G2. Preflight gate
- Select one exact model for each of the five families. For Claude and GPT, preflight both tier candidates. Record IDs, upstreams, settings, region and pricing date.
- Check context capacity, 74-tool acceptance, parameters, tool execution and final format for every model and strategy pair: 30 in the benchmark, plus 12 for the extra tier candidates. Report unsupported pairs; do not work around them.

### 9. Development pilot
- **Stage 1:** DeepSeek and Qwen, 120 runs. Fix problems before continuing. Run on 28 December: see [pilot-stage-1.md](pilot-stage-1.md).
- **Tier decision:** Spencer picked Haiku and Luna over Sonnet and Terra after stage 1.
- **Stage 2:** Mistral 5 Flash, Haiku 5.5 and Luna, 180 runs. Run on 28 December: see [pilot-stage-2.md](pilot-stage-2.md).
- **Harder questions:** ten more, on all five models, 300 runs. Run on 28 December: see [pilot-hard.md](pilot-hard.md).
- **150 operations:** all 20 questions on the larger API, 600 runs. Run on 28 December: see [pilot-150.md](pilot-150.md).
- Review p95s, every limit hit and all truncation. Revise limits globally only.
- Produce the cost and duration forecast by model and strategy. Repeat affected pilot runs if a change alters behaviour.

### 10. Analysis and reporting code
- Build tables for accuracy, abstention, consistency, latency, API load, tokens and the three cost measures.
- Add paired question-level bootstrap intervals, treating repeats as nested. Test on synthetic data, then on pilot output.

### 11. Postman AI Readiness
- Score the reduced spec and D's enriched spec. Archive the score, confidence, warnings and CLI version.

### G3. Freeze and spend approval
- Tag the commit. Freeze limits, models, prices, prompts, facts, schedule and evaluators. Confirm the sealed hash.
- Recheck that the sealed cases' reference routes fit the final limits.
- **Spencer approves the forecast and sets the spend cap.** This is the one step that starts major paid work.

### 12. Scored benchmark
- Follow [scored-run.md](scored-run.md).
- Run 3,600 attempts on the frozen commit in schedule order, with constant concurrency so latency is comparable.
- Watch only for infrastructure failures and spend. Make no tuning changes. Log replacements separately and never rerun a wrong answer.

### 13. Results and publication
- Regrade from stored outputs and confirm that scores reproduce. Generate the report and disclose missing cells.
- Prepare the package listed in section 6 of the spec, now including the sealed cases. Check it for secrets and redistribution limits.
- Spencer approves before anything is made public.

## Budget

The scored run is 40 questions × 6 strategies × 5 models × 3 attempts = 3,600 runs. The pilot adds 300 runs, about 8% more. The spec's six-model figures were 4,320 and 360.

| Step | Cost | Basis |
|---|---:|---|
| Pilot stage 1: DeepSeek and Qwen, 120 runs | $0.38 | Measured |
| Pilot stage 2: Haiku, Luna and Mistral, 180 runs | $1.29 | Measured, with preflight. Haiku and Luna are our estimate from token counts |
| Pilot of ten harder questions, five models, 300 runs | $1.40 | Measured in the same way |
| Pilot on 150 operations, five models, 600 runs | $3.94 | Measured in the same way, with $0.17 of preflight |
| Scored run: Haiku 5.5 | $11.18 | Forecast from the pilot on 150 operations, weighted to the planned mix |
| Scored run: Mistral 5 Flash | $4.36 | The same, at OpenRouter's discounted price |
| Scored run: DeepSeek and Qwen | $5.17 | The same |
| Scored run: Luna | $2.75 | The same |
| **Scored run, five models** | **$23.45** | The same, 90% range about $20 to $27. $44.66 of the $50 is left |

The first plan said $3 to $5 for stage 1, and $60 to $110 or $270 to $480 for the scored run.

The range covers only which questions were drawn. [pilot-150.md](pilot-150.md) and [pilot-stage-2.md](pilot-stage-2.md) explain what could raise the cost, mainly questions that make Haiku read long lists. Sonnet and Terra were projected at $84 to $122 before Spencer chose. Prices are in `config/prices.toml`, checked 28 December 2026.

## Main risks

| Risk | Response |
|---|---|
| Image build at `0c74e31` fails | Try this first in Phase 1. Ask Spencer before changing the API version |
| Sealed cases leak into build work | Separate thread and folder, with only the hash in the repository |
| A model rejects 150 tools or A's context | Found at G2 and reported as unsupported |
| Low-cost models fail so often that strategies look alike | Check at the tier decision after stage 1 |
| Provider changes a model mid-run | Pin versions where possible, record returned IDs, finish the run in one short window |
| Truncation distorts results | Shared cap, logged and reviewed in the pilot |

## Next step

Phases 6A, 6B, 6E, 6F, 7, 8D, 8S and 10 can start, each in a separate thread. Read "Response cap and case design" in [integration.md](integration.md) before writing cases.
