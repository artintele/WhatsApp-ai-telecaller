"""Org onboarding ingestion: normalize many source types -> chunk -> embed -> kb_chunk.

Everything a connector produces flows through one path (chunk -> writer) into the
existing ``kb_chunk`` table, read back by the existing ``knowledge_fetch`` — no second
retrieval path. External deps (HTTP, PDF lib, multimodal model) sit behind Protocols
with MOCK doubles so the suite stays deterministic and offline.
"""
