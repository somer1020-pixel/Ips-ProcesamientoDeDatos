import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score


def kmeans(x: np.ndarray, groups: int, seed: int) -> tuple[np.ndarray, dict[int, float]]:
    """Segmentos ordenados por tamaño y silueta de 2 a 5 grupos."""
    z = (x - x.mean(axis=0)) / x.std(axis=0)
    fits = {k: KMeans(k, n_init=10, random_state=seed).fit_predict(z) for k in range(2, 6)}
    silhouettes = {k: float(silhouette_score(z, labels)) for k, labels in fits.items()}
    labels = fits[groups]
    order = np.argsort(-np.bincount(labels), kind="stable")
    rank = np.empty(groups, dtype=int)
    rank[order] = np.arange(groups)
    return rank[labels], silhouettes


def principal_components(x: np.ndarray) -> np.ndarray:
    """Autovalores de la matriz de correlaciones, de mayor a menor."""
    return np.linalg.eigvalsh(np.corrcoef(x, rowvar=False))[::-1]
