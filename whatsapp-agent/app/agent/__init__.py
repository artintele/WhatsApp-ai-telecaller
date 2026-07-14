"""Agent tool layer: a registry of action tools the AI can invoke.

Minimal by design — a Tool Protocol + ToolRegistry that hold org-scoped action tools
(payment links, location). Tools that message the customer send through the standard
anti-ban gate, never around it.
"""
