from typing import Annotated

import structlog
from fastapi import APIRouter, Query, status

from app.core.database import SessionDep
from app.core.responses import DataResponse, ListResponse, MessageResponse, error_docs
from app.modules.example import service
from app.modules.example.dependencies import ExampleDep
from app.modules.example.schemas import ExampleCreate, ExamplePage, ExampleRead, ExampleUpdate

logger = structlog.stdlib.get_logger(__name__)

router = APIRouter(prefix="/example", tags=["example"])


@router.get("")
async def list_examples(
    session: SessionDep, page: Annotated[ExamplePage, Query()]
) -> ListResponse[ExampleRead]:
    examples, total = await service.list_examples(session, page)
    return ListResponse(data=[ExampleRead.model_validate(row) for row in examples], count=total)


@router.post("", status_code=status.HTTP_201_CREATED, responses=error_docs(409, 413))
async def create_example(session: SessionDep, data: ExampleCreate) -> DataResponse[ExampleRead]:
    example = await service.create_example(session, data)
    await session.commit()
    logger.info("Example created", example_id=str(example.id))
    return DataResponse(data=ExampleRead.model_validate(example))


@router.get("/{example_id}", responses=error_docs(404))
async def get_example(example: ExampleDep) -> DataResponse[ExampleRead]:
    return DataResponse(data=ExampleRead.model_validate(example))


@router.patch("/{example_id}", responses=error_docs(404, 409, 413))
async def update_example(
    session: SessionDep, example: ExampleDep, data: ExampleUpdate
) -> DataResponse[ExampleRead]:
    example = await service.update_example(session, example, data)
    await session.commit()
    return DataResponse(data=ExampleRead.model_validate(example))


@router.delete("/{example_id}", responses=error_docs(404))
async def delete_example(session: SessionDep, example: ExampleDep) -> MessageResponse:
    await service.delete_example(session, example)
    await session.commit()
    return MessageResponse(message="Example deleted successfully")
