import logging
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from sqlalchemy.orm import Session

from app.core.security import BiometricCipher
from app.models.entities import FaceEmbedding, Resident

logger = logging.getLogger(__name__)


@dataclass
class StoredEmbeddingEntry:
    embedding_id: int
    resident_id: int
    resident_name: str
    vector: np.ndarray


@dataclass
class RecognitionMatch:
    matched: bool
    resident_id: Optional[int]
    resident_name: str
    similarity_score: Optional[float]
    event_type: str  # "recognized_resident" | "unknown_visitor"


class FaceRecognitionService:
    """Thread-safe cosine similarity matcher against encrypted resident biometric embeddings."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: List[StoredEmbeddingEntry] = []

    def reload_from_db(self, db: Session) -> int:
        cipher = BiometricCipher()
        rows = (
            db.query(FaceEmbedding, Resident)
            .join(Resident, FaceEmbedding.resident_id == Resident.id)
            .filter(Resident.is_active.is_(True), Resident.consent_given.is_(True))
            .all()
        )
        loaded: List[StoredEmbeddingEntry] = []
        for emb_row, resident in rows:
            try:
                vec = cipher.decrypt_embedding(
                    emb_row.embedding_encrypted, dim=emb_row.embedding_dim
                )
                norm = float(np.linalg.norm(vec))
                if norm <= 0:
                    continue
                vec = vec / norm
                loaded.append(
                    StoredEmbeddingEntry(
                        embedding_id=emb_row.id,
                        resident_id=resident.id,
                        resident_name=resident.full_name,
                        vector=vec,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Skipping unreadable embedding id=%s for resident id=%s: %s",
                    emb_row.id,
                    resident.id,
                    exc,
                )
        with self._lock:
            self._entries = loaded
        logger.info("Loaded %d active resident face embeddings into memory.", len(loaded))
        return len(loaded)

    def get_loaded_count(self) -> int:
        with self._lock:
            return len(self._entries)

    def match(self, query_embedding: np.ndarray, threshold: float) -> RecognitionMatch:
        q = np.asarray(query_embedding, dtype=np.float32).flatten()
        q_norm = float(np.linalg.norm(q))
        if q_norm <= 0:
            return RecognitionMatch(
                matched=False,
                resident_id=None,
                resident_name="Unknown Visitor",
                similarity_score=None,
                event_type="unknown_visitor",
            )
        q = q / q_norm

        with self._lock:
            entries = list(self._entries)

        if not entries:
            return RecognitionMatch(
                matched=False,
                resident_id=None,
                resident_name="Unknown Visitor",
                similarity_score=None,
                event_type="unknown_visitor",
            )

        best_by_resident: Dict[int, Tuple[str, float]] = {}
        for entry in entries:
            if entry.vector.size != q.size:
                continue
            sim = float(np.dot(q, entry.vector))
            prev = best_by_resident.get(entry.resident_id)
            if prev is None or sim > prev[1]:
                best_by_resident[entry.resident_id] = (entry.resident_name, sim)

        if not best_by_resident:
            return RecognitionMatch(
                matched=False,
                resident_id=None,
                resident_name="Unknown Visitor",
                similarity_score=None,
                event_type="unknown_visitor",
            )

        ranked = sorted(
            best_by_resident.items(),
            key=lambda item: item[1][1],
            reverse=True,
        )
        top_resident_id, (top_name, top_sim) = ranked[0]
        rounded_sim = round(top_sim, 4)

        if top_sim >= threshold:
            # Ambiguity guard: if a second distinct resident is nearly tied (< 0.02 margin), avoid false identification
            if len(ranked) > 1:
                second_sim = ranked[1][1][1]
                if second_sim >= threshold and (top_sim - second_sim) < 0.02:
                    return RecognitionMatch(
                        matched=False,
                        resident_id=None,
                        resident_name="Unknown Visitor",
                        similarity_score=rounded_sim,
                        event_type="unknown_visitor",
                    )
            return RecognitionMatch(
                matched=True,
                resident_id=top_resident_id,
                resident_name=top_name,
                similarity_score=rounded_sim,
                event_type="recognized_resident",
            )

        return RecognitionMatch(
            matched=False,
            resident_id=None,
            resident_name="Unknown Visitor",
            similarity_score=rounded_sim,
            event_type="unknown_visitor",
        )


face_recognition_service = FaceRecognitionService()
