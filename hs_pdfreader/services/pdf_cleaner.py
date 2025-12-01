# hs_pdfreader/services/pdf_cleaner.py
import re
import unicodedata
from typing import List, Tuple, Optional


def normalize_unicode(text: str) -> str:
    """Remove diacríticos estranhos e normaliza para NFC."""
    text = unicodedata.normalize("NFC", text)
    return text


def remove_non_printable(text: str) -> str:
    """Remove caracteres de controle não imprimíveis (exceto tab/newline)."""
    return re.sub(r"[^\x09\x0A\x0D\x20-\x7E\u00A0-\uFFFF]", " ", text)


def collapse_spaces(text: str) -> str:
    """Substitui múltiplos espaços por um único e limpa espaços em linhas."""
    # remove espaços no início/fim de cada linha e colapsa espaços dentro
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join([ln for ln in lines if ln])  # remove linhas vazias


def remove_repeated_separators(text: str) -> str:
    """Remove linhas de separadores (----- ----) que normalmente aparecem em PDFs."""
    return re.sub(r"(^[-=._\s]{3,}$\n?)", "", text, flags=re.MULTILINE)


def remove_header_footer_pattern(text: str, pattern: Optional[str] = None) -> str:
    """
    Remove cabeçalhos/rodapés simples que aparecem em TODAS as páginas.
    Se pattern for None, tenta detectar linhas repetidas (alto nível).
    """
    if not pattern:
        # detectar as 3 linhas mais repetidas e remover ocorrências frequentes
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            return text
        # contar frequências
        from collections import Counter
        freq = Counter(lines)
        common = [ln for ln, c in freq.items() if c >= 2 and len(ln) < 200]
        if not common:
            return text
        for ln in common:
            text = text.replace(ln + "\n", "")
        return text
    else:
        return re.sub(pattern, "", text, flags=re.MULTILINE)


def normalize_numbers(text: str, convert_comma_decimal: bool = True) -> str:
    """
    Normaliza formatos numéricos comuns:
    - Remove espaços em números (1 234 -> 1234)
    - Se convert_comma_decimal: converte '1.234,56' ou '1234,56' para '1234.56'
    Atenção: isso pode interferir em textos com idiomas diferentes; usar com cautela.
    """
    # remove espaços entre dígitos
    text = re.sub(r"(?<=\d)\s+(?=\d)", "", text)

    if convert_comma_decimal:
        # Caso milhares com ponto e decimal com vírgula: 1.234.567,89 -> 1234567.89
        text = re.sub(r"(?P<th>[\d\.]+),(?P<dec>\d{1,4})", lambda m: m.group("th").replace(".", "") + "." + m.group("dec"), text)
        # Caso sem pontos mas com vírgula decimal: 1234,56 -> 1234.56
        text = re.sub(r"(?<![\d\.])(?P<int>\d+),(?P<dec>\d{1,4})", lambda m: m.group("int") + "." + m.group("dec"), text)
    return text


def clean_text(raw_text: str, *, remove_header_footer: bool = True, convert_numbers: bool = True) -> str:
    """
    Pipeline principal de limpeza.
    Retorna texto limpo pronto para aplicar regex.
    """
    t = raw_text or ""
    t = normalize_unicode(t)
    t = remove_non_printable(t)
    if remove_header_footer:
        t = remove_header_footer_pattern(t)
    t = remove_repeated_separators(t)
    t = collapse_spaces(t)
    if convert_numbers:
        t = normalize_numbers(t, convert_comma_decimal=True)
    return t


# -------------------------
# Extração de candidatos chave:valor
# -------------------------
_KV_COLON = re.compile(r"^\s*([^:\n]{2,120}?)\s*[:\-–]\s*(.+)$", re.MULTILINE)
_KV_INLINE = re.compile(r"(?P<key>\b[A-Za-zÀ-ÖØ-öø-ÿ0-9\s]{3,60}?)\s{2,}\s*(?P<value>[\S ].+)", re.MULTILINE)
_KV_UNITS = re.compile(r"(?P<value>[-+]?\d[\d\.,]*)(?:\s*(?P<unit>mg/dL|g/dL|mmol/L|/mm3|U/L|%|kg|mL|µmol/L)?)", re.IGNORECASE)


