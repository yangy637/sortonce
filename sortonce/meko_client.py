"""Meko Cloud client over MCP (streamable HTTP, JSON-RPC 2.0).

Tool names and argument names verified against the official Meko docs
(https://docs.mekodata.ai/reference/mcp-server/, checked 2026-12-22):
context_search, conversation_create, conversation_add_message,
track_token_usage, memory_add, memory_search, memory_get_all,
memory_promote, knowledgebase_search, knowledgebase_upload_document,
knowledgebase_document_status, datapack_search, datapack_create,
artifact_put, artifact_get, selflearning_status.

Endpoint: https://mcp.mekodata.ai/mcp
Auth: Authorization: Bearer <MEKO_API_KEY> plus a User-Agent header
(both required by Meko Cloud). No general-purpose Python SDK exists, so
this is a small stdlib-only MCP client.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.request
import uuid

MCP_URL = "https://mcp.mekodata.ai/mcp"
USER_AGENT = "sortonce/0.1 (ContextCon hackathon)"


class MekoError(RuntimeError):
    pass


def _find_first(obj, keys):
    """Depth-first search for the first value under any of `keys`."""
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k]:
                return obj[k]
        for v in obj.values():
            found = _find_first(v, keys)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_first(v, keys)
            if found:
                return found
    return None


def _extract_hits(payload) -> list:
    """Normalise a search response into [{id, text, score}] defensively.

    Shapes verified live against Meko Cloud (2026-12-22):
    memory_get_all -> {"memories": [...]};
    context_search -> {"results": {"memory": [...],
    "knowledge_base": [...], "conversation": {"hits": [...]}}}.
    Field naming for the text body varies by bucket, so accept variants.
    """
    results = None
    if isinstance(payload, dict):
        for key in ("results", "memories", "hits", "items", "chunks"):
            if isinstance(payload.get(key), list):
                results = payload[key]
                break
        if results is None and isinstance(payload.get("data"), dict):
            return _extract_hits(payload["data"])
    if results is None:
        return []
    hits = []
    for item in results:
        if not isinstance(item, dict):
            continue
        text = None
        # Live-verified: memory bodies under "data" (memory_get_all) or
        # "memory" (search), knowledge chunks under "chunk_text".
        for key in ("data", "chunk_text", "text", "content", "memory",
                    "chunk", "snippet", "document_text"):
            if isinstance(item.get(key), str) and item[key].strip():
                text = item[key]
                break
        if text is None:
            continue
        hits.append({
            "id": item.get("id") or item.get("memory_id")
                  or item.get("document_id") or "",
            "text": text,
            "score": item.get("score", item.get(
                "rerank_score", item.get("raw_similarity_score", 0))),
        })
    return hits


class MekoBackend:
    """Same method surface as LocalBackend, backed by Meko Cloud MCP."""

    name = "Meko Cloud (https://mcp.mekodata.ai/mcp)"

    def __init__(self, api_key: str | None = None,
                 datapack_id: str | None = None,
                 auth_hook=None) -> None:
        """auth_hook, when given, is called with each urllib Request to
        attach credentials (e.g. a credential-exchange surrogate) instead
        of a raw MEKO_API_KEY bearer token. Judges use the env key path."""
        self.api_key = api_key or os.environ.get("MEKO_API_KEY", "")
        self.auth_hook = auth_hook
        if not self.api_key and auth_hook is None:
            raise MekoError("MEKO_API_KEY is not set")
        self.datapack_id = datapack_id or os.environ.get("MEKO_DATAPACK_ID")
        self.conversation_id = None
        self._bootstrap_conversation_id = None
        # Live-verified: a conversation belongs to the agent that created
        # it; add_message with another agent_id is rejected
        # (agent_id_mismatch). Each agent therefore gets its own
        # conversation in the same datapack, linked by session naming.
        self._conversations_by_agent = {}
        self._main_session_id = None
        self._session_id = None
        self._rpc_id = 0
        self._initialized = False

    # -- transport --------------------------------------------------------
    def _post(self, payload: dict) -> dict | None:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(MCP_URL, data=body, method="POST")
        if self.auth_hook is not None:
            self.auth_hook(req)
        else:
            req.add_header("Authorization", f"Bearer {self.api_key}")
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json, text/event-stream")
        if self._session_id:
            req.add_header("Mcp-Session-Id", self._session_id)

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise MekoError("MCP endpoint redirected; refusing")

        opener = urllib.request.build_opener(_NoRedirect())
        with opener.open(req, timeout=60) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            raw = resp.read().decode("utf-8", errors="replace")
        if not raw.strip():
            return None
        if "text/event-stream" in raw or raw.lstrip().startswith("event:"):
            # SSE framing: take the last data: line carrying JSON-RPC
            parsed = None
            for line in raw.splitlines():
                if line.startswith("data:"):
                    try:
                        parsed = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
            return parsed
        return json.loads(raw)

    def _rpc(self, method: str, params: dict) -> dict:
        self._rpc_id += 1
        resp = self._post({
            "jsonrpc": "2.0", "id": self._rpc_id,
            "method": method, "params": params,
        })
        if resp is None:
            raise MekoError(f"empty response for {method}")
        if "error" in resp:
            raise MekoError(f"{method} failed: {resp['error']}")
        return resp.get("result", {})

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        self._rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "sortonce", "version": "0.1"},
        })
        self._post({"jsonrpc": "2.0",
                    "method": "notifications/initialized", "params": {}})
        self._initialized = True

    def call_tool(self, name: str, arguments: dict):
        """Call one Meko MCP tool; return its parsed payload."""
        self._ensure_initialized()
        result = self._rpc("tools/call",
                           {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise MekoError(f"tool {name} error: {result}")
        payload = None
        if isinstance(result.get("structuredContent"), (dict, list)):
            payload = result["structuredContent"]
        else:
            for block in result.get("content", []):
                if block.get("type") == "text":
                    try:
                        payload = json.loads(block["text"])
                    except (json.JSONDecodeError, KeyError):
                        payload = {"text": block.get("text", "")}
                    break
        if payload is None:
            payload = result
        # Live-verified: tool errors also arrive as a plain payload
        # {"error": "...", "detail": "..."} with isError=false.
        if isinstance(payload, dict) and isinstance(
                payload.get("error"), str) and payload["error"]:
            raise MekoError(
                f"tool {name} error: {payload['error']}: "
                f"{payload.get('detail', '')}".rstrip(": "))
        return payload

    def _dp(self, args: dict) -> dict:
        """Inject datapack_id and conversation_id.

        Live-verified 2026-12-22: nearly every tool (memory_*, context_
        search, knowledgebase_*, artifact_*, even datapack_search)
        requires conversation_id for trace nesting and returns
        {"error": "conversation_id_required"} without it.
        """
        if self.datapack_id:
            args.setdefault("datapack_id", self.datapack_id)
        cid = self.conversation_id or self._bootstrap_conversation_id
        if cid:
            args.setdefault("conversation_id", cid)
        return args

    def _datapack_only(self, args: dict) -> dict:
        """conversation_create rejects a conversation_id argument
        (live-verified pydantic validation error)."""
        if self.datapack_id:
            args.setdefault("datapack_id", self.datapack_id)
        return args

    def _bootstrap(self) -> str:
        """A conversation in the default datapack, for datapack lookup
        before the demo conversation exists."""
        if not self._bootstrap_conversation_id:
            resp = self.call_tool("conversation_create", {
                "agent_id": "sortonce-bootstrap",
                "session_id": "sortonce-bootstrap-session",
                "title": "SortOnce bootstrap (datapack lookup)",
            })
            cid = _find_first(resp, ["conversation_id", "id"])
            if not cid:
                raise MekoError(f"bootstrap conversation failed: {resp}")
            self._bootstrap_conversation_id = cid
        return self._bootstrap_conversation_id

    # -- datapack ---------------------------------------------------------
    def ensure_datapack(self, name: str) -> str:
        if self.datapack_id:
            return self.datapack_id
        self._bootstrap()
        found = self.call_tool("datapack_search",
                               self._dp({"name": name, "limit": 5}))
        # Live shape: {"datapacks": [{"datapack_id": ..., 
        # "datapack_name": ...}]}. Only trust an exact name match.
        if isinstance(found, dict):
            for entry in found.get("datapacks", []):
                if isinstance(entry, dict) and \
                        entry.get("datapack_name") == name:
                    self.datapack_id = entry["datapack_id"]
                    return self.datapack_id
        created = self.call_tool("datapack_create",
                                 self._dp({"name": name}))
        dp_id = _find_first(created, ["datapack_id", "id"])
        if not dp_id:
            raise MekoError(f"datapack_create returned no id: {created}")
        self.datapack_id = dp_id
        return dp_id

    # -- conversations ----------------------------------------------------
    def conversation_create(self, agent_id, session_id, title):
        resp = self.call_tool("conversation_create", self._datapack_only({
            "agent_id": agent_id, "session_id": session_id, "title": title,
        }))
        cid = _find_first(resp, ["conversation_id", "id"])
        if not cid:
            raise MekoError(f"conversation_create returned no id: {resp}")
        self.conversation_id = cid
        self._main_session_id = session_id
        self._conversations_by_agent[agent_id] = cid
        return cid

    def _conversation_for_agent(self, agent_id):
        cid = self._conversations_by_agent.get(agent_id)
        if cid:
            return cid
        resp = self.call_tool("conversation_create", self._datapack_only({
            "agent_id": agent_id,
            "session_id": f"{self._main_session_id or 'sortonce'}-{agent_id}",
            "title": f"SortOnce {agent_id} (synthetic demo)",
        }))
        cid = _find_first(resp, ["conversation_id", "id"])
        if not cid:
            raise MekoError(f"conversation_create returned no id: {resp}")
        self._conversations_by_agent[agent_id] = cid
        return cid

    def conversation_add_message(self, conversation_id, input_text,
                                 output_text, agent_id, reasoning=None,
                                 plan=None):
        # Route to the writing agent's own conversation (ownership is
        # enforced server-side); the passed id is the main conversation.
        own_cid = self._conversation_for_agent(agent_id)
        # Deterministic seed: re-running the demo does not duplicate turns.
        seed = hashlib.sha256(
            f"{own_cid}|{agent_id}|{input_text}|{output_text}"
            .encode("utf-8")).hexdigest()
        args = {
            "conversation_id": own_cid,
            "input": input_text, "output": output_text,
            "agent_id": agent_id,
            "seed": f"sortonce-{seed}",
        }
        if reasoning:
            args["reasoning"] = reasoning
        if plan:
            # Schema: plan is a list of 2-4 actions.
            plan = list(plan)[:4]
            while len(plan) < 2:
                plan.append("Store the outcome in shared memory")
            args["plan"] = plan
        resp = self.call_tool("conversation_add_message", self._dp(args))
        return _find_first(resp, ["message_id", "id"]) or ""

    # -- memory -----------------------------------------------------------
    def memory_add(self, text, agent_id, metadata=None):
        args = {"text": text, "agent_id": agent_id}
        if metadata:
            # Schema: metadata is a JSON string, not an object.
            args["metadata"] = (metadata if isinstance(metadata, str)
                                else json.dumps(metadata))
        resp = self.call_tool("memory_add", self._dp(args))
        return _find_first(resp, ["memory_id", "id"]) or ""

    def memory_search(self, query, agent_id, limit=5):
        resp = self.call_tool("memory_search", self._dp({
            "query": query, "agent_id": agent_id, "limit": limit,
        }))
        return _extract_hits(resp)

    def memory_get_all(self, agent_id, promoted=False):
        resp = self.call_tool("memory_get_all", self._dp({
            "agent_id": agent_id, "promoted": promoted,
            "page": 1, "page_size": 100,
        }))
        return _extract_hits(resp)

    def memory_promote(self, memory_ids, agent_id):
        resp = self.call_tool("memory_promote", self._dp({
            "memory_ids": memory_ids, "agent_id": agent_id,
        }))
        moved = _find_first(resp, ["inserted_ids", "promoted_ids"])
        return moved if isinstance(moved, list) else list(memory_ids)

    # -- knowledge base ---------------------------------------------------
    def knowledgebase_upload_document(self, filename, content: bytes):
        """Presigned-URL flow per docs: request URL, POST bytes, poll."""
        digest = hashlib.sha256(content).hexdigest()
        resp = self.call_tool("knowledgebase_upload_document", self._dp({
            "filename": filename,
            "size": len(content),
            "content_hash": digest,
            "content_head_base64": base64.b64encode(content[:3072]).decode(),
        }))
        data = resp.get("data", resp) if isinstance(resp, dict) else {}
        if data.get("already_uploaded"):
            return {"state": "already_uploaded"}
        url = data.get("url") or _find_first(resp, ["url", "upload_url"])
        fields = data.get("fields") or {}
        key = data.get("key") or _find_first(resp, ["key", "document_key"])
        if not url:
            raise MekoError(f"no upload URL returned: {resp}")
        # multipart/form-data: fields first, file part last, no auth header
        boundary = f"sortonce-{uuid.uuid4().hex}"
        parts = []
        for k, v in fields.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{k}"\r\n\r\n{v}\r\n'.encode())
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
            + content + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(url, data=b"".join(parts),
                                     method="POST")
        req.add_header("Content-Type",
                       f"multipart/form-data; boundary={boundary}")
        req.add_header("User-Agent", USER_AGENT)
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
        # poll indexing status (best effort; search may lag briefly)
        import time
        for _ in range(30):
            status = self.call_tool("knowledgebase_document_status",
                                    self._dp({"document_key": key}))
            state = _find_first(status, ["state", "status"])
            if state in ("completed", "failed", "abandoned", "oversized"):
                return {"state": state}
            time.sleep(2)
        return {"state": "indexing_timeout"}

    def knowledgebase_search(self, query, agent_id, limit=5):
        resp = self.call_tool("knowledgebase_search", self._dp({
            "query": query, "agent_id": agent_id, "limit": limit,
        }))
        return _extract_hits(resp)

    # -- context search ---------------------------------------------------
    def context_search(self, query, agent_id, limit=5):
        resp = self.call_tool("context_search", self._dp({
            "query": query, "agent_id": agent_id, "limit": limit,
        }))
        buckets = {"memory": [], "knowledge_base": [], "conversation": []}
        # Live shape: {"results": {"memory": [...], "knowledge_base":
        # [...], "conversation": {"hits": [...], "thread": [...]}},
        # "token_savings": {...}, "match_quality": ...}
        results = resp.get("results", resp) if isinstance(resp, dict) else {}
        if isinstance(results, dict):
            for bucket in buckets:
                sub = results.get(bucket)
                if isinstance(sub, dict):
                    buckets[bucket] = _extract_hits(sub)
                elif isinstance(sub, list):
                    buckets[bucket] = _extract_hits({"results": sub})
        return buckets

    # -- artifacts --------------------------------------------------------
    def artifact_put(self, filename, content: bytes, content_type, agent_id):
        resp = self.call_tool("artifact_put", self._dp({
            "filename": filename,
            "content_base64": base64.b64encode(content).decode(),
            "content_type": content_type,
            "agent_id": agent_id,
        }))
        digest = _find_first(resp, ["content_hash"])
        return digest or hashlib.sha256(content).hexdigest()

    def artifact_get(self, content_hash, agent_id):
        resp = self.call_tool("artifact_get", self._dp({
            "content_hash": content_hash, "agent_id": agent_id,
        }))
        b64 = _find_first(resp, ["content_base64", "content_base64_large"])
        if b64:
            return base64.b64decode(b64).decode("utf-8", errors="replace")
        text = _find_first(resp, ["text", "content"])
        return text if isinstance(text, str) else json.dumps(resp)[:2000]

    # -- observability ----------------------------------------------------
    def track_token_usage(self, conversation_id, name, input_tokens,
                          output_tokens, model="sortonce-rule-engine"):
        self.call_tool("track_token_usage", self._dp({
            "conversation_id": conversation_id, "name": name,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens, "model": model,
        }))
        return True

    def selflearning_status(self):
        try:
            return self.call_tool("selflearning_status", self._dp({}))
        except MekoError as exc:  # tool only registered where enabled
            return {"available": False, "note": str(exc)}


def backend_from_env():
    """Meko Cloud when MEKO_API_KEY is set, else the local fallback."""
    if os.environ.get("MEKO_API_KEY"):
        return MekoBackend()
    from .local_backend import LocalBackend
    return LocalBackend()
