import pytest

from app.graph_store import (
    API_KEY,
    BASE_URL,
    EMBEDDING_BASE_URL,
    LLM_MODEL,
    LLM_PROVIDER,
    get_store,
    is_ollama_endpoint,
)
from app.retrieval import RetrievalEngine
from scripts.ingest_and_ask import run_mcp_query

ALL_SIX_DOMAINS = (
    "paypal-sdk",
    "imagekit",
    "turso",
    "strapi",
    "astro-cloudinary",
    "sanity",
)


def test_local_ollama_provider_active():
    """Asserts .env is switched back from 'hf' to 100% local Ollama inference."""
    assert LLM_PROVIDER == "ollama"
    assert is_ollama_endpoint(BASE_URL, API_KEY)
    assert is_ollama_endpoint(EMBEDDING_BASE_URL, "ollama")
    assert "qwen3" in LLM_MODEL or "gemma" in LLM_MODEL


@pytest.mark.asyncio
async def test_all_six_domains_ingested_and_searchable():
    """Verifies all 6 framework domains have >=99.8% chunks ingested and return grounded facts."""
    store = get_store()
    engine = RetrievalEngine(store)

    inventory = await store.get_domain_inventory(domain=None)
    by_name = {item["domain"]: item for item in inventory}

    for dom in ALL_SIX_DOMAINS:
        assert dom in by_name, f"Expected domain '{dom}' in inventory"
        tot = by_name[dom]["total_chunks"]
        ing = by_name[dom]["ingested_chunks"]
        assert tot > 0
        assert (ing / tot) >= 0.998, f"Domain {dom} under threshold: {ing}/{tot}"

    # Grounded spot checks across small, medium, and 4,991-chunk large graphs
    probes = [
        ("turso", "Turso MVCC transaction async I/O", ("turso", "mvcc", "io", "transaction")),
        ("strapi", "Strapi custom middleware configuration", ("strapi", "middleware")),
        ("astro-cloudinary", "Astro security checkOrigin Cloudinary image", ("astro", "cloudinary", "security")),
        ("sanity", "Sanity GROQ query React hooks Studio", ("sanity", "groq", "query", "hook", "studio")),
    ]
    for dom, q, expected in probes:
        res = await engine.search_async(q, domain=dom, top_k=5)
        ctx = (res.get("full_document_context") or "").lower()
        assert len(res.get("results") or []) >= 1, f"No results returned for {dom}"
        assert any(k in ctx for k in expected), f"Expected one of {expected} in {dom} context"

    # Cross-domain zero-leakage check
    empty_res = await engine.search_async("Sanity GROQ Strapi middleware", domain="3d-modeling", top_k=5)
    assert len(empty_res.get("results") or []) == 0


@pytest.mark.asyncio
async def test_mcp_stdio_local_roundtrip():
    """Verifies live MCP stdio ask_researcher answers locally via Ollama."""
    ans = await run_mcp_query(
        "What manuals and chunk counts are ingested in the imagekit domain?",
        domain="imagekit",
    )
    assert len(ans) > 30
    assert "imagekit" in ans.lower() or "20" in ans
