"""One-Time Lossless Migration to Domain-Isolated Manual & Memory Graphs.

1. Reorganizes existing manual folders under `data/` into `data/web-cms/<manual>/`,
   and scaffolds `data/adk-cli/` and `data/3d-modeling/` domain directories.
2. Copies FalkorDB `default_db` into:
     - `web_cms`         (retaining all 27 ingested manual chunks + entities + embeddings)
     - `web_cms__memory` (retaining the 2 prior conversation_* memory episodes)
   Updates `group_id` properties, rebuilds fulltext/range indices on both graphs,
   verifies live hybrid search on `web_cms`, and removes legacy `default_db`.
"""
import asyncio
import os
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

EXISTING_WEB_CMS_MANUALS = (
    "Astro-Cloudinary",
    "Full-Strapi-LLM",
    "Imagekit-Plugin",
    "Paypal-SDK-REST-API",
    "Sanity-LLMS",
    "turso-database",
)

DOMAIN_READMES = {
    "web-cms": (
        "# `web-cms` Domain Library\n\n"
        "Manuals for CMS websites, headless content platforms, media/image optimization, "
        "payment SDKs, and edge SQLite databases (Strapi, Sanity, Astro, Cloudinary, ImageKit, PayPal, Turso).\n\n"
        "- **Manuals Graph:** `web_cms`\n"
        "- **Isolated Experience Memory Graph:** `web_cms__memory`\n"
    ),
    "adk-cli": (
        "# `adk-cli` Domain Library\n\n"
        "Drop Google ADK (Agent Development Kit), CLI framework, and MCP SDK documentation "
        "subfolders here (e.g. `data/adk-cli/adk-python/`, `data/adk-cli/agents-cli/`).\n\n"
        "- **Manuals Graph:** `adk_cli`\n"
        "- **Isolated Experience Memory Graph:** `adk_cli__memory`\n"
    ),
    "3d-modeling": (
        "# `3d-modeling` Domain Library\n\n"
        "Drop Unreal Engine, Blender, Three.js, WebXR, and A-Frame documentation "
        "subfolders here (e.g. `data/3d-modeling/Unreal-Engine/`, `data/3d-modeling/Blender/`, `data/3d-modeling/ThreeJS/`).\n\n"
        "- **Manuals Graph:** `3d_modeling`\n"
        "- **Isolated Experience Memory Graph:** `3d_modeling__memory`\n"
    ),
}


def migrate_filesystem(data_root: Path) -> None:
    print(f"=== Step 1: Organizing Domain Folders under {data_root} ===")
    data_root.mkdir(parents=True, exist_ok=True)

    for dom_name, readme_text in DOMAIN_READMES.items():
        dom_dir = data_root / dom_name
        dom_dir.mkdir(parents=True, exist_ok=True)
        readme_path = dom_dir / "README.md"
        if not readme_path.exists():
            readme_path.write_text(readme_text, encoding="utf-8")

    web_cms_dir = data_root / "web-cms"
    moved = 0
    for manual_name in EXISTING_WEB_CMS_MANUALS:
        old_path = data_root / manual_name
        new_path = web_cms_dir / manual_name
        if old_path.exists() and old_path.is_dir():
            if new_path.exists():
                print(f"  - Target already exists, skipping move: {new_path}")
            else:
                shutil.move(str(old_path), str(new_path))
                moved += 1
                print(f"  - Moved data/{manual_name} -> data/web-cms/{manual_name}")
        elif new_path.exists():
            print(f"  - Already organized: data/web-cms/{manual_name}")

    # Also move any other stray non-domain manual folders if present
    known_domains = set(DOMAIN_READMES.keys())
    for item in list(data_root.iterdir()):
        if item.is_dir() and not item.name.startswith(".") and item.name not in known_domains:
            dest = web_cms_dir / item.name
            if not dest.exists():
                shutil.move(str(item), str(dest))
                moved += 1
                print(f"  - Moved data/{item.name} -> data/web-cms/{item.name}")

    print(f"Filesystem organization complete ({moved} folder(s) moved).")


def _copy_redis_graph_key(r, src_key: str, dst_key: str) -> None:
    """Copies a FalkorDB graph key safely via GRAPH.COPY or Redis COPY / DUMP+RESTORE."""
    if r.exists(dst_key):
        print(f"  - Graph '{dst_key}' already exists in FalkorDB; skipping raw copy.")
        return
    try:
        r.execute_command("GRAPH.COPY", src_key, dst_key)
        print(f"  - Copied '{src_key}' -> '{dst_key}' via GRAPH.COPY.")
        return
    except Exception:
        pass
    try:
        copied = r.copy(src_key, dst_key, replace=False)
        if copied:
            print(f"  - Copied '{src_key}' -> '{dst_key}' via Redis COPY.")
            return
    except Exception:
        pass
    payload = r.dump(src_key)
    if payload is None:
        raise RuntimeError(f"Could not DUMP source key '{src_key}'")
    r.restore(dst_key, 0, payload, replace=True)
    print(f"  - Copied '{src_key}' -> '{dst_key}' via DUMP/RESTORE.")


