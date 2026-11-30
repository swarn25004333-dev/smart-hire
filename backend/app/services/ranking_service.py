"""Ranking service.

Computes the candidate/job match scores using the weighted scoring model:

    Required Skills  35%
    Relevant Exp.    25%
    Projects         15%
    Education        10%
    Certifications    5%
    Preferred Skills 10%

Used directly when no AI key is configured, and as a structured-data
fallback / consistency check for the AI path.
"""

import re
from typing import Dict, List, Optional, Tuple

from app.models.schemas import (
    CandidateAnalysis,
    JobAnalysis,
    MatchReason,
    ParsedResume,
    ScoreBreakdown,
    SkillGap,
    OfflineAnalysis,
)

WEIGHTS = {
    "requiredSkills": 0.33,
    "experience": 0.24,
    "projects": 0.18,
    "education": 0.08,
    "certifications": 0.05,
    "preferredSkills": 0.12,
}

# Equivalent spellings are compared locally, not guessed by a model.  This is
# deliberately small and auditable: a synonym can only earn credit when it is
# a conventional name for the same technology.
SKILL_ALIASES = {
    "node.js": {"node", "nodejs", "node.js"},
    "kubernetes": {"k8s", "kubernetes"},
    "postgresql": {"postgres", "postgresql"},
    "javascript": {"javascript", "js", "ecmascript"},
    "typescript": {"typescript", "ts"},
    "c++": {"c++", "cpp"},
    "c#": {"c#", "csharp"},
    "machine learning": {"machine learning", "ml"},
    "google cloud": {"gcp", "google cloud", "google cloud platform"},
    "amazon web services": {"aws", "amazon web services"},
    "ci/cd": {"ci/cd", "cicd", "continuous integration", "continuous delivery"},
}
ROLE_WORDS = {"engineer", "developer", "scientist", "analyst", "designer", "manager", "architect", "devops", "backend", "frontend", "fullstack", "full stack", "machine learning", "data"}
ROLE_FAMILIES = [
    {"engineer", "developer", "backend", "frontend", "fullstack", "full", "stack", "software"},
    {"scientist", "analyst", "data", "machine", "learning", "ml"},
    {"devops", "sre", "platform", "cloud", "infrastructure"},
    {"manager", "lead", "director", "head"},
]
STOP_WORDS = {"and", "the", "with", "for", "from", "that", "this", "into", "using", "will", "our", "your", "you", "are", "have", "role", "work", "team", "years", "experience"}
IMPACT_WORDS = {"improved", "reduced", "increased", "saved", "scaled", "launched", "delivered", "grew", "optimized", "automated", "million", "%", "latency", "revenue"}


def category_for_score(score: float) -> str:
    if score >= 90:
        return "strong"
    if score >= 75:
        return "good"
    if score >= 60:
        return "needs-review"
    return "low"


def recommendation_for_score(score: float) -> str:
    if score >= 90:
        return "Strong Match"
    if score >= 75:
        return "Good Match"
    if score >= 60:
        return "Needs Review"
    return "Low Match"


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().strip())


def _canonical_skill(skill: str) -> str:
    value = _normalize(skill)
    for canonical, aliases in SKILL_ALIASES.items():
        if value in aliases:
            return canonical
    return value


def _contains_term(text: str, term: str) -> bool:
    term = _normalize(term)
    if not term:
        return False
    # Symbols in a few language names cannot safely use word boundaries.
    if any(ch in term for ch in "+#./"):
        return term in text
    return bool(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text))


def _resume_corpus(resume: ParsedResume) -> str:
    return " ".join([
        resume.summary or "", " ".join(resume.skills), " ".join(resume.achievements),
        " ".join(f"{e.role} {e.company} {' '.join(e.description)}" for e in resume.workExperience),
        " ".join(f"{p.name} {p.description} {' '.join(p.skills)}" for p in resume.projects),
        " ".join(resume.certifications),
    ]).lower()


def _skill_evidence(skill: str, resume: ParsedResume) -> Tuple[float, str]:
    """Return a stable evidence strength and its strongest source."""
    canonical = _canonical_skill(skill)
    aliases = SKILL_ALIASES.get(canonical, {canonical})
    listed = {_canonical_skill(s) for s in resume.skills}
    if canonical in listed:
        return 0.90, "skills section"
    project_text = " ".join(f"{p.name} {p.description} {' '.join(p.skills)}" for p in resume.projects).lower()
    if any(_contains_term(project_text, alias) for alias in aliases):
        return 1.0, "project evidence"
    experience_text = " ".join(f"{e.role} {e.company} {' '.join(e.description)}" for e in resume.workExperience).lower()
    if any(_contains_term(experience_text, alias) for alias in aliases):
        return 0.9, "work experience"
    if any(_contains_term((resume.summary or "").lower(), alias) for alias in aliases):
        return 0.65, "professional summary"
    return 0.0, ""


