import json
import re
import logging
from typing import Any, Optional, Dict, List

logger = logging.getLogger("ai_service.json_parser")

class JSONParseError(ValueError):
    """Raised when JSON cannot be parsed from LLM response."""
    pass

def extract_json_str(text: str) -> str:
    """
    Cleans markdown code fences, surrounding whitespace, and conversational preambles
    to extract the raw JSON string.
    """
    if not text:
        return ""
    
    cleaned = text.strip()
    
    # Strip markdown code blocks
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()
    
    # If it starts with { or [, attempt direct load
    if (cleaned.startswith("{") and cleaned.endswith("}")) or (cleaned.startswith("[") and cleaned.endswith("]")):
        return cleaned
        
    # Search for outermost JSON object {...}
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return cleaned[first_brace:last_brace + 1]
        
    # Search for outermost JSON array [...]
    first_bracket = cleaned.find("[")
    last_bracket = cleaned.rfind("]")
    if first_bracket != -1 and last_bracket != -1 and last_bracket > first_bracket:
        return cleaned[first_bracket:last_bracket + 1]
        
    return cleaned

def parse_json_from_llm(content: str) -> Any:
    """
    Safely parses a JSON response from an LLM.
    Raises JSONParseError if parsing fails.
    """
    raw_json = extract_json_str(content)
    if not raw_json:
        raise JSONParseError(f"No JSON found in LLM output: {content[:200]}")
        
    try:
        return json.loads(raw_json)
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse extracted JSON string: {raw_json[:300]}")
        raise JSONParseError(f"JSON decode failed: {str(e)}") from e
