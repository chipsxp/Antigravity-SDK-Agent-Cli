import asyncio
import sys
from typing import Optional

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

from google.adk.runners import InMemoryRunner
from .agent import app as researcher_app

# Create the MCP Server (compatible with both mcp 2.x MCPServer and mcp 1.x FastMCP)
mcp = FastMCP("AI_Researcher_Deep_Agent")


@mcp.tool()
async def ask_researcher(query: str) -> str:
    """
    Ask the AI Document Library Researcher a question about a framework or coding scenario.
    The researcher will query its local Graphiti knowledge graph and episodic memory to provide a detailed, validated solution.
    """
    print(f"[MCP Server] Received query for AI Researcher: {query}", file=sys.stderr, flush=True)

    try:
        # Run the ADK Agent via InMemoryRunner's run_debug helper
        runner = InMemoryRunner(app=researcher_app)
        response_text = ""

        events = await runner.run_debug(query, quiet=True)
        for event in events:
            if getattr(event, "content", None):
                if hasattr(event.content, "parts") and event.content.parts:
                    for part in event.content.parts:
                        if hasattr(part, "text") and part.text:
                            response_text += part.text
                else:
                    response_text += str(event.content)

        return response_text.strip()
    except Exception as e:
        return f"The AI Researcher encountered an error processing your query: {e}"


@mcp.tool()
async def trigger_ingestion(folder: Optional[str] = None) -> str:
    """
    Triggers the AI Researcher to append markdown/text documents from the data directory
    (or a specific subfolder inside data/) into its Graphiti knowledge graph.
    """
    print(f"[MCP Server] Triggering additive document ingestion pipeline (folder={folder})...", file=sys.stderr, flush=True)
    try:
        from .ingestion import IngestionPipeline, get_library_path

        cli_args = [folder] if folder else []
        data_dir = get_library_path(cli_args)
        pipeline = IngestionPipeline(data_dir=data_dir)
        chunks = await pipeline.process_all()

        return f"Successfully ensured {len(chunks)} chunks from {data_dir} are in the Graphiti knowledge graph."
    except Exception as e:
        return f"Failed to ingest documents: {e}"


if __name__ == "__main__":
    mcp.run()
