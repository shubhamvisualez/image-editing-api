"""One-time: make recap_assets/PlayfairDisplay-Bold-Lining.ttf and its .kern.json.

    python scripts/build_recap_font.py <PlayfairDisplay-Bold.ttf> <output.ttf>

Pillow can only switch on lining numerals ("lnum") and GPOS kerning when it has
libraqm, which many servers lack. This writes the numerals into the font and the
kerning pairs (1/1000 em) into a JSON file, so recap numbers look the same everywhere. Needs: pip install fonttools
"""
import json
import os
import sys

from fontTools.ttLib import TTFont

CHARS = [chr(c) for c in range(0x20, 0x7F)] + ["×", "·", "₹"]


def pair_lookups(font):
    gpos = font["GPOS"].table
    indexes = sorted({i for f in gpos.FeatureList.FeatureRecord if f.FeatureTag == "kern"
                      for i in f.Feature.LookupListIndex})
    for index in indexes:
        tables = [getattr(t, "ExtSubTable", t) for t in gpos.LookupList.Lookup[index].SubTable]
        yield [t for t in tables if t.LookupType == 2]


def pair_value(tables, left, right):
    """Kerning from the first subtable that covers the pair, as shapers do."""
    for table in tables:
        if left not in table.Coverage.glyphs:
            continue
        if table.Format == 1:
            for rec in table.PairSet[table.Coverage.glyphs.index(left)].PairValueRecord:
                if rec.SecondGlyph == right:
                    return getattr(rec.Value1, "XAdvance", 0) or 0
        else:
            first = table.ClassDef1.classDefs.get(left, 0)
            second = table.ClassDef2.classDefs.get(right, 0)
            value = table.Class1Record[first].Class2Record[second].Value1
            return getattr(value, "XAdvance", 0) or 0
    return 0


def main(source, dest):
    font = TTFont(source)
    gsub = font["GSUB"].table
    lining = {}
    for feature in gsub.FeatureList.FeatureRecord:
        if feature.FeatureTag == "lnum":
            for index in feature.Feature.LookupListIndex:
                for table in gsub.LookupList.Lookup[index].SubTable:
                    lining.update(getattr(table, "ExtSubTable", table).mapping)
    if not lining:
        raise SystemExit("This font has no lnum feature.")
    for table in font["cmap"].tables:
        for code, glyph in list(table.cmap.items()):
            table.cmap[code] = lining.get(glyph, glyph)

    font.save(dest)

    cmap = font.getBestCmap()
    chars = [c for c in CHARS if ord(c) in cmap]
    lookups = list(pair_lookups(font))
    scale = 1000 / font["head"].unitsPerEm
    pairs = {}
    for left in chars:
        for right in chars:
            value = sum(pair_value(t, cmap[ord(left)], cmap[ord(right)]) for t in lookups)
            if value:
                pairs[left + right] = round(value * scale, 1)
    with open(os.path.splitext(dest)[0] + ".kern.json", "w", encoding="utf-8") as handle:
        json.dump(pairs, handle, ensure_ascii=False, separators=(",", ":"))
    print(f"{dest}: {len(lining)} lining glyphs, {len(pairs)} kerning pairs")


if __name__ == "__main__":
    main(*sys.argv[1:3])
