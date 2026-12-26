"""Estados de una respuesta. Los códigos negativos nunca son un valor válido del cuestionario."""

import numpy as np

NO_ANSWER = -1
NOT_APPLICABLE = -2
NOT_ASKED = -3


def answered(values: np.ndarray) -> np.ndarray:
    return values >= 0
