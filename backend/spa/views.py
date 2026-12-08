from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.views.decorators.http import require_safe

from spa.build import index_file


@require_safe
def app_page(request: HttpRequest, path: str) -> HttpResponse:
    """The React app's ``index.html``, for ``/`` and any other page path outside ``/api/``.

    WhiteNoise has already answered for every file in the build. A path that still
    names a file (``/assets/old.js``, ``/robots.txt``) is missing, and gets a 404:
    the page would load as broken JavaScript or CSS.
    """
    if "." in path.rsplit("/", 1)[-1]:
        raise Http404("No such file")
    try:
        html = index_file(Path(settings.FRONTEND_DIST_DIR)).read_bytes()
    except FileNotFoundError:
        raise Http404("The frontend has not been built") from None
    response = HttpResponse(html, content_type="text/html; charset=utf-8")
    # Always revalidated, so a new deploy's asset names are picked up at once.
    response["Cache-Control"] = "no-cache"
    return response
