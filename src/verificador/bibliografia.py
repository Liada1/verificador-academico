"""Coerência entre citações no texto e a lista de referências (sistema autor-data).

Suporta principalmente ABNT (NBR 10520:2023 e NBR 6023:2018) e, de forma básica, APA.

Verificações feitas:
  * citação sem referência correspondente;
  * ano (ou sufixo a/b) divergente entre citação e referência;
  * referência listada mas nunca citada;
  * uso incoerente de "et al." / número de autores;
  * referências fora de ordem alfabética, duplicadas, mesmo autor e ano sem a/b;
  * referência sem ano, link sem "Disponível em" / "Acesso em", entrada sem ponto final;
  * mistura de estilos (ABNT x APA) e de caixa (SILVA x Silva) nas citações;
  * ano de citação no futuro.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from .texto import chave, linha_de

MAI = "A-ZÀ-ÖØ-Þ"
MIN = "a-zß-öø-ÿ"
ANO = r"(?:1[5-9]\d{2}|20\d{2})(?![\d])(?:[a-z](?![a-z]))?"
ANO_OU_SD = rf"(?:\[?{ANO}\??\]?|\[?s\.\s?d\.\]?)"

_TITULO_REFERENCIAS = re.compile(
    r"^[ \t]*(?:\d+(?:\.\d+)*\.?[ \t]+)?"
    r"(?:REFER[ÊE]NCIAS(?:[ \t]+(?:E[ \t]+FONTES[ \t]+CONSULTADAS"
    r"|BIBLIOGR[ÁA]FICAS(?:[ \t]+E[ \t]+DOCUMENTAIS)?))?"
    r"|FONTES(?:[ \t]+CONSULTADAS)?|BIBLIOGRAFIA(?:[ \t]+CONSULTADA)?"
    r"|REFERENCES|BIBLIOGRAPHY|OBRAS[ \t]+CITADAS)"
    r"[ \t]*:?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_FIM_REFERENCIAS = re.compile(r"^[ \t]*(?:AP[ÊE]NDICE|ANEXO|GLOSS[ÁA]RIO|APPENDIX)\b", re.IGNORECASE | re.MULTILINE)

_INICIO_ENTRADA = re.compile(
    rf"^(?:_{{2,}}"                                                   # ______. (mesmo autor)
    rf"|[{MAI}][{MAI}'\-]+(?:\s+[{MAI}][{MAI}'\-]*)*\s*[,.]"           # SILVA, ... / BRASIL. ...
    rf"|[{MAI}][{MIN}'\-]+(?:\s+[{MAI}][{MIN}'\-]+)*,\s+(?:[{MAI}]\.\s*)+"  # Silva, J. (APA)
    rf"|[{MAI}]+(?:\s+[{MAI}]{{2,}})*\s+[{MIN}]"                       # A HISTÓRIA da... (entrada pelo título)
    rf")"
)
_APA_ANO = re.compile(rf"^(?P<bloco>[^()]{{2,250}}?)\(\s*(?P<ano>{ANO_OU_SD})\s*[,)]")
_NUMERACAO = re.compile(rf"^(?:\[\d{{1,3}}\]\s*|\d{{1,3}}[.)]?\s+(?=[{MAI}]))")
_CIT_NUMERICA = re.compile(r"\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]")
_URL = re.compile(r"https?://\S+|\bwww\.\S+", re.IGNORECASE)
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.IGNORECASE)

_PAREN = re.compile(r"\(([^()]{3,400})\)")
_PREFIXOS = re.compile(
    r"^(?:fonte|cf|ver|vide|conforme|segundo|adaptado\s+de|baseado\s+em|elaborado\s+a\s+partir\s+de)\s*[:.]?\s+",
    re.IGNORECASE,
)
_ITEM = re.compile(rf"^(?P<aut>.*?)\s*,?\s*(?P<ano>{ANO_OU_SD})(?P<resto>.*)$", re.S)
_NOME = rf"[{MAI}][{MIN}{MAI}'\-]+"
_NARRATIVA = re.compile(
    rf"(?P<aut>{_NOME}(?:(?:,\s+{_NOME})*\s+(?:e|&|and)\s+{_NOME})?)"
    rf"(?P<etal>\s+et\s+al\.?)?\s*\(\s*(?P<ano>{ANO_OU_SD})(?P<resto>[^()]*)\)"
)
_NAO_AUTORES = {
    "em", "no", "na", "nos", "nas", "de", "do", "da", "ate", "desde", "ano", "anos", "seculo",
    "figura", "tabela", "quadro", "grafico", "imagem", "lei", "decreto", "art", "artigo",
    "portaria", "resolucao", "capitulo", "secao", "anexo", "apendice", "volume", "edicao",
    "janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
    "setembro", "outubro", "novembro", "dezembro", "periodo", "entre", "versao", "isbn",
}


@dataclass
class Citacao:
    autores: list[str]
    ano: str
    et_al: bool
    texto: str
    linha: int
    tipo: str            # "parentética" ou "narrativa"
    apud: bool = False   # obra citada indiretamente (antes de "apud"): não precisa estar nas referências
    numeros: list[int] = field(default_factory=list)   # sistema numérico: [2, 5] -> [2, 5]

    @property
    def rotulo(self) -> str:
        if self.numeros:
            return self.texto
        nomes = "; ".join(self.autores) + (" et al." if self.et_al else "")
        return f"{nomes}, {self.ano}"


@dataclass
class Referencia:
    indice: int
    texto: str
    autores: list[str]
    ano: str | None
    et_al: bool
    estilo: str          # "abnt", "apa" ou "numerico"
    doi: str | None = None
    url: str | None = None
    numero: int | None = None   # sistema numérico: "1. SILVA..." ou "[1] SILVA..."


@dataclass
class Problema:
    gravidade: str       # "erro", "aviso" ou "info"
    tipo: str
    mensagem: str
    trecho: str = ""
    linha: int | None = None


@dataclass
class ResultadoBibliografia:
    secao_encontrada: bool
    citacoes: list[Citacao] = field(default_factory=list)
    referencias: list[Referencia] = field(default_factory=list)
    problemas: list[Problema] = field(default_factory=list)

    def contagem(self) -> dict[str, int]:
        c = {"erro": 0, "aviso": 0, "info": 0}
        for p in self.problemas:
            c[p.gravidade] += 1
        return c


# --------------------------------------------------------------------------- separação


def separar_referencias(texto: str) -> tuple[str, str]:
    """Retorna (corpo do trabalho, texto da seção de referências)."""
    titulos = list(_TITULO_REFERENCIAS.finditer(texto))
    if not titulos:
        return texto, ""
    m = titulos[-1]  # a última ocorrência: evita pegar o sumário
    resto = texto[m.end():]
    fim = _FIM_REFERENCIAS.search(resto)
    return texto[:m.start()], (resto[:fim.start()] if fim else resto)


# --------------------------------------------------------------------------- referências


def _norm_ano(ano: str) -> str:
    a = ano.strip("[]? ").lower()
    return "s.d." if a.startswith("s") else a


def dividir_entradas(texto_refs: str) -> list[str]:
    entradas: list[str] = []
    atual: list[str] = []
    anterior_em_branco = True
    for linha in texto_refs.split("\n"):
        linha = linha.strip()
        if not linha:
            anterior_em_branco = True
            continue
        if re.fullmatch(r"\d{1,4}", linha):  # número de página solto
            continue
        sem_numero = _NUMERACAO.sub("", linha)
        termina_com_ponto = bool(atual) and atual[-1].rstrip().endswith(".")
        parece_inicio = _INICIO_ENTRADA.match(sem_numero) is not None
        nova = (not atual or sem_numero != linha
                or (parece_inicio and (termina_com_ponto or anterior_em_branco))
                or (termina_com_ponto and anterior_em_branco))
        if nova and atual:
            entradas.append(" ".join(atual))
            atual = []
        atual.append(linha)
        anterior_em_branco = False
    if atual:
        entradas.append(" ".join(atual))
    return [e for e in entradas if len(e) > 10]


def _bloco_autoria_abnt(entrada: str) -> str:
    """Trecho inicial até o fim da autoria (primeiro ponto que não é de abreviatura)."""
    for m in re.finditer(r"\.(?:\s|$)", entrada):
        anterior = re.search(r"(\S+)$", entrada[:m.start()])
        palavra = anterior.group(1) if anterior else ""
        if len(palavra) <= 2 or palavra.lower() in ("al", "jr", "org", "orgs", "coord", "ed", "eds"):
            continue
        return entrada[:m.start()]
    return entrada


def _autores_referencia(entrada: str) -> tuple[list[str], bool, str]:
    m = _APA_ANO.match(entrada)
    if m and ":" not in m.group("bloco"):
        bloco = m.group("bloco")
        nomes = re.findall(
            rf"([{MAI}][^\s,;&()]*(?:[\s'\-][{MAI}][^\s,;&().]+)*),\s+(?:[{MAI}]\.[\s\-]*)+", bloco)
        if not nomes:
            nomes = [bloco.strip(" .,")]
        return nomes, bool(re.search(r"\bet\s+al\b", bloco, re.I)), "apa"

    bloco = _bloco_autoria_abnt(entrada)
    autores = []
    for seg in bloco.split(";"):
        seg = re.sub(r"\bet\s+al\b\.?", "", seg, flags=re.I).strip(" .")
        seg = re.sub(r"\s*\((?:org|orgs|coord|ed|eds)\.?\)", "", seg, flags=re.I)
        nome = seg.split(",")[0].strip() if "," in seg else seg
        if nome:
            autores.append(nome)
    return autores, bool(re.search(r"\bet\s+al\b", bloco, re.I)), "abnt"


def _ano_referencia(entrada: str) -> str | None:
    m = _APA_ANO.match(entrada)
    if m and ":" not in m.group("bloco"):
        return _norm_ano(m.group("ano"))
    limpo = re.split(r"\bacesso\s+em\b", entrada, flags=re.I)[0]
    limpo = _URL.sub(" ", limpo)
    limpo = re.sub(r"\bdoi:?\s*\S+|\b10\.\d{4,9}/\S+|\bIS[BS]N[\s:]*[\dXx\-]+", " ", limpo, flags=re.I)
    anos = []
    for a in re.finditer(rf"\[?c?({ANO})\??\]?", limpo):
        antes = limpo[max(0, a.start() - 4):a.start()]
        if re.search(r"(?:p\.\s?|[\d\-–/.,])$", antes) and not antes.endswith(", "):
            continue  # intervalo de páginas, número etc.
        anos.append(a.group(1))
    if anos:
        return anos[-1].lower()
    if re.search(r"\[?s\.\s?d\.\]?", limpo, re.I):
        return "s.d."
    return None


def extrair_referencias(texto_refs: str) -> list[Referencia]:
    referencias: list[Referencia] = []
    for i, entrada in enumerate(dividir_entradas(texto_refs)):
        numeracao = _NUMERACAO.match(entrada)
        numero = int(re.search(r"\d+", numeracao.group()).group()) if numeracao else None
        entrada = entrada[numeracao.end():] if numeracao else entrada
        if re.match(r"^_{2,}", entrada):
            anterior = referencias[-1] if referencias else None
            autores = list(anterior.autores) if anterior else []
            et_al = anterior.et_al if anterior else False
            estilo = anterior.estilo if anterior else "abnt"
        else:
            autores, et_al, estilo = _autores_referencia(entrada)
        doi = _DOI.search(entrada)
        url = _URL.search(entrada)
        referencias.append(Referencia(
            indice=i,
            texto=entrada,
            autores=autores,
            ano=_ano_referencia(entrada),
            et_al=et_al,
            estilo="numerico" if numero is not None else estilo,
            doi=doi.group(1).rstrip(".,;") if doi else None,
            url=url.group(0).rstrip(".,;") if url else None,
            numero=numero,
        ))
    return referencias


def extrair_citacoes_numericas(corpo: str) -> dict[int, list[int]]:
    """Citações do sistema numérico: [1], [2, 5], [3-6]. Retorna número -> linhas onde aparece."""
    numeros: dict[int, list[int]] = defaultdict(list)
    for m in _CIT_NUMERICA.finditer(corpo):
        linha = linha_de(corpo, m.start())
        for parte in m.group(1).split(","):
            limites = [int(x) for x in re.split(r"\s*[-–]\s*", parte.strip()) if x]
            if len(limites) == 2 and limites[0] <= limites[1] <= limites[0] + 50:
                faixa = range(limites[0], limites[1] + 1)
            else:
                faixa = limites[:1]
            for n in faixa:
                numeros[n].append(linha)
    return dict(numeros)


_ABREVIATURAS = {"al", "pp", "p", "v", "n", "ed", "org", "orgs", "coord", "cf", "ex", "etc", "vol", "cap",
                 "fl", "fls", "trad", "Dr", "Dra", "Sr", "Sra", "Prof", "Profa", "art", "inc", "nº"}


def _ponto_final(texto: str, i: int) -> bool:
    """O caractere em i encerra uma frase (e não é abreviatura como 'p.', 'et al.', 'J.')?"""
    if texto[i] not in ".!?" or (i + 1 < len(texto) and not texto[i + 1].isspace()):
        return False
    if texto[i] != ".":
        return True
    anterior = re.search(r"(\w+)$", texto[max(0, i - 15):i])
    palavra = anterior.group(1) if anterior else ""
    return not (len(palavra) == 1 or palavra in _ABREVIATURAS)


def _fim_da_frase(texto: str, pos: int, limite: int) -> int:
    profundidade = 0
    for i in range(pos, min(len(texto), pos + limite)):
        ch = texto[i]
        if ch == "\n":
            return i
        if ch == "(":
            profundidade += 1
        elif ch == ")":
            profundidade = max(0, profundidade - 1)
        elif profundidade == 0 and _ponto_final(texto, i):
            # citação longa ABNT: "... fim do texto. (SILVA, 2020, p. 3)"
            depois = re.match(r"[ \t]{0,2}\([^()\n]{3,120}\)", texto[i + 1:])
            return i + 1 + (depois.end() if depois else 0)
    return min(len(texto), pos + limite)


def _inicio_da_frase(texto: str, pos: int, limite: int) -> int:
    profundidade = 0
    for i in range(pos - 1, max(-1, pos - limite - 1), -1):
        ch = texto[i]
        if ch == "\n":
            return i + 1
        if ch == ")":
            profundidade += 1
        elif ch == "(":
            profundidade = max(0, profundidade - 1)
        elif profundidade == 0 and _ponto_final(texto, i):
            return i + 1
    return max(0, pos - limite)


def _citacao_numerica(m: re.Match) -> Citacao:
    numeros = list(extrair_citacoes_numericas(m.group(0)))
    return Citacao([], "", False, m.group(0), 0, "numérica", numeros=numeros)


def citacao_da_frase(texto: str, inicio: int, fim: int) -> Citacao | None:
    """Procura a citação (autor-data ou numérica) da MESMA frase de um trecho.

    Depois: ex.: '... texto copiado (SILVA, 2020).'   Antes: ex.: 'Segundo Silva (2020), texto copiado'.
    Em "(FREIRE, 1996 apud MARTINS, 2015)" vale a obra consultada (MARTINS).
    """
    if fim > 0 and _ponto_final(texto, fim - 1):
        # o trecho já termina no fim da frase: só vale uma citação colada depois do ponto (citação longa ABNT)
        colada = re.match(r"[ \t]{0,2}\([^()\n]{3,120}\)", texto[fim:])
        depois = colada.group(0) if colada else ""
    else:
        depois = texto[fim:_fim_da_frase(texto, fim, 300)]
    citacoes = [c for c in extrair_citacoes(depois) if not c.apud]
    if citacoes:
        return citacoes[0]
    numerica = _CIT_NUMERICA.search(depois)
    if numerica:
        return _citacao_numerica(numerica)

    antes = texto[_inicio_da_frase(texto, inicio, 400):inicio]
    citacoes = [c for c in extrair_citacoes(antes) + extrair_citacoes(texto[inicio:fim]) if not c.apud]
    if citacoes:
        return citacoes[-1]
    numerica = _CIT_NUMERICA.search(antes + texto[inicio:fim])
    return _citacao_numerica(numerica) if numerica else None


def citacao_proxima(texto: str, inicio: int, fim: int) -> str | None:
    c = citacao_da_frase(texto, inicio, fim)
    return c.rotulo if c else None


# --------------------------------------------------------------------------- citações


def _autor_valido(aut: str) -> bool:
    aut = aut.strip()
    if not aut or not re.match(rf"[{MAI}]", aut) or re.search(r"\d", aut):
        return False
    palavras = aut.split()
    if len(palavras) > 10:
        return False
    return chave(palavras[0]) not in _NAO_AUTORES


def _separar_autores(aut: str) -> tuple[list[str], bool]:
    et_al = bool(re.search(r"\bet\s+al\b", aut, re.I))
    aut = re.sub(r"\s*\bet\s+al\b\.?", "", aut, flags=re.I)
    partes = re.split(r"\s*(?:;|&|,|\s+e\s+|\s+and\s+)\s*", aut)
    return [p.strip(" .") for p in partes if p.strip(" .")], et_al


def _anos_extras(resto: str) -> list[str]:
    anos = []
    for pedaco in resto.split(",")[1:]:
        pedaco = pedaco.strip()
        if re.fullmatch(ANO_OU_SD, pedaco):
            anos.append(pedaco)
        else:
            break
    return anos


def _parse_conteudo(conteudo: str, texto: str, linha: int, tipo: str) -> list[Citacao]:
    """Interpreta o conteúdo de uma citação entre parênteses: "SILVA; SOUZA, 2020; LIMA, 2019, p. 4"."""
    citacoes: list[Citacao] = []
    segmentos = re.split(r"\bapud\b", conteudo, flags=re.I)
    for n_seg, segmento in enumerate(segmentos):
        apud = n_seg < len(segmentos) - 1
        pendentes: list[str] = []
        ultimo: tuple[list[str], bool] | None = None
        for parte in segmento.split(";"):
            parte = _PREFIXOS.sub("", parte.strip())
            if not parte:
                continue
            m = _ITEM.match(parte)
            if m:
                aut = m.group("aut").strip(" ,")
                anos = [m.group("ano")] + _anos_extras(m.group("resto"))
                if aut:
                    if not _autor_valido(aut):
                        pendentes = []
                        continue
                    nomes, et_al = _separar_autores(aut)
                    nomes = pendentes + nomes
                elif ultimo:
                    nomes, et_al = ultimo
                else:
                    continue
                pendentes = []
                ultimo = (nomes, et_al)
                for ano in anos:
                    citacoes.append(Citacao(nomes, _norm_ano(ano), et_al, texto, linha, tipo, apud))
            elif _autor_valido(parte):
                pendentes.extend(_separar_autores(parte)[0])
            else:
                pendentes = []
    return citacoes


def extrair_citacoes(corpo: str) -> list[Citacao]:
    citacoes: list[Citacao] = []
    for m in _PAREN.finditer(corpo):
        conteudo = m.group(1)
        if not re.search(r"\d{4}|s\.\s?d\.", conteudo):
            continue
        citacoes.extend(_parse_conteudo(conteudo, m.group(0), linha_de(corpo, m.start()), "parentética"))

    for m in _NARRATIVA.finditer(corpo):
        aut = m.group("aut")
        if chave(aut.split()[0]) in _NAO_AUTORES:
            continue
        nomes, _ = _separar_autores(aut)
        resto = m.group("resto")
        linha = linha_de(corpo, m.start())
        tem_apud = re.search(r"\bapud\b", resto, re.I)
        anos = [m.group("ano")] + _anos_extras(resto if not tem_apud else resto[:tem_apud.start()])
        # a parte depois de "apud" já é lida pela busca de citações entre parênteses
        for ano in anos:
            citacoes.append(Citacao(nomes, _norm_ano(ano), bool(m.group("etal")), m.group(0), linha,
                                    "narrativa", apud=bool(tem_apud)))
    citacoes.sort(key=lambda c: c.linha)
    return citacoes


# --------------------------------------------------------------------------- análise


def _mesmo_autor(a: str, b: str) -> bool:
    return bool(a) and bool(b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def _lista_linhas(citacoes: list[Citacao]) -> str:
    linhas = sorted({c.linha for c in citacoes})
    texto = ", ".join(str(n) for n in linhas[:8])
    return texto + ("..." if len(linhas) > 8 else "")


def analisar_bibliografia(texto: str) -> ResultadoBibliografia:
    corpo, texto_refs = separar_referencias(texto)
    citacoes = extrair_citacoes(corpo)
    referencias = extrair_referencias(texto_refs)
    resultado = ResultadoBibliografia(bool(texto_refs.strip()), citacoes, referencias)
    p = resultado.problemas

    if not resultado.secao_encontrada:
        p.append(Problema("erro", "sem-referencias",
                          "Seção de referências não encontrada. O título deve estar sozinho em uma linha "
                          "(ex.: REFERÊNCIAS)."))
    elif not referencias:
        p.append(Problema("erro", "sem-referencias", "A seção de referências está vazia ou não pôde ser lida."))

    numeradas = [r for r in referencias if r.numero is not None]
    modo_numerico = bool(referencias) and len(numeradas) * 2 >= len(referencias)
    citacoes_numericas = extrair_citacoes_numericas(corpo) if modo_numerico else {}
    if modo_numerico:
        _verificar_numericas(citacoes_numericas, numeradas, p)

    if not citacoes and not citacoes_numericas:
        p.append(Problema("aviso", "sem-citacoes",
                          "Nenhuma citação foi encontrada no texto. Formatos reconhecidos: (SILVA, 2020), "
                          "Silva (2020) e, no sistema numérico, [1]."))

    _verificar_citacoes(citacoes, referencias, p, ignorar_nao_citadas={r.indice for r in numeradas}
                        if modo_numerico else set())
    _verificar_referencias(referencias, p)
    _verificar_padroes(citacoes, referencias, p)
    ordem = {"erro": 0, "aviso": 1, "info": 2}
    p.sort(key=lambda x: (ordem[x.gravidade], x.linha or 0))
    return resultado


def _verificar_numericas(citadas: dict[int, list[int]], numeradas: list[Referencia], p: list[Problema]) -> None:
    por_numero: dict[int, Referencia] = {}
    for r in numeradas:
        if r.numero in por_numero:
            p.append(Problema("aviso", "numero-repetido", f"O número {r.numero} aparece em mais de uma referência.",
                              r.texto))
        por_numero[r.numero] = r

    for n, linhas in sorted(citadas.items()):
        if n not in por_numero:
            p.append(Problema("erro", "citacao-sem-referencia",
                              f"Citação [{n}] não corresponde a nenhuma referência numerada.", f"[{n}]", linhas[0]))
    for n, r in sorted(por_numero.items()):
        if n not in citadas:
            p.append(Problema("aviso", "referencia-nao-citada", f"Referência [{n}] não é citada no texto.", r.texto))

    ordem = [n for n in citadas if n in por_numero]   # o dicionário guarda a ordem da 1ª aparição
    if ordem != sorted(ordem):
        p.append(Problema("info", "ordem-numerica",
                          "As referências não estão numeradas na ordem em que aparecem no texto "
                          f"(primeiras citações: {', '.join(map(str, ordem[:10]))}). Confira a regra exigida."))


def _verificar_citacoes(citacoes: list[Citacao], referencias: list[Referencia], p: list[Problema],
                        ignorar_nao_citadas: set[int] | None = None) -> None:
    citadas: set[int] = set(ignorar_nao_citadas or ())
    grupos: dict[tuple[str, str], list[Citacao]] = defaultdict(list)
    for c in citacoes:
        if c.apud or not c.autores:
            continue
        grupos[(chave(c.autores[0]), c.ano)].append(c)

    ano_atual = date.today().year
    for (autor, ano), grupo in grupos.items():
        c = grupo[0]
        if ano[:4].isdigit() and int(ano[:4]) > ano_atual:
            p.append(Problema("aviso", "ano-futuro", f"Ano {ano} está no futuro.", c.texto, c.linha))

        do_autor = [r for r in referencias if r.autores and _mesmo_autor(chave(r.autores[0]), autor)]
        candidatas = [r for r in do_autor if r.ano == ano]
        if len(candidatas) > 1 and len(c.autores) > 1:
            filtradas = [r for r in candidatas
                         if all(any(_mesmo_autor(chave(a), chave(b)) for b in r.autores) for a in c.autores)]
            candidatas = filtradas or candidatas

        if candidatas:
            citadas.update(r.indice for r in candidatas)
            _verificar_autoria(grupo, candidatas[0], p)
            continue

        vezes = f" (citada {len(grupo)}x, linhas {_lista_linhas(grupo)})" if len(grupo) > 1 else ""
        mesma_base = [r for r in do_autor if r.ano and r.ano[:4] == ano[:4]]
        if mesma_base:
            citadas.update(r.indice for r in mesma_base)
            p.append(Problema("erro", "sufixo-divergente",
                              f"Citação ({c.rotulo}) não bate com a referência, que usa o ano "
                              f"{', '.join(sorted({r.ano for r in mesma_base}))}. Confira as letras a/b{vezes}.",
                              c.texto, c.linha))
        elif do_autor:
            anos = ", ".join(sorted({r.ano or "sem ano" for r in do_autor}))
            p.append(Problema("erro", "ano-divergente",
                              f"Citação ({c.rotulo}): há referência(s) de {c.autores[0]}, mas com ano {anos}{vezes}.",
                              c.texto, c.linha))
        else:
            p.append(Problema("erro", "citacao-sem-referencia",
                              f"Citação ({c.rotulo}) não tem referência correspondente{vezes}.",
                              c.texto, c.linha))

    for r in referencias:
        if r.indice not in citadas and r.autores:
            p.append(Problema("aviso", "referencia-nao-citada",
                              "Referência listada mas não citada no texto.", r.texto))


def _verificar_autoria(grupo: list[Citacao], r: Referencia, p: list[Problema]) -> None:
    for c in grupo:
        n_ref = len(r.autores)
        if c.et_al and not r.et_al and n_ref <= 3:
            p.append(Problema("aviso", "et-al",
                              f"Citação usa \"et al.\", mas a referência tem {n_ref} autor(es). "
                              "Pela NBR 10520:2023, \"et al.\" é para 4 ou mais autores.", c.texto, c.linha))
            return
        if not c.et_al and (len(c.autores) < n_ref or (r.et_al and len(c.autores) < 4)):
            total = f"{n_ref}+" if r.et_al else str(n_ref)
            p.append(Problema("aviso", "autores-incompletos",
                              f"Citação menciona {len(c.autores)} autor(es), mas a referência tem {total}. "
                              "Cite todos (até 3) ou use \"et al.\" (4 ou mais).", c.texto, c.linha))
            return


def _verificar_referencias(referencias: list[Referencia], p: list[Problema]) -> None:
    vistos: dict[str, Referencia] = {}
    por_autor_ano: dict[tuple[str, str], list[Referencia]] = defaultdict(list)
    anterior = None
    for r in referencias:
        normal = chave(r.texto)
        if normal in vistos:
            p.append(Problema("aviso", "referencia-duplicada", "Referência duplicada.", r.texto))
        vistos[normal] = r

        if r.autores and r.ano and r.ano != "s.d.":
            por_autor_ano[(chave(r.autores[0]), r.ano)].append(r)

        if r.autores:
            atual = chave(r.autores[0])
            if r.estilo == "abnt" and anterior is not None and atual < anterior[0]:
                p.append(Problema("aviso", "ordem-alfabetica",
                                  f"Fora de ordem alfabética: \"{r.autores[0]}\" aparece depois de \"{anterior[1]}\".",
                                  r.texto))
            anterior = (atual, r.autores[0])

        if r.ano is None:
            p.append(Problema("aviso", "sem-ano",
                              "Referência sem ano identificável (ABNT: indique ao menos uma data provável, "
                              "ex.: [2020?]).", r.texto))
        elif r.ano == "s.d.":
            p.append(Problema("info", "sem-data",
                              "Uso de \"s.d.\": a NBR 6023 recomenda indicar uma data provável entre colchetes.",
                              r.texto))

        if r.url and r.estilo == "abnt":
            if not re.search(r"\bdispon[ií]vel\s+em\b", r.texto, re.I):
                p.append(Problema("aviso", "sem-disponivel-em",
                                  "Documento on-line sem \"Disponível em:\" antes do link.", r.texto))
            if not re.search(r"\bacesso\s+em\b", r.texto, re.I):
                p.append(Problema("aviso", "sem-acesso-em",
                                  "Documento on-line sem \"Acesso em:\" (data de acesso).", r.texto))

        if r.estilo == "abnt" and not r.texto.rstrip().endswith((".", ".]")):
            p.append(Problema("info", "sem-ponto-final", "Referência não termina com ponto final.", r.texto))

        if (r.estilo == "abnt" and r.autores and re.match(r"^[^\s,]+(?:\s[^\s,]+){0,3},", r.texto)
                and r.autores[0] != r.autores[0].upper()):
            p.append(Problema("info", "sobrenome-caixa-alta",
                              "Na ABNT o sobrenome do autor vai em letras maiúsculas na referência "
                              f"(ex.: {r.autores[0].upper()}).", r.texto))

    for (_, ano), grupo in por_autor_ano.items():
        if len(grupo) > 1 and not ano[-1].isalpha():
            p.append(Problema("aviso", "mesmo-autor-ano",
                              f"{len(grupo)} obras de {grupo[0].autores[0]} em {ano}: diferencie com letras "
                              f"({ano}a, {ano}b) nas referências e nas citações.", grupo[0].texto))


def _verificar_padroes(citacoes: list[Citacao], referencias: list[Referencia], p: list[Problema]) -> None:
    estilos = {r.estilo for r in referencias}
    if len(estilos) > 1:
        n_apa = sum(1 for r in referencias if r.estilo == "apa")
        p.append(Problema("info", "estilos-misturados",
                          f"Referências misturam estilos: {n_apa} parecem APA e {len(referencias) - n_apa} ABNT."))

    parenteticas = [c for c in citacoes if c.tipo == "parentética" and c.autores]
    caixa_alta = [c for c in parenteticas if c.autores[0].isupper()]
    caixa_mista = [c for c in parenteticas if not c.autores[0].isupper()]
    if caixa_alta and caixa_mista:
        minoria = min(caixa_alta, caixa_mista, key=len)
        p.append(Problema("info", "caixa-inconsistente",
                          f"Citações entre parênteses misturam {len(caixa_alta)} em MAIÚSCULAS e "
                          f"{len(caixa_mista)} em Maiúsculas/minúsculas. A NBR 10520:2023 aceita as duas formas, "
                          "mas mantenha um padrão.", minoria[0].texto, minoria[0].linha))
