from sqlalchemy.exc import IntegrityError


def violated_constraint(error: IntegrityError) -> str | None:
    """The name of the constraint PostgreSQL reported, e.g. "uq_categories_slug"."""
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None)
