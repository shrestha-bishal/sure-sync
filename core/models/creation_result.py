from dataclasses import dataclass
from typing import Optional

@dataclass
class CreationResult:
    is_successful: bool
    is_duplicate: bool
    message: str = ""
    external_id: Optional[str] = None