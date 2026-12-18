import asyncio
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT_DIR = str(Path(__file__).resolve().parent)


async def run_mcp_test():
    print("Starting MCP Client Test...")

    server_params = StdioServerParameters(
        command="uv",
        args=[
            "--directory",
            PROJECT_DIR,
            "run",
            "--env-file",
            ".env",
            "python",
            "-m",
            "app.mcp_server",
        ],
        env=None,
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("Connected to AI Researcher MCP Server!")

            tools = await session.list_tools()
            print("\nAvailable Tools:")
            for tool in tools.tools:
                print(f"- {tool.name}: {tool.description.strip().splitlines()[0]}")

            print("\nTesting list_domains tool...")
            dom_res = await session.call_tool("list_domains", arguments={})
            for item in dom_res.content:
                print(getattr(item, "text", str(item)))

            print("\nTesting ask_researcher tool (domain='web-cms')...")
            res = await session.call_tool(
                "ask_researcher",
                arguments={
                    "domain": "web-cms",
                    "query": "What manuals have you ingested in web-cms so far?",
                },
            )
            for item in res.content:
                print(getattr(item, "text", str(item)))


if __name__ == "__main__":
    asyncio.run(run_mcp_test())
