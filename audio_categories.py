"""Conservative category planning from cached CLAP audio, never from folder votes."""
import hashlib
import json
import os
from pathlib import Path
import sys

import sound_match
import tag_evidence


REFERENCE_FILE = "audio_category_references.json"
MIN_SIMILARITY = 0.30
MIN_MARGIN = 0.04
TRUSTED_SIMILARITY = 0.80
TRUSTED_MARGIN = 0.05
MAX_TRUSTED_PER_CATEGORY = 400
ONE_SHOT_TO_LOOP = {
    **{label: "Drums & Percussion" for label in (
        "Kicks", "Snares", "Claps", "Hi-Hats", "Cymbals & Crashes", "Toms", "Percussion",
    )},
    "808 Sub Bass": "Bass & Low End", "Bass": "Bass & Low End",
    "Vocals & Chants": "Vocals",
    **{label: "FX, Texture & Ambience" for label in (
        "Sound FX", "Cinematic & Ambience", "Nature", "Foley",
    )},
}


def reference_path():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / REFERENCE_FILE


def _vector(blob):
    import numpy as np

    vector = np.frombuffer(blob, dtype=np.float32)
    if vector.shape != (sound_match.DIMENSIONS,) or not np.isfinite(vector).all():
        raise ValueError("A saved sound fingerprint is damaged; fingerprint the sound again.")
    norm = float(np.linalg.norm(vector))
    if abs(norm - 1.0) > 0.00001:
        raise ValueError("A saved sound fingerprint is not normalized; fingerprint the sound again.")
    return vector


def load_references():
    import numpy as np

    contents = reference_path().read_bytes()
    data = json.loads(contents)
    if data.get("version") != 1 or data.get("audio_model_sha256") != sound_match.MODEL_SHA256:
        raise ValueError("Category references do not match the audio model. Reinstall this build.")
    result = {}
    for kind in sound_match.KINDS:
        categories = data["references"][kind]
        labels, vectors = [], []
        for label, item in categories.items():
            if kind == sound_match.ONE_SHOT and label not in tag_evidence.TYPE_TO_FOLDER.values():
                raise ValueError(f"Unknown sound category in starter references: {label}")
            rows = np.asarray(item["vectors"], dtype=np.float32)
            if (rows.ndim != 2 or rows.shape[0] < 2 or rows.shape[1] != sound_match.DIMENSIONS
                    or not np.isfinite(rows).all()
                    or not np.allclose(np.linalg.norm(rows, axis=1), 1, atol=0.001)):
                raise ValueError(f"Invalid starter references for {label}. Reinstall this build.")
            vectors.append(rows)
            labels.extend([label] * len(rows))
        if len(set(labels)) < 3:
            raise ValueError("Too few starter categories. Reinstall this build.")
        result[kind] = (labels, np.concatenate(vectors))
    return result, hashlib.sha256(contents).hexdigest()


