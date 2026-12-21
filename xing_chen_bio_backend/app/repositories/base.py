"""Soft-delete-safe base repository for the single-tenant application."""

from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy import Select, func, select

from app.core.constants import DELETED_AT_ZERO
from app.extensions import db
from app.models.base import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


class BaseRepository(Generic[ModelT]):
    """Generic repository enforcing sentinel soft-delete filtering."""

    model: type[ModelT]

    def __init__(self, model: type[ModelT]) -> None:
        self.model = model

    def base_query(
        self,
        *,
        include_deleted: bool = False,
    ) -> Select[tuple[ModelT]]:
        stmt = select(self.model)
        if not include_deleted and hasattr(self.model, "deleted_at"):
            stmt = stmt.where(self.model.deleted_at == DELETED_AT_ZERO)
        return stmt

    def get_by_id(
        self,
        record_id: int,
        *,
        include_deleted: bool = False,
    ) -> ModelT | None:
        stmt = self.base_query(include_deleted=include_deleted).where(self.model.id == record_id)
        return db.session.scalars(stmt).first()

    def paginate(
        self,
        stmt: Select[tuple[ModelT]],
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ModelT], int]:
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int(db.session.scalar(count_stmt) or 0)
        offset = (page - 1) * page_size
        items = list(db.session.scalars(stmt.offset(offset).limit(page_size)).all())
        return items, total

    def add(self, instance: ModelT) -> ModelT:
        db.session.add(instance)
        return instance
