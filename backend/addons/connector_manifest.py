"""Manifest models for connectors: add-ons that send Grimoire content elsewhere.

A connector describes another service - a virtual tabletop, a chat bot - and
the requests that put a map, a token, a track, a handout or a character into
it. Grimoire makes every one of those requests itself. The definition only
says what to send where; it never runs code and never sees the user's key,
which Grimoire adds to each request on the way out (see
``backend/services/connectors``). That is why a connector may not have a
script: a script would have to be handed the key to do anything useful.

Kept apart from ``manifest.py`` for the reason ``importer_manifest`` is: almost
nothing is shared beyond the envelope.

Templates
---------
Paths, JSON bodies and multipart fields are templates. ``{a.b}`` is replaced
by a value from one of these namespaces:

``item``     the thing being sent (its fields depend on the content kind)
``files``    the files Grimoire makes for it, as multipart parts
``targets``  the ids the user picked (``{targets.campaign}``)
``options``  the values the user set in the send dialog
``saved``    values saved from an earlier step's response
``remote``   ``remote.id``: what an earlier send of the same item left behind
``address``  the service's address

A JSON string that is exactly one placeholder becomes that value as it is - a
number, a list, an object - so ``"{item.sections}"`` sends a whole structure.
Anywhere else, the value is written in as text. In a path every value is
escaped as one URL segment, so a value can never add a segment or leave the
service's address.
"""
import re
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .constants import MAX_PATTERN_LENGTH
from .jsonpath import JsonPathError, compile_path

#: What Grimoire can send, and the files and fields each provides.
CONTENT_KINDS: dict[str, dict[str, tuple[str, ...]]] = {
    "map": {
        "files": ("uvtt", "image"),
        "item": ("name", "description", "grid_px", "width_cells", "height_cells"),
    },
    "token": {"files": ("image",), "item": ("name",)},
    "audio": {"files": ("audio",), "item": ("name", "artist", "album", "duration")},
    "handout": {"files": (), "item": ("name", "markdown", "campaign")},
    "character": {
        "files": ("portrait", "token"),
        "item": ("name", "status", "system", "sections"),
    },
}

NAMESPACES = frozenset({"item", "files", "targets", "options", "saved", "remote", "address"})

#: ``{namespace.path}`` inside a template. Names are plain identifiers, so a
#: brace in ordinary text (``{}`` or ``{ x }``) is left alone.
PLACEHOLDER = re.compile(r"\{([a-z_]+(?:\.[A-Za-z0-9_]+)*)\}")

_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
#: A header a definition may carry the key in. Not one that would change how
#: the request is framed or routed.
_HEADER = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_RESERVED_HEADERS = frozenset(
    {"host", "content-length", "content-type", "transfer-encoding", "connection", "cookie"}
)

MAX_STEPS = 8
MAX_TARGETS = 4
MAX_OPTIONS = 10
MAX_TEMPLATE_DEPTH = 8


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def placeholders(value: Any, depth: int = 0) -> list[str]:
    """Every placeholder in a template tree, as ``namespace.path`` strings."""
    if depth > MAX_TEMPLATE_DEPTH:
        raise ValueError(f"templates may nest at most {MAX_TEMPLATE_DEPTH} levels deep")
    if isinstance(value, str):
        return PLACEHOLDER.findall(value)
    if isinstance(value, list):
        return [p for item in value for p in placeholders(item, depth + 1)]
    if isinstance(value, dict):
        found = []
        for key, item in value.items():
            found += placeholders(key, depth + 1) + placeholders(item, depth + 1)
        return found
    return []


def _check_placeholders(value: Any, what: str) -> None:
    for name in placeholders(value):
        namespace = name.split(".", 1)[0]
        if namespace not in NAMESPACES:
            raise ValueError(f"{what} uses unknown placeholder '{{{name}}}'")


def _relative_path(v: str) -> str:
    """A path joined onto the service's address, so it may not name another host."""
    if not v.startswith("/") or v.startswith("//") or "\\" in v or "?" in v or "#" in v:
        raise ValueError(f"path '{v}' must start with a single '/' and hold no query")
    return v


def _check_path(value: str, what: str) -> str:
    try:
        compile_path(value)
    except JsonPathError as exc:
        raise ValueError(f"{what}: {exc}") from None
    return value


