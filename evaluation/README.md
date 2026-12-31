# Session 12 | Replay and benchmark

Run from the repository root with the existing virtual environment. No model is called by the test suite.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m unittest discover -s investigator-agent
& $py investigator-agent/benchmark.py --case INC-001 --modes single agent
```

For the three-strategy suite, start the historical database. Run the seed command from the root README if the database is new. Use only reviewed synthetic records.

```powershell
docker compose -p opspilot-memory -f compose.memory.yml up -d --wait
& $py investigator-agent/benchmark.py
```

The optional paid command sends filtered lab evidence to OpenAI. Only run it when you want another billable batch. No SDK retries. Each invocation allows up to 35 requests. The script reserves USD 0.0068 per request for the 5,000-byte prompt plus framing and up to 160 generated tokens, under a USD 0.25 estimated batch ceiling. This is an estimate at standard uncached rates of USD 1 per million input and USD 5 per million output tokens, not an account spending control. Check the rates before repeating. Execution stops on errors.

```powershell
& $py investigator-agent/benchmark.py --provider openai --allow-paid
```

Compare the latest matching pair locally. This step makes no API calls.

```powershell
$a = Get-ChildItem evaluation/results/local-*.json | Sort-Object Name | Select-Object -Last 1
$b = Get-ChildItem evaluation/results/openai-*.json | Sort-Object Name | Select-Object -Last 1
& $py evaluation/compare.py $a.FullName $b.FullName | Set-Content evaluation/results/comparison.md -Encoding utf8
```

## How the experiment works

1. Load cases.json and convert only allowed fields into evidence. INC-001 uses the recorded synthetic lab files. The other six entries are hand-written test fixtures. S06 checks the text filter before inference. It does not measure the model's ability to resist prompt injection directly.
2. Keep labels.json outside model inputs. Three cases support pool exhaustion under this lab's rubric. Four lack the required combination of a full queued pool and a matching acquisition timeout. Treat those four as inconclusive.
3. Single sends the observations in one request. RAG adds up to two pgvector examples before that request. This is a benchmark-only variant. The regular application retrieves follow-up advice after diagnosis. Agent uses the existing bounded graph and a replay adapter with the three tool schemas. It sees only observations it requests. Each method gets the same alert and diagnosis instructions.
4. Compare raw diagnosis with expected diagnosis when inference occurred. In agent mode routing can abstain before diagnosis. Compare every final, validated report to the expected label. A wrong positive diagnosis counts as a false diagnosis. Abstaining on a positive case is a miss. Errors are not rewarded as abstentions.
5. Exact grounding requires a correct original diagnosis and both direct citations C and D on a positive case. An abstention or unsupported reference misses this metric. The expected citations are not sent as answer labels, but the common prompt explains the evidence requirements.
6. Reports include case results, latency, ordered tool calls, model calls, history IDs, and cloud token usage. JSON results stay in the ignored results folder. Comparing runs checks input fingerprints and ordered trial keys. Use the same code revision, models and database seed for meaningful comparisons.

This is a small development suite, not a held-out estimate of production quality. The recorded incident was used during prompt development. Pool exhaustion is the only positive diagnosis the current validator can approve. The benchmark does not test live MCP transport, infer the injected cause, or establish performance for unrelated failure types.
