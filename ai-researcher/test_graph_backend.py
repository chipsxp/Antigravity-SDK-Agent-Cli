import os
import sys
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

backend = os.environ.get("GRAPH_BACKEND", "falkordb").strip().lower()

print(f"=== Testing Graph Backend: {backend.upper()} ===")

if backend == "falkordb":
    host = os.environ.get("FALKORDB_HOST", "localhost")
    port = int(os.environ.get("FALKORDB_PORT", "6379"))
    password = os.environ.get("FALKORDB_PASSWORD") or None
    print(f"Connecting to FalkorDB at {host}:{port}...")
    try:
        import redis
        r = redis.Redis(host=host, port=port, password=password, socket_timeout=3)
        res = r.ping()
        print(f"Success! FalkorDB replied: {res}")
        try:
            from falkordb import FalkorDB
            fdb = FalkorDB(host=host, port=port, password=password)
            graph = fdb.select_graph("test_graph")
            graph.query("RETURN 1")
            print("Graph query executed successfully on FalkorDB!")
        except Exception as q_err:
            print(f"Note: basic ping succeeded; graph query notice: {q_err}")
    except Exception as e:
        print(f"Connection failed to FalkorDB: {e}")
        print("Make sure the container is running: `docker compose up -d falkordb`")
elif backend == "neo4j":
    uri = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
    user = os.environ.get("NEO4J_USERNAME", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "")
    print(f"Connecting to Neo4j at {uri} as user {user}...")
    try:
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(uri, auth=(user, password))
        driver.verify_connectivity()
        print("Success! Neo4j connection verified.")
        driver.close()
    except Exception as e:
        print(f"Connection failed to Neo4j: {e}")
        print("Make sure Neo4j is running: `docker compose --profile neo4j up -d neo4j`")
else:
    print(f"Unknown GRAPH_BACKEND: {backend}")