class AddressSpec(_Strict):
    """Where the service lives.

    ``fixed`` names one public service everyone uses (a chat platform's API).
    Without it the address is configurable: an admin may set one for the whole
    server - which may be on the local network - and users may set their own,
    which must be public.
    """

    fixed: Optional[str] = None
    label: str = ""
    placeholder: str = ""

    @field_validator("fixed")
    @classmethod
    def https_only(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.startswith("https://"):
            raise ValueError("address.fixed must be an https:// URL")
        return v


class AuthSpec(_Strict):
    """How the user's key travels: the header it goes in, and its prefix."""

    header: str
    prefix: str = ""
    label: str = ""
    help: str = ""
    # Where to make a key, relative to the address ("/settings/api-keys") or absolute.
    help_url: str = ""
    # What a key looks like, so a paste of the wrong thing is caught before it is sent.
    pattern: Optional[str] = Field(default=None, max_length=MAX_PATTERN_LENGTH)

    @field_validator("header")
    @classmethod
    def plain_header(cls, v: str) -> str:
        if not _HEADER.match(v) or v.lower() in _RESERVED_HEADERS:
            raise ValueError(f"auth.header '{v}' is not a header a key can go in")
        return v

    @field_validator("prefix")
    @classmethod
    def printable_prefix(cls, v: str) -> str:
        if len(v) > 32 or any(not (32 <= ord(c) < 127) for c in v):
            raise ValueError("auth.prefix must be at most 32 printable ASCII characters")
        return v

    @field_validator("pattern")
    @classmethod
    def compiles(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            try:
                re.compile(v)
            except re.error as exc:
                raise ValueError(f"auth.pattern does not compile: {exc}") from None
        return v


class StepSpec(_Strict):
    """One request. ``json`` and ``multipart`` are templates; at most one is used."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    path: str
    query: dict[str, str] = Field(default_factory=dict)
    json_: Any = Field(default=None, alias="json")
    multipart: Optional[dict[str, str]] = None
    # Values to keep from the response, by JSONPath, for later steps (``{saved.x}``).
    save: dict[str, str] = Field(default_factory=dict)
    # Run the step only when this value is present (``when: targets.campaign``),
    # or only when it is not (``unless``).
    when: Optional[str] = None
    unless: Optional[str] = None

    @field_validator("path")
    @classmethod
    def relative_path(cls, v: str) -> str:
        return _relative_path(v)

    @field_validator("save")
    @classmethod
    def saved_paths(cls, v: dict[str, str]) -> dict[str, str]:
        for name, path in v.items():
            if not _NAME.match(name):
                raise ValueError(f"save name '{name}' must be a lower-case identifier")
            _check_path(path, f"save '{name}'")
        return v

    @field_validator("when", "unless")
    @classmethod
    def when_names_a_value(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not re.fullmatch(r"[a-z_]+(\.[A-Za-z0-9_]+)+", v):
            raise ValueError(f"'{v}' must name a value, such as targets.campaign")
        if v is not None and v.split(".", 1)[0] not in NAMESPACES:
            raise ValueError(f"'{v}' names an unknown namespace")
        return v

    @model_validator(mode="after")
    def one_body(self) -> "StepSpec":
        if self.json_ is not None and self.multipart is not None:
            raise ValueError("a step sends 'json' or 'multipart', not both")
        if self.method in ("GET", "DELETE") and (self.json_ is not None or self.multipart):
            raise ValueError(f"a {self.method} step has no body")
        _check_placeholders(
            [self.path, self.query, self.json_, self.multipart or {}], f"step {self.path}"
        )
        if any(p.startswith("files.") for p in placeholders([self.path, self.query, self.json_])):
            raise ValueError(f"step {self.path}: a file can only be sent as a multipart field")
        for name, template in (self.multipart or {}).items():
            inner = placeholders(template)
            if any(p.startswith("files.") for p in inner) and PLACEHOLDER.fullmatch(template) is None:
                raise ValueError(f"step {self.path}: multipart '{name}' must be just the file")
        return self


class TestSpec(StepSpec):
    """The request that checks a key works. ``account`` names who it belongs to."""

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    account: Optional[str] = None

    @field_validator("account")
    @classmethod
    def account_path(cls, v: Optional[str]) -> Optional[str]:
        return _check_path(v, "test.account") if v is not None else v


class TargetSpec(_Strict):
    """Something the user picks to send into, such as a campaign."""

    label: str
    path: str
    list: str
    id: str = "@.id"
    name: str = "@.name"
    detail: Optional[str] = None

    @field_validator("path")
    @classmethod
    def relative_path(cls, v: str) -> str:
        return _relative_path(v)

    @field_validator("list", "id", "name", "detail")
    @classmethod
    def paths(cls, v: Optional[str]) -> Optional[str]:
        return _check_path(v, "target") if v is not None else v


class ChoiceSpec(_Strict):
    value: Union[str, int, float, bool]
    label: str


class OptionSpec(_Strict):
    """A setting the user may change in the send dialog."""

    label: str
    type: Literal["boolean", "number", "text", "select"]
    default: Union[str, int, float, bool, None] = None
    help: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    choices: list[ChoiceSpec] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def choices_for_select(self) -> "OptionSpec":
        if self.type == "select" and not self.choices:
            raise ValueError("a select option needs 'choices'")
        if self.type != "select" and self.choices:
            raise ValueError("only a select option has 'choices'")
        return self


ImageFormat = Literal["png", "jpeg", "webp", "gif"]
AudioFormat = Literal["mp3", "ogg", "wav", "flac", "m4a", "opus", "webm"]


class AcceptSpec(_Strict):
    """What the service takes for one file.

    An image in another format, or over the size, is re-encoded as ``convert``
    when that is set. Audio is never converted: a track the service cannot take
    is refused with a message.
    """

    formats: list[Union[ImageFormat, AudioFormat, Literal["json"]]] = Field(min_length=1)
    max_mb: Optional[float] = Field(default=None, gt=0, le=4096)
    convert: Optional[Literal["webp", "png", "jpeg"]] = None

    @model_validator(mode="after")
    def converts_to_a_format_it_takes(self) -> "AcceptSpec":
        if self.convert is not None and self.convert not in self.formats:
            raise ValueError(f"accept.convert '{self.convert}' must be one of its formats")
        return self


class SendSpec(_Strict):
    """How one kind of content is sent."""

    label: str = ""
    targets: dict[str, Literal["required", "optional"]] = Field(default_factory=dict)
    options: dict[str, OptionSpec] = Field(default_factory=dict)
    accept: dict[str, AcceptSpec] = Field(default_factory=dict)
    steps: list[StepSpec] = Field(min_length=1, max_length=MAX_STEPS)
    # Run instead of ``steps`` when this item was sent here before and left a
    # remote id, so sending again updates it. A 404 falls back to ``steps``.
    update: Optional[list[StepSpec]] = Field(default=None, max_length=MAX_STEPS)
    # The value to remember as the remote id: ``{saved.character_id}``.
    remember: Optional[str] = None
    # Where to see the result: ``{address}/campaigns/{targets.campaign}``.
    link: Optional[str] = None

    @field_validator("options")
    @classmethod
    def option_names(cls, v: dict[str, OptionSpec]) -> dict[str, OptionSpec]:
        if len(v) > MAX_OPTIONS:
            raise ValueError(f"a send has at most {MAX_OPTIONS} options")
        for name in v:
            if not _NAME.match(name):
                raise ValueError(f"option name '{name}' must be a lower-case identifier")
        return v

    @model_validator(mode="after")
    def remembered(self) -> "SendSpec":
        if self.update is not None and self.remember is None:
            raise ValueError("'update' steps need 'remember' to know what to update")
        _check_placeholders([self.remember, self.link], "send")
        return self


class ConnectorSpec(_Strict):
    address: AddressSpec = Field(default_factory=AddressSpec)
    auth: AuthSpec
    test: TestSpec
    targets: dict[str, TargetSpec] = Field(default_factory=dict)
    sends: dict[str, SendSpec] = Field(min_length=1)
    # Where an error response keeps its message, to show the user as is.
    error_message: Optional[str] = None

    @field_validator("targets")
    @classmethod
    def target_names(cls, v: dict[str, TargetSpec]) -> dict[str, TargetSpec]:
        if len(v) > MAX_TARGETS:
            raise ValueError(f"a connector has at most {MAX_TARGETS} targets")
        for name in v:
            if not _NAME.match(name):
                raise ValueError(f"target name '{name}' must be a lower-case identifier")
        return v

    @field_validator("error_message")
    @classmethod
    def message_path(cls, v: Optional[str]) -> Optional[str]:
        return _check_path(v, "error_message") if v is not None else v

    @model_validator(mode="after")
    def sends_fit_their_kind(self) -> "ConnectorSpec":
        for kind, send in self.sends.items():
            if kind not in CONTENT_KINDS:
                raise ValueError(
                    f"sends.{kind}: Grimoire cannot send '{kind}' "
                    f"(it sends {', '.join(CONTENT_KINDS)})"
                )
            provided = CONTENT_KINDS[kind]
            for target in send.targets:
                if target not in self.targets:
                    raise ValueError(f"sends.{kind} uses unknown target '{target}'")
            for name in send.accept:
                if name not in provided["files"]:
                    raise ValueError(f"sends.{kind}.accept: a {kind} has no file '{name}'")
            steps = list(send.steps) + list(send.update or [])
            used = placeholders(
                [[s.path, s.query, s.json_, s.multipart or {}] for s in steps]
                + [send.remember, send.link]
            ) + [c for s in steps for c in (s.when, s.unless) if c]
            saved = {name for s in steps for name in s.save}
            for name in used:
                namespace, _, rest = name.partition(".")
                head = rest.split(".", 1)[0]
                if namespace == "item" and head not in provided["item"]:
                    raise ValueError(f"sends.{kind}: a {kind} has no field 'item.{head}'")
                if namespace == "files" and head not in provided["files"]:
                    raise ValueError(f"sends.{kind}: a {kind} has no file 'files.{head}'")
                if namespace == "targets" and head not in send.targets:
                    raise ValueError(f"sends.{kind} uses target '{head}' it does not list")
                if namespace == "options" and head not in send.options:
                    raise ValueError(f"sends.{kind} uses option '{head}' it does not declare")
                if namespace == "saved" and head not in saved:
                    raise ValueError(f"sends.{kind} uses 'saved.{head}' no step saves")
                if namespace == "remote" and head != "id":
                    raise ValueError(f"sends.{kind}: only 'remote.id' is known")
        return self
