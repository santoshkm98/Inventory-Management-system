"""Request and response shapes for Ask Stores."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
MAX_QUESTION = 2000


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: Text

    @model_validator(mode="after")
    def questions_are_short(self) -> ChatMessage:
        # an earlier answer can be long (a table); a question is typed by a person
        if self.role == "user" and len(self.content) > MAX_QUESTION:
            raise ValueError(f"A question can be at most {MAX_QUESTION} characters.")
        return self


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def last_message_is_a_question(self) -> ChatRequest:
        if self.messages[-1].role != "user":
            raise ValueError("The last message must be from the user.")
        return self


class ToolUsed(BaseModel):
    name: str
    arguments: dict


class Source(BaseModel):
    label: str
    href: str


class ChatResponse(BaseModel):
    answer: str
    tools_used: list[ToolUsed]
    unverified: list[str]
    sources: list[Source]
