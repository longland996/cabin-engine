"""Cabin self-knowledge injection.

Extracts facts the protagonist necessarily knows from their own
archive (profile/relations) plus identity lines of configured
household/relation members: no parameters, no director
information, no other archive detail. Archive changes flow
through automatically.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from engine import config as config_mod

# Family/relation ids come from config.family / config.relation_keys:
# household members whose basic identity lines the protagonist
# necessarily knows. Only identity lines are read, nothing else.


def _profile_text(doc):
    profile = (doc or {}).get("profile") or {}
    if isinstance(profile, dict):
        return str(profile.get("profile_text") or "")
    return str(profile or "")


def _lines_with(text, *needles):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and any(n in line for n in needles):
            out.append(line)
    return out


def _identity_line(text, trim=False):
    """First line carrying an age (e.g. e.g. 'age 18, ...').

    trim=True keeps only up to the age for family members -- basic
    identity the protagonist knows, not body/archive detail.
    """
    for line in text.splitlines():
        line = line.strip()
        m = re.search(r"\d+\s*(?:years old|y\.o\.)", line)
        if m:
            return line[:m.end()] if trim else line
    return None


def _keyword_line(text, keywords):
    for line in text.splitlines():
        line = line.strip()
        if line and any(str(k).lower() in line.lower() for k in keywords):
            return line
    return None


def build_self_knowledge(root, protagonist=None):
    """Extract self_knowledge from the protagonist's archive under root."""
    root = Path(root)
    config = config_mod.load_config(root)
    if protagonist is None:
        protagonist = config_mod.protagonist_id(root)
    chars = root / "characters"
    doc = json.loads((chars / ("%s.json" % protagonist)).read_text(
        encoding="utf-8"))
    text = _profile_text(doc)
    relations = doc.get("relations") or {}

    self_facts = []
    ident = _identity_line(text)
    if ident:
        self_facts.append(ident)
    # Role and household lines from the protagonist profile.
    self_facts.extend(_lines_with(text, "current role", "family:"))

    family = {}
    for cid in config.get("family") or []:
        entry = {}
        if relations.get(cid):
            entry["relation"] = relations[cid]
        path = chars / ("%s.json" % cid)
        if path.exists():
            ftext = _profile_text(json.loads(path.read_text(
                encoding="utf-8")))
            fident = _identity_line(ftext, trim=True)
            if fident:
                entry["identity"] = fident
            line = _keyword_line(ftext, config.get("identity_line_keywords") or [])
            if line:
                entry["identity_line"] = line
        if entry:
            family[cid] = entry

    rel = {k: relations[k] for k in config.get("relation_keys") or []
           if relations.get(k)}
    return {
        "source": "characters/%s.json profile/relations + family "
                  "identity lines" % protagonist,
        "self": self_facts,
        "family": family,
        "relations": rel,
    }
