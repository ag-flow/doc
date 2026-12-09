"""Barème HTTP unique des refus de la bibliothèque de templates (T5, lot 2).

Les modules de la bibliothèque lèvent des exceptions métier ; chaque route REST
qui les appelle s'enveloppe de `library_errors()`, et la même faute rend le même
code partout :

- 404 : template introuvable ;
- 409 : création d'un slug déjà installé ;
- 413 : fichier ou archive au-delà d'une borne (taille, nombre d'entrées) ;
- 415 : fichier ni `.yaml` ni `.zip` ;
- 422 : YAML, héritage, vue ou archive invalide — le détail dit quoi corriger
  (`file` pour une vue, `entry` pour une entrée d'archive).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import HTTPException

from docflow.templates.archive import ArchiveError, ArchiveTooLargeError
from docflow.templates.bundle import TemplateViewError
from docflow.templates.catalog import TemplateNotFoundError
from docflow.templates.envelope import TemplateInputError
from docflow.templates.library_ops import (
    TemplateExistsError,
    UnsupportedUploadError,
    UploadTooLargeError,
)
from docflow.templates.list_view_schemas import view_error_detail


def archive_error_detail(exc: ArchiveError) -> dict[str, Any]:
    """Corps d'un refus d'archive : l'entrée fautive, quand il y en a une."""
    return {"message": str(exc), "entry": exc.entry}


@contextmanager
def library_errors() -> Iterator[None]:
    """Traduit les refus de la bibliothèque en `HTTPException`."""
    try:
        yield
    except TemplateViewError as e:
        raise HTTPException(status_code=422, detail=view_error_detail(e)) from e
    except ArchiveTooLargeError as e:
        raise HTTPException(status_code=413, detail=archive_error_detail(e)) from e
    except ArchiveError as e:
        raise HTTPException(status_code=422, detail=archive_error_detail(e)) from e
    except UploadTooLargeError as e:
        raise HTTPException(status_code=413, detail=str(e)) from e
    except UnsupportedUploadError as e:
        raise HTTPException(status_code=415, detail=str(e)) from e
    except TemplateInputError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except TemplateExistsError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except TemplateNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
