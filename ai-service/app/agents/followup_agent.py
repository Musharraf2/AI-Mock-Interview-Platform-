import logging
from typing import Dict, Any
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import get_llm
from app.utils.json_parser import parse_json_from_llm

logger = logging.getLogger("ai_service.followup_agent")

FOLLOWUP_PROMPT = """You are a Senior Technical Interviewer conducting a quick, focused follow-up probe.

Target Role: {role}
Original Question: "{question_text}"
Candidate's Response: "{candidate_response}"
Evaluator Identified Gaps / Missing Concepts: "{improvements}"

Your Task:
Formulate a single, sharp follow-up probe targeting the specific technical gap or edge case the candidate missed.
Do not ask a generic question; anchor it directly to their previous statement and the missing detail.

Reply ONLY with a raw JSON object matching this structure (no markdown fences, no extra text):
{{
  "is_followup": true,
  "original_question_text": "{question_text}",
  "followup_question_text": "<Your concise, direct follow-up question>",
  "focus": "<The specific technical gap being probed>",
  "hint": "<A concise hint if candidate struggles>"
}}
"""

def generate_followup(
    role: str,
    question_text: str,
    candidate_response: str,
    improvements: str
) -> Dict[str, Any]:
    # Use ultra-fast Nemotron for instant follow-up response
    llm = get_llm(agent_type="followup", temperature=0.4)
    
    prompt = FOLLOWUP_PROMPT.format(
        role=role,
        question_text=question_text,
        candidate_response=candidate_response,
        improvements=improvements or "Edge case handling and performance under load"
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are an expert technical interviewer probing depth. Output valid raw JSON only."),
            HumanMessage(content=prompt)
        ])
        
        parsed = parse_json_from_llm(response.content)
        parsed["is_followup"] = True
        parsed["original_question_text"] = question_text
        return parsed

    except Exception as e:
        logger.error(f"Error generating follow-up: {e}")
        return {
            "is_followup": True,
            "original_question_text": question_text,
            "followup_question_text": "Building on your previous answer, how would you test and optimize this behavior under high concurrent traffic?",
            "focus": "Performance & Scalability",
            "hint": "Consider caching, database index tuning, and asynchronous processing.",
            "fallback": True
        }
