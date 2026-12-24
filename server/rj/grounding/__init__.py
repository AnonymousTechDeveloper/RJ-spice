"""Fact grounding: look up real information about tracks before the LLM writes.

Small LLMs (and even big ones) happily invent music trivia. To keep the RJ
honest we fetch verifiable facts from free public sources and tell the model
to only state facts from that list. See ``docs/architecture.md#grounding``.
"""

from .facts import Grounder, TrackFacts

__all__ = ["Grounder", "TrackFacts"]
