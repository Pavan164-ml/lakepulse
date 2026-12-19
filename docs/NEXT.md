# Next up

Agreed 19 Dec 2026. 1 and 2 are built. 3 is set on the endpoint, but a test showed no sign it is enforced.

1. **MLflow tracing**: record each agent run as spans (model call, tool call, time taken), so a demo can show
   what the agent did and where the time went.
2. **Evaluation with LLM judges**: today `tests/eval/cases.yml` checks which tool ran and matches patterns in
   the answer. Add MLflow LLM judges that score whether the answer is correct and grounded in the data.
3. **Guardrails through AI Gateway**: stop private details and unsafe requests getting through, and cover the
   security side. First check what AI Gateway offers on Free Edition.

Order: tracing first, because the other two are easier to debug with it.

## Video series (idea)

Build in public: a step-by-step YouTube series from setup onwards, not only a demo, embedded on the portfolio
site. Record on a fake vault and test data only.
