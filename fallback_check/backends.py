"""Model backends. All of them return the same Reply shape.

- OpenAICompatBackend speaks OpenAI chat completions. That is Langdock's Completion API
  (https://api.langdock.com/openai/eu/v1) and also the local Workers AI stand-in proxy.
- LangdockAgentBackend calls Langdock's Agents API: the saved agent for the primary model,
  and a temporary copy of its configuration with the fallback model swapped in.
"""
import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    tools: list = field(default_factory=list)
    cached: bool = False


class BackendError(RuntimeError):
    pass


def _post(url, payload, key, timeout=180, retries=3):
    data = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            last = BackendError(f"HTTP {e.code} from {url}: {body}")
            # 429 and 5xx are worth a retry; 4xx means the request itself is wrong.
            if e.code != 429 and e.code < 500:
                raise last from None
        except (urllib.error.URLError, TimeoutError) as e:
            last = BackendError(f"cannot reach {url}: {e}")
        time.sleep(2 * (attempt + 1))
    raise last


def _get(url, key, timeout=60):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise BackendError(f"HTTP {e.code} from {url}: {e.read().decode(errors='replace')[:300]}") from None


class Cache:
    """Content-addressed cache so re-running a report never pays for the same call twice."""

    def __init__(self, folder):
        self.folder = Path(folder) if folder else None
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)

    def _path(self, key):
        return self.folder / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")

    def get(self, key):
        if not self.folder:
            return None
        p = self._path(key)
        if p.exists():
            return Reply(**{**json.loads(p.read_text()), "cached": True})
        return None

    def put(self, key, reply):
        if self.folder:
            d = reply.__dict__.copy()
            d.pop("cached", None)
            self._path(key).write_text(json.dumps(d, ensure_ascii=False))


class OpenAICompatBackend:
    def __init__(self, base_url, key=None, cache=None, budget=None):
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.cache = cache or Cache(None)
        self.budget = budget

    def complete(self, model, system, user, temperature=0.3, repeat=0, max_tokens=1200):
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
        }
        # `repeat` is part of the key so a deliberate re-run is a fresh sample, not a cache hit.
        key = json.dumps([self.base_url, payload, repeat], sort_keys=True, ensure_ascii=False)
        hit = self.cache.get(key)
        if hit:
            return hit
        if self.budget:
            self.budget.check()
        out = _post(f"{self.base_url}/chat/completions", payload, self.key)
        if "error" in out:
            raise BackendError(str(out["error"]))
        usage = out.get("usage") or {}
        if self.budget:
            self.budget.spend(usage.get("neurons", 0))
        reply = Reply(
            text=(out["choices"][0]["message"].get("content") or "").strip(),
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )
        self.cache.put(key, reply)
        return reply


class LangdockAgentBackend:
    """Runs a saved Langdock agent, and the same agent configuration on another model.

    Limits, from Langdock's API docs (28 Nov 2026): a temporary agent takes instructions,
    model, temperature, capabilities, knowledgeFolderIds and attachmentIds, but no
    integration actions. Agents with actions therefore cannot be replayed faithfully on
    another model through the API, and this backend refuses them instead of guessing.
    Not yet run against a live workspace.
    """

    def __init__(self, key, agent_id, base_url="https://api.langdock.com", cache=None):
        self.key = key
        self.agent_id = agent_id
        self.base_url = base_url.rstrip("/")
        self.cache = cache or Cache(None)
        self.config = _get(f"{self.base_url}/agent/v1/get?agentId={agent_id}", key)["agent"]
        if self.config.get("actions"):
            raise BackendError(
                "This agent uses integration actions. The Agents API cannot attach actions to a "
                "temporary agent, so a fallback replay would not be the same agent.")

    @property
    def primary_model(self):
        return self.config.get("model")

    def _temporary_agent(self, model):
        c = self.config
        return {
            "name": c["name"][:64],
            "instructions": (c.get("instruction") or "")[:16384],
            "model": model,
            "temperature": c.get("temperature", 0.3),
            "capabilities": {"webSearch": c.get("webSearchEnabled", False)},
            "knowledgeFolderIds": c.get("knowledgeFolderIds", []),
            "attachmentIds": c.get("attachments", []),
        }

    def complete(self, model, system, user, temperature=0.3, repeat=0, max_tokens=None):
        message = {"id": str(uuid.uuid4()), "role": "user", "parts": [{"type": "text", "text": user}]}
        if model == self.primary_model:
            payload = {"agentId": self.agent_id, "messages": [message]}
        else:
            payload = {"agent": self._temporary_agent(model), "messages": [message]}
        key = json.dumps([self.agent_id, model, user, repeat], ensure_ascii=False)
        hit = self.cache.get(key)
        if hit:
            return hit
        out = _post(f"{self.base_url}/agent/v1/chat/completions", payload, self.key)
        reply = parse_agent_response(out)
        self.cache.put(key, reply)
        return reply


def parse_agent_response(out):
    """Collect text parts and tool names from a Vercel AI SDK UIMessage response."""
    text, tools = [], []
    for msg in out.get("messages", []):
        if msg.get("role") != "assistant":
            continue
        for part in msg.get("parts", []) or []:
            kind = part.get("type", "")
            if kind == "text":
                text.append(part.get("text", ""))
            elif kind.startswith("tool-"):
                tools.append(kind[len("tool-"):])
        if isinstance(msg.get("content"), str) and not msg.get("parts"):
            text.append(msg["content"])
    usage = out.get("usage") or {}
    return Reply(text="\n".join(t for t in text if t).strip(),
                 input_tokens=usage.get("inputTokens", usage.get("prompt_tokens", 0)),
                 output_tokens=usage.get("outputTokens", usage.get("completion_tokens", 0)),
                 tools=tools)


class NeuronBudget:
    """Stops a local run before it uses more than the free Workers AI allowance we allow it."""

    def __init__(self, limit):
        self.limit = limit
        self.used = 0.0

    def check(self):
        if self.limit and self.used >= self.limit:
            raise BackendError(f"neuron budget of {self.limit} used up; re-run tomorrow, cached calls are kept")

    def spend(self, n):
        self.used += float(n or 0)
