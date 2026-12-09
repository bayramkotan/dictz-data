#!/usr/bin/env python3
"""More free dictionaries for the dictz catalog, and the big merged ones.

    python scripts/sources.py extra --out OUT --base-url URL
        Open English WordNet, GCIDE (Webster 1913 + later additions), JMdict
        (Japanese–English), CC-CEDICT (Chinese–English) and OpenThesaurus
        (German synonyms), each as its own StarDict dictionary.

    python scripts/sources.py merge --out OUT --base-url URL ZIP ...
        One big dictionary per language from the zips given (Wiktionary +
        the ones above): "dictz English" = Wiktionary English + WordNet,
        "dictz Japanese–English" = Wiktionary + JMdict, "dictz Chinese–English"
        = Wiktionary + CC-CEDICT. Every source keeps its own block (``dz-src``
        header) in an article. GCIDE (GPL) and OpenThesaurus (LGPL) are not
        merged: their licences do not combine with CC BY-SA.

Both write zips (``.ifo`` + ``.idx`` + dictzip ``.dict.dz``) and
``catalog-<name>.json`` rows like ``scripts/wiktionary_build.py`` of dictz
(checked out at ``dictz/``, whose dictzip writer and language names are used).
A source that cannot be downloaded or read is left out with a warning; the
rest is still built.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import io
import json
import re
import struct
import sys
import tarfile
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dictz"))
from dictz.parsers.dictdata import DictData, write_dictzip  # noqa: E402

UA = {"User-Agent": "dictz-data builder (+https://dictz.net)"}
NOW = datetime.now(timezone.utc)

URLS = {
    "oewn": ["https://en-word.net/downloads/english-wordnet-2025.xml.gz",
             "https://en-word.net/downloads/english-wordnet-2024.xml.gz"],
    "gcide": ["https://ftp.gnu.org/gnu/gcide/gcide-0.54.tar.gz",
              "https://ftp.gnu.org/gnu/gcide/gcide-0.53.tar.gz"],
    "jmdict": ["http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
               "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz"],
    "cedict": ["https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"],
    "openthesaurus": ["https://www.openthesaurus.de/export/OpenThesaurus-Textversion.zip"],
}


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def fetch(key: str) -> bytes:
    """The first of the source's addresses that answers."""
    err = None
    for url in URLS[key]:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:  # noqa: S310
                data = r.read()
            print(f"{key}: {url} ({len(data) / 1e6:.1f} MB)", flush=True)
            return data
        except Exception as e:  # noqa: BLE001
            err = e
            print(f"{key}: {url}: {e}", flush=True)
    raise RuntimeError(f"{key}: no address answered ({err})")


