"""Conservative repair of AVRCP titles from reposts, independent of the app."""
from functools import lru_cache
import re
import unicodedata

SEP=re.compile(r"\s+(?:-|−|‒|―|\|)\s+|\s*[–—]\s*|(?<=\S)-\s+")
VERSION=re.compile(r"^(?:(?:\d{4}|\d{2}nd)\s+)?(?:remaster(?:ed)?|radio|original|explicit|instrumental|acoustic|version|live|remix|sped\s*up|slowed|nightcore|feat|ft|part|pt|mix|club|bonus|mono|stereo|extended|deluxe|edit|prod|ремикс|версия|часть|ускор|замедл)\b",re.I)
LABEL=re.compile(r"\s*[(\[](?:official(?: music)? video|official audio|official visualizer|audio|lyrics?|music video|премьера клипа|официальный клип)[])]\s*$",re.I)
GENERIC={"soundcloud","unknown","unknown artist","неизвестный исполнитель","неизвестно","various artists","track","music","new","premiere","премьера"}
CREDITS=re.compile(r"[,;&/]|\s+(?:feat\.?|ft\.?|и|x|with)\s+",re.I)


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKC",s.casefold()).replace("ё","е") if c.isalnum())


@lru_cache(maxsize=64)
def repair(title,artist,album):
    title,artist,album=(" ".join((s or "").split()) for s in (title,artist,album))
    split=SEP.split(title,maxsplit=1)
    if len(split)!=2:
        return title,artist,album
    left,right=split[0].strip(),split[1].strip()
    if (not left or len(left)>85 or not right or not fold(left) or not fold(right)
            or left.casefold() in GENERIC or left.isdecimal() or VERSION.match(right.strip("([ "))
            or "://" in title or left.startswith(("#","("))):
        return title,artist,album
    named={fold(a) for a in [artist,*CREDITS.split(artist)] if fold(a)}
    if fold(right) in named and fold(left) not in named:
        return left,artist,album
    credited=bool(named.intersection(fold(a) for a in [left,*CREDITS.split(left)]))
    # A full album and distinct artist are strong evidence of a correctly
    # tagged release. Bluetooth does not reliably identify the source app.
    reliable=album and album.casefold() not in GENERIC and fold(album) not in (fold(title),fold(artist))
    if not credited and reliable and artist and artist.casefold() not in GENERIC:
        return title,artist,album
    cleaned=LABEL.sub("",right).strip()
    if not cleaned:
        return title,artist,album
    if credited and len(CREDITS.split(artist))>=len(CREDITS.split(left)):
        left=artist
    if fold(album) in (fold(title),fold(artist)) or album.casefold() in GENERIC:
        album=""
    return cleaned,left,album


def correct(d):
    if not d:
        return d
    title,artist,album=repair(*(d.get(k) or "" for k in ("title","artist","album")))
    if (title,artist,album)==(d.get("title"),d.get("artist"),d.get("album")):
        return d
    return dict(d,title=title,artist=artist,album=album,repaired=True)
