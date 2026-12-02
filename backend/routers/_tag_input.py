"""The tag list a request may set on one item or folder.

Each tag is looked up or created in the request's own transaction, so a list
of thousands held the database's write lock for seconds and left every one of
them in the catalogue. No item needs anywhere near this many.
"""
from typing import Annotated

from pydantic import Field

MAX_TAGS_PER_ITEM = 200

TagList = Annotated[list[str], Field(max_length=MAX_TAGS_PER_ITEM)]
