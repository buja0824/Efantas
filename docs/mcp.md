[English](mcp.md) | [한국어](mcp.ko.md) | [日本語](mcp.ja.md)

# Connect an external LLM through MCP

Efantas exposes a stdio MCP server. It calls the same analysis service and run records as the desktop app.

## Client configuration

Use Python from the server dependency environment. Replace example paths with absolute paths on the machine starting the MCP process.

```json
{
  "mcpServers": {
    "efantas": {
      "command": "/path/to/server-venv/bin/python",
      "args": ["/path/to/efantas/deploy/pc_tools/mcp_server.py"],
      "env": {
        "EFANTAS_OPS_URL": "http://127.0.0.1:8790",
        "EFANTAS_MCP_WRITE": "off"
      }
    }
  }
}
```

## Choose permissions deliberately

| Policy | Meaning |
|---|---|
| `off` | Start with read-only access; analysis/write tools are denied. |
| `confirm` | Default. Legacy device changes use confirmation tickets; common analysis tools can execute without those tickets. |
| `on` | Inspect the tool's actual effect before enabling writes. |

Also enable appropriate user confirmation in the MCP client. MCP policy is not authentication for the entire HTTP server. Keep the server on a trusted connection.

## Task flow

`task_capabilities` → `register_image` / `register_video` → `interpret_request` / `submit_task` → `make_plan` → user confirmation → `start_run` → `get_run` / `get_run_evidence`.

Registration paths must be readable by the **analysis server**, not merely by the LLM client PC. The desktop can upload selected inputs; video upload supports up to 512 MiB, with larger inputs registered by server path.

If preparation or required conditions are unsupported, keep the reported reason. Do not turn unknown or partial evidence into a confirmed answer. Cancel through `cancel_run` and distinguish requested `cancelling` from confirmed `cancelled`.


[Documentation](README.md) | [Project home](../README.md)
