"""Exceptions for the studio ProductionClient."""


class ProductionClientError(Exception):
    """Base exception raised by ProductionClient / AsyncProductionClient."""


class HumanApprovalRequiredError(ProductionClientError):
    """Raised when a job dispatch violates human-in-the-loop approval gates."""


class StudioApiError(ProductionClientError):
    """Raised when sakhr-sci-fi-studio returns an HTTP error status."""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Studio API error {status_code}: {detail}")
