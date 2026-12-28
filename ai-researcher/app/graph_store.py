import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import os
import json
import time
import atexit
import asyncio
import datetime
import urllib.request
from datetime import timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from dotenv import load_dotenv

# graphiti_core reads EMBEDDING_DIM and SEMAPHORE_LIMIT at import time, so the
# environment must be loaded before anything under graphiti_core is imported.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
os.environ.setdefault("SEMAPHORE_LIMIT", "2")


def _configure_hf_offline_fastpath() -> None:
    """Enables HF_HUB_OFFLINE=1 only when local BGE reranker weights already exist in cache.
    Fresh clones on a new workstation automatically stay online for the one-time download."""
    hf_cache = Path(
        os.environ.get("HUGGINGFACE_HUB_CACHE")
        or os.path.join(
            os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface")),
            "hub",
        )
    )
    has_cached_reranker = False
    if hf_cache.exists():
        for entry in hf_cache.glob("models--BAAI--bge-reranker*"):
            snapshots = entry / "snapshots"
            if snapshots.exists() and any(snapshots.iterdir()):
                has_cached_reranker = True
                break

    if has_cached_reranker:
        if os.environ.get("HF_HUB_OFFLINE", "1").strip() in {"1", "true", "yes"}:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
    else:
        # Allow first-time model download on a brand-new machine even if .env has HF_HUB_OFFLINE=1
        os.environ.pop("HF_HUB_OFFLINE", None)
        os.environ.pop("TRANSFORMERS_OFFLINE", None)


_configure_hf_offline_fastpath()

import openai
from graphiti_core import Graphiti
from graphiti_core.cross_encoder.bge_reranker_client import BGERerankerClient
from graphiti_core.cross_encoder.client import CrossEncoderClient
from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.llm_client.config import LLMConfig, ModelSize
from graphiti_core.llm_client.errors import EmptyResponseError, RateLimitError
from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
from graphiti_core.nodes import EpisodeType
from graphiti_core.search.search_config import (
    EdgeReranker,
    EdgeSearchConfig,
    EdgeSearchMethod,
    SearchConfig,
)

from .domains import (
    DEFAULT_DOMAIN,
    discover_domains,
    get_data_root,
    manuals_group_id,
    match_domain_folder_name,
    memory_group_id,
    search_reranker_var,
)
from .models import DocumentChunk

# --- Inference provider selection ---------------------------------------------
# 'ollama' (default): local gemma4 via Ollama, fully on-device.
# 'hf': Hugging Face Inference Providers via the OpenAI-compatible router
#       (https://router.huggingface.co/v1). Same extraction code path; the
#       embedder + reranker stay local on Ollama regardless of provider.
LLM_PROVIDER = os.environ.get("LOCAL_LLM_PROVIDER", "ollama").strip().lower()
HF_API_TOKEN = (
    os.environ.get("HF_HUB_API_TOKEN")
    or os.environ.get("HF_TOKEN")
    or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    or ""
).strip()

DEFAULT_OLLAMA_BASE = "http://localhost:11434/v1"
HF_ROUTER_BASE = "https://router.huggingface.co/v1"
DEFAULT_HF_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1214:cheapest"

if LLM_PROVIDER == "hf":
    BASE_URL = HF_ROUTER_BASE
    API_KEY = HF_API_TOKEN or os.environ.get("LOCAL_LLM_API_KEY", "").strip()
    LLM_MODEL = os.environ.get("HF_LLM_MODEL", DEFAULT_HF_MODEL).strip()
    INGESTION_MODEL = (os.environ.get("HF_INGESTION_MODEL", LLM_MODEL) or LLM_MODEL).strip()
else:  # 'ollama' (default, unchanged local behaviour)
    BASE_URL = os.environ.get("LOCAL_LLM_BASE_URL", DEFAULT_OLLAMA_BASE)
    API_KEY = os.environ.get("LOCAL_LLM_API_KEY", "ollama")
    LLM_MODEL = os.environ.get("LOCAL_LLM_MODEL", "gemma4:12b")
    INGESTION_MODEL = (os.environ.get("LOCAL_INGESTION_MODEL", LLM_MODEL) or LLM_MODEL).strip()

EMBEDDING_MODEL = os.environ.get("LOCAL_EMBEDDING_MODEL", "embeddinggemma-2:latest")
# Embedder is pinned to local Ollama by default so it never follows the LLM to a
# provider that has no embeddings endpoint (DeepSeek / HF router). Override with LOCAL_EMBEDDING_*.
EMBEDDING_BASE_URL = (os.environ.get("LOCAL_EMBEDDING_BASE_URL") or DEFAULT_OLLAMA_BASE).strip()
EMBEDDING_API_KEY = (os.environ.get("LOCAL_EMBEDDING_API_KEY") or "ollama").strip()
LLM_MAX_TOKENS = int(os.environ.get("LOCAL_LLM_MAX_TOKENS", "16384"))
EMBEDDING_DIM = int(os.environ.get("EMBEDDING_DIM", "768"))
SEMAPHORE_LIMIT = int(os.environ.get("SEMAPHORE_LIMIT", "2"))
REASONING_EFFORT = os.environ.get("LOCAL_LLM_REASONING_EFFORT", "none").strip()
# Separate knob for the QUERY/answer agent path (agent.py): ingestion stays "none"
# (fast, no <thought> loops) while ask_researcher answers can think harder ("medium"/"high").
QUERY_REASONING_EFFORT = os.environ.get("LOCAL_LLM_QUERY_REASONING_EFFORT", "medium").strip()
OLLAMA_KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "1h").strip()
OLLAMA_NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))

