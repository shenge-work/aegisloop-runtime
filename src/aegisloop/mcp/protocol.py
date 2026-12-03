"""Minimal MCP-shaped messages: JSON-RPC 2.0 over an in-process transport."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolDescriptor(BaseModel):
    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    required_scope: str
    risk: str = "low"


class JsonRpcRequest(BaseModel):
    method: str
    params: dict[str, Any] = Field(default_factory=dict)
    id: str | int | None = None
    jsonrpc: Literal["2.0"] = "2.0"


class JsonRpcError(BaseModel):
    code: int
    message: str


class JsonRpcResponse(BaseModel):
    id: str | int | None = None
    result: dict[str, Any] | None = None
    error: JsonRpcError | None = None
    jsonrpc: Literal["2.0"] = "2.0"
