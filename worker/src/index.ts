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
body is the parsed JSON. If the response was cut at the size limit, truncated is true and body is \
the text that was kept. Only GET requests are allowed.`;

// The client's first request finishes before it sends another, so none waits on another's fetch.
let spec: Promise<Record<string, unknown>> | undefined;

function callGateway(env: Env, path: string, payload?: unknown): Promise<Response> {
  return env.GATEWAY.fetch(`http://gateway${path}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.RUN_TOKEN}` },
    body: JSON.stringify(payload ?? null),
  });
}

async function request(env: Env, { method, path, query }: RequestOptions): Promise<unknown> {
  const response = await callGateway(env, "/request", { method, path, query });
  if (!response.ok) throw new Error(await response.text());
  const result = await response.json<{ status: number; body: string; truncated?: true }>();
  if (result.truncated) return result;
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
    const server = openApiMcpServer({
      spec: await spec,
      // Network access from generated code is off by default. Stated here because it matters.
      executor: new DynamicWorkerExecutor({ loader: env.LOADER, globalOutbound: null }),
      request: (options) => request(env, options),
      description: DESCRIPTION,
    });
    // Without a session ID the transport is stateless, so each request gets a new server.
    const transport = new WebStandardStreamableHTTPServerTransport({ enableJsonResponse: true });
    await server.connect(transport);
    return transport.handleRequest(incoming);
  },
} satisfies ExportedHandler<Env>;
