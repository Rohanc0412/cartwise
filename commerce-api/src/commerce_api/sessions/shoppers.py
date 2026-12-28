"""The reviewers of the dataset that a visitor can sign in as."""

import logging
from http import HTTPStatus

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api import models
from commerce_api.errors import ApiError

logger = logging.getLogger(__name__)

NO_SAMPLE_SHOPPERS = (
    HTTPStatus.SERVICE_UNAVAILABLE,
    "no_sample_shoppers",
    "There are no sample shoppers yet: run make sample-shoppers",
)


class SampleShopper(BaseModel):
    """Holds the real reviewer ID, so it must not be part of an answer; see schemas.Shopper."""

    reviewer_id: str
    display_name: str
    top_categories: list[str]


async def get_sample_shoppers(session: AsyncSession) -> list[SampleShopper]:
    """Return the shoppers that the pipelines chose. Raise ApiError when there are none."""
    rows = await session.scalars(
        select(models.SampleShopper).order_by(models.SampleShopper.position)
    )
    shoppers = [
        SampleShopper(
            reviewer_id=row.shopper_id,
            display_name=row.display_name,
            top_categories=row.top_categories,
        )
        for row in rows
    ]
    if not shoppers:
        logger.warning("the table sample_shoppers is empty: run make sample-shoppers")
        raise ApiError(*NO_SAMPLE_SHOPPERS)
    return shoppers
