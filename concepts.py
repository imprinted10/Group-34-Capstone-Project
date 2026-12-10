"""Light-weight 'key concepts': most frequent meaningful word pairs / words (no ML model needed)."""
import re
from collections import Counter

_STOP = set("""a about above after again all also an and any are as at be because been before being below between both but by
can could did do does doing down during each few for from further had has have having he her here hers him his how i if in into
is it its itself just me more most my no nor not of off on once only or other our out over own same she should so some such than
that the their them then there these they this those through to too under until up very was we were what when where which while
who whom why will with would you your page pages figure table et al using used use based via may might one two new however
within without among across per thus therefore also e.g i.e""".split())


_STOP |= set("""directly alongside requires require required standard allows allow allowed provides provide provided called often
typically usually generally various several many much given makes make made shows shown show include includes including different
similar particular specific general overall further additionally moreover furthermore whereas although though since while rather
instead either neither whether every another whose herein thereof need needs needed work works working able like likely
especially simply mainly mostly often sometimes always never already still even ever really quite fairly highly well often""".split())


_STOP |= set("sup sub br picture text start end".split())  # PDF markup leftovers


def _words(text):
    return re.findall(r"[A-Za-z][A-Za-z-]{2,}", text.lower())


def top_concepts(chunks, limit=8):
    pairs, singles = Counter(), Counter()
    for c in chunks:
        words = _words(c["text"])
        for w in words:
            if w not in _STOP and len(w) > 3:
                singles[w] += 1
        for x, y in zip(words, words[1:]):
            if x not in _STOP and y not in _STOP and len(x) > 2 and len(y) > 2:
                pairs[f"{x} {y}"] += 1
    out = [p for p, n in pairs.most_common(limit * 2) if n >= 2][:limit]
    used = " ".join(out)
    for w, _ in singles.most_common(limit * 3):
        if len(out) >= limit:
            break
        if w not in used:
            out.append(w)
    return [o[:1].upper() + o[1:] for o in out[:limit]]