# Extraction-only overrides (keep_alive / num_ctx / repeat_penalty matter only for Ollama).
INGESTION_KEEP_ALIVE = (os.environ.get("LOCAL_INGESTION_KEEP_ALIVE", OLLAMA_KEEP_ALIVE) or OLLAMA_KEEP_ALIVE).strip()
INGESTION_NUM_CTX = int(os.environ.get("LOCAL_INGESTION_NUM_CTX", str(OLLAMA_NUM_CTX)))
INGESTION_MAX_TOKENS = int(os.environ.get("LOCAL_INGESTION_MAX_TOKENS", "2048"))
INGESTION_REPEAT_PENALTY = float(os.environ.get("LOCAL_INGESTION_REPEAT_PENALTY", "1.08"))

# Graph database backend. Both run locally in Docker (see docker-compose.yml).
#   falkordb - default; Graphiti's reference backend (multi-graph isolation per group_id)
#   neo4j    - fallback; point at Neo4j *Community* Edition (GPLv3), not Neo4j Desktop
GRAPH_BACKEND = os.environ.get("GRAPH_BACKEND", "falkordb").strip().lower()

# Automatic reranker selection:
#   auto          - default; uses fast 'rrf' (0ms) for smaller domains and upgrades
#                   automatically to GPU BGE 'cross_encoder' when a domain's ingested
#                   Episodic chunk count is >= SEARCH_RERANKER_AUTO_MIN_CHUNKS (default 2000).
#   rrf           - always use Reciprocal Rank Fusion (0ms extra latency)
#   cross_encoder - always use neural GPU BAAI/bge-reranker-v2-m3
SEARCH_RERANKER_AUTO_MIN_CHUNKS = int(
    os.environ.get("SEARCH_RERANKER_AUTO_MIN_CHUNKS", "2000")
)


def is_ollama_endpoint(base_url: str = BASE_URL, api_key: str = API_KEY) -> bool:
    return "11434" in (base_url or "") or (api_key or "").strip().lower() == "ollama"


def _ollama_native_base_url(base_url: str = BASE_URL) -> str:
    cleaned = (base_url or "http://localhost:11434/v1").rstrip("/")
    if cleaned.endswith("/v1"):
        cleaned = cleaned[:-3]
    return cleaned


_ingestion_model_active = False

# Lightweight token/cost accounting for hosted ingestion (set LOCAL_LOG_USAGE=1 to enable).
_usage_totals = {"prompt": 0, "completion": 0, "calls": 0, "cost": 0.0}


def _record_usage(response: Any) -> None:
    u = getattr(response, "usage", None)
    if not u:
        return
    pt = int(getattr(u, "prompt_tokens", 0) or 0)
    ct = int(getattr(u, "completion_tokens", 0) or 0)
    cost = 0.0
    try:
        cost = float(
            getattr(u, "cost", 0.0)
            or (getattr(u, "model_extra", None) or {}).get("cost", 0.0)
            or 0.0
        )
    except Exception:
        cost = 0.0
    _usage_totals["prompt"] += pt
    _usage_totals["completion"] += ct
    _usage_totals["cost"] += cost
    _usage_totals["calls"] += 1
    print(
        f"[Usage] call#{_usage_totals['calls']} prompt={pt} completion={ct} cost=${cost:.6f} | "
        f"TOTAL prompt={_usage_totals['prompt']} completion={_usage_totals['completion']} "
        f"cost=${_usage_totals['cost']:.4f}"
    )


def flush_falkordb_snapshot() -> None:
    """Triggers a non-blocking Redis BGSAVE on FalkorDB so completed chunks persist
    to disk immediately upon finish or Ctrl+C."""
    if "_store" in globals() and _store is not None:
        _store._episode_count_cache.clear()
    if GRAPH_BACKEND != "falkordb":
        return
    try:
        import redis

        host = os.environ.get("FALKORDB_HOST", "localhost")
        port = int(os.environ.get("FALKORDB_PORT", "6379"))
        password = os.environ.get("FALKORDB_PASSWORD") or None
        r = redis.Redis(host=host, port=port, password=password, socket_timeout=5)
        r.bgsave()
        print("[FalkorDB] Triggered RDB disk snapshot (BGSAVE) to persist ingested chunks.")
    except Exception as err:
        # BGSAVE returns an error only if another background save is already in progress
        if "already in progress" not in str(err).lower():
            print(f"[FalkorDB] Snapshot notice: {err}")


