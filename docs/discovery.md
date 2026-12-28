# Discovery for strategies B, C and D

Phase 6B, in `src/rest_gauntlet/strategies/`. The model gets no API documentation up front. It
looks things up with four tools, then sends requests with the shared `api_get`.

| Tool | Returns |
|---|---|
| `list_resources` | 38 resources, each with its operation IDs |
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

An unknown name is a tool error the model can recover from. It counts towards the 40 tool calls.

## How C and D use it

```python
DiscoveryStrategy()  # B
DiscoveryStrategy(StrategyId.C, guidance=skill_text)  # C
DiscoveryStrategy(StrategyId.D, lookup_document=enriched_document)  # D
```

- C's guidance follows B's instructions in the stable prompt prefix.
- D's document is read by `get_operation` and `get_schema` only. Resources and search always use the
  original specification, so rankings and search results are the same in B, C and D.
- D's annotations must keep D's lookups within the response cap too.

## Paid check

On 28 December 2026, `scripts/paid_check.py` ran one smoke question with DeepSeek V4.1 Flash through
OpenRouter. The model searched, listed resources, read one operation and made one API request. The
answer graded correct. It took 4 model requests and cost $0.00053, as reported by OpenRouter.
