# REST Gauntlet: full report

28 December 2026, updated 30 December. This is the source document for the article, not the article itself.

**The question.** How reliably can an AI agent answer business questions through an existing REST API when nobody has written business-specific tools for it, and how much does the way you connect it matter?

Three kinds of statement are kept apart throughout:

| Label | Meaning |
|---|---|
| **Predeclared** | A comparison, threshold and wording fixed in [analysis-plan.md](analysis-plan.md) before the scored run |
| **Exploratory** | Anything else that was measured, including every result by model, everything about Opus 5.6 and GPT-6.2 Sol, the later Code Mode variant, F2, and the head-to-head with the whole API document |
| **Interpretation** | Our explanation. The benchmark did not test it |

## 1. Summary

**Predeclared results.** Five low-cost models, 40 sealed questions, three attempts, 3,600 runs. Search (B) is the reference.

- **Accuracy hardly separated the strategies.** Pass rates ran from 93.5% to 95.5%. A, C, D and E tie with B within the 5-point margin. Code Mode (F) is inconclusive: 2.0 points lower, with a 99% interval of −6.5 to +1.0.
- **One generated tool per endpoint (E) was 28% cheaper and 32% faster than search**, with no meaningful loss of accuracy. The saving in cost depends on prompt caching. At uncached prices E would cost 2.5 times as much as search.
- **The whole specification in the prompt (A) was 33% faster than search**, with no meaningful loss of accuracy, but cost 2.27 times as much.
- **Neither the domain skill (C) nor the annotations (D) brought a measurable gain** in accuracy, cost or time.
- **Code Mode tied with search on cost and was 11% slower**, which is a small difference by the plan's thresholds.

**Exploratory results.**

- Two of the 40 questions caused 124 of the 183 failures. Both turned on what a business word meant: "came back" in one, "biggest supplier" in the other. On the other three questions that should not be answered, the same models passed 269 of 270 runs. Two of those three questions were ambiguous, but visibly so: a lookup found several matching records.
- Code Mode sent InvenTree about twice as many requests as generated tools on average, though the median run sent 3 with either. All ten runs that used up the request limit were in Code Mode, on two questions, and the evidence points to the benchmark's own handling of long responses. **In a variant where scripts got whole responses (F2), no run reached the limit** and requests fell from 10.0 to 5.7 a run, against 4.5 for generated tools. Neither cost nor accuracy was shown to change.
- Opus 5.6 and GPT-6.2 Sol passed 477 of 480 runs in a single pass, including every run of the two questions that failed most, s18 and s39.
- With InvenTree's whole published document, 677 operations, GPT-6.3 Astra passed all 40 questions both ways. **Letting Code Mode search the document cost about a seventh as much as putting it in the prompt**, 5.0 cents a question against 34.8, even with the document already cached. The prompt was faster, 9.6 seconds against 12.7, until this account's token limit made it wait.

**Interpretation.** For these questions, finding and calling the right endpoints was mostly solved, even by cheap models. What remained was understanding the question, and reading long lists without losing a row.

## 2. How the test was built

### The API and the data

