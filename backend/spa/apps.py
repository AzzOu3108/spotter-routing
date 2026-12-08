from django.apps import AppConfig


class SpaConfig(AppConfig):
    """Serves the built React app next to the API, on one origin (DEV-34)."""

    name = "spa"

    def ready(self) -> None:
        # Registers the deploy check.
        from spa import checks  # noqa: F401
