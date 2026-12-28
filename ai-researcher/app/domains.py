import os
import re
from contextvars import ContextVar
from pathlib import Path
from typing import List, Optional, Tuple

APP_ROOT = Path(__file__).resolve().parents[1]


def get_default_domain() -> str:
    return (os.environ.get("DEFAULT_DOMAIN", "web-cms") or "web-cms").strip()


DEFAULT_DOMAIN = get_default_domain()

# Request-scoped state so concurrent or sequential MCP / CLI / ADK Web calls
# deterministically target the active domain library and ongoing project folder.
active_domain_var: ContextVar[str] = ContextVar("active_domain", default=DEFAULT_DOMAIN)
active_project_var: ContextVar[str] = ContextVar(
    "active_project", default=os.environ.get("PROJECT_ROOT", "").strip()
)
turn_recorded_var: ContextVar[bool] = ContextVar("turn_recorded", default=False)
search_reranker_var: ContextVar[str] = ContextVar("search_reranker", default="")


def get_data_root() -> Path:
    env_path = os.environ.get("DOCUMENT_LIBRARY_PATH", "").strip()
    if env_path:
        p = Path(env_path)
        if p.is_absolute():
            return p
        return (APP_ROOT / p).resolve()
    return (APP_ROOT / "data").resolve()


def normalize_domain_slug(domain: str) -> str:
    """Normalizes 'web-cms' or '3d-modeling' -> 'web_cms' / '3d_modeling'.

    Produces alphanumeric + underscore identifiers valid for both FalkorDB
    named graphs (via Graphiti FalkorDriver.clone) and Neo4j group_id filters.
    """
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (domain or "").strip().lower()).strip("_")
    if not cleaned:
        raise ValueError(f"Invalid domain name: {domain!r}")
    return cleaned


def manuals_group_id(domain: str) -> str:
    """Graphiti group_id / FalkorDB graph name for a domain's framework manuals."""
    return normalize_domain_slug(domain)


def memory_group_id(domain: str) -> str:
    """Graphiti group_id / FalkorDB graph name for a domain's isolated experience memory."""
    return f"{normalize_domain_slug(domain)}__memory"


def discover_domains(data_root: Optional[Path] = None) -> List[Path]:
    """Returns sorted domain directories inside data/ (e.g. web-cms, adk-cli, 3d-modeling)."""
    root = data_root or get_data_root()
    if not root.exists():
        return []
    return sorted(
        [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")],
        key=lambda p: p.name.lower(),
    )


def match_domain_folder_name(domain_input: str, data_root: Optional[Path] = None) -> str:
    """Maps a slug or folder name (e.g. 'web_cms' or 'web-cms') back to its canonical folder name if present."""
    raw = (domain_input or "").strip()
    if not raw:
        return get_default_domain()
    target_slug = normalize_domain_slug(raw)
    for d in discover_domains(data_root):
        if d.name.lower() == raw.lower() or normalize_domain_slug(d.name) == target_slug:
            return d.name
    return raw


def get_domain_dir(domain: str, data_root: Optional[Path] = None) -> Path:
    root = data_root or get_data_root()
    canonical = match_domain_folder_name(domain, root)
    return root / canonical


def resolve_domain_and_path(
    target: Optional[str] = None,
    explicit_domain: Optional[str] = None,
    data_root: Optional[Path] = None,
) -> Tuple[str, Path]:
    """Resolves (domain_name, target_directory_path) from flexible CLI / MCP inputs.

    Examples supported:
      - target=None, explicit_domain="adk-cli"        -> ("adk-cli", <data>/adk-cli)
      - target="data/web-cms/Imagekit-Plugin"         -> ("web-cms", <data>/web-cms/Imagekit-Plugin)
      - target="web-cms/Imagekit-Plugin"              -> ("web-cms", <data>/web-cms/Imagekit-Plugin)
      - target="Imagekit-Plugin", domain="web-cms"    -> ("web-cms", <data>/web-cms/Imagekit-Plugin)
      - target="Imagekit-Plugin", domain=None         -> auto-detects domain containing Imagekit-Plugin
      - target="3d-modeling", domain=None             -> ("3d-modeling", <data>/3d-modeling)
    """
    root = (data_root or get_data_root()).resolve()
    domain_hint = match_domain_folder_name(explicit_domain, root) if explicit_domain else None

    if not target or not target.strip():
        dom = domain_hint or get_default_domain()
        return dom, get_domain_dir(dom, root)

    raw = target.strip()
    raw_path = Path(raw)

    # Candidate resolution order
    candidates: List[Path] = []
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.append((APP_ROOT / raw_path).resolve())
        if domain_hint:
            candidates.append((get_domain_dir(domain_hint, root) / raw_path).resolve())
        candidates.append((root / raw_path).resolve())
        # Check inside default domain first, then across all discovered domains
        default_dom_dir = get_domain_dir(get_default_domain(), root)
        candidates.append((default_dom_dir / raw_path).resolve())
        for d in discover_domains(root):
            candidates.append((d / raw_path).resolve())

    resolved_path: Optional[Path] = None
    for cand in candidates:
        if cand.exists():
            resolved_path = cand.resolve()
            break

    if resolved_path is None:
        dom = domain_hint or get_default_domain()
        if raw_path.is_absolute():
            return dom, raw_path
        if domain_hint:
            return dom, (get_domain_dir(dom, root) / raw_path).resolve()
        return dom, (APP_ROOT / raw_path).resolve()

    # Infer domain if resolved_path sits under data/<domain>/...
    try:
        rel_to_data = resolved_path.relative_to(root)
        parts = rel_to_data.parts
        if parts:
            inferred_domain = parts[0]
            return (domain_hint or inferred_domain), resolved_path
    except ValueError:
        pass

    return (domain_hint or get_default_domain()), resolved_path
