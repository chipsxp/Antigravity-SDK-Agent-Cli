import asyncio
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT_DIR = str(Path(__file__).resolve().parent)

async def run_mcp_test():
    print("Starting MCP Client Test...")
    
    # Parameters to connect to your local MCP server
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
            "app.mcp_server"
        ],
        env=None
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("Connected to AI Researcher MCP Server!")
            
            # List available tools
            tools = await session.list_tools()
            print("\nAvailable Tools:")
            for tool in tools.tools:
                print(f"- {tool.name}: {tool.description}")

            # Test ask_researcher tool (uses local Ollama gemma4:12b + FalkorDB)
            print("\nTesting ask_researcher tool...")
            res = await session.call_tool(
                "ask_researcher",
                arguments={"query": "Which database does Graphiti use for storage?"},
            )
            print(f"Result: {res.content}")

if __name__ == "__main__":
    asyncio.run(run_mcp_test())
