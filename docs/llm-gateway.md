# TASK-03 LLM gateway

`platform_aiops.llm` is a synchronous host-side library for trusted Python callers.
It does not expose an unauthenticated server. TASK-02's HTTP checkout gateway is
a separate sample application. The gateway itself has no tools or execution path;
[TASK-04](triage.md) separately integrates it with finite read-only MCP/RCA.

```mermaid
flowchart LR
    Caller[Trusted caller supplies authenticated tenant] --> Policy[Immutable tenant/provider policy]
    Policy --> Redact[Redact prompt and injected provider keys]
    Redact --> Cache[Tenant-separated in-memory LRU and TTL]
    Cache --> Budget[Reserve tenant and global attempt budget]
    Budget --> Primary[Configured primary provider]
    Primary -->|Provider failure only; reserve another attempt| Ollama[Loopback Ollama fallback]
    Primary & Ollama --> Validate[Validate envelope, redact output]
    Validate --> Store[Cache safe output; return untrusted text]
```

## Local use

Run a separately managed Ollama bound to `127.0.0.1:11434`, disable cloud features,
and explicitly download `qwen2.5:0.5b`. The gateway never installs runtimes, pulls
models, starts services or changes system settings. Use synthetic prompts only.
Do not expose Ollama to the LAN. Its local API has no authentication.

```bash
ollama pull qwen2.5:0.5b
make llm-smoke
```

Windows: `./scripts/local-windows.ps1 -Targets llm-smoke`. For another loopback
port/model, use `python -m scripts.llm_smoke --endpoint http://127.0.0.1:11434
--model qwen2.5:0.5b` on one line. The explicit smoke check uses an absent primary
model, requires actual fallback generation, checks the cached repeat, and checks
budget denial. It is separate from offline `make check` and never substitutes
mocks if Ollama is unavailable. It fails if the deliberately absent model exists.

```python
from platform_aiops.llm import Gateway, Policy, Prompt, Provider, TenantPolicy

gateway = Gateway(
    Policy(
        providers=(
            Provider(
                name="local", kind="ollama", endpoint="http://127.0.0.1:11434", model="qwen2.5:0.5b"
            ),
        ),
        tenants=(
            TenantPolicy(tenant="demo", providers=("local",), max_calls=10, max_units=20_000),
        ),
        max_calls=10,
        max_units=20_000,
    )
)
result = gateway.complete("demo", Prompt(text="Say hello", max_output_tokens=32))
```

`GatewayError.code` is one of `invalid`, `denied`, `busy`, `budget`, `unavailable`.
Invalid models/configuration raise Pydantic validation errors during construction.
Do not log validation error objects or their `.errors()` payloads: these may
contain input. The CLI prints only a generic failure. Busy requests fail immediately
without a queue or budget charge. The synchronous API belongs in a host thread,
not an existing async event loop. Provider failure consumes its reserved attempt;
it tries at most one configured Ollama fallback. Policy/budget denials never bypass
the gate by falling back. Exhaustion before fallback returns `budget`; exhausted
provider attempts return `unavailable`. No exceptions contain provider bodies.

## Budgets and isolation

Explicit positive tenant and global limits are mandatory. Each provider attempt
reserves one call and **UTF-8 bytes of the redacted prompt and optional inline schema + requested maximum
output tokens** before transmission. These are conservative application work
units, not a tokenizer count, dollar estimate, or billing guarantee. Failed and
timed-out attempts are never refunded. The provider receives a bounded generation
limit, but an untrusted provider can ignore it or continue computing after client
disconnect. Unknown usage fields never influence the ledger. There are no retries.

One gateway instance owns one lifetime ledger and one immutable policy. Requests
are serialized using nonblocking admission; concurrent requests get `busy`.
Budgets persist only for that object's lifetime. Restarts and new instances reset
them. This is not a durable, cross-process or account billing limit. Caller identity
must come from trusted authentication; tenant strings and `synthetic-demo` labels
are not authentication or a detector of real customer data. Do not create a fresh
gateway per request. Separate tenants share a global cap but have separate ledgers.

Successful results are cached by SHA-256 of tenant, redacted prompt, purpose,
output cap, response format and optional redacted schema. Model/provider policy is
immutable per cache instance. Raw prompts are
never cache keys. Different secrets that produce the same redacted prompt may
share a result within one tenant. Cross-tenant hits are prohibited. Hits consume
no new provider budget and remain usable after exhaustion. The shared LRU capacity
allows one tenant to evict another's entries; it does not reserve tenant capacity.
Entry count and aggregate encoded payload bytes are bounded; Python object overhead
is additional and bounded by entry count. Monotonic TTL begins on successful
completion. Expiry is lazy on requests; cache is memory only, has no disk backend,
and is cleared by object destruction. Failures never enter it.

