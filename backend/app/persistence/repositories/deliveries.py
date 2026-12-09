"""Data access for deliveries: Pull Requests and patches (SDS 3.5.22)."""

from sqlalchemy import select

from app.business.entities import Delivery
from app.persistence.database import models as M
from app.persistence.database.unit_of_work import UnitOfWork, orm
from app.persistence.mappings import maybe
from app.persistence.repositories import base


def get(uow: UnitOfWork, delivery_id: int) -> Delivery | None:
    return base.get(uow, Delivery, delivery_id)


def add(uow: UnitOfWork, d: Delivery) -> Delivery:
    return base.add(uow, d)


def latest(uow: UnitOfWork, project_id: int) -> Delivery | None:
    return maybe(
        orm(uow).scalar(
            select(M.Delivery)
            .where(M.Delivery.project_id == project_id)
            .order_by(M.Delivery.id.desc())
        )
    )
