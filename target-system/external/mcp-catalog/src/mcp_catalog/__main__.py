"""uvicorn 진입점. 로컬 실험 환경에서만 사용한다."""

import uvicorn

from mcp_catalog.app import app


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=8091)


if __name__ == "__main__":
    main()
