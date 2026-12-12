from pydantic import BaseModel


class PaginatedResponse[T](BaseModel):
    """Standard pagination envelope returned by list endpoints."""

    items: list[T]
    total: int
    limit: int
    offset: int
