import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "incident_intelligence.incident_query.service:app_from_environment",
        factory=True,
        host=os.environ.get("INTELLIGENCE_API_HOST", "0.0.0.0"),
        port=int(os.environ.get("INTELLIGENCE_API_PORT", "8093")),
    )
