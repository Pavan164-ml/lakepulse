# Next up

Agreed 19 Dec 2026. 1 and 2 are built. 3 is set on the endpoint, but a test showed no sign it is enforced.

1. **MLflow tracing**: record each agent run as spans (model call, tool call, time taken), so a demo can show
   what the agent did and where the time went.
2. **Evaluation with LLM judges**: today `tests/eval/cases.yml` checks which tool ran and matches patterns in
   the answer. Add MLflow LLM judges that score whether the answer is correct and grounded in the data.
3. **Guardrails through AI Gateway**: stop private details and unsafe requests getting through, and cover the
   security side. First check what AI Gateway offers on Free Edition.

Order: tracing first, because the other two are easier to debug with it.

## PulseLake as an MCP server (added 24 Dec 2026)

Idea from [family-health-mcp](https://github.com/adonis-cyril/family-health-mcp) (MIT): a small read-only server
that lets Claude, ChatGPT and others ask about health data. PulseLake already has the data and the tools, but
only its own app can use them. Expose the same tools over MCP; don't copy that server's Google Health and
Cloudflare setup.

```
Claude / ChatGPT ──OAuth──► MCP server (second Databricks App, /mcp) ─┐
                                                                      ├──► agent/tools.py ──► gold tables
PulseLake app ──► agent loop ─────────────────────────────────────────┘
```

Steps, in order:

1. **Run it locally**: a thin `mcp_server.py` that publishes a chosen list of read-only tools from `REGISTRY`.
   Start with daily metrics, weekly summary, workouts and patterns. Leave out `run_sql`, Obsidian notes, and anything that
   writes or deletes memory: once a tool is on MCP, its results go to an outside AI company.
2. **Tell the model how to read the data**: server instructions and `readOnlyHint` on each tool. Worth borrowing:
   "a missing day means no data, never zero", and saying how late the data can be.
3. **Host it on Databricks Apps** with OAuth. Personal access tokens don't work there. Free Edition allows 3 apps
   and stops each one 24 hours after it starts, so check that a restart is bearable before relying on it.
4. **Trace and test it**: MLflow spans for MCP calls, and a test that private tools are never listed.

Later, maybe: a morning summary from a scheduled Claude task, and heart-rate alerts that need two readings in a
row past the limit. Family members' data is out for now: every table assumes one person.

Done when: Claude answers "how did I sleep this week?" through MCP with the same numbers as the app.

Understand first: what MCP adds over plain function calling, how the OAuth sign-in works, and how many tool
calls one question makes.

## Dates and tables (agreed 19 Dec 2026)

- Every note gets its date from the file name or the template's `date`, `start_date`, `started` or `date_of_inception` property.
- Journal and other free text stay as notes, joined by date and `[[links]]`. Only things that are counted or
  filtered need their own table (habits already have one).
- Embeddings later, only when keyword search and links miss real questions. A small vault needs no vector index:
  one vector per note in a table is enough.

## Video series (idea)

Build in public: a step-by-step YouTube series from setup onwards, not only a demo, embedded on the portfolio
site. Record on a fake vault and test data only.
