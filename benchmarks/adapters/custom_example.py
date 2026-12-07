"""Template for your next algorithm. Not registered until you implement it."""
from ..models import InputDocument, Detection, Extraction


class CustomAdapter:
    def prepare(self):
        # Initialize your actual model/cache here; return version and parameters.
        raise NotImplementedError('Connect your model in prepare()')

    def extract(self, document: InputDocument) -> Extraction:
        # Feed document.text, NOT expected labels, to the model.
        # Convert each actual result into Detection(skill_name=..., line=..., ...).
        # If canonical mapping is unavailable, preserve raw name and blank ID.
        # If a real line location is unavailable, leave line=None.
        # If offsets are known, label coordinate explicitly (e.g. RAW_DOCUMENT).
        raise NotImplementedError('Connect your model in extract()')
