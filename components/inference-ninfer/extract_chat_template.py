#!/usr/bin/env python3
"""Re-create chat_template.jinja from a ninfer-all Qwen4 model file (run after every model download/update).

The .ninfer artifact embeds the model's Jinja chat template as plain text (CRLF line endings), right after
tokenizer_config.json and right before generation_config.json. This script copies it byte-exact and makes
the one change this kit needs: preserve_thinking defaults to false instead of true (2 lines).

    python3 -I extract_chat_template.py models/Qwen4-35B-A3B-UD-IQ4_XS-ninfer-v3.ninfer > chat_template.jinja

Why: Hermes sends back the reasoning of every earlier turn. With the stored default (true) all of it
re-enters the prompt (measured: 14k of a 52k-token prompt), which caused "runaway repetition loop" cuts.
With false, reasoning of earlier turns is dropped; a request can still pass preserve_thinking=true.
"""
import sys

START = b"{#- Qwen4 Jinja chat template"
END = b"\r\n{\n"            # template lines end in CRLF; the following generation_config JSON uses LF
CHANGES = [
    (b"{%- set preserve_thinking = preserve_thinking | default(true) -%}",
     b"{%- set preserve_thinking = preserve_thinking | default(false) -%}"),
    (b"{%- set preserve_thinking = true if preserve_thinking is none else preserve_thinking -%}",
     b"{%- set preserve_thinking = false if preserve_thinking is none else preserve_thinking -%}"),
]
HEADER = (
    b"{#- hermes-improvement-kit: the Qwen4 template stored in the ninfer model file, with one change: preserve_thinking\n"
    b"    defaults to false (was true). With true, Hermes' resent reasoning of every earlier turn re-enters the prompt\n"
    b"    (52k-token prompts, runaway thinking loops). A request can still set preserve_thinking=true explicitly.\n"
    b"    Re-create after a model update: python3 -I extract_chat_template.py <model.ninfer> > chat_template.jinja -#}\n"
)

with open(sys.argv[1], "rb") as f:
    head = f.read(96 * 1024 * 1024)      # the template sits in the first ~21 MB
start = head.find(START)
if start < 0:
    sys.exit("template start marker not found: has the model format changed?")
end = head.find(END, start)
if end < 0:
    sys.exit("template end not found")
template = head[start:end + 2]           # keep the final CRLF
for old, new in CHANGES:
    if template.count(old) != 1:
        sys.exit(f"expected exactly one line {old!r}: the template changed, review it by hand")
    template = template.replace(old, new)
sys.stdout.buffer.write(HEADER + template)
