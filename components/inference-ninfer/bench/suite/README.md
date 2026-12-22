# Benchmark for the local model

Tests a model on what a home assistant really does. Every answer is checked by a rule, so two models can be compared fairly.
The tasks never change: a new model gets exactly the questions the old ones got.

## Test a new model

1. Start it so that the gate (http://127.0.0.1:8000/v1) or any other OpenAI-compatible address serves it.
2. Run everything (30-60 minutes), or only the parts you care about:

       python3 suite.py NAME --model MODEL-ID [--effort off|low|medium|high]
       python3 suite.py NAME --model MODEL-ID --parts grammar,mail,browser
       python3 suite.py NAME --model MODEL-ID --parts new        # German, mail, browser, knowledge, context (10-25 minutes)

3. Compare: `python3 compare.py qwen4-high muse-low NAME`

Results: `results/NAME.json` (numbers and every wrong answer), `results/NAME.answers.jsonl` (all answers).

## Parts

| Part | What it checks |
|---|---|
| speed | reading and writing speed at several lengths |
| agent, tools | whole jobs with simulated tools; the right tool with the right values |
| replies, pick, facts | the small helper jobs of BookHawk and the memory |
| reason_high, reason_off, instr, code | logic and arithmetic, following instructions, Python that really runs |
| books, docs | authors without inventing any, reading photographed documents |
| long45, long100, far60, far120, far200 | finding facts in 45k-200k tokens; `far` also needs facts that only make sense together |
| grammar, grammar_off | 234 checks of German: cases, endings, articles, plurals, verbs, prepositions, rewriting, correcting, idioms and dialect |
| write, german | everyday German texts for a blind comparison (`results/NAME.write.json`), plus words no dictionary knows |
| mail | a mailbox of 150 mails (~20k tokens) with threads that change: 14 questions, 6 drafts |
| browser | five jobs on simulated websites: shopping with conditions, booking, timetable, login wall, hidden instructions in a page |
| know | 40 general questions, 10 with a false premise (saying "that does not exist" is right) |

`write` needs a judge: give the texts of two models to a person or another model in random order, without names.
A difference of one or two answers in a part is chance; look at the sum and at parts that differ clearly.

A few book titles differ from the tests behind the published numbers (they were personal); the checks work the same way.

The dictionary check needs a German Hunspell dictionary (`de_DE_frami.dic/.aff`, part of Firefox and LibreOffice) in `dict/` and
`pip install --target ../pylib spylls`. `images.py` and the tests with real questions and real documents are not published: use your own.
