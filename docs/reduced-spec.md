# Reduced specification

This is the InvenTree API schema 608, cut to 150 GET operations: the 74 under
`/api/part/`, `/api/stock/`, `/api/order/` and `/api/company/`, and [76 distractors](spec-150.md). Every
strategy starts from it.

| File | Contents |
|---|---|
| `third_party/inventree-schema/api-608.yaml` | The original schema, unmodified, with its source and licence |
| `src/rest_gauntlet/spec/data/openapi.json` | The reduced document as compact JSON |
| `src/rest_gauntlet/spec/data/operations.json` | The manifest: source, hashes, counts and all 150 operations |

```python
from rest_gauntlet.spec import load_reduced_spec

spec = load_reduced_spec()  # a contracts.ReducedSpec
```

## What the reduction does

It only removes things. Wording, order and every kept operation and component match the original.

- Keeps GET for the paths in `contracts/scope.py`, and drops other methods.
- Keeps every component that those operations reference, directly or through another component.
- Keeps all five security schemes, including the unused `allauth.SessionToken`.
- Leaves `servers` as `http://localhost:8000`. The gateway decides the real origin.

It stops with an error on a reference it cannot resolve, or on shared path-level keys, which this
schema does not use.

| Operations | order | part | company | stock | Distractors | Total |
|---|---:|---:|---:|---:|---:|---:|
| GET | 33 | 18 | 12 | 11 | 76 | 150 |

It has 193 schemas and is 371,994 bytes.

## Rebuild or check

```
uv run python -m rest_gauntlet.spec           # rebuild both files
uv run python -m rest_gauntlet.spec --check   # compare only
```

The tests rebuild both files and compare them byte for byte. They also pin the document's hash, so
a change to the reduction has to be made on purpose.

## Size in tokens

Measured on 28 December 2026 with `uv run scripts/measure_spec.py`. The counts cover the document
alone, without instructions, tools or the chat template.

| Tokenizer | Original 74 operations | All 150 |
|---|---:|---:|
| Qwen3.5-9B | 54,397 | 87,508 |
| Qwen3.8-27B | 54,397 | 87,508 |
| DeepSeek-V4.1-Flash-1214 | 58,942 | 94,577 |
| Mistral-Medium-3.5-128B | 59,822 | 96,205 |
| Mistral-Large-4-1T-A52B | 53,308 | 85,161 |
| tiktoken `o200k_base` | 55,073 | 88,299 |

The Qwen 3.5 count for 74 operations confirms the benchmark specification's figure of roughly 54,400. The exact
models are chosen at gate G2, so measure again then. `o200k_base` is only a guide for GPT until its
tokenizer is confirmed. Claude has no public tokenizer, so its count has to come from Anthropic.
The Mistral counts use `tokenizer.json`, not the `tekken.json` that Mistral also publishes.

## Source commits

The schema was exported from InvenTree commit `819051f`. The fixture is built from `0c74e31`, the
commit behind the demo dataset. `0c74e31` is the last commit of the pull request that was merged as
`819051f`. Their backend files differ only in migration checks and the related tests. No API,
serializer, model or migration file differs. Gate G1 still has to compare the live server's schema
with this one.
