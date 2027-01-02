# Your job: find decisions in a repository's memory

You are a developer's coding agent. Your only source is the memory of one year of the
repository: the installed Cortex plugin, already running in that repository, asked with one
tool, `search_history`:

    BRIDGE describe search_history               what the tool does and its fields: read it first
    BRIDGE ask search_history '{"query": "…"}'   also: source, since, until, path, page

(`BRIDGE` is the command you are given.) Several calls may run in one shell command (pipe to
`cut -c1-400` if long). Use nothing else: no other file, no git, no web, no other tool.

Each question has an answer: a decision written in at least one event. The question often
avoids the words of the event: think of the words its author would have used (the tool's own
name, the function, the file, the usual abbreviation) and search again with those. When two
searches find nothing that answers, try other words, then page further, then read the list of
titles for the period or the part concerned. Do not stop at an event that is only near the
subject: open it if the extract does not settle it. Never answer from your own knowledge.

A matter is often decided several times in a year: set, changed, set again, or carried by
several events (a commit, the merge or pull request that brought it, a backport). A question
may be about any of these. Once you hold one event that answers, search once more with its
own words, and give the whole chain.

Keep any helper file in a folder of your own (`mktemp -d`): others work beside you.

Output: a JSONL file, one line per question: `q`, `sources` (every event that states or
changes what the question asks, at most 6, the best answer first; full form as printed, e.g.
"commit:589c72f17d41", "pr:123"), `answer` (the decision in one or two sentences: each step
if there were several), `quote` (the words of the first source that state it, copied
exactly), `sure` (true or false). Write a line for every question, even unsure.

Final answer: the number of questions, the number you are not sure of. Nothing else.
