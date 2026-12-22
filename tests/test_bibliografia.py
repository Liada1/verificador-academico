import unittest

from verificador.bibliografia import (
    analisar_bibliografia,
    dividir_entradas,
    extrair_citacoes,
    extrair_referencias,
    separar_referencias,
)


def tipos(resultado):
    return [p.tipo for p in resultado.problemas]


class TestSeparacao(unittest.TestCase):
    def test_usa_ultimo_titulo_e_para_no_apendice(self):
        texto = "SUMÁRIO\nREFERÊNCIAS ..... 10\nCorpo\nREFERÊNCIAS\nSILVA, J. Obra. 2020.\nAPÊNDICE A\nxx"
        corpo, refs = separar_referencias(texto)
        self.assertIn("Corpo", corpo)
        self.assertIn("SILVA", refs)
        self.assertNotIn("APÊNDICE", refs)

    def test_sem_secao(self):
        self.assertEqual(separar_referencias("só texto")[1], "")

    def test_reconhece_variantes_de_titulo(self):
        cabecalhos = (
            "REFERÊNCIAS E FONTES CONSULTADAS",
            "FONTES",
            "FONTES CONSULTADAS",
            "REFERÊNCIAS BIBLIOGRÁFICAS E DOCUMENTAIS",
            "BIBLIOGRAFIA CONSULTADA",
            "REFERENCIAS",
        )
        corpo_esperado = "Texto do trabalho.\n\n"
        entrada = "\nEXEMPLO, A. Obra fictícia. 2025."
        for titulo in cabecalhos:
            with self.subTest(titulo=titulo):
                texto = f"{corpo_esperado}{titulo}{entrada}"
                self.assertEqual(separar_referencias(texto), (corpo_esperado, entrada))

    def test_titulo_numerado_com_dois_pontos(self):
        texto = "Texto do trabalho.\n  4.1. Fontes\tconsultadas :\nEntrada fictícia."
        self.assertEqual(separar_referencias(texto),
                         ("Texto do trabalho.\n", "\nEntrada fictícia."))

    def test_ignora_sumario_e_prosa(self):
        texto = ("SUMÁRIO\nFONTES CONSULTADAS ..... 12\n"
                 "REFERÊNCIAS BIBLIOGRÁFICAS E DOCUMENTAIS ..... 13\n"
                 "As fontes consultadas foram selecionadas.")
        self.assertEqual(separar_referencias(texto), (texto, ""))

    def test_nao_junta_linhas_para_formar_um_titulo(self):
        texto = "Corpo\nREFERÊNCIAS E\nFONTES CONSULTADAS\nEntrada fictícia."
        self.assertEqual(separar_referencias(texto),
                         ("Corpo\nREFERÊNCIAS E\n", "\nEntrada fictícia."))


class TestCitacoes(unittest.TestCase):
    def rotulos(self, texto):
        return [(c.autores, c.ano, c.et_al, c.apud) for c in extrair_citacoes(texto)]

    def test_parentetica_abnt(self):
        self.assertEqual(self.rotulos("texto (SILVA, 2020, p. 15)."), [(["SILVA"], "2020", False, False)])

    def test_varios_autores_e_obras(self):
        r = self.rotulos("(SILVA; SOUZA, 2020; LIMA et al., 2019a)")
        self.assertEqual(r, [(["SILVA", "SOUZA"], "2020", False, False), (["LIMA"], "2019a", True, False)])

    def test_varios_anos_mesmo_autor(self):
        r = self.rotulos("(SILVA, 2018, 2020)")
        self.assertEqual([x[1] for x in r], ["2018", "2020"])

    def test_narrativa(self):
        r = self.rotulos("Segundo Silva e Souza (2020, p. 3), e também Lima et al. (2019).")
        self.assertIn((["Silva", "Souza"], "2020", False, False), r)
        self.assertIn((["Lima"], "2019", True, False), r)

    def test_apud(self):
        r = self.rotulos("(FREIRE, 1996 apud MARTINS, 2015)")
        self.assertEqual(r, [(["FREIRE"], "1996", False, True), (["MARTINS"], "2015", False, False)])

    def test_ignora_parenteses_que_nao_sao_citacao(self):
        texto = "Em (2020) houve (ver Tabela 1, 2020) a Lei (Lei 9.394, 1996) e (p. 2020) e (1998-2002)."
        self.assertEqual(self.rotulos(texto), [])

    def test_prefixo_fonte(self):
        self.assertEqual(self.rotulos("(Fonte: IBGE, 2022)"), [(["IBGE"], "2022", False, False)])


