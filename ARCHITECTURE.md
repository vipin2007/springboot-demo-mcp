# springboot-demo-mcp — High-Level Overview

springboot-demo-mcp is a Python Model Context Protocol (MCP) server built with FastMCP. It acts as a safe, structured bridge between AI agents/clients and the deployed springboot-demo-api REST service on Render.

## How It Works

1. **AI Client Connects** via stdio (local CLI / desktop MCP clients) or streamable-http (Render deployment).
2. **Tool Discovery:** Exposes 5 MCP tools (check_health, greet, list_items, create_item, delete_item).
3. **Request Forwarding:** Translates tool calls into async HTTP requests to DEMO_API_URL (https://springboot-demo-api.onrender.com) using httpx.
4. **Safety Gates:** Mutating tools (create_item, delete_item) are blocked until confirm_write=True or confirm_delete=True is explicitly passed.
5. **Health Monitoring:** Standalone /health route lets Render monitor the server without waking upstream.

## Request Flow

    [AI Agent / MCP Client]
            |  (stdio locally OR streamable-http on Render)
            v
    [springboot-demo-mcp (FastMCP)]
            |-- GET /health (local readiness probe)
            |-- Tool handlers --> _request() [httpx + retries + 60s timeout]
            v
    [springboot-demo-api (Render)]

## Available Tools

| Tool | Upstream Endpoint | Human Gate | Purpose |
| :--- | :--- | :--- | :--- |
| check_health | GET /health | No | Checks if Spring Boot API is UP |
| greet | GET /api/greet?name=... | No | Returns a greeting |
| list_items | GET /api/items | No | Lists in-memory items |
| create_item | POST /api/items | Yes (confirm_write=True) | Creates a new item |
| delete_item | DELETE /api/items/{id} | Yes (confirm_delete=True) | Deletes an item by ID |
