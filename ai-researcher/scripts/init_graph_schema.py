"""Create the Graphiti schema in a local graph database (FalkorDB or Neo4j).

Graphiti emits all necessary indices and constraints for the selected backend
idempotently, so this script is safe to run repeatedly.

Usage:
    uv run python scripts/init_graph_schema.py
"""
import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    __print(*args, **kwargs)

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from app.graph_store import get_store, GRAPH_BACKEND


def check_server():
    """Verify backend connectivity before building schema."""
    if GRAPH_BACKEND == "falkordb":
        host = os.environ.get("FALKORDB_HOST", "localhost")
        port = int(os.environ.get("FALKORDB_PORT", "6379"))
        password = os.environ.get("FALKORDB_PASSWORD") or None
        try:
            import redis
            r = redis.Redis(host=host, port=port, password=password, socket_timeout=3)
            r.ping()
            __print(f"FalkorDB reachable at {host}:{port} (PONG received).")
        except Exception as e:
            __print(f"Cannot reach FalkorDB at {host}:{port}: {type(e).__name__}: {e}")
            __print(
                "\nThe FalkorDB database is not running. Start it with:\n"
                "  docker compose up -d falkordb\n"
                "then re-run this script."
            )
            raise SystemExit(1)
    elif GRAPH_BACKEND == "neo4j":
        from neo4j import GraphDatabase
        uri = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
        user = os.environ.get("NEO4J_USERNAME", "neo4j")
        password = os.environ.get("NEO4J_PASSWORD", "")
        driver = GraphDatabase.driver(uri, auth=(user, password))
        try:
            server = driver.get_server_info()
            __print(f"Neo4j reachable at {uri} (protocol {server.protocol_version}).")
        except Exception as e:
            __print(f"Cannot reach Neo4j at {uri}: {type(e).__name__}: {e}")
            __print(
                "\nThe Neo4j database is not running. Start the Community Edition with:\n"
                "  docker compose --profile neo4j up -d neo4j\n"
                "then re-run this script."
            )
            raise SystemExit(1)
        finally:
            driver.close()
    else:
        __print(f"Unknown GRAPH_BACKEND={GRAPH_BACKEND!r}")
        raise SystemExit(1)


async def main():
    __print(f"Verifying graph backend ({GRAPH_BACKEND})...")
    check_server()

    __print(f"\nBuilding Graphiti schema on {GRAPH_BACKEND}...")
    store = get_store()
    await store.setup_schema()

    __print(f"\nSchema is ready on {store.describe()}. Ingestion and search can now write to the graph.")


if __name__ == "__main__":
    asyncio.run(main())
