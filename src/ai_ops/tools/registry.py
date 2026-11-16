from pydantic import BaseModel

from ai_ops.tools.base import Tool, ToolErrorCode, ToolExecutionError, ToolMetadata


class ToolDefinition(BaseModel):
    metadata: ToolMetadata
    input_schema: dict[str, object]
    output_schema: dict[str, object]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.metadata.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.metadata.name}")
        self._tools[tool.metadata.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise ToolExecutionError(ToolErrorCode.UNKNOWN_TOOL, "Unknown tool")
        return self._tools[name]

    def definitions(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                metadata=tool.metadata,
                input_schema=tool.input_model.model_json_schema(),
                output_schema=tool.output_model.model_json_schema(),
            )
            for _, tool in sorted(self._tools.items())
        ]
