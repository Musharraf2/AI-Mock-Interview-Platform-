import logging
from typing import Dict, Any, List
from langchain_core.messages import SystemMessage, HumanMessage
from app.config import get_llm
from app.utils.json_parser import parse_json_from_llm

logger = logging.getLogger("ai_service.summary_agent")

SUMMARY_PROMPT = """You are the Hiring Committee Bar Raiser compiling the final candidate performance report for a technical interview.

Target Role: {role}
Tech Stack: {tech_stack}
Experience Level: {experience_level}

Actual Evaluated Scores & Feedback per Question:
{evaluations_summary}

Pre-Calculated Overall Scores (Enforced by System):
- Technical Score: {avg_tech_100} / 100
- Communication Score: {avg_comm_100} / 100
- Problem Solving Score: {avg_prob_100} / 100
- Overall Score: {avg_overall} / 100

YOUR TASK:
Synthesize an objective, qualitative interview assessment:
1. summary_verdict: A clear 2-3 sentence executive summary of candidate readiness for this {experience_level} role based strictly on the scores.
2. top_strengths: Array of genuine demonstrated technical strengths (leave empty or mention 'Session attempted' if candidate failed).
3. areas_to_improve: Concrete, high-priority technical gaps discovered during the session.
4. actionable_roadmap: A personalized 4-week study curriculum (weeks 1 to 4) directly targeting the candidate's discovered weaknesses.

Reply ONLY with a raw JSON object matching this structure (no markdown fences, no extra text):
{{
  "summary_verdict": "<Executive assessment of technical readiness>",
  "top_strengths": ["<Strength 1>", "<Strength 2>"],
  "areas_to_improve": ["<Critical Gap 1>", "<Critical Gap 2>"],
  "actionable_roadmap": [
    {{"week": 1, "topic": "<Topic 1>", "task": "<Actionable coding/study task>"}},
    {{"week": 2, "topic": "<Topic 2>", "task": "<Actionable coding/study task>"}},
    {{"week": 3, "topic": "<Topic 3>", "task": "<Actionable coding/study task>"}},
    {{"week": 4, "topic": "<Topic 4>", "task": "<Actionable coding/study task>"}}
  ]
}}
"""

def generate_final_report(
    role: str,
    tech_stack: str,
    experience_level: str,
    evaluations: List[Dict[str, Any]]
) -> Dict[str, Any]:
    summary_lines = []
    total_tech = 0.0
    total_comm = 0.0
    total_prob = 0.0
    count = len(evaluations) if evaluations else 0
    
    for ev in evaluations:
        q_num = ev.get("question_number", 1)
        q_text = ev.get("question_text", "N/A")
        tech_s = float(ev.get("technical_score", 0))
        comm_s = float(ev.get("communication_score", 0))
        prob_s = float(ev.get("problem_solving_score", 0))
        fb = ev.get("feedback_summary", "")
        
        total_tech += tech_s
        total_comm += comm_s
        total_prob += prob_s
        
        summary_lines.append(
            f"Question {q_num}: '{q_text}' | Tech: {tech_s}/10, Comm: {comm_s}/10, Prob: {prob_s}/10 | Feedback: {fb}"
        )
    
    # Deterministic scoring calculated strictly in Python (0-100 scale)
    avg_tech_100 = int(round((total_tech / count) * 10)) if count > 0 else 0
    avg_comm_100 = int(round((total_comm / count) * 10)) if count > 0 else 0
    avg_prob_100 = int(round((total_prob / count) * 10)) if count > 0 else 0
    avg_overall = int(round((avg_tech_100 + avg_comm_100 + avg_prob_100) / 3)) if count > 0 else 0
    
    # Strict Hiring Recommendation derived deterministically from overall score
    if avg_overall < 40 or count == 0:
        hiring_recommendation = "No Hire / Reject"
    elif avg_overall < 65:
        hiring_recommendation = "Weak Hire"
    elif avg_overall < 85:
        hiring_recommendation = "Hire"
    else:
        hiring_recommendation = "Strong Hire"
        
    evals_str = "\n".join(summary_lines) if summary_lines else "No questions evaluated."
    
    llm = get_llm(agent_type="summary", temperature=0.3)
    
    prompt = SUMMARY_PROMPT.format(
        role=role,
        tech_stack=tech_stack,
        experience_level=experience_level,
        evaluations_summary=evals_str,
        avg_tech_100=avg_tech_100,
        avg_comm_100=avg_comm_100,
        avg_prob_100=avg_prob_100,
        avg_overall=avg_overall
    )
    
    try:
        response = llm.invoke([
            SystemMessage(content="You are the Hiring Committee Bar Raiser. Output valid raw JSON only."),
            HumanMessage(content=prompt)
        ])
        
        parsed = parse_json_from_llm(response.content)
        
        # Enforce deterministic mathematical scores over any potential LLM hallucinations
        parsed["overall_score"] = avg_overall
        parsed["technical_score"] = avg_tech_100
        parsed["communication_score"] = avg_comm_100
        parsed["problem_solving_score"] = avg_prob_100
        parsed["hiring_recommendation"] = hiring_recommendation
        
        if avg_overall < 30:
            parsed["top_strengths"] = ["Session attempted"]
            parsed["summary_verdict"] = "Candidate did not demonstrate required technical proficiency for this role. Significant foundational preparation needed."
            
        return parsed

    except Exception as e:
        logger.error(f"Error generating final report: {e}")
        first_tech = tech_stack.split(',')[0].strip() if tech_stack else "Core Technology"
        return {
            "overall_score": avg_overall,
            "technical_score": avg_tech_100,
            "communication_score": avg_comm_100,
            "problem_solving_score": avg_prob_100,
            "hiring_recommendation": hiring_recommendation,
            "summary_verdict": (
                "Candidate did not demonstrate the required technical proficiency for this role."
                if avg_overall < 40 else f"Candidate completed technical interview for {role}."
            ),
            "top_strengths": ["Completed interview drill"] if avg_overall < 40 else ["Solid framework fundamentals", "Good communication"],
            "areas_to_improve": [
                f"Study {first_tech} architecture and internal mechanics",
                "Deep dive into concurrency, database indices, and production edge cases"
            ],
            "actionable_roadmap": [
                {"week": 1, "topic": f"{first_tech} Fundamentals", "task": "Study core language fundamentals & standard library"},
                {"week": 2, "topic": "Component Architecture", "task": "Build basic end-to-end REST CRUD services"},
                {"week": 3, "topic": "Database Query Optimization", "task": "Learn indexing and query execution plans"},
                {"week": 4, "topic": "Mock Interview Drills", "task": "Practice timed technical interview questions"}
            ],
            "fallback": True
        }
