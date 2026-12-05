"""Bounded plain text for the small display, never executable content."""
import re
import unicodedata


def display_text(value, limit=120):
    if not isinstance(value,str):return ''
    value=re.sub(r'https?://\S+','LINK',value[:4000],flags=re.I)
    value=re.sub(r'singularity(?:server)?','SS',value,flags=re.I)
    value=value.translate(str.maketrans({'’':"'",'‘':"'",'–':'-','—':'-','“':'','”':''}))
    value=unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode().upper()
    value=re.sub(r'[^A-Z0-9 :!/?+\-\.\']',' ',value)
    return ' '.join(value.split())[:limit].rstrip()
