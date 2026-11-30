import json
import logging
import random
from typing import Dict, Any, List, Optional
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import get_llm
from app.utils.json_parser import parse_json_from_llm

logger = logging.getLogger("ai_service.question_agent")

LEVEL_SPECIFICATIONS = {
    "entry": (
        "Focus on core fundamentals, language syntax, OOP principles, basic data structures, "
        "fundamental REST HTTP status codes (200, 201, 400, 404, 500), basic SQL queries (joins, group by), "
        "and exception handling. Questions must test clear coding comprehension without assuming deep distributed system experience."
    ),
    "junior": (
        "Focus on component design, clean architecture, dependency injection lifecycles, database indexing basics, "
        "ORM query optimization (e.g. N+1 problem), API input validation, unit testing & mocking, and basic concurrency/thread safety."
    ),
    "mid": (
        "Focus on production concurrency, race conditions, database transaction isolation levels (ACID), "
        "caching patterns (cache-aside, write-through, TTL invalidation), API security (JWT, OAuth2, SQL injection prevention), "
        "asynchronous queues (Kafka/RabbitMQ), and failure handling under moderate traffic."
    ),
    "senior": (
        "Focus on high-scale distributed systems architecture, CAP theorem trade-offs, database partitioning/sharding, "
        "distributed transactions (Saga, 2PC), circuit breaker patterns, event-driven designs, rate limiting algorithms, "
        "and latency optimization under high concurrent QPS."
    )
}

TECHNICAL_ANGLES = [
    "Database Indexing & Query Execution Plans",
    "Concurrency, Thread Safety & Race Conditions",
    "System Resilience, Circuit Breakers & Fault Isolation",
    "API Security, Authentication & Token Lifecycles",
    "Caching Strategies, Cache Invalidation & Redis Architecture",
    "Memory Management, Garbage Collection & Leak Prevention",
    "Asynchronous Task Processing, Workers & Message Brokers",
    "Database Transaction Isolation Levels & Deadlock Avoidance",
    "Modular Architecture, Loose Coupling & Design Patterns",
    "API Idempotency, Rate Limiting & Retry Storm Prevention",
    "Production Monitoring, Structured Logging & Distributed Tracing",
    "Data Validation, Serialization & Schema Evolution",
    "High-Throughput IO, Connection Pooling & Network Optimization",
    "Error Handling Hierarchy & Graceful Degradation",
    "Testing Methodologies: Integration vs Unit Mocks & Test Isolation"
]

QUESTION_PROMPT = """You are a Principal Technical Interviewer conducting a mock technical interview.

Target Role: {role}
Tech Stack / Tools: {tech_stack}
Experience Level: {experience_level}
Target Difficulty Calibration: {level_guidance}
Specific Technical Dimension to Probe: {target_dimension}
Current Question: {question_number} of {max_questions}

PREVIOUSLY ASKED QUESTIONS IN THIS SESSION:
{previous_questions}

STRICT GENERATION RULES:
1. ABSOLUTELY NO DUPLICATES: Do NOT ask, rephrase, or probe anything similar to any question listed in the session history above.
2. DIVERSITY & SPECIFICITY: Ground the question specifically in {tech_stack}. Probe the assigned dimension: "{target_dimension}".
3. DIFFICULTY CALIBRATION: Strictly enforce the expectations for a {experience_level} candidate. Avoid trivia; ask practical, problem-solving, real-world engineering questions.

You MUST reply ONLY with a raw JSON object matching this structure (no markdown fences, no commentary):
{{
  "question_number": {question_number},
  "topic": "<Concise topic name>",
  "question_text": "<The direct, scenario-based or technical interview question>",
  "focus_area": "{target_dimension}",
  "difficulty": "<Easy | Medium | Hard>"
}}
"""

