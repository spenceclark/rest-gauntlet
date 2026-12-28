# F2: Code Mode with whole API responses

**Exploratory, and designed on 28 December 2026 after the scored results were seen.** It is not part of
[analysis-plan.md](analysis-plan.md), confirms nothing, and never joins the scored run's tables. This page and
`scripts/compare_full_responses.py` were committed before any F2 run was paid for.

## The question

In strategy F, the gateway cut every API response at 24,000 characters before a script could read it. Outside this
benchmark, Code Mode scripts can read whole responses. How much of F's extra API traffic, and of its runs that hit the
limit of 100 InvenTree requests, comes from that cut?

## What differs from F

F's own code, prompt, tools and Worker build are unchanged. F2 uses the same Worker.

1. **The gateway does not shorten responses for F2's runs.** Scope, redaction, counting and time limits are the same.
2. **One sentence is removed from the `execute` description,** because it would be untrue. Nothing is added or reworded.

   > F: codemode.request() resolves to { status, body }, where status is the HTTP status code. body is the parsed JSON.
   > **If the response was too long, truncated is true and body has only part of it, with a response_incomplete message
   > that says what is missing.** Only GET requests are allowed.

   > F2: codemode.request() resolves to { status, body }, where status is the HTTP status code. body is the parsed JSON.
   > Only GET requests are allowed.

3. **Text that follows from the cut never appears,** because nothing is shortened: `truncated` beside the body,
   `response_incomplete` inside it, and the notice after a script that read shortened responses.
4. **A script's error message is cut at 24,000 characters.** Cloudflare's package cuts results but not errors, and an
   error could now hold a whole response. The longest error in F's 682 records is 350 characters, so this would not have
   changed F.

What a script returns is still cut by Cloudflare's package at 24,000 characters.

F's sentence does not say clearly that `truncated` is beside the body and `response_incomplete` inside it. Scripts that
looked in the wrong place are a second possible cause of F's extra requests. **F2 removes both causes at once and cannot
tell them apart.**

## Other limits a whole response meets

| Limit | Effect |
|---|---|
| 5 s for one API request | The one that matters. The whole stock list is 7.1 MB and takes about 3 s alone, but over 5 s when three or four runs ask at once. The script then gets an error |
| 30 s of API time in one run | A few whole-stock requests fit |
| 60 s for a script, 240 s for a run | Not reached in tests |
| Sandbox memory, 128 MB | Four 7.4 MB responses at once in one script work in tests |

**F2 therefore runs two at a time, not four,** so that the test computer's speed does not bring back a size limit.
Two whole-stock requests at once took 3.3 s.

## The runs

280: the 40 scored questions, seven models, one attempt each. Limits, prompts, questions, prices and model settings are
those of the scored run and of the pass with Opus 5.6 and GPT-6.2 Sol.

## What will be compared

F2 against F, with E beside them for scale. F and E come from the scored run (three attempts) for the five smaller
models, and from the later pass (one attempt) for Opus and Sol. Attempts are averaged for each question and model, and
every question and model then counts equally. Outages are left out once replaced.

1. API requests in a run. This is the main measure.
2. Runs that hit the limit of 100 API requests.
3. Shortened responses in F, and responses over 24,000 bytes in both.
4. Accuracy.
5. Cost, as spent and without caching.
6. Time.

Also shown: API requests that timed out, tool results cut for the model, tool calls, model requests and megabytes read.

Each is given for all models, the smaller five, Opus and Sol together, and each model. It is also split into the
questions where any F run hit the request limit and the rest. Intervals are 95%, from redrawing questions. They describe
the uncertainty and are not tests, and there are no verdicts.

## How to read it

- **Time is only a description.** F2 runs later, alone and two at a time.
- **Cost as spent depends on caching,** which differs with 40 runs per model instead of 120 and with the gaps between
  them. Compare the cost without caching too.
- **F's request counts stop at 100,** so F's true excess is larger than shown.
- **The questions where F hit the limit were chosen because F did badly there.** Some improvement there would appear on any rerun.
- One attempt at 40 questions cannot show a small change in accuracy.
