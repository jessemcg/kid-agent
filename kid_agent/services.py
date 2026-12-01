"""Reserved protocols; the first release exposes no unavailable service controls."""
from typing import Protocol


class ArtService(Protocol):
    def create_variant(self, project_id: str, model: str, prompt: str, *, source_asset: str | None = None) -> str: ...


class PlaytestService(Protocol):
    def isolated_test(self, snapshot_id: str, checks: tuple[str, ...]) -> tuple[str, ...]: ...