BATCH_QUESTION_PROMPT = """You are a Principal Technical Interviewer conducting a mock technical interview.

Target Role: {role}
Tech Stack / Topics: {tech_stack}
Candidate Level: {experience_level}
Level Guidance: {level_guidance}
Total Distinct Questions: {max_questions}

DIMENSIONS TO COVER (One distinct dimension per question):
{assigned_dimensions}

STRICT GENERATION RULES:
1. Generate EXACTLY {max_questions} distinct technical interview questions.
2. ABSOLUTELY NO DUPLICATES: Each question MUST test a completely different dimension from the list above.
3. GROUNDED IN REALITY: Tailor questions to concrete scenarios involving {tech_stack} calibrated for a {experience_level} engineer.

You MUST reply ONLY with a raw JSON array of objects matching this structure (no markdown fences, no extra text):
[
  {{
    "question_number": 1,
    "topic": "<Specific Topic 1>",
    "question_text": "<Clear technical interview question 1>",
    "focus_area": "<Focus Area 1>",
    "difficulty": "<Easy | Medium | Hard>"
  }},
  ...
]
"""

FALLBACK_POOL = [
    {
        "topic": "Architecture & Component Cohesion",
        "question_text": "In {tech_stack}, how do you structure components to achieve high cohesion and loose coupling? Walk through a concrete architecture example from your past experience.",
        "focus_area": "Clean Architecture & Design Patterns",
        "difficulty": "Medium"
    },
    {
        "topic": "Database Indexing & Query Tuning",
        "question_text": "When building backend services with {tech_stack}, how do you identify slow database queries and design composite indices to optimize performance without hurting write throughput?",
        "focus_area": "Database Optimization & SQL Tuning",
        "difficulty": "Medium"
    },
    {
        "topic": "API Security & Token Protection",
        "question_text": "How do you protect REST endpoints in {tech_stack} against SQL injection, CSRF, and unauthorized JWT manipulation? What claims should always be validated?",
        "focus_area": "API Security & Authorization",
        "difficulty": "Medium"
    },
    {
        "topic": "Concurrency & State Management",
        "question_text": "How do you manage race conditions, thread safety, and resource deadlocks in {tech_stack} under high concurrent load?",
        "focus_area": "Multithreading & Concurrency",
        "difficulty": "Hard"
    },
    {
        "topic": "Caching & Latency Reduction",
        "question_text": "What caching strategies (such as cache-aside or write-behind) do you use in {tech_stack} to minimize database strain, and how do you handle cache invalidation?",
        "focus_area": "Caching Strategies & Performance",
        "difficulty": "Medium"
    },
    {
        "topic": "Resilience & Circuit Breakers",
        "question_text": "How do you implement circuit breakers, retry backoffs, and fallback degradation in {tech_stack} when downstream services fail?",
        "focus_area": "Resilience & Fault Tolerance",
        "difficulty": "Hard"
    },
    {
        "topic": "Memory Management & Profiling",
        "question_text": "How do you profile memory allocations and diagnose memory leaks or excessive garbage collection overhead in {tech_stack}?",
        "focus_area": "Memory Management & Profiling",
        "difficulty": "Hard"
    },
    {
        "topic": "Asynchronous Processing & Message Queues",
        "question_text": "When decoupling long-running processes in {tech_stack}, how do you ensure message delivery guarantees (at-least-once) and prevent duplicate processing?",
        "focus_area": "Asynchronous Task Processing",
        "difficulty": "Medium"
    }
]

def _resolve_level_key(experience_level: str) -> str:
    lvl = (experience_level or "").lower()
    if any(k in lvl for k in ["fresher", "entry", "intern", "beginner"]):
        return "entry"
    elif any(k in lvl for k in ["junior", "1", "2"]):
        return "junior"
    elif any(k in lvl for k in ["senior", "lead", "principal", "staff"]):
        return "senior"
    return "mid"

