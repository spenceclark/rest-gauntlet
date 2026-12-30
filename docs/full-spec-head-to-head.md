# Head-to-head with the whole API document

**Exploratory, and designed on 30 December 2026 after all the other results were seen.** It is not part of
[analysis-plan.md](analysis-plan.md), confirms nothing, and never joins the scored run's tables. This page and
`scripts/compare_whole_spec.py` were committed before any scored question was run in it.

## The question

What does it cost, in money and time, to put a large API document in the prompt, compared with letting the model
search the same document from code? Spencer expects little difference in accuracy, and more in speed and cost.

## The two strategies

Both get InvenTree's published schema 608 with nothing removed: 330 paths, 677 operations and every schema, as
compact JSON. It is 1,012,141 bytes, which OpenAI counts as 237,206 tokens for this model. The scored run used 150
operations and about 87,000 tokens.

| | A-ALL | F-ALL |
|---|---|---|
| Based on | A | F2 |
| Where the document is | In the prompt | In the sandbox, for scripts to search |
| API responses | Cut at 24,000 characters, as in A | Whole, as in F2 |
| What the model reads from a script | Does not apply | **Not cut.** F and F2 cut it at 24,000 characters |
| Prompt and tool text | A's, unchanged | F2's, unchanged |

**So two things differ between them besides the method:** A-ALL's responses are cut, and nothing in F-ALL is. This is
what Spencer asked for. Cloudflare's package has no option for its cap, so one constant in the built Worker is
changed from 24,000 to no limit when a run starts. F and F2 are untouched.

A script that returns too much can now fill the context (922,000 input tokens) and end its own run. That counts as a
result, not a fault.

## What the API allows

The gateway allows the same 150 reads as in every other run, for both strategies. Everything else in the document is
refused before it is sent, with the same words for both:

- **Writes,** as always: "only GET requests are allowed".
- **The other 76 reads:** "the path is not one of the endpoints enabled here, which all end in a slash". The usual
  text calls such a path undocumented, which would be untrue here. Some of these reads write to the database,
  create credentials or call outside services, and the API user gets a 403 on many. [spec-150.md](spec-150.md) lists them.

The prompts do not say this, so a model finds out by trying. Refused calls are counted.

**The answer keys stand.** No other data can be reached, so no answer can change. `s40`, the only question whose
answer is "information unavailable", asks for a credit limit, and the word "credit" is nowhere in the whole document.

## The runs

80: the 40 scored questions, two strategies, one attempt each, with `gpt-6.3-astra` at high reasoning effort.

- **Limits are the scored run's,** including 240 seconds a run. The model may write 25,000 tokens in one reply, not
  16,000, because reasoning counts and OpenAI advises at least that.
- **One run at a time, with the two strategies taking turns.** For each question, one runs straight after the other,
  and each goes first in half of them.
- **Paced for the token limit.** This account may send the model 1,000,000 tokens a minute, and cached tokens count, so
  A-ALL can make about four requests a minute. The harness waits before a request that would pass the limit. The run's clock
  stops while it waits, and `paced_seconds` in the record says for how long. **Reported times leave this out.**
- **The model has not seen the questions.** They were written in December 2026, the repository was still private when this
  was planned, and the model's stated knowledge ends in May 2026.
- **All spending has a hard cap of $70,** with preflight, practice and reruns. The reservation for a request counts the
  document at 240,000 tokens and every other byte as a token.

Outages are rerun once at the end. Nothing else is.

## What will be compared

A-ALL against F-ALL, over the same 40 questions:

1. Cost, as spent and as it would be without caching. Also the cost of the median run.
2. Time to the answer, as a mean and a median.
3. Accuracy, with the corrected key, and with the frozen key beside it.
4. Tokens: input, the part read from cache, output and reasoning.
5. Requests to InvenTree, and those refused.

Also shown: model requests, tool calls, requests above 272,000 input tokens (which cost double), limits hit, seconds
paced, and the largest tool result. Ratios are of totals, F-ALL over A-ALL. Intervals are 95%, from redrawing
questions. They describe the uncertainty and are not tests, and there are no verdicts.

## How to read it

- **One model, one attempt at 40 questions.** It cannot show a small change in accuracy.
- **Do not compare it with the scored run's strategies as if only the document differed.** The model, its reasoning, and
  the cap on replies differ too.
- **A-ALL's cost depends on caching.** Runs follow each other closely here, which keeps the document cached. An agent
  used now and then would pay up to $2.40 to write it again after 30 minutes.
- **Times without pacing are what an account with a higher limit would see.** With this one, A-ALL really takes longer.