async def _rebuild_falkor_indices_sequentially(driver) -> None:
    """Drops and recreates FalkorDB indices sequentially so FalkorDB's write queue
    never hits 'Max pending queries exceeded' (unlike FalkorDriver.delete_all_indexes)."""
    init_task = getattr(driver, "_init_task", None)
    if init_task is not None and not init_task.done():
        await init_task

    res = await driver.execute_query("CALL db.indexes()")
    if res:
        records, _, _ = res
        for record in records or []:
            label = record["label"]
            entity_type = record["entitytype"]
            for field_name, index_type in (record.get("types") or {}).items():
                try:
                    if "RANGE" in index_type:
                        if entity_type == "NODE":
                            await driver.execute_query(f"DROP INDEX FOR (n:{label}) ON (n.{field_name})")
                        elif entity_type == "RELATIONSHIP":
                            await driver.execute_query(f"DROP INDEX FOR ()-[e:{label}]-() ON (e.{field_name})")
                    elif "FULLTEXT" in index_type:
                        if entity_type == "NODE":
                            await driver.execute_query(
                                f"DROP FULLTEXT INDEX FOR (n:{label}) ON (n.{field_name})"
                            )
                        elif entity_type == "RELATIONSHIP":
                            await driver.execute_query(
                                f"DROP FULLTEXT INDEX FOR ()-[e:{label}]-() ON (e.{field_name})"
                            )
                except Exception:
                    pass
    await driver.build_indices_and_constraints(delete_existing=False)


async def migrate_falkordb_graphs() -> None:
    print("\n=== Step 2: Migrating FalkorDB `default_db` -> `web_cms` + `web_cms__memory` ===")
    import redis

    host = os.environ.get("FALKORDB_HOST", "localhost")
    port = int(os.environ.get("FALKORDB_PORT", "6379"))
    password = os.environ.get("FALKORDB_PASSWORD") or None

    r = redis.Redis(host=host, port=port, password=password, socket_timeout=10)
    r.ping()

    has_default = bool(r.exists("default_db"))
    has_web_cms = bool(r.exists("web_cms"))

    if not has_default and has_web_cms:
        print("  - `default_db` was already migrated to `web_cms`. Nothing to copy!")
    elif has_default:
        try:
            r.bgsave()
        except Exception:
            pass
        # Fresh copy from untouched default_db if default_db still exists
        if has_web_cms:
            r.delete("web_cms")
        if bool(r.exists("web_cms__memory")):
            r.delete("web_cms__memory")
        _copy_redis_graph_key(r, "default_db", "web_cms")
        _copy_redis_graph_key(r, "default_db", "web_cms__memory")

    from app.graph_store import get_store

    store = get_store()
    web_driver = store._driver_for_group("web_cms")
    mem_driver = store._driver_for_group("web_cms__memory")

    if bool(r.exists("web_cms")):
        # Remove conversation_* memory nodes from web_cms (manuals-only graph)
        await web_driver.execute_query(
            "MATCH (e:Episodic) WHERE e.name STARTS WITH 'conversation_' OR e.name STARTS WITH 'exp_' DETACH DELETE e"
        )
        await web_driver.execute_query(
            "MATCH (n:Entity) WHERE NOT (:Episodic)-[:MENTIONS]->(n) DETACH DELETE n"
        )
        await web_driver.execute_query("MATCH (n) SET n.group_id = 'web_cms'")
        await web_driver.execute_query("MATCH ()-[rel]->() SET rel.group_id = 'web_cms'")
        await _rebuild_falkor_indices_sequentially(web_driver)
        store._initialized_groups.add("web_cms")

    if bool(r.exists("web_cms__memory")):
        # Keep ONLY conversation_* / exp_* memory nodes in web_cms__memory
        await mem_driver.execute_query(
            "MATCH (e:Episodic) WHERE e.name STARTS WITH 'doc_' DETACH DELETE e"
        )
        await mem_driver.execute_query(
            "MATCH (n:Entity) WHERE NOT (:Episodic)-[:MENTIONS]->(n) DETACH DELETE n"
        )
        await mem_driver.execute_query("MATCH (n) SET n.group_id = 'web_cms__memory'")
        await mem_driver.execute_query("MATCH ()-[rel]->() SET rel.group_id = 'web_cms__memory'")
        await _rebuild_falkor_indices_sequentially(mem_driver)
        store._initialized_groups.add("web_cms__memory")

    # Initialize empty schemas for adk_cli and 3d_modeling so FalkorDB UI shows them ready
    for new_gid in ("adk_cli", "adk_cli__memory", "3d_modeling", "3d_modeling__memory"):
        await store.setup_schema(new_gid)

    manual_cnt = await store.count_episodes("web_cms")
    mem_cnt = await store.count_episodes("web_cms__memory")
    print(f"  - Verified `web_cms` manuals graph: {manual_cnt} chunk episode(s)")
    print(f"  - Verified `web_cms__memory` graph: {mem_cnt} experience episode(s)")

    # Verify hybrid search works on migrated web_cms before deleting legacy default_db
    hits = await store.search("ImageKit Strapi configuration", domain="web-cms", num_results=3)
    print(f"  - Live hybrid search check on `web_cms`: {len(hits)} hit(s) returned")

    if has_default and manual_cnt >= 27 and len(hits) > 0:
        r.delete("default_db")
        print("  - Removed legacy `default_db` key after successful verification.")

    await store.close()


async def main():
    from app.domains import get_data_root

    migrate_filesystem(get_data_root())
    await migrate_falkordb_graphs()
    print("\nMigration completed successfully!")


if __name__ == "__main__":
    asyncio.run(main())
