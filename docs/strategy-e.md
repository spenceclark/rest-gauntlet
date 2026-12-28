# Strategy E

Phase 6E, in `src/rest_gauntlet/strategies/generated_tools.py`. FastMCP turns the reduced spec into
150 tools, one per operation. All of them are in every request, with none deferred. The instructions
are the shared sentence only.

```python
from rest_gauntlet.strategies.generated_tools import GeneratedTools
```

FastMCP runs in the same process. Its HTTP client sends through the gateway, so the shared scope,
limits, response cap and log apply. Each run gets a new server and connection, opened before the run's
own time starts.

## What the model sees

Names, descriptions and parameters are FastMCP's defaults. Descriptions often say little, because
FastMCP copies the spec's text, and some of that describes InvenTree's code. The tools do not include
the response schemas from the spec, which is Pydantic AI's default for MCP tools.

FastMCP cuts an operation ID at a double underscore, so `order_po__transitions_list` becomes a tool
called `order_po`. It is the only name affected. It is left that way, because renaming it would be tuning
the strategy by hand.

| Response | What the model gets |
|---|---|
| 2xx | The JSON body |
| Cut by the response cap | `status`, `body` as text, and `truncated: true`, as from the generic GET tool |
| 4xx or 5xx | A failed call with the status and up to 1,000 characters of the body |
| Denied, timed out or lost connection | A failed call with the gateway's message |
| A run limit is used up | Nothing. The run ends |

## Where it departs from the defaults

- **Output validation is off.** With it on, 37 of the original 74 tools failed against the fixture, mostly
  because decimals arrive as numbers where the spec says strings.
- **Client headers are not forwarded.** There is no outside MCP client.
- **Tool errors are reported as failed calls**, not as Pydantic AI retry prompts, which add "Fix the
  errors and try again". A 404 can be a correct finding.
- **Truncated bodies are wrapped** as in the table. FastMCP would otherwise return the cut JSON as
  base64.

FastMCP parses each JSON body and writes it out again, so a number could be spelled differently from
the API's own text. The generic GET tool passes the text through.

FastMCP drops arguments that a tool does not have, without telling the model. That is its default, and
InvenTree likewise ignores query parameters it does not know.

## Checks

```
uv run pytest tests/test_strategy_e.py                 # over the stub API
uv run pytest -m live tests/test_strategy_e_live.py    # every tool, against the fixture
```

The live check calls each tool once and compares its result with the API's own response. All
141 that have a record in the fixture match. The other nine are detail endpoints of empty lists.

A paid run on 28 December 2026, with the original 74 tools, used `scripts/paid_check.py` with DeepSeek V4.1 Flash. It answered the
`smoke-ipn` lookup correctly with one tool call, in two model requests, for $0.002. The first request
was 19,039 input tokens, nearly all of it the tools. The second read 19,072 tokens from cache.
