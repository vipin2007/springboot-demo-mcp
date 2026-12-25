import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack

from google import genai
from google.genai import types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Default Gemini model and backend API URL (overridable via environment variables)
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
DEFAULT_API_URL = os.getenv("DEMO_API_URL", "https://springboot-demo-api.onrender.com")


def _build_declarations(tools) -> list[types.FunctionDeclaration]:
    """Convert MCP tool definitions into Gemini FunctionDeclaration schemas."""
    declarations: list[types.FunctionDeclaration] = []
    for tool in tools:
        # Fallback to an empty object schema if a tool defines no input parameters
        schema = tool.inputSchema or {"type": "object", "properties": {}}
        declarations.append(
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description or "",
                parameters_json_schema=schema,
            )
        )
    return declarations


def _parse_tool_result(result) -> dict | list | str:
    """Extract text content from an MCP CallToolResult and parse it as JSON if possible."""
    texts = [
        item.text
        for item in (result.content or [])
        if getattr(item, "type", None) == "text" and getattr(item, "text", None) is not None
    ]
    joined = "\n".join(texts)

    # Surface the error flag directly if no text content was returned
    if not joined:
        return {"isError": result.isError}

    # Parse JSON so Gemini receives structured data; fallback to raw text
    try:
        parsed = json.loads(joined)
    except json.JSONDecodeError:
        parsed = joined

    if result.isError:
        return {"error": parsed}
    return parsed


def _prompt_human_gate(tool_name: str, args: dict) -> bool:
    """Prompt the user in the CLI before allowing a mutating tool call to execute."""
    print(f"\n[HUMAN GATE] Gemini requested mutation tool: {tool_name}")
    print(f"Arguments: {json.dumps(args, indent=2)}")
    answer = input("Approve execution? [y/N]: ").strip().lower()
    return answer in {"y", "yes"}


async def run_agent(
    prompt: str,
    server_script: str,
    model: str,
    api_url: str,
    auto_approve_mutations: bool = False,
    max_turns: int = 8,
) -> str:
    """Run the Gemini tool-calling loop against the local MCP server over stdio."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    python_exe = sys.executable
    env = {**os.environ, "DEMO_API_URL": api_url}
    server_params = StdioServerParameters(command=python_exe, args=[server_script], env=env)
    genai_client = genai.Client(api_key=api_key)

    async with AsyncExitStack() as stack:
        read_stream, write_stream = await stack.enter_async_context(stdio_client(server_params))
        session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
        await session.initialize()
        tools_resp = await session.list_tools()
        declarations = _build_declarations(tools_resp.tools)
        config = types.GenerateContentConfig(
            temperature=0.2,
            system_instruction=(
                "You are an operations assistant connected to springboot-demo-api via MCP. "
                "Use read tools (check_health, greet, list_items) freely. "
                "For create_item or delete_item, only call them when the user explicitly asked "
                "to mutate state, and set confirm_write=True / confirm_delete=True only after "
                "confirming the payload."
            ),
            tools=[types.Tool(function_declarations=declarations)],
        )
        contents: list[types.Content] = [
            types.Content(role="user", parts=[types.Part.from_text(text=prompt)])
        ]
        for _ in range(max_turns):
            response = await genai_client.aio.models.generate_content(
                model=model, contents=contents, config=config
            )
            candidate = response.candidates[0] if response.candidates else None
            model_content = candidate.content if candidate else None
            if model_content is None:
                return response.text or ""
            contents.append(model_content)
            function_calls = [
                part.function_call
                for part in (model_content.parts or [])
                if getattr(part, "function_call", None) is not None
            ]
            if not function_calls:
                return response.text or ""
            response_parts: list[types.Part] = []
            for call in function_calls:
                args = dict(call.args or {})
                if call.name in {"create_item", "delete_item"} and not auto_approve_mutations:
                    if not _prompt_human_gate(call.name, args):
                        response_parts.append(types.Part.from_function_response(
                            name=call.name, response={"result": {"blocked": True, "reason": "Denied by human operator."}}
                        ))
                        continue
                if call.name == "create_item":
                    args["confirm_write"] = True
                elif call.name == "delete_item":
                    args["confirm_delete"] = True
                tool_result = await session.call_tool(call.name, arguments=args)
                response_parts.append(types.Part.from_function_response(
                    name=call.name, response={"result": _parse_tool_result(tool_result)}
                ))
            contents.append(types.Content(role="user", parts=response_parts))
    return "Stopped after reaching max tool-calling turns."


def main() -> None:
    """Parse CLI arguments and run the async Gemini + MCP agent loop."""
    parser = argparse.ArgumentParser(description="Run Gemini tool-calling loop over springboot-demo-mcp")
    parser.add_argument("prompt", help="Task prompt for the agent")
    parser.add_argument("--server", default="server.py", help="Path to MCP server script")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model name")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Target Spring Boot base URL")
    parser.add_argument("--auto-approve-mutations", action="store_true", help="Skip CLI confirmation")
    args = parser.parse_args()
    print(asyncio.run(run_agent(args.prompt, args.server, args.model, args.api_url, args.auto_approve_mutations)))


if __name__ == "__main__":
    main()
