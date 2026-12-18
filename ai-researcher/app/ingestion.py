import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import asyncio
import glob
import os
from pathlib import Path
from typing import List, Optional, Tuple

from .domains import (
    DEFAULT_DOMAIN,
    get_data_root,
    get_domain_dir,
    resolve_domain_and_path,
)
from .graph_store import get_store
from .memory import ZepMemoryStore
from .models import DocumentChunk


def simple_markdown_chunker(text: str, max_chunk_size: int = 1000) -> List[str]:
    """Splits by double newlines (paragraphs) and groups up to max_chunk_size (1,000 chars)."""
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


def scan_markdown_chunks(
    data_dir: str,
    domain_root: Optional[str] = None,
    quiet: bool = False,
) -> List[DocumentChunk]:
    """Pure filesystem chunk scanner (used by both IngestionPipeline and fast inventory tools).

    Computes `rel_path` relative to `data/<domain>/` so episode names remain
    `doc_<manual>/<filename>_<chunk_index>` across domain reorganizations.
    """
    files: List[str] = []
    for ext in ("*.md", "*.txt"):
        search_pattern = os.path.join(data_dir, f"**/{ext}")
        files.extend(glob.glob(search_pattern, recursive=True))
    # Skip domain-level placeholder README.md files sitting directly at data/<domain>/README.md
    if domain_root and os.path.abspath(data_dir) == os.path.abspath(domain_root):
        domain_readme = os.path.abspath(os.path.join(domain_root, "README.md"))
        files = [f for f in files if os.path.abspath(f) != domain_readme]
    elif domain_root:
        domain_readme = os.path.abspath(os.path.join(domain_root, "README.md"))
        files = [f for f in files if os.path.abspath(f) != domain_readme]

    files = sorted(set(files))
    if not quiet:
        print(f"Discovered {len(files)} document file(s) in {data_dir}:")

    all_chunks: List[DocumentChunk] = []
    for file_path in files:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        rel_path: str
        try:
            if domain_root:
                rel_to_dom = os.path.relpath(file_path, domain_root).replace("\\", "/")
                if not rel_to_dom.startswith(".."):
                    rel_path = rel_to_dom
                else:
                    rel_path = os.path.relpath(file_path, data_dir).replace("\\", "/")
            else:
                rel_path = os.path.relpath(file_path, data_dir).replace("\\", "/")
        except ValueError:
            rel_path = os.path.basename(file_path)

        filename = os.path.basename(file_path)
        text_chunks = simple_markdown_chunker(content)
        if not quiet:
            print(f"  - {rel_path}: {len(text_chunks)} chunks")

        for i, chunk_text in enumerate(text_chunks):
            all_chunks.append(
                DocumentChunk(
                    metadata={"source": filename, "rel_path": rel_path, "chunk_index": i},
                    content=chunk_text,
                )
            )

    return all_chunks


class IngestionPipeline:
    def __init__(self, data_dir: str, domain: Optional[str] = None):
        resolved_domain, resolved_path = resolve_domain_and_path(
            target=data_dir, explicit_domain=domain
        )
        self.domain = resolved_domain
        self.data_dir = str(resolved_path)
        self.domain_root = str(get_domain_dir(self.domain, get_data_root()))
        self.graph_store = get_store()
        self.memory_store = ZepMemoryStore()

    def load_documents(self, quiet: bool = False) -> List[DocumentChunk]:
        """Loads all markdown and text documents from `self.data_dir`."""
        return scan_markdown_chunks(
            data_dir=self.data_dir,
            domain_root=self.domain_root,
            quiet=quiet,
        )

    async def process_all(self) -> List[DocumentChunk]:
        """Runs additive (append-only) ingestion into `self.domain`'s isolated graph."""
        print(f"Loading documents for domain '{self.domain}' from {self.data_dir}...")
        chunks = self.load_documents()

        if not chunks:
            print(f"No documents found to ingest in {self.data_dir} (domain={self.domain}).")
            return []

        print(
            f"Loaded {len(chunks)} chunks. Appending into Graphiti "
            f"({self.graph_store.describe(self.domain)})..."
        )
        if self.graph_store:
            await self.graph_store.store_chunks(
                chunks, domain=self.domain, skip_existing=True
            )

        return chunks


def get_library_path(
    cli_args: Optional[List[str]] = None,
    explicit_domain: Optional[str] = None,
) -> Tuple[str, str]:
    """Returns (domain_name, resolved_directory_path) from CLI arguments."""
    target_arg: Optional[str] = None
    domain_arg = explicit_domain

    args = list(cli_args or [])
    idx = 0
    while idx < len(args):
        a = args[idx]
        if a in ("-d", "--domain") and idx + 1 < len(args):
            domain_arg = args[idx + 1]
            idx += 2
            continue
        if not a.startswith("-") and a.strip() and target_arg is None:
            target_arg = a.strip()
        idx += 1

    domain_name, resolved_path = resolve_domain_and_path(
        target=target_arg, explicit_domain=domain_arg
    )
    return domain_name, str(resolved_path)


if __name__ == "__main__":
    domain_name, data_dir = get_library_path(sys.argv[1:])
    if not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)
        print(f"Created library directory at {data_dir} (domain={domain_name}).")

    pipeline = IngestionPipeline(data_dir=data_dir, domain=domain_name)
    ingested_chunks = asyncio.run(pipeline.process_all())
    print(
        f"Completed additive ingestion of {len(ingested_chunks)} total chunks "
        f"into domain '{domain_name}' from {data_dir}."
    )
