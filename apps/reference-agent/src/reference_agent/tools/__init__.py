"""Tools package for Traject Reference Agent."""
from .calculator import calculate
from .search import web_search
from .retrieval import retrieve_context

TOOL_REGISTRY = {
    "calculator": calculate,
    "web_search": web_search,
    "retrieval": retrieve_context,
}

__all__ = [
    "calculate",
    "web_search",
    "retrieve_context",
    "TOOL_REGISTRY",
]
