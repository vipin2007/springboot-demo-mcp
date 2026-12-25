# Code Walkthrough: server.py

Section-by-section explanation of what server.py does and why.

## 1. Configuration & Timeouts
- BASE_URL reads DEMO_API_URL and strips trailing / to avoid malformed URLs.
- TIMEOUT uses a 60.0s read timeout to survive Render free-tier cold starts.
- HOST/PORT default to 0.0.0.0:8000 so containers accept external traffic.

## 2. Transport Security
- When RENDER_EXTERNAL_HOSTNAME is set, DNS rebinding protection is enabled and allowlists 127.0.0.1:*, localhost:*, and the Render host.
- Locally (when unset), protection is disabled for easier testing.

## 3. FastMCP Server Setup
- stateless_http=True: handles each HTTP request independently without in-memory session state.
- json_response=True: returns standard JSON responses instead of SSE streams where possible.

## 4. Custom /health Route
- @mcp.custom_route("/health", methods=["GET"]) answers Render health checks without calling or waking the upstream Spring Boot API.

## 5. Shared HTTP Helper (_request)
- Centralizes httpx calls with retries=2 for transient network hiccups.
- Calls resp.raise_for_status() so HTTP errors surface cleanly.
- Handles 204 No Content / empty bodies (e.g., DELETE) safely.

## 6. MCP Tools & Safety Gates
- Read tools (check_health, greet, list_items) forward directly to _request().
- Write tools (create_item, delete_item) require explicit confirm_write=True / confirm_delete=True after human review.

## 7. Transport Auto-Selection (__main__)
- Picks streamable-http when RENDER or PORT is set; otherwise defaults to stdio.
- Can be overridden anytime via MCP_TRANSPORT.