def _tokens(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-zA-Z][a-zA-Z+#.]{2,}", text.lower()) if word not in STOP_WORDS}


def _required_years(job: JobAnalysis) -> Optional[float]:
    match = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs|yr)", job.experience.lower())
    if match:
        return float(match.group(1))
    return None


# ---------------------------------------------------------------------------
# Sub-scores
# ---------------------------------------------------------------------------
def _score_required_skills(job: JobAnalysis, resume: ParsedResume) -> Tuple[float, List[str], List[str], Dict[str, str]]:
    required = list(dict.fromkeys(job.requiredSkills))
    if not required:
        return 70.0, [], [], {}
    evidence: Dict[str, str] = {}
    strength_total = 0.0
    for skill in required:
        strength, source = _skill_evidence(skill, resume)
        if strength > 0:
            evidence[skill] = source
            strength_total += strength
    matched = [skill for skill in required if skill in evidence]
    missing = [skill for skill in required if skill not in evidence]
    return round(strength_total / len(required) * 100, 1), matched, missing, evidence


def _role_relevance(job: JobAnalysis, resume: ParsedResume) -> float:
    job_tokens = _tokens(job.title)
    job_roles = {token for token in job_tokens if token in ROLE_WORDS}
    if not job_roles:
        return 65.0 if resume.workExperience else 0.0
    role_text = " ".join(e.role for e in resume.workExperience)
    role_tokens = _tokens(role_text)
    overlap = len(job_roles & role_tokens) / len(job_roles)
    family_overlap = any(job_roles & family and role_tokens & family for family in ROLE_FAMILIES)
    baseline = 58 if family_overlap else 35
    return round(min(100.0, baseline + overlap * (100 - baseline)) if resume.workExperience else 0.0, 1)


def _score_experience(job: JobAnalysis, resume: ParsedResume, role_relevance: float) -> Tuple[float, float, Optional[float]]:
    resume_years = sum(exp.years or 0 for exp in resume.workExperience)
    required = _required_years(job)

    if resume_years <= 0 and not resume.workExperience:
        return 0.0, resume_years, required

    if required is None:
        # Neutral: some relevant experience present.
        score = 55.0 + role_relevance * 0.45 if resume.workExperience else 30.0
        return score, resume_years, None

    years_score = min(100.0, resume_years / required * 100)
    score = min(100.0, round(years_score * 0.75 + role_relevance * 0.25, 1))
    return score, resume_years, required


def _project_impact(resume: ParsedResume) -> float:
    if not resume.projects:
        return 0.0
    text = " ".join(f"{p.name} {p.description}" for p in resume.projects).lower()
    impact_hits = sum(1 for word in IMPACT_WORDS if word in text)
    quantified = len(re.findall(r"\b\d+(?:\.\d+)?\s*(?:%|x|ms|k|m)\b", text))
    return round(min(100.0, 45 + min(30, len(resume.projects) * 12) + min(15, impact_hits * 3) + min(10, quantified * 3)), 1)


def _score_projects(job: JobAnalysis, resume: ParsedResume) -> float:
    if not resume.projects:
        # A candidate may have production experience but no separate portfolio
        # project section. Give a modest, clearly bounded baseline rather than
        # treating that omission as zero practical ability.
        return 45.0 if resume.workExperience else 0.0
    required = list(dict.fromkeys(job.requiredSkills))
    project_text = " ".join(f"{p.name} {p.description} {' '.join(p.skills)}" for p in resume.projects).lower()
    project_matches = sum(1 for skill in required if any(_contains_term(project_text, alias) for alias in SKILL_ALIASES.get(_canonical_skill(skill), {_canonical_skill(skill)})))
    relevance = project_matches / len(required) if required else 0.6
    return round(min(100.0, 30 + relevance * 50 + _project_impact(resume) * 0.20), 1)


