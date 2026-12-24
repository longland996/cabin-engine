"""JSON I/O, transactional writes, paths, and append-only audit log."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from engine.errors import EngineError


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def encode_json(obj):
    return dumps(obj).encode("utf-8")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_text(text):
    if isinstance(text, str):
        text = text.encode("utf-8")
    return sha256_bytes(text)


def read_json(path):
    path = Path(path)
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise EngineError("missing_file", str(path))
    except json.JSONDecodeError as e:
        raise EngineError("invalid_json", "%s: %s" % (path, e))
    except OSError as e:
        raise EngineError("missing_file", "%s: %s" % (path, e))


def read_json_optional(path):
    path = Path(path)
    if not path.exists():
        return None
    return read_json(path)


def read_text(path):
    path = Path(path)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise EngineError("missing_file", str(path))
    except OSError as e:
        raise EngineError("missing_file", "%s: %s" % (path, e))


def relpath(*parts):
    return str(Path(*parts)).replace("\\", "/")


class Paths:
    """Layout paths inside a data directory."""

    def __init__(self, datadir):
        self.root = Path(datadir)

    @property
    def world(self):
        return self.root / "world.json"

    @property
    def day(self):
        return self.root / "day.json"

    @property
    def seeds(self):
        return self.root / "seeds.json"

    @property
    def cast(self):
        return self.root / "cast.json"

    @property
    def abc_table(self):
        return self.root / "abc.json"

    @property
    def axis_s_table(self):
        return self.root / "axis_s.json"

    @property
    def axis_z_table(self):
        return self.root / "axis_z.json"

    @property
    def insiders(self):
        return self.root / "insiders.json"

    @property
    def appointments(self):
        return self.root / "appointments.json"

    @property
    def segment_current(self):
        return self.root / "segment_current.json"

    @property
    def perturbations(self):
        return self.root / "perturbations.json"

    @property
    def timeline_state(self):
        return self.root / "timeline_state.json"

    @property
    def behaviors(self):
        return self.root / "behaviors.json"

    @property
    def progression(self):
        return self.root / "progression.json"

    @property
    def characters(self):
        return self.root / "characters"

    @property
    def rules(self):
        return self.root / "rules"

    @property
    def preamble(self):
        return self.root / "rules" / "preamble.txt"

    @property
    def archive(self):
        return self.root / "archive"

    @property
    def history(self):
        return self.root / "history"

    @property
    def work(self):
        return self.root / "work"

    @property
    def log_dir(self):
        return self.root / "log"

    @property
    def audit(self):
        return self.root / "log" / "audit.jsonl"

    @property
    def pairs(self):
        return self.root / "pairs.json"

    # --- v1.80 storage layers -------------------------------------------
    # Cold layer (audit/): append-only, never read wholesale by the
    # pipeline. Warm layer (records/): typed per-character record stores
    # plus the key index the package seats query.

    @property
    def audit_store(self):
        return self.root / "audit"

    @property
    def audit_replans(self):
        return self.audit_store / "replans.json"

    @property
    def verify_state(self):
        """Verify watermark (v1.82): archive shas a full verify has seen."""
        return self.audit_store / "verify_state.json"

    @property
    def verify_baseline(self):
        """Known stock findings a full verify reports but does not block on."""
        return self.root / "verify_baseline.json"

    def audit_update_log(self, character_id):
        _check_id(character_id, "character")
        return self.audit_store / "update_log" / ("%s.jsonl" % character_id)

    @property
    def records_dir(self):
        return self.root / "records"

    @property
    def records_index(self):
        return self.records_dir / "index.json"

    def record_file(self, character_id):
        _check_id(character_id, "character")
        return self.records_dir / ("%s.jsonl" % character_id)

    @property
    def params_dir(self):
        return self.root / "params"

    def character(self, character_id):
        _check_id(character_id, "character")
        return self.characters / ("%s.json" % character_id)

    def params_state(self, character_id):
        _check_id(character_id, "character")
        return self.params_dir / ("%s.json" % character_id)

    @property
    def params_pairs(self):
        return self.params_dir / "pairs.json"

    @property
    def settlement_dir(self):
        return self.params_dir / "settlement"

    @property
    def settlement_facts(self):
        return self.settlement_dir / "facts.json"

    @property
    def settlement_threats(self):
        return self.settlement_dir / "threats.json"

    def work_facts(self, segment_id):
        _check_id(segment_id, "segment")
        return self.work_dir(segment_id) / "facts.json"

    def work_stimulus(self, segment_id):
        _check_id(segment_id, "segment")
        return self.work_dir(segment_id) / "stimulus.json"

    def work_compute(self, segment_id):
        _check_id(segment_id, "segment")
        return self.work_dir(segment_id) / "compute.json"

    def archive_segment(self, segment_id):
        _check_id(segment_id, "segment")
        return self.archive / ("segment_%s.json" % segment_id)

    def work_dir(self, segment_id):
        _check_id(segment_id, "segment")
        return self.work / segment_id

    def work_basis(self, segment_id):
        return self.work_dir(segment_id) / "basis.json"

    def work_pipeline(self, segment_id):
        return self.work_dir(segment_id) / "pipeline.json"

    def beats(self, segment_id):
        return self.work_dir(segment_id) / "beats.json"

    def beats_currents(self, segment_id):
        return self.work_dir(segment_id) / "beats_currents.json"

    def compartments(self, segment_id):
        return self.work_dir(segment_id) / "compartments"

    def compartment(self, segment_id, character_id):
        _check_id(character_id, "character")
        return self.compartments(segment_id) / ("%s.json" % character_id)

    @property
    def protagonist_compartments(self):
        """Persistent cockpits. Not the per-segment derivation ledgers."""
        return self.root / "compartments"

    def protagonist_compartment(self, character_id):
        _check_id(character_id, "character")
        return self.protagonist_compartments / ("%s.json" % character_id)

    def packages(self, segment_id):
        return self.work_dir(segment_id) / "packages"

    def package(self, segment_id, character_id, grain_no):
        _check_id(character_id, "character")
        return self.packages(segment_id) / ("%s__g%s.json" % (character_id, grain_no))

    def package_ref(self, segment_id, character_id, grain_no):
        """Validation-side pushed-refs trace for one package.

        Kept outside packages/ so the derivation pack itself
        carries no gate trace (pack extraction); the freeze gate
        reads it from here.
        """
        _check_id(character_id, "character")
        return (
            self.work_dir(segment_id)
            / "package_refs"
            / ("%s__g%s.json" % (character_id, grain_no))
        )

    def direction_inputs(self, segment_id):
        return self.work_dir(segment_id) / "direction_inputs.json"

    def rel(self, path):
        path = Path(path)
        try:
            return relpath(path.relative_to(self.root))
        except ValueError:
            return relpath(path)


def _check_id(value, kind):
    if value is None:
        raise EngineError("invalid_id", "empty %s id" % kind)
    text = str(value)
    if text == "" or text in (".", "..") or "/" in text or "\\" in text:
        raise EngineError("invalid_id", "invalid %s id" % kind)
    return text


class Transaction:
    """Stage writes/deletes, then commit via temp files + rename."""

    def __init__(self, datadir):
        self.root = Path(datadir)
        self.paths = Paths(datadir)
        self._writes = {}
        self._deletes = []

    def write_json(self, rel, obj):
        rel = relpath(rel)
        self._writes[rel] = encode_json(obj)
        if rel in self._deletes:
            self._deletes.remove(rel)

    def write_text(self, rel, text):
        rel = relpath(rel)
        if isinstance(text, str):
            text = text.encode("utf-8")
        self._writes[rel] = text
        if rel in self._deletes:
            self._deletes.remove(rel)

    def write_bytes(self, rel, data):
        rel = relpath(rel)
        self._writes[rel] = data
        if rel in self._deletes:
            self._deletes.remove(rel)

    def delete(self, rel):
        rel = relpath(rel)
        self._writes.pop(rel, None)
        if rel not in self._deletes:
            self._deletes.append(rel)

    def mkdir(self, rel):
        """Ensure a directory exists at commit time by writing a placeholder skip.

        Directories are created as parents of written files; this helper
        creates an empty directory explicitly.
        """
        rel = relpath(rel)
        self._writes.setdefault(rel + "/.keep", b"")

    def commit(self):
        staged = []
        hashes = {}
        try:
            for rel, data in self._writes.items():
                dest = self.root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".tmp")
                tmp.write_bytes(data)
                staged.append((tmp, dest, rel, data))
            for tmp, dest, rel, data in staged:
                tmp.replace(dest)
                if dest.name == ".keep" and data == b"":
                    try:
                        dest.unlink()
                    except OSError:
                        pass
                    continue
                hashes[rel] = sha256_bytes(data)
            for rel in self._deletes:
                target = self.root / rel
                if target.is_file() or target.is_symlink():
                    target.unlink()
                elif target.is_dir():
                    _rmtree(target)
        except Exception:
            for tmp, dest, rel, data in staged:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
            raise
        return hashes


def _rmtree(path):
    path = Path(path)
    if not path.exists():
        return
    for child in path.iterdir():
        if child.is_dir() and not child.is_symlink():
            _rmtree(child)
        else:
            child.unlink()
    path.rmdir()


def append_audit(datadir, command, arguments, result, hashes=None, data=None):
    """Append one JSONL record. Best-effort; never raises EngineError."""
    root = Path(datadir)
    log_dir = root / "log"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "timestamp": now_iso(),
            "command": command,
            "arguments": arguments,
            "result": result,
            "hashes": hashes or {},
        }
        if data is not None:
            rec["data"] = data
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with (log_dir / "audit.jsonl").open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
    except OSError:
        pass
