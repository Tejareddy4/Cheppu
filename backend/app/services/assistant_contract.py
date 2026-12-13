"""Bounded input shared by interchangeable chat clients; authorization is owned by each API."""
from pydantic import BaseModel, Field

class ChatTurn(BaseModel):
    question: str = Field(min_length=2, max_length=600)
    answer: str = Field(max_length=4000)

class AssistantIn(BaseModel):
    question: str = Field(min_length=2, max_length=600, pattern=r"\S")
    lang: str = Field(default="en-IN", max_length=20)
    history: list[ChatTurn] = Field(default_factory=list, max_length=4)
    page: str = Field(default="", max_length=240)