def extract_kv_candidates(cleaned_text: str) -> List[Tuple[str, str]]:
    """
    Retorna uma lista de (chave, valor_raw) detectados.
    Estratégia:
    1) linhas com 'Chave: valor' ou 'Chave - valor'
    2) linhas com dupla espaçamento (coluna chave e coluna valor)
    3) busca inline de padrões numéricos com rótulo próximo
    """
    pairs = []

    # 1) Chave: Valor
    for m in _KV_COLON.finditer(cleaned_text):
        key = m.group(1).strip()
        value = m.group(2).strip()
        pairs.append((key, value))

    # 2) coluna chave  coluna valor (vários espaços em branco)
    for m in _KV_INLINE.finditer(cleaned_text):
        key = m.group("key").strip()
        value = m.group("value").strip()
        pairs.append((key, value))

    # 3) Detecção por proximidade: key palavra seguida de número (hemoglobina 13.7)
    tokens = cleaned_text.split()
    for i, tok in enumerate(tokens[:-1]):
        # tok curto pode ser uma chave. Verificar próximo token como número
        nxt = tokens[i + 1]
        if re.match(r"^[-+]?\d[\d\.,]*$", nxt):
            # reconstruir uma possível chave com até 4 tokens anteriores
            start = max(0, i - 3)
            for j in range(i, start - 1, -1):
                candidate_key = " ".join(tokens[j:i + 1])
                # heurística: o candidate_key não pode terminar com número
                if re.search(r"\d$", candidate_key):
                    continue
                pairs.append((candidate_key, nxt))

    # Deduplicate mantendo a primeira ocorrência
    seen = set()
    dedup = []
    for k, v in pairs:
        key_norm = re.sub(r"\s+", " ", k).strip().lower()
        if (key_norm, v) not in seen:
            dedup.append((k, v))
            seen.add((key_norm, v))

    return dedup


# -------------------------
# Funções utilitárias de limpeza de valor
# -------------------------
def strip_units_and_noise(value: str) -> str:
    """Remove unidades comuns e ruídos finais do valor (útil na normalização posterior)."""
    v = value.strip()
    # remover unidades conhecidas no final
    v = re.sub(r"\b(mg/dL|g/dL|mmol/L|/mm3|U/L|%|kg|mL|µmol/L)\b\.?", "", v, flags=re.IGNORECASE)
    # remover palavras como 'positivo', 'negativo' em excesso (se quiser preservar, retire)
    v = re.sub(r"\b(resultado|positiv[oa]|negativ[oa]|detectado|nd)\b", "", v, flags=re.IGNORECASE)
    v = v.strip(" :;.-")
    return v


def value_to_number(value: str) -> Optional[float]:
    """Tenta converter um valor para float; retorna None se não for número."""
    if value is None:
        return None
    raw = value.strip()
    # remover unidades e texto
    raw = strip_units_and_noise(raw)
    # normalizar vírgula -> ponto se houver
    raw = raw.replace(".", "").replace(",", ".") if raw.count(",") >= 1 and raw.count(".") <= 1 else raw
    # tirar qualquer caractere que não seja dígito, ponto ou sinal
    raw = re.sub(r"[^\d\.\-+]", "", raw)
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


# -------------------------
# Exemplo de pipeline de uso
# -------------------------
def pipeline_extract(raw_text: str):
    """
    Exemplo de pipeline simples:
      - limpa texto
      - extrai candidatos
      - normaliza valor quando possível
    Retorna lista de dicts: [{'key': ..., 'raw_value': ..., 'number': ...}, ...]
    """
    clean = clean_text(raw_text)
    kvs = extract_kv_candidates(clean)
    out = []
    for k, v in kvs:
        num = value_to_number(v)
        out.append({"key": k, "raw_value": v, "number": num})
    return out
