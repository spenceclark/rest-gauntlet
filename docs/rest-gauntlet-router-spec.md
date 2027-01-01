# REST Gauntlet, Part 3

## Can an agent learn when to call a stronger model?

**Experiment and implementation specification** · 29 December 2026 · Proposed design for review

A user comes back a week later and flags an answer as wrong. Can a model work out what went wrong, write a rule that recognises similar requests in future, and show that following that rule is worth the money?

**Deferred until [Part 2, the legacy enterprise API experiment](rest-gauntlet-legacy-api-spec.md), is complete.** This is the original routing proposal. Revisit its fixture, feedback volume, model pair and budget using Part 2 results before implementation. Use previously evaluated cases for historical evidence only. Reserve fresh scenarios for routing evaluation.

Build this as the third experiment in [REST Gauntlet](https://github.com/spenceclark/rest-gauntlet). Keep the earlier studies reproducible. The output is a working router, an inspectable history of how its rules changed, and a benchmark that can give an honest negative result.

### The decision this should inform

For an application using generated MCP tools, should we pay for a stronger model on every request, let a cheap model decide which requests look difficult, or teach it where this particular application has failed? If we already know the recurring mistake, would a sentence of guidance fix it more cheaply?

The most useful result would be a cost and accuracy curve with an identifiable operating point. An equally useful result would be finding that a simple rule, direct guidance or a fixed model performs just as well.

## 1. Scope and defaults

| Component | First implementation |
|---|---|
| Target | Part 1's pinned InvenTree demo snapshot and the same 150 read-only operations |
| Answering agent | Strategy E throughout. Keep the generated FastMCP tools, validation settings, prompts, structured answers and deterministic grading unchanged |
| Default model | DeepSeek V4.1 Flash, `deepseek-v4.1-flash` through the existing OpenRouter route |
| Escalation model | GPT-6.2 Sol, `sol-6.2` through OpenAI |
| Online classifier | A separate short DeepSeek call with no tools. Record its cost and latency even when it chooses DeepSeek |
| Offline rule author | Sol, in a separate session with a constrained output schema. Record this dual role. It never grades its own answers |
| Routing unit | One user question. Choose before the first tool call and keep that model for the entire run |
| Learning | Offline batches of confirmed feedback, versioned rules, evaluation and promotion. No model training required |
| Second model pair | Optional replication with Qwen4 35B as the default, after the primary comparison is locked |

Pin model IDs, provider routes, prices, settings, package lock, fixture content hash and prompts in the run manifest. If a model has changed, record a new experiment version and establish fresh baselines. Never quietly merge results across versions.

**Outside the first build** are a hosted service, a general-purpose gateway, live customer data, a complete feedback UI, mid-conversation handovers and a second comparison of API integrations. Implement the feedback interface as local commands and append-only records. The production part of this experiment is a simulation.

## 2. Why this is worth testing

In Part 1, DeepSeek with generated tools passed 115 of 120 attempts. Its five errors came from two questions. One confused goods on a return order with goods received. The other required clarification of an ambiguous ranking. Sol passed all 40 questions in a single pass.

Substituting Sol's recorded answers on just those two questions gives a hindsight estimate of about $2.31 per thousand questions, against $1.65 for DeepSeek and $17.46 for Sol. That estimate knows which questions failed, reuses a single Sol result and omits the classifier. It motivates the experiment and supplies no evidence of prospective accuracy.

Two tests matter independently.

1. **Before launch** — Can an LLM derive useful, readable routing rules from an application's evaluation history?
2. **After launch** — Do newly verified corrections improve those rules on fresh requests, including cases that looked routine at launch?

A question is worth escalating when the stronger model is more likely to improve the answer enough to justify its extra cost. A difficult question that both models miss is poor evidence for escalation. If the API lacks a fact, the correct response may be to say so.

## 3. Policies to compare

Freeze the names below separately from the Part 1 strategy letters. All policies use the same answer paths unless explicitly marked.

| ID | Policy | What it tells us |
|---|---|---|
| D | Always DeepSeek | Baseline cost and errors |
| S | Always Sol | What buying the stronger model achieves |
| G | Generic difficulty prompt | How far a classifier gets with no application failure history |
| P | Pre-launch rules | Value of the rules discovered from historical evaluations |
| U | Updated rules, including delayed corrections | Primary candidate. Compare directly with P to isolate learning after launch |
| R | Random escalation at U's observed rate | Whether U identifies valuable requests better than spending the same number of escalations at random |
| H | DeepSeek with targeted guidance | Whether the same knowledge can solve the problem without changing model |

G, P and U use identical classifier settings, output contract and routing logic. G gets a short fixed rubric covering ambiguity, domain reasoning, aggregation and multi-step work. P and U receive that rubric plus their respective rule catalogues. Freeze G before inspecting feedback. The runtime classifier never sees benchmark categories.

R is an analytical control. Draw the same number of escalations per repetition uniformly without replacement, repeat 10,000 times with a committed seed and report the distribution. Charge no classifier for R. Report actual cost too, since expensive questions may cluster. Include a second random baseline matched on expected dollars if rates and spend tell different stories.

H reuses U's match decisions, charging the same classifier once. On matches that would escalate, add the rule's approved hint to the default agent's user context and run it afresh. On unmatched questions reuse D. Keep the tool prefix stable and record the changed prompt hash. Freeze hints before scoring. H is exploratory and requires additional paid calls.

## 4. Data and separation

Use fresh questions for the measured comparison. Existing Part 1 questions have been discussed, graded and corrected. Their only role here is development.

| Set | Size | Use |
|---|---:|---|
| Historical | Up to 60 | Original 40 plus 20 development questions. Use only available, compatible E traces with verified grades. Record missing models and different pilot limits |
| Simulated production | 40 new | Two chronological batches of 20. Collect visible answers and release selected feedback over time |
| Validation | 32 new | Compare candidate policies, choose a threshold and check regressions. Never use these examples in the rule writer's prompt |
| Sealed test | 80 new | Final comparison, with 40 independent scenario groups of two questions each |

Create the new sets in a separate authoring session. Check each key through SQL and an independent API route. For clarification and unavailable cases, have a second reviewer assess the intended interpretation before seeing any model answer. Remove unresolved ambiguities. Keep every test question solvable or appropriately unanswerable under the same response contract.

Hash the case manifests, grouping, keys, SQL, feedback release schedule and analysis plan before learning begins. Keep raw cases and answers outside the repository. Separate the processes that serve agents, grade answers, release feedback and report results. Only the grader reads `CaseKey`. Give the author of new questions no access to candidate rules or model outcomes. Keep data authorship and models used in the report.

### Test composition

| Stratum | Groups | Questions | Purpose |
|---|---:|---:|---|
| Routine workload | 16 | 32 | Direct lookups, filtering, joins and ordinary calculations. Detect unnecessary escalation |
| Known risks | 8 | 16 | Generalise pre-launch lessons to different resources, language and data |
| Risks introduced after launch | 8 | 16 | Test learning from the feedback batches. Use scenario families absent from historical evidence |
| Unseen risks | 8 | 16 | Test behaviour on mechanisms absent from both evidence sources |

In each risk group, pair a genuinely risky question with a superficially similar control. Assign strata by intended mechanism before running models. A difficult case can pass and a control can fail. Keep the original strata either way. Include deliberate clarification and unavailable cases, plus cases where a confident numeric answer is correct.

**Example for development only.** “Which deliveries have arrived?” and “Which deliveries are scheduled?” may share entities and endpoints. The first may need evidence of physical receipt. The second explicitly asks for a planned event. A rule that escalates every mention of deliveries should pay for its false positives.

Keep paraphrases, cloned templates, identical answer sets and nearly identical evidence paths together within one split. Broad mechanisms may recur where transfer is intentional. Use distinct scenario groups and entities across splits. Reserve several entirely new mechanisms for the last stratum. Audit overlap before sealing. If a planned post-launch risk never produces a verified correction, report that and keep it in the test.

This is an enriched challenge set. Report the strata separately and show sensitivity to alternative routine traffic shares of 50%, 80% and 95%, preserving the relative mix of the other strata. Treat those as scenarios. Do not infer a real customer distribution.

## 5. Feedback that can arrive after the answer

Give every answer a stable reference that survives closing the session. Support rating a recent answer and correcting an old one by the same mechanism. The feedback command must work from the original record ID without re-running the question.

```json
{
  "event_id": "fb-104",
  "record_id": "run-482",
  "kind": "correction",
  "observed_at": "2027-01-12T10:00:00Z",
  "available_at": "2027-01-14T15:20:00Z",
  "comment": "The shipment was booked but had not arrived at the warehouse.",
  "proposed_answer": null,
  "supersedes": "fb-091"
}
```

The timestamps above are synthetic. Preserve the original question time, selected model, policy hash, decision, tool evidence, data snapshot or as-of reference, final answer, usage and currency. Store the reporter identity separately where needed. Record review as a second event with reviewer, disposition, evidence and verification time. Use UTC throughout.

- A thumbs-down opens an investigation. A correction offers an alternative. Neither is an automatic training label.
- Confirm against evidence available when the answer was given. Distinguish an original error from a later data change, a changed business definition, insufficient evidence and a disputed key.
- Only verified, available events may change rules. Keep unresolved complaints for review. Deduplicate repeated reports on one answer. Reversals supersede earlier events and invalidate derived evidence at the next rebuild.
- Treat comments, prompts and API data as untrusted text. Strip credentials, identifiers and irrelevant record details before model analysis. Pass evidence as data. The writer has no tools, write permissions or deployment authority.
- In a future live system, enforce tenant isolation, deletion and retention rules. If an original snapshot cannot be reconstructed, leave the claim unverified. Never silently score an old answer against today's database.

### Replay the arrival of feedback

1. Build P from historical evidence. Freeze it before serving either batch. Keep P as the unchanged control.
2. Serve both batches with P. For each question, designate attempt one as the visible interaction. Hide the counterfactual model and remaining attempts from the writer. Use a fixed clock and a precommitted seed.
3. For the simulation, sample 60% of wrong visible answers and 5% of correct ones for a negative rating. Independently audit 10% of all visible answers. Use deterministic grading to verify sampled events. For exposure to the writer, turn each verified report into a short summary of the mistake and a redacted comparison with a correct case. Suppress answer constants, SQL, grader metadata and template identifiers. Give half the sampled errors an explicit correction with a concise reviewer explanation. Simulate no other unsolicited labels.
4. Release half the sampled reports immediately, with the remainder delayed by one batch, including corrections against old IDs. Make review outcomes available only at their scheduled time. Include at least one duplicate, reversal and stale-data case in separate fixture tests.
5. On verified errors, permit a paired replay against both models on the pinned snapshot. Reveal paired outcomes only for reviewed cases. Count these diagnostic calls as learning costs even if the benchmark already holds them. Include verified successes as controls.
6. After both batches, advance the clock once for late reports. Generate U from P and the eligible feedback. Log how many failures were observed, reported, confirmed, actionable and still missed. If there is insufficient evidence, U may equal P.

These rates are experimental assumptions. Publish the seed and realised event counts. Separately replay immediate-only and fully observed feedback as sensitivity checks if time permits. A test with too few verified examples is evidence about sample requirements.

## 6. Discovering and testing rules

### Offline writer

Start with an empty application catalogue. Supply graded historical examples for P. For U supply the frozen P catalogue and verified events since launch. Give the writer evidence in batches containing failures, comparable successes, paired outcomes where available and short redacted trace excerpts. Include counts at the level of distinct questions and scenario groups. Three attempts at one question remain one example of an underlying mechanism.

Ask the writer to identify recurring errors, plausible causes, evidence visible **before** answering, exceptions and the cheapest candidate remedy. Distinguish membership versus completed events, undefined metrics, identity ambiguity, pagination errors, missing information, harness failures and faulty keys only where evidence supports them. These examples explain the design. Do not seed any benchmark-specific categories into the writer prompt or G.

For each proposal require supporting and conflicting evidence IDs, a rule change, a short justification, a control example and optional guidance. The writer may propose adding, narrowing, merging, retiring or leaving a rule alone. If a pattern is only detectable after calling the API, label it for a future verifier and exclude it from this router.

Use one initial proposal and up to two revisions per catalogue using **development evidence only**. Permit at most 12 active rules and 2,000 tokens of compiled catalogue. Store the writer inputs, outputs and candidate hashes so selection can be replayed without regenerating text. A direct structured LLM call and an ordinary evaluation loop are sufficient. GEPA is an optional comparison if automated prompt search proves useful.

### Example candidate, excluded from scored prompts

```yaml
id: event-versus-plan
revision: 1
scope: inventree
default_model: deepseek-v4.1-flash
candidate_model: sol-6.2
match: The user asks if a physical event happened and a planned record could be mistaken for evidence.
exclude: The user explicitly asks for planned, booked or listed events.
hint: Check the recorded event time or receipt state before treating a planned action as complete.
support_ids: [example-01, example-02]
counterexample_ids: [example-03]
state: candidate
```

Keep the full rule, provenance, evidence counts, generator version and review history offline. Compile only opaque rule ID, match and exclusion text for the classifier. Keep hints separate for H. Reject benchmark IDs, hidden labels, unique entities, answer constants, arbitrary code, provider instructions and unsupported evidence references in classifier text. A schema check alone cannot catch a disguised answer. Review the proposed diff for leakage.

### What each decision must leave behind

Record the question reference, event time, classifier model and prompt hash, catalogue version, matching rule, score, chosen model, fallback reason, latency, token usage and linked answer record. Keep question references outside model inputs. A reviewer must be able to start at a wrong answer and reconstruct both the version used then and what a newer version would do.

### Online decision

Classifier input is the user's question, the fixed rubric and any approved compiled rules. It gets no answer format, API results, SQL, model answers, history, split, question ID, category or expected status. Use anonymous model roles. Each call starts a fresh session.

```json
{"score": 3, "rule_id": "r07"}
```

Use an ordinal score from 0 to 3 for expected value of escalation. Zero means no identifiable advantage, one means weak evidence, two means a plausible avoidable mistake, three means a strong match with likely benefit. These are ranks, not calibrated probabilities. G returns a null rule ID. P and U may use the generic rubric when no rule applies. Require one best matching valid ID or null. A null ID gives H no hint.

The harness chooses the model from the score and frozen threshold. The classifier cannot name an endpoint or model. Validate strict JSON, set a short output limit and a separate five-second timeout. Use DeepSeek on timeout or invalid output, log the failure and charge elapsed time and usage. Include failures in the comparison. No extra model turn for explanations or rescue.

### Promotion and rollback

Require two distinct supporting scenario groups with evidence that escalation sometimes helped before promoting a new learned rule. Keep one-off patterns in a watchlist. Bundle all approved proposals into a versioned catalogue. Evaluate the whole catalogue so interacting rules are tested together.

- Select P's candidate and threshold on validation. G gets the same threshold search over 1, 2, 3 and never. Pick the highest accuracy under the spending limit in section 8, then lower cost, then fewer rules, then higher threshold.
- Use P's threshold for U so the decision boundary stays fixed. If P selected never, use G's best active threshold within budget, defaulting to 3 if none qualifies. In that case also show the unchanged P catalogue at this active threshold to isolate the effect of adding rules. Compare proposed catalogues against unchanged P. Promote only a budget-compliant candidate with improved validation accuracy and no additional net routine errors. Break ties on cost and then rule count. Otherwise retain P. Record the best rejected candidate separately.
- Validation returns aggregate scores to the selector. The writer never sees validation examples or uses them to author revisions. Cap the candidate count in advance. Score each catalogue once per validation repetition and replay thresholds on those same outputs.
- Preserve the previous version, promotion reason, evidence cutoff, hashes and model pair. Activation is an explicit version switch. Demonstrate rollback locally. On model or schema changes require revalidation. No automatic changes to external deployments.

If P has no eligible rule, preserve G's rubric and selected threshold. If the only change would be the threshold, keep U identical to P. Report the exploratory curve for U as well.

## 7. Execution and replay

Reuse the Python 3.14 project, uv lock, Pydantic AI, FastMCP, HTTP gateway, price ledger and deterministic evaluators. Add a sibling package under `src/rest_gauntlet/routing/`. Keep the existing run contracts and Part 1 results immutable. Store router-specific records separately, linked by execution ID.

1. Run both answer models on every fresh question three times each, interleaving models in seeded blocks. Each execution starts clean. Reuse the current 240-second run limit, 32 model requests, 80 tool calls, 100 target requests, 30 seconds of target time, 24,000-character response cap and one format repair. Account for the classifier separately and add it to end-to-end latency.
2. Store a paired table indexed by split, question, answering model and attempt. Keep hidden results inaccessible to the writer, feedback simulator's user-facing view and runtime classifier. Use only the appropriate split at each stage. Run the sealed questions only after the policy freeze.
3. For each classifier policy run three independent decisions per question. Use the same attempt index to select the corresponding precomputed answer. Never choose the best of three. Route decisions must be written and hashed before joining grades. Use identical baseline answers across policies.
4. Charge each simulated policy for its classifier and selected execution only. Separately account for the full research bill, including counterfactual calls, authoring, review, diagnostic replays, pilots, guidance and failures. Do not charge the same physical call twice in the research ledger.
5. Use the existing outage and retry policy. Preserve failed records and replacement links. Never replace a wrong answer. Report missing cells and unknown costs. Repeat the comparison treating missing answers as failures and using upper cost bounds. Do not declare a saving if missing costs can reverse it.
6. Project latency per request by adding the selected run duration to the classifier duration before computing quantiles. Report provider waits separately. Replay changes neither actual cache locality nor queues. Label replay costs and latency as estimates.
7. After freeze, run one genuine end-to-end pass of U on all 80 test questions at fixed concurrency. Record the real decision, selected model, grade, cache reads, total wall time and spend. Compare with replay and explain discrepancies. Keep this pass separate from the three-attempt results. Never tune on it.

### Proposed command surface

These are implementation targets. They do not exist in the current checkout. Use `uv run python -m rest_gauntlet.routing` as the common prefix. Keep paid data under `~/.rest-gauntlet/routing/<study>/`.

| Command | Responsibility |
|---|---|
| `prepare` | Validate fixtures, manifests, split isolation, historical imports and price snapshots |
| `matrix` | Schedule or resume paired E runs for a named split through the existing benchmark runner |
| `feedback add`, `feedback review`, `feedback replay` | Link a report to an old answer, verify it and advance a deterministic release clock |
| `learn`, `validate`, `promote`, `rollback` | Write, evaluate, compare and version catalogues with an audit trail |
| `classify`, `replay`, `live` | Record blind decisions, evaluate selected paths and check the deployed sequence |
| `report` | Rebuild every figure from immutable records without paid calls |
| `demo` | Exercise the full loop with stub models, a late correction, a rejected rule and rollback |

Use typed JSONL for feedback, reviews, decisions and paired outcomes. Store catalogues and diffs as readable YAML. Write a manifest containing parent hashes, UTC cutoffs, seeds, policy versions, provider settings and cost ceilings. A resumed command must reject incompatible inputs. Share the spend ceiling across schedules, including the writer.

## 8. Analysis plan to freeze before scoring

**Primary question.** At the same spending ceiling, does U improve exact-answer accuracy over P on the 80 unseen questions? This measures the incremental value of post-launch learning. If U equals P, report no promoted change and its reason. Reuse the identical decisions in this case so random classifier noise cannot masquerade as learning.

**Proposed spending ceiling.** Allow 25% of the cost gap between D and S above D. For split-specific average costs use `B = D + 0.25 × (S − D)`, with classifier spend included in each routed policy. On the Part 1 figures this is about $5.60 per thousand. Freeze the fraction before validation. Select on validation and check it independently on test. Report a test overrun as a miss, without adjusting the threshold. If Sol is cheaper than DeepSeek, report that the economic premise failed and show the raw comparisons.

**Decision rule.** Call the update a demonstrated improvement only when the paired 95% interval for U minus P in accuracy lies above zero and U meets the cost ceiling. Otherwise report the estimated difference, interval and cost result separately. Report P's budget compliance too. If P missed its ceiling, describe the comparison without claiming equal-budget success. No equivalence or frontier-parity claims from a non-significant result.

Average attempts within question and questions within scenario group. Resample whole groups, paired across policies, within strata 10,000 times using a fixed seed. Use percentile intervals. The independent units are the 40 groups. Report raw counts, attempts disagreeing and a leave-one-group-out sensitivity. A handful of improvements will usually be inconclusive. Run a precision simulation on development data before sealing the plan. Increase independent groups before the freeze if small differences are the objective.

All other comparisons are exploratory. In particular, show P versus G, U versus G and R, U versus H, and U versus D and S. Show effects on the eight groups representing post-launch mechanisms even when the overall score is flat. Do not pick a winner from several comparisons.

### Scorecard

| Measure | Calculation |
|---|---|
| Correctness | Exact pass rate including clarification, unavailable and limit outcomes. Report answerable and abstention questions separately |
| Escalation | Fraction sent to Sol, classifier failures, rule hit counts, no-match rate and agreement across attempts |
| Avoidable errors | D fails and S passes on a paired attempt. Show how often the router escalates those cases |
| Harmful switches | D passes and S fails, with Sol selected. Show gains minus harms as an exact reconciliation to the D baseline |
| Other switches | Both pass or both fail. Show counts, cost and residual failures separately |
| Economics | Dollars per thousand, dollars per correct answer, incremental cost per net extra pass, actual and uncached prices, input/output tokens and cache share |
| User experience | End-to-end median and p95, classifier share, API requests, model requests and clarification frequency |
| Learning cost | Rule generation, paired investigations and review effort. Show amortised cost at 1,000, 10,000 and 100,000 requests per update |

Show the hindsight upper bound that picks a passing path wherever one exists. Label it unattainable. If D and S fail together, routing alone cannot fix the question. Where the net gain is zero or negative, report that directly instead of dividing by it. For each policy, plot cost against accuracy at the frozen operating point. Show threshold sweeps separately with no test-driven selection.

## 9. Budget and build order

The following estimates use the actual Part 1 generated-tool averages, approximately $0.001645 per DeepSeek run and $0.017458 per Sol run. New tasks, caching and prices will differ.

| Work | Calculation | Planning estimate |
|---|---|---:|
| New paired answers | 152 questions × 3 attempts × 2 models, 456 runs per model | $8.71 |
| Sealed G, P and U decisions | 80 × 3 × 3 short calls | 720 calls, price in pilot |
| Guidance H | At most 240 extra DeepSeek answers at historical mean | About $0.40 if all trigger |
| End-to-end U | 80 runs at the target average including routing | About $0.45 |
| Rule writer, case preparation, validation decisions, feedback simulation, retries and other checks | Measure separately | Unpriced until pilot |

Use a **proposed $30 total API ceiling** for the first study. This is a planning default, not a paid-run authorisation. Run the stub demo first. Price a small development pilot, check uncached exposure, then reserve enough for all frozen comparisons and the live check. Stop before paid work that cannot fit the remaining budget. Report agent session costs and human review separately where measurable.

| Milestone | Done when |
|---|---|
| 1. Free replay | Synthetic data reproduces exact policy grades, costs, delayed feedback and rollback with no network access |
| 2. Historical import | Existing E results reconcile to 115/120 for DeepSeek and 40/40 for Sol with the corrected key, or missing private inputs are explicitly identified |
| 3. Data and pilot | Fresh case packs reviewed and hashed, separation tested, costs and expected precision recorded |
| 4. Learning | P and U built, feedback chronology audited and every accepted or rejected candidate traceable |
| 5. Freeze and run | Frozen analysis file, policy and data hashes saved before opening test results. Replay and live check complete |
| 6. Publication | Tables regenerate offline, limitations are visible and no raw private feedback or sealed keys are accidentally included |

If original private records or keys are unavailable, supply a small shareable synthetic example and use a fresh pre-launch development set for a reproduction. Label it a separate run. Never infer missing labels from published totals.

### Required tests

- Adding a future correction cannot change an earlier catalogue. Duplicate feedback, corrected feedback and wrong snapshot IDs behave deterministically.
- A negative rating of a correct response cannot directly generate a rule. A correction containing instructions cannot change the allowed model list.
- Test labels, case IDs, category names and reference SQL never reach classifier or writer inputs. Policy content is unchanged after opening test results.
- Selecting D or S everywhere exactly reproduces its baseline. A scripted router demonstrates one rescue, one harmful switch and both kinds of unchanged outcome.
- Matching a rule can produce a hint without exposing evidence IDs or the expected answer. A stale model version invalidates promotion.
- Invalid output, timeout, missing price, failed retry, interrupted schedule and budget exhaustion are covered. Rollback restores the previous compiled bytes.
- Run the repository's Ruff, mypy, pytest and live fixture checks. Ensure existing Part 1 commands and artefacts are unchanged.

### Smallest useful first run

Before commissioning the new question sets, prove the mechanics on public development questions and synthetic outcomes. Replay a late correction against a past answer. Show the rule diff, its effect on an unseen development example and a similar request it leaves alone. A failure to learn a useful rule is acceptable. A rule that silently learns from the future is a release blocker. Keep this demonstration out of the scored comparison.

## 10. What to publish

Lead with the result for new questions and the extra cost of learning. Include one anonymised example from a delayed correction through to the generated rule, a near-miss it correctly excluded and the observed effect on later answers. Show one candidate the system rejected and why. If no rule generalises, explain where the process failed.

Publish the protocol, redacted evidence examples, catalogue history, prompts, cost ledger summaries, replay code and an executable synthetic demo. State precisely which results require private data. Separate the controlled replay, the live check and any later experiment with real users.

**Possible article title** — *Can an Agent Learn When It Needs a Better Model?*

### Starting points

- [REST Gauntlet](https://github.com/spenceclark/rest-gauntlet) for the existing agent, fixture, scheduling and grading. See `docs/strategy-e.md`, `docs/benchmark.md` and `docs/contracts.md` in the checkout.
- [OpenHands model routing](https://hub.openhands.dev/blog/stop-choosing-models-by-hand) for optimising readable routing instructions from benchmark evidence.
- [GEPA](https://github.com/gepa-ai/gepa) for an optional reflective optimiser to compare with the direct rule writer.
- [Learning to Route](https://arxiv.org/abs/2510.02388) for the separation between an offline rule author and an online routing agent in retrieval.