# ---------------------------------------------------------------- writing
def write_dict(out: Path, base: str, book: str, desc: str, arts: dict[str, list[str]],
               meta: dict, base_url: str) -> dict:
    """A zip of ``base`` in ``out`` and its catalog row."""
    words = sorted(arts, key=lambda w: (w.encode().lower(), w.encode()))
    body, idx = bytearray(), bytearray()
    for w in words:
        a = "<hr>".join(arts[w]).encode()
        idx += w.encode() + b"\x00" + struct.pack(">II", len(body), len(a))
        body += a
    folder = out / "build" / base
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{base}.idx").write_bytes(idx)
    data = bytes(body)
    chunk = max(58315, -(-len(data) // 32000))
    try:
        if chunk > 64000:
            raise ValueError
        write_dictzip(data, folder / f"{base}.dict.dz", chunk_len=chunk)
    except ValueError:
        (folder / f"{base}.dict").write_bytes(data)
    ifo = ["StarDict's dict ifo file", "version=3.0.0", f"bookname={book}", f"wordcount={len(words)}",
           f"idxfilesize={len(idx)}", "sametypesequence=h", f"author={meta['author']}",
           f"website={meta['homepage']}", f"description={desc}", f"date={NOW:%Y.%m.%d}"]
    (folder / f"{base}.ifo").write_text("\n".join(ifo) + "\n", encoding="utf-8")
    zpath = out / f"{base}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for fp in sorted(folder.iterdir()):
            z.write(fp, f"{base}/{fp.name}",
                    compress_type=zipfile.ZIP_STORED if fp.suffix == ".dz" else zipfile.ZIP_DEFLATED)
            fp.unlink()
    folder.rmdir()
    h = hashlib.sha256(zpath.read_bytes()).hexdigest()
    print(f"{base}: {len(words):,} words, {zpath.stat().st_size / 1e6:.1f} MB", flush=True)
    return {
        "id": base, "name": book, "description": desc,
        "source_lang": meta["src"], "target_lang": [meta["dst"]],
        "kind": "monolingual" if meta["src"] == meta["dst"] else "bilingual",
        "format": "stardict", "headwords": len(words),
        "version": NOW.strftime("%Y.%m"), "date": NOW.strftime("%Y-%m-%d"),
        "license": meta["license"], "license_url": meta.get("license_url", ""),
        "author": meta["author"], "homepage": meta["homepage"], "tags": meta.get("tags", []),
        "sample": ", ".join(sorted(arts, key=lambda w: (len(w), w))[:6]),
        "files": [{"url": base_url + zpath.name, "size": zpath.stat().st_size, "sha256": h, "archive": "zip"}],
    }


# ---------------------------------------------------------------- sources
def oewn() -> dict[str, list[str]]:
    """Open English WordNet (WN-LMF XML): per lemma and part of speech the
    definitions, an example and the synonyms."""
    root = ET.fromstring(gzip.decompress(fetch("oewn")))
    synsets = {}
    for s in root.iter("Synset"):
        d = s.find("Definition")
        ex = s.find("Example")
        synsets[s.get("id")] = (d.text if d is not None else "", ex.text if ex is not None else "", [])
    entries = []
    for le in root.iter("LexicalEntry"):
        lem = le.find("Lemma")
        if lem is None:
            continue
        w, pos = lem.get("writtenForm") or "", lem.get("partOfSpeech") or ""
        ss = [sn.get("synset") for sn in le.iter("Sense")]
        for sid in ss:
            if sid in synsets:
                synsets[sid][2].append(w)
        entries.append((w, pos, ss))
    names = {"n": "noun", "v": "verb", "a": "adjective", "s": "adjective", "r": "adverb", "c": "conjunction",
             "p": "adposition", "x": "other", "u": "other"}
    arts: dict[str, list[str]] = {}
    for w, pos, ss in entries:
        items = []
        for sid in ss[:15]:
            d, ex, lemmas = synsets.get(sid, ("", "", []))
            if not d:
                continue
            li = esc(d)
            if ex:
                li += f'<div class="dz-ex"><i>{esc(ex.strip(chr(34)))}</i></div>'
            syn = [x for x in dict.fromkeys(lemmas) if x != w][:6]
            if syn:
                li += '<div class="dz-forms"><small>' + ", ".join(
                    f'<a href="bword://{html.escape(x, quote=True)}">{esc(x)}</a>' for x in syn) + "</small></div>"
            items.append(f"<li>{li}</li>")
        if items:
            arts.setdefault(w, []).append(
                f'<div class="dz-head"><i class="dz-pos">{names.get(pos, pos)}</i></div>'
                f'<ol class="dz-senses">{"".join(items)}</ol>')
    return arts


_GC_MARK = {"acute": "́", "grave": "̀", "circ": "̂", "uml": "̈", "cced": "̧",
            "tilde": "̃", "mac": "̄", "ring": "̊", "breve": "̆", "dot": "̇",
            "cedil": "̧", "caron": "̌"}
_GC_ENT = {"ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "eth": "ð", "thorn": "þ", "frac12": "½",
           "frac14": "¼", "frac34": "¾", "deg": "°", "sect": "§", "pound": "£", "cent": "¢", "?": "",
           "sec": "″", "min": "′", "hand": "☞", "ndash": "–", "mdash": "—", "lsquo": "‘", "rsquo": "’",
           "ldquo": "“", "rdquo": "”", "eacute": "é", "egrave": "è", "aacute": "á", "agrave": "à",
           "ocirc": "ô", "uuml": "ü", "ouml": "ö", "auml": "ä", "ccedil": "ç", "ntilde": "ñ", "pause": "‖",
           "asl": "", "br": "", "lt": "&lt;", "gt": "&gt;", "amp": "&amp;", "middot": "·", "prime": "′"}
_GC_TAGS = {"hw": ('<b class="dz-hw">', "</b>"), "pos": ('<i class="dz-pos">', "</i>"),
            "sn": ('<b class="dz-num">', "</b>"), "def": ("", ""), "ex": ("<i>", "</i>"),
            "as": ('<span class="dz-ex"><i>', "</i></span>"), "qex": ("<i>", "</i>"), "q": ("<i>", "</i>"),
            "ety": ('<span class="dz-ety"><small>', "</small></span>"), "pr": ('<span class="dz-pron">', "</span>"),
            "mark": ('<small class="dz-tag">', "</small>"), "syn": ('<span class="dz-forms"><small>', "</small></span>"),
            "it": ("<i>", "</i>"), "b": ("<b>", "</b>"), "plw": ("<b>", "</b>"), "conjf": ("<b>", "</b>"),
            "col": ("<b>", "</b>"), "cd": ("", ""), "fld": ('<small class="dz-tag">', "</small>")}


def _gc_entity(m: re.Match) -> str:
    name = m.group(1)
    if name in _GC_ENT:
        return _GC_ENT[name]
    for k, mark in _GC_MARK.items():
        if name.endswith(k) and 1 <= len(name) - len(k) <= 2:
            return unicodedata.normalize("NFC", name[: len(name) - len(k)][:1] + mark)
    return ""


def gcide() -> dict[str, list[str]]:
    """GCIDE (``CIDE.A`` … ``CIDE.Z``): one ``<p>`` per entry or sense;
    ``<ent>`` names the headword, a ``<p>`` without one continues the last."""
    tar = tarfile.open(fileobj=io.BytesIO(fetch("gcide")))
    arts: dict[str, list[str]] = {}
    ent_re, tag_re = re.compile(r"<ent>(.*?)</ent>"), re.compile(r"</?([a-zA-Z]+)[^>]*>")
    for m in tar.getmembers():
        name = Path(m.name).name
        if not re.fullmatch(r"CIDE\.[A-Z]", name):
            continue
        text = tar.extractfile(m).read().decode("latin-1")
        text = re.sub(r"<([a-zA-Z?]+[0-9]*)/", _gc_entity, text)  # <ae/ → æ
        text = re.sub(r"<--.*?-->", "", text, flags=re.S)
        last: list[str] = []
        for para in text.split("<p>"):
            words = [re.sub(r"<[^>]+>", "", w).strip() for w in ent_re.findall(para)]
            body = ent_re.sub("", para).replace("<br/", " ").replace("</p>", "")
            body = re.sub(r"<source>.*?</source>", "", body, flags=re.S)

            def tag(t: re.Match) -> str:
                k = t.group(1).lower()
                if k not in _GC_TAGS:
                    return ""
                return _GC_TAGS[k][1] if t.group(0).startswith("</") else _GC_TAGS[k][0]

            body = re.sub(r"\s+", " ", tag_re.sub(tag, body)).strip()
            body = re.sub(r'(<b class="dz-hw">)(.*?)(</b>)',
                          lambda h: h.group(1) + re.sub(r'[*"`]', "", h.group(2)) + h.group(3), body)
            if not body:
                continue
            if words:
                last = []
                for w in dict.fromkeys(words):
                    if w:
                        arts.setdefault(w, [])
                        last.append(w)
                for w in last:
                    arts[w].append(f"<div>{body}</div>")
            else:
                for w in last:
                    if len(arts[w]) < 40:
                        arts[w].append(f"<div>{body}</div>")
    return {w: ["".join(v)] for w, v in arts.items() if v}


_TONES = {"a": "āáǎàa", "e": "ēéěèe", "i": "īíǐìi", "o": "ōóǒòo", "u": "ūúǔùu", "ü": "ǖǘǚǜü"}


def pinyin(s: str) -> str:
    """CC-CEDICT's ``zhong1 guo2`` → ``zhōng guó``."""
    out = []
    for syl in s.split():
        m = re.fullmatch(r"([a-zA-Zü:]+)([1-5])", syl.replace("u:", "ü"))
        if not m:
            out.append(syl.replace("u:", "ü"))
            continue
        base, tone = m.group(1), int(m.group(2)) - 1
        low = base.lower()
        if "a" in low or "e" in low:
            v = "a" if "a" in low else "e"
        elif "ou" in low:
            v = "o"
        else:
            vs = [c for c in low if c in _TONES]
            v = vs[-1] if vs else ""
        if v:
            i = low.index(v) if v in "ae" or v == "o" and "ou" in low else low.rindex(v)
            ch = _TONES[v][tone]
            base = base[:i] + (ch.upper() if base[i].isupper() else ch) + base[i + 1:]
        out.append(base)
    return " ".join(out)


def cedict() -> dict[str, list[str]]:
    """CC-CEDICT: ``traditional simplified [pin1 yin1] /gloss/gloss/``."""
    arts: dict[str, list[str]] = {}
    line_re = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/\s*$")
    for line in gzip.decompress(fetch("cedict")).decode("utf-8").splitlines():
        m = line_re.match(line)
        if not m:
            continue
        trad, simp, py, gl = m.groups()
        items = "".join(f"<li>{esc(g)}</li>" for g in gl.split("/") if g)
        head = f'<div class="dz-head"><b>{esc(simp)}</b>'
        if trad != simp:
            head += f' <small class="dz-tag">{esc(trad)}</small>'
        head += f' <span class="dz-ipa">{esc(pinyin(py))}</span></div>'
        a = f'{head}<ol class="dz-senses">{items}</ol>'
        for w in dict.fromkeys([simp, trad]):
            arts.setdefault(w, []).append(a)
    return arts


def jmdict() -> dict[str, list[str]]:
    """JMdict (English glosses): kanji and kana forms → reading, parts of
    speech and senses. Its DTD entities (``&n;``) are kept as their text."""
    raw = gzip.decompress(fetch("jmdict"))
    root = ET.fromstring(raw)
    arts: dict[str, list[str]] = {}
    for e in root.iter("entry"):
        kebs = [k.text for k in e.iter("keb") if k.text]
        rebs = [r.text for r in e.iter("reb") if r.text]
        items, last_pos = [], ""
        for s in e.iter("sense"):
            pos = "; ".join(p.text or "" for p in s.findall("pos"))
            gl = "; ".join(g.text or "" for g in s.findall("gloss"))
            if not gl:
                continue
            li = ""
            if pos and pos != last_pos:
                li += f'<i class="dz-pos">{esc(pos)}</i> '
                last_pos = pos
            misc = ", ".join(m.text or "" for m in s.findall("misc"))
            if misc:
                li += f'<small class="dz-tag">{esc(misc)}</small> '
            items.append(f"<li>{li}{esc(gl)}</li>")
        if not items or not (kebs or rebs):
            continue
        head = '<div class="dz-head">'
        if kebs:
            head += f"<b>{esc('・'.join(kebs[:3]))}</b> "
        head += f'<span class="dz-ipa">{esc("・".join(rebs[:3]))}</span></div>'
        a = f'{head}<ol class="dz-senses">{"".join(items[:15])}</ol>'
        for w in dict.fromkeys(kebs + rebs):
            arts.setdefault(w, []).append(a)
    return arts


def openthesaurus() -> dict[str, list[str]]:
    """OpenThesaurus (text version): one synonym set per line, ``;`` between."""
    z = zipfile.ZipFile(io.BytesIO(fetch("openthesaurus")))
    name = next(n for n in z.namelist() if n.endswith(".txt"))
    sets: dict[str, list[list[str]]] = {}
    for line in z.read(name).decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        words = [w.strip() for w in line.split(";") if w.strip()]
        for w in words:
            key = re.sub(r"\s*\(.*?\)\s*", " ", w).strip()
            if key:
                sets.setdefault(key, []).append([x for x in words if x != w])
    arts = {}
    for w, groups in sets.items():
        items = "".join(
            "<li>" + ", ".join(f'<a href="bword://{html.escape(re.sub(r"[(].*?[)]", "", x).strip(), quote=True)}">'
                               f"{esc(x)}</a>" for x in g[:12]) + "</li>" for g in groups[:12] if g)
        if items:
            arts[w] = [f'<div class="dz-head"><i class="dz-pos">Synonyme</i></div><ol class="dz-senses">{items}</ol>']
    return arts


EXTRA = {
    "oewn": (oewn, "wordnet-en-en", "Open English WordNet", "en", "en",
             "English words with definitions, examples and synonyms (Open English WordNet).",
             {"license": "CC-BY-4.0", "license_url": "https://creativecommons.org/licenses/by/4.0/",
              "author": "Open English WordNet contributors", "homepage": "https://en-word.net/", "tags": ["wordnet"]}),
    "gcide": (gcide, "gcide-en-en", "GCIDE (Webster 1913 and later)", "en", "en",
              "The Collaborative International Dictionary of English: Webster's 1913 with later additions.",
              {"license": "GPL-3.0-or-later", "license_url": "https://www.gnu.org/licenses/gpl-3.0.html",
               "author": "GNU CIDE contributors", "homepage": "https://gcide.gnu.org.ua/", "tags": ["webster"]}),
    "jmdict": (jmdict, "jmdict-ja-en", "JMdict Japanese–English", "ja", "en",
               "Japanese words (kanji and kana) with readings and English senses (JMdict, EDRDG).",
               {"license": "CC-BY-SA-4.0", "license_url": "https://www.edrdg.org/edrdg/license.html",
                "author": "Electronic Dictionary Research and Development Group",
                "homepage": "https://www.edrdg.org/jmdict/j_jmdict.html", "tags": ["jmdict"]}),
    "cedict": (cedict, "cedict-zh-en", "CC-CEDICT Chinese–English", "zh", "en",
               "Chinese words (simplified and traditional) with pinyin and English senses (CC-CEDICT).",
               {"license": "CC-BY-SA-4.0", "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "author": "CC-CEDICT contributors (MDBG)", "homepage": "https://cc-cedict.org/", "tags": ["cedict"]}),
    "openthesaurus": (openthesaurus, "openthesaurus-de-de", "OpenThesaurus Deutsch", "de", "de",
                      "German synonyms (OpenThesaurus).",
                      {"license": "LGPL-2.1-or-later", "license_url": "https://www.gnu.org/licenses/lgpl-2.1.html",
                       "author": "OpenThesaurus contributors", "homepage": "https://www.openthesaurus.de/",
                       "tags": ["thesaurus"]}),
}

# merged: id, name, (src, dst), [(zip base, label)] — only sources whose
# licences combine (CC BY-SA 4.0 with CC BY-SA / CC BY); GCIDE (GPL) and
# OpenThesaurus (LGPL) stay dictionaries of their own.
MERGED = [
    ("dictz-en-en", "dictz English", ("en", "en"),
     [("wiktionary-en-en", "Wiktionary"), ("wordnet-en-en", "WordNet")]),
    ("dictz-ja-en", "dictz Japanese–English", ("ja", "en"),
     [("jmdict-ja-en", "JMdict"), ("wiktionary-ja-en", "Wiktionary")]),
    ("dictz-zh-en", "dictz Chinese–English", ("zh", "en"),
     [("cedict-zh-en", "CC-CEDICT"), ("wiktionary-zh-en", "Wiktionary")]),
]


def read_zip(path: Path) -> dict[str, list[str]]:
    """Every article of a StarDict zip (``sametypesequence=h``)."""
    tmp = path.with_suffix("")
    with zipfile.ZipFile(path) as z:
        z.extractall(tmp)
    ifo = next(tmp.rglob("*.ifo"))
    base = ifo.with_suffix("")
    data = DictData(Path(f"{base}.dict"), Path(f"{base}.dict.dz"))
    idx = Path(f"{base}.idx").read_bytes()
    arts: dict[str, list[str]] = {}
    i = 0
    while i < len(idx):
        j = idx.index(b"\x00", i)
        w = idx[i:j].decode("utf-8", "replace")
        off, size = struct.unpack(">II", idx[j + 1:j + 9])
        arts.setdefault(w, []).append(data.read(off, size).decode("utf-8", "replace"))
        i = j + 9
    data.close()
    for f in sorted(tmp.rglob("*"), reverse=True):
        f.unlink() if f.is_file() else f.rmdir()
    tmp.rmdir()
    return arts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=["extra", "merge"])
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--only", default="", help="extra: a comma list of sources (tests)")
    ap.add_argument("zips", nargs="*", type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rows = []
    if a.what == "extra":
        for key, (fn, base, book, src, dst, desc, meta) in EXTRA.items():
            if a.only and key not in a.only.split(","):
                continue
            try:
                arts = fn()
                rows.append(write_dict(a.out, base, book, desc + f" Licence: {meta['license']}.", arts,
                                       {**meta, "src": src, "dst": dst}, a.base_url))
            except Exception as e:  # noqa: BLE001 — one source must not stop the others
                print(f"::warning::{key} left out: {e}", flush=True)
        (a.out / "catalog-extra.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        have = {p.stem: p for p in a.zips}
        cats = {}
        for p in Path(".").glob("parts/catalog-*.json"):
            for r in json.loads(p.read_text(encoding="utf-8")):
                cats[r["id"]] = r
        for mid, name, (src, dst), parts in MERGED:
            got = [(have[b], label, b) for b, label in parts if b in have]
            if len(got) < 2:
                print(f"::warning::{mid}: only {[g[2] for g in got]} — not merged", flush=True)
                continue
            merged: dict[str, list[str]] = {}
            for path, label, _b in got:
                for w, arts in read_zip(path).items():
                    block = f'<div class="dz-src">{esc(label)}</div>' + "<hr>".join(arts)
                    merged.setdefault(w, []).append(block)
            labels = " + ".join(g[1] for g in got)
            desc = (f"{name}: {labels} in one dictionary — every source in its own block, with IPA and "
                    "sounds where the source has them. Licence: CC BY-SA 4.0 (each source's terms apply).")
            meta = {"src": src, "dst": dst, "license": "CC-BY-SA-4.0",
                    "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                    "author": ", ".join(cats.get(b, {}).get("author", label) for _p, label, b in got),
                    "homepage": "https://dictz.net", "tags": ["dictz", "merged", "ipa", "audio"]}
            rows.append(write_dict(a.out, mid, f"{name} ({labels})", desc, merged, meta, a.base_url))
            del merged
        (a.out / "catalog-merged.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)} dictionaries", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
