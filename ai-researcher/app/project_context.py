import os
from pathlib import Path
from typing import List, Optional

BLOCKED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".next",
    "dist",
    "build",
}

BLOCKED_FILE_PATTERNS = (
    ".env",
    "credentials",
    "secret",
    "id_rsa",
    "id_ed25519",
)

BLOCKED_EXTENSIONS = {
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".kdbx",
    ".pyc",
    ".exe",
    ".dll",
    ".so",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".pdf",
    ".zip",
}

COMMON_E2E_AND_META_PATHS = (
    "test-results",
    "playwright-report",
    "e2e",
    "tests",
    "cypress",
    "reports",
    "docs/project_notes",
    "docs/research_reports",
    "package.json",
    "pyproject.toml",
    "README.md",
)


def is_blocked_path(rel_parts: tuple[str, ...], filename: str) -> bool:
    for part in rel_parts:
        if part in BLOCKED_DIRS:
            return True
    lower_name = filename.lower()
    if lower_name == ".env" or lower_name.startswith(".env."):
        # Allow .env.example templates only
        if lower_name not in {".env.example", ".env.sample", ".env.template"}:
            return True
    for pat in BLOCKED_FILE_PATTERNS:
        if pat != ".env" and pat in lower_name:
            return True
    ext = os.path.splitext(lower_name)[1]
    if ext in BLOCKED_EXTENSIONS:
        return True
    return False


def resolve_safe_project_target(project_root: Path, subpath: str = "") -> Path:
    root = project_root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Project directory does not exist: {root}")

    clean_sub = (subpath or "").strip().lstrip("/\\")
    target = (root / clean_sub).resolve() if clean_sub else root
    try:
        rel = target.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Path {subpath!r} escapes project root {root} and is blocked."
        ) from exc

    if rel.parts and is_blocked_path(rel.parts, target.name):
        raise ValueError(
            f"Access to sensitive or ignored path {subpath!r} is blocked."
        )
    return target


def inspect_project_e2e_files(
    project_root: Path,
    subpath: str = "",
    max_chars: int = 12000,
) -> str:
    """Read-only inspection of an ongoing project's E2E test outputs, logs, and notes.
    Never ingests project files into the vector/graph database."""
    target = resolve_safe_project_target(project_root, subpath)
    root = project_root.resolve()

    if target.is_file():
        content = target.read_text(encoding="utf-8", errors="replace")
        truncated = ""
        if len(content) > max_chars:
            content = content[:max_chars]
            truncated = f"\n\n... [Truncated at {max_chars} chars]"
        rel_str = str(target.relative_to(root)).replace("\\", "/")
        return f"### File: `{rel_str}`\n\n```\n{content}{truncated}\n```"

    # Directory summary mode
    lines: List[str] = [f"### Project Workspace Overview: `{root.name}` (`{root}`)"]
    if subpath:
        rel_dir = str(target.relative_to(root)).replace("\\", "/")
        lines.append(f"Inspecting directory: `{rel_dir}`\n")
        entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        shown = 0
        for entry in entries:
            rel_parts = entry.relative_to(root).parts
            if is_blocked_path(rel_parts, entry.name):
                continue
            kind = "[DIR]" if entry.is_dir() else f"[{entry.stat().st_size} B]"
            lines.append(f"- {kind} `{str(entry.relative_to(root)).replace(chr(92), '/')}`")
            shown += 1
            if shown >= 60:
                lines.append("- ... (additional entries omitted)")
                break
        return "\n".join(lines)

    # Root overview: highlight E2E/test/report folders and recent test artifacts
    lines.append("\n#### Detected E2E, Test & Project Note Paths:")
    found_any = False
    for candidate_rel in COMMON_E2E_AND_META_PATHS:
        cand = root / candidate_rel
        if not cand.exists():
            continue
        found_any = True
        if cand.is_file():
            lines.append(f"- [FILE] `{candidate_rel}` ({cand.stat().st_size} B)")
        else:
            files_inside: List[Path] = []
            for r_dir, dirs, fnames in os.walk(cand):
                dirs[:] = [d for d in dirs if d not in BLOCKED_DIRS]
                for fn in fnames:
                    fp = Path(r_dir) / fn
                    rel_parts = fp.relative_to(root).parts
                    if not is_blocked_path(rel_parts, fn):
                        files_inside.append(fp)
            files_inside.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            lines.append(f"- [DIR] `{candidate_rel}/` ({len(files_inside)} readable file(s))")
            for recent in files_inside[:5]:
                rel_f = str(recent.relative_to(root)).replace("\\", "/")
                lines.append(f"    - `{rel_f}` ({recent.stat().st_size} B)")

    if not found_any:
        top_entries = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if is_blocked_path((entry.name,), entry.name):
                continue
            top_entries.append(
                f"- {'[DIR]' if entry.is_dir() else '[FILE]'} `{entry.name}`"
            )
        lines.extend(top_entries[:30])

    lines.append(
        "\nTip: Pass `subpath` (e.g. `test-results/last-run.json` or `docs/project_notes/bugs.md`) "
        "to read a specific E2E failure log or config file."
    )
    return "\n".join(lines)


