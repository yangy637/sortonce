"""In-memory fallback backend with the same interface as the Meko client.

This exists so judges (and CI) can run the full demo with no API key. It is
deliberately simple keyword-overlap retrieval -- the point of the project is
that Meko Cloud replaces it with hybrid semantic/keyword/entity ranking,
governed sharing, and decision traces on YugabyteDB. Every demo run prints
which backend is active; nothing here pretends to be Meko.
"""
from __future__ import annotations

import hashlib
import math
import re
import uuid

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set:
    return set(_WORD.findall(text.lower()))


def _score(query: str, text: str) -> float:
    q, t = _tokens(query), _tokens(text)
    if not q or not t:
        return 0.0
    return len(q & t) / math.sqrt(len(q) * len(t))


class LocalBackend:
    """Same method surface as MekoBackend, backed by dicts."""

    name = "local in-memory fallback (NOT Meko)"

    def __init__(self) -> None:
        self.datapack_id = "local-datapack-sortonce"
        self._conversations: dict = {}
        self._memories: list = []          # private memories
        self._shared: list = []            # promoted -> shared knowledge
        self._knowledge_docs: list = []    # uploaded SOP etc.
        self._artifacts: dict = {}
        self.token_usage: list = []

    # -- datapack ---------------------------------------------------------
    def ensure_datapack(self, name: str) -> str:
        return self.datapack_id

    # -- conversations ----------------------------------------------------
    def conversation_create(self, agent_id, session_id, title):
        for cid, conv in self._conversations.items():
            if conv["session_id"] == session_id:
                return cid
        cid = f"local-conv-{uuid.uuid4().hex[:8]}"
        self._conversations[cid] = {
            "session_id": session_id, "title": title,
            "agent_id": agent_id, "messages": [],
        }
        return cid

    def conversation_add_message(self, conversation_id, input_text,
                                 output_text, agent_id, reasoning=None,
                                 plan=None):
        conv = self._conversations[conversation_id]
        conv["messages"].append({
            "input": input_text, "output": output_text,
            "agent_id": agent_id, "reasoning": reasoning, "plan": plan,
        })
        return f"local-msg-{len(conv['messages'])}"

    # -- memory -----------------------------------------------------------
    def memory_add(self, text, agent_id, metadata=None):
        mid = f"local-mem-{uuid.uuid4().hex[:8]}"
        self._memories.append({
            "id": mid, "text": text, "agent_id": agent_id,
            "metadata": metadata or {}, "promoted": False,
        })
        return mid

    def memory_search(self, query, agent_id, limit=5):
        hits = [
            {"id": m["id"], "text": m["text"],
             "score": round(_score(query, m["text"]), 4)}
            for m in self._memories
        ]
        hits = [h for h in hits if h["score"] > 0]
        hits.sort(key=lambda h: -h["score"])
        return hits[:limit]

    def memory_get_all(self, agent_id, promoted=False):
        source = self._shared if promoted else self._memories
        return [{"id": m["id"], "text": m["text"]} for m in source]

    def memory_promote(self, memory_ids, agent_id):
        moved = []
        for m in list(self._memories):
            if m["id"] in memory_ids:
                m["promoted"] = True
                self._shared.append(m)
                self._memories.remove(m)
                moved.append(m["id"])
        return moved

    # -- knowledge base ---------------------------------------------------
    def knowledgebase_upload_document(self, filename, content: bytes):
        text = content.decode("utf-8", errors="replace")
        # chunk by section so search returns a slice, not the whole doc
        chunks = [c.strip() for c in re.split(r"\n(?=## )", text) if c.strip()]
        for chunk in chunks:
            self._knowledge_docs.append(
                {"filename": filename, "text": chunk})
        return {"state": "completed", "chunks": len(chunks)}

    def knowledgebase_search(self, query, agent_id, limit=5):
        pool = self._knowledge_docs + [
            {"filename": "shared-memory", "text": m["text"]}
            for m in self._shared
        ]
        hits = [
            {"id": f"kb-{i}", "text": d["text"],
             "score": round(_score(query, d["text"]), 4)}
            for i, d in enumerate(pool)
        ]
        hits = [h for h in hits if h["score"] > 0]
        hits.sort(key=lambda h: -h["score"])
        return hits[:limit]

    # -- context search (all buckets, like Meko's context_search) ---------
    def context_search(self, query, agent_id, limit=5):
        conv_hits = []
        for conv in self._conversations.values():
            for msg in conv["messages"]:
                text = f"{msg['input']} {msg['output']}"
                s = _score(query, text)
                if s > 0:
                    conv_hits.append({"text": text, "score": round(s, 4)})
        conv_hits.sort(key=lambda h: -h["score"])
        return {
            "memory": self.memory_search(query, agent_id, limit),
            "knowledge_base": self.knowledgebase_search(query, agent_id, limit),
            "conversation": conv_hits[:limit],
        }

    # -- artifacts --------------------------------------------------------
    def artifact_put(self, filename, content: bytes, content_type, agent_id):
        digest = hashlib.sha256(content).hexdigest()
        self._artifacts[digest] = {
            "filename": filename, "content": content,
            "content_type": content_type,
        }
        return digest

    def artifact_get(self, content_hash, agent_id):
        art = self._artifacts[content_hash]
        return art["content"].decode("utf-8", errors="replace")

    # -- observability ----------------------------------------------------
    def track_token_usage(self, conversation_id, name, input_tokens,
                          output_tokens, model="sortonce-rule-engine"):
        self.token_usage.append({
            "name": name, "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens, "model": model,
        })
        return True

    def selflearning_status(self):
        return {"available": False,
                "note": "self-learning tools exist on Meko Cloud only"}
