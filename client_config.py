"""Configuration for client candidates, target roles, filters, and JD keywords."""

from typing import Any

# LinkedIn Geo URN for United States
USA_GEO_URN = "103644278"

# Default C2C search exclusions (matches API C2C task & PDF blueprint)
DEFAULT_EXCLUSION_KEYWORDS = [
    "hotlist",
    "fulltime",
    "full-time",
    "available consultants",
    "Bench",
    "Sales",
    "W2",
]

# Non-USA location indicators to reject
NON_USA_INDICATORS = [
    "india",
    "pune",
    "noida",
    "hyderabad",
    "bangalore",
    "bengaluru",
    "chennai",
    "mumbai",
    "gurgaon",
    "gurugram",
    "delhi",
    "kolkata",
    "ahmedabad",
    "canada",
    "toronto",
    "vancouver",
    "montreal",
    "ontario",
    "uk",
    "united kingdom",
    "london",
    "manchester",
    "europe",
    "germany",
    "berlin",
    "australia",
    "sydney",
    "melbourne",
    "dubai",
    "uae",
    "singapore",
    "philippines",
    "manila",
    "mexico",
    "latam",
    "remote - india",
    "ist",
]

# Positive US location indicators (states, major tech hubs, explicit US terms)
US_LOCATION_TERMS = [
    "usa",
    "u.s.a",
    "u.s.",
    "united states",
    "us only",
    "us citizen",
    "usc",
    "gc",
    "green card",
    "h1b",
    "h-1b",
    "opt",
    "cpt",
    "c2c",
    "corp to corp",
    "corp-to-corp",
    "est",
    "cst",
    "mst",
    "pst",
    "new york",
    "nyc",
    "dallas",
    "austin",
    "houston",
    "chicago",
    "atlanta",
    "seattle",
    "san francisco",
    "san jose",
    "los angeles",
    "boston",
    "charlotte",
    "phoenix",
    "denver",
    "miami",
    "tampa",
    "orlando",
    "columbus",
    "detroit",
    "minneapolis",
    "jersey city",
    "irving",
    "plano",
    "frisco",
    "richardson",
    "alpharetta",
    "reston",
    "herndon",
    "mclean",
    "raleigh",
    "durham",
    # US State abbreviations with comma/space boundaries handled in filter
    ", tx", ", ca", ", ny", ", nj", ", fl", ", il", ", ga", ", wa", ", va",
    ", nc", ", ma", ", pa", ", oh", ", mi", ", az", ", co", ", mn", ", md",
    ", tn", ", mo", ", in", ", wi", ", ct", ", or", ", ut", ", nv",
]

# Phrases indicating bench marketers selling their own consultants rather than hiring
BENCH_EXCLUSION_PHRASES = [
    "on my bench",
    "on our bench",
    "bench sales",
    "bench marketer",
    "candidate available",
    "consultants available",
    "available consultants",
    "marketing my consultant",
    "hotlist",
    "hot list",
    "looking for c2c projects for my",
    "have a strong consultant",
    "please share requirements for my",
]

# Domain mismatch keywords used when the candidate's target role is different
DOMAIN_MISMATCH_MAP: dict[str, list[str]] = {
    "java developer": ["qa", "quality assurance", "sdet", "salesforce", "sap", "servicenow", "workday", "cobol", "mainframe", "ios", "android", "php", "wordpress", "scrum master", "business analyst", "project manager"],
    "data scientist": ["qa", "salesforce", "sap", "servicenow", "workday", "java developer", "dotnet", ".net", "php"],
    "react developer": ["qa", "salesforce", "sap", "servicenow", "workday", "cobol", "mainframe", "data engineer"],
}

# 60+ technology keywords for dynamic JD hooking in outreach emails
JD_KEYWORDS = [
    "Java", "Spring Boot", "Spring", "Microservices", "REST API", "GraphQL",
    "Hibernate", "JPA", "Kafka", "RabbitMQ", "PostgreSQL", "MySQL", "Oracle",
    "MongoDB", "Redis", "Cassandra", "DynamoDB", "AWS", "Azure", "GCP",
    "Docker", "Kubernetes", "Jenkins", "GitHub Actions", "CI/CD", "Terraform",
    "Ansible", "Maven", "Gradle", "JUnit", "Mockito", "Python", "FastAPI",
    "Django", "Flask", "React", "Angular", "TypeScript", "JavaScript",
    "Node.js", "Next.js", "HTML5", "CSS3", "Tailwind", "SQL", "NoSQL",
    "Spark", "Hadoop", "Snowflake", "Databricks", "Airflow", "ETL",
    "Machine Learning", "PyTorch", "TensorFlow", "LLM", "RAG", "LangChain",
    "Linux", "Git", "Agile", "Scrum", "OAuth2", "JWT", "Splunk", "Datadog",
]

CANDIDATE_ROLES: dict[str, dict[str, Any]] = {
    "java_candidate": {
        "primary_role": "Java Developer",
        "search_roles": ["Java Developer", "Senior Java Developer", "Java Backend Engineer"],
        "exclusion_keywords": DEFAULT_EXCLUSION_KEYWORDS,
    },
}

CLIENTS: dict[str, dict[str, Any]] = {
    "java_candidate": {
        "name": "Ruthik PH",
        "email": "ruthik@example.com",
        "phone": "+1 (555) 010-2026",
        "linkedin": "https://www.linkedin.com/in/ruthik-ph",
        "location": "Dallas, TX",
        "relocation": "Yes",
        "work_auth": "H1B",
        "availability": "Immediate",
        "experience": "5+ Years",
        "resume_candidates": [
            "clients/java_developer_resume.docx",
            "clients/java_developer_resume.pdf",
        ],
    },
}
