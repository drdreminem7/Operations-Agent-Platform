# Saved milestone versions

The project was split into three Git branches on 2026-11-16. Milestone 5 preserves
the complete prior working state. Milestones 4 and 3 were reconstructed from that
snapshot because those stages had not previously been committed separately.

| Branch | Scope | Database volume |
| --- | --- | --- |
| milestone-5 | Tools, deterministic runtime, and OpenAI provider | operationsagentplatform_postgres_data |
| milestone-4 | Tools and deterministic runtime, without model integration | operationsagentplatform_milestone4_postgres_data |
| milestone-3 | Incidents, simulator, registry, executor, and tool audit | operationsagentplatform_milestone3_postgres_data |
| milestone-8 / v0.1.0 | End-to-end checkout investigation and verified recovery | operationsagentplatform_postgres_data |

Milestones 6 and 7 were developed as working-tree changes. The v0.1.0 release
commit includes their policy, Ollama, and approval work along with Milestone 8.

The study versions expose the API at http://localhost:8010 because another local
project occupies port 8000. AI_OPS_API_PORT can override the host port.
Milestone 5 was restored for continued development on 2026-11-22 and now uses
the same default host port. Container-internal port 8000 is unchanged.

The existing Milestone 5 database is preserved. Earlier branches use separate
volumes and begin with their own data. No database downgrade is required.
Milestone 6 continues on the Milestone 5 database at revision `0004`. Resume
Ollama runs and interpret Milestone 6 policy outcomes from the Milestone 6 app.
Milestone 7 upgrades the same database to revision `0005`. Use the v0.1.0
release to read and resume runs that wait for approval. A downgrade that
removes that state is blocked while a waiting run exists.

## Switch versions

Preserve any new local edits before switching. From the project directory:

```bash
docker compose down
git switch milestone-4
uv sync --locked --all-groups
docker compose up --build -d --wait
```

Replace milestone-4 with milestone-3 or milestone-5 as needed. Each branch's
Compose file selects the corresponding volume. Do not add -v to down if you want
to keep database data. Local .env configuration is ignored by Git and remains
local across branch switches.

## Backups

A private workspace archive, including the pre-snapshot Git metadata and local
configuration, and a verified PostgreSQL custom-format dump are stored at:

```text
/Users/harryalta/Desktop/Projects/OperationsAgentPlatform-backups/snapshot-2026-11-16-rkTsfF
```

The folder also holds a Git bundle containing the saved branches after the split.
Backups containing local configuration and database contents should remain private.
