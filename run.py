"""Script de arranque del servidor Uvicorn para desarrollo local."""

import uvicorn
from dotenv import load_dotenv

from app.config import settings

load_dotenv()

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=not settings.is_production,
    )
