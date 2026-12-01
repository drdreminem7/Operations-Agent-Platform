# Recorded v0.1.0 checkout demo

This terminal recording uses the mock provider and a fresh simulator on port 8011. An operator HTTP request approves the proposal. All audit records use the local PostgreSQL database.

```text
$ uv run python scripts/demo_run.py --provider mock --base-url http://127.0.0.1:8011
Incident: 7b00c270-4695-4c02-8c88-bcdddd4991c0
Run: a391887e-b5b4-44a5-b5b3-2698fd2ab3c6
Provider: mock / deterministic-v1
0: NEW
1: NEW -> TRIAGE
2: TRIAGE -> GATHER_CONTEXT
3: GATHER_CONTEXT -> PLAN
4: PLAN -> ACTION_SELECTED
5: ACTION_SELECTED -> EXECUTING
6: EXECUTING -> VERIFY
7: VERIFY -> GATHER_CONTEXT
8: GATHER_CONTEXT -> PLAN
9: PLAN -> ACTION_SELECTED
10: ACTION_SELECTED -> EXECUTING
11: EXECUTING -> VERIFY
12: VERIFY -> GATHER_CONTEXT
13: GATHER_CONTEXT -> PLAN
14: PLAN -> ACTION_SELECTED
15: ACTION_SELECTED -> EXECUTING
16: EXECUTING -> VERIFY
17: VERIFY -> GATHER_CONTEXT
18: GATHER_CONTEXT -> PLAN
19: PLAN -> AWAITING_APPROVAL
Status: ACTIVE
Summary: None
History: http://127.0.0.1:8011/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/steps
Model calls: http://127.0.0.1:8011/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/model-calls
Pending approvals: http://127.0.0.1:8011/approvals/pending
After an operator decision, resume with --run-id a391887e-b5b4-44a5-b5b3-2698fd2ab3c6

POST /approvals/e5b02904-382b-48fc-a550-9981374337f0/approve
Approval e5b02904-382b-48fc-a550-9981374337f0 -> APPROVED (checkout-api, target v41)

$ uv run python scripts/demo_run.py --base-url http://127.0.0.1:8011 --run-id a391887e-b5b4-44a5-b5b3-2698fd2ab3c6
Run: a391887e-b5b4-44a5-b5b3-2698fd2ab3c6
Provider: mock / deterministic-v1
20: ACTION_SELECTED
21: ACTION_SELECTED -> EXECUTING
22: EXECUTING -> VERIFY
23: VERIFY -> RESOLVED
Status: SUCCEEDED
Summary: Service health recovered after the approved rollback
History: http://127.0.0.1:8011/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/steps
Model calls: http://127.0.0.1:8011/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/model-calls
```

The run and incident both reached `RESOLVED` at sequence 23. The approval reached `CONSUMED`. The fresh health reading recorded p95 latency dropping from 1,800 ms to 120 ms and the error rate dropping from 12% to 0.1% in the simulator.

| Step | Tool | Result |
| --- | --- | --- |
| 6 | get_service_health | degraded, p95 1800 ms |
| 11 | get_recent_deployments | Active v42, previous v41 |
| 16 | search_logs | 3 log entries |
| 22 | rollback_deployment | Active v41 |
| 23 | get_service_health | healthy, p95 120 ms |

The local audit links below remain available through the main API while the recorded database is mounted.

- [Incident](http://localhost:8010/incidents/7b00c270-4695-4c02-8c88-bcdddd4991c0)
- [Run](http://localhost:8010/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6)
- [All run steps](http://localhost:8010/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/steps)
- [Four planning calls](http://localhost:8010/runs/a391887e-b5b4-44a5-b5b3-2698fd2ab3c6/model-calls)
- [Operator decision and approval consumption](http://localhost:8010/approvals/e5b02904-382b-48fc-a550-9981374337f0)
- [Step 6 get_service_health result](http://localhost:8010/tool-executions/b252204b-bc4f-4af3-b250-dc731ce6728d)
- [Step 11 get_recent_deployments result](http://localhost:8010/tool-executions/89ab3c98-ee4e-44b6-a766-b8d284b3c0e7)
- [Step 16 search_logs result](http://localhost:8010/tool-executions/71d39fc3-274b-4332-863c-4b2352fa9b22)
- [Step 22 rollback_deployment result](http://localhost:8010/tool-executions/9883fc46-d2b9-4e36-8401-a8b59a3717b7)
- [Step 23 get_service_health result](http://localhost:8010/tool-executions/a11e5f72-72e7-419d-a0f2-53be03b9011e)

To replay it, use the [approval walkthrough](approvals.md#run-the-demo).
