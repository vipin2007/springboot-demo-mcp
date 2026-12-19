import os
import httpx
from mcp.server.fastmcp import FastMCP

BASE_URL = os.getenv("DEMO_API_URL", "https://springboot-demo-api.onrender.com").rstrip("/")
TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=15.0, pool=10.0)

mcp = FastMCP("springboot-demo-api")


async def _request(method: str, path: str, json_body: dict | None = None, params: dict | None = None):
    transport = httpx.AsyncHTTPTransport(retries=2)
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=TIMEOUT, transport=transport) as client:
        resp = await client.request(method, path, json=json_body, params=params)
        resp.raise_for_status()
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
    """Create an item in /api/items. Requires confirm_write=True (human gate)."""
    if not confirm_write:
        return {"blocked": True, "reason": "Set confirm_write=True after human review."}
    return await _request("POST", "/api/items", json_body={"name": name, "status": status})


@mcp.tool()
async def delete_item(item_id: int, confirm_delete: bool = False) -> dict:
    """Delete an item by ID. Requires confirm_delete=True (human gate)."""
    if not confirm_delete:
        return {"blocked": True, "reason": "Set confirm_delete=True after human review."}
    return await _request("DELETE", f"/api/items/{item_id}")


if __name__ == "__main__":
    mcp.run(transport="stdio")
