# Native runtime and LangGraph

The experiment has its own dependency lock under `experiments/langgraph`.
It runs the same mock model, simulator fixtures, tool contracts, policy, and
durable action dispatcher as the native app. LangGraph owns the experiment's
workflow, including planning, the approval interrupt, execution, and
verification. Each side runs in a fresh PostgreSQL database.

```bash
docker compose up -d --wait db
uv sync --project experiments/langgraph --locked
uv run --project experiments/langgraph --locked python experiments/langgraph/run.py --output /tmp/ai-ops-langgraph.json
uv run python -m json.tool /tmp/ai-ops-langgraph.json
```

Measured with LangGraph 1.2.25 and the PostgreSQL checkpointer 3.2.1.

| Case | Native result | LangGraph result | Tool calls in each |
| --- | --- | --- | ---: |
| Correlated checkout release, approved | Resolved | Resolved | 5 |
| Operator denies rollback | Escalated | Escalated | 3 |
| Healthy payment service | Resolved | Resolved | 1 |

The graph closes its database connection while an approval is pending.
A fresh checkpointer and graph instance load the same `thread_id` and resume
with `Command(resume=...)`. In the approved case, the experiment also raises
after the simulator and journal commit and before the execute node returns.
A new graph resumes at that node, reuses the saved rollback result, and runs
the health verification. The simulator revision remains one and the journal
shows one rollback attempt. The experiment reopens the graph in one process.
Real process death was tested separately in the native API and worker suite.

| Responsibility | Native runtime | LangGraph experiment |
| --- | --- | --- |
| Route between states | Application transition table, sequence checks, and worker calls | Named nodes and conditional edges |
| Pause and resume | Approval row, run state, and queue wake-up | Thread checkpoint and `interrupt()`, resumed by a command |
| Graph durability | Application commits steps explicitly | PostgreSQL checkpoint at graph boundaries with `durability="sync"` |
| Side-effect consistency | Application action journal atomically commits the simulated write and result | The same journal, because the external effect and graph checkpoint are separate transactions |
| Domain safety | Tool schemas, policy, approval, service scope, and deduplication | The application still owns each of those controls |

LangGraph removes custom graph scheduling and resumable cursor handling. It
provides configurable retries at node boundaries. Its PostgreSQL
checkpointer restores the graph state for a thread. The interrupt node
can restart from its beginning, so its body must account for re-execution.
Synchronous durability waits for a successful checkpoint before moving on.
It cannot make a separate tool effect atomic with that checkpoint. [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

The experiment has a trusted local caller that supplies a decision tied to the
saved action hash. It has no separate API bearer roles, integrated approval
queue, run budget reporting, or provider billing telemetry. Checkpoint
schemas, threads, and resume semantics introduce a framework dependency
and migration work for existing runs. I would keep the native runtime here.
For a team that needs several long-lived workflows with branching and
parallel tasks, I would reconsider adopting LangGraph while retaining the
application's own policy, approval, and tool-effect journal.
