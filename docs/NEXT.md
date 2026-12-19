# Next up

Agreed 19 Dec 2026. 1 and 2 are built. 3: AI Gateway guardrails are set on the endpoint, but a test showed no sign they are enforced, so the checks now also run in code (`agent/guardrails.py`).

1. **MLflow tracing**: record each agent run as spans (model call, tool call, time taken), so a demo can show
   what the agent did and where the time went.
2. **Evaluation with LLM judges**: today `tests/eval/cases.yml` checks which tool ran and matches patterns in
   the answer. Add MLflow LLM judges that score whether the answer is correct and grounded in the data.
3. **Guardrails through AI Gateway**: stop private details and unsafe requests getting through, and cover the
   security side. First check what AI Gateway offers on Free Edition.
   Status: code-side checks built and tested. Still to do: re-test the endpoint with a plain request holding a fake
   email (no tools). Gateway guardrails skip tool calls and intermediate answers anyway, so keep the code checks.

Order: tracing first, because the other two are easier to debug with it.

## Dates and tables (agreed 19 Dec 2026)

- Every note gets its date from the file name or the template's `date`, `start_date`, `started` or `date_of_inception` property.
- Journal and other free text stay as notes, joined by date and `[[links]]`. Only things that are counted or
  filtered need their own table (habits already have one).
- Embeddings later, only when keyword search and links miss real questions. A small vault needs no vector index:
  one vector per note in a table is enough.

## Video series (idea)

Build in public: a step-by-step YouTube series from setup onwards, not only a demo, embedded on the portfolio
site. Record on a fake vault and test data only.
