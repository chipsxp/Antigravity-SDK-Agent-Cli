# Ingestion Proof - 3-Interface Response Times & Accuracy

Query: How are custom middlewares, content-types, and REST API routes configured in Strapi?

| Interface | Latency (s) | Chars | Accuracy | Matched |
|---|---|---|---|---|
| Terminal CLI (InMemoryRunner) | 40.21 | 1790 | 100% | strapi,middleware,content,api,route,controller |
| MCP Server (stdio) | 46.93 | 1966 | 83% | strapi,middleware,content,api,route |
| ADK Web FastAPI (/run) | 21.89 | 1921 | 100% | strapi,middleware,content,api,route,controller |
