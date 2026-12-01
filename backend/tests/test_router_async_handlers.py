"""Structural guard: no ``async def`` handler under ``backend/routers/`` does sync ORM work.

FastAPI runs a plain ``def`` handler in its threadpool but an ``async def`` one on
the event loop itself, so a blocking SQLAlchemy query, a parse or a disk write
inside one stalls every other request that worker is serving. The roster import
used to be one: a large ``.rosz`` held up the whole server while it was parsed.

The database is synchronous here, so a handler that takes a ``Session`` (by
annotation or through ``Depends(get_db)``) or opens ``SessionLocal()`` itself
must be a plain ``def``.
"""
import ast
import pathlib
import textwrap

ROUTERS = pathlib.Path(__file__).resolve().parents[1] / "routers"


def _takes_a_session(fn: ast.AsyncFunctionDef) -> bool:
    args = fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
    for arg in args:
        ann = arg.annotation
        if isinstance(ann, ast.Name) and ann.id == "Session":
            return True
        if isinstance(ann, ast.Attribute) and ann.attr == "Session":
            return True
    for default in fn.args.defaults + [d for d in fn.args.kw_defaults if d is not None]:
        if (
            isinstance(default, ast.Call)
            and isinstance(default.func, ast.Name)
            and default.func.id == "Depends"
            and default.args
            and isinstance(default.args[0], ast.Name)
            and default.args[0].id == "get_db"
        ):
            return True
    return False


def _opens_a_session(fn: ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "SessionLocal":
                return True
    return False


def _offenders(source: str) -> list[str]:
    tree = ast.parse(source)
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and (_takes_a_session(node) or _opens_a_session(node))
    ]


def test_no_async_router_handler_uses_the_sync_database():
    found = []
    for path in sorted(ROUTERS.rglob("*.py")):
        for name in _offenders(path.read_text(encoding="utf-8")):
            found.append(f"{path.relative_to(ROUTERS).as_posix()}: {name}")
    assert not found, (
        "async def handlers that use the synchronous database block the event loop; "
        "make them plain def so FastAPI runs them in its threadpool:\n  " + "\n  ".join(found)
    )


def test_the_guard_catches_each_shape():
    src = textwrap.dedent(
        """
        async def by_dependency(db=Depends(get_db)): ...
        async def by_annotation(db: Session): ...
        async def by_dotted_annotation(db: orm.Session): ...
        async def keyword_only(*, db: Session = Depends(get_db)): ...
        async def opens_one():
            db = SessionLocal()
        async def fine(request: Request): ...
        def sync_is_fine(db: Session = Depends(get_db)): ...
        """
    )
    assert sorted(_offenders(src)) == [
        "by_annotation",
        "by_dependency",
        "by_dotted_annotation",
        "keyword_only",
        "opens_one",
    ]