def write_markdown_report(
    project_root: Path,
    relative_report_path: str,
    content: str,
) -> Path:
    """Writes a Markdown research or E2E root-cause report inside `project_root`."""
    root = project_root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Project directory does not exist: {root}")

    clean_rel = (relative_report_path or "").strip().lstrip("/\\")
    if not clean_rel:
        clean_rel = "docs/research_reports/ai_researcher_report.md"
    elif "/" not in clean_rel and "\\" not in clean_rel:
        # Bare filename defaults into docs/research_reports/<filename>
        clean_rel = f"docs/research_reports/{clean_rel}"

    if not clean_rel.lower().endswith(".md"):
        clean_rel += ".md"

    target = (root / clean_rel).resolve()
    try:
        rel = target.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Report path {relative_report_path!r} escapes project root {root}."
        ) from exc

    if is_blocked_path(rel.parts, target.name):
        raise ValueError(f"Cannot write report to restricted path: {relative_report_path!r}")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def format_domain_inventory_table(inventory: list[dict], detailed: bool = True) -> str:
    """Formats `GraphitiStore.get_domain_inventory()` as a readable summary string."""
    if not inventory:
        return "No domain folders found under data/."

    lines: List[str] = []
    if not detailed:
        lines.append(
            f"{'Domain':<16} | {'Manuals Graph':<16} | {'Folders':>7} | {'Ingested Chunks':>16} | {'Saved Memories':>14}"
        )
        lines.append("-" * 80)
        for item in inventory:
            prog = f"{item['ingested_chunks']}/{item['total_chunks']}"
            lines.append(
                f"{item['domain']:<16} | {item['manuals_graph']:<16} | "
                f"{item['manual_folders_count']:>7} | {prog:>16} | {item['memory_episodes']:>14}"
            )
        return "\n".join(lines)

    for item in inventory:
        lines.append("=" * 80)
        lines.append(
            f" Domain: {item['domain']}  "
            f"(Manuals Graph: `{item['manuals_graph']}` | "
            f"Isolated Memory Graph: `{item['memory_graph']}` [{item['memory_episodes']} experience(s)])"
        )
        lines.append("-" * 80)
        manuals = item.get("manuals") or []
        if not manuals:
            lines.append("  (No manual subfolders added yet — drop Markdown/text folders into data/" + item["domain"] + "/)")
        else:
            lines.append(
                f"  {'Manual Subfolder':<30} | {'Files':>5} | {'Total Chunks':>12} | {'Ingested in DB':>14}"
            )
            lines.append("  " + "-" * 70)
            for m in manuals:
                prog = f"{m['ingested_chunks']}/{m['total_chunks']}"
                lines.append(
                    f"  {m['manual']:<30} | {m['files']:>5} | {m['total_chunks']:>12} | {prog:>14}"
                )
    lines.append("=" * 80)
    return "\n".join(lines)
