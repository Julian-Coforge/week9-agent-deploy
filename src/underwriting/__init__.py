"""Intake agent from the Week 8 underwriting pipeline, vendored in M0 (WEE-5).

Only the intake slice came over: the agent, its prompt, models, ports, pricing,
tracing and retry. The vendored Anthropic adapter was replaced by OpenAILLM in M1b.
New adapters (OllamaLLM in M3, BedrockLLM in M6) go in `underwriting/adapters/`.
"""
