from decimal import Decimal

import pytest

from evals.search.dataset import Product, Query


@pytest.fixture
def queries() -> list[Query]:
    return [
        Query(id="head-01", type="head", query="nitrile gloves", note="Gloves made of nitrile"),
        Query(id="attribute-01", type="attribute", query="scale under $50", note="A cheap scale"),
    ]


@pytest.fixture
def products() -> dict[str, Product]:
    return {
        name: Product(
            id=name,
            title=f"Product {name}",
            brand="Acme",
            category="Industrial & Scientific > Gloves",
            price=Decimal("19.99"),
            average_rating=Decimal("4.5"),
            rating_count=12,
            features=["Powder free", "Box of 100"],
            image_url="https://example.test/a.jpg",
        )
        for name in ("A", "B", "C")
    }
