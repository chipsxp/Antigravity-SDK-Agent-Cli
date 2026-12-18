import os
from pathlib import Path
import pytest
import redis

from app.domains import (
    manuals_group_id,
    memory_group_id,
    normalize_domain_slug,
    resolve_domain_and_path,
)
from app.project_context import inspect_project_e2e_files, write_markdown_report


def test_domain_slug_and_graph_naming():
    assert normalize_domain_slug("web-cms") == "web_cms"
    assert manuals_group_id("web-cms") == "web_cms"
    assert memory_group_id("web-cms") == "web_cms__memory"

    assert normalize_domain_slug("3d-modeling") == "3d_modeling"
    assert manuals_group_id("3d-modeling") == "3d_modeling"
    assert memory_group_id("3d-modeling") == "3d_modeling__memory"

    assert manuals_group_id("adk-cli") == "adk_cli"
    assert memory_group_id("adk-cli") == "adk_cli__memory"


def test_resolve_domain_and_path_auto_detection(tmp_path: Path):
    (tmp_path / "web-cms" / "Imagekit-Plugin").mkdir(parents=True)
    (tmp_path / "3d-modeling" / "Blender-Manual").mkdir(parents=True)
    (tmp_path / "adk-cli").mkdir(parents=True)

    dom1, p1 = resolve_domain_and_path("web-cms/Imagekit-Plugin", data_root=tmp_path)
    assert dom1 == "web-cms"
    assert p1.name == "Imagekit-Plugin"

    dom2, p2 = resolve_domain_and_path("Blender-Manual", data_root=tmp_path)
    assert dom2 == "3d-modeling"
    assert p2.name == "Blender-Manual"

    dom3, p3 = resolve_domain_and_path(None, explicit_domain="adk-cli", data_root=tmp_path)
    assert dom3 == "adk-cli"
    assert p3.name == "adk-cli"


def test_project_e2e_context_security_and_report_writer(tmp_path: Path):
    # Secret .env must be blocked
    (tmp_path / ".env").write_text("SECRET_TOKEN=topsecret", encoding="utf-8")
    (tmp_path / ".env.example").write_text("SECRET_TOKEN=", encoding="utf-8")

    e2e_dir = tmp_path / "test-results"
    e2e_dir.mkdir()
    (e2e_dir / "playwright-summary.txt").write_text(
        "FAIL checkout.spec.ts: PayPal CardFields iframe CSP blocked", encoding="utf-8"
    )

    with pytest.raises(ValueError, match="blocked"):
        inspect_project_e2e_files(tmp_path, ".env")

    with pytest.raises(ValueError, match="escapes project root"):
        inspect_project_e2e_files(tmp_path, "../outside.txt")

    # .env.example and E2E logs are readable
    example_txt = inspect_project_e2e_files(tmp_path, ".env.example")
    assert "SECRET_TOKEN=" in example_txt

    overview = inspect_project_e2e_files(tmp_path)
    assert "test-results/" in overview
    assert "playwright-summary.txt" in overview

    log_txt = inspect_project_e2e_files(tmp_path, "test-results/playwright-summary.txt")
    assert "PayPal CardFields iframe CSP blocked" in log_txt

    # Report writer creates docs/research_reports/*.md safely
    saved = write_markdown_report(
        tmp_path,
        "e2e_paypal_csp_analysis",
        "# E2E Analysis\nAllow PayPal domain in CSP directive.",
    )
    assert saved.exists()
    assert saved.name == "e2e_paypal_csp_analysis.md"
    assert "docs" in saved.parts and "research_reports" in saved.parts

    with pytest.raises(ValueError, match="escapes project root"):
        write_markdown_report(tmp_path, "../../evil.md", "bad")


@pytest.mark.asyncio
async def test_falkordb_structured_bug_fix_memory_isolation():
    """Verifies E2E bug -> disproven root-cause ('no') -> proven fix ('yes') lifecycle
    stays 100% isolated inside its own domain memory graph and never leaks to web-cms or adk-cli."""
    from app.memory import ZepMemoryStore

    test_domain = "pytest-3d-iso"
    mem_graph = memory_group_id(test_domain)
    man_graph = manuals_group_id(test_domain)

    host = os.environ.get("FALKORDB_HOST", "localhost")
    port = int(os.environ.get("FALKORDB_PORT", "6379"))
    password = os.environ.get("FALKORDB_PASSWORD") or None
    r = redis.Redis(host=host, port=port, password=password, socket_timeout=5)

    zep = ZepMemoryStore()
    try:
        # 1. Record an E2E bug + failed code edit attempt (fixed='no')
        ep_failed = await zep.record_engineering_experience(
            domain=test_domain,
            event_type="code_fix_attempt",
            problem_or_bug="E2E WebGL canvas renderswashed-out albedo textures in Three.js scene",
            root_cause_theory="Suspected Blender glTF exporter flipped green normal channel",
            code_edits_or_solution="Inverted normalScale.y = -1 in MeshStandardMaterial",
            fixed="no",
            project_name="xr-viewer-app",
            test_command_or_suite="npx playwright test e2e/render.spec.ts",
        )
        assert "pytest_3d_iso" in ep_failed

        # 2. Record the verified root-cause + proven fix (fixed='yes')
        ep_fixed = await zep.record_engineering_experience(
            domain=test_domain,
            event_type="proven_solution",
            problem_or_bug="E2E WebGL canvas renders washed-out albedo textures in Three.js scene",
            root_cause_theory="Base color texture defaulted to NoColorSpace instead of SRGBColorSpace",
            code_edits_or_solution="Set albedoMap.colorSpace = THREE.SRGBColorSpace before material compilation",
            fixed="yes",
            project_name="xr-viewer-app",
            test_command_or_suite="npx playwright test e2e/render.spec.ts",
        )
        assert "pytest_3d_iso" in ep_fixed

        # 3. Verify list_memories_async in test_domain has both YES and NO records
        domain_mems = await zep.list_memories_async(domain=test_domain, limit=10)
        assert len(domain_mems) == 2
        combined_text = "\n".join(m["content"] for m in domain_mems)
        assert "NO (Did NOT Fix" in combined_text
        assert "YES (Verified Fixed)" in combined_text
        assert "SRGBColorSpace" in combined_text

        # 4. Verify hybrid memory recall inside test_domain finds SRGBColorSpace
        recalled = await zep.search_memory_async(
            "Three.js washed-out albedo texture SRGBColorSpace",
            domain=test_domain,
            limit=5,
        )
        assert len(recalled) > 0
        assert any("SRGBColorSpace" in item["content"] for item in recalled)

        # 5. STRICT ISOLATION CHECK: web-cms and adk-cli must have ZERO leakage!
        web_cms_mems = await zep.list_memories_async(domain="web-cms", limit=25)
        assert all("SRGBColorSpace" not in m["content"] for m in web_cms_mems)

        adk_mems = await zep.list_memories_async(domain="adk-cli", limit=25)
        assert all("SRGBColorSpace" not in m["content"] for m in adk_mems)

        web_cms_search = await zep.search_memory_async(
            "Three.js washed-out albedo texture SRGBColorSpace",
            domain="web-cms",
            limit=5,
        )
        assert all("SRGBColorSpace" not in item["content"] for item in web_cms_search)
    finally:
        r.delete(mem_graph)
        r.delete(man_graph)
