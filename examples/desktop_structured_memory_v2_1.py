"""Generic text-source diagnostic refinement; v2 semantics remain unchanged."""
from examples.desktop_structured_memory_v2 import MEMORY_PROMPT, RecordedCapability, TaskMemoryCapability
from examples.desktop_structured_memory_v2 import StructuredMemory as GoalEvidenceMemory

__all__ = ['MEMORY_PROMPT', 'RecordedCapability', 'TaskMemoryCapability', 'StructuredMemory']


class StructuredMemory(GoalEvidenceMemory):
    PROTOCOL_VERSION = 'goal-claim-evidence-v2.1'

    def original_quote(self, requirement):
        try:
            return super().original_quote(requirement)
        except ValueError as error:
            ref = requirement['source']
            if ref.get('kind') != 'text' or ref.get('record_id') != 'record_0000' or ref.get('field') != 'input.text':
                raise
            text, quote = self.records['record_0000']['input']['text'], requirement['quote']
            positions, start = [], 0
            while quote:
                index = text.find(quote, start)
                if index < 0:
                    break
                positions.append([index, index + len(quote)])
                start = index + 1
            if positions:
                raise ValueError(f"Requirement {requirement['id']}: supplied source range does not contain its exact quote. "
                    f"The quote occurs at character ranges {positions}. Retry with a containing range, "
                    "or omit optional start/end to reference the original input. No task facts changed.") from error
            raise ValueError(f"Requirement {requirement['id']}: quote is absent from the original input. "
                "Recall the original text; preserve its exact characters rather than inventing a quote.") from error
