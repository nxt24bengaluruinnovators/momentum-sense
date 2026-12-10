"""One place that calls a model. Every model step goes through ask() (one question, one text reply)
or chat() (the agent loop, with tools).

Two providers, chosen by MS_PROVIDER, or automatically: OpenRouter if OPENROUTER_API_KEY is set, else Bedrock.
  openrouter   needs OPENROUTER_API_KEY (put it in .env at the repo root; .env is in .gitignore)
  bedrock      needs `pip install anthropic boto3` and AWS credentials; AWS_REGION defaults to us-west-2

One model per role. Override any of them with MS_<ROLE>_MODEL, e.g. MS_REASON_MODEL=anthropic/claude-sonnet-5.5
  vision   read a poster image into fields                         Sonnet 5.5
  reason   understand an offer and match it to a trigger           Opus 5.5
  write    two-sentence justification from facts already decided   Haiku 5.5
  draft    customer copy in the brand voice, Hinglish included     Sonnet 5.5
  review   check a draft against Brand_Voice and the copy rules    Opus 5.5 (not the model that wrote it)
  agent    the orchestrator that calls the tools in src/tools.py   Sonnet 5.5

If the key, SDK or credentials are missing, both functions raise ModelUnavailable and callers fall back
(cached results, template text, the scripted orchestrator) instead of failing the whole run.
"""
from pathlib import Path
import base64, contextvars, datetime as dt, hashlib, json, os, re, time

ROOT = Path(__file__).resolve().parents[1]
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
ROLE_MODELS = {                     # role: (OpenRouter id, Bedrock inference-profile id)
    "vision": ("anthropic/claude-sonnet-5.5", "us.anthropic.claude-sonnet-5-5"),
    "reason": ("anthropic/claude-opus-5.5", "us.anthropic.claude-opus-5-5"),
    "write": ("anthropic/claude-haiku-5.5", "us.anthropic.claude-haiku-5-5"),
    "draft": ("anthropic/claude-sonnet-5.5", "us.anthropic.claude-sonnet-5-5"),
    "review": ("anthropic/claude-opus-5.5", "us.anthropic.claude-opus-5-5"),
    "agent": ("anthropic/claude-sonnet-5.5", "us.anthropic.claude-sonnet-5-5"),
}
USAGE = {}                          # role -> {"calls", "input_tokens", "output_tokens", "cost_usd"}; OpenRouter only
TRACES = []                         # one record per model call in this process, newest last (the last 500)
_sink = None                        # where each record is also written, e.g. State.trace
_context = contextvars.ContextVar("ms_llm_context", default={})
_bedrock = None


class ModelUnavailable(RuntimeError):
    """No key, no SDK, no credentials, or the service refused the connection."""


class ModelRefused(RuntimeError):
    """The model declined to answer."""


def _load_dotenv():
    """KEY=value lines from .env at the repo root. Never overrides a variable that is already set."""
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                os.environ.setdefault(m.group(1), m.group(2).strip("'\""))


_load_dotenv()


def provider():
    return os.environ.get("MS_PROVIDER") or ("openrouter" if os.environ.get("OPENROUTER_API_KEY") else "bedrock")


def model_id(role):
    return os.environ.get(f"MS_{role.upper()}_MODEL") or ROLE_MODELS[role][0 if provider() == "openrouter" else 1]


def label(role):
    """For 'produced_by' fields: which model, through which service."""
    return f"{model_id(role)} via {'OpenRouter' if provider() == 'openrouter' else 'Bedrock'}"


# ---------- tracing: what each model call cost, how long it took and how it ended ----------
def fingerprint(*texts):
    """A short id for a prompt's wording, so a change of prompt shows up in the traces and the eval reports."""
    return hashlib.sha1("\n".join(texts).encode("utf-8")).hexdigest()[:8]


def set_sink(fn):
    """fn(record) is called for every model call from now on (None stops it)."""
    global _sink
    _sink = fn


def context(**fields):
    """Fields added to every trace record from here on, e.g. context(offer_id="SB01", tool="understand_offer")."""
    _context.set({k: v for k, v in fields.items() if v is not None})


def _record(role, version, began, usage=None, outcome="ok", error=None):
    u = usage or {}
    entry = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"), "event": "model_call", "role": role,
             "model": model_id(role), "provider": provider(), "prompt_version": version,
             "latency_ms": int((time.monotonic() - began) * 1000), "input_tokens": u.get("input_tokens"),
             "output_tokens": u.get("output_tokens"), "cost_usd": u.get("cost_usd"), "outcome": outcome,
             "error": str(error)[:200] if error else None, **_context.get()}
    TRACES.append(entry)
    del TRACES[:-500]
    if _sink:
        try:
            _sink(entry)
        except Exception:                                      # tracing must never break a run
            pass


def _traced(role, version, call):
    """Run call() -> (reply, usage) and record it, whether it answers, is refused or cannot be reached."""
    began = time.monotonic()
    try:
        reply, usage = call()
    except ModelUnavailable as e:
        _record(role, version, began, outcome="unavailable", error=e)
        raise
    except ModelRefused as e:
        _record(role, version, began, outcome="refused", error=e)
        raise
    except Exception as e:
        _record(role, version, began, outcome="error", error=f"{type(e).__name__}: {e}")
        raise
    _record(role, version, began, usage)
    return reply


