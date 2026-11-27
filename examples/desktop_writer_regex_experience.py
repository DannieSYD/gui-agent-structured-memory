"""A GUI-validated Writer workflow that retains source text through captures."""

PROMPT = r"""
For Writer requests to split after N whitespace-separated words, perform the
separator edit through GUI Find and Replace with capture groups. For N=3:
1. Select the original paragraphs and open Find and Replace (Ctrl+H).
2. Enable Regular expressions. Find ^(\S+\s+\S+\s+\S+)\s+ and replace with $1\t.
   Enter those literal backslashes in the GUI fields. $1 keeps the matched
   original words and punctuation; \t inserts a tab before the remaining text.
3. Apply once, check the reported replacement count against the paragraphs,
   and display formatting marks to confirm each separator is a tab.
Adapt the capture count to the user's requested N. Preserve spelling literally.
When an edit unexpectedly changes a word, undo the edit and retry from the
original captures. Recall the original screenshot when visual detail is missing.
Set the right tab stop using the actual page text width as described above.
"""

SOURCE_TURNS = {'harness-repair-v3/new/writer-T4/repeat-3': [64, 69, 70]}
DOCUMENTATION = 'https://help.libreoffice.org/latest/en-US/text/shared/01/02100001.html'

EDIT_SEQUENCE = """
When a task requests a paragraph layout change, apply the source-preserving
text edit before inspecting page geometry. Open Find and Replace once. When
the fields are visible, enter the pattern and replacement and apply them in
one edit batch, then dismiss the dialog. Do not close and reopen just to recheck
the original paragraphs. If a shortcut is refused, use the Edit menu rather
than repeating the refused call.

Read page size and margins from Page Style, then close it with Cancel; do not
type or apply the displayed dimensions to measure them. Use the measured width
in the Paragraph Tabs dialog. If the task also requests a table, use Ctrl+F12
at the requested insertion point and use the requested dimensions. Complete
all requested edits and save before spending extra turns on additional visual
evidence. Saving does not claim that a requirement is verified.
"""
