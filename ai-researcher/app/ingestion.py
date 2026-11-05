import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import os
import glob
from typing import List, Dict, Any, Optional

from .graph_store import get_store
from .memory import ZepMemoryStore
from .models import DocumentChunk


def simple_markdown_chunker(text: str, max_chunk_size: int = 1000) -> List[str]:
    """
    A very simple chunker that splits by double newlines (paragraphs) 
    and groups them up to max_chunk_size.
    """
    paragraphs = text.split("\n\n")
    chunks = []
    current_chunk = ""
    
    for para in paragraphs:
        if len(current_chunk) + len(para) > max_chunk_size and current_chunk:
            chunks.append(current_chunk.strip())
            current_chunk = para + "\n\n"
        else:
            current_chunk += para + "\n\n"
            
    if current_chunk:
        chunks.append(current_chunk.strip())
        
    return chunks

class IngestionPipeline:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.root_data_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
        )
        self.graph_store = get_store()
        self.memory_store = ZepMemoryStore()
        
    def load_documents(self) -> List[DocumentChunk]:
        """Loads all markdown and text documents from the data directory."""
        files = []
        for ext in ("*.md", "*.txt"):
            search_pattern = os.path.join(self.data_dir, f"**/{ext}")
            files.extend(glob.glob(search_pattern, recursive=True))
        files = sorted(set(files))
        print(f"Discovered {len(files)} document file(s) in {self.data_dir}:")
        
        all_chunks = []
        for file_path in files:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Use path relative to root data/ folder if inside data/, so subfolder names
            # are preserved (e.g. "Imagekit-Plugin/imagekit-mcp-manual.md")
            try:
                rel_to_root = os.path.relpath(file_path, self.root_data_dir).replace("\\", "/")
                if not rel_to_root.startswith(".."):
                    rel_path = rel_to_root
                else:
                    rel_path = os.path.relpath(file_path, self.data_dir).replace("\\", "/")
            except ValueError:
                rel_path = os.path.basename(file_path)

            filename = os.path.basename(file_path)
            
            # Chunk the document
            text_chunks = simple_markdown_chunker(content)
            print(f"  - {rel_path}: {len(text_chunks)} chunks")
            
            for i, chunk_text in enumerate(text_chunks):
                chunk = DocumentChunk(
                    metadata={"source": filename, "rel_path": rel_path, "chunk_index": i},
                    content=chunk_text
                )
                all_chunks.append(chunk)
                
        return all_chunks
        
    async def process_all(self) -> List[DocumentChunk]:
        """Runs the additive (append-only) ingestion and embedding pipeline using Graphiti."""
        print(f"Loading documents from {self.data_dir}...")
        chunks = self.load_documents()
        
        if not chunks:
            print("No documents found to ingest.")
            return []
            
        await self.graph_store.setup_schema()
        print(f"Loaded {len(chunks)} chunks. Appending chunks into Graphiti ({self.graph_store.describe()})...")
        if self.graph_store:
            await self.graph_store.store_chunks(chunks, skip_existing=True)
            
        if self.memory_store:
            print("Recording ingestion event in memory...")
            await self.memory_store.add_memory(
                user_input=f"Ingest documents from {self.data_dir}",
                agent_response=f"Successfully ensured {len(chunks)} chunks from {self.data_dir} are in the knowledge graph.",
                metadata={"type": "ingestion_event", "chunk_count": len(chunks)}
            )
            
        return chunks

def get_library_path(cli_args: Optional[List[str]] = None) -> str:
    current_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    default_path = os.path.join(current_dir, "data")

    # Allow passing a target folder or subfolder as CLI arg:
    # e.g., `uv run python -m app.ingestion data/Imagekit-Plugin`
    for arg in (cli_args or []):
        if not arg.startswith("-") and arg.strip():
            arg_path = arg.strip()
            if os.path.isabs(arg_path):
                return arg_path
            candidate = os.path.join(current_dir, arg_path)
            if os.path.exists(candidate):
                return candidate
            candidate_in_data = os.path.join(default_path, arg_path)
            if os.path.exists(candidate_in_data):
                return candidate_in_data
            return candidate

    # Do NOT use input() here because it breaks MCP stdio communication
    env_path = os.environ.get("DOCUMENT_LIBRARY_PATH")
    if env_path:
        return env_path
    
    return default_path

if __name__ == "__main__":
    cli_args = sys.argv[1:]
    data_dir = get_library_path(cli_args)
    
    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)
        print(f"Created library directory at {data_dir}. Please place markdown files there.")
        
    pipeline = IngestionPipeline(data_dir=data_dir)
    import asyncio
    chunks = asyncio.run(pipeline.process_all())
    print(f"Completed additive ingestion of {len(chunks)} total chunks from {data_dir}.")
