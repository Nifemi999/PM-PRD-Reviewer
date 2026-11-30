import os
import json
from typing import List
from openai import OpenAI
from dotenv import load_dotenv
from prd_reviewer.schema import Finding, Evidence

load_dotenv()

client = OpenAI(
    api_key=os.environ.get("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

# The Section-Pair Matrix
SECTION_PAIR_SEVERITY = {
    "metrics ↔ goals": "high",
    "business logic ↔ financial projections": "high",
    "scope ↔ requirements": "high",
    "timeline ↔ scope": "medium",
    "problem ↔ users": "medium",
}

def check_clarity(prd_text: str) -> List[Finding]:
    findings = []

        prompt = f"""
    You are a senior Product Manager reviewing a PRD for contradictions.
    
    Read this PRD carefully:
    {prd_text}
    
    I suspect there is a contradiction between the Scope section and the Requirements section. 
    The Scope says the app changes to "dark colors" (plural), but the Requirements say "dark mode theme" (singular).
    
    Is this a real contradiction? 
    If YES, you must extract the exact quote from the Scope section and the exact quote from the Requirements section.
    
    Return EXACTLY this JSON format and nothing else:
    {{
        "finding_type": "contradiction",
        "section_a": "scope",
        "section_b": "requirements",
        "quote_a": "exact text from scope",
        "quote_b": "exact text from requirements",
        "issue": "explanation of why this is a contradiction"
    }}
    
    If it is NOT a contradiction, return exactly: {{"finding_type": "none"}}
    """
    
    try:
        response = client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {"role": "system", "content": "You are a Product Manager. Return only JSON."},
                {"role": "user", "content": prompt}
            ],
            temperature=0,
        )
        
        raw_text = response.choices[0].message.content.strip()
        # print(f"DEBUG - Model raw output: {repr(raw_text)}") 
        if raw_text.startswith("```json"):
            raw_text = raw_text[7:-3].strip()
            
        result = json.loads(raw_text)
        if result.get("finding_type") == "none":
            print("Model found no contradictions.")
            return findings

        # 1. Verify both quotes exist in the text (Normalized matching)
        quote_a = result.get("quote_a", "")
        quote_b = result.get("quote_b", "")
        
        def normalize(text):
            import re
            # Remove markdown, lowercase, collapse whitespace
            return re.sub(r'\s+', ' ', text.lower().replace('*', '').replace('_', '')).strip()
            
        norm_prd = normalize(prd_text)
        a_exists = normalize(quote_a) in norm_prd
        b_exists = normalize(quote_b) in norm_prd
        
        if not (a_exists and b_exists):
            print(f"Warning: Fabrication detected. Quotes not found in PRD.")
            return findings # Discard finding if quotes are fake
            
        # 2. Classify the section pair
        section_a = result.get("section_a", "").lower()
        section_b = result.get("section_b", "").lower()
        
        # We sort them to match our matrix keys (e.g., "metrics ↔ goals")
        pair_key = f"{section_a} ↔ {section_b}"
        reverse_pair = f"{section_b} ↔ {section_a}"
        
        if pair_key in SECTION_PAIR_SEVERITY:
            severity = SECTION_PAIR_SEVERITY[pair_key]
            source = "code_rubric"
            prov = False
        elif reverse_pair in SECTION_PAIR_SEVERITY:
            severity = SECTION_PAIR_SEVERITY[reverse_pair]
            source = "code_rubric"
            prov = False
        else:
            # RESIDUAL FALLBACK: Model assigns severity freely
            severity = "medium" # Default to medium for residual
            source = "model_provisional"
            prov = True

        findings.append(Finding(
            criterion="clarity",
            finding_type="contradiction",
            severity=severity,
            severity_source=source,
            severity_key=pair_key,
            evidence=[Evidence(quote=quote_a), Evidence(quote=quote_b)],
            issue=result.get("issue", "Contradiction found."),
            suggestion="Align these sections so they don't contradict each other.",
            extensions={
                "section_a": section_a,
                "section_b": section_b,
                "provisional": prov
            }
        ))
        
    except Exception as e:
        print(f"\n--- RAW ERROR FROM API ---")
        print(e)
        print(f"--------------------------\n")

    return findings