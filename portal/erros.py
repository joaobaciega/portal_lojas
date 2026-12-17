"""Erros de negócio do portal. As telas capturam ErroPortal e mostram a mensagem."""


class ErroPortal(Exception):
    """Erro que a pessoa consegue resolver: a tela mostra a mensagem em vez de quebrar."""


class DadoInvalido(ErroPortal):
    pass


class NaoEncontrado(ErroPortal):
    """O registro não existe ou não é da loja logada (as duas situações dão a mesma resposta)."""


class MesTravado(ErroPortal):
    """A solicitação do mês já saiu do rascunho: as vendas desse mês não mudam mais pelo portal."""


class TransicaoInvalida(ErroPortal):
    pass


class BancoComDadosReais(ErroPortal):
    """O banco tem os dados reais importados do app interno: o seed fictício não apaga sem ordem expressa."""


class UsoDepoisDaCarga(ErroPortal):
    """Lojas ou time interno já mexeram no portal depois da última carga: uma carga nova apagaria isso."""
