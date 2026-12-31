# OpsPilot AI

**OpsPilot AI is a read-only AI incident investigation agent that helps support engineers diagnose application and infrastructure incidents by analysing operational evidence, identifying probable root causes and recommending remediation.**

The current demo uses a simulated banking service to show how engineers can trace failed portfolio requests to an exhausted database connection pool. OpsPilot works with recorded data and never changes the application.

![OpsPilot CLI replay showing Qwen investigating HikariCP pool exhaustion and the lab revealing the simulated cause](docs/OpsPilot-Root-Cause.gif)

*This condensed replay ends with the simulator’s answer key, which was hidden from Qwen during the investigation.*

In the included lab run, 40 of 460 HTTP requests failed. All 10 database connections were busy, 20 requests were waiting and HikariCP reported an acquisition timeout after 6,008 ms. These observations establish pool exhaustion. They do not establish why connections were held.

## Try the recorded incident

Use PowerShell from the repository root. The baseline needs only Python 3.11+ and the two synthetic evidence files. No model, API key or database is required for this step.

```powershell
python investigator-agent/investigate.py --json
```

For the MCP client, graph and tests, install the dependencies in a virtual environment. Tested on Windows with Python 3.14.

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r investigator-agent/requirements.txt
& $py -m unittest discover -s investigator-agent
& $py investigator-agent/mcp_agent.py list
& $py investigator-agent/mcp_agent.py check
```

The client launches the MCP server over standard input and output. The three tools return filtered HTTP metrics, pool counters and JDBC timeouts from the captured incident.

## Run the local model

Use a compatible [llama.cpp Windows release](https://github.com/ggml-org/llama.cpp/releases) for your CPU. The tested setup used build b13848 and [Qwen2.5 1.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF), quantization Q4_K_M. Place the runtime and its DLLs under `models/runtime/` and the model at `models/model.gguf`. Set `OPSPILOT_LLM_HOME` to use another parent folder. Binaries and weights are excluded from Git.

```powershell
& $py investigator-agent/llm.py --preview
& $py -u investigator-agent/mcp_agent.py graph
```

The graph allows up to three diagnostic calls and has a 90-second investigation budget after discovery. It stops early when both the peak counters and timeout are available. Model citations and independently verified citations are reported separately. The current rules target connection pool exhaustion. Other diagnoses require additional telemetry and validation.

## Optional OpenAI provider

The default is local Qwen. The following commands explicitly opt in to billable OpenAI Responses API requests. Use only the synthetic lab evidence. The client reads OPENAI_API_KEY from the current process environment. Keep credentials out of source files, prompts and Git.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r investigator-agent/requirements.txt
[bool]$env:OPENAI_API_KEY
& $py -u investigator-agent/mcp_agent.py graph --provider openai
```

The graph sends the synthetic alert, approved tool descriptions and filtered observations to GPT-6.1 Terra (`gpt-6.1-terra`, reasoning effort `none`). The model chooses from the remaining tools using a strict JSON schema. Python executes MCP tools locally and checks the diagnosis. No hosted tools are enabled. To include selected synthetic historical cases, start and seed the memory database below, then use `rag --provider openai` instead of `graph --provider openai`.

Each run permits at most four model requests, with 160 output tokens per request, automatic SDK retries disabled, and store=false. Usage counts come from completed responses. These limits are not a dollar cap. The provider does not silently switch if a request fails. The test suite uses simulated OpenAI responses and does not require a real API key.

## Optional Docker labs

Create a local `.env` once. The following generates separate random passwords for fresh lab databases. Keep this file private. Existing PostgreSQL volumes retain the passwords used at initialization.

```powershell
if (!(Test-Path .env)) {
    'BANK_PASSWORD','MEMORY_PASSWORD','READER_PASSWORD' | ForEach-Object {
        "$_=$([guid]::NewGuid().ToString('N'))"
    } | Set-Content .env -Encoding ascii
}
```

### Historical incident retrieval

```powershell
docker compose -p opspilot-memory -f compose.memory.yml up -d --wait
& $py investigator-agent/incident_memory.py seed
& $py investigator-agent/incident_memory.py search "JDBC connection acquisition timeout"
& $py -u investigator-agent/mcp_agent.py rag
docker compose -p opspilot-memory -f compose.memory.yml stop
```

Seeding uses the database owner. Investigations use a read-only account on localhost port 55432. PostgreSQL ranks six curated synthetic incident descriptions using cosine distance over TF-IDF vectors. Qwen prioritizes a retrieved follow-up check. Similarity scores measure word overlap, not diagnostic certainty. History cannot confirm a diagnosis.

### Banking service and k6

```powershell
docker compose up --build -d
docker compose logs api
# Wait for "Started Bank" before sending requests.
Invoke-RestMethod http://127.0.0.1:18080/api/v1/portfolios/PF-10001/valuation
docker compose run --rm k6
docker compose stop
```

The first portfolio should return SGD 1,885.00. The API is bound to localhost. The database has no published port. Running the Java service directly uses H2. Run Java integration tests with `mvn -f banking-service/pom.xml test` using JDK 17 or later.

The optional `compose.lab.yml` profile enables a one-shot connection hold inside the lab API container. It is disabled by default and has no MCP tool. The investigator reads the committed synthetic snapshot, not live Docker logs. Do not replace the fixtures with production records or credentials. The evaluator-only label lives in `evaluation/INC-001.json`.

## Live monitoring in the local lab

Docker Compose starts Prometheus and Grafana alongside the bank. The separate incident memory database is optional. Set up the lab passwords above once before the first build.

```powershell
docker compose up -d --build
docker compose ps
# After Spring Boot starts, warm up the valuation endpoint.
Invoke-RestMethod http://127.0.0.1:18080/api/v1/portfolios/PF-10001/valuation
Start-Sleep -Seconds 10
docker compose run --rm k6 --vus 20 --duration 30s /scripts/valuation.js
```

Open the [portfolio dashboard](http://127.0.0.1:3000/d/opspilot-bank/opspilot-ai-7c-portfolio-valuation) and [Prometheus targets](http://127.0.0.1:9090/targets). Grafana grants anonymous viewers read access to the local data source. Keep both ports on loopback. The bank exposes health and Prometheus metrics on a separate management listener, unpublished on the host in Docker.

Prometheus polls every five seconds. HTTP panels filter to the valuation route and use one-minute windows. With no recent traffic, latency and error percentages can be blank. Compare the time series with k6 client measurements, allowing for server-side histogram estimates, sampling and the different time windows. Brief connection activity may fall between scrapes. UP only means the scrape succeeded.

Configuration lives in `observability/`. The named metrics volume retains up to three days with a 512 MB retention target. To pause only monitoring, run `docker compose stop grafana prometheus`. Use `docker compose up -d` to resume. The investigator still reads recorded evidence.

## Project map

| Directory | Purpose |
| --- | --- |
| banking-service | Java API, synthetic SQL fixtures and fault simulation |
| incident-simulator | k6 workload and synthetic evidence |
| investigator-agent | Local inference, graph, retrieval and tests |
| mcp-server | Read-only diagnostic tools |
| memory | pgvector schema and database role setup |
| evaluation | Synthetic cases and scoring |
| observability | Prometheus and Grafana provisioning |

## Evaluation

[Replay the seven-case benchmark](evaluation/README.md) to compare single prompts, retrieval and LangGraph with separate scores for model answers and validated reports.
