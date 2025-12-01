import re
from .models import RegexPattern

def apply_regex(text):
    resultado = {}
    for reg in RegexPattern.objects.all():
        match = re.search(reg.padrao, text)
        resultado[reg.chave] = match.group(1).strip() if match else None
    return resultado