# ---------- OpenRouter ----------
def _openrouter(role, messages, max_tokens, tools=None):
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise ModelUnavailable("OPENROUTER_API_KEY is not set (add it to .env at the repo root)")
    import requests
    body = {"model": model_id(role), "messages": messages, "max_tokens": max_tokens}
    if tools:
        body["tools"] = tools
    for attempt in range(3):
        try:
            r = requests.post(OPENROUTER_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=180)
        except requests.RequestException as e:
            raise ModelUnavailable(f"cannot reach OpenRouter: {type(e).__name__}") from e
        if r.status_code not in (429, 500, 502, 503, 529) or attempt == 2:
            break
        time.sleep(2 * 2 ** attempt)
    try:
        data = r.json()
    except ValueError:
        data = {"error": {"message": r.text[:200]}}
    choice = (data.get("choices") or [{}])[0]
    error = data.get("error") or choice.get("error")
    if r.status_code != 200 or error:
        raise ModelUnavailable(f"OpenRouter {r.status_code} for {body['model']}: {(error or {}).get('message', 'no detail')}")
    if choice.get("finish_reason") == "content_filter" or choice.get("native_finish_reason") == "refusal":
        raise ModelRefused(f"{body['model']} declined to answer")
    u, total = data.get("usage") or {}, USAGE.setdefault(role, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    total["calls"] += 1
    total["input_tokens"] += u.get("prompt_tokens") or 0
    total["output_tokens"] += u.get("completion_tokens") or 0
    total["cost_usd"] = round(total["cost_usd"] + (u.get("cost") or 0), 6)
    return choice, {"input_tokens": u.get("prompt_tokens"), "output_tokens": u.get("completion_tokens"), "cost_usd": u.get("cost")}


# ---------- Bedrock ----------
# Uses the bedrock-runtime Converse API directly, not the anthropic SDK's Bedrock client: the sandbox's
# Mantle endpoint (bedrock-mantle.<region>.api.aws) 404s on every model id, so this is the guide's
# documented fallback (section 10) rather than the anthropic package's AnthropicBedrockMantle client.
def _bedrock_client():
    global _bedrock
    if _bedrock is None:
        try:
            import boto3
            _bedrock = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-west-2"))
        except Exception as e:                                  # missing AWS credentials surface here
            raise ModelUnavailable(f"cannot create the Bedrock client: {e}") from e
    return _bedrock


def _bedrock_ask(prompt, system, role, images, max_tokens):
    client = _bedrock_client()                                  # raises ModelUnavailable before anything else
    from botocore.exceptions import BotoCoreError, ClientError
    content = [{"image": {"format": "jpeg", "source": {"bytes": img}}} for img in images]
    content.append({"text": prompt})
    try:
        r = client.converse(modelId=model_id(role), system=[{"text": system}],
                            messages=[{"role": "user", "content": content}],
                            inferenceConfig={"maxTokens": max_tokens})
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        # Access/throttling/availability mean "try the fallback"; ValidationException is a real bug in the
        # request (prompt too long, bad image) and should surface loudly, not be swallowed into template text.
        if code in ("AccessDeniedException", "UnrecognizedClientException", "ThrottlingException",
                    "ServiceUnavailableException", "ModelTimeoutException", "ModelNotReadyException"):
            raise ModelUnavailable(f"{code}: {e}") from e
        raise
    except BotoCoreError as e:
        raise ModelUnavailable(f"{type(e).__name__}: {e}") from e
    if r.get("stopReason") in ("content_filtered", "guardrail_intervened"):
        raise ModelRefused(r["stopReason"])
    u = r.get("usage") or {}                                    # Bedrock reports tokens, not cost
    return ("".join(b.get("text", "") for b in r["output"]["message"]["content"]),
            {"input_tokens": u.get("inputTokens"), "output_tokens": u.get("outputTokens"), "cost_usd": None})


# ---------- the two entry points ----------
def ask(prompt, system, role="reason", images=(), max_tokens=8000, prompt_version=None):
    """Send one user turn; return the text reply. images: JPEG bytes, sent before the text.
    prompt_version: the caller's fingerprint of its prompt template; the system prompt's own when not given."""
    def call():
        if provider() != "openrouter":
            return _bedrock_ask(prompt, system, role, images, max_tokens)
        content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.standard_b64encode(img).decode()}}
                   for img in images]
        content.append({"type": "text", "text": prompt})
        choice, usage = _openrouter(role, [{"role": "system", "content": system}, {"role": "user", "content": content}], max_tokens)
        return choice["message"].get("content") or "", usage
    return _traced(role, prompt_version or fingerprint(system), call)


def chat(messages, tools, role="agent", max_tokens=4000):
    """One step of a tool-calling loop. messages and tools use the chat-completions format.
    Returns the assistant message: {"role": "assistant", "content": ..., "tool_calls": [...] or absent}."""
    def call():
        if provider() != "openrouter":
            raise ModelUnavailable("the local agent loop runs through OpenRouter; the deployed agent uses Strands on Bedrock")
        choice, usage = _openrouter(role, messages, max_tokens, tools)
        return choice["message"], usage
    system = next((m.get("content") for m in messages if m.get("role") == "system" and isinstance(m.get("content"), str)), "")
    return _traced(role, fingerprint(system), call)


def parse_json(text):
    """The first JSON object in a reply, with or without a ```json fence. Raises ValueError."""
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    if not raw:
        raise ValueError("no JSON object in the reply")
    return json.loads(raw)
