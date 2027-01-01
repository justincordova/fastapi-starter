"""Import every model module here, so Alembic can see its tables."""

from app.core.database import Base
from app.modules.example.models import Example

__all__ = ["Base", "Example"]
