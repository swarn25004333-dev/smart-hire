"""A deterministic, privacy-safe library of 50 resume profiles for offline demos."""

from app.models.schemas import Education, Experience, ParsedResume, Project

NAMES = [
    "Aarav Mehta", "Ananya Iyer", "Vivaan Shah", "Diya Nair", "Arjun Rao", "Kavya Menon", "Rohan Kapoor", "Ishita Bose", "Aditya Malhotra", "Meera Sethi",
    "Karan Bhat", "Nisha Reddy", "Vihaan Jain", "Aditi Kulkarni", "Siddharth Das", "Tanya Gupta", "Reyansh Verma", "Pooja Chawla", "Kabir Khanna", "Riya Banerjee",
    "Dev Arora", "Sana Khan", "Yash Patel", "Neha Bansal", "Manav Joshi", "Priya Nanda", "Aman Sinha", "Sneha Pillai", "Rahul Bedi", "Shreya Agarwal",
    "Harsh Vohra", "Ritika Paul", "Varun Batra", "Sakshi Anand", "Nikhil Sood", "Maya Krishnan", "Ishan Chandra", "Ayesha Mirza", "Dhruv Mittal", "Anika Roy",
    "Aryan Desai", "Simran Kaur", "Rishabh Tiwari", "Navya Shetty", "Om Prakash", "Ira Mukherjee", "Samar Goel", "Zoya Ali", "Neil Fernandes", "Avni Saxena",
]

SKILL_SETS = [
    ["Python", "FastAPI", "PostgreSQL", "Docker", "AWS", "React"],
    ["TypeScript", "React", "Node.js", "PostgreSQL", "Docker", "AWS"],
    ["Python", "Machine Learning", "Pandas", "scikit-learn", "AWS", "SQL"],
    ["Java", "Spring Boot", "Kafka", "Kubernetes", "PostgreSQL", "AWS"],
    ["Python", "TensorFlow", "PyTorch", "MLflow", "Docker", "GCP"],
]


def generate_sample_resumes() -> list[ParsedResume]:
    """Stable ordering and profile data make offline comparisons reproducible."""
    resumes: list[ParsedResume] = []
    for index, name in enumerate(NAMES):
        skills = SKILL_SETS[index % len(SKILL_SETS)]
        years = 2 + (index % 7)
        role = ["Software Engineer", "Full Stack Engineer", "Data Scientist", "Backend Engineer", "ML Engineer"][index % 5]
        resumes.append(ParsedResume(
            name=name,
            email=f"candidate{index + 1:02d}@demo.smarthire.local",
            phone="Not shared",
            address=["Bengaluru, India", "Pune, India", "Hyderabad, India", "Chennai, India", "Delhi, India"][index % 5],
            summary=f"{role} with {years} years of experience delivering reliable, measurable product outcomes.",
            skills=skills,
            workExperience=[Experience(role=role, company=f"Demo Labs {index + 1}", years=float(years), description=[f"Built production services using {skills[0]} and {skills[1]}", "Collaborated across product and engineering teams."])],
            education=[Education(degree="B.Tech in Computer Science", institution="Demo Institute of Technology", year=str(2015 + index % 9))],
            projects=[Project(name=f"Impact Platform {index + 1}", description="Production project with measurable customer impact.", skills=skills[:4])],
            certifications=["AWS Certified Cloud Practitioner"] if index % 3 == 0 else [],
            achievements=["Improved a key workflow through automation and observability."],
        ))
    return resumes
