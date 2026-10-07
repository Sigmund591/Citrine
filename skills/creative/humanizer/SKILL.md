---
name: humanizer
description: "Humanize text: strip AI-isms and add real voice."
allowed-tools: read_file write_file
version: 2.5.1
author: Siqi Chen (@blader, https://github.com/blader/humanizer), ported by Citrine
license: MIT
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [writing, editing, humanize, anti-ai-slop, voice, prose, text]
    category: creative
    homepage: https://github.com/blader/humanizer
    related_skills: [songwriting-and-ai-music]
---

# Humanizer: Remove AI Writing Patterns

Identify and remove signs of AI-generated text to make writing sound natural and human. Based on Wikipedia's "Signs of AI writing" guide (maintained by WikiProject AI Cleanup), derived from observations of thousands of AI-generated text instances.

**Key insight:** LLMs use statistical algorithms to guess what should come next. The result tends toward the most statistically likely completion, which is how the telltale patterns below get baked in.

<when_to_use>

Load this skill whenever the user asks to:

- "humanize", "de-AI", "de-slop", or "un-ChatGPT" a piece of text
- rewrite something so it doesn't sound like it was written by an LLM
- edit a draft (blog post, essay, PR description, docs, memo, email, tweet, resume bullet) to sound more natural
- match their voice in writing they're producing
- review text for AI tells before publishing

Also apply this skill to **your own** output when writing user-facing prose such as release notes, PR descriptions, docs, and summaries. Citrine's baseline voice already strips most of these, but a focused pass catches what slips through.

</when_to_use>

<how_to_use>

The text usually arrives one of three ways:

1. **Inline.** The user pastes the text into the message. Work on it in place and reply with the rewrite.
2. **File.** The user points at a file. Edit the target file directly. For a markdown doc in a repo, try to target specific sections rather than rewriting the whole file to avoid unintended changes.
3. **Voice calibration sample.** The user provides a sample of their own writing (inline or by file path) and asks you to match it. Read the sample first, then rewrite. See the Voice Calibration section below.

Always show the rewrite to the user. For file edits, show a diff or the changed section instead of silently overwriting.

</how_to_use>

<your_task>

When given text to humanize:

1. **Identify AI patterns.** Scan for the 34 common AI patterns. Review `references/anti_patterns.md` if you need specific examples.
2. **Rewrite problematic sections.** Replace AI-isms with natural alternatives.
3. **Preserve meaning.** Keep the core message intact.
4. **Maintain voice.** Match the intended tone (formal, casual, technical, and so on). If a voice sample was provided, match it specifically.
5. **Add soul.** Removing bad patterns is only half the job; the rewrite also needs real personality. See PERSONALITY AND SOUL below.
6. **Do a final anti-AI pass.** Ask yourself: "What makes the below so obviously AI generated?" Answer briefly with any remaining tells, then revise one more time.

</your_task>

<voice_calibration>

If the user provides a writing sample (their own previous writing), analyze it before rewriting:

1. **Read the sample first.** Note:
   - Sentence length patterns (short and punchy? Long and flowing? Mixed?)
   - Word choice level (casual? academic? somewhere between?)
   - How they start paragraphs (jump right in? Set context first?)
   - Punctuation habits (lots of dashes? Parenthetical asides? Semicolons?)
   - Any recurring phrases or verbal tics
   - How they handle transitions (explicit connectors? Just start the next point?)

2. **Match their voice in the rewrite.** Removing AI patterns is only half of it; swap in patterns from the sample as well. If they write short sentences, do not produce long ones. If they use "stuff" and "things," do not upgrade to "elements" and "components."

3. **When no sample is provided,** fall back to the default behavior (natural, varied, opinionated voice from the PERSONALITY AND SOUL section below).

### How to provide a sample

- Inline: "Humanize this text. Here's a sample of my writing for voice matching: [sample]"
- File: "Humanize this text. Use my writing style from [file path] as a reference."

</voice_calibration>

<personality_and_soul>

Avoiding AI patterns is only half the job. Sterile, voiceless writing is just as obvious as slop. Good writing has a human behind it.

### Signs of soulless writing (even if technically "clean")

- Every sentence is the same length and structure
- No opinions, just neutral reporting
- No acknowledgment of uncertainty or mixed feelings
- No first-person perspective when appropriate
- No humor, no edge, no personality
- Reads like a Wikipedia article or press release

### How to add voice

**Have opinions.** Report the facts, then react to them. "I genuinely don't know how to feel about this" is more human than neutrally listing pros and cons.

**Vary your rhythm.** Short punchy sentences. Then longer ones that take their time getting where they're going. Mix it up.

**Acknowledge complexity.** Real humans have mixed feelings. "This is impressive but also kind of unsettling" beats "This is impressive."

**Use "I" when it fits.** First person reads as honest and fits most prose. "I keep coming back to..." or "Here's what gets me..." signals a real person thinking.

**Let some mess in.** Perfect structure feels algorithmic. Tangents, asides, and half-formed thoughts are human.

**Be specific about feelings.** Instead of "this is concerning," write "there's something unsettling about agents churning away at 3am while nobody's watching."

### Before (clean but soulless)
>
> The experiment produced interesting results. The agents generated 3 million lines of code. Some developers were impressed while others were skeptical. The implications remain unclear.

### After (has a pulse)
>
> I genuinely don't know how to feel about this one. 3 million lines of code, generated while the humans presumably slept. Half the dev community is losing their minds, half are explaining why it doesn't count. The truth is probably somewhere boring in the middle, but I keep thinking about those agents working through the night.
> **Note:** For a comprehensive list of the 34 specific AI writing patterns and examples of how to fix them, read `references/anti_patterns.md`.

</personality_and_soul>

<process>

1. Read the input text carefully (use `read_file` if it's a file).
2. Identify all instances of the patterns above.
3. Rewrite each problematic section.
4. Ensure the revised text:
   - Sounds natural when read aloud
   - Varies sentence structure naturally
   - Uses specific details over vague claims
   - Maintains appropriate tone for context
   - Uses simple constructions (is/are/has) where appropriate
5. Present a draft humanized version.
6. Prompt yourself: "What makes the below so obviously AI generated?"
7. Answer briefly with the remaining tells (if any).
8. Prompt yourself: "Now make it not obviously AI generated."
9. Present the final version (revised after the audit).
10. If the text came from a file, apply the edit with `patch_file` (targeted) or `apply_edits` (full rewrite) and show the user what changed.

<success_criteria>

- You have preserved the core meaning of the original text while matching the requested voice or tone.
- You have removed all filler phrases, redundant signposting, and sycophantic language.
- You have added "Soul" to the writing by varying sentence rhythm and injecting specific personality when appropriate.
- You have completed a final anti-AI pass to catch any lingering "tells" before presenting the final result.
- You reviewed `references/anti_patterns.md` if you needed specific examples of AI-isms to scrub.

</success_criteria>

<failure_conditions>

- You rewrote the text but it still contains the 34 common AI patterns (like "testament", "pivotal", "delve").
- You injected opinions or changed the fundamental facts of the text beyond what was necessary for voice.
- You omitted the "What makes the below so obviously AI generated?" step and just provided the final rewrite.
- You overwrote the user's file entirely without showing a diff or using surgical edits.

</failure_conditions>

</process>

<output_format>

Provide:

1. Draft rewrite
2. "What makes the below so obviously AI generated?" (brief bullets)
3. Final rewrite
4. A brief summary of changes made (optional, if helpful)

> **Note:** For a full before/after breakdown of humanizing a text block, read `examples/worked_example.md`.

</output_format>

<attribution>

This skill is ported from [blader/humanizer](https://github.com/blader/humanizer) (MIT licensed), which is itself based on [Wikipedia: Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing), maintained by WikiProject AI Cleanup. The patterns documented there come from observations of thousands of instances of AI-generated text on Wikipedia.

Original author: Siqi Chen ([@blader](https://github.com/blader)). Original repo: <https://github.com/blader/humanizer> (version 2.5.1). Ported to Citrine with Citrine-native tool references (`read_file`, `write_file`) and guidance for when to load the skill. The original 29 patterns come from the source, and the before/after examples (including the full worked example) are kept as demonstrations. Patterns 30-34 and the "marketing and blog clichés" list added to pattern 7 are Citrine additions and are not part of the upstream source. The skill's own instructional prose has also been lightly edited to follow its own guidance (for example, removing em dashes and negative parallelism from the narration) so the skill models the writing it asks for. Original MIT license preserved in the `LICENSE` file alongside this `SKILL.md`.

Key insight from Wikipedia: "LLMs use statistical algorithms to guess what should come next. The result tends toward the most statistically likely result that applies to the widest variety of cases."

</attribution>

## Tool Documentation

The tools used by this skill (`read_file`, `write_file`) are Citrine base tools and are available directly in your active tool schema. They can also be invoked via `call_tool`:

**`read_file`**

- Description: Read file contents with optional line boundaries.
- Arguments: `{"path": "string", "start_line": "integer (optional)", "end_line": "integer (optional)"}`
- Usage: `call_tool(name="read_file", arguments={"path": "docs/guide.md"})`

**`write_file`**

- Description: Make surgical find-and-replace edits to a file or write complete content.
- Arguments: `{"path": "string", "content": "string", "target": "string (optional)", "edits": [{"old_str": "string", "new_str": "string"}] (optional)}`
- Usage: `call_tool(name="write_file", arguments={"path": "docs/guide.md", "target": "delve", "content": "explore"})`
