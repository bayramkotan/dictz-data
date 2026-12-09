# dictz-data

The Wiktionary dictionaries of the [dictz](https://dictz.net) catalog, by Kotan Tech.

Every Wiktionary edition on [kaikki.org](https://kaikki.org/) (wiktextract) —
English, German, French, Spanish, Russian, Turkish, Polish, Dutch, Chinese,
Greek, Italian, Portuguese, Japanese, Korean, Kurdish, Thai, Czech,
Vietnamese, Malay, Indonesian and Simple English — becomes StarDict
dictionaries: the edition's own language (English–English, Turkish–Turkish, …)
and every language it explains (Arabic–English, English–Turkish, …). An
article has the part of speech, the **IPA**, the **pronunciations** (links to
Wikimedia Commons, played by dictz), the senses with an example, the forms
and a short etymology.

Next to them (`scripts/sources.py`): **Open English WordNet**, **GCIDE**
(Webster 1913 and later), **JMdict** (Japanese–English), **CC-CEDICT**
(Chinese–English) and **OpenThesaurus** (German synonyms), and the big merged
dictionaries **dictz English** (Wiktionary + WordNet), **dictz
Japanese–English** (JMdict + Wiktionary) and **dictz Chinese–English**
(CC-CEDICT + Wiktionary), every source in its own block.

- Built by GitHub Actions (`.github/workflows/build.yml`) when a `v*` tag is
  pushed, with `scripts/wiktionary_build.py` of dictz.
- Each edition's zips are in the prerelease `<tag>-<edition>`; their list is
  `catalog.json` in the release `catalog`, which dictz's built-in source
  *dictz-data* includes. Install them in dictz from *Dictionaries → Catalog*.

## Licence

Each dictionary names its licence in the catalog and its `.ifo`: Wiktionary,
JMdict, CC-CEDICT and the merged ones CC BY-SA 4.0; Open English WordNet
CC BY 4.0; GCIDE GPL-3.0-or-later; OpenThesaurus LGPL-2.1-or-later (these
two are not merged with the others). The Wiktionary dictionaries are Wiktionary's text: **CC BY-SA 4.0 / GFDL**, Wiktionary
contributors; the data extraction is kaikki.org's (wiktextract). Each
dictionary names its licence and source in the catalog and in its `.ifo`.
The pronunciations stay on Wikimedia Commons under their own licences.