## Redaction and trust boundary

Pattern redaction runs before provider transmission and before output caching or
return. It covers email, common phone/long-number forms, US SSN, IPv4, labeled
password/token/key assignments, Bearer/Basic headers, common AWS/GitHub/OpenAI key
forms, URL userinfo and PEM private keys. All configured provider keys are also
replaced by exact value. Tests generate credential values at runtime. The gateway
logs only fixed event/outcome fields and validated configured provider names;
it logs no tenant, prompt, response, URL, header, credential or provider exception.

Regexes are **not complete PII detection or anonymization**: names, postal
addresses, IPv6, encoded/obfuscated secrets and unknown bare credential formats
can pass through, and innocuous numeric text may be removed. Synthetic data is a
required operating constraint, not something the gateway can prove. Do not use
this gateway for real customer data or assume `allow_remote` makes it safe.
The remote service can retain whatever redacted data it receives. The library
does not persist prompt/response data to files; a trusted caller can still retain
inputs or outputs and the operating system may page process memory.

Only operator configuration selects origins, models, credentials and provider
order. Remote use requires `kind="openai"`, HTTPS, an injected `SecretStr` key and
the tenant's explicit `allow_remote=True`. Read keys from an environment variable
in the trusted caller, never a prompt or a committed file. A hostname origin also
requires an operator-pinned numeric `connect_ip`; TLS SNI and certificate validation
still use the origin hostname. This avoids unbounded OS DNS work during requests;
operators must refresh pinned IPs when the provider changes them. Numeric HTTPS
origins require certificates valid for that IP. No redirects, environment proxies,
automatic DNS fallback or paid requests are part of the demo or acceptance checks.

Each attempt has a wall-clock async deadline covering connection, TLS, headers and
body, subject to normal OS scheduling. Network bodies are capped at 64 KiB;
headers at 8 KiB; chunked responses at 1024 chunks. Compressed, ambiguous, truncated
and malformed responses fail closed. Completion text is capped at 16,384 characters;
the request at 8192 characters and output generation at 1024 tokens. Strict
Pydantic envelopes require the exact configured model, a completed Ollama response
or a single OpenAI-style assistant choice with stop/length finish reason. Extra
provider envelope metadata is ignored; tool calls in the assistant message are
rejected. No content is executed. Returned text is untrusted and must be escaped
when rendered. Prompt injection cannot modify policy but can corrupt answer quality.

The client intentionally supports a small HTTP/1.1 subset: JSON with Content-Length
or plain chunked framing, no chunk extensions/trailers, no compression. Providers
with other response shapes, model aliases or different API parameters need a
reviewed adapter change. There is no streaming, tokenizer, cost-pricing service,
database, HTTP listener, Redis, or new container in TASK-03.

References: [Ollama generate API](https://docs.ollama.com/api/generate),
[Windows runtime](https://docs.ollama.com/windows),
[Qwen model](https://ollama.com/library/qwen2.5:0.5b),
[decision](adr/006-bounded-llm-gateway.md),
[actual validation](task03-validation.md).

TASK-04 adds `Prompt.response_format="json"` and an optional inline
`response_schema` string (at most 4096 characters, object root, at most 12 nested
levels, no `$` reference/metaschema keys). The adapter sends Ollama `format`, or
OpenAI-style `json_object`/`json_schema` response formatting. Schemas are trusted
caller configuration, never selected by model text. They are redacted and
revalidated before sending, included in the cache key, and charged as UTF-8 work
units per attempt. If redaction makes a schema invalid, fail without transmission.
These checks bound input; they do not implement a general JSON Schema compiler.
Only local Ollama schema-constrained inference was exercised. Remote structured
output compatibility remains unverified. The RCA caller separately validates
the returned JSON and citations; JSON mode is not proof of correct structure or cause.

TASK-06 adds optional `Completion.prompt_tokens` and `output_tokens` from Ollama's
actual `prompt_eval_count` and `eval_count`. These strict nonnegative integers are
not budget work units. Missing provider metrics stay `None`; the OpenAI adapter
currently leaves them unknown. A cache hit returns `cached=True` and `None` token
counts because no new inference occurred. The internal `invoke` adapter now
returns a Completion carrying text and usage; Gateway still revalidates/redacts
its text and metrics. Native local evaluation disables cache and uses these
provider counts without inventing token or monetary cost estimates.
