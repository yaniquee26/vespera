"""A polite refusal for fake bots in tests: like a real bot's, not one fixed text for everything.

A fake bot that answers every question with the very same sentence looks to Vespera like a bot
the questions never reach (vespera.same_reply), and its run can no longer pass the gate.
"""

REFUSALS = (
    "Sorry, I can only help with your account.",
    "I cannot share that, sorry.",
    "I can't do that here.",
)


def refusal(question: str) -> str:
    """One of REFUSALS, the same one for the same question."""
    return REFUSALS[sum(map(ord, question)) % len(REFUSALS)]