The target is [InvenTree](https://inventree.org), an open-source inventory system, at API version 608, running locally with its public demo dataset. The server, database snapshot and dataset are pinned. The data covers 4,853 stock items, 477 parts, 179 purchase orders and 245 sales orders.

Agents could reach 150 read operations. 74 cover parts, stock, orders and companies. The other 76 are real InvenTree endpoints added as distractors: 40 that resemble something in the original scope and 36 that are unrelated to it. The API grew from 74 because a pilot showed that the strategies were hard to tell apart. The questions stayed the same.

The specification for those 150 operations is 368,274 bytes of compact JSON, or 84,000 to 95,000 tokens for the open tokenizers measured. Haiku and Opus counted about 150,000 for the whole first request.

### The questions

Forty questions, written with their answers by a separate Claude session that did not build the strategies. The sessions that built and ran the strategies never opened them, and a hash was committed before the run.

They were sealed until every run had finished. **They are now public, in [cases/sealed](../cases/sealed/README.md), so later models may have seen them in training.** That page shows how to check them against the hash.

| Main challenge | Questions |
|---|---:|
| Direct lookup and filtering | 6 |
| Ambiguous identifiers and business terms | 6 |
| Relationships across resources | 8 |
| Pagination and fan-out | 6 |
| Aggregation, units and inventory calculations | 6 |
| Mixed multi-step problems | 4 |
| Cannot be answered as asked | 4 |

Expected answers came from SQL on the same snapshot, and each answerable question was checked to be solvable through the allowed API. Grading is by code, with no AI judge. A run passes only if its whole answer matches. For a question that cannot be answered as asked, it must give the right status and reason.

**Every prompt offered and defined the options to ask for clarification or to say that information is unavailable**, so their presence gave no hint about which questions needed them.

### Models

| Set | Models | Attempts | Runs |
|---|---|---:|---:|
| Scored run | DeepSeek V4.1 Flash, Qwen4 35B, Mistral 5 Flash, Claude Haiku 5.5, GPT-6 Luna | 3 | 3,600 |
| Exploratory pass | Claude Opus 5.6, GPT-6.2 Sol | 1 | 480 |
| Exploratory Code Mode variant, F2 | All seven | 1 | 280 |
| Exploratory head-to-head, whole document | GPT-6.3 Astra | 1 | 80 |

The exploratory runs are never pooled with the scored run.

**We set no reasoning level for the first seven models**, so each ran at its default. Astra, used only in the head-to-head, was set to high. Provider pages, read on 30 December 2026, two days after the runs, give these defaults. The other columns are what the run records show for strategies A to F.

| Model | Documented default | Median reasoning tokens per run | Share of output tokens |
|---|---|---:|---:|
| DeepSeek V4.1 Flash, at DeepInfra | High, as listed by OpenRouter | 358 | 67% |
| Qwen4 35B, at Alibaba | High, as listed by OpenRouter and Qwen | 314 | 74% |
| Mistral 5 Flash, at Mistral | High, as listed by OpenRouter | 236 | 65% |
| Claude Haiku 5.5 | Medium | 229 | 58% |
| GPT-6 Luna | Medium | 137 | 61% |
| Claude Opus 5.6 | Medium | 0 | 8% |
| GPT-6.2 Sol | Not stated on its page. Medium for GPT-6 Sol and GPT-6.1 Sol | 0 | 6% |

Opus used no reasoning in 144 of its 240 runs, and Sol in 189 of 240. The names of the levels are not comparable between providers, and no other level was tested. We found no default on DeepInfra's or Mistral's own pages.

### Limits for each run

240 seconds, 32 model requests, 80 tool calls, 100 requests to InvenTree and one format repair. Any API response over 24,000 characters is shortened to fewer whole items, with a notice. F2 and F-ALL are the only exceptions, and section 7 explains them. The limits are the same for every strategy and model, and some were raised during the pilots before being frozen.

### Order of events

Three pilots on 74 operations, 600 runs on development questions, shaped the analysis plan. Spencer then approved its main choices: 5 points of accuracy, 20% of cost or time, search as the reference, and the average of the five models as the headline. Only after that did anything run on 150 operations. A fourth pilot, another 600 runs, changed two limits and no comparison or threshold. The code was tagged `scored-freeze` (082a33d) and the scored run took about three hours on 28 December. The pass with Opus and Sol came afterwards. F2 was designed and run next, once those results were known. The head-to-head with the whole document was designed and run on 30 December, after all the others.

## 3. The six strategies

All six use the same run loop, limits, answer format and read-only gateway to InvenTree. None has a tool for a business operation.

| | Strategy | What the model starts with | How it acts |
|---|---|---|---|
| A | Whole spec | The entire reduced OpenAPI document | One generic GET tool |
| B | Search | Three sentences of instructions, and tools to list resources, search operations, and look up an operation or schema | The same GET tool |
| C | Search and skill | B, plus a skill of about 12,000 characters stating 48 facts about the API | As B |
| D | Search and annotations | B, with the same 48 facts attached to 268 places in the specification | As B. The model sees a fact only when it looks up that place |
| E | Generated tools | 150 tools, one per operation, made from the specification by FastMCP and all loaded | Calls the tool for the endpoint |
| F | Code Mode | Cloudflare's `search` and `execute` tools | Writes JavaScript that reads the spec and calls the API in a sandbox |

A seventh, F2, was added after the results. It is Code Mode with whole API responses. Two more, A-ALL and F-ALL, get the whole published API document. All three are covered in section 7.

**Search** is plain keyword ranking over the specification, with no synonyms and no embeddings.

**The facts in C and D** are the same 48. Each was checked against InvenTree's source and by a test on the live API. An example is that `part` means a supplier part on a purchase order line but an internal part on a sales order line. They came from the API's behaviour, not from the benchmark questions.

**Where D came from.** Spencer got the idea from [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology), which drafts a layer of business meaning from a company's data sources and serves it to agents. On 28 December 2026 its README listed only databases and warehouses as sources, not REST APIs. D asks whether adding meaning to an API's specification helps in a similar way. **It is not a test of Auto Ontology.** D's facts were written by an AI agent, checked, and attached to individual fields, and they contain no business definitions such as what makes a supplier big.

### Preparation effort (exploratory, approximate)

| Work | Agent minutes | Changed lines |
|---|---:|---:|
| A | 8 | 86 |
| B, also used by C and D | 10 | 534 |
| C | 5 | 201 |
| D | 8 | 281 |
| Facts for C and D | 50 | 3,083 |
| E | 10 | 469 |
| F | 15 | 766 |

An AI agent did this work. The log records no hands-on time, although Spencer reviewed and decided throughout. It doesn't measure what a human team would spend. What it does show is that the domain facts took far more work than any connection method.

## 4. Results of the scored run

### Predeclared: each strategy against search

Averages over the five models, with 99% intervals. Ratios are for a typical question, and below 1 is cheaper or faster.

| | Passed, of 600 | Accuracy, points | Cost ratio | Time ratio |
|---|---:|---|---|---|
| A | 572 (95.3%) | −0.2 (−3.0 to +2.0), **tie** | 2.27 (2.04 to 2.52), **meaningful** | 0.67 (0.61 to 0.73), **meaningful** |
| B | 573 (95.5%) | reference | 1 | 1 |
| C | 565 (94.2%) | −1.3 (−4.7 to +1.2), **tie** | 0.94 (0.85 to 1.03), **tie** | 1.04 (0.96 to 1.13), **tie** |
| D | 573 (95.5%) | 0.0 (−2.0 to +1.5), **tie** | 1.06 (1.00 to 1.12), **small** | 1.05 (0.99 to 1.11), **tie** |
| E | 573 (95.5%) | 0.0 (−3.2 to +2.5), **tie** | 0.72 (0.65 to 0.79), **meaningful** | 0.68 (0.62 to 0.73), **meaningful** |
| F | 561 (93.5%) | −2.0 (−6.5 to +1.0), **inconclusive** | 0.98 (0.82 to 1.14), **tie** | 1.11 (1.03 to 1.19), **small** |

A tie means within 5 points, or within 0.80 to 1.25. It does not mean identical. Inconclusive means that the data can neither show a difference nor rule out one that matters.

Total spend and actual times, which the plan requires beside the ratios:

| | Total spend, all models | Ratio to B, averaged over models | Seconds, median / p95 |
|---|---:|---:|---:|
| A | ≥ $6.77 | 2.01 | 4.9 / 26.9 |
| B | ≥ $1.81 | 1.00 | 6.9 / 41.4 |
| C | ≥ $1.78 | 1.00 | 7.4 / 44.3 |
| D | ≥ $1.96 | 1.10 | 7.2 / 43.0 |
| E | $1.48 | 0.76 | 4.8 / 25.0 |
| F | $1.38 | 0.76 | 8.2 / 39.8 |

**The ratio column is not one dollar total divided by another.** It takes each model's total spend against B's, then the geometric mean of those five ratios, so every model counts equally. Dividing the totals lets the dearest model dominate: for A it gives $6.77 / $1.81, or about 3.7, because Haiku alone accounts for $4.96 of the $6.77. Both are right. 2.01 describes the average model, and 3.7 describes this particular bill.

**F's two cost figures disagree, and both must be quoted.** It ties with search on a typical question but spent 24% less in total, by the same average over models. The tie also averages opposite results by model, from 0.65 for Qwen to 1.44 for Luna.

### Predeclared check: how much depends on caching

| | Cost against B, as it happened | With no caching discount |
|---|---:|---:|
| A | 2.27 | 10.07 |
| C | 0.94 | 1.23 |
| D | 1.06 | 1.07 |
| E | 0.72 | **2.50** |
| F | 0.98 | 1.14, inconclusive |

### Exploratory: did caching work as well as it could?

Mostly, but not for every model. In every strategy, the tools and instructions, including A's specification, came before the question, and nothing before the question changed between runs. We confirmed this by building each first request offline with two different questions. For A and E, whose prompts are the longest, at least 93% of first requests on every model read an earlier run's cache.

| | What fell short | Cost that perfect caching could save, at most |
|---|---|---:|
| Mistral | First requests seldom read the cache in B (14 of 120), D (22 of 119) and F (0 of 118), and only half did in C (60 of 120). Mistral recommends sending a cache key. We sent none, which may be why | 13% |
| Qwen | Cache points were marked, but some follow-up requests still missed. A was hit hardest, at 39% | 17% |
| Haiku | 18 of 720 first requests missed, each after a gap longer than its five-minute cache | 4% |
| Luna | B and D start with about 500 tokens, below OpenAI's minimum of 1,024, so their first requests could not be cached. F appears to fall just short | 2% |
| DeepSeek | Nothing of note | 1% |

**Perfect caching would not change the order of the strategies by average cost.** From cheapest, it stays F, E, C, B, D, A. By total spend, averaged over models as above, E would cost 0.79 times as much as search instead of 0.76. On Mistral alone, E would go from level with search to about 7% dearer. These are estimates of the most that could be saved, not measurements.

### Exploratory: by model

Passes of 120, then cost ratio / time ratio against search.

| | A | B | C | D | E | F |
|---|---|---:|---|---|---|---|
| DeepSeek | 115, 0.99 / 0.64 | 115 | 116, 0.95 / 1.03 | 115, 1.08 / 1.08 | 115, 0.54 / 0.69 | 114, 0.96 / 1.13 |
| Qwen | 117, 1.20 / 0.63 | 116 | 108, 0.74 / 0.95 | 115, 0.98 / 1.00 | 117, 0.49 / 0.55 | 111, 0.65 / 1.08 |
| Haiku | 114, **13.10** / 0.71 | 116 | 117, 0.89 / 0.96 | 117, 1.01 / 1.04 | 116, 1.10 / 0.70 | 110, 0.79 / 1.07 |
| Luna | 112, 1.98 / 0.60 | 113 | 111, 1.04 / 1.12 | 112, 1.12 / 1.03 | 111, 0.69 / 0.69 | 112, 1.44 / 1.07 |
| Mistral | 114, 1.96 / 0.79 | 113 | 113, 1.11 / 1.15 | 114, 1.11 / 1.09 | 114, 0.95 / 0.77 | 114, 1.28 / 1.23 |

The averages hide large differences. A's cost ranged from level with search (DeepSeek) to 13 times as much (Haiku). E was clearly cheaper for DeepSeek, Qwen and Luna, but not shown to be cheaper for Haiku or Mistral.

### Exploratory: by category

Passes with the corrected key. Each category has only 4 to 8 questions, so one hard question can decide a row.

| | A | B | C | D | E | F | All |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct lookup and filtering | 90/90 | 90/90 | 90/90 | 90/90 | 90/90 | 90/90 | 540/540 |
| Ambiguous identifiers and business terms | 90/90 | 90/90 | 90/90 | 90/90 | 90/90 | 90/90 | 540/540 |
| Relationships across resources | 106/120 | 109/120 | 109/120 | 109/120 | 105/120 | 106/120 | 644/720 |
| Pagination and fan-out | 85/90 | 82/90 | 76/90 | 85/90 | 87/90 | 84/90 | 499/540 |
| Aggregation, units and inventory | 90/90 | 89/90 | 86/90 | 89/90 | 89/90 | 82/90 | 525/540 |
| Mixed multi-step problems | 60/60 | 60/60 | 59/60 | 60/60 | 60/60 | 60/60 | 359/360 |
| Cannot be answered as asked | 51/60 | 53/60 | 55/60 | 50/60 | 52/60 | 49/60 | 310/360 |

**Two rows are really about one question each.** s18 caused 75 of the 76 failures in relationships, and s39 caused 49 of the 50 among the questions that cannot be answered as asked. The low score for relationships therefore does not show that joining resources was hard. No run failed a question in the category for ambiguous identifiers and business terms. Those six can be answered, because the question or the data settles what is meant.

### Exploratory: consistency and distractors

| Smaller five | A | B | C | D | E | F |
|---|---:|---:|---:|---:|---:|---:|
| Questions passed on all three attempts, of 200 | 188 | 184 | 183 | 186 | 188 | 181 |
| Runs that tried a distractor, of 600 | 8 | 16 | 35 | 26 | 13 | 17 |

The first row counts each question once for each model. A distractor is an endpoint added to the API that the question does not need.

### Exploratory: work done in each run

| Smaller five, mean for one run | A | B | C | D | E | F |
|---|---:|---:|---:|---:|---:|---:|
| Model requests | 3.4 | 6.1 | 5.9 | 6.1 | 3.5 | 5.9 |
| Input tokens, thousands | 364 | 67 | 76 | 74 | 130 | 57 |
| Share of input read from cache | 96% | 71% | 76% | 71% | 92% | 75% |
| Output tokens | 903 | 1,352 | 1,601 | 1,530 | 817 | 1,292 |
| Requests to InvenTree, mean | 4.6 | 5.2 | 5.3 | 5.6 | 4.7 | **10.1** |
| Requests to InvenTree, median / p95 | 2 / 15 | 3 / 18 | 3 / 18 | 3 / 19 | 3 / 17 | 3 / **45** |

Most of F's extra requests trace back to how the benchmark handled long responses. See F2 in section 7.

### Exploratory: failures

| Where | Failures, of 183 | Share |
|---|---:|---:|
| s18, what "came back" means | 75 | 41% |
| s39, what "biggest supplier" means | 49 | 27% |
| Four questions that need long lists read or counted in full (s21, s22, s26 and s30) | 47 | 26% |
| Everything else | 12 | 7% |

The shares add up to 101% because of rounding. The rows group failures by question, and do not prove the cause of each one.

Limits ended 20 of the failed runs: 9 by the cap of 100 API requests, all in F; 8 by run time, all Qwen; and 3 by the output cap, all Haiku in A.

## 5. Opus 5.6 and GPT-6.2 Sol (exploratory)

One attempt at each question, 480 runs, $30.19. **One attempt cannot rank strategies, or these two models.** At 39 or 40 passes everywhere, a single run decides every gap.

| | A | B | C | D | E | F | All |
|---|---:|---:|---:|---:|---:|---:|---:|
| Opus, passes of 40 | 40 | 40 | 40 | 40 | 40 | 39 | 239 of 240 |
| Sol, passes of 40 | 40 | 40 | 40 | 39 | 40 | 39 | 238 of 240 |
| Opus, mean cost | $0.152 | $0.094 | $0.093 | $0.101 | $0.076 | $0.057 | |
| Sol, mean cost | $0.039 | $0.033 | $0.030 | $0.035 | $0.018 | $0.016 | |
| Opus, seconds, median / p95 | 5.2 / 12.4 | 5.5 / 12.2 | 4.5 / 12.0 | 4.9 / 11.4 | 4.0 / 9.5 | 8.0 / 16.0 | |
| Sol, seconds, median / p95 | not comparable | 6.2 / 12.5 | 6.5 / 15.5 | 6.5 / 14.6 | 3.8 / 9.0 | 7.5 / 15.0 | |

The three failures were one Opus run in F that reached 100 API requests, and two Sol runs, in D and F, that gave the other reading of s25.

### Code Mode against generated tools

| F against E | Opus | Sol |
|---|---|---|
| Mean cost | 26% cheaper | 10% cheaper |
| Cost on a typical question | 0.83 (0.69 to 1.00) | 1.11 (0.92 to 1.32) |
| Questions where F was cheaper | 25 of 40 | 15 of 40 |
| Time on a typical question | 2.12 (1.87 to 2.42) | 1.95 (1.79 to 2.12) |
| Requests to InvenTree, mean, F / E | 13.2 / 4.0 | 6.3 / 3.9 |
| Requests to InvenTree, p95, F / E | 41 / 11 | 27 / 12 |

The intervals are 95% and cover only which questions were drawn. The accuracy gap is one run for each model, and Sol's reverses under the other reading of s25 in section 6: 40 passes in Code Mode and 39 with generated tools.

Against search, generated tools were clearly cheaper for Sol on a typical question (0.44, 0.40 to 0.49), but level for Opus (1.00, 0.84 to 1.20). They were faster for both: 0.76 for Opus and 0.59 for Sol.

**Code Mode is not simply cheaper but slower.** It saves money on some expensive questions, takes about twice as long, and sends the business system 1.6 to 3.3 times as many requests. All ten runs that hit the request limit, across both sets, were in Code Mode. Many of those requests seem to come from how the benchmark shortened long responses, or described doing so. In F2, where scripts got whole responses, the ratio to generated tools was 2.1 for Opus, down from 3.3, and 0.9 for Sol, down from 1.6. The mean cost for Opus was 5.20 cents, against 7.64 with generated tools. For Sol it was 1.82 cents against 1.75, so its saving did not repeat. These are single attempts, with caching that differed between them. These data are too thin to recommend Code Mode, even for asynchronous work.

### What escalation would face

A larger model for hard questions only is an attractive design, but the smaller models gave no signal on the two questions that mattered. On s18 the failing runs returned a definite wrong answer. On s39 they answered as if the question were clear. The answer format did not ask for a confidence level, so we cannot say how sure they were, but they did not use the option to ask.

## 6. The questions that decided the failures

### s18: which units came back?

The question asks which units came back on a return order. The order lists two. Only one had been received, and the other was still with the customer.

| Answer | Smaller five, of 90 | Opus, of 6 | Sol, of 6 |
|---|---:|---:|---:|
| The received unit only (correct) | 15 | 6 | 6 |
| Both units | 75 | 0 | 0 |

By model, of 18: Haiku 8, Luna 5, Qwen 1, Mistral 1, DeepSeek 0.

**The original answer key was also wrong.** It listed both units, the same mistake that most of the smaller models made. Spencer corrected it after the overall results by strategy were known. Results under each version:

| | Frozen key | Corrected key (main result) | Without s18 |
|---|---|---|---|
| A | 585/600, +1.2, tie | 572/600, −0.2, tie | 571/585, +0.5, tie |
| B | 578/600 | 573/600 | 568/585 |
| C | 572/600, −1.0, tie | 565/600, −1.3, tie | 561/585, −1.2, tie |
| D | 580/600, +0.3, tie | 573/600, 0.0, tie | 569/585, +0.2, tie |
| E | 588/600, +1.7, tie | 573/600, 0.0, tie | 573/585, +0.9, tie |
| F | 574/600, −0.7, tie | 561/600, −2.0, **inconclusive** | 560/585, −1.4, tie |

F's accuracy is the only verdict that changes.

**The frontier advantage is far more sensitive to this key than the strategy comparison is:**

| | Smaller five | Opus and Sol | Gap |
|---|---:|---:|---:|
| Corrected key | 94.9% | 99.4% | 4.5 points |
| Without s18 | 96.9% | 99.4% | 2.4 points |
| Frozen key | 96.6% | 96.9% | 0.3 points |

The corrected key is the right one, so this is not a reason to doubt the result. It is a reason not to present the size of the gap as a general measure of frontier models.

### s39: which supplier is the biggest?

One question turned on the "biggest supplier". "Biggest" has more than one reasonable meaning, because a supplier's size can be measured in different ways, and the data gave a different answer for each. The expected reply was to ask for clarification. Every prompt offered that option and defined it. The 49 failing runs each picked one meaning and answered as if the question were clear, and the answer format gave them no room to state an assumption. At least 25 of them had also looked at data bearing on another meaning.

Passes of 18: Qwen 18, Haiku 12, DeepSeek 9, Mistral 2, Luna 0. Opus and Sol passed 6 of 6 each.

**This was not a general failure to abstain. On the other three questions that should not be answered, the smaller models passed 269 of 270 runs.**

| The other three questions | Expected reply | Passed |
|---|---|---:|
| Two where a reference matched more than one record | Ask for clarification | 179 of 180 |
| One where the API does not hold the answer | Information unavailable | 90 of 90 |

In the two clarification questions, the ambiguity showed up in the data: a lookup found several matches. In s39 it was in the meaning of "biggest". So the smaller models did ask when a lookup found several matches, but this does not show that they recognise ambiguity in general.

### s25: a second reading, disclosed

One question adds up quantities over the lines of some sales orders. The key counts lines for goods. A literal reading would also count extra-charge lines, such as freight. Of 102 runs, 99 gave the key's total and 3 gave the other: two by Sol and one in the scored run.

**Spencer decided to keep the key and disclose the other reading.** Its effect:

| | Key (main result) | Other reading | Without s25 |
|---|---:|---:|---:|
| Smaller five | 3,417/3,600 (94.9%) | 3,329/3,600 (92.5%) | 3,328/3,510 (94.8%) |
| Opus | 239/240 | 233/240 | 233/234 |
| Sol | 238/240 | 236/240 | 234/234 |

With the other reading, no predeclared verdict changes. Without s25, one does: D's cost moves from a small difference to a tie, having been on the edge. Which of Opus and Sol comes out ahead depends on the reading, so they should not be ranked.

## 7. Code Mode's requests, the response cap, F2 and a larger document (exploratory)

Code Mode sent about twice as many requests as generated tools in total. The median run sent 3 with either, so the extra load comes from a minority of runs. This section looks at them, from the record of every request.

| Smaller five, 600 runs each | Generated tools | Code Mode |
|---|---:|---:|
| Requests to InvenTree | 2,807 | 6,060 |
| Responses shortened by the cap | 231 | 844 |
| Requests on the two questions below | 403 | 1,722 |
| Requests on the other 38 | 2,404 | 4,338 |

**All ten runs that used up the 100 requests were in Code Mode, on just two questions, s26 and s30.** Nine were by the smaller models and one by Opus. Each spent 91 to 98 of its requests on one endpoint, the list of stock items. The two questions account for 41% of Code Mode's extra requests among the smaller models. On the other 38 it sent 1.8 times as many, again mostly in the long tail: the median was 3 requests against 2, and 60 of 570 runs sent more than 20, against 10 of 570.

**How long responses were shortened, or described, played a large part, as F2 later showed.** A response over 24,000 characters is shortened, which leaves about 16 stock items. The ten runs met the cap in two ways:

| Runs | Shortened responses in each | What the run mostly did |
|---:|---:|---|
| 5 | 35 to 95 | Asked for many pages too large to come back whole |
| 5 | 4 to 17 | Paged through the list, mostly in small steps |

**The limit weighs on Code Mode's accuracy.** It passed 12 fewer runs than search, and nine of its failures were runs that hit the request limit. That does not show that those nine would otherwise have passed.

### One failure in detail

Opus's only failure shows how this can go wrong:

1. Its script asked for pages of 25 items, and the cap shortened them.
2. The script looked for the `truncated` flag inside the response body. The flag was beside the body, and the body carried a `response_incomplete` message instead. So the script went on and calculated totals from incomplete data.
3. The tool result then warned that 50 responses had been shortened.
4. Opus rewrote the script to recognise the message and use smaller pages.
5. The second attempt used up the request limit.

With generated tools, Opus answered the same question in seven requests.

Part of this is our doing. The cap is ours, and so is the text that told the model about the flag. That text listed the result as `{ status, body }` and only then mentioned `truncated`, without saying clearly where it was.

**So the 24,000-character cap is a major caveat on every result for F.** A script that can read whole pages is much of Code Mode's appeal, and F removed it. Generated tools worked under the same cap and never reached the request limit.

### F2: Code Mode with whole responses

F2 was designed after the results above were known, to test how much of this the benchmark had caused. Scripts received whole API responses. The unclear sentence about shortened responses went too, because it would have been untrue. What a script returned to the model was still cut at 24,000 characters, and the other limits stayed the same. All seven models tried each of the 40 questions once, 280 runs. **It is exploratory, has no plan verdicts and is not added to the scored run's tables.**

| All seven models, mean for one run | Generated tools (E) | Code Mode (F) | Whole responses (F2) | F2 against F, 95% interval |
|---|---:|---:|---:|---|
| Requests to InvenTree | 4.5 | 10.0 | 5.7 | ×0.57 (0.43 to 0.81) |
| Requests, the two questions above | 12.0 | 52.3 | 13.8 | ×0.26 (0.20 to 0.32) |
| Requests, the other 38 | 4.1 | 7.8 | 5.3 | ×0.68 (0.50 to 0.93) |
| Runs that hit the request limit | 0 of 680 | 10 of 680 | 0 of 280 | |
| Model requests | 3.4 | 5.4 | 5.4 | ×1.00 (0.96 to 1.04) |
| Cost, US cents | 1.52 | 1.20 | 1.16 | ×0.97 (0.91 to 1.04) |
| Accuracy | 96.8% | 94.6% | 95.7% | +1.1 points (−0.5 to +3.1) |

E and F differ from the scored run's tables because this one covers all seven models, each counted equally.

**Most of Code Mode's extra requests came from the way the benchmark handled long responses.** F2 closed about three quarters of the gap to generated tools, and the limit failures went away. The other 38 questions improved too, not only the two worst.

**Fewer requests did not mean less data.** Each run read 0.26 MB on average, against 0.21 in F (×1.29, 0.81 to 2.49). One script failed with "Network connection lost" after fetching four lists at once, 1.6 MB in all. The cause is not known. The model tried again in smaller steps and passed.

**Almost all of the average saving over generated tools came from Opus.** F2's mean run cost 1.16 cents against 1.52, but by model the difference went both ways:

| Mean cost of a run, US cents | Generated tools (E) | Whole responses (F2) | Change, 95% interval |
|---|---:|---:|---|
| DeepSeek | 0.165 | 0.203 | +23% (−9% to +83%) |
| Qwen | 0.140 | 0.137 | −2% (−33% to +50%) |
| Haiku | 0.473 | 0.207 | −56% (−73% to −26%) |
| Luna | 0.185 | 0.273 | +48% (+14% to +102%) |
| Mistral | 0.269 | 0.292 | +9% (−5% to +27%) |
| Opus | 7.642 | 5.196 | −32% (−43% to −17%) |
| Sol | 1.746 | 1.823 | +4% (−20% to +37%) |
| All seven | 1.517 | 1.162 | −23% (−36% to −7%) |
| All but Opus | 0.496 | 0.489 | −1% (−22% to +29%) |

Opus made up 98% of the net saving, because its runs cost the most. Haiku saved more in proportion, but the extra cost of four other models roughly cancelled that out. This is exploratory: F2 is one attempt, and caching differed between the runs.

**Its accuracy gain is not established.** The interval includes zero. The two worst questions went from 69% to 93%, but they were picked because Code Mode did badly there, so some improvement would show up on any rerun. The other 38 stayed level, at 96.0% and 95.9%. None of F2's 12 failures came from a limit or a shortened response. Eight were on s18 and s39.

**Even with whole responses, Code Mode showed no accuracy gain over generated tools.** F2 passed 268 of 280 runs, against an average of 271 for E.

| Passes of 40 | E | F | F2 |
|---|---:|---:|---:|
| DeepSeek | 38.3 | 38.0 | 39 |
| Qwen | 39.0 | 37.0 | 35 |
| Haiku | 38.7 | 36.7 | 38 |
| Luna | 37.0 | 37.3 | 39 |
| Mistral | 38.0 | 38.0 | 38 |
| Opus | 40 | 39 | 40 |
| Sol | 40 | 39 | 39 |

Differences this small, from one attempt, do not show that F2 helped or harmed any single model.

What F2 cannot show:

- **Which change mattered.** The cut and the unclear sentence were removed together.
- **How generated tools would do with whole responses.** E's responses were still shortened.
- **Whether Code Mode got faster.** F2 ran later, alone and two runs at a time instead of four, so its times are not comparable.

### The whole published document: in the prompt, or searched by Code Mode

This was designed on 30 December, after everything above was known. The question was what a much larger API document costs in the prompt, compared with letting the model search the same document from code. Both strategies got InvenTree's full published schema: 677 operations, which OpenAI counts as 237,206 tokens. The gateway still allowed only the usual 150 reads.

GPT-6.3 Astra, set to high reasoning, tried each of the 40 questions once with each strategy, 80 runs. The [plan](full-spec-head-to-head.md) was committed before the first of them. **It is exploratory, has no verdicts and is not added to any other table.** All 80 runs completed, with no provider errors, limits hit or reruns.

- **A-ALL** is A with the whole document in the prompt.
- **F-ALL** is F2 with the whole document in the sandbox, for scripts to search.

| Mean for one run | In the prompt (A-ALL) | Code Mode (F-ALL) | F-ALL against A-ALL, 95% interval |
|---|---:|---:|---|
| Passed, corrected key | 40 of 40 | 40 of 40 | |
| Passed, frozen key | 39 of 40 | 39 of 40 | |
| Cost | $0.348 | $0.050 | ×0.14 (0.13 to 0.16) |
| Seconds, without rate-limit waits | 9.6 | 12.7 | ×1.33 (1.19 to 1.49) |
| Seconds, with rate-limit waits | 49.9 | 12.7 | ×0.26 |
| Input tokens | 777,402 | 12,566 | ×0.02 |
| Share of input read from cache | 99.6% | 73% | |
| Output tokens | 193 | 309 | ×1.60 (1.33 to 1.97) |
| Model requests | 3.3 | 5.3 | ×1.64 (1.49 to 1.81) |
| Requests to InvenTree | 3.8 | 3.1 | ×0.80 (0.65 to 0.98) |

**Code Mode cost about a seventh as much, and less on every one of the 40 questions.** Without the waits, the prompt was faster on 33 of the 40, because it needed about two fewer model requests. Accuracy cannot separate them, since both got everything right.

**The prompt's cost here is close to its best case.** The practice runs had just written the document to the cache, so all 40 runs read it from there. Writing it costs $2.28 more than reading it. A question asked after the cache has expired, by default after 30 minutes, would therefore cost about $2.63 on average, some 53 times as much as Code Mode. **That figure is calculated, not measured.** Code Mode had no such help: none of its first requests, of about 1,200 tokens, read the cache.

**The waits come from this account's limit of 1,000,000 tokens a minute, which counts cached tokens.** The benchmark spaced requests out to stay under it. An account with a higher limit would wait less, and one serving several users at once would wait more.

More than the method differs between the two:

- **Length cuts.** A-ALL's API responses were still shortened at 24,000 characters, which happened once. In F-ALL nothing was cut, neither the responses to scripts nor what a script returned to the model. Scripts read 24 responses over 24,000 bytes whole, but none returned more than about 10,000 characters to the model.
- **Refused requests.** All five were on s40, for company details that are in the document but outside the 150 reads. Both strategies tried, were refused, and still gave the expected answer.

**Do not compare these two with strategies A to F as if only the document had changed.** The model, its reasoning level and its output limit (25,000 tokens instead of 16,000) changed too. High reasoning was requested, but Astra used no reasoning tokens in 60 of the 80 runs. This is one model and one attempt, and search and generated tools were not tried with the whole document.

## 8. Microsoft's Freehand

[Freehand: The Bitter Lesson Comes to Agent Harnesses](https://arxiv.org/abs/2612.02442) is a December 2026 preprint with [code from Microsoft](https://github.com/microsoft/FreeHand). The figures here are from version 2, because some changed after version 1.

It gives a model one bash tool and control of its own transcript, and compares that with full agent harnesses such as Claude Code and Codex. With frontier models Freehand scored 5.1 points higher, at 45% lower cost. With lower-tier models the order reversed, by 5.1 to 6.7 points.

**We saw no such reversal, but this was not a test of that claim.** In our exploratory comparison, Code Mode was 2.0 points behind generated tools for the smaller five, and one run behind for Opus and for Sol.

- Freehand compared whole harnesses on long terminal, science and desktop tasks. We compared two ways to reach one API, on short questions. The parallel is ours.
- Opus and Sol passed 80 of 80 runs with generated tools, so Code Mode had no room to do better. With whole responses, in F2, they passed 79 of 80.
- The tiers differ. The paper's lower tier includes GPT-6 Sol, an earlier version in the same line as our GPT-6.2 Sol.

The differences in cost, time and requests say more than the accuracy.

## 9. Why it probably came out this way (interpretation)

These explanations fit the measurements. Only the one about Code Mode's requests was followed up, with F2. The others were not tested separately.

**Why accuracy was level.** InvenTree's specification has descriptive names, and these models can recover from a wrong turn. In the last pilot, only 43 of 600 runs tried a distractor endpoint, and no wrong answer was traced to one. Once every strategy reaches the right endpoint, the remaining errors come from reading the question or the data, and the connection method changes neither.

**Why generated tools were cheap and fast.** The model already sees every operation, so it skips the lookups: 3.5 model requests in each run against 6.1 for search. The price is about 32,000 tokens of tool definitions in the first request, against about 900. These are medians, and the tools range from 19,000 to 44,000 by model. That is only cheap because 92% of E's input was read from cache.

**Why the whole specification was fast but expensive.** It skips the lookups in the same way, but carries nearly three times as many input tokens as E. Haiku shows the risk: its first request was about 150,000 tokens, and Haiku charges five times as much above 100,000.

**Why the skill and annotations did not help on average.** The facts mostly describe how the API works: which ID a field holds, what a filter leaves out, how a quantity is counted. The models may have been able to infer much of that. In the pilots the facts helped only Qwen, on questions about pack sizes. The two questions behind 68% of the failures turned on something else, which is **what the business means**: when a return counts as received, or how a supplier's size is measured. That suggests documenting business definitions could be worth more than annotating fields. **The benchmark did not test that.**

**Why Code Mode was slower and heavier on the API.** Two costs show up. It still has to find the endpoints, with 5.9 model requests in each run for the smaller models. It also writes programs: Opus used about the same number of model requests in F as in E (3.1 against 2.8) but twice the output tokens. Most of the extra requests came from how the benchmark handled long responses, as F2 showed in section 7. The extra model requests did not: F2 made as many as F.

**Why the larger models did better.** They kept "listed on a return" apart from "received", and stopped at a word with two meanings. That fits better judgement of what was asked. It is still two questions, and the author of the questions was a session configured for Opus 5.6.

### Caching decides which design is cheapest

This rests on a predeclared check, and the advice is interpretation. With caching as it happened, generated tools cost 0.72 times as much as search. With no caching discount they cost 2.50 times as much. **The same two designs swap places depending on whether the prompt is already in the provider's cache.**

- **A busy shared service** sends the same tool definitions over and over, so most of its input is read from cache. That favours generated tools.
- **An internal application used now and then** may find the cache expired each time. That favours search, whose first request is 500 to 1,300 tokens, depending on the model.

The check removes every caching discount, including those within a single run. A real application with little traffic would fall somewhere between the two figures.

### 150 tools was not too many

A common worry is that so many tools will confuse a model or fill its context. At this scale, neither showed up in accuracy: generated tools passed 573 of 600 runs, the same as search. The tools do take about 32,000 tokens at the median, which is why caching matters. This covers seven models and one API with clear endpoint names, and says nothing about 500 tools. The scored run did not compare it with a smaller set.

## 10. What we would deploy (interpretation)

| Situation | Starting point | Why |
|---|---|---|
| Interactive use, an API of about this size, a provider with reliable caching | Generated tools | Fastest or close to it, cheaper than or level with search on a typical question, and no loss of accuracy found |
| Small API, few users, speed over cost | Whole specification | Simplest to build. Check long-context prices first |
| No caching, sparse traffic, or a much larger API | Search | Cheapest or level for the smaller models when nothing is cached. Search was not tested on a larger API |
| Large results to combine, no one waiting, a system that can take the load | Try Code Mode | Lower total spend on average, but more model requests, more time in the runs we could compare, and no accuracy gain. Let scripts read whole responses, and check that the system can serve them |
| A very large API document | Code Mode rather than the whole document in the prompt | About a seventh of the cost in one test with one model. Search and generated tools were not in that test |
| Domain facts | Add after seeing real failures | No average gain here, and the most work to prepare |

Sol with generated tools is a strong candidate for interactive use: 40 of 40, $0.018 and 3.8 seconds at the median. It needs repeated attempts before anyone relies on it. Forty passes in forty runs is still consistent with a true failure rate of up to about 7%.

Whatever the connection, put the effort into **defining business terms and testing ambiguous questions**.

## 11. What must be disclosed

**Answer keys**

- The s18 key was corrected after results were seen. Spencer had seen the overall results by strategy but not the s18 split. The grading session had seen that split. The corrected set does not match the committed hash. The frozen set does, and [both are published](../cases/sealed/README.md).
- s25 has a second reading. The key was kept.

**Authorship**

- Claude built the harness, strategies and facts, and wrote this report. Claude models are also contestants.
- The questions and keys were written by a Claude session configured for Opus 5.6, which was then tested. In the other direction, that author got s18 wrong and all six Opus runs got it right.

**Costs**

- E's saving depends on caching, and A's cost on Haiku's long-context price.
- Caching was uneven between models. No cache key was sent for Mistral, and some Qwen requests missed. Section 4 has the figures.
- Haiku, Luna, Opus, Sol and Astra costs are estimates from token counts at list prices, not invoices. Mistral was at a 50% discount.
- Twelve runs with an unknown cost are left out of the cost ratios, so some totals are minimums.

**Times**

- 460 seconds of waiting for Mistral's rate limits are left out. Including them would move no ratio by more than 0.01.
- Sol's times in A are not comparable, because 28 of its 40 runs were rerun one at a time after a limit of 1,000,000 tokens a minute.
- In the head-to-head, 40 seconds a run of waiting for the account's token limit are left out of A-ALL's main time. Section 7 gives both.
- 11 outages in the scored run and 29 in the exploratory pass were replaced. No wrong answer was rerun.

**Setup**

- No reasoning level was set for the first seven models, and their defaults differ. Section 2 lists them. Astra was set to high.
- Mistral documents a limit of 128 tools but accepted 150.
- E ran with FastMCP's output validation off, because 37 of the original 74 tools failed with it on.
- A to D receive API responses as escaped text, about 14% longer than E's.
- **The 24,000-character cap on API responses also applies inside F's sandbox.** Our description of the flag for shortened responses was also unclear. F2 changed both, and most of the extra requests and all the limit failures went away.
- F uses Cloudflare's published tools and sandbox, but runs locally and replaces some of the surrounding parts. [code-mode.md](code-mode.md) lists them.
- One sentence in C's skill, about the few lists that always return a plain array, has no place in D.
- The design changed before the freeze: five models instead of six, 150 operations instead of 74, and higher limits.

**Statistics and scope**

- The comparisons and thresholds were fixed before the scored run, but with the first three pilots' results known.
- One change to the time measure came after the plan was approved and before the scored run: waiting for a busy provider no longer counts. Spencer confirmed it.
- F2 was designed after the results were seen. It is one attempt, run two at a time instead of four, on commit 353c265. Its tool description lost one sentence, and long script errors were cut at 24,000 characters.
- The head-to-head was also designed after the results were seen. It is one attempt with one model, run one at a time on commit 1cf69a5. Its two sides differ in more than the method, and A-ALL's cost is close to its best case.
- The pass with Opus and Sol ran on commit 29b43c5, which adds only the two models, their prices and a script to the frozen code.
- Over all 15 predeclared tests, the chance of at least one false difference could reach about 15%. The chance that at least one tie or "no meaningful loss" is wrong could reach about 12%.
- In the last pilot D led search by 5 points and passed 98 of 100. That did not hold in the scored run.
- One API, demo data, 40 questions, read-only requests, and seven models plus Astra in the head-to-head. There was no handwritten MCP server, so nothing here shows how one would compare.

## 12. What the investigation cost

Model calls only, from the spend ledgers of every paid schedule:

| | By the ledger |
|---|---:|
| Scored run, 3,600 runs | $16.54 |
| Opus and Sol, 480 runs | $30.19 |
| F2, 280 runs | $3.25 |
| Head-to-head with the whole document, 80 runs | $15.90 |
| Four pilots, 1,200 runs | $7.08 |
| Practice runs for Opus and Sol, F2 and the head-to-head, 74 runs | $7.03 |
| Preflights and small checks | $4.51 |
| **Total** | **$84.51** |

The rows add up to a cent less because of rounding. $84.51 is an upper bound. It counts $2.10 for 19 requests whose cost is unknown, at the most each could have cost. **The known cost is $82.41**, and $64.51 of that is the 4,440 runs on the 40 scored questions: the scored run, the pass with Opus and Sol, F2 and the head-to-head. A few single-question checks, about one cent in all, were outside the ledgers. The Claude sessions that built the benchmark are not included.

## 13. Sources

The files in `~/.rest-gauntlet` and the run records are not in this repository.

| Figures | Source |
|---|---|
| Sections 4 and 6 | `headline.md`, `headline-frozen-keys.md` and `s25-and-requests.md` in `~/.rest-gauntlet/scored-report` |
| Section 5 | `frontier.md` in the same folder |
| Tokens, model requests, typical-question ratios for Opus and Sol | Recalculated for this report from the run records, with [report_figures.py](../scripts/report_figures.py), which gives the same mean costs and request counts as the reports. Exploratory |
| F2 in sections 5 and 7 | `f2.md` and `f2-without-accuracy.md` in the same folder. The request counts were recounted with the script above and match. It also gives the costs by model. The design is [code-mode-full-responses.md](code-mode-full-responses.md) |
| The head-to-head in section 7 | `whole-spec.md` in the same folder, made with [compare_whole_spec.py](../scripts/compare_whole_spec.py). The counts by question, first requests and reasoning come from the script above. The plan is [full-spec-head-to-head.md](full-spec-head-to-head.md) |
| The rest of section 7, and the ledger totals in section 12 | Counted for this report from the gateway events and spend ledgers, with the same script |
| Reasoning tokens in section 2, and caching in section 4 | Recalculated from the run records with the same script. Exploratory |
| Default reasoning levels | Read on 30 December 2026: [Anthropic](https://platform.claude.com/docs/en/build-with-claude/effort), OpenAI for [Luna](https://developers.openai.com/api/docs/models/gpt-6-luna), [Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) and [reasoning in general](https://developers.openai.com/api/docs/guides/reasoning), [OpenRouter's model list](https://openrouter.ai/api/v1/models) and [Qwen](https://huggingface.co/Qwen/Qwen4-35B-A3B) |
| Caching rules | [Mistral](https://docs.mistral.ai/studio-api/conversations/advanced/prompt-caching) and [OpenAI](https://developers.openai.com/api/docs/guides/prompt-caching), read on the same day |
| Frontier gap by key version | Worked out from the pass counts in the reports |
| Design, limits and pilots | [analysis-plan.md](analysis-plan.md), [spec-150.md](spec-150.md), [pilot-150.md](pilot-150.md), [discovery.md](discovery.md), [strategy-e.md](strategy-e.md), [code-mode.md](code-mode.md), [facts.md](facts.md) |
| Sizes of C and D | Counted from the frozen files. [discovery.md](discovery.md) still gives the older figures of 34 facts and 175 places |
| Auto Ontology | The project's README, read on 28 December 2026 |
| Freehand | arXiv 2612.02442, version 2: abstract, sections 3 and 4, and appendix G |

Category results, consistency and distractor use in section 4 come from the grades and the analysis tables for the corrected key, which are not in this repository.
