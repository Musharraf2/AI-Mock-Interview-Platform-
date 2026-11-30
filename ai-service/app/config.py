import os
import logging
from pathlib import Path
from dotenv import load_dotenv

logger = logging.getLogger("ai_service.config")

# Resolve .env whether run from root or ai-service
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

# API Keys & Configurations
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "").strip()
NVIDIA_BASE_URL = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").strip()

# Specialized Models per Agent Role (Fast inference)
NVIDIA_EVAL_MODEL = os.getenv("NVIDIA_EVAL_MODEL", "nvidia/nemotron-3.5-bolt-e4b").strip()
NVIDIA_QUESTION_MODEL = os.getenv("NVIDIA_QUESTION_MODEL", "nvidia/nemotron-3.5-bolt-e4b").strip()
NVIDIA_FAST_MODEL = os.getenv("NVIDIA_FAST_MODEL", "nvidia/nemotron-3.5-bolt-e4b").strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-1.5-flash").strip()


def get_llm(agent_type: str = "general", temperature: float = 0.5):
    """
    Returns the optimal LLM for the requested agent:
    - 'evaluator': Mistral Large 4 (Highest technical precision & strict rubric evaluation)
    - 'question': Mistral Large 4 (Diverse technical domain mastery & difficulty calibration)
    - 'followup': Nemotron 3.5 Bolt (Ultra-fast interactive latency)
    - 'summary': Mistral Large 4 (Comprehensive evaluation synthesis & 4-week roadmap)
    - 'general': Mistral Large 4
    
    If NVIDIA API key is configured, uses NVIDIA NIM GPU endpoints.
    If Gemini API key is configured, attaches Gemini as automatic fallback.
    """
    nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip() or NVIDIA_API_KEY
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or GEMINI_API_KEY

    # 1. Primary: NVIDIA NIM (Fast GPU inference)
    if nvidia_key:
        from langchain_openai import ChatOpenAI

        # Select model based on agent requirement
        if agent_type in ("evaluator", "summary", "explain"):
            model = NVIDIA_EVAL_MODEL
        elif agent_type == "followup":
            model = NVIDIA_FAST_MODEL
        elif agent_type == "question":
            model = NVIDIA_QUESTION_MODEL
        else:
            model = NVIDIA_EVAL_MODEL

        primary_llm = ChatOpenAI(
            base_url=NVIDIA_BASE_URL,
            api_key=nvidia_key,
            model=model,
            temperature=temperature,
            max_tokens=1000,
            timeout=30.0,
        )

        # Attach Gemini as fallback if valid key exists
        if gemini_key and not gemini_key.startswith("AIzaSyA6ybRB_WmkQF8"):
            try:
                from langchain_google_genai import ChatGoogleGenerativeAI
                fallback_llm = ChatGoogleGenerativeAI(
                    model=GEMINI_MODEL,
                    google_api_key=gemini_key,
                    temperature=temperature,
                )
                return primary_llm.with_fallbacks([fallback_llm])
            except Exception as e:
                logger.warning(f"Could not configure Gemini fallback: {e}")

        return primary_llm

    # 2. Fallback: Google Gemini API
    if gemini_key:
        from langchain_google_genai import ChatGoogleGenerativeAI
        primary_llm = ChatGoogleGenerativeAI(
            model=GEMINI_MODEL,
            google_api_key=gemini_key,
            temperature=temperature,
        )
        if GEMINI_FALLBACK_MODEL and GEMINI_FALLBACK_MODEL != GEMINI_MODEL:
            fallback_llm = ChatGoogleGenerativeAI(
                model=GEMINI_FALLBACK_MODEL,
                google_api_key=gemini_key,
                temperature=temperature,
            )
            return primary_llm.with_fallbacks([fallback_llm])
        return primary_llm

    raise ValueError(
        "No LLM API keys configured! Please set NVIDIA_API_KEY or GEMINI_API_KEY in ai-service/.env"
    )
