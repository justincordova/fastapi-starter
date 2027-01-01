"""Business logic. Services flush but never commit; the route decides when work is final."""

import uuid
from collections.abc import Sequence

from psycopg.errors import UniqueViolation
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.modules.example.models import Example
from app.modules.example.schemas import ExampleCreate, ExamplePage, ExampleUpdate


async def list_examples(session: AsyncSession, page: ExamplePage) -> tuple[Sequence[Example], int]:
    """One page, oldest first, and the total number of examples."""
    query = select(Example).order_by(Example.id).limit(page.limit).offset(page.offset)
    examples = (await session.scalars(query)).all()
    total = await session.scalar(select(func.count()).select_from(Example))
    return examples, total or 0


async def get_example(session: AsyncSession, example_id: uuid.UUID) -> Example:
    example = await session.get(Example, example_id)
    if example is None:
        raise NotFoundError(f"Example with ID {example_id} not found")
    return example


async def create_example(session: AsyncSession, data: ExampleCreate) -> Example:
    example = Example(**data.model_dump())
    session.add(example)
    await flush_unique_email(session)
    return example


async def update_example(session: AsyncSession, example: Example, data: ExampleUpdate) -> Example:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(example, field, value)
    await flush_unique_email(session)
    return example


async def delete_example(session: AsyncSession, example: Example) -> None:
    await session.delete(example)
    await session.flush()


async def flush_unique_email(session: AsyncSession) -> None:
    """Let the constraint decide. Checking first would miss a request that runs in between."""
    try:
        await session.flush()
    except IntegrityError as error:
        if isinstance(error.orig, UniqueViolation):
            raise ConflictError("An example with this email already exists") from error
        raise