def _responsibility_fit(job: JobAnalysis, resume: ParsedResume) -> float:
    if not job.keyResponsibilities:
        return 60.0
    corpus = _resume_corpus(resume)
    scores = []
    for responsibility in job.keyResponsibilities:
        terms = _tokens(responsibility)
        if not terms:
            continue
        scores.append(len(terms & _tokens(corpus)) / len(terms))
    return round((sum(scores) / len(scores) * 100) if scores else 60.0, 1)


def _score_education(job: JobAnalysis, resume: ParsedResume) -> float:
    if not job.education:
        return 75.0  # not specified in JD → neutral
    if not resume.education:
        return 20.0

    resume_text = " ".join(e.degree + " " + e.institution for e in resume.education).lower()
    matched = 0
    for req in job.education:
        keywords = [k for k in re.split(r"[,\s]+", req.lower()) if len(k) > 3]
        if any(k in resume_text for k in keywords):
            matched += 1
    ratio = matched / len(job.education) if job.education else 1.0
    return round(max(40.0, ratio * 100), 1)


def _score_certifications(job: JobAnalysis, resume: ParsedResume) -> float:
    if not job.certifications:
        return 60.0  # not specified in JD → neutral
    if not resume.certifications:
        return 25.0
    resume_text = " ".join(resume.certifications).lower()
    matched = sum(1 for cert in job.certifications if _normalize(cert) in resume_text)
    ratio = matched / len(job.certifications)
    # Partial credit for having any certification.
    any_cert_bonus = 0.3 if resume.certifications else 0
    score = (ratio * 0.7 + any_cert_bonus * 0.3) * 100
    return round(min(100.0, score), 1)


def _score_preferred_skills(job: JobAnalysis, resume: ParsedResume) -> float:
    preferred = list(dict.fromkeys(job.preferredSkills))
    if not preferred:
        return 60.0
    matched = sum(_skill_evidence(skill, resume)[0] for skill in preferred)
    return round(matched / len(preferred) * 100, 1)


# ---------------------------------------------------------------------------
# Narrative builders
# ---------------------------------------------------------------------------
def _build_why_matches(
    job: JobAnalysis,
    resume: ParsedResume,
    matched_required: List[str],
    experience_years: float,
    skill_evidence: Dict[str, str],
) -> List[MatchReason]:
    reasons: List[MatchReason] = []

    for skill in matched_required[:6]:
        reasons.append(
            MatchReason(
                reason=f"{skill} evidence found",
                evidence=f"Matched from {skill_evidence.get(skill, 'resume evidence')}",
            )
        )

    if resume.workExperience:
        exp = resume.workExperience[0]
        reasons.append(
            MatchReason(
                reason="Relevant work experience found",
                evidence=f"{experience_years:.0f}+ years across {len(resume.workExperience)} role(s) including {exp.role}",
            )
        )

    if resume.projects:
        reasons.append(
            MatchReason(
                reason="Relevant projects found",
                evidence=f"{len(resume.projects)} project(s) listed (e.g. {resume.projects[0].name})",
            )
        )

    if resume.education:
        top = resume.education[0]
        reasons.append(
            MatchReason(
                reason="Education requirement evaluated",
                evidence=f"{top.degree} at {top.institution}",
            )
        )

    if resume.certifications:
        reasons.append(
            MatchReason(
                reason="Certifications present",
                evidence=", ".join(resume.certifications[:3]),
            )
        )

    for skill in job.preferredSkills:
        if _skill_evidence(skill, resume)[0] > 0:
            reasons.append(
                MatchReason(
                    reason=f"Preferred skill '{skill}' found",
                    evidence="Matches a nice-to-have requirement",
                )
            )

    return reasons[:8]


def _completeness(resume: ParsedResume) -> Tuple[float, List[str]]:
    fields = {
        "professional summary": bool(resume.summary),
        "skills": bool(resume.skills),
        "work experience": bool(resume.workExperience),
        "projects": bool(resume.projects),
        "education": bool(resume.education),
        "achievements": bool(resume.achievements),
    }
    missing = [label for label, exists in fields.items() if not exists]
    return round(sum(fields.values()) / len(fields) * 100, 1), missing


