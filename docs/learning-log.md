# Learning Log

## 2026-11-07

### Built

Started the project charter and engineering baseline.

### What I understood today

The LLM is a decision-producing component, not the workflow runtime or security
boundary. Liveness only proves the API process is responding; readiness checks
whether it can serve requests that depend on PostgreSQL.

### Design decision

Use PostgreSQL from the beginning and introduce the model only after a
deterministic workflow exists.

### Bug / failure

None recorded yet.

### What Codex helped with

Repository scaffolding, documentation, configuration, API baseline, and tests.

### What I implemented myself

Project goals and the decision to use an implementation-led collaboration.

### What I still cannot explain

Crash consistency and idempotency semantics have not been designed yet.

### Next step

Complete and verify the engineering baseline, then design incident persistence.

