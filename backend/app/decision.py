"""The agent's final answer, validated with Pydantic. Whatever the LLM (or the fallback)
returns must fit this shape, otherwise it is rejected."""
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

ActionType = Literal["call_task", "whatsapp_message", "email_followup", "route_to_team", "no_action"]
Channel = Literal["call", "whatsapp", "email", "internal", "none"]

CHANNEL_FOR = {
    "call_task": "call",
    "whatsapp_message": "whatsapp",
    "email_followup": "email",
    "route_to_team": "internal",
    "no_action": "none",
}


class AgentDecision(BaseModel):
    action_type: ActionType
    channel: Channel
    message_draft: Optional[str] = Field(default=None, max_length=1200)
    reason: str = Field(min_length=3, max_length=600)

    @model_validator(mode="after")
    def _consistent(self):
        expected = CHANNEL_FOR[self.action_type]
        if self.channel != expected:
            raise ValueError(f"channel must be '{expected}' for {self.action_type}, got '{self.channel}'")
        if self.action_type in ("whatsapp_message", "email_followup") and not (self.message_draft or "").strip():
            raise ValueError(f"{self.action_type} needs a message_draft")
        return self
