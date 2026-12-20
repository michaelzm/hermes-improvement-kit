"""Example question sets for run_eval.py. COPY this file (e.g. to questions.local.py, which .gitignore should
cover) and write questions about YOUR memory bank. Never commit real questions: they are personal data.

Each gold value is a regular expression that matches the text of the memory that answers the question.
Look the right memory up first (Hindsight web UI or psql) so the regex really matches it.
"""

# Standalone questions: they name their own topic.
DIRECT = [
    ("Where do I work?", r"works? (at|for)|employer"),
    ("What is my weekly grocery budget?", r"budget.{0,40}(EUR|€|euro)"),
    ("Which tyre size do my winter tyres have?", r"\b\d{3}/\d{2} ?R\d{2}\b"),
    ("Do I like spicy food?", r"spicy|chili|curry"),
]

# Connecting questions: the answer is linked through a person/place, not through shared words
# (this is where Hindsight's graph search earns its keep).
CONNECTING = [
    ("What is the name of my contact at the garage near my office?", r"contact person|Ansprechpartner"),
]

# Follow-ups: only understandable with the chat before them. history = [(speaker, text), ...] oldest first,
# speakers exactly as OWNER_NAME / ASSISTANT_NAME in qwen_pick.py.
FOLLOWUPS = [
    ([("<OWNER_NAME>", "Which supermarket do I pick up my orders from?"),
      ("<ASSISTANT_NAME>", "From the store on Example Street 1.")],
     "That's wrong", r"pick-?up (store|market)|Abholmarkt"),
    ([("<OWNER_NAME>", "What did the garage quote for the tyres?"), ("<ASSISTANT_NAME>", "450 EUR for four tyres."),
      ("<OWNER_NAME>", "What's the weather tomorrow?"), ("<ASSISTANT_NAME>", "Cloudy, 3 degrees.")],
     "And what did the others offer?", r"offer|quote|Angebot"),
]