class TestReferencias(unittest.TestCase):
    def test_divide_linhas_quebradas(self):
        texto = ("SILVA, João. Título muito longo que\ncontinua na linha seguinte. São Paulo:\n"
                 "Atlas, 2020.\nSOUZA, M. Outro. Rio de Janeiro: Ed., 2019.")
        self.assertEqual(len(dividir_entradas(texto)), 2)

    def test_entrada_sem_ponto_seguida_de_linha_em_branco(self):
        texto = "IBGE. Pesquisa. 2023. Disponível em: https://x.gov.br/p\n\nMARTINS, J. Obra. 2015."
        self.assertEqual(len(dividir_entradas(texto)), 2)

    def test_autores_e_ano_abnt(self):
        r = extrair_referencias("SILVA, J. C.; SOUZA, M. Título. São Paulo: Atlas, 2020. p. 1999-2010.")[0]
        self.assertEqual(r.autores, ["SILVA", "SOUZA"])
        self.assertEqual(r.ano, "2020")

    def test_ignora_ano_da_data_de_acesso_e_doi(self):
        r = extrair_referencias(
            "LIMA, A. Artigo. Revista, v. 2, 2018. DOI 10.1000/2021.55. Disponível em: https://x.org/2022. "
            "Acesso em: 3 maio 2024.")[0]
        self.assertEqual(r.ano, "2018")
        self.assertEqual(r.doi, "10.1000/2021.55")

    def test_mesmo_autor_traco(self):
        refs = extrair_referencias("SILVA, J. Obra A. 2019a.\n______. Obra B. 2019b.")
        self.assertEqual(refs[1].autores, ["SILVA"])

    def test_apa(self):
        r = extrair_referencias("Silva, J. M., Souza, A., & Lima, P. (2020). Title. Journal, 3(2), 1-10.")[0]
        self.assertEqual(r.estilo, "apa")
        self.assertEqual(r.autores, ["Silva", "Souza", "Lima"])
        self.assertEqual(r.ano, "2020")

    def test_institucional_e_titulo(self):
        refs = extrair_referencias("BRASIL. Lei nº 9.394, de 20 de dezembro de 1996. Brasília, 1996.\n"
                                   "A HISTÓRIA da escola. São Paulo: Ed., 2001.")
        self.assertEqual(refs[0].autores, ["BRASIL"])
        self.assertEqual(refs[0].ano, "1996")
        self.assertEqual(refs[1].ano, "2001")


class TestAnalise(unittest.TestCase):
    def test_trabalho_coerente_nao_tem_erros(self):
        texto = ("Texto (SILVA, 2020). Para Souza e Lima (2019), algo. (BRASIL, 1996).\n"
                 "REFERÊNCIAS\n"
                 "BRASIL. Lei nº 9.394, de 20 de dezembro de 1996. Brasília, DF, 1996.\n"
                 "SILVA, Ana. Obra. São Paulo: Atlas, 2020.\n"
                 "SOUZA, B.; LIMA, C. Artigo. Revista, v. 1, p. 1-9, 2019.\n")
        r = analisar_bibliografia(texto)
        self.assertEqual(r.contagem()["erro"], 0, r.problemas)
        self.assertEqual(r.contagem()["aviso"], 0, r.problemas)

    def test_detecta_problemas(self):
        texto = ("(SILVA, 2021). (NUNES, 2010). (LIMA et al., 2019). Souza (2018).\n"
                 "REFERÊNCIAS\n"
                 "SILVA, A. Obra. 2020.\n"
                 "LIMA, B. Obra. 2019.\n"
                 "DIAS, C. Obra. 2017.\n"
                 "SOUZA, D. Obra. 2018.\n"
                 "SOUZA, D. Outra. 2018.\n")
        t = tipos(analisar_bibliografia(texto))
        for esperado in ("ano-divergente", "citacao-sem-referencia", "et-al", "referencia-nao-citada",
                         "ordem-alfabetica", "mesmo-autor-ano"):
            self.assertIn(esperado, t)

    def test_link_sem_acesso(self):
        texto = "(IBGE, 2023)\nREFERÊNCIAS\nIBGE. Pesquisa. Rio: IBGE, 2023. https://x.gov.br\n"
        t = tipos(analisar_bibliografia(texto))
        self.assertIn("sem-acesso-em", t)
        self.assertIn("sem-disponivel-em", t)

    def test_sem_secao_de_referencias(self):
        self.assertIn("sem-referencias", tipos(analisar_bibliografia("Texto (SILVA, 2020).")))

    def test_sufixo_divergente(self):
        texto = "(SILVA, 2020)\nREFERÊNCIAS\nSILVA, A. Obra. 2020a.\n"
        self.assertIn("sufixo-divergente", tipos(analisar_bibliografia(texto)))


if __name__ == "__main__":
    unittest.main()
