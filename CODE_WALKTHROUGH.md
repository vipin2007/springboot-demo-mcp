# Code Walkthrough: springboot-demo-mcp

End-to-end execution flow showing **which file and method runs first**, in order, and what each part does.

## A. Local CLI Execution Flow (gemini_mcp_client.py + server.py)

1. **gemini_mcp_client.py -> main()**
   - Parses CLI args (prompt, --server, --model, --api-url, --auto-approve-mutations).
   - Starts the async loop with asyncio.run(run_agent(...)).

2. **gemini_mcp_client.py -> run_agent()**
   - Reads GEMINI_API_KEY and builds StdioServerParameters to spawn server.py.
   - Opens a ClientSession over stdio via AsyncExitStack.

3. **server.py -> __main__**
   - Sees RENDER and PORT are unset, picks stdio transport.
   - Runs mcp.run(transport="stdio").

4. **Handshake & Tool Discovery**
   - run_agent() calls session.initialize() and session.list_tools().
   - Calls gemini_mcp_client.py -> build_gemini_function_declarations() to convert MCP tools to Gemini FunctionDeclaration schemas.

5. **Gemini Tool-Calling Loop**
   - Sends prompt + history to Gemini (generate_content).
   - If Gemini returns text (no tool calls), run_agent() returns it and exits.
   - For create_item or delete_item (unless --auto-approve-mutations is set):
     - gemini_mcp_client.py -> prompt_human_approval_gate() prompts [y/N] in the CLI.
     - If approved, injects confirm_write=True / confirm_delete=True.
   - Calls session.call_tool(call.name, arguments=args).

6. **server.py -> @mcp.tool() handler -> _request()**
   - Invokes check_health(), greet(), list_items(), create_item(), or delete_item().
   - _request() sends the async HTTP call via httpx (2 retries, 60s read timeout) to springboot-demo-api.

7. **gemini_mcp_client.py -> parse_mcp_tool_result()**
   - Extracts text from the MCP result, parses JSON if possible, wraps it in FunctionResponse, and sends it back to Gemini for the final answer.

## B. Remote Deployment Flow (Render)

1. **server.py -> __main__**
   - Sees RENDER or PORT is set, picks streamable-http transport.
   - Runs mcp.run(transport="streamable-http").
2. **Health Probes:** Render calls GET /health -> server.py -> health_check() (does not call upstream).
3. **Remote Tool Calls:** Any MCP client invokes a tool over HTTP -> matching @mcp.tool() -> _request() -> springboot-demo-api.

## C. server.py Section Summary

- **Config & Timeouts:** BASE_URL strips trailing /; TIMEOUT uses 60.0s read timeout for Render cold starts; HOST/PORT default to 0.0.0.0:8000.
- **Transport Security:** Enables DNS rebinding protection when RENDER_EXTERNAL_HOSTNAME is set; disables it locally.
- **FastMCP Setup:** stateless_http=True avoids in-memory session state; json_response=True returns plain JSON instead of SSE streams.
- **Custom /health Route:** Answers Render probes without waking the upstream Spring Boot API.
- **Shared HTTP Helper (_request):** Centralizes httpx calls with retries=2, raise_for_status(), and safe 204/empty body handling.
- **Safety Gates:** create_item and delete_item require explicit confirm_write=True / confirm_delete=True.
