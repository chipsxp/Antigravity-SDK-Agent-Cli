from typing import Any, Dict, Optional

from .domains import DEFAULT_DOMAIN, active_domain_var, manuals_group_id
from .graph_store import GraphitiStore, get_store


class RetrievalEngine:
    def __init__(self, graph_store: GraphitiStore):
        self.store = graph_store

    async def search_async(
        self,
        query: str,
        domain: Optional[str] = None,
        top_k: int = 12,
    ) -> Dict[str, Any]:
        """Performs hybrid GraphRAG retrieval strictly inside `domain`'s isolated manual graph."""
        eff_domain = (domain or active_domain_var.get() or DEFAULT_DOMAIN).strip()
        if not self.store or not self.store.client:
            return {
                "domain": eff_domain,
                "results": [],
                "best_match_chunk": None,
                "full_document_context": "",
            }

        try:
            results = await self.store.search(query, domain=eff_domain, num_results=top_k)
            telemetry = dict(getattr(self.store, "last_search_telemetry", {}) or {})
            if not results:
                return {
                    "domain": eff_domain,
                    "results": [],
                    "best_match_chunk": None,
                    "full_document_context": "",
                    "telemetry": telemetry,
                }

            records = []
            for item in results:
                text = getattr(item, "fact", "") or getattr(item, "name", "") or str(item)
                source = getattr(item, "source_description", "") or getattr(
                    item, "source", manuals_group_id(eff_domain)
                )
                score = getattr(item, "score", 1.0)
                records.append(
                    {
                        "text": text,
                        "document": str(source),
                        "domain": eff_domain,
                        "chunk_index": getattr(item, "index", 0),
                        "score": score,
                    }
                )

            best_match = records[0] if records else None
            full_context = "\n\n".join([r["text"] for r in records])

            return {
                "domain": eff_domain,
                "results": records,
                "best_match_chunk": best_match,
                "full_document_context": full_context,
                "telemetry": telemetry,
            }
        except Exception as e:
            print(f"Error during Graphiti search in domain {eff_domain!r}: {e}")
            return {
                "domain": eff_domain,
                "results": [],
                "best_match_chunk": None,
                "full_document_context": "",
            }


if __name__ == "__main__":
    print("Testing Retrieval Engine...")
    store = get_store()
    engine = RetrievalEngine(store)
    print(f"Engine instantiated with store: {store.describe(DEFAULT_DOMAIN)}")
