import logging
import re
from typing import Dict, Any, List
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import get_llm
from app.utils.json_parser import parse_json_from_llm, JSONParseError

logger = logging.getLogger("ai_service.evaluator")

EVALUATION_PROMPT = """You are a Principal Software Engineer and Bar Raiser conducting a rigorous technical interview evaluation.

Candidate Target Role: {role}
Target Experience Level: {experience_level}
Question Topic: {topic}
Question Asked:
"{question_text}"

Candidate's Submitted Answer:
"{candidate_response}"

STRICT EVALUATION RUBRIC & SCORING RULES:
You must be completely honest, objective, and unbiased. DO NOT artificially inflate scores.
- 0 / 10: Candidate pasted the question back, answered "I don't know" / "idk" / gibberish, refused to answer, or gave a completely irrelevant response.
- 1 to 3 / 10 (WRONG / FUNDAMENTALLY FLAWED): Answer is factually INCORRECT, demonstrates serious technical misconceptions, suggests dangerous anti-patterns, or completely misses what was asked.
- 4 to 5 / 10 (WEAK / PARTIALLY CORRECT): Answer has a sliver of truth but is superficial, vague, or misses critical technical mechanisms, performance implications, or security risks.
- 6 to 7 / 10 (ACCEPTABLE BASELINE): Demonstrates standard, textbook working knowledge. Correct on main concepts but lacks architectural depth, real-world trade-offs, or edge cases.
- 8 to 9 / 10 (STRONG / ACCURATE): Thorough, precise technical explanation with clear architectural reasoning, trade-offs, and accurate code/system details.
- 10 / 10 (EXCEPTIONAL): Staff/Principal level answer. Flawless technical accuracy, deep production experience, edge cases, scalability trade-offs, and design patterns.

SCORING CRITERIA:
1. technical_score (0-10): Technical correctness, factual accuracy of the concepts explained. If the answer is factually wrong, this MUST be 0-3.
2. communication_score (0-10): Clarity, conciseness, and professional technical articulation.
3. problem_solving_score (0-10): Engineering depth, edge case handling, and awareness of production trade-offs.

FOLLOW-UP PROBING CRITERIA:
- Set needs_followup to true ONLY if the candidate gave a partially correct answer (score 4-7) with a specific missing edge case or gap worth probing deeper.
- If the candidate gave a completely wrong answer (0-3) or an excellent answer (8-10), set needs_followup to false.

You MUST reply ONLY with a raw JSON object matching this structure (no markdown fences, no commentary):
{{
  "question_number": {question_number},
  "question_text": "{question_text}",
  "technical_score": <int 0-10>,
  "communication_score": <int 0-10>,
  "problem_solving_score": <int 0-10>,
  "strengths": ["<Specific strength shown, or empty array [] if answer is incorrect>"],
  "improvements": ["<Specific factual corrections, missing concepts, or architectural trade-offs>"],
  "feedback_summary": "<Direct, constructive technical feedback explaining why the answer was correct or incorrect>",
  "ideal_answer": "<The comprehensive 10/10 model reference solution to this question>",
  "needs_followup": <true | false>,
  "followup_reason": "<Why a follow-up probe is or is not needed>"
}}
"""

EXPLAIN_PROMPT = """You are a Principal Software Engineer providing an in-depth, educational deep-dive explanation for a technical interview question.

Question Topic: {topic}
Question Asked: "{question_text}"
Ideal Reference Answer: "{ideal_answer}"
Candidate's Response: "{candidate_response}"
Tech Stack: {tech_stack}

Provide a comprehensive, expanded deep-dive explanation for candidates who want to master this topic thoroughly.
Include:
1. Core Technical Fundamentals & Principles
2. Architectural Design Patterns & Production Code Best Practices
3. Edge Cases, Failure Modes & Performance Optimization Strategies

Format your response cleanly using Markdown headings (###) and bullet points. Keep it clear, professional, and directly actionable.
"""

def is_copied_or_invalid_answer(question_text: str, candidate_response: str) -> bool:
    resp_clean = (candidate_response or "").strip().lower()
    q_clean = (question_text or "").strip().lower()
    
    if not resp_clean or len(resp_clean) < 8:
        return True
        
    invalid_phrases = [
        "i don't know", "idk", "no idea", "don't know", "none", "n/a", 
        "test", "pass", "skip", "dont know", "not sure", "no clue"
    ]
    if resp_clean in invalid_phrases:
        return True
        
    # Check word overlap ratio with question
    resp_words = re.findall(r'\w+', resp_clean)
    q_words = set(re.findall(r'\w+', q_clean))
    
    if not resp_words:
        return True
        
    overlap_count = sum(1 for w in resp_words if w in q_words)
    overlap_ratio = overlap_count / float(len(resp_words))
    
    # If 70%+ of candidate's answer is just words from the question itself
    if overlap_ratio > 0.70 and len(resp_words) <= len(q_words) + 5:
        return True
        
    return False

