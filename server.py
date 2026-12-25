import os
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

# Upstream Spring Boot REST API base URL (strips trailing slash to avoid double-slashes in paths)
BASE_URL = os.getenv("DEMO_API_URL", "https://springboot-demo-api.onrender.com").rstrip("/")

# Generous read timeout (60s) accounts for Render free-tier cold starts on the Spring Boot service
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=15.0, pool=10.0)

# Bind to 0.0.0.0 by default so container platforms like Render can route external traffic in
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

# Configure allowed hosts so Render's *.onrender.com Host header passes DNS rebinding protection.
# Falls back to disabling protection locally when RENDER_EXTERNAL_HOSTNAME is not set.
_render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    _transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", _render_host, f"{_render_host}:*"],
    )
else:
    _transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=False,
    )

# Initialize FastMCP server:
# - stateless_http=True: avoids storing session state in memory across HTTP requests (better for Render/scaling)
# - json_response=True: returns standard JSON responses instead of SSE streams where possible
mcp = FastMCP(
    "springboot-demo-api",
    host=HOST,
    port=PORT,
    stateless_http=True,
    json_response=True,
    transport_security=_transport_security,
)


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Request) -> JSONResponse:
    """Lightweight health check endpoint for Render's uptime probes (does not wake/call upstream)."""
    return JSONResponse(
        {
            "status": "ok",
            "service": "springboot-demo-mcp",
            "upstream": BASE_URL,
        }
    )


async def _request(
    method: str,
    path: str,
    json_body: dict | None = None,
    params: dict | None = None,
):
    """Shared async HTTP helper for calling the upstream Spring Boot API.

    Uses retries=2 to tolerate transient network drops or brief wake-up hiccups.
    """
    transport = httpx.AsyncHTTPTransport(retries=2)
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=TIMEOUT, transport=transport) as client:
        resp = await client.request(method, path, json=json_body, params=params)
        resp.raise_for_status()
        # Handle 204 No Content or empty bodies (e.g., DELETE responses) cleanly
        if resp.status_code == 204 or not resp.content:
            return {"status": resp.status_code}
        return resp.json()


@mcp.tool()
async def check_health() -> dict:
    """Check if the deployed Spring Boot service on Render is UP."""
    return await _request("GET", "/health")


@mcp.tool()
async def greet(name: str = "Vipin") -> dict:
    """Call /api/greet with a target name."""
    return await _request("GET", "/api/greet", params={"name": name})


@mcp.tool()
async def list_items() -> list:
    """List current in-memory items from /api/items."""
    return await _request("GET", "/api/items")


@mcp.tool()
async def create_item(name: str, status: str = "new", confirm_write: bool = False) -> dict:
    """Create an item in /api/items. Requires confirm_write=True (human-in-the-loop safety gate)."""
    # Prevents LLMs from mutating state autonomously without explicit user confirmation
    if not confirm_write:
        return {"blocked": True, "reason": "Set confirm_write=True after human review."}
    return await _request("POST", "/api/items", json_body={"name": name, "status": status})


@mcp.tool()
async def delete_item(item_id: int, confirm_delete: bool = False) -> dict:
    """Delete an item by ID. Requires confirm_delete=True (human-in-the-loop safety gate)."""
    # Prevents LLMs from deleting records autonomously without explicit user confirmation
    if not confirm_delete:
        return {"blocked": True, "reason": "Set confirm_delete=True after human review."}
    return await _request("DELETE", f"/api/items/{item_id}")


if __name__ == "__main__":
    # Auto-select Streamable HTTP when deployed on Render (or when PORT is explicitly set);
    # default to stdio for local CLI / desktop MCP clients.
    default_transport = "streamable-http" if (os.getenv("RENDER") or os.getenv("PORT")) else "stdio"
    transport = os.getenv("MCP_TRANSPORT", default_transport)
    mcp.run(transport=transport)
