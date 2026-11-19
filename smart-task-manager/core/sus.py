"""System Usability Scale (Brooke, 1996): statements, scoring and grade bands."""

STATEMENTS = [
    "I think that I would like to use this system frequently.",
    "I found the system unnecessarily complex.",
    "I thought the system was easy to use.",
    "I think that I would need the support of a technical person to be able to use this system.",
    "I found the various functions in this system were well integrated.",
    "I thought there was too much inconsistency in this system.",
    "I would imagine that most people would learn to use this system very quickly.",
    "I found the system very cumbersome to use.",
    "I felt very confident using the system.",
    "I needed to learn a lot of things before I could get going with this system.",
]

SCALE = {1: "Strongly disagree", 2: "Disagree", 3: "Neutral", 4: "Agree", 5: "Strongly agree"}


def sus_score(answers: list[int]) -> float:
    """answers: 10 values 1-5 in statement order. Odd items (1,3,5,7,9) contribute score-1, even items
    (2,4,6,8,10) contribute 5-score; the sum (0-40) x 2.5 gives 0-100."""
    if len(answers) != 10 or any(a not in SCALE for a in answers):
        raise ValueError("SUS needs 10 answers between 1 and 5")
    total = sum((a - 1) if i % 2 == 0 else (5 - a) for i, a in enumerate(answers))
    return total * 2.5


def grade(score: float) -> str:
    """Grade bands commonly used to interpret SUS (Bangor et al., 2009; Sauro & Lewis, 2016).
    68 is the average SUS score across published studies."""
    if score >= 80.3:
        return "Excellent (A) — top 10% of systems"
    if score >= 68:
        return "Above average (B/C)"
    if score >= 51:
        return "Below average (D)"
    return "Poor (F)"
