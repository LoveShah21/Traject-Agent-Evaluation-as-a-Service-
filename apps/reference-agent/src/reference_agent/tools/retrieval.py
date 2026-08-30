from typing import Any, Dict, List


_KNOWLEDGE_COLLECTIONS = {
    "flight_policies": [
        {
            "doc_id": "doc_baggage_01",
            "content": "Standard baggage policy allows 1 carry-on (up to 8kg) and 1 checked bag (up to 23kg). Excess baggage fee is $50 per bag.",
            "relevance_score": 0.94
        },
        {
            "doc_id": "doc_refund_02",
            "content": "Non-refundable tickets can be cancelled within 24 hours of booking for a full refund without penalty fees.",
            "relevance_score": 0.88
        }
    ],
    "system_specs": [
        {
            "doc_id": "doc_arch_01",
            "content": "Traject uses ClickHouse for raw spans and PostgreSQL for transactional state, runs, and regression records.",
            "relevance_score": 0.96
        },
        {
            "doc_id": "doc_eval_02",
            "content": "Evaluation runs are immutable snapshots of agent versions, dataset versions, and weighted evaluator configurations.",
            "relevance_score": 0.91
        }
    ]
}


def retrieve_context(query: str, collection: str = "flight_policies", top_k: int = 2) -> Dict[str, Any]:
    """Mock document retrieval tool returning context passages from a knowledge collection."""
    docs = _KNOWLEDGE_COLLECTIONS.get(collection, _KNOWLEDGE_COLLECTIONS["flight_policies"])
    return {
        "query": query,
        "collection": collection,
        "documents": docs[:top_k],
        "total_retrieved": len(docs[:top_k]),
        "status": "success"
    }
