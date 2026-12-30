"""A simple learning plan for missing skills, used when the AI can't write one."""

from typing import Dict, List

# Learn the skills on the right before the one on the left.
PREREQUISITES = {
    "Kubernetes": ["Docker", "Linux"], "Django": ["Python"], "Flask": ["Python"], "FastAPI": ["Python"],
    "React": ["JavaScript", "HTML", "CSS"], "Next.js": ["React", "JavaScript"],
    "Vue": ["JavaScript", "HTML", "CSS"], "Angular": ["TypeScript", "JavaScript"],
    "Spring Boot": ["Java", "Spring"], "Spring": ["Java"], "TensorFlow": ["Python", "Machine Learning"],
    "PyTorch": ["Python", "Machine Learning"], "Keras": ["Python", "Deep Learning"],
    "Scikit-learn": ["Python", "Statistics"], "Pandas": ["Python"], "NumPy": ["Python"],
    "Terraform": ["AWS", "Linux"], "Helm": ["Kubernetes", "Docker"], "ArgoCD": ["Kubernetes", "CI/CD"],
    "Airflow": ["Python", "Docker"], "Spark": ["Python", "SQL"], "LangChain": ["Python", "LLM"],
    "RAG": ["LLM", "Python"], "GraphQL": ["REST API", "JavaScript"], "CI/CD": ["Git", "Docker"],
    "Microservices": ["REST API", "Docker"], "Deep Learning": ["Machine Learning", "Python"],
    "Machine Learning": ["Python", "Statistics"],
}

_QUICK = {"Git", "HTML", "CSS", "SQL", "Markdown", "Excel"}
_SLOW = {
    "Kubernetes", "Machine Learning", "Deep Learning", "System Design", "AWS", "Azure", "GCP", "Terraform",
    "CI/CD", "GraphQL", "Spring Boot", "Microservices", "Spark", "Airflow", "LLM", "TensorFlow", "PyTorch",
    "RAG", "LangChain",
}


def in_learning_order(skills: List[str]) -> List[str]:
    """Put basics first: Docker before Kubernetes."""
    ordered: List[str] = []
    seen = set()

    def add(skill: str) -> None:
        if skill in seen:
            return
        seen.add(skill)
        for basic in PREREQUISITES.get(skill, []):
            if basic in skills:
                add(basic)
        ordered.append(skill)

    for skill in skills:
        add(skill)
    return ordered


def learning_plan(must_have: List[str], nice_to_have: List[str]) -> List[Dict]:
    return [{
        "skill": skill,
        "suggested_path": f"Learn the basics of {skill}, then use it in a small project you can put on your resume.",
        "estimated_time": "About 1-2 weeks" if skill in _QUICK else "1-3 months" if skill in _SLOW else "About 2-4 weeks",
    } for skill in in_learning_order(must_have) + in_learning_order(nice_to_have)]
