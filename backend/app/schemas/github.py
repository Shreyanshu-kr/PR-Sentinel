from typing import Literal, Optional

from pydantic import BaseModel, Field


class RepositoryInfo(BaseModel):
    name: str
    owner: str
    full_name: str
    description: Optional[str] = None
    stars: int = Field(ge=0)
    forks: int = Field(ge=0)
    language: Optional[str] = None
    default_branch: str
    html_url: str
    updated_at: Optional[str] = None
    visibility: Optional[str] = None
    is_private: bool = False


class TreeItem(BaseModel):
    path: str
    name: str
    type: Literal["blob", "tree"]
    size: Optional[int] = None


class RepositoryTreeResponse(BaseModel):
    owner: str
    repo: str
    default_branch: str
    truncated: bool = False
    limit_reached: bool = False
    total_items: int = Field(ge=0)
    ignored_items: int = Field(ge=0)
    items: list[TreeItem]


class FileContentResponse(BaseModel):
    owner: str
    repo: str
    branch: str
    path: str
    name: str
    size: int = Field(ge=0)
    language: str
    encoding: str
    is_binary: bool = False
    content: Optional[str] = None
    message: Optional[str] = None
