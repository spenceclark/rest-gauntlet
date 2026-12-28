import { DynamicWorkerExecutor } from "@cloudflare/codemode";
import { openApiMcpServer, type RequestOptions } from "@cloudflare/codemode/mcp";
import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";

interface Env {
  LOADER: WorkerLoader;
  /** Reaches the run's API gateway, and nothing else. */
  GATEWAY: Fetcher;
  /** Shared by this run's Worker and gateway. Sandboxed code cannot see it. */
  RUN_TOKEN: string;
}

// The only text here that the model sees. The rest is Cloudflare's own.
const DESCRIPTION = `codemode.request() resolves to { status, body }, where status is the HTTP status code. \
body is the parsed JSON. If the response was too long, truncated is true and body has only part of \
it, with a response_incomplete message that says what is missing. Only GET requests are allowed.`;

interface ApiResult {
  status: number;
  body: unknown;
  truncated?: true;
}

// The client's first request finishes before it sends another, so none waits on another's fetch.
let spec: Promise<Record<string, unknown>> | undefined;

function callGateway(env: Env, path: string, payload?: unknown): Promise<Response> {
  return env.GATEWAY.fetch(`http://gateway${path}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.RUN_TOKEN}` },
    body: JSON.stringify(payload ?? null),
  });
}

/** Tells the model, because a script can read a shortened response without noticing. */
async function addNotice(response: Response, shortened: number): Promise<Response> {
  const message = await response.json<{ result?: { content?: unknown[] } }>();
  message.result?.content?.push({
    type: "text",
    text: `Incomplete data: ${shortened} of the API responses this script read were too long, so \
items are missing from them. Each has a response_incomplete message in its body that says what is \
missing. To get the rest, make smaller requests: fewer items at a time, or a narrower selection.`,
  });
  return Response.json(message, { status: response.status });
}

async function request(env: Env, { method, path, query }: RequestOptions): Promise<ApiResult> {
  const response = await callGateway(env, "/request", { method, path, query });
  if (!response.ok) throw new Error(await response.text());
  const result = await response.json<ApiResult & { body: string }>();
  try {
    return { ...result, body: JSON.parse(result.body) };
  } catch {
    return result;
  }
}

export default {
  async fetch(incoming: Request, env: Env): Promise<Response> {
    if (incoming.headers.get("Authorization") !== `Bearer ${env.RUN_TOKEN}`) {
      return new Response("wrong run", { status: 401 });
    }
    spec ??= callGateway(env, "/spec").then((response) => response.json());
    let shortened = 0;
    const server = openApiMcpServer({
      spec: await spec,
      // Network access from generated code is off by default. Stated here because it matters.
      executor: new DynamicWorkerExecutor({ loader: env.LOADER, globalOutbound: null }),
      request: async (options) => {
        const result = await request(env, options);
        if (result.truncated) shortened += 1;
        return result;
      },
      description: DESCRIPTION,
    });
    // Without a session ID the transport is stateless, so each request gets a new server.
    const transport = new WebStandardStreamableHTTPServerTransport({ enableJsonResponse: true });
    await server.connect(transport);
    const response = await transport.handleRequest(incoming);
    return shortened ? addNotice(response, shortened) : response;
  },
} satisfies ExportedHandler<Env>;
