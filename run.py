"""Script de arranque del servidor Uvicorn para desarrollo local y despliegue."""

import uvicorn
from dotenv import load_dotenv

from app.config import settings

load_dotenv()

if __name__ == "__main__":
    is_managed_port = settings.PORT is not None or settings.is_production
    host = "0.0.0.0" if is_managed_port else settings.APP_HOST
    port = settings.PORT if settings.PORT is not None else settings.APP_PORT
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=not is_managed_port,
    )