def evaluate_answer(
    role: str,
    experience_level: str,
    question_number: int,
    topic: str,
    question_text: str,
    candidate_response: str
) -> Dict[str, Any]:
    ideal_fallback = (
        f"An ideal answer for '{question_text}' should define the core principles of {topic}, "
        "explain concrete production trade-offs, describe component architecture, and address edge cases and concurrency/performance."
    )
    
    # Pre-validation check for copy-paste, blank, or "I don't know" answers
    if is_copied_or_invalid_answer(question_text, candidate_response):
        return {
            "question_number": question_number,
            "question_text": question_text,
            "technical_score": 0,
            "communication_score": 0,
            "problem_solving_score": 0,
            "overall_question_score": 0.0,
            "strengths": [],
            "improvements": ["Provide a concrete technical answer instead of repeating the question or leaving it blank"],
            "feedback_summary": "No technical answer provided. You submitted an incomplete response, pasted the question, or indicated you did not know.",
            "ideal_answer": ideal_fallback,
            "needs_followup": False,
            "followup_reason": "No valid response to probe."
        }

    # Use specialized evaluator LLM (Mistral Large 4) with low temperature for deterministic evaluation
    llm = get_llm(agent_type="evaluator", temperature=0.2)
    
    prompt = EVALUATION_PROMPT.format(
        role=role,
        experience_level=experience_level,
        topic=topic,
        question_text=question_text,
        question_number=question_number,
        candidate_response=candidate_response
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are a strict, objective Principal Technical Interviewer. Output valid raw JSON only."),
            HumanMessage(content=prompt)
        ])
        
        parsed = parse_json_from_llm(response.content)
        
        # Enforce integer constraints and bounds (0-10)
        tech_score = max(0, min(10, int(parsed.get("technical_score", 0))))
        comm_score = max(0, min(10, int(parsed.get("communication_score", 0))))
        prob_score = max(0, min(10, int(parsed.get("problem_solving_score", 0))))
        
        # Deterministically calculate overall score in Python (do not let LLM hallucinate marks)
        overall_score = round((tech_score + comm_score + prob_score) / 3.0, 1)
        
        parsed["question_number"] = question_number
        parsed["question_text"] = question_text
        parsed["technical_score"] = tech_score
        parsed["communication_score"] = comm_score
        parsed["problem_solving_score"] = prob_score
        parsed["overall_question_score"] = overall_score
        
        # If technical score is very low, ensure candidate receives empty strengths
        if tech_score <= 2 and not parsed.get("strengths"):
            parsed["strengths"] = []
            
        if "ideal_answer" not in parsed or not parsed["ideal_answer"]:
            parsed["ideal_answer"] = ideal_fallback
            
        return parsed

    except Exception as e:
        logger.error(f"Error evaluating answer: {e}", exc_info=True)
        # Controlled evaluation failure: DO NOT award undeserved passing marks (e.g. 7/10)
        return {
            "question_number": question_number,
            "question_text": question_text,
            "technical_score": 0,
            "communication_score": 0,
            "problem_solving_score": 0,
            "overall_question_score": 0.0,
            "strengths": [],
            "improvements": ["Evaluation service encountered a temporary error. Please re-submit or retry."],
            "feedback_summary": f"Evaluation error: {str(e)}. Please retry submitting your answer.",
            "ideal_answer": ideal_fallback,
            "needs_followup": False,
            "followup_reason": "Evaluation service unavailable.",
            "fallback": True,
            "error": str(e)
        }

def generate_in_depth_explanation(
    topic: str,
    question_text: str,
    ideal_answer: str = "",
    candidate_response: str = "",
    tech_stack: str = ""
) -> str:
    llm = get_llm(agent_type="explain", temperature=0.3)
    
    prompt = EXPLAIN_PROMPT.format(
        topic=topic or "Technical Fundamentals",
        question_text=question_text or "",
        ideal_answer=ideal_answer or "N/A",
        candidate_response=candidate_response or "N/A",
        tech_stack=tech_stack or "General Software Development"
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are a Principal Technical Educator. Provide clear, in-depth markdown explanations."),
            HumanMessage(content=prompt)
        ])
        return response.content.strip()
    except Exception as e:
        logger.error(f"Error generating explanation: {e}")
        return (
            f"### 📘 Deep Dive: {topic}\n\n"
            f"1. **Core Architectural Concept**:\nTo answer '{question_text}' effectively, begin by establishing key definitions and core responsibilities.\n\n"
            "2. **Production Code & Design Patterns**:\nUse clear separation of concerns, explicit component interfaces, and clean dependency injection or event-driven models.\n\n"
            "3. **Edge Cases & Scalability**:\nAddress transaction isolation levels, connection pooling, cache invalidation, and failure isolation under heavy concurrent load."
        )
