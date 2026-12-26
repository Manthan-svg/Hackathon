"""Fictional documents for local practice. Never used as a live fallback."""

from app.services.ranking import words
from app.services.search import Candidate

SAMPLES = [
    ("docs", "ExampleCloud API documentation", "Upload limits and rate limits for files."),
    ("sales", "ExampleCloud pricing", "Upload limits by plan and monthly pricing."),
    ("news", "ExampleCloud security advisory", "Security patch for the upload service."),
]


def sample_results(query: str) -> list[Candidate]:
    terms = words(query)
    results = []
    for host, title, content in SAMPLES:
        matches = terms & words(title + " " + content)
        if matches:
            results.append(Candidate(
                title=title, url=f"https://{host}.example.com/uploads",
                content=content, score=len(matches) / len(terms),
            ))
    return results


def sample_html(url):
    from app.routes import PageError

    pages = {
        "https://docs.example.com/uploads": ("ExampleCloud API documentation", "Upload limits",
            "The upload limit is 100 files per minute. Exceeding this limit returns HTTP 429."),
        "https://sales.example.com/uploads": ("ExampleCloud pricing", "Monthly pricing",
            "Monthly pricing starts at $10 per account. The upload limit is 100 files per minute."),
        "https://news.example.com/uploads": ("ExampleCloud security advisory", "Security patch",
            "The security patch updates the upload service. Version 2.1 includes the fix."),
    }
    if url not in pages:
        raise PageError(404, "PAGE_NOT_FOUND", "This URL is outside the offline demo.",
                        "Copy an ExampleCloud URL from /find or disable demo mode.")
    title, heading, content = pages[url]
    return f"""<html><head><title>{title}</title></head><body><main>
    <h1>Getting started</h1><p>Sign in to your workspace and select a project.
    Open the project dashboard to review its settings and invite collaborators.</p>
    <h2>{heading}</h2><p>{content}</p>
    <h2>Support</h2><p>Contact the support team from the help menu.
    Include your workspace name, request ID and a short description of the issue.</p>
    </main></body></html>"""
