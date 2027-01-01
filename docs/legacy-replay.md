# Replaying Part 1's questions

What has to be true before [Part 1's 40 scored questions](../cases/sealed/README.md) run again in the four profiles of
Part 2. They are development material: the questions are public, and their results are reported apart from the 80
new ones. [legacy-plan.md](legacy-plan.md) says why they run at all.

This page gives totals only. The keys, and the reason for each, stay outside the repository until the runs are
finished.

## Where the keys stand

| Key | Questions | Meaning |
|---|---:|---|
| Stable | 33 | The right answer is the same in both versions of the records |
| Changed | 2 | The changed records have another right answer |
| Dropped | 5 | With the changed records, two fair readings give different answers. Not run |

The four questions that should not be answered as asked are among the 33. The same abstention is right in every profile.

Part 1's answers were kept, with the correction to `s18`.

## What the changes reach

Of all 40 questions:

| | Questions |
|---|---:|
| The record changes alter the answer on the obvious route | 8 |
| The API changes alter at least one operation on the route | 30 |
| Both | 8 |

- **Of the eight, three are kept.** Two have a new right answer. In the third, the obvious route now misses part of the right
  answer, which did not change.
- **25 of the 35 kept questions use a changed operation.** [legacy-interface.md](legacy-interface.md) says 28 of 40, because Part 1 has no
  route for the four questions without an answer. Two of those also use a changed operation.
- **So the replay mostly tests the API changes.** It can say little about the record changes. Those need the new questions.

"The obvious route" is where Part 1's own SQL looks. Its text was run unchanged on both copies and the answers compared.

## How the readings were chosen

**These are proposals, and the owner may overrule them until the replay starts.** They were written before any model ran, and
must not change after one has.

- **A customer is a legal entity.** Where a question names a customer that now has two company records with one tax ID, the
  orders of both count, because a note in the API says that they are one. A question that needs a single company ID for such
  a customer is dropped.
- **"In stock" and "in any condition" now conflict** for stock in quarantine. The API does not count it as in stock. "Any
  condition" says to count it. Four questions depend on this, and are dropped. Keys for both readings are
  ready, each checked in the same way. Counting every condition makes all four stable, and the API's own count makes all four
  changed. Either gives 39 questions and 312 runs.

## What was checked

On 1 January 2027, reading only, with no model calls:

- Each answer comes from one SQL text, run on both copies. On the original records it gives Part 1's published answer.
- Each answer was also worked out from API responses alone, in all four profiles, through the real gateway with the limits of
  a run. No response was cut, no request failed, and the traces show no facade fault. The longest kept route takes 20 requests.
- The legacy routes were written from the printed document and not from the registry.
- `check-cases` accepts the questions and keys.

## Running it

Use the private copy of the question file, which leaves out the dropped ones. Its questions are exact copies, so the runner
still treats them as development material. One attempt for each model is 280 runs. Part 1's whole file
would be 320, which these keys cannot grade. [legacy-runs.md](legacy-runs.md) says why the requests are spaced out.

```
uv run python -m rest_gauntlet.legacy check-cases --cases ~/.rest-gauntlet/legacy/dev-cases/replay/cases.yaml --keys ~/.rest-gauntlet/legacy/dev-cases/replay/keys.yaml
uv run python -m rest_gauntlet.legacy pilot replay-2 --tokens-a-minute sol-6.2=1000000 --cases ~/.rest-gauntlet/legacy/dev-cases/replay/cases.yaml
```

`grade` needs the same two files, and refuses a question that has no key.

With 35 questions the four profile orders are not used exactly equally often: one of them is used once less.