def generate_next_question(
    role: str,
    tech_stack: str,
    experience_level: str,
    question_number: int,
    max_questions: int,
    evaluations: List[Dict[str, Any]] = None,
    previous_questions_list: List[str] = None
) -> Dict[str, Any]:
    llm = get_llm(agent_type="question", temperature=0.85)
    
    prev_questions = []
    
    if previous_questions_list:
        for idx, q_txt in enumerate(previous_questions_list, 1):
            if q_txt:
                prev_questions.append(f"- Question {idx}: {q_txt}")
                
    if evaluations:
        for ev in evaluations:
            q_txt = ev.get("question_text") or (ev.get("question") or {}).get("question_text")
            q_num = ev.get("question_number", len(prev_questions) + 1)
            if q_txt and f"- Question {q_num}: {q_txt}" not in prev_questions:
                prev_questions.append(f"- Question {q_num}: {q_txt}")
    
    prev_q_str = "\n".join(prev_questions) if prev_questions else "None yet (This is Question 1)."
    
    level_key = _resolve_level_key(experience_level)
    level_guidance = LEVEL_SPECIFICATIONS.get(level_key, LEVEL_SPECIFICATIONS["mid"])
    
    # Pick a random technical angle not yet covered
    available_angles = [a for a in TECHNICAL_ANGLES if not any(a.lower() in q.lower() for q in prev_questions)]
    if not available_angles:
        available_angles = list(TECHNICAL_ANGLES)
    random.shuffle(available_angles)
    target_dimension = available_angles[0]
    
    prompt = QUESTION_PROMPT.format(
        role=role,
        tech_stack=tech_stack,
        experience_level=experience_level,
        level_guidance=level_guidance,
        target_dimension=target_dimension,
        question_number=question_number,
        max_questions=max_questions,
        previous_questions=prev_q_str
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are an expert technical interviewer system. Output valid raw JSON only."),
            HumanMessage(content=prompt)
        ])
        
        parsed = parse_json_from_llm(response.content)
        parsed["question_number"] = question_number
        if "focus_area" not in parsed:
            parsed["focus_area"] = target_dimension
        if "difficulty" not in parsed:
            parsed["difficulty"] = "Easy" if level_key == "entry" else ("Hard" if level_key == "senior" else "Medium")
        return parsed

    except Exception as e:
        logger.error(f"Error generating dynamic question: {e}")
        # Randomized fallback from pool
        main_tech = tech_stack.split(',')[0].strip()
        shuffled_pool = list(FALLBACK_POOL)
        random.shuffle(shuffled_pool)
        fallback_item = shuffled_pool[(question_number - 1) % len(shuffled_pool)]
        
        return {
            "question_number": question_number,
            "topic": fallback_item["topic"].replace("{tech_stack}", main_tech),
            "question_text": fallback_item["question_text"].replace("{tech_stack}", main_tech).replace("{role}", role),
            "focus_area": fallback_item["focus_area"],
            "difficulty": fallback_item["difficulty"],
            "fallback": True
        }

def generate_batch_questions(
    role: str,
    tech_stack: str,
    experience_level: str,
    max_questions: int = 5
) -> List[Dict[str, Any]]:
    llm = get_llm(agent_type="question", temperature=0.85)
    
    level_key = _resolve_level_key(experience_level)
    level_guidance = LEVEL_SPECIFICATIONS.get(level_key, LEVEL_SPECIFICATIONS["mid"])
    
    # Select distinct randomized dimensions for each question
    shuffled_angles = list(TECHNICAL_ANGLES)
    random.shuffle(shuffled_angles)
    assigned = [f"{i+1}. {shuffled_angles[i % len(shuffled_angles)]}" for i in range(max_questions)]
    assigned_str = "\n".join(assigned)
    
    prompt = BATCH_QUESTION_PROMPT.format(
        role=role,
        tech_stack=tech_stack,
        experience_level=experience_level,
        level_guidance=level_guidance,
        max_questions=max_questions,
        assigned_dimensions=assigned_str
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are an expert technical interviewer system that outputs raw JSON array only."),
            HumanMessage(content=prompt)
        ])
        
        parsed = parse_json_from_llm(response.content)
        if isinstance(parsed, list) and len(parsed) > 0:
            for idx, q in enumerate(parsed, 1):
                q["question_number"] = idx
            return parsed
    except Exception as e:
        logger.error(f"Error generating batch questions: {e}")
        
    # Shuffled fallback
    questions = []
    main_tech = tech_stack.split(',')[0].strip()
    pool = list(FALLBACK_POOL)
    random.shuffle(pool)
    
    for i in range(1, max_questions + 1):
        fallback_item = pool[(i - 1) % len(pool)]
        questions.append({
            "question_number": i,
            "topic": fallback_item["topic"].replace("{tech_stack}", main_tech),
            "question_text": fallback_item["question_text"].replace("{tech_stack}", main_tech).replace("{role}", role),
            "focus_area": fallback_item["focus_area"],
            "difficulty": fallback_item["difficulty"],
            "fallback": True
        })
    return questions
