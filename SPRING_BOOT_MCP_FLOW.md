# Spring Boot vs. MCP Execution Flow

This document explains how `springboot-demo-mcp` works using a 1-to-1 comparison with standard Spring Boot architecture.

## 1. Spring Boot to MCP Mapping

| Spring Boot Concept | Equivalent in `springboot-demo-mcp` |
| :--- | :--- |
| **`@SpringBootApplication` `main()`** | `gemini_mcp_client.py` -> `if __name__ == "__main__": main()` *(local CLI entry point)* |
| **`application.yml` / env vars** | `os.getenv("GEMINI_API_KEY")`, `DEFAULT_MODEL`, `DEFAULT_API_URL` (`DEMO_API_URL`) |
| **Auto-Config / `@Bean` setup** | `StdioServerParameters(...)`, `genai.Client(...)`, `GenerateContentConfig(...)` |
| **Component Scan (`@RestController`)** | `@mcp.tool()` decorators in `server.py` (auto-discovered via `mcp_session.list_tools()`) |
| **`DispatcherServlet` (Routing)** | `mcp_session.call_tool(name, args)` routes calls to the matching `@mcp.tool()` function |
| **Security Filter / Interceptor** | `prompt_human_approval_gate()` in `gemini_mcp_client.py` + `confirm_write` / `confirm_delete` flags in `server.py` |
| **Service / `RestClient` Layer** | `_request()` helper in `server.py` using `httpx` (retries + 60s timeout for cold starts) |
| **Database / Upstream System** | Hosted Spring Boot API (`https://springboot-demo-api.onrender.com`) |

## 2. Step-by-Step Lifecycle (Back and Forth)

1. **Entry Point (`gemini_mcp_client.py` -> `main()`)**
   - Python executes `if __name__ == "__main__": main()` (the Python equivalent of Java's `public static void main`).
   - Parses CLI arguments (`prompt`, `--server`, `--model`, `--api-url`, `--auto-approve-mutations`) and runs `asyncio.run(run_agent(...))`.

2. **Config & Bootstrap (`run_agent()`)**
   - Loads `GEMINI_API_KEY` and injects `DEMO_API_URL` into the environment.
   - Spawns `server.py` as a local subprocess over `stdio` via `StdioServerParameters` + `stdio_client(...)`.
   - *(On Render, `gemini_mcp_client.py` is not used—Render invokes `server.py` directly using `streamable-http`.)*

3. **Component Scan & Handshake (`mcp_session.list_tools()`)**
   - `await mcp_session.initialize()` completes the MCP handshake.
   - `await mcp_session.list_tools()` sends a JSON-RPC `tools/list` request to discover all `@mcp.tool()` functions (`check_health`, `greet`, `list_items`, `create_item`, `delete_item`).
   - `build_gemini_function_declarations(...)` converts those schemas into Gemini `FunctionDeclaration` objects.

4. **The Request Loop (`DispatcherServlet` + Filter Chain)**
   - **AI decision:** Sends `conversation_history` and tool declarations to Gemini (`generate_content`).
   - **Exit:** If Gemini returns plain text (no `function_call`), the loop ends and prints the answer.
   - **Human Gate (Security Filter):** For `create_item` or `delete_item`, `prompt_human_approval_gate(...)` asks `[y/N]` in the CLI unless `--auto-approve-mutations` is set.
   - **Dispatch:** Calls `await mcp_session.call_tool(function_call.name, arguments=tool_arguments)` to invoke the handler in `server.py`.

5. **Service Layer & Upstream Call (`server.py` -> `_request()`)**
   - `_request()` sends an async HTTP request via `httpx` to `springboot-demo-api`.
   - Spring Boot processes the request through its own `DispatcherServlet` -> Controller -> Service flow and returns JSON.

6. **Response Back to the User**
   - `server.py` returns the JSON result over `stdio` (or `streamable-http`).
   - `parse_mcp_tool_result(...)` parses it and appends it to `conversation_history`.
   - Gemini reads the tool result on the next turn and returns the final human-readable answer.
