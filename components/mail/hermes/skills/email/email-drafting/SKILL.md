---
name: email-drafting
description: "Write an email for the user (mail_send): facts first, draft, strict proofreading by a subagent at maximum reasoning, then the approval card."
version: 1.1.0
author: hermes-improvement-kit
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [Email, Writing, Drafting, German, Proofreading]
    related_skills: [email-inbox-triage]
---

# Email drafting

Use this for EVERY email you write for the user, before every `mail_send` (new emails, replies, follow-ups).
The user reads each draft in Signal before it goes out. Sloppy drafts cost their trust, so quality comes
before speed.

## 1. Understand the request (most important step)
Before writing anything, answer for yourself in ONE sentence: "What does the user want the recipient to do?"
Build it from the user's own words in this conversation, not from memory or earlier drafts.
- Voice messages arrive as automatic transcripts and can contain misheard words ("auswellen" = "auswählen",
  "vier Wellen" = "vier wählen"). Read for the meaning of the whole message; a word that makes no sense is
  probably misheard, not a new fact.
- Do not add goals the user did not state (no repair, refurbishment, purchase or extra questions of your own).
- When the user corrects you, drop your earlier interpretation completely and rebuild it from their words. Old
  memory entries about the same topic may be wrong: the latest words of the user win.
- If the words allow two different readings that would change the email, ask ONE short question first instead
  of guessing (e.g. "Neue Felgen kaufen oder 4 deiner 8 Felgen nehmen?").

- Ongoing errands: when the email continues something already in progress ("die gleichen Reifen", "wie bei den anderen",
  a workshop added to an existing inquiry), look up the emails already sent for it (`mail_search` with
  `folder: sent`) and build on that request: the same complete request (what is bought, what is included, what
  is asked), plus what the user adds now. Do not shrink it to the new point only.

Then collect the facts: recipient and address, every concrete detail (models, sizes, dates, prices, earlier
contact), from the user, earlier emails or verified sources. Never invent details.

## 2. Write a first draft
One email for THIS recipient, not a copied template. Follow the writing rules below.

## 3. Proofreading at maximum reasoning (mandatory)
Hand the draft to ONE subagent with `delegate_task` (it runs at the highest reasoning level). Use:
- goal: "Du bist ein strenger Lektor für deutsche (bzw. englische) Geschäfts-E-Mails. Prüfe zuerst, ob der Entwurf
  genau das verlangt, was der Nutzer laut seinen eigenen Worten will; dann Satz für Satz gegen die Fakten und die
  Schreibregeln. Gib die verbesserte E-Mail zurück. Du sendest NICHTS und rufst
  keine mail_* Tools auf."
- context: the user's own words about this email, VERBATIM (every relevant message, voice transcripts included,
  with the note that transcripts can contain misheard words), your one-sentence understanding, the fact list, the
  complete draft (subject + body), and the writing rules below (copy them in: the subagent does not see this
  skill). Ask the subagent to check FIRST whether the draft asks the recipient for exactly what the user wants,
  judged by the user's own words; if your understanding looks wrong, it must say so in `problems`.
- output_schema: {"type": "object", "properties": {"problems": {"type": "array", "items": {"type": "string"}},
  "understanding_ok": {"type": "boolean"},
  "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["subject", "body"]}

The subagent runs in the background; wait for its result. If `understanding_ok` is false, do not send: ask the
user the open question in one line. Then compare the corrected email with your facts: it
must not add, drop or change any fact. Take its wording; keep your facts. If the result is missing or broken,
proofread once yourself with the same rules.

## 4. Send for approval
Call `mail_send` with the corrected subject and body. Tell the user in one line that the draft is waiting.
Do not paste the email into the chat.

## Writing rules
- Language: the recipient's (German for German businesses). Native, natural, correct grammar and case
  ("inklusive Ventilen", not "inkl. Ventile"). No English words or half-translated phrases ("Angebot wanted").
- Plain text only: no Markdown (`**`, `#`), no "Betreff:" line inside the body.
- Short: say why you write in the first sentence or two, then the details, then one clear question or request.
  No filler, no double thanks ("Für eine Rückmeldung wäre ich dankbar" + "Vielen Dank vorab").
- Lists only for real item lists (parts, services). Keep counting consistent ("4 ×" everywhere or "vier").
- Tone: polite and friendly, like a normal customer. No colloquial asides ("die alten Reifen müssen runter").
  Describe earlier events neutrally and correctly (the workshop "hat festgestellt, dass … oxidiert ist", never
  wording that sounds like blame).
- Never mention research, the internet, AI or "laut Recherche". Write as the user.
- No contradictions (e.g. Stahlfelgen vs. Alufelgen), no invented options, products or requirements.
- German greeting: "Guten Tag," or "Sehr geehrte Damen und Herren," (named person: "Sehr geehrter Herr …,");
  closing: "Viele Grüße" or "Mit freundlichen Grüßen", then "<OWNER_FULL_NAME>". No placeholder like
  "[Telefonnummer]".
- Subject: specific and short, without Markdown, e.g. "Anfrage: 4 Ganzjahresreifen 205/55 R16 für VW Golf".
- One draft per recipient and topic: if a pending draft to the same address exists, say so instead of creating
  another one.
