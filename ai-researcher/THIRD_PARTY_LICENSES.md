# Third-Party Software and Licenses

This repository's own source code is licensed under the **MIT License** (see [`LICENSE`](LICENSE)).

This project does **not** bundle or redistribute any database binaries or model weights.
The `docker-compose.yml` only references official public images, which are pulled by each user.
Review each license for your own use case. This file is informational, not legal advice.

| Component | Role | License | How it is used here |
|---|---|---|---|
| [Graphiti](https://github.com/getzep/graphiti) (`graphiti-core`) | Temporal knowledge graph framework | Apache-2.0 | Python dependency |
| [FalkorDB](https://github.com/FalkorDB/FalkorDB) | Default graph database | SSPLv1 (source-available, verified v1 Oct 16, 2018) | Run locally as an external Docker service. Not bundled or modified |
| [Neo4j Community Edition](https://neo4j.com/licensing/) | Optional fallback graph database | GPLv3 | Optional external Docker service (`--profile neo4j`). Not bundled |
| `neo4j` Python driver | Client library pulled in by `graphiti-core` | Apache-2.0 | Python dependency |
| [Ollama](https://github.com/ollama/ollama) / LM Studio | Local model serving | MIT / proprietary freeware | Run by the user, not bundled |
| Local model weights (`gemma4:12b`, `embeddinggemma-2:latest`) | Extraction and embeddings | Gemma Terms of Use | Downloaded by the user via Ollama |
| `BAAI/bge-reranker` | Graphiti cross-encoder reranker | MIT | Downloaded from Hugging Face on first run |

## Notes

- **FalkorDB (SSPLv1, verified):** Under SSPL Version 1 (October 16, 2018), Section 13 ("Offering the Program as a Service") applies only if you offer the functionality of FalkorDB or a modified version to third parties as a managed/hosted service. Running it locally via Docker and sharing this MIT-licensed repository publicly on GitHub free of charge does not trigger Section 13.
- **Do not use Neo4j Desktop** with this project. Databases created by Neo4j Desktop run Enterprise Edition
  under Neo4j's developer-only terms. Use the Community Edition image from `docker-compose.yml` instead.
- Do not commit `.env`, database volumes, or model files.