class CategoryPlanner:
    def __init__(self, library_root, *, cancel=None):
        self.root = os.path.abspath(library_root)
        self.cancel = cancel
        self.references, self.reference_sha256 = load_references()
        self.connection = sound_match._connect()
        self.listener = None
        self.cached = 0
        self.fingerprinted = 0
        self.evidence = []
        self.trusted = {}
        self.trusted_paths = {}
        self._trusted_indices = {}
        try:
            self._load_trusted()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.connection.close()

    def _check_cancel(self):
        if self.cancel and self.cancel():
            raise sound_match.Cancelled()

    def _load_trusted(self):
        import numpy as np
        import sorter_engine

        prefix = os.path.normcase(os.path.join(self.root, ""))
        rows = sorted(
            (path, size, mtime, blob)
            for path, size, mtime, blob in self.connection.execute(
                "SELECT path, size, mtime_ns, vector FROM fingerprints")
            if os.path.normcase(os.path.abspath(path)).startswith(prefix)
        )
        self._check_cancel()
        try:
            assignments = sorter_engine.ableton_tags.read_sample_assignments(path for path, *_ in rows)
        except (OSError, ValueError) as error:
            raise ValueError(f"Could not read Live tags; category analysis stopped: {error}") from error
        groups = {}
        for path, size, mtime, blob in rows:
            self._check_cancel()
            tags = tuple(assignments.get(os.path.normcase(os.path.abspath(path)), ()))
            manual = tag_evidence.interpret_manual_tags(tags)
            if not manual.sound_type or not manual.one_shot_eligible:
                continue
            explicit_shot = any(tag.casefold() == "type|one shot" for tag in manual.assignments)
            if explicit_shot and manual.is_loop:
                continue
            kind = (sound_match.LOOP if manual.is_loop else sound_match.ONE_SHOT if explicit_shot
                    else sound_match.sound_kind(path, self.root))
            label = tag_evidence.TYPE_TO_FOLDER[manual.sound_type]
            if kind == sound_match.LOOP:
                label = ONE_SHOT_TO_LOOP.get(label, "Melodic & Harmonic")
            group = groups.setdefault((kind, label), [])
            if len(group) >= MAX_TRUSTED_PER_CATEGORY:
                continue
            try:
                sorter_engine._check_unlinked_path(Path(path))
                info = os.stat(path)
            except (FileNotFoundError, NotADirectoryError):
                continue
            if (info.st_size, info.st_mtime_ns) != (size, mtime):
                continue
            group.append((_vector(blob), path))
            self.evidence.append({
                "path": path, "size": size, "mtime_ns": mtime, "tags": list(tags),
                "vector_sha256": hashlib.sha256(blob).hexdigest(),
            })
        for kind in sound_match.KINDS:
            labels, vectors, paths = [], [], []
            for (each, label), members in groups.items():
                if each == kind and len(members) >= 3:
                    labels.extend([label] * len(members))
                    vectors.extend(vector for vector, _path in members)
                    paths.extend(path for _vector, path in members)
            self.trusted[kind] = (labels, np.asarray(vectors, dtype=np.float32))
            self.trusted_paths[kind] = paths
            self._trusted_indices[kind] = {}
            for index, path in enumerate(paths):
                self._trusted_indices[kind].setdefault(os.path.normcase(path), set()).add(index)

    def state(self):
        return {"starter_sha256": self.reference_sha256, "trusted": self.evidence}

    def validate_references(self):
        import sorter_engine

        if hashlib.sha256(reference_path().read_bytes()).hexdigest() != self.reference_sha256:
            raise ValueError("Category references changed during planning; no files were moved.")
        tags = sorter_engine.ableton_tags.read_sample_assignments(row["path"] for row in self.evidence)
        for row in self.evidence:
            self._check_cancel()
            path = row["path"]
            sorter_engine._check_unlinked_path(Path(path))
            info = os.stat(path)
            saved = self.connection.execute(
                "SELECT vector FROM fingerprints WHERE path = ? AND size = ? AND mtime_ns = ?",
                (path, row["size"], row["mtime_ns"]),
            ).fetchone()
            if ((info.st_size, info.st_mtime_ns) != (row["size"], row["mtime_ns"])
                    or list(tags.get(os.path.normcase(os.path.abspath(path)), ())) != row["tags"]
                    or saved is None or hashlib.sha256(saved[0]).hexdigest() != row["vector_sha256"]):
                raise ValueError(f"A trusted category example changed; preview again: {path}")

    def start_classification(self, path, kind, executor=None):
        import sorter_engine

        self._check_cancel()
        sorter_engine._check_unlinked_path(Path(path))
        before = sorter_engine._file_stat_identity(path)
        info = os.stat(path)
        job = {"path": path, "kind": kind, "before": before, "info": info}
        try:
            row = self.connection.execute(
                "SELECT vector FROM fingerprints WHERE path = ? AND size = ? AND mtime_ns = ?",
                (path, info.st_size, info.st_mtime_ns),
            ).fetchone()
            if row is not None:
                job["cached"] = True
                job["vector"] = _vector(row[0])
                return job
            broken = self.connection.execute(
                "SELECT 1 FROM unreadable WHERE path = ? AND size = ? AND mtime_ns = ?",
                (path, info.st_size, info.st_mtime_ns),
            ).fetchone()
            if broken:
                raise ValueError("Audio could not be decoded previously; the sound was left in place.")
            if self.listener is None:
                problem = sound_match.runtime_problem()
                if problem or not sound_match.model_ready():
                    raise RuntimeError(problem or "The audio model is not installed. Use Fingerprint sounds to install it.")
                self._check_cancel()
                self.listener = sound_match.Listener()
            self._check_cancel()
            job["new"] = True
            if executor is None:
                job["vector"] = self.listener.fingerprint(path)
            else:
                job["future"] = executor.submit(self._listen, path)
        except (OSError, ValueError, RuntimeError) as error:
            job["issue"] = str(error)
        return job

    def _listen(self, path):
        self._check_cancel()
        return self.listener.fingerprint(path)

    def finish_classification(self, job):
        import numpy as np
        import sorter_engine

        if job.get("cached"):
            self.cached += 1
        if "issue" in job:
            return {"label": None, "issue": job["issue"]}
        try:
            raw = job["future"].result() if "future" in job else job["vector"]
            vector = _vector(raw.astype("float32").tobytes()) if job.get("new") else raw
        except (OSError, ValueError, RuntimeError) as error:
            return {"label": None, "issue": str(error)}
        self._check_cancel()
        path, before, info = job["path"], job["before"], job["info"]
        if sorter_engine._file_stat_identity(path) != before:
            raise ValueError(f"Sound changed during category analysis; no files were moved: {path}")
        if job.get("new"):
            self.fingerprinted += 1
            with self.connection:
                self.connection.execute(
                    "INSERT OR REPLACE INTO fingerprints VALUES (?, ?, ?, ?)",
                    (path, info.st_size, info.st_mtime_ns, vector.astype(np.float32).tobytes()),
                )
                self.connection.execute("DELETE FROM unreadable WHERE path = ?", (path,))
        self._check_cancel()
        finding = self.classify_vector(vector, job["kind"], exclude_path=path)
        finding["fingerprint_sha256"] = hashlib.sha256(vector.astype(np.float32).tobytes()).hexdigest()
        return finding

    def classify(self, path, kind):
        return self.finish_classification(self.start_classification(path, kind))

    def classify_vector(self, vector, kind, *, exclude_path=None, include_review_guess=False):
        import numpy as np

        self._check_cancel()
        labels, matrix = self.references[kind]
        similarities = matrix @ vector
        scores = {
            label: float(np.mean([score for each, score in zip(labels, similarities) if each == label]))
            for label in dict.fromkeys(labels)
        }
        ranked = sorted(scores, key=lambda label: (-scores[label], label))
        best, second = ranked[:2]
        label = best if scores[best] >= MIN_SIMILARITY and scores[best] - scores[second] >= MIN_MARGIN else None
        similarity = scores[best]
        margin = scores[best] - scores[second]
        evidence = "starter_categories"
        review_suggested = best
        review_basis = "starter sounds"
        trusted_labels, trusted_matrix = self.trusted[kind]
        if exclude_path is not None and trusted_labels:
            excluded = self._trusted_indices[kind].get(os.path.normcase(exclude_path))
            if excluded:
                valid = [index for index in range(len(trusted_labels)) if index not in excluded]
                trusted_matrix = trusted_matrix[valid]
                trusted_labels = [trusted_labels[index] for index in valid]
        matches = trusted_matrix @ vector if trusted_labels and (
            include_review_guess or len(set(trusted_labels)) >= 2
        ) else None
        if include_review_guess and trusted_labels:
            nearest = int(np.argmax(matches))
            review_suggested = trusted_labels[nearest]
            review_basis = "similar Live-tagged sound"
        if len(set(trusted_labels)) >= 2:
            trusted_scores = {
                each: float(np.mean(sorted(
                    (float(score) for name, score in zip(trusted_labels, matches) if name == each),
                    reverse=True,
                )[:3])) for each in dict.fromkeys(trusted_labels) if trusted_labels.count(each) >= 3
            }
            order = sorted(trusted_scores, key=lambda each: (-trusted_scores[each], each))
            if (len(order) >= 2 and trusted_scores[order[0]] >= TRUSTED_SIMILARITY
                    and trusted_scores[order[0]] - trusted_scores[order[1]] >= TRUSTED_MARGIN):
                if label is not None and label != order[0]:
                    label = None
                    evidence = "references_disagree"
                else:
                    label, evidence = order[0], "live_tagged_examples"
                    similarity = trusted_scores[order[0]]
                    margin = trusted_scores[order[0]] - trusted_scores[order[1]]
        return {
            "label": label, "suggested": best, "evidence": evidence,
            "review_suggested": review_suggested, "review_basis": review_basis,
            "similarity": round(similarity, 6),
            "margin": round(margin, 6),
        }