def unload_ingestion_and_restore_primary_models() -> None:
    """If a separate `INGESTION_MODEL` was configured, unloads it (`keep_alive=0`) and
    restores `LLM_MODEL` (`num_ctx=OLLAMA_NUM_CTX`). When `INGESTION_MODEL == LLM_MODEL`
    (pinned gemma4:12b mode), keeps `LLM_MODEL` warm in VRAM with zero model swapping."""
    global _ingestion_model_active
    _ingestion_model_active = False
    flush_falkordb_snapshot()

    if not is_ollama_endpoint():
        return

    if not INGESTION_MODEL or INGESTION_MODEL == LLM_MODEL:
        print(
            f"[Model Lifecycle] '{LLM_MODEL}' (num_ctx={OLLAMA_NUM_CTX}, keep_alive={OLLAMA_KEEP_ALIVE!r}) "
            "remains pinned on GPU (zero swap)."
        )
        return

    ollama_root = _ollama_native_base_url()
    try:
        print(f"[Model Lifecycle] Unloading ingestion model '{INGESTION_MODEL}' from VRAM (keep_alive=0)...")
        unload_req = urllib.request.Request(
            f"{ollama_root}/api/generate",
            data=json.dumps({"model": INGESTION_MODEL, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(unload_req, timeout=20) as resp:
            resp.read()
    except Exception as err:
        print(f"[Model Lifecycle] Warning unloading '{INGESTION_MODEL}': {err}")

    if LLM_MODEL and OLLAMA_KEEP_ALIVE:
        try:
            print(
                f"[Model Lifecycle] Restoring primary model '{LLM_MODEL}' "
                f"(num_ctx={OLLAMA_NUM_CTX}, keep_alive={OLLAMA_KEEP_ALIVE!r})..."
            )
            warm_req = urllib.request.Request(
                f"{ollama_root}/api/generate",
                data=json.dumps(
                    {
                        "model": LLM_MODEL,
                        "keep_alive": OLLAMA_KEEP_ALIVE,
                        "options": {"num_ctx": OLLAMA_NUM_CTX},
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(warm_req, timeout=60) as resp:
                resp.read()
        except Exception as err:
            print(f"[Model Lifecycle] Warning restoring '{LLM_MODEL}': {err}")

    if EMBEDDING_MODEL and OLLAMA_KEEP_ALIVE:
        try:
            emb_req = urllib.request.Request(
                f"{ollama_root}/api/embed",
                data=json.dumps(
                    {"model": EMBEDDING_MODEL, "input": "warmup", "keep_alive": OLLAMA_KEEP_ALIVE}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(emb_req, timeout=30) as resp:
                resp.read()
        except Exception:
            pass
    print(f"[Model Lifecycle] Active models restored to primary ({LLM_MODEL} + {EMBEDDING_MODEL}).")


def _atexit_cleanup() -> None:
    if _ingestion_model_active:
        unload_ingestion_and_restore_primary_models()


atexit.register(_atexit_cleanup)


def _build_clean_field_hint(response_model: Any) -> str:
    """Builds a concise top-level field specification WITHOUT Pydantic `$defs` meta-schemas
    so `json_object` fallback never causes local models to echo `{'$defs': ...}`."""
    if response_model is None or not hasattr(response_model, "model_json_schema"):
        return ""
    schema = response_model.model_json_schema()
    props = schema.get("properties") or {}
    defs = schema.get("$defs") or {}
    field_specs = []
    for key, spec in props.items():
        ftype = spec.get("type", "any")
        if ftype == "array":
            items = spec.get("items") or {}
            ref = items.get("$ref", "")
            if ref.startswith("#/$defs/"):
                ref_name = ref.split("/")[-1]
                sub_props = list(((defs.get(ref_name) or {}).get("properties") or {}).keys())
                field_specs.append(f'"{key}": [{{ {", ".join(repr(k) for k in sub_props)} }}]')
            else:
                item_t = items.get("type", "value")
                field_specs.append(f'"{key}": [<{item_t}>]')
        else:
            field_specs.append(f'"{key}": <{ftype}>')
    return "{ " + ", ".join(field_specs) + " }"


def _fill_missing_list_fields_and_dedupe(parsed: Dict[str, Any], response_model: Any) -> Dict[str, Any]:
    """Deduplicates repeated items in top-level lists and fills any trailing required list
    fields (such as `EdgeDuplicate.contradicted_facts = []`) cut off by max_tokens."""
    for k, v in list(parsed.items()):
        if isinstance(v, list):
            deduped = []
            seen = set()
            for elem in v:
                sig = json.dumps(elem, sort_keys=True) if isinstance(elem, (dict, list)) else repr(elem)
                if sig not in seen:
                    seen.add(sig)
                    deduped.append(elem)
            parsed[k] = deduped

    if response_model is not None and hasattr(response_model, "model_json_schema"):
        props = (response_model.model_json_schema().get("properties") or {})
        for field_name, spec in props.items():
            if field_name not in parsed and spec.get("type") == "array":
                parsed[field_name] = []
    return parsed


def _salvage_truncated_json(raw_text: str, response_model: Any) -> Optional[Dict[str, Any]]:
    """Recovers valid, deduplicated items when a local GBNF `json_schema` stream hits
    `max_tokens` inside a repeating JSON object array, primitive/int array, or string."""
    cleaned = raw_text.strip()
    if not cleaned.startswith("{"):
        return None

    # Case 1: Truncated inside a single-string object like `{"summary": "text...`
    if response_model is not None and hasattr(response_model, "model_fields"):
        fields = list(response_model.model_fields.keys())
        if fields == ["summary"] and '"summary"' in cleaned:
            candidate = cleaned.rstrip("\\") + '"}'
            try:
                parsed = json.loads(candidate)
                response_model.model_validate(parsed)
                return parsed
            except Exception:
                pass

    # Case 2: Truncated inside a top-level object array `{"edges": [ {...}, {...}, <cut>`
    search_end = len(cleaned)
    for _ in range(12):
        idx = cleaned.rfind("}", 0, search_end)
        if idx <= 0:
            break
        for suffix in ("]}", "] }"):
            candidate = cleaned[: idx + 1] + suffix
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    parsed = _fill_missing_list_fields_and_dedupe(parsed, response_model)
                    if response_model is not None and hasattr(response_model, "model_validate"):
                        response_model.model_validate(parsed)
                    return parsed
            except Exception:
                pass
        search_end = idx

    # Case 3: Truncated inside a primitive/int array `{"duplicate_facts": [0, 0, 0, <cut>`
    search_end = len(cleaned)
    for _ in range(12):
        comma_idx = cleaned.rfind(",", 0, search_end)
        if comma_idx <= 0:
            break
        candidate = cleaned[:comma_idx] + "]}"
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                parsed = _fill_missing_list_fields_and_dedupe(parsed, response_model)
                if response_model is not None and hasattr(response_model, "model_validate"):
                    response_model.model_validate(parsed)
                return parsed
        except Exception:
            pass
        search_end = comma_idx

    return None


class LocalOllamaClient(OpenAIGenericClient):
    """OpenAIGenericClient subclass with anti-repetition safeguards for local 4B/12B Ollama
    models: enforces reasoning_effort='none', repeat_penalty, bounded max_tokens, non-greedy
    json_object retry on GBNF truncation, and 1-prompt escalation to primary LLM_MODEL."""

    def __init__(
        self,
        config: LLMConfig,
        max_tokens: int = LLM_MAX_TOKENS,
        keep_alive_override: Optional[str] = None,
        num_ctx_override: Optional[int] = None,
        repeat_penalty: Optional[float] = None,
        fallback_model: Optional[str] = None,
    ):
        super().__init__(config=config, max_tokens=max_tokens)
        self._keep_alive = keep_alive_override if keep_alive_override is not None else OLLAMA_KEEP_ALIVE
        self._num_ctx = num_ctx_override
        self._repeat_penalty = repeat_penalty
        self._fallback_model = (
            fallback_model if fallback_model and fallback_model != config.model else None
        )

    async def _attempt_completion(
        self,
        *,
        target_model: str,
        openai_messages: List[Dict[str, str]],
        response_model: Any,
        max_tokens: int,
        temperature: float,
        use_json_object_fallback: bool,
        repeat_penalty: Optional[float],
    ) -> Dict[str, Any]:
        msgs = [dict(m) for m in openai_messages]
        if use_json_object_fallback:
            resp_format: Dict[str, Any] = {"type": "json_object"}
            if response_model is not None and msgs:
                hint_str = _build_clean_field_hint(response_model)
                msgs[-1] = {
                    "role": msgs[-1]["role"],
                    "content": (
                        msgs[-1]["content"]
                        + "\n\nRespond ONLY with a compact JSON data instance (NEVER output `$defs` or a JSON Schema) "
                        f"with this exact shape (keep lists concise, no duplicate items):\n{hint_str}"
                    ),
                }
        else:
            resp_format = self._build_response_format(response_model)

        create_kwargs: Dict[str, Any] = dict(
            model=target_model,
            messages=msgs,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=resp_format,
        )
        # reasoning_effort="none" disables thinking: for local Ollama reasoning models AND for
        # HF-router DeepSeek Flash, whose reasoning tokens otherwise consume the whole max_tokens
        # budget and return empty content (finish_reason='length'). Providers that ignore it are unaffected.
        if REASONING_EFFORT and (is_ollama_endpoint() or LLM_PROVIDER == "hf"):
            create_kwargs["reasoning_effort"] = REASONING_EFFORT
        if is_ollama_endpoint():
            extra_body: Dict[str, Any] = {}
            if self._keep_alive:
                extra_body["keep_alive"] = self._keep_alive
            options: Dict[str, Any] = {}
            if self._num_ctx:
                options["num_ctx"] = self._num_ctx
            if repeat_penalty is not None and repeat_penalty > 0:
                options["repeat_penalty"] = repeat_penalty
            if options:
                extra_body["options"] = options
            if extra_body:
                create_kwargs["extra_body"] = extra_body

        response = await self.client.chat.completions.create(**create_kwargs)
        if os.environ.get("LOCAL_LOG_USAGE"):
            _record_usage(response)
        choice = response.choices[0]
        result = choice.message.content or ""
        if not result:
            raise EmptyResponseError(
                f"LLM ({target_model}) returned an empty response (finish_reason={choice.finish_reason!r})"
            )
        stripped = self._strip_code_fences(result)
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            salvaged = _salvage_truncated_json(stripped, response_model)
            if salvaged is not None:
                print(
                    f"[JSON Salvage] Recovered & deduplicated truncated JSON output from {target_model} "
                    f"(len={len(stripped)} chars) with 0 retries!"
                )
                return salvaged
            if os.environ.get("LOCAL_DEBUG_DUMP_BAD_JSON"):
                try:
                    dump_path = Path(os.environ["LOCAL_DEBUG_DUMP_BAD_JSON"])
                    with open(dump_path, "a", encoding="utf-8") as fh:
                        fh.write(
                            f"\n===== model={target_model} schema={getattr(response_model, '__name__', None)} "
                            f"finish_reason={choice.finish_reason!r} len={len(stripped)} =====\n{stripped}\n"
                        )
                except Exception:
                    pass
            raise
        if response_model is not None and hasattr(response_model, "model_validate"):
            # Validate structure early so invalid json_object schemas trigger the escalation ladder
            response_model.model_validate(parsed)
        return parsed

    async def _generate_response(
        self,
        messages,
        response_model=None,
        max_tokens: int = LLM_MAX_TOKENS,
        model_size: ModelSize = ModelSize.medium,
        *,
        model: str | None = None,
    ):
        openai_messages: List[Dict[str, str]] = []
        for m in messages:
            m.content = self._clean_input(m.content)
            if m.role == "user":
                openai_messages.append({"role": "user", "content": m.content})
            elif m.role == "system":
                openai_messages.append({"role": "system", "content": m.content})

        primary_target = model or self.model
        effective_max = min(max_tokens, self.max_tokens)

        # Pin a single model (zero mid-chunk model swapping!):
        #   1) target_model + json_schema + temp=self.temperature + repeat_penalty (1.08) + salvage on truncation
        #   2) target_model + json_object (clean field skeleton, NO $defs!) + temp=0.30 + repeat_penalty=1.18
        # Provider-aware structured-output strategy:
        #  - ollama/local: try native json_schema first (server-enforced), then fall back
        #    to json_object + schema hint.
        #  - hf/remote: go straight to json_object + schema hint. The HF router's providers
        #    (e.g. DeepSeek-V4.1-Flash) reliably support json_object but not always the
        #    non-strict json_schema payload, so this avoids a guaranteed-failing first attempt.
        if LLM_PROVIDER == "hf":
            attempts = [
                (primary_target, self.temperature, True, self._repeat_penalty, effective_max),
                (
                    primary_target,
                    0.30,
                    True,
                    max(self._repeat_penalty or 1.08, 1.18),
                    effective_max,
                ),
            ]
        else:
            attempts = [
                (primary_target, self.temperature, False, self._repeat_penalty, effective_max),
                (
                    primary_target,
                    0.30,
                    True,
                    max(self._repeat_penalty or 1.08, 1.18),
                    effective_max,
                ),
            ]

        last_err: Optional[Exception] = None
        for idx, (t_model, temp, use_json_obj, rep_pen, m_tok) in enumerate(attempts, start=1):
            try:
                return await self._attempt_completion(
                    target_model=t_model,
                    openai_messages=openai_messages,
                    response_model=response_model,
                    max_tokens=m_tok,
                    temperature=temp,
                    use_json_object_fallback=use_json_obj,
                    repeat_penalty=rep_pen,
                )
            except openai.RateLimitError as e:
                raise RateLimitError from e
            except (asyncio.CancelledError, KeyboardInterrupt):
                raise
            except Exception as e:
                last_err = e
                mode_lbl = "json_object" if use_json_obj else "json_schema"
                if idx < len(attempts):
                    next_model, next_temp, next_obj, _, _ = attempts[idx]
                    next_mode = "json_object" if next_obj else "json_schema"
                    print(
                        f"[Anti-Loop Retry {idx}/{len(attempts)-1}] {t_model} ({mode_lbl}, temp={temp}) "
                        f"failed ({type(e).__name__}: {str(e)[:120]}); "
                        f"retrying immediately with {next_model} ({next_mode}, temp={next_temp})..."
                    )
                else:
                    print(f"Error in generating LLM response after {len(attempts)} stage(s): {e}")
                    raise last_err from e


class LazyBGERerankerClient(CrossEncoderClient):
    """Lazily loads `BAAI/bge-reranker-v2-m3` (~1.2 GB VRAM) only when `rank()` is invoked.
    Prevents CLI ingestion and metadata scripts from allocating duplicate GPU rerankers
    alongside Ollama models on 16 GB GPUs."""

    def __init__(self):
        self._inner: Optional[BGERerankerClient] = None
        self.last_rank_ms: float = 0.0
        self.total_calls: int = 0

    async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
        if not passages:
            self.last_rank_ms = 0.0
            return []
        t0 = time.perf_counter()
        if self._inner is None:
            print("[Reranker] Lazily loading BAAI/bge-reranker-v2-m3 onto device...")
            self._inner = BGERerankerClient()
        ranked = await self._inner.rank(query, passages)
        self.last_rank_ms = (time.perf_counter() - t0) * 1000.0
        self.total_calls += 1
        return ranked


def compact_query_for_falkor_bm25(query: str, max_terms: int = 56) -> tuple[str, bool]:
    """Compacts pasted stack traces / >56-token queries so FalkorDB's `MAX_QUERY_LENGTH=128`
    (`len(' | '.join(words).split(' ')) + len(group_ids) < 128`) never silently drops BM25."""
    import re as _re

    tokens = _re.sub(r"[^a-zA-Z0-9]+", " ", query or "").split()
    if len(tokens) <= max_terms:
        return query, False

    seen: Set[str] = set()
    kept: List[str] = []
    for tok in tokens:
        low = tok.lower()
        # Skip single-character noise and pure line numbers in stack traces first
        if len(low) <= 1 or low.isdigit():
            continue
        if low not in seen:
            seen.add(low)
            kept.append(tok)
            if len(kept) >= max_terms:
                break
    if not kept:
        kept = tokens[:max_terms]
    return " ".join(kept), True


def ensure_falkordb_large_graph_config(
    host: str = "localhost",
    port: int = 6379,
    password: Optional[str] = None,
    timeout_ms: int = 60000,
    max_queued_queries: int = 200,
) -> Dict[str, Any]:
    """Ensures FalkorDB runtime query timeout and queue depth are sized for 5,000-chunk
    cosine similarity scans (re-applied automatically after container/host restarts)."""
    info: Dict[str, Any] = {"timeout_ms": None, "max_queued_queries": None}
    try:
        import redis

        r = redis.Redis(host=host, port=port, password=password, socket_timeout=5)
        cur_t = r.execute_command("GRAPH.CONFIG", "GET", "TIMEOUT")
        cur_q = r.execute_command("GRAPH.CONFIG", "GET", "MAX_QUEUED_QUERIES")
        t_val = int(cur_t[1]) if isinstance(cur_t, (list, tuple)) and len(cur_t) > 1 else 0
        q_val = int(cur_q[1]) if isinstance(cur_q, (list, tuple)) and len(cur_q) > 1 else 0
        if t_val < timeout_ms:
            r.execute_command("GRAPH.CONFIG", "SET", "TIMEOUT", timeout_ms)
            t_val = timeout_ms
        if q_val < max_queued_queries:
            r.execute_command("GRAPH.CONFIG", "SET", "MAX_QUEUED_QUERIES", max_queued_queries)
            q_val = max_queued_queries
        info["timeout_ms"] = t_val
        info["max_queued_queries"] = q_val
    except Exception as err:
        print(f"[FalkorDB] Runtime config check notice: {err}")
    return info


def build_driver():
    """Returns (graphiti graph driver, human-readable location) for GRAPH_BACKEND."""
    if GRAPH_BACKEND == "falkordb":
        from graphiti_core.driver.falkordb_driver import FalkorDriver

        host = os.environ.get("FALKORDB_HOST", "localhost")
        port = int(os.environ.get("FALKORDB_PORT", "6379"))
        password = os.environ.get("FALKORDB_PASSWORD") or None
        default_db = os.environ.get("FALKORDB_DATABASE", "default_db").strip() or "default_db"
        ensure_falkordb_large_graph_config(host=host, port=port, password=password)
        driver = FalkorDriver(
            host=host,
            port=port,
            username=os.environ.get("FALKORDB_USERNAME") or None,
            password=password,
            database=default_db,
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
        self._initialized_groups: Set[str] = set()
        self._group_drivers: Dict[str, Any] = {}
        self._episode_count_cache: Dict[str, int] = {}
        self._bound_loop: Optional[asyncio.AbstractEventLoop] = None
        self._reranker = LazyBGERerankerClient()
        self.last_search_telemetry: Dict[str, Any] = {}
        self.search_telemetry_log: List[Dict[str, Any]] = []
        self.uri = ""
        self._build_graphiti_client(log_banner=True)

    def _build_graphiti_client(self, log_banner: bool = False) -> None:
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
                api_key=EMBEDDING_API_KEY,
                base_url=EMBEDDING_BASE_URL,
                embedding_model=EMBEDDING_MODEL,
                embedding_dim=EMBEDDING_DIM,
            )
        )

        self.client = Graphiti(
            graph_driver=graph_driver,
            llm_client=LocalOllamaClient(
                config=llm_config,
                max_tokens=LLM_MAX_TOKENS,
                num_ctx_override=OLLAMA_NUM_CTX,
                repeat_penalty=INGESTION_REPEAT_PENALTY,
            ),
            embedder=embedder,
            cross_encoder=self._reranker,
            max_coroutines=SEMAPHORE_LIMIT,
        )
        if log_banner:
            print(
                f"Graphiti configured: backend={self.backend} at {self.uri}; "
                f"provider={LLM_PROVIDER!r} inference at {BASE_URL} ({LLM_MODEL}); "
                f"embedder={EMBEDDING_MODEL} @ {EMBEDDING_BASE_URL}; "
                f"hf_offline={os.environ.get('HF_HUB_OFFLINE', '0')!r}, reasoning_effort={REASONING_EFFORT!r}, "
                f"max_tokens={LLM_MAX_TOKENS}, max_coroutines={SEMAPHORE_LIMIT}."
            )

    def _ensure_active_loop(self) -> None:
        """Rebinds async Redis/HTTP pools cleanly if a previous asyncio event loop was closed
        (e.g., across sequential `asyncio.run()` calls or `pytest-asyncio` function loops)
        while preserving `self._reranker` in GPU VRAM."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._bound_loop is None:
            self._bound_loop = loop
            return
        if self._bound_loop is not loop:
            self._bound_loop = loop
            self._initialized_groups.clear()
            self._group_drivers.clear()
            self._episode_count_cache.clear()
            self._build_graphiti_client(log_banner=False)

    def describe(self, domain: Optional[str] = None) -> str:
        """Backend-neutral location string for logs."""
        if domain:
            return f"{self.backend} @ {self.uri} [domain={domain} -> graph={manuals_group_id(domain)}]"
        return f"{self.backend} @ {self.uri}"

    def _driver_for_group(self, group_id: Optional[str] = None):
        """Returns a cached driver scoped to group_id (separate FalkorDB graph, shared connection)."""
        self._ensure_active_loop()
        if not self.client:
            return None
        base_driver = self.client.driver
        if not group_id:
            return base_driver
        if self.backend == "falkordb" and group_id != getattr(base_driver, "_database", None):
            if group_id not in self._group_drivers:
                self._group_drivers[group_id] = base_driver.clone(database=group_id)
            return self._group_drivers[group_id]
        return base_driver

    async def setup_schema(self, group_id: Optional[str] = None):
        """Creates the Graphiti range and fulltext indices on the target graph (cached per process)."""
        self._ensure_active_loop()
        if not self.client:
            return
        cache_key = group_id or "__default__"
        if cache_key in self._initialized_groups:
            return
        driver = self._driver_for_group(group_id)
        init_task = getattr(driver, "_init_task", None)
        if init_task is not None and not init_task.done():
            await init_task
        else:
            await driver.build_indices_and_constraints()
        self._initialized_groups.add(cache_key)

    async def _resolve_reranker_mode(
        self, gid: str, requested_mode: Optional[str] = None
    ) -> tuple[str, str, Optional[int]]:
        """Resolves `(requested_mode, effective_mode, domain_episode_count)`.

        In `'auto'` mode (default), domains with `>= SEARCH_RERANKER_AUTO_MIN_CHUNKS`
        (default 2,000) ingested chunks automatically use `'cross_encoder'`
        (`BAAI/bge-reranker-v2-m3`), while smaller domains use `'rrf'` (0 ms overhead).
        """
        raw_mode = (
            requested_mode
            or search_reranker_var.get()
            or os.environ.get("SEARCH_RERANKER_MODE", "auto")
            or "auto"
        ).strip().lower()

        if raw_mode in {"cross_encoder", "cross-encoder", "bge", "neural"}:
            return raw_mode, "cross_encoder", self._episode_count_cache.get(gid)
        if raw_mode == "rrf":
            return "rrf", "rrf", self._episode_count_cache.get(gid)

        # Default 'auto' rule: fast cached episode count lookup (<2ms once per domain)
        ep_count = self._episode_count_cache.get(gid)
        if ep_count is None:
            ep_count = await self.count_episodes(gid)
            self._episode_count_cache[gid] = ep_count

        threshold = int(
            os.environ.get(
                "SEARCH_RERANKER_AUTO_MIN_CHUNKS",
                str(SEARCH_RERANKER_AUTO_MIN_CHUNKS),
            )
        )
        eff_mode = "cross_encoder" if ep_count >= threshold else "rrf"
        return "auto", eff_mode, ep_count

    async def search(
        self,
        query: str,
        domain: str = DEFAULT_DOMAIN,
        num_results: int = 10,
        reranker_mode: Optional[str] = None,
    ):
        """Hybrid (semantic + BM25 + graph) search strictly isolated to `domain`'s manual graph.

        Supports `reranker_mode='auto'` (default: `'cross_encoder'` for large domains
        `>= SEARCH_RERANKER_AUTO_MIN_CHUNKS` chunks, `'rrf'` for smaller domains),
        `'rrf'`, or `'cross_encoder'`.
        """
        if not self.client:
            return []
        gid = manuals_group_id(domain)
        await self.setup_schema(gid)

        req_mode, eff_mode, ep_count = await self._resolve_reranker_mode(gid, reranker_mode)
        use_cross_encoder = eff_mode == "cross_encoder"

        bm25_query, clamped = compact_query_for_falkor_bm25(query)
        t0 = time.perf_counter()
        self._reranker.last_rank_ms = 0.0

        query_vec: Optional[List[float]] = None
        if clamped and getattr(self.client, "embedder", None) is not None:
            # Embed the full natural-language stack trace/question while passing compacted BM25 terms
            query_vec = await self.client.embedder.create(input_data=(query or "")[:2000])

        if use_cross_encoder or clamped:
            cfg = SearchConfig(
                edge_config=EdgeSearchConfig(
                    search_methods=[
                        EdgeSearchMethod.bm25,
                        EdgeSearchMethod.cosine_similarity,
                    ],
                    reranker=(
                        EdgeReranker.cross_encoder
                        if use_cross_encoder
                        else EdgeReranker.rrf
                    ),
                ),
                limit=num_results,
            )
            search_res = await self.client.search_(
                bm25_query,
                config=cfg,
                group_ids=[gid],
                query_vector=query_vec,
            )
            edges = list(search_res.edges or [])
        else:
            edges = await self.client.search(
                bm25_query, group_ids=[gid], num_results=num_results
            )

        total_ms = (time.perf_counter() - t0) * 1000.0
        rerank_ms = self._reranker.last_rank_ms if use_cross_encoder else 0.0
        telemetry = {
            "domain": domain,
            "group_id": gid,
            "requested_reranker_mode": req_mode,
            "reranker_mode": eff_mode,
            "domain_episode_count": ep_count,
            "search_ms": round(total_ms, 2),
            "db_retrieval_ms": round(max(0.0, total_ms - rerank_ms), 2),
            "reranker_ms": round(rerank_ms, 2),
            "num_results": len(edges),
            "query_clamped": clamped,
        }
        self.last_search_telemetry = telemetry
        self.search_telemetry_log.append(telemetry)
        if len(self.search_telemetry_log) > 200:
            self.search_telemetry_log = self.search_telemetry_log[-200:]
        return edges

    async def get_existing_episode_names(self, group_id: Optional[str] = None) -> Set[str]:
        """Returns the set of Episodic node names already present in the specified graph partition."""
        if not self.client:
            return set()
        try:
            driver = self._driver_for_group(group_id)
            if self.backend == "neo4j" and group_id:
                records, _, _ = await driver.execute_query(
                    "MATCH (e:Episodic {group_id: $group_id}) RETURN e.name AS name",
                    group_id=group_id,
                )
            else:
                records, _, _ = await driver.execute_query(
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
            print(f"Warning: could not query existing episode names for {group_id!r}: {e}")
            return set()

    async def count_episodes(self, group_id: str) -> int:
        """Fast Cypher count of Episodic nodes in `group_id` (<2ms, zero LLM calls)."""
        if not self.client:
            return 0
        try:
            driver = self._driver_for_group(group_id)
            if self.backend == "neo4j":
                records, _, _ = await driver.execute_query(
                    "MATCH (e:Episodic {group_id: $group_id}) RETURN count(e) AS cnt",
                    group_id=group_id,
                )
            else:
                records, _, _ = await driver.execute_query(
                    "MATCH (e:Episodic) RETURN count(e) AS cnt"
                )
            if records:
                val = records[0].get("cnt", 0) if hasattr(records[0], "get") else 0
                return int(val or 0)
            return 0
        except Exception:
            return 0

    async def get_domain_inventory(
        self,
        data_root: Optional[Path] = None,
        domain: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Builds an instant metadata inventory across domains, manuals, and isolated memory graphs."""
        from .ingestion import scan_markdown_chunks

        root = data_root or get_data_root()
        all_domain_dirs = discover_domains(root)
        if domain:
            canonical = match_domain_folder_name(domain, root)
            target_dirs = [d for d in all_domain_dirs if d.name == canonical]
            if not target_dirs:
                cand = root / canonical
                if cand.exists():
                    target_dirs = [cand]
        else:
            target_dirs = all_domain_dirs

        inventory: List[Dict[str, Any]] = []
        for dom_dir in target_dirs:
            dom_name = dom_dir.name
            man_gid = manuals_group_id(dom_name)
            mem_gid = memory_group_id(dom_name)

            existing_names = await self.get_existing_episode_names(group_id=man_gid)
            memory_count = await self.count_episodes(mem_gid)

            manual_subdirs = sorted(
                [m for m in dom_dir.iterdir() if m.is_dir() and not m.name.startswith(".")],
                key=lambda p: p.name.lower(),
            )
            manuals_info: List[Dict[str, Any]] = []
            dom_total_chunks = 0
            dom_ingested_chunks = 0
            dom_files = 0

            for man_dir in manual_subdirs:
                chunks = scan_markdown_chunks(
                    data_dir=str(man_dir), domain_root=str(dom_dir), quiet=True
                )
                files_count = len({c.metadata.get("rel_path") for c in chunks})
                ingested_count = 0
                for c in chunks:
                    source_name = c.metadata.get("source", "unknown")
                    rel_path = c.metadata.get("rel_path", source_name)
                    idx = c.metadata.get("chunk_index", 0)
                    if (
                        f"doc_{source_name}_{idx}" in existing_names
                        or f"doc_{rel_path}_{idx}" in existing_names
                    ):
                        ingested_count += 1

                manuals_info.append(
                    {
                        "manual": man_dir.name,
                        "files": files_count,
                        "total_chunks": len(chunks),
                        "ingested_chunks": ingested_count,
                    }
                )
                dom_files += files_count
                dom_total_chunks += len(chunks)
                dom_ingested_chunks += ingested_count

            inventory.append(
                {
                    "domain": dom_name,
                    "manuals_graph": man_gid,
                    "memory_graph": mem_gid,
                    "manual_folders_count": len(manual_subdirs),
                    "total_files": dom_files,
                    "total_chunks": dom_total_chunks,
                    "ingested_chunks": dom_ingested_chunks,
                    "memory_episodes": memory_count,
                    "manuals": manuals_info,
                }
            )
        return inventory

    async def store_chunks(
        self,
        chunks: List[DocumentChunk],
        domain: str = DEFAULT_DOMAIN,
        skip_existing: bool = True,
    ):
        """Appends document chunks strictly into `domain`'s isolated manual graph."""
        if not self.client:
            print(f"[MOCK] Storing {len(chunks)} chunks in Graphiti (domain={domain})...")
            return

        man_gid = manuals_group_id(domain)
        await self.setup_schema(man_gid)

        valid_chunks = [chunk for chunk in chunks if chunk.content.strip()]
        existing_names = (
            await self.get_existing_episode_names(group_id=man_gid)
            if skip_existing
            else set()
        )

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
            print(f"Skipped {skipped} already-ingested chunk(s) found in {self.describe(domain)}.")
        if total == 0:
            print(f"All chunks in this folder are already ingested in domain '{domain}' ({man_gid})!")
            return

        concurrency = int(os.environ.get("INGEST_CONCURRENCY", "1"))
        print(
            f"Appending {total} new chunk(s) into domain '{domain}' "
            f"(graph={man_gid}, extraction_model={INGESTION_MODEL!r}, "
            f"num_ctx={INGESTION_NUM_CTX}, INGEST_CONCURRENCY={concurrency})..."
        )

        # Build an ingestion-scoped Graphiti client using INGESTION_MODEL (e.g. qwen3.5:4b)
        # while sharing the exact same driver, embedder, and GPU reranker (0 extra reranker VRAM).
        global _ingestion_model_active
        _ingestion_model_active = True

        ingest_llm_config = LLMConfig(
            api_key=API_KEY,
            base_url=BASE_URL,
            model=INGESTION_MODEL,
            small_model=INGESTION_MODEL,
            temperature=0,
            max_tokens=INGESTION_MAX_TOKENS,
        )
        ingest_graphiti = Graphiti(
            graph_driver=self.client.driver,
            llm_client=LocalOllamaClient(
                config=ingest_llm_config,
                max_tokens=INGESTION_MAX_TOKENS,
                keep_alive_override=INGESTION_KEEP_ALIVE,
                num_ctx_override=INGESTION_NUM_CTX,
                repeat_penalty=INGESTION_REPEAT_PENALTY,
                fallback_model=LLM_MODEL,
            ),
            embedder=self.client.embedder,
            cross_encoder=self.client.cross_encoder,
            max_coroutines=SEMAPHORE_LIMIT,
        )

        sem = asyncio.Semaphore(concurrency)
        completed = 0
        failed = 0
        start_time = time.time()

        async def process_chunk(chunk, episode_name: str, rel_path: str):
            nonlocal completed, failed
            async with sem:
                t0 = time.time()
                try:
                    await ingest_graphiti.add_episode(
                        name=episode_name,
                        episode_body=chunk.content,
                        source=EpisodeType.text,
                        reference_time=datetime.datetime.now(timezone.utc),
                        source_description=f"[{domain}] Ingested from {rel_path}",
                        group_id=man_gid,
                    )
                    completed += 1
                    dt = time.time() - t0
                    elapsed = time.time() - start_time
                    rate = completed / elapsed if elapsed > 0 else 0
                    eta_min = ((total - completed - failed) / rate / 60) if rate > 0 else 0
                    print(
                        f"[{completed}/{total}] ({domain} | {INGESTION_MODEL}) Ingested {episode_name} "
                        f"({dt:.1f}s | elapsed {elapsed/60:.1f}m | ETA {eta_min:.1f}m)"
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    failed += 1
                    print(f"[ERROR {failed}] Failed chunk {episode_name} in {domain}: {e}")

        try:
            tasks = [process_chunk(c, ep_name, r_path) for (c, ep_name, r_path) in pending_chunks]
            if tasks:
                await asyncio.gather(*tasks)
        except (KeyboardInterrupt, asyncio.CancelledError):
            print(
                f"\n[Interrupted] Stopping ingestion cleanly after {completed}/{total} newly appended chunk(s) "
                f"(all {completed} completed chunks are safely persisted in '{man_gid}')!"
            )
            raise
        finally:
            self._episode_count_cache.pop(man_gid, None)
            print(
                f"Ingestion summary for domain '{domain}' ({man_gid}): "
                f"{completed}/{total} newly appended, {skipped} previously ingested, {failed} failed."
            )
            unload_ingestion_and_restore_primary_models()

    async def close(self):
        if self.client and hasattr(self.client, "close"):
            try:
                await self.client.close()
            except Exception:
                pass


_store = None


def get_store() -> GraphitiStore:
    """One shared store singleton: reuses the single 1.1 GB GPU reranker and Redis pool across all domains."""
    global _store
    if _store is None:
        _store = GraphitiStore()
    return _store


if __name__ == "__main__":
    print("Testing Graphiti connection...")
    store = get_store()
    asyncio.run(store.setup_schema(manuals_group_id(DEFAULT_DOMAIN)))
