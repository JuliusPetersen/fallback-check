#!/bin/sh
# Render the stand-in run as the public page.
python3 -m fallback_check.report results/run-workers-ai.json public/index.html \
  "Stand-in run: open models on Cloudflare Workers AI behind the same OpenAI-style API that Langdock's Completion API uses. gpt-oss-120b plays the agent's model and gpt-oss-20b the fallback: one family, large and small, like GPT-6 Sol and GPT-6 Luna. It shows the method; it is not a measurement of Luna."
