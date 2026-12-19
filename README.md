# springboot-demo-mcp

Standalone Model Context Protocol (MCP) server wrapping `https://springboot-demo-api.onrender.com` with read tools exposed by default and write/delete tools gated behind explicit confirmation flags, plus a Gemini API-key runner (`gemini_mcp_client.py`).

## Setup

```powershell
git clone https://github.com/vipin2007/springboot-demo-mcp.git
cd springboot-demo-mcp
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[gemini]"
```

## Run With Your Gemini API Key

Set `GEMINI_API_KEY` in your local environment (never commit it):

```powershell
$env:GEMINI_API_KEY = "AIza..."
$env:DEMO_API_URL = "https://springboot-demo-api.onrender.com"
python gemini_mcp_client.py "Check health, greet Vipin, and list current items."
```

For mutations (`create_item` / `delete_item`), the runner prompts for `[y/N]` approval in the terminal before executing unless `--auto-approve-mutations` is passed.

## Optional: Register With Claude Code

```powershell
claude mcp add springboot-demo --env DEMO_API_URL=https://springboot-demo-api.onrender.com -- C:\path\to\springboot-demo-mcp\.venv\Scripts\python.exe C:\path\to\springboot-demo-mcp\server.py
```

## Exposed MCP Tools

- `check_health` — `GET /health`
- `greet` — `GET /api/greet?name=...`
- `list_items` — `GET /api/items`
- `create_item` — `POST /api/items` (requires `confirm_write=True` + CLI gate)
- `delete_item` — `DELETE /api/items/{item_id}` (requires `confirm_delete=True` + CLI gate)

## Notes

- Free-tier Render instances spin down after idle periods; `httpx` is configured with a 60s read timeout and retry transport for cold starts.
- `DemoController` stores items in memory (`ConcurrentHashMap`), so mutations are ephemeral.
