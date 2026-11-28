"""Shared presentation rules for UI titles; never rewrite stored record content."""
import json
import re
from pathlib import Path
RULES=json.loads((Path(__file__).resolve().parent.parent/'static/js/title_case_rules.json').read_text())
_MINOR=set(RULES['minorWords'])
_ACRONYMS={word.lower():word for word in RULES['acronyms']}

def title_case(value):
    text=str(value)
    if re.search(r'^\s*(?:https?://|mailto:|/)|\b[A-Z0-9]{2,4}(?:-[A-Z0-9]{2,4})+\b',text):return text
    matches=list(re.finditer(r"[^\W\d_][\w'’]*",text))
    index=0
    def replace(match):
        nonlocal index
        word=match.group();lower=word.lower();position=index;index+=1
        # Preserve identifiers, aircraft models and established mixed-case names.
        if any(char.isdigit() for char in word) or re.search(r'[a-z].*[A-Z]',word) or match.start()>0 and text[match.start()-1].isdigit():return word
        if lower in _ACRONYMS:return _ACRONYMS[lower]
        ui_words={'home','save','view','next','back','edit','show','help','user','role','type','date','name','time','full','solo','dual','sign','send','file','info','test','more','data','tail','maps','form','team','read','copy','open','new'}
        if re.fullmatch(r'[A-Z]{3,4}',word) and lower not in _MINOR and lower not in ui_words:return word
        if 0<position<len(matches)-1 and lower in _MINOR:return lower
        return word[0].upper()+word[1:].lower()
    return re.sub(r"[^\W\d_][\w'’]*",replace,text)
