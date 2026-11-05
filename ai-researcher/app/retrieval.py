import asyncio
import os
from typing import Any, Dict, List
from .graph_store import GraphitiStore, get_store

class RetrievalEngine:
    def __init__(self, graph_store: GraphitiStore):
        self.store = graph_store

    async def search_async(self, query: str, top_k: int = 5) -> Dict[str, Any]:
        """
        Performs hybrid GraphRAG retrieval using Graphiti's underlying engine
        (compatible with FalkorDB and Neo4j backends).
        """
        if not self.store or not self.store.client:
            return {"results": [], "best_match_chunk": None, "full_document_context": ""}

        try:
            results = await self.store.search(query, num_results=top_k)
            if not results:
                return {"results": [], "best_match_chunk": None, "full_document_context": ""}

            records = []
            for item in results:
                text = getattr(item, 'fact', '') or getattr(item, 'name', '') or str(item)
                source = getattr(item, 'source_description', '') or getattr(item, 'source', 'graphiti')
                score = getattr(item, 'score', 1.0)
                records.append({
                    "text": text,
                    "document": str(source),
                    "chunk_index": getattr(item, 'index', 0),
                    "score": score
                })

            best_match = records[0] if records else None
            full_context = "\n\n".join([r["text"] for r in records])

            return {
                "results": records,
                "best_match_chunk": best_match,
                "full_document_context": full_context
            }
        except Exception as e:
            print(f"Error during Graphiti search: {e}")
            return {"results": [], "best_match_chunk": None, "full_document_context": ""}



if __name__ == "__main__":
    print("Testing Retrieval Engine...")
    store = get_store()
    engine = RetrievalEngine(store)
    print(f"Engine instantiated with store: {store.describe()}")
