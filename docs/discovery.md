# Discovery for strategies B, C and D

Phase 6B, in `src/rest_gauntlet/strategies/`. The model gets no API documentation up front. It
looks things up with four tools, then sends requests with the shared `api_get`.

| Tool | Returns |
|---|---|
| `list_resources` | 79 resources, each with its operation IDs |
| `search_operations(query)` | Up to 10 operations, best first, and the number that matched |
| `get_operation(operation_id)` | The operation as an OpenAPI excerpt, with its response schema |
| `get_schema(name)` | One schema as an OpenAPI excerpt |

## Frozen choices

Changing any of these changes B, C and D, so `tests/test_discovery.py` pins them. The expected
rankings are in `tests/data/search-rankings.json`.

| Topic | Choice |
|---|---|
| Resource | A path up to its first parameter. `/api/part/` and `/api/part/{id}/` are one resource |
| Tokens | Split on punctuation, camelCase and digits, then lower case, singular, without stopwords |
| Searched fields and weights | Names 4, description 2, parameters 2, response fields 1 |
| Names | Operation ID, path, tag and the name of the response's row schema |
| Response fields | Name, title and description of each property of the row schema, one level deep |
| Ranking | BM25F with k1 = 1.2 and b = 0.75, the usual constants. A repeated query word counts once |
| Ties | Manifest order, after rounding scores to 9 decimals |
| A search result | Operation ID, path, row schema name and the first line of the description |
| Schemas in an excerpt | The response schema and, for a page, its row schema. Then any value lists (enums) those refer to directly |
| Other references | Left as `$ref`, for `get_schema` |

Search uses only what the specification says. It has no synonyms and no boosts for InvenTree's
vocabulary, because domain knowledge belongs to the fact register and reaches only C and D.

An excerpt is copied whole from the document, never edited or cut. The largest is `stock_list`, at
16,353 characters, so all fit within the shared response cap of 24,000. A test checks every operation
and schema.

An unknown name is a tool error the model can recover from. It counts towards the 60 tool calls.

## How C and D use it

`strategies/domain.py` builds both from the locked [fact register](facts.md):

| Strategy | Entry point | Difference from B |
|---|---|---|
| C | `skill_strategy()` | `SKILL.md`, 7,872 characters, follows B's instructions in the stable prompt prefix |
| D | `overlay_strategy()` | `get_operation` and `get_schema` read the specification with `overlay.yaml` applied |

- Both carry all 34 facts, and neither shows a fact ID. `fact-map.json` records which facts are behind
  the skill and each of the 175 overlay targets, and a test compares both lists with the register.
- An annotation is `x-note` for text and `x-semantic-type` for the kind of ID. Where several facts
  meet at one place, their notes are joined.
- The overlay is written to OpenAPI Overlay 1.0.0, but has not been tried with another tool. The code that applies it only adds `x-` keys to one named
  parameter or property, and stops if that place does not exist.
- Resources and search always use the original specification, so their results are the same in B, C and
  D. Tests check this, and that every annotation is visible in a lookup.
- The largest lookup in D is `stock_list`, at 19,182 characters, which is within the cap of 24,000.

The three files are in `src/rest_gauntlet/strategies/data/`. Rebuild them if the register changes:

```
uv run python -m rest_gauntlet.strategies.domain           # write
uv run python -m rest_gauntlet.strategies.domain --check   # compare only
```

## Paid checks

On 28 December 2026, `scripts/paid_check.py` ran these smoke questions with DeepSeek V4.1 Flash through
OpenRouter. All were graded correct. Costs are as reported by OpenRouter.

| Strategy | Question | Model requests | Cost |
|---|---|---:|---:|
| B | `smoke-ipn` | 4 | $0.00053 |
| C | `smoke-ipn` | 2 | $0.00036 |
| D | `smoke-ipn` | 3 | $0.00011 |
| D | `smoke-stock-items` | 4 | $0.00097 |

In D's first run the model never called a lookup, so it saw no annotation. The second run was added
because of that, and its `get_operation` result held 20 notes. These runs show that each strategy
works. One question each says nothing about which is better.
