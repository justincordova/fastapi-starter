import uuid
from typing import Annotated

from fastapi import Depends

from app.core.database import SessionDep
from app.modules.example import service
from app.modules.example.models import Example


async def find_example(example_id: uuid.UUID, session: SessionDep) -> Example:
    return await service.get_example(session, example_id)


ExampleDep = Annotated[Example, Depends(find_example)]
"""The example named in the path. Responds 404 when there is none."""
