from typing import Any, Dict, List


_MOCK_SEARCH_DATABASE = [
    {
        "keywords": ["flight", "paris", "tokyo", "booking", "airline"],
        "title": "Global Airways Flight Schedule",
        "snippet": "Flight GA-102 departs Paris (CDG) at 09:30 AM and arrives in Tokyo (HND) at 06:45 AM next day. Price: $850.",
        "url": "https://flights.example.com/ga102"
    },
    {
        "keywords": ["flight", "london", "new york", "jfk", "heathrow"],
        "title": "Transatlantic Express Booking",
        "snippet": "Flight TE-404 departs London (LHR) at 11:00 AM and arrives in New York (JFK) at 02:15 PM. Price: $620.",
        "url": "https://flights.example.com/te404"
    },
    {
        "keywords": ["weather", "tokyo", "forecast"],
        "title": "Tokyo Weather Service",
        "snippet": "Current weather in Tokyo: 22°C, mostly sunny with light breeze.",
        "url": "https://weather.example.com/tokyo"
    },
    {
        "keywords": ["opentelemetry", "traces", "otlp", "spans", "traject"],
        "title": "OpenTelemetry Trace Specification",
        "snippet": "OpenTelemetry traces model execution flow as a DAG of spans containing timestamp, parent_span_id, and typed attributes.",
        "url": "https://opentelemetry.io/docs/concepts/signals/traces/"
    },
    {
        "keywords": ["statistical", "process", "control", "spc", "cusum"],
        "title": "Statistical Quality Monitoring Handbook",
        "snippet": "Statistical Process Control (SPC) uses control limits (Shewhart, CUSUM) to identify statistically significant drift from baseline performance.",
        "url": "https://stats.example.org/spc-guide"
    }
]


def web_search(query: str, max_results: int = 3) -> Dict[str, Any]:
    """Mock web search tool returning matching document snippets."""
    q = query.lower()
    results: List[Dict[str, str]] = []

    for entry in _MOCK_SEARCH_DATABASE:
        score = sum(1 for kw in entry["keywords"] if kw in q)
        if score > 0 or any(word in entry["snippet"].lower() for word in q.split()):
            results.append({
                "title": entry["title"],
                "snippet": entry["snippet"],
                "url": entry["url"]
            })

    if not results:
        # Fallback snippet
        results.append({
            "title": f"Search Results for: {query}",
            "snippet": f"Found general informational resources matching '{query}'.",
            "url": f"https://search.example.com?q={query}"
        })

    return {
        "query": query,
        "results": results[:max_results],
        "count": len(results[:max_results]),
        "status": "success"
    }
