# fallback-check

When a Langdock user runs out of included usage, every agent either answers with a cheaper fallback model or stops. Langdock asks each agent owner to choose, and its docs say to block agents "where a fallback answer would mislead". Nobody can see which agents those are. This tool finds out with the agent's own test cases.

Report of the stand-in run: `public/index.html` (link added once published).

## What it does

1. Reads an agent's test set in the CSV format of Langdock's Agent Evals (`prompt`, `must_contain`, `must_not_contain`, `reference_answer`, `expected_tools`). Optional extra columns are `id`, `critical` and `source`.
2. Runs every case on the agent's model and on the fallback model.
3. Grades each answer like Agent Evals does, with a keyword check, an AI judge against the owner's reference answer and a tool check.
4. Repeats every case two more times on both models, because the same model can answer the same question differently.
5. Lists the disagreeing answers for the owner to read and confirm. Corrections go into `audit.csv` and are shown on the page.
6. Recommends Block usage, Switch model or "not enough evidence, add N cases" for each agent, with the cost per 1,000 answers on both models.

## The decision rule

A case breaks when every answer on the agent's model is right and at least one answer on the fallback is wrong. One wrong answer is enough, because a user only sees one answer. A better fallback answer on another case does not cancel a break, because it reaches a different user.

The tool blocks when a case marked critical breaks, or when even the optimistic 90% Wilson bound of the break rate is above the owner's tolerance (default 10%). It switches when the pessimistic bound is within the tolerance. Anything in between means the cases cannot tell yet. With 0 breaks in 12 cases the upper bound is still 18%, so the owner needs about 25 clean cases to accept a 10% tolerance. If even 50 cases (Langdock's maximum per test set) could not clear it, the tool blocks.

## Result of the stand-in run (28 Nov 2026)

Three agents with 12 cases each. gpt-oss-120b plays the agent's model and gpt-oss-20b the fallback, on Cloudflare Workers AI. Their cost gap is about 1.8x, much smaller than the 20x between GPT-6.2 Sol and GPT-6 Luna. Llama 3.3 70B is the judge, from a different model family. This run re-ran only disagreeing cases (see below).

| Agent | Test data | Recommendation |
|---|---|---|
| Urlaub und Arbeitszeit | Questions on the Bundesurlaubsgesetz and Arbeitszeitgesetz, answers from the official text | Block usage. On two different questions the fallback was wrong in one of three runs. It cited § 4 instead of § 7 for paying out leave, and it invented a year. Two breaks in 12 is more than any test set of up to 50 cases could clear for a 10% tolerance. |
| Hilfe zu Nutzungslimits | Real user questions about Langdock's limits from Trustpilot, G2 and partner blogs | Block usage. In two of three runs the fallback gave admins wrong advice. Once it told them to switch off Extra Usage to keep the agent on its model, which does the opposite. |
| Vertragsverlängerung prüfen | 12 contracts from CUAD with expert labels for renewal term, notice period and governing law | Not enough evidence. No breaks, but 12 cases cannot show it. The 25-case set is ready in `agents/contract-renewal-25`. |

This is a method demo, not a measurement of GPT-6 Luna. The tool talks to any OpenAI-compatible endpoint, so a run against Langdock's Completion API only needs a different base URL and an API key.

## What broke, and what changed because of it

- **A correct answer failed the keyword check.** The model wrote "§ 3" with a narrow no-break space (U+202F), so a plain substring match missed it. Both sides are now normalised.
- **The keyword check punished the stronger model.** It wrote "Kalifornien" and "zehn Stunden" where the test expected "California" and "10". The first run showed the fallback as better on four cases for that reason alone. Keywords now accept alternatives (`California|Kalifornien`).
- **The judge was wrong more often than the fallback.** In the final run the judge failed 9 fallback answers on cases where the models disagreed. When I read them, 5 were correct. It cannot see the agent's knowledge, so it marks true extra details as wrong. Rewriting its prompt to fail only contradictions did not fix that. What fixed it is a review step where the owner reads the disagreeing answers, a few minutes of reading. My rule in that review: an answer is wrong if its outcome, a number, a date or the cited paragraph is wrong, or if its advice does the opposite. A wrong sub-paragraph with the right paragraph and outcome passes.
- **Majority voting would have hidden real errors.** The first version took the majority of three runs per case. After my review, two leave questions had exactly one wrong fallback answer in three runs, an invented year and a wrong paragraph. A vote passes both, but the employee who gets that answer is misled. The rule now counts any wrong answer.
- **Re-running only disagreements missed rare errors.** An independent review of this project pointed out that the run above repeated only the cases where the first two answers disagreed. A fallback that is wrong one time in three can still give a right first answer, and then it never gets a second look. hr-02 was only caught because the judge wrongly failed its first answer. The default now repeats every case three times on both models. The run on this page used the old, cheaper mode and has not been repeated yet, so its numbers can only go up.

## What is not validated yet

- No run on real Langdock models yet. Langdock's free trial includes €5 of model credit, which should cover one run of these three agents on GPT-6.2 Sol and GPT-6 Luna. Not tried.
- The Agents API backend (`--backend langdock-agent`) follows Langdock's API docs and is unit-tested against the documented response format, but it has not been run against a live workspace. Agents with integration actions are refused, because the API cannot attach actions to a temporary agent.
- The owner review in this run is mine. Real agent owners have not used the tool.
- Langdock's own keyword check may already handle no-break spaces. I could not test it without a workspace.

## What exists already

Langdock's Agent Evals runs a test set on the agent's own model only. Microsoft's Copilot Agent Kit Model Assessment (November 2026) compares an agent's tests before and after a model migration on Copilot Studio. I found nothing that tests a usage-limit fallback or recommends Switch or Block, after 45 searches across Langdock's docs, competitors, eval tools, GitHub and blogs on 28 Nov 2026.

## Run it

Python 3.9 or newer, standard library only.

```sh
python3 -m unittest discover -s tests -t .
# local stand-in models (needs a Cloudflare login for wrangler)
cd proxy && npx wrangler dev --port 8823 && cd ..
python3 -m fallback_check.run agents/hr-urlaub agents/usage-help agents/contract-renewal \
  --primary gpt-oss-120b --fallback gpt-oss-20b --judge llama-3.3-70b \
  --neuron-budget 8000 --prices prices.workers-ai.json --out results/run-workers-ai.json
./scripts/render_report.sh
```

Against Langdock (model ids from `GET /openai/eu/v1/models`):

```sh
export LANGDOCK_API_KEY=...
python3 -m fallback_check.run agents/usage-help --base-url https://api.langdock.com/openai/eu/v1 \
  --key-env LANGDOCK_API_KEY --primary <sol-id> --fallback <luna-id> --judge <judge-id> \
  --prices prices.langdock.json --cache .cache/langdock --out results/run-langdock.json
```

Every call is cached by its content, so re-grading or re-rendering costs nothing.

## Data and sources

- CUAD v1, Hendrycks et al. 2021, CC BY 4.0. Excerpts and labels in `agents/contract-renewal*` come from it; `scripts/build_contract_cases.py` rebuilds them.
- BUrlG and ArbZG from gesetze-im-internet.de (official works).
- `agents/usage-help/knowledge.md` is my own summary of Langdock's public docs, read 28 Nov 2026. The questions paraphrase real reviews, each with its source in the CSV.

Built with Claude Code. I framed the problem, chose the decision rule, wrote the test sets, read every answer and made the product decisions.

Julius Petersen, MSc student at Nova SBE, Lisbon. [LinkedIn](https://www.linkedin.com/in/julius-petersen-is). Independent project, not made with or endorsed by Langdock.
