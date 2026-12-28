# Postman AI Readiness

Phase 11, run on 28 December 2026 with Postman CLI 1.104.0. The full reports are
[original.json](ai-readiness/original.json) and [enriched.json](ai-readiness/enriched.json).

| | Original reduced spec | Strategy D's enriched spec |
|---|---|---|
| Readiness | 55/100, Good | 55/100, Good |
| Confidence | medium | medium |
| Complexity | 4.5/10, Moderate | 4.5/10, Moderate |
| Documentation coverage | 0.917, high | 0.917, high |
| Signals it could not measure | response size, rate limiting | response size, rate limiting |
| SHA-256 of the file scored | `ed5f44e09f2f17b2…` | `ee848f8b82cd3fa9…` |

The two reports are identical apart from the file name.

## What this shows

D's annotations are `x-note` and `x-semantic-type`, which are extensions. Adding all 175 changed
none of the tool's signals, so this score cannot tell the two specs apart. It says nothing about whether
the annotations help an agent. The benchmark tests that.

Strategy C is not scored, because its skill is not part of the spec. Two specs cannot show whether the
score is related to accuracy, and here the scores do not differ.

## Recommendations it gave

The same eight for both specs:

- Document how to get credentials.
- Limit the agent to fewer endpoints, or split the spec.
- Flatten deeply nested response schemas.
- Reduce the number of parameters, or document each one.
- Document how to request the next page and when to stop.
- Explain cursor-style paging. This API uses offsets, so it does not apply.
- Add example responses, so their size can be measured.
- Add rate limit headers or `x-ratelimit-*` extensions.

The specs are not changed in response, because the benchmark compares strategies on this spec as it is.

## Run it again

```
uv run python scripts/export_specs.py runs/specs
postman spec ai-readiness runs/specs/original.json --output json
postman spec ai-readiness runs/specs/enriched.json --output json
```

These scores came from the official `@postman/pm-bin-linux-x64` npm package, in a container started
with `--network none`. The command worked there without an account or a sign-in, so nothing was
uploaded. With a network it may still report usage events, which was not checked.

The npm package `postman-cli` has an install script that adds a note to the global `CLAUDE.md` or
`AGENTS.md` on the computer. Install with `--ignore-scripts` to avoid that.
