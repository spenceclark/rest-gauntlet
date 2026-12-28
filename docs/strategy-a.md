# Strategy A

`FullSpecStrategy`, in `src/rest_gauntlet/strategies/full_spec.py`. The instructions are two
sentences followed by the reduced specification, byte for byte. The only tool is the shared
`api_get`.

The first sentence, "Answer the question using the API.", is meant to be the same in every
strategy. The instructions say nothing about how the API departs from its document. Those facts
belong to strategies C and D.

## Paid check

`scripts/paid_check.py` runs one smoke question through the real run loop, gateway and fixture, with
a low-cost model on OpenRouter and a spend ceiling. It takes any strategy class that
needs no constructor arguments:

```
uv run python scripts/paid_check.py rest_gauntlet.strategies.full_spec:FullSpecStrategy
```

Result on 28 December 2026, on the original 74 operations, with `deepseek/deepseek-v4.1-flash-1214` pinned to `deepinfra/fp8`:

| Check | Result |
|---|---|
| Question | `smoke-ipn`, one attempt |
| Grade | Correct |
| API requests | 1, `/api/part/73/` |
| Model requests | 2 |
| First request | 59,527 input tokens, none cached |
| Second request | 60,013 input tokens, 59,520 of them read from cache |
| Cost reported by OpenRouter | $0.0061 in total |

This shows that the parts work together. One easy question says nothing about accuracy.
