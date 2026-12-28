# How strategy F's Worker runs. One process serves one agent run.
# The two addresses are placeholders: src/rest_gauntlet/strategies/code_mode.py sets both.
using Workerd = import "/workerd/workerd.capnp";

const config :Workerd.Config = (
  services = [
    (name = "codemode", worker = .codemode),
    (name = "gateway", external = (address = "127.0.0.1:1", http = ())),
  ],
  sockets = [(name = "http", address = "127.0.0.1:0", http = (), service = "codemode")],
);

const codemode :Workerd.Worker = (
  modules = [(name = "index.js", esModule = embed "dist/index.js")],
  compatibilityDate = "2026-12-17",
  # The default is the public internet.
  globalOutbound = "gateway",
  bindings = [
    # 128 MB is Cloudflare's own limit for a Worker.
    (name = "LOADER", workerLoader = (limits = (memoryMb = 128))),
    (name = "GATEWAY", service = "gateway"),
    (name = "RUN_TOKEN", fromEnvironment = "RUN_TOKEN"),
  ],
);
