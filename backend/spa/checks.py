from pathlib import Path

from django.conf import settings
from django.core.checks import CheckMessage, Error, register

from spa.build import index_file


@register("spa", deploy=True)
def frontend_build_check(app_configs: object, **kwargs: object) -> list[CheckMessage]:
    """``check --deploy`` fails without the frontend build, so a broken image can't start.

    Only a deploy check: in development Vite serves the app and the build may not exist.
    """
    index = index_file(Path(settings.FRONTEND_DIST_DIR))
    if index.is_file():
        return []
    return [
        Error(
            f"The frontend build is missing: {index} does not exist.",
            hint="Run `npm run build` in frontend/, or set FRONTEND_DIST_DIR to the build folder.",
            id="spa.E001",
        )
    ]
