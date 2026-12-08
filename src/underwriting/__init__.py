"""Intake agent from the Week 8 underwriting pipeline, vendored in M0 (WEE-5).

Only the intake slice came over: the agent, its prompt, models, ports, the Anthropic
adapter, pricing, tracing and retry. New adapters (OllamaLLM in M3, BedrockLLM in M6)
go in `underwriting/adapters/`.
"""
