"""Versioned harness experience, with the legacy POLICIES name for saved runs."""

from examples.desktop_writer_regex_experience import DOCUMENTATION, EDIT_SEQUENCE, PROMPT, SOURCE_TURNS

POLICIES = {
    'baseline': {'prompt': '', 'source_turns': {}},
    'writer-footer-v1': {
        'prompt': """
Writer operating rules, when the task calls for page numbers in a footer:
- Scroll to the physical bottom of the page. Click in the footer and confirm its
  label and caret are visible. Enable the relevant page-style footer if needed.
- With the caret confirmed in the footer, use Insert > Field > Page Number to
  insert the field. If it appears in the heading or body, undo that insertion
  and establish footer focus before retrying.
- Check each page's footer separately for field value and requested alignment;
  zoom out or scroll as needed. Save the edited document and check the result.
""",
        'source_turns': {
            'osexpert-sol-v7_2-evidence-views-writer-t2-v1': [11, 12, 23, 25, 26, 35, 36, 37, 40, 65, 66],
            'osexpert-sol-v7_2-evidence-compact-writer-t2-v1': [18, 21, 68, 73],
        },
    },
}

POLICIES['desktop-precision-v2'] = {
    'prompt': POLICIES['writer-footer-v1']['prompt'] + """
When editing text layout, preserve the original words, punctuation and paragraph
boundaries. Prefer inserting separators and changing formatting in place. If
retyping is necessary, check the original pixels and preserve every source token;
do not normalize addresses or invent punctuation during a formatting task.
For right-aligned tab stops, inspect the actual page width and margins in the GUI,
derive the usable text width, enter explicit units and confirm the ruler position
at the right text margin. A roughly estimated tab position is insufficient.
""",
    'source_turns': {
        **POLICIES['writer-footer-v1']['source_turns'],
        'harness-reliability-v1/new/writer-T4/repeat-2': [47, 67],
        'harness-reliability-v1/new/writer-T4/repeat-3': [34],
        'harness-reliability-v1/new/calc-T3/repeat-1': [44, 45, 46, 48, 49, 50, 51, 52, 61, 64, 66],
    },
}

POLICIES['writer-regex-v3'] = {
    'prompt': POLICIES['desktop-precision-v2']['prompt'] + PROMPT,
    'source_turns': {**POLICIES['desktop-precision-v2']['source_turns'], **SOURCE_TURNS},
    'documentation': DOCUMENTATION,
}

POLICIES['writer-regex-v4'] = {
    'prompt': POLICIES['writer-regex-v3']['prompt'] + EDIT_SEQUENCE,
    'source_turns': {
        **POLICIES['writer-regex-v3']['source_turns'],
        'harness-repair-v4/new/writer-T4/repeat-2': [22, 26, 30, 33, 37, 42, 46, 49, 52, 55],
    },
    'documentation': DOCUMENTATION,
}
