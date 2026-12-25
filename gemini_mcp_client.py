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


def build_gemini_function_declarations(mcp_tools) -> list[types.FunctionDeclaration]:
    """Convert MCP tool definitions into Gemini FunctionDeclaration schemas."""
    function_declarations: list[types.FunctionDeclaration] = []
    for tool in mcp_tools:
        # Fallback to an empty object schema if a tool defines no input parameters
        input_schema = tool.inputSchema or {"type": "object", "properties": {}}
        function_declarations.append(
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description or "",
                parameters_json_schema=input_schema,
            )
        )
    return function_declarations


def parse_mcp_tool_result(tool_result) -> dict | list | str:
    """Extract text content from an MCP CallToolResult and parse it as JSON if possible."""
    text_items = [
        item.text
        for item in (tool_result.content or [])
        if getattr(item, "type", None) == "text" and getattr(item, "text", None) is not None
    ]
    combined_text = "\n".join(text_items)

    # Surface the error flag directly if no text content was returned
    if not combined_text:
        return {"isError": tool_result.isError}

    # Parse JSON so Gemini receives structured data; fallback to raw text
    try:
        parsed_output = json.loads(combined_text)
    except json.JSONDecodeError:
        parsed_output = combined_text

    if tool_result.isError:
        return {"error": parsed_output}
    return parsed_output


def prompt_human_approval_gate(tool_name: str, tool_arguments: dict) -> bool:
    """Prompt the user in the CLI before allowing a mutating tool call to execute."""
    print(f"\n[HUMAN GATE] Gemini requested mutation tool: {tool_name}")
    print(f"Arguments: {json.dumps(tool_arguments, indent=2)}")
    user_confirmation = input("Approve execution? [y/N]: ").strip().lower()
    return user_confirmation in {"y", "yes"}


async def run_agent(
    user_prompt: str,
    mcp_server_script_path: str,
    gemini_model_name: str,
    backend_api_base_url: str,
    auto_approve_mutations: bool = False,
    max_conversation_turns: int = 8,
) -> str:
    """Run the Gemini tool-calling loop against the local MCP server over stdio."""
    # 1. Validate that the Gemini API key is available before starting
    gemini_api_key = os.getenv("GEMINI_API_KEY")
    if not gemini_api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    # 2. Prepare parameters to spawn the local MCP server as a Python subprocess over stdio
    python_executable_path = sys.executable
    server_environment_variables = {**os.environ, "DEMO_API_URL": backend_api_base_url}
    mcp_server_parameters = StdioServerParameters(
        command=python_executable_path,
        args=[mcp_server_script_path],
        env=server_environment_variables,
    )
    gemini_client = genai.Client(api_key=gemini_api_key)

    # 3. Safely open and automatically close both the stdio streams and MCP session
    async with AsyncExitStack() as async_exit_stack:
        read_stream, write_stream = await async_exit_stack.enter_async_context(
            stdio_client(mcp_server_parameters)
        )
        mcp_session = await async_exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )

        # Complete the MCP handshake and discover all tools exposed by the server
        await mcp_session.initialize()
        tools_list_response = await mcp_session.list_tools()
        gemini_function_declarations = build_gemini_function_declarations(tools_list_response.tools)

        # 4. Configure Gemini with low temperature (for reliable tool selection), safety rules, and tools
        generation_config = types.GenerateContentConfig(
            temperature=0.2,
            system_instruction=(
                "You are an operations assistant connected to springboot-demo-api via MCP. "
                "Use read tools (check_health, greet, list_items) freely. "
                "For create_item or delete_item, only call them when the user explicitly asked "
                "to mutate state, and set confirm_write=True / confirm_delete=True only after "
                "confirming the payload."
            ),
            tools=[types.Tool(function_declarations=gemini_function_declarations)],
        )

        # Initialize the multi-turn conversation history with the user's prompt
        conversation_history: list[types.Content] = [
            types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])
        ]

        # 5. Agentic tool-calling loop: bounded by max_conversation_turns to prevent infinite loops
        for _turn_index in range(max_conversation_turns):
            model_response = await gemini_client.aio.models.generate_content(
                model=gemini_model_name,
                contents=conversation_history,
                config=generation_config,
            )

            # Safely extract the model's content from the first candidate
            first_candidate = model_response.candidates[0] if model_response.candidates else None
            model_message_content = first_candidate.content if first_candidate else None
            if model_message_content is None:
                return model_response.text or ""

            # Record the model's reply in history so it retains context on the next turn
            conversation_history.append(model_message_content)

            # Collect every tool call requested by Gemini in this turn
            requested_function_calls = [
                content_part.function_call
                for content_part in (model_message_content.parts or [])
                if getattr(content_part, "function_call", None) is not None
            ]

            # Exit condition: if Gemini didn't request any tools, return its final text answer
            if not requested_function_calls:
                return model_response.text or ""

            # 6. Execute each requested tool call and collect their responses
            tool_response_parts: list[types.Part] = []
            for function_call in requested_function_calls:
                tool_arguments = dict(function_call.args or {})

                # Human-in-the-loop safety gate: block state-changing tools unless approved
                is_mutation_tool = function_call.name in {"create_item", "delete_item"}
                if is_mutation_tool and not auto_approve_mutations:
                    is_approved_by_user = prompt_human_approval_gate(
                        function_call.name, tool_arguments
                    )
                    if not is_approved_by_user:
                        tool_response_parts.append(
                            types.Part.from_function_response(
                                name=function_call.name,
                                response={
                                    "result": {
                                        "blocked": True,
                                        "reason": "Denied by human operator.",
                                    }
                                },
                            )
                        )
                        continue

                # Force the server-side confirmation flag once approval is granted
                if function_call.name == "create_item":
                    tool_arguments["confirm_write"] = True
                elif function_call.name == "delete_item":
                    tool_arguments["confirm_delete"] = True

                # Forward the tool execution request to the MCP server and parse the output
                mcp_tool_result = await mcp_session.call_tool(
                    function_call.name,
                    arguments=tool_arguments,
                )
                tool_response_parts.append(
                    types.Part.from_function_response(
                        name=function_call.name,
                        response={"result": parse_mcp_tool_result(mcp_tool_result)},
                    )
                )

            # Append all tool results as a user turn so Gemini can reason over them next
            conversation_history.append(types.Content(role="user", parts=tool_response_parts))

        # 7. Fallback if the model keeps calling tools past the turn limit
        return "Stopped after reaching max tool-calling turns."


def main() -> None:
    """Parse CLI arguments and run the async Gemini + MCP agent loop."""
    argument_parser = argparse.ArgumentParser(
        description="Run Gemini tool-calling loop over springboot-demo-mcp"
    )
    argument_parser.add_argument("prompt", help="Task prompt for the agent")
    argument_parser.add_argument("--server", default="server.py", help="Path to MCP server script")
    argument_parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model name")
    argument_parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Target Spring Boot base URL")
    argument_parser.add_argument(
        "--auto-approve-mutations", action="store_true", help="Skip CLI confirmation"
    )
    parsed_args = argument_parser.parse_args()

    print(
        asyncio.run(
            run_agent(
                user_prompt=parsed_args.prompt,
                mcp_server_script_path=parsed_args.server,
                gemini_model_name=parsed_args.model,
                backend_api_base_url=parsed_args.api_url,
                auto_approve_mutations=parsed_args.auto_approve_mutations,
            )
        )
    )


if __name__ == "__main__":
    main()