def _offline_analysis(
    job: JobAnalysis,
    resume: ParsedResume,
    role_relevance: float,
    responsibility_fit: float,
    skill_evidence: Dict[str, str],
) -> OfflineAnalysis:
    completeness, missing_sections = _completeness(resume)
    impact = _project_impact(resume)
    evidence_items = [f"{skill}: {source}" for skill, source in skill_evidence.items()]
    flags = []
    if missing_sections:
        flags.append("Missing resume sections: " + ", ".join(missing_sections[:3]))
    if not resume.projects:
        flags.append("No project evidence was found; validate practical experience in interview.")
    if job.keyResponsibilities and responsibility_fit < 45:
        flags.append("Limited direct evidence for the job responsibilities; probe role-specific examples.")
    if job.requiredSkills and len(skill_evidence) < max(1, len(job.requiredSkills) // 2):
        flags.append("Several required skills lack resume evidence.")
    return OfflineAnalysis(
        roleRelevance=role_relevance,
        responsibilityFit=responsibility_fit,
        projectImpact=impact,
        evidenceQuality=round(min(100.0, 45 + len(skill_evidence) * 7 + (15 if resume.achievements else 0) + (10 if resume.projects else 0)), 1),
        dataCompleteness=completeness,
        matchedEvidence=evidence_items[:10],
        reviewFlags=flags[:4],
    )


def _build_gaps(job: JobAnalysis, missing_required: List[str], matched_preferred: List[str]) -> List[SkillGap]:
    gaps: List[SkillGap] = []
    for skill in missing_required:
        gaps.append(SkillGap(skill=skill, severity="critical"))
    for skill in job.preferredSkills:
        if _normalize(skill) not in {_normalize(s) for s in matched_preferred} and _normalize(skill) not in {
            _normalize(g.skill) for g in gaps
        }:
            gaps.append(SkillGap(skill=skill, severity="preferred"))
    return gaps[:10]


def _build_strengths(job: JobAnalysis, resume: ParsedResume, top_skills: List[str], experience_years: float) -> List[str]:
    strengths: List[str] = []
    if experience_years > 0:
        strengths.append(f"{experience_years:.0f} years of experience in the field")
    if resume.projects:
        strengths.append(f"Hands-on work on {len(resume.projects)} project(s)")
    if resume.education:
        strengths.append(f"Background in {resume.education[0].degree}")
    if resume.certifications:
        strengths.append(f"Professional certifications ({len(resume.certifications)})")
    if top_skills:
        strengths.append("Core expertise: " + ", ".join(top_skills[:4]))
    if resume.achievements:
        strengths.append(f"Recognized with {len(resume.achievements)} achievement(s)")
    return strengths[:5] or ["Candidate profile extracted from resume"]


def _education_level(resume: ParsedResume) -> str:
    if not resume.education:
        return "Not Found"
    return resume.education[0].degree


def _estimate_communication(job: JobAnalysis, resume: ParsedResume) -> float:
    """Heuristic communication score based on evidence in the resume."""
    text = " ".join(
        [resume.summary or ""] + resume.achievements + [resume.address or ""]
    ).lower()
    score = 60.0
    indicators = ["present", "communicat", "present", "team", "stakeholder",
                  "present", "client", "lead", "mentor", "public", "talk"]
    hits = sum(1 for word in indicators if word in text)
    score += hits * 4
    if resume.achievements:
        score += 5
    if resume.projects:
        score += 3
    return round(min(100.0, score), 1)


def _estimate_leadership(job: JobAnalysis, resume: ParsedResume) -> float:
    text = " ".join([resume.summary or ""] + resume.achievements).lower()
    score = 55.0
    indicators = ["lead", "led", "team", "mentor", "managed", "head", "senior",
                  "architecture", "own", "direct", "hire"]
    hits = sum(1 for word in indicators if word in text)
    score += hits * 5
    if len(resume.workExperience) >= 3:
        score += 5
    if resume.achievements:
        score += 4
    return round(min(100.0, score), 1)


def _estimate_problem_solving(job: JobAnalysis, resume: ParsedResume) -> float:
    score = 62.0
    if resume.projects:
        score += 10 + min(15, len(resume.projects) * 3)
    if resume.workExperience:
        score += min(15, len(resume.workExperience) * 3)
    if resume.achievements:
        score += 5
    return round(min(100.0, score), 1)


def _build_interview_questions(job: JobAnalysis, resume: ParsedResume) -> List[str]:
    questions = []
    required = job.requiredSkills[:4]
    for skill in required:
        questions.append(
            f"Describe your experience using {skill} in a production environment and the challenges you overcame."
        )
    questions.append(
        f"Walk me through the architecture of one of your projects ({resume.projects[0].name if resume.projects else 'most recent'}) and the key engineering decisions you made."
    )
    if resume.workExperience:
        top = resume.workExperience[0]
        questions.append(
            f"At {top.company}, how did you measure the impact of your work as a {top.role}?"
        )
    questions.append(
        "How would you approach debugging a production incident where a model's accuracy drops suddenly?"
    )
    if job.preferredSkills:
        questions.append(
            f"Which of these preferred skills ({', '.join(job.preferredSkills[:3])}) have you used, and where?"
        )
    questions.append(
        "Tell me about a time you disagreed with a teammate on a technical decision and how you resolved it."
    )
    return questions[:6]


def _default_ai_summary(candidate: CandidateAnalysis, job: JobAnalysis) -> str:
    return (
        f"{candidate.name} scored {candidate.overallScore:.0f}% against the {job.title} role. "
        f"Matched {len(candidate.skillsMatch)} required skills; "
        + (
            f"missing {', '.join(candidate.missingSkills[:3])}."
            if candidate.missingSkills
            else "no critical skill gaps identified."
        )
        + f" Recommendation: {candidate.recommendation}."
    )


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------
def compute_analysis(job: JobAnalysis, resume: ParsedResume, index: int) -> CandidateAnalysis:
    req_score, matched_required, missing_required, skill_evidence = _score_required_skills(job, resume)
    role_relevance = _role_relevance(job, resume)
    exp_score, experience_years, _ = _score_experience(job, resume, role_relevance)
    proj_score = _score_projects(job, resume)
    responsibility_fit = _responsibility_fit(job, resume)
    edu_score = _score_education(job, resume)
    cert_score = _score_certifications(job, resume)
    pref_score = _score_preferred_skills(job, resume)

    breakdown = ScoreBreakdown(
        requiredSkills=req_score,
        experience=exp_score,
        projects=proj_score,
        education=edu_score,
        certifications=cert_score,
        preferredSkills=pref_score,
    )

    overall = round(
        sum(
            getattr(breakdown, key) * weight
            for key, weight in WEIGHTS.items()
        ),
        1,
    )
    overall = max(0.0, min(100.0, overall))

    top_skills = resume.skills[:6]
    why = _build_why_matches(job, resume, matched_required, experience_years, skill_evidence)
    matched_preferred = [skill for skill in job.preferredSkills if _skill_evidence(skill, resume)[0] > 0]
    gaps = _build_gaps(job, missing_required, matched_preferred)

    explanation = (
        f"Candidate matched {len(matched_required)} of {max(1, len(job.requiredSkills))} "
        f"required skills with an overall score of {overall:.0f}%. "
        + (
            f"Experience of {experience_years:.0f} year(s) was found."
            if experience_years > 0
            else "No directly relevant work experience was found."
        )
    )

    analysis = CandidateAnalysis(
        candidateId=f"cand_{index + 1}",
        name=resume.name,
        email=resume.email,
        phone=resume.phone,
        address=resume.address,
        overallScore=overall,
        matchCategory=category_for_score(overall),
        scoreBreakdown=breakdown,
        skillsMatch=matched_required,
        missingSkills=missing_required,
        strengths=_build_strengths(job, resume, top_skills, experience_years),
        whyMatches=why,
        skillGaps=gaps,
        recommendation=recommendation_for_score(overall),
        recommendationExplanation=explanation,
        experienceYears=round(experience_years, 1),
        educationLevel=_education_level(resume),
        topSkills=top_skills,
        certifications=resume.certifications,
        offlineAnalysis=_offline_analysis(job, resume, role_relevance, responsibility_fit, skill_evidence),
    )

    # --- Extended heuristic fields -----------------------------------------
    analysis.communication = _estimate_communication(job, resume)
    analysis.leadership = _estimate_leadership(job, resume)
    analysis.problemSolving = _estimate_problem_solving(job, resume)
    analysis.projects = resume.projects
    analysis.location = resume.address
    analysis.interviewQuestions = _build_interview_questions(job, resume)
    analysis.confidence = round(max(40.0, min(95.0, overall * 0.75 + 15)), 1)
    analysis.hireRecommendation = (
        "Hire" if overall >= 80 else ("Maybe" if overall >= 60 else "Reject")
    )
    analysis.skillMatch = req_score
    analysis.educationMatch = edu_score
    analysis.experienceMatch = exp_score
    analysis.projectsMatch = proj_score
    analysis.overallMatch = overall
    analysis.matchedSkills = list(matched_required)
    analysis.aiSummary = _default_ai_summary(analysis, job)
    return analysis
