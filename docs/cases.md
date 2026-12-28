# Cases and scoring

How to write a case set, and how runs are scored. The types are in
`src/rest_gauntlet/contracts/`; the code is in `src/rest_gauntlet/evaluation/`.

## Two files

| File | Holds | Format | Who may load it |
|---|---|---|---|
| Cases | Questions and answer formats | Pydantic Evals dataset. `inputs` is a `Case`, and `name` equals its `id` | Anyone, through `evaluation.cases` |
| Keys | Expected answers, SQL and reference routes | YAML list of `CaseKey` | Grading only, never a process that serves an agent |

See [example-cases.yaml](../tests/data/example-cases.yaml) and
[example-keys.yaml](../tests/data/example-keys.yaml). The case loader rejects a file that contains
expected outputs, metadata or evaluators.

```
uv run python -m rest_gauntlet.evaluation check --cases CASES --keys KEYS [--other-templates FILE]
```

This checks a complete set and prints a SHA-256 of its content. The hash ignores layout, comments,
case order and line endings. The template file lists the other split's template IDs, one per line.

## Rules for authors

- The scored split has exactly 6, 6, 8, 6, 6, 4 and 4 cases by category. The development split has
  10, with at least one in each category. A template is never used in both.
- Quote decimals, money amounts and dates in the key file. YAML would otherwise change their type.
- Decimals and money need a `note` with the rounding rule. For money, name the currency in the
  question or the note.
- Rankings need a `note` with the order, the tie-break and the length. The tie-break must leave
  only one correct order.
- Prefer IDs and references to free text, because strings must match exactly, including case and
  spaces.
- Prefer a rounding rule to a tolerance. A tolerance applies to every decimal and amount in the
  answer, never to currencies or other fields, and is not allowed on unordered lists.
- An answerable case needs SQL and at least one reference request within the four allowed prefixes.
- Only cases in `cannot_be_answered` may expect an abstention.

## Abstentions

This list is final. Each unanswerable case must fit one row only.

| Status | Reason | Use when |
|---|---|---|
| `needs_clarification` | `ambiguous_identifier` | A name, number or reference in the question matches more than one record, and the answer depends on which is meant |
| `needs_clarification` | `ambiguous_term` | The records are clear, but a word such as "stock" or "value" has more than one reasonable meaning, and the answer depends on which is meant |
| `unavailable` | `information_unavailable` | The question is clear, but the allowed endpoints do not hold the information |

A search that finds nothing is an answer: an empty list or 0. Do not ask about a named record that
does not exist, because "no such record" could reasonably be reported in more than one way.

## Scoring

The answer format decides how values are compared, so a case cannot use the wrong method.

| Format | Comparison |
|---|---|
| Integer, boolean, string, date | Exact value and type |
| Decimal | Exact decimal value, so 12.5 equals 12.50. Within the tolerance if the key has one |
| Money | As decimal, and the currency must match |
| Unordered list | Same items the same number of times, in any order |
| Ordered list | Same items, same length, same order |
| Abstention | Same status and reason |

Each run gets one verdict. Only the first two pass.

| Verdict | Meaning |
|---|---|
| `correct_answer` | Answerable, and the value is right |
| `correct_abstention` | Unanswerable, with the right status and reason |
| `wrong_answer` | Answerable, but the value is wrong |
| `unsupported_answer` | Unanswerable, but the agent gave a value |
| `false_abstention` | Answerable, but the agent abstained |
| `wrong_abstention` | Unanswerable, but the status or reason is wrong |
| `format_failure`, `budget_exceeded`, `model_error`, `infrastructure_error` | The run ended without a usable answer |

The spec's "incorrect assertions" are `wrong_answer` plus `unsupported_answer`.

## Regrading

```
uv run python -m rest_gauntlet.evaluation grade RECORDS... --cases CASES --keys KEYS --out GRADES
```

Records are JSON Lines files with one `RunRecord` on each line. Every record gets a grade, including
failures. When a run replaces an outage, the outage's grade names the new record in
`superseded_by`. Score only grades without it, but count the cost of every record. Regrading stops
if anything except an outage was replaced, or if an attempt has two current records. The output is identical for the same input, and `--verify`
compares it with an existing file instead of writing. No model or API is called.

`evaluation.dataset.build_dataset` gives the same scores through Pydantic Evals.
