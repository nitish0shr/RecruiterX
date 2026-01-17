"""
Claude API Client
Wrapper for the Anthropic Claude API with tool use, structured outputs,
rate limiting, and comprehensive audit logging.
"""

import json
from typing import Any, Optional, Type
from uuid import UUID, uuid4

import anthropic
from pydantic import BaseModel
from tenacity import retry, stop_after_attempt, wait_exponential
import structlog

from ..core.config import get_settings
from ..core.audit import get_audit_logger, AuditAction

logger = structlog.get_logger()


class ClaudeClient:
    """
    Claude API client with built-in:
    - Tool use support
    - Structured output parsing
    - Rate limit handling with backoff
    - Comprehensive audit logging
    """
    
    def __init__(self):
        settings = get_settings()
        self.client = anthropic.Anthropic(api_key=settings.claude.api_key)
        self.model = settings.claude.model
        self.max_tokens = settings.claude.max_tokens_default
        self.temperature = settings.claude.temperature
        self.audit = get_audit_logger()
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
    )
    def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        tools: Optional[list[dict]] = None,
        tool_choice: Optional[dict] = None,
        actor_id: Optional[UUID] = None,
    ) -> anthropic.types.Message:
        """
        Generate a response from Claude.
        
        Args:
            prompt: The user message
            system: Optional system prompt
            max_tokens: Override default max tokens
            temperature: Override default temperature
            tools: List of tool definitions
            tool_choice: Force specific tool usage
            actor_id: For audit logging
        
        Returns:
            The Claude Message response
        """
        request_id = str(uuid4())
        
        # Log the request
        self.audit.log_claude_request(
            prompt=prompt,
            model=self.model,
            tools=tools,
            actor_id=actor_id,
            request_id=request_id,
        )
        
        # Build messages
        messages = [{"role": "user", "content": prompt}]
        
        # Build request kwargs
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "messages": messages,
        }
        
        if system:
            kwargs["system"] = system
        
        if temperature is not None:
            kwargs["temperature"] = temperature
        else:
            kwargs["temperature"] = self.temperature
        
        if tools:
            kwargs["tools"] = tools
        
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
        
        try:
            response = self.client.messages.create(**kwargs)
            
            # Extract response text
            response_text = ""
            tool_calls = []
            
            for block in response.content:
                if block.type == "text":
                    response_text += block.text
                elif block.type == "tool_use":
                    tool_calls.append({
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })
            
            # Log the response
            self.audit.log_claude_response(
                response_text=response_text,
                prompt_tokens=response.usage.input_tokens,
                completion_tokens=response.usage.output_tokens,
                model=self.model,
                tool_calls=tool_calls if tool_calls else None,
                actor_id=actor_id,
                request_id=request_id,
            )
            
            logger.info(
                "claude_request_complete",
                request_id=request_id,
                prompt_tokens=response.usage.input_tokens,
                completion_tokens=response.usage.output_tokens,
                tool_calls=len(tool_calls),
            )
            
            return response
            
        except anthropic.RateLimitError as e:
            logger.warning(
                "claude_rate_limited",
                request_id=request_id,
                error=str(e),
            )
            raise
        except anthropic.APIError as e:
            logger.error(
                "claude_api_error",
                request_id=request_id,
                error=str(e),
            )
            raise
    
    def generate_structured(
        self,
        prompt: str,
        response_model: Type[BaseModel],
        system: Optional[str] = None,
        actor_id: Optional[UUID] = None,
    ) -> BaseModel:
        """
        Generate a structured response conforming to a Pydantic schema.
        
        Uses Claude's tool use feature to enforce JSON output matching the schema.
        
        Args:
            prompt: The user message
            response_model: Pydantic model class for the response
            system: Optional system prompt
            actor_id: For audit logging
        
        Returns:
            An instance of response_model
        """
        # Create a tool from the Pydantic schema
        tool = {
            "name": "structured_output",
            "description": f"Output a structured {response_model.__name__}",
            "input_schema": response_model.model_json_schema(),
        }
        
        # Force the model to use this tool
        response = self.generate(
            prompt=prompt,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": "structured_output"},
            actor_id=actor_id,
        )
        
        # Extract the tool use block
        for block in response.content:
            if block.type == "tool_use" and block.name == "structured_output":
                return response_model.model_validate(block.input)
        
        raise ValueError("No structured output found in response")
    
    def generate_with_tools(
        self,
        prompt: str,
        tools: list[dict],
        tool_handlers: dict[str, callable],
        system: Optional[str] = None,
        max_iterations: int = 10,
        actor_id: Optional[UUID] = None,
    ) -> tuple[str, list[dict]]:
        """
        Generate a response with tool use, handling tool calls iteratively.
        
        Args:
            prompt: The user message
            tools: List of tool definitions
            tool_handlers: Dict mapping tool names to handler functions
            system: Optional system prompt
            max_iterations: Max tool call iterations
            actor_id: For audit logging
        
        Returns:
            (final_text_response, list_of_tool_results)
        """
        messages = [{"role": "user", "content": prompt}]
        tool_results = []
        
        for iteration in range(max_iterations):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=system or "",
                messages=messages,
                tools=tools,
            )
            
            # Check if we got tool calls
            tool_use_blocks = [b for b in response.content if b.type == "tool_use"]
            
            if not tool_use_blocks:
                # No more tool calls, extract final text
                final_text = ""
                for block in response.content:
                    if block.type == "text":
                        final_text += block.text
                return final_text, tool_results
            
            # Process tool calls
            assistant_content = response.content
            tool_result_content = []
            
            for tool_use in tool_use_blocks:
                self.audit.log_tool_call(
                    tool_name=tool_use.name,
                    tool_input=tool_use.input,
                    actor_id=actor_id,
                )
                
                handler = tool_handlers.get(tool_use.name)
                if handler:
                    try:
                        result = handler(tool_use.input)
                        tool_results.append({
                            "tool": tool_use.name,
                            "input": tool_use.input,
                            "output": result,
                            "success": True,
                        })
                        
                        self.audit.log_tool_result(
                            tool_name=tool_use.name,
                            result=result,
                            success=True,
                            actor_id=actor_id,
                        )
                        
                        tool_result_content.append({
                            "type": "tool_result",
                            "tool_use_id": tool_use.id,
                            "content": json.dumps(result) if not isinstance(result, str) else result,
                        })
                    except Exception as e:
                        error_msg = f"Tool error: {str(e)}"
                        tool_results.append({
                            "tool": tool_use.name,
                            "input": tool_use.input,
                            "error": error_msg,
                            "success": False,
                        })
                        
                        self.audit.log_tool_result(
                            tool_name=tool_use.name,
                            result=error_msg,
                            success=False,
                            actor_id=actor_id,
                        )
                        
                        tool_result_content.append({
                            "type": "tool_result",
                            "tool_use_id": tool_use.id,
                            "content": error_msg,
                            "is_error": True,
                        })
                else:
                    error_msg = f"Unknown tool: {tool_use.name}"
                    tool_result_content.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": error_msg,
                        "is_error": True,
                    })
            
            # Add assistant response and tool results to messages
            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": tool_result_content})
        
        raise ValueError(f"Exceeded max iterations ({max_iterations}) for tool calls")


# Global client instance
_claude_client: Optional[ClaudeClient] = None


def get_claude_client() -> ClaudeClient:
    """Get the global Claude client instance."""
    global _claude_client
    if _claude_client is None:
        _claude_client = ClaudeClient()
    return _claude_client
