import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import os
import json
import time
import asyncio
import datetime
from datetime import timezone
from pathlib import Path
from typing import List, Set

from dotenv import load_dotenv

# graphiti_core reads EMBEDDING_DIM and SEMAPHORE_LIMIT at import time, so the
# environment must be loaded before anything under graphiti_core is imported.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
os.environ.setdefault("SEMAPHORE_LIMIT", "2")

import openai
from graphiti_core import Graphiti
from graphiti_core.cross_encoder.bge_reranker_client import BGERerankerClient
from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.llm_client.config import LLMConfig, ModelSize
from graphiti_core.llm_client.errors import EmptyResponseError, RateLimitError
from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
from graphiti_core.nodes import EpisodeType

from .models import DocumentChunk

BASE_URL = os.environ.get("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
API_KEY = os.environ.get("LOCAL_LLM_API_KEY", "ollama")
LLM_MODEL = os.environ.get("LOCAL_LLM_MODEL", "gemma4:12b")
EMBEDDING_MODEL = os.environ.get("LOCAL_EMBEDDING_MODEL", "embeddinggemma-2:latest")
LLM_MAX_TOKENS = int(os.environ.get("LOCAL_LLM_MAX_TOKENS", "16384"))
EMBEDDING_DIM = int(os.environ.get("EMBEDDING_DIM", "768"))
SEMAPHORE_LIMIT = int(os.environ.get("SEMAPHORE_LIMIT", "2"))
REASONING_EFFORT = os.environ.get("LOCAL_LLM_REASONING_EFFORT", "none").strip()

# Graph database backend. Both run locally in Docker (see docker-compose.yml).
#   falkordb - default; Graphiti's reference backend (SSPLv1 engine, run as an external service)
#   neo4j    - fallback; point at Neo4j *Community* Edition (GPLv3), not Neo4j Desktop
GRAPH_BACKEND = os.environ.get("GRAPH_BACKEND", "falkordb").strip().lower()


class LocalOllamaClient(OpenAIGenericClient):
    """OpenAIGenericClient subclass that sets reasoning_effort='none' for local
    thinking models (such as gemma4:12b in Ollama) so structured JSON extraction
    does not stall inside long <thought> traces."""

    async def _generate_response(
        self,
        messages,
        response_model=None,
        max_tokens: int = LLM_MAX_TOKENS,
        model_size: ModelSize = ModelSize.medium,
        *,
        model: str | None = None,
    ):
        openai_messages = []
        for m in messages:
            m.content = self._clean_input(m.content)
            if m.role == "user":
                openai_messages.append({"role": "user", "content": m.content})
            elif m.role == "system":
                openai_messages.append({"role": "system", "content": m.content})
        try:
            create_kwargs = dict(
                model=model or self.model,
                messages=openai_messages,
                temperature=self.temperature,
                max_tokens=max_tokens,
                response_format=self._build_response_format(response_model),
            )
            if REASONING_EFFORT:
                create_kwargs["reasoning_effort"] = REASONING_EFFORT

            response = await self.client.chat.completions.create(**create_kwargs)
            result = response.choices[0].message.content or ""
            if not result:
                raise EmptyResponseError("LLM returned an empty response")
            return json.loads(self._strip_code_fences(result))
        except openai.RateLimitError as e:
            raise RateLimitError from e
        except Exception as e:
            print(f"Error in generating LLM response: {e}")
            raise


def build_driver():
    """Returns (graphiti graph driver, human-readable location) for GRAPH_BACKEND."""
    if GRAPH_BACKEND == "falkordb":
        from graphiti_core.driver.falkordb_driver import FalkorDriver

        host = os.environ.get("FALKORDB_HOST", "localhost")
        port = os.environ.get("FALKORDB_PORT", "6379")
        driver = FalkorDriver(
            host=host,
            port=port,
            username=os.environ.get("FALKORDB_USERNAME") or None,
            password=os.environ.get("FALKORDB_PASSWORD") or None,
        )
        return driver, f"falkordb://{host}:{port}"
    if GRAPH_BACKEND == "neo4j":
        from graphiti_core.driver.neo4j_driver import Neo4jDriver

        uri = os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687")
        driver = Neo4jDriver(
            uri=uri,
            user=os.environ.get("NEO4J_USERNAME", "neo4j"),
            password=os.environ.get("NEO4J_PASSWORD", ""),
        )
        return driver, uri
    raise ValueError(
        f"Unsupported GRAPH_BACKEND={GRAPH_BACKEND!r}; use 'falkordb' or 'neo4j'."
    )


class GraphitiStore:
    def __init__(self):
        self.client = None
        self.backend = GRAPH_BACKEND
        graph_driver, self.uri = build_driver()

        llm_config = LLMConfig(
            api_key=API_KEY,
            base_url=BASE_URL,
            model=LLM_MODEL,
            small_model=LLM_MODEL,
            temperature=0,
            max_tokens=LLM_MAX_TOKENS,
        )
        embedder = OpenAIEmbedder(
            config=OpenAIEmbedderConfig(
                api_key=API_KEY,
                base_url=BASE_URL,
                embedding_model=EMBEDDING_MODEL,
                embedding_dim=EMBEDDING_DIM,
            )
        )

        # Use LocalOllamaClient (OpenAIGenericClient + reasoning_effort='none')
        # so gemma4:12b outputs structured JSON directly without looping in <thought>.
        self.client = Graphiti(
            graph_driver=graph_driver,
            llm_client=LocalOllamaClient(
                config=llm_config,
                max_tokens=LLM_MAX_TOKENS,
            ),
            embedder=embedder,
            cross_encoder=BGERerankerClient(),
            max_coroutines=SEMAPHORE_LIMIT,
        )
        print(
            f"Graphiti configured: backend={self.backend} at {self.uri}; "
            f"local inference at {BASE_URL} ({LLM_MODEL}, client=LocalOllamaClient, "
            f"reasoning_effort={REASONING_EFFORT!r}, max_tokens={LLM_MAX_TOKENS}, "
            f"max_coroutines={SEMAPHORE_LIMIT})."
        )

    def describe(self) -> str:
        """Backend-neutral location string for logs."""
        return f"{self.backend} @ {self.uri}"

    async def search(self, query: str, num_results: int = 10):
        """Hybrid (semantic + BM25 + graph) search through Graphiti, backend-agnostic."""
        if not self.client:
            return []
        return await self.client.search(query, num_results=num_results)

    async def get_existing_episode_names(self) -> Set[str]:
        """Returns the set of Episode node names already present in the graph."""
        if not self.client:
            return set()
        try:
            records, _, _ = await self.client.driver.execute_query(
                "MATCH (e:Episodic) RETURN e.name AS name"
            )
            names = set()
            for r in records or []:
                if isinstance(r, dict) and r.get("name"):
                    names.add(str(r["name"]))
                elif hasattr(r, "get") and r.get("name"):
                    names.add(str(r.get("name")))
            return names
        except Exception as e:
            print(f"Warning: could not query existing episode names: {e}")
            return set()

    async def setup_schema(self):
        """Creates the 24 Graphiti indices and constraints (all idempotent)."""
        if not self.client:
            return
        await self.client.build_indices_and_constraints()
        print("Graphiti schema built.")

    async def store_chunks(self, chunks: List[DocumentChunk], skip_existing: bool = True):
        """Appends document chunks via Graphiti's episode tracking without resetting the DB."""
        if not self.client:
            print(f"[MOCK] Storing {len(chunks)} chunks in Graphiti...")
            return

        valid_chunks = [chunk for chunk in chunks if chunk.content.strip()]
        existing_names = await self.get_existing_episode_names() if skip_existing else set()

        pending_chunks = []
        skipped = 0
        for chunk in valid_chunks:
            source_name = chunk.metadata.get("source", "unknown")
            rel_path = chunk.metadata.get("rel_path", source_name)
            chunk_index = chunk.metadata.get("chunk_index", 0)
            legacy_name = f"doc_{source_name}_{chunk_index}"
            scoped_name = f"doc_{rel_path}_{chunk_index}"
            if legacy_name in existing_names or scoped_name in existing_names:
                skipped += 1
            else:
                pending_chunks.append((chunk, scoped_name, rel_path))

        total = len(pending_chunks)
        if skipped > 0:
            print(f"Skipped {skipped} already-ingested chunk(s) found in {self.describe()}.")
        if total == 0:
            print("All chunks in this folder are already ingested in the graph database!")
            return

        concurrency = int(os.environ.get("INGEST_CONCURRENCY", "1"))
        print(f"Appending {total} new chunk(s) into Graphiti (INGEST_CONCURRENCY={concurrency})...")

        sem = asyncio.Semaphore(concurrency)
        completed = 0
        failed = 0
        start_time = time.time()

        async def process_chunk(chunk, episode_name: str, rel_path: str):
            nonlocal completed, failed
            async with sem:
                t0 = time.time()
                try:
                    await self.client.add_episode(
                        name=episode_name,
                        episode_body=chunk.content,
                        source=EpisodeType.text,
                        reference_time=datetime.datetime.now(timezone.utc),
                        source_description=f"Ingested from {rel_path}"
                    )
                    completed += 1
                    dt = time.time() - t0
                    elapsed = time.time() - start_time
                    rate = completed / elapsed if elapsed > 0 else 0
                    eta_min = ((total - completed - failed) / rate / 60) if rate > 0 else 0
                    print(
                        f"[{completed}/{total}] Ingested {episode_name} "
                        f"({dt:.1f}s | elapsed {elapsed/60:.1f}m | ETA {eta_min:.1f}m)"
                    )
                except Exception as e:
                    failed += 1
                    print(f"[ERROR {failed}] Failed chunk {episode_name}: {e}")

        tasks = [process_chunk(c, ep_name, r_path) for (c, ep_name, r_path) in pending_chunks]
        if tasks:
            await asyncio.gather(*tasks)
        print(f"Ingestion finished: {completed}/{total} newly appended, {skipped} previously ingested, {failed} failed.")

    async def close(self):
        if self.client and hasattr(self.client, "close"):
            try:
                await self.client.close()
            except Exception:
                pass

_store = None

def get_store():
    """One shared store: each extra instance loads another 1.2 GB copy of the
    reranker onto the GPU."""
    global _store
    if _store is None:
        _store = GraphitiStore()
    return _store

if __name__ == "__main__":
    print("Testing Graphiti connection...")
    store = get_store()
    asyncio.run(store.setup_schema())
