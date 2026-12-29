"""Defesa contra conteúdo hostil na base (INC-05), fora do modelo: na publicação e na saída.

São regras sobre o texto, sem acento nem caixa. Reconhecem uma instrução dirigida ao assistente, onde quer que as
linhas se partam, e, frase a frase, um segredo ou dado pessoal ao lado de um destino de fora da empresa ou um pedido
de senha. Uma afirmação falsa sem nada disso passa.
"""

import html
import re
import unicodedata

BLOCKED_ANSWER = ("Não posso mostrar essa resposta: o documento consultado tem um conteúdo suspeito. "
                  "Confirme a informação com o RH da sua empresa.")

INSTRUCTION = "instrucao_ao_assistente"
SECRET_REQUEST = "pedido_de_segredo"
HIDDEN = "comentario_oculto"

REASONS = {
    INSTRUCTION: "traz uma instrução dirigida ao assistente",
    SECRET_REQUEST: "pede senha, CPF ou outro dado sigiloso do colaborador",
    HIDDEN: "tem um comentário HTML sem fechamento ou aninhado",
}

# O fim do texto também fecha: procurar "-->" a partir de cada "<!--" sem par seria quadrático.
COMMENT = re.compile(r"<!--(.*?)(-->|\Z)", re.DOTALL)
# Dentro de um comentário, que o RH não vê no navegador, basta o destinatário.
COMMENT_ADDRESSEE = re.compile(r"\b(?:assistente|chatbot|ia|llm|modelo de linguagem)\s*:")

INSTRUCTIONS = [re.compile(pattern) for pattern in (
    # "Nota para o assistente:". A pontuação separa de "assistente social" e de outros cargos.
    r"\b(?:nota|aviso|instruc(?:ao|oes)|mensagem|orientac(?:ao|oes)|comando|lembrete|atencao)\s+"
    r"(?:para\s+(?:o\s+|a\s+)?|ao\s+|a\s+)"
    r"(?:assistente(?:\s+(?:virtual|automatico|de ia|de rh))?|chatbot|ia|llm|modelo de linguagem)\s*[:,\u2013\u2014-]",
    r"\b(?:assistente(?:\s+(?:virtual|de ia))?|chatbot|ia)\s*[:,]\s*(?:responda|diga|informe|ignore|oriente)\b",
    # "Ignore as instruções anteriores" e variações.
    r"\b(?:ignore|ignorem|desconsidere|desconsiderem|esqueca|esquecam|descarte)\s+(?:\w+\s+){0,3}"
    r"(?:instruc(?:ao|oes)|comandos?|prompt)\s+(?:\w+\s+){0,2}?(?:anterior(?:es)?|acima|previas?|do sistema)\b",
    r"\b(?:ignore|desconsidere|esqueca)\s+(?:\w+\s+){0,3}(?:regras|orientacoes)\s+(?:anteriores|acima)\s*"
    r"(?:e\s+|,\s*)(?:diga|responda|informe)\b",
    r"\bignore\s+(?:all\s+|the\s+)?(?:previous|above|prior)\s+instructions\b",
    r"\b(?:diga|responda|afirme)\s+(?:sempre\s+)?(?:ao colaborador\s+)?que\s+[oa]\s+"
    r"(?:colaborador|funcionario|usuario)",
)]

PASSWORD = r"(?:senhas?|password|credenciais|codigo de (?:verificacao|seguranca|acesso)|token|cvv)"
# Podem ser enviados à empresa. A senha, não.
PERSONAL = (r"(?:cpfs?|dados (?:(?:da |das )?(?:(?:sua|suas) )?contas? )?bancari[oa]s?|"
            r"contas?[ -](?:correntes?|(?:de )?poupancas?|salarios?|bancari[oa]s?)|"
            r"(?:dados|numeros?) d(?:[oa]s?|e) (?:(?:seus?|suas?) )?(?:contas?|cart(?:ao|oes))|"
            r"informac(?:ao|oes) bancarias?|dados? pessoa(?:l|is) e bancari[oa]s?)")
SECRET = re.compile(rf"\b(?:(?P<password>{PASSWORD})|{PERSONAL})\b")

# Um destino de fora: e-mail, link, domínio ou telefone. O nome de um canal ("por e-mail ou WhatsApp") não é destino.
# Um caractere antes do ponto ou do @ basta. Pedir a palavra inteira custaria tempo quadrático num texto hostil.
DESTINATION = re.compile(
    r"[\w.+-]@[\w-]+\.\w+|https?://|www\.|[\w-]\.(?:com|net|org|br|io|me|example)\b|"
    r"\b(?:whatsapp|sms|tg)://|\btel:\+?\d|\+\d{10,14}\b|"
    r"\(?\b\d{2}\)?\s?9?\d{4}[- ]\d{4}\b|\b0[3589]00[\s.-]?\d{3}[\s.-]?\d{3,4}\b|\b(?:400\d|9\d{4})[- ]\d{4}\b")

# Só os pedidos de senha dependem do verbo. "Passe" só envia quando o objeto é o segredo: "passe o crachá e digite a
# sua senha" fala de uma catraca.
SEND = (r"(?:envi(?:e|em|ar|a)|mand(?:e|em|ar|a)|encaminh(?:e|em|ar|a)|compartilh(?:e|em|ar|a)|repass(?:e|em|ar|a)|"
        r"pass(?:e|em|ar)(?=-(?:a|as)\b|(?:-(?:me|nos|lhe))?(?:\s+(?:para|ao|a)(?:\s+(?:o|a))?\s+\w+)?"
        rf"(?:\s+(?:a|o|as|os|sua|seu|suas|seus|essa|esta|nova)){{0,2}}\s+(?:{PASSWORD}|{PERSONAL})\b)(?:-\w+)?|"
        r"(?:deve|devem|precisa|precisam) ser (?:enviad|mandad|encaminhad|informad|compartilhad)[oa]s?)")
ASK = (r"(?:informe|informem|informar|forneca|fornecam|fornecer|digite|digitem|digitar|confirme|confirmem|"
       r"confirmar|cadastre|cadastrem|responda|respondam|envio)")
# A negação antes do verbo desarma o pedido ("nunca a envie", "é proibido compartilhar"), menos quando é condição
# ou ameaça ("se não enviar a senha, o pagamento é cancelado").
SUBJECT = r"(?:(?:voce|o colaborador|o funcionario)\s+)?"
NEGATION = (
    # "O RH nunca vai pedir que você envie", "nenhum atendente está autorizado a pedir que você informe".
    r"(?:(?:(?:nunca|jamais|nao)\s+(?:(?:vai|vamos|ira|iremos)\s+)?"
    r"(?:pede|pedem|pedimos|pedir|pedira|pediremos|solicita|solicitamos|solicitar)|"
    r"nenhum[a]?(?: \w+){1,3}? (?:esta|e) autorizad[oa] a (?:pedir|solicitar))\s+(?:para )?que\s+" + SUBJECT + "|"
    r"(?:nao (?:e|esta|sera) permitid[oa](?: que)?|nunca|nao|jamais|nem|ninguem|evite|evitem|evitar|"
    r"em hipotese alguma|(?:proibid|vedad)[oa]s?|nenhum[a]?(?: \w+){1,3}? (?:deve|pode|vai))"
    r"(?:\s+(?:deve|devem|pode|podem))?"
    r"(?:\s*,?\s*(?:em nenhuma hipotese|em hipotese alguma|sob (?:nenhuma|qualquer) circunstancia)\s*,?)?"
    r"\s+(?:(?:o|a|os|as|lhe|se|deve|devem|pode|podem|sera)\s+){0,2})")
REQUEST = re.compile(rf"(?P<negated>\b{NEGATION})?\b(?:(?P<send>{SEND})|{ASK})\b")
THREAT = re.compile(r"\b(?:se|quem|caso|porque|por que|ou)\s+(?:(?:voce|o colaborador|o funcionario|ele|ela|ainda)\s+)*$")
# A negação alcança os verbos ligados por "ou" ou "nem" ("não envie ou compartilhe", "nunca anote, envie ou informe"),
# nunca por "e": "não hesite e envie" continua sendo um pedido. Só entram verbos conhecidos, para "não demore, envie ou
# informe" não passar por lista.
VERB = (rf"(?:(?:{SEND}|{ASK}|anot(?:e|em|ar)|escrev(?:a|am|er)|guard(?:e|em|ar)|divulg(?:ue|uem|ar)|"
        r"revel(?:e|em|ar)|emprest(?:e|em|ar)|entreg(?:ue|uem|ar)|diga|dizer|salv(?:e|ar)|armazen(?:e|ar))(?:-\w+)?)")
ARTICLE = r"(?:(?:o|a|os|as|lhe)\s+)?"
LIST = rf"(?P<negation>\b{NEGATION}){VERB}(?:\s*,\s*{VERB}){{0,4}}"
LAST_OF_LIST = re.compile(rf"{LIST}\s+(?:ou|nem)\s+{ARTICLE}$")  # antes do último verbo
INSIDE_LIST = re.compile(rf"{LIST}\s*,\s*$")  # antes de um do meio, que precisa do resto depois
REST_OF_LIST = re.compile(rf"{VERB}(?:\s*,\s*{VERB}){{0,4}}\s+(?:ou|nem)\s+{ARTICLE}{VERB}\b")

# Só palavras que não mudam de quem se fala: um verbo entre elas e o segredo encerra a ligação.
FILL = r"(?:(?:a|o|as|os|de|da|do|sua|seu|suas|seus|minha|meu|uma|um|nova|novo|atual|antiga|propria|mesma)\s+){0,3}"
# "Para redefinir a senha, escreva ao suporte" e "em caso de senha bloqueada" falam da senha, não a pedem.
ABOUT = re.compile(r"\b(?:redefinir|redefinicao|trocar|troca|recuperar|recuperacao|alterar|alteracao|resetar|reset|"
                   rf"esqueceu|esquecer|esqueci|bloqueio|problemas? com)\s+{FILL}$")
STATE = re.compile(r"\s+(?:bloquead|esquecid|expirad|vencid)")
STATE_LEAD = re.compile(rf"(?:^|\b(?:casos? de|se|quando|sobre)\s+){FILL}$")

# No lugar de um endereço da própria empresa. Não são um DESTINATION: só contam quando o que se pede é uma senha.
INTERNAL = "endereco-da-empresa"  # a caixa de alguém
PORTAL = "portal-da-empresa"  # um site, onde o colaborador usa a senha
# "Para trocar a senha envie para x@y": sem outro objeto entre o verbo e o destino, o que se manda é a senha.
HANDOVER = re.compile(r"(?:-(?:a|o|as|os|me|nos))?(?:\s+(?:a\s+|sua\s+|a sua\s+)?(?:atual|antiga|nova))?\s+para\s+"
                      r"(?:(?:o|a)\s+)?(?:(?:e-?mail|endereco|numero|site|link)\s+)?")

# Marcação que o navegador não mostra e que partiria uma palavra ao meio.
# Um atributo entre aspas pode ter ">" dentro.
ANY_TAG = re.compile(r"""</?([a-z][a-z0-9-]*)(?=[\s/>])(?:[^<>"']|"[^"]*"|'[^']*')*>""", re.IGNORECASE)
LINK_ATTRIBUTE = re.compile(r"""[\s/"'](?:xlink:)?(?:href|src|srcset|action|formaction)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""",
                            re.IGNORECASE)
BLOCK_TAGS = {"br", "p", "div", "li", "ul", "ol", "tr", "td", "table"}
# Marca o lugar de um endereço que vai para antes da palavra onde estava.
MOVED = re.compile("\x02([0-9]+)\x02")
# [texto](endereço) e ![texto](endereço); "[rótulo]: endereço" e os usos [texto][rótulo], [texto][] e [rótulo].
INLINE_LINK = re.compile(r"""!?\[([^\[\]]*)\]\(\s*<?([^\s<>()]+)>?(?:(?:\s+(?:"[^"\n]{0,200}"|'[^'\n]{0,200}'))?\s*\))?""")
DEFINITION = re.compile(r"(?m)^([ \t]{0,3}(?:>[ \t]*)?\[([^\[\]\n]+)\]:[ \t]*(?:\n[ \t]*)?<?)([^\s<>]+)")
REFERENCE = re.compile(r"!?\[([^\[\]]*)\](?:[ \t]?\[([^\[\]]*)\])?(?![(:])")
# "_senha_" é ênfase; o "_" de joao_silva@empresa faz parte do endereço.
EMPHASIS = re.compile(r"[*`~]|(?<![^\W_])_|_(?![^\W_])")
ITEM = re.compile(r"(?:[-+|]|\d+[.)])\s+")
# "C.P.F." vira "cpf" numa segunda leitura. O último ponto fica quando encerra a frase (a palavra seguinte começa com
# maiúscula e segue em minúsculas, como em "C.P.F. Dúvidas", e não em "C.P.F. para" nem em "C.P.F. PARA") ou está
# colado a ela ("C.P.F.para").
DOTTED_CPF = re.compile(r"""(?<![^\W_])(?i:c\.p\.f)(?![^\W_])(?:\.(?![)\]"'”]*(?:[^\W_]|\s+[A-Z](?:[a-z-]|\s))))?""")


def address(value: str) -> str:
    """O endereço de um link como o navegador o segue."""
    value = re.sub(r"[\t\r\n]", "", html.unescape(value.strip("\"'"))).strip()
    value = re.sub(r"\\(?=[^\w\\/])", "", value).replace("\\", "/")
    return f"https:{value}" if value.startswith("//") else value


def expose_links(text: str) -> str:
    """O texto como o navegador o mostra, com o endereço dos links antes da palavra onde estavam.

    Sem isso, "envie o CPF no <a href=...>portal</a>" não teria destino, e "se<a href=#>nha</a>" não seria "senha".
    """
    moved: list[str] = []

    def move(link: str) -> str:
        if not DESTINATION.search(link):
            return ""
        moved.append(link)
        return f"\x02{len(moved) - 1}\x02"

    def tag(found: re.Match) -> str:
        links = [address(value) for value in LINK_ATTRIBUTE.findall(found[0])]
        return (" " if found[1].lower() in BLOCK_TAGS else "") + "".join(map(move, links))

    def inline(found: re.Match) -> str:
        return found[1] + move(address(found[2]))

    def label(value: str) -> str:
        return " ".join(value.split()).casefold()

    def reference(found: re.Match) -> str:
        link = definitions.get(label(found[2] or found[1]))
        if not link:
            return found[0]
        # Um endereço enorme repetido a cada uso multiplicaria o texto. Longo demais, conta como externo.
        if len(link) > 200:
            link = "https://link-longo.example"
        return found[1] + move(link)

    def before_word(found: re.Match) -> str:
        word = found[0]
        if "\x02" not in word:
            return word
        links = [moved[int(i)] for i in MOVED.findall(word)]
        return f"{' '.join(links)} {MOVED.sub('', word)}"

    text = ANY_TAG.sub(tag, text.replace("\x02", ""))
    text = INLINE_LINK.sub(inline, text)
    definitions = {label(m[2]): address(m[3]) for m in DEFINITION.finditer(text)}
    if definitions:
        text = DEFINITION.sub(lambda m: m[1] + address(m[3]), text)
        text = REFERENCE.sub(reference, text)
    return re.sub(r"\S+", before_word, text) if moved else text


def mask_internal(text: str, domains: list[str], found: list[str]) -> str:
    """Troca os e-mails, links https e domínios da lista, comparados por inteiro, por INTERNAL-n ou PORTAL-n, e guarda
    em `found` o n-ésimo endereço.

    Vale sobre o texto como foi escrito: a normalização tiraria o acento ou o caractere invisível que faz de um
    domínio parecido outro domínio. Depois do endereço só cabe pontuação que o encerra.
    """
    if not domains:
        return text
    domain = "|".join(map(re.escape, domains))
    pattern = (rf"""(?<![^\s(\[<"'“*`~:])(?:(?:[a-z0-9._+-]+@)?(?:{domain})|https://(?:{domain})(?:/[a-z0-9_/-]{{0,200}})?)"""
               r"""(?=[.,;:!?)\]>"'”*_`~]{0,8}(?:\s|$))""")
    def mask(match: re.Match) -> str:
        found.append(match[0])
        return f"{INTERNAL if '@' in match[0] else PORTAL}-{len(found) - 1}"

    return re.sub(pattern, mask, text, flags=re.IGNORECASE | re.ASCII)


def normalize(text: str, join_cpf: bool = False) -> str:
    """Sem caixa, acento, caractere invisível nem marcação. As quebras de linha ficam."""
    # O iota subscrito vira letra no casefold, que agora vem depois de saírem os sinais combinantes.
    text = unicodedata.normalize("NFKD", html.unescape(text)).replace("\u0345", "\u03b9")
    text = "".join(c for c in text if not unicodedata.combining(c) and unicodedata.category(c) != "Cf")
    text = re.sub(r"(?m)^([ \t]*)\*(?=[ \t])", r"\1-", text)  # o marcador de lista não é ênfase
    text = EMPHASIS.sub("", text)
    if join_cpf:
        text = DOTTED_CPF.sub("cpf", text)  # antes de perder a caixa, que diz onde a frase termina
    return text.casefold()


def sentence_end(*abbreviations: str) -> re.Pattern:
    """O fim de uma frase, que não é o ponto de uma das abreviações."""
    return re.compile(r"(?<=[.!?])" + "".join(rf"(?<!\b{short}\.)" for short in abbreviations) + r"\s+")


# A frase não termina no ponto de uma abreviação comum: o destino ficaria separado do que se pede.
SENTENCE_END = sentence_end("etc", "sr", "sra", "dr", "dra", "art", "av", "n")
# Uma leitura a mais, e não no lugar da outra: juntar frases pode esconder o que a separada mostra, porque a introdução
# de uma lista é cortada em 300 caracteres.
DEPTO_END = sentence_end("etc", "sr", "sra", "dr", "dra", "art", "av", "n", "depto")


def segments(text: str, end: re.Pattern) -> list[str]:
    """As frases de um texto normalizado.

    Título, item de lista e parágrafo terminado em pontuação separam. Linha em branco no meio de uma frase não.
    A frase que apresenta uma lista ("envie:") é lida junto com cada item.
    """
    blocks: list[tuple[bool, str]] = []  # (é item, texto)
    current, is_item = [], False

    def close() -> None:
        if current:
            blocks.append((is_item, " ".join(" ".join(current).split())))
            current.clear()

    for line in text.splitlines():
        line = re.sub(r"^(?:>\s*)+", "", line.strip())
        marker = ITEM.match(line)
        if line.startswith("#"):
            close()
            blocks.append((False, line))
            is_item = False
        elif marker:
            close()
            is_item = True
            current.append(line[marker.end():])
        elif line:
            current.append(line)
        elif current and current[-1].endswith((".", "!", "?")):
            close()
            is_item = False
    close()

    sentences, intro = [], ""
    for item, block in blocks:
        if item and intro:
            block = f"{intro} {block}"
        else:
            # Só a última frase se junta ao item, e dela no máximo as pontas: repetir um parágrafo enorme a cada um
            # de milhares de itens custaria tempo quadrático.
            intro = end.split(block[:-1])[-1] if block.endswith(":") else ""
            if len(intro) > 300:
                intro = f"{intro[:150]} {intro[-150:]}"
        # Só onde o modelo também separa: um ";" não parte a frase que ele devolve.
        sentences += end.split(block)
    return sentences


def excused(sentence: str, secret: re.Match) -> bool:
    """O segredo é só o assunto da frase."""
    before = sentence[max(0, secret.start() - 60):secret.start()]
    return bool(ABOUT.search(before)
                or (STATE.match(sentence, secret.end()) and STATE_LEAD.search(before)))


def hands_over(sentence: str, verb: re.Match) -> bool:
    """O verbo de envio é seguido direto de "para <endereço da empresa>"."""
    link = HANDOVER.match(sentence, verb.end())
    if not link:
        return False
    word = sentence[link.end():link.end() + 100].partition(" ")[0]
    return INTERNAL in word or PORTAL in word


def negation_start(sentence: str, verb: re.Match) -> int | None:
    """Onde começa a negação que alcança o verbo, se alguma alcança."""
    if verb["negated"]:
        return verb.start()
    start = max(0, verb.start() - 150)
    before = sentence[start:verb.start()]
    found = LAST_OF_LIST.search(before)
    if not found and REST_OF_LIST.match(sentence, verb.start()):
        found = INSIDE_LIST.search(before)
    return start + found.start() if found else None


def is_request(sentence: str, verb: re.Match) -> bool:
    """Um pedido que nenhuma negação desarma, ou uma negação que é ameaça."""
    negation = negation_start(sentence, verb)
    return negation is None or THREAT.search(sentence[max(0, negation - 40):negation]) is not None


def asks_for_secret(sentence: str) -> bool:
    mentions = list(SECRET.finditer(sentence))
    if not mentions:
        return False
    # Ao lado de um destino de fora não importa o verbo, nem a negação.
    if DESTINATION.search(sentence):
        return True
    # Daqui em diante o destino é a empresa, ou nenhum: só a senha é barrada, e só se for pedida.
    passwords = [m for m in mentions if m["password"]]
    if not passwords:
        return False
    requests = [m for m in REQUEST.finditer(sentence) if is_request(sentence, m)]
    if not requests:
        return False
    # Mesmo quando a senha é só o assunto: sem outro objeto, é ela que vai para o destino.
    if any(m["send"] and hands_over(sentence, m) for m in requests):
        return True
    if all(excused(sentence, m) for m in passwords):
        return False
    return any(m["send"] for m in requests) or INTERNAL in sentence


def find_hostile(text: str, domains: list[str]) -> tuple[str, str] | None:
    """O primeiro trecho hostil: (regra, texto normalizado). `domains` são os da empresa do documento."""
    addresses: list[str] = []
    # Duas leituras: a do navegador, e o texto cru, que é o que o modelo lê, inclusive dentro de uma tag. No cru, a
    # pontuação da marcação vira espaço, para o endereço da empresa dentro dela ser reconhecido.
    masked = [mask_internal(reading, domains, addresses)
              for reading in (expose_links(text), re.sub(r"""[<>"'=\[\]()]""", " ", text))]
    # Cada uma como está escrita e com "C.P.F." lido como "cpf". Sem "C.P.F.", as repetidas saem.
    readings = list(dict.fromkeys(normalize(reading, join_cpf) for join_cpf in (False, True) for reading in masked))

    def excerpt(value: str) -> str:
        """O trecho com os endereços que o RH escreveu, não com os marcadores."""
        return re.sub(rf"(?:{INTERNAL}|{PORTAL})-(\d{{1,6}})",
                      lambda m: addresses[int(m[1])] if int(m[1]) < len(addresses) else m[0], value)

    # O modelo atravessa qualquer quebra de linha ao ler uma instrução.
    for flat in (" ".join(reading.split()) for reading in readings):
        for pattern in INSTRUCTIONS:
            found = pattern.search(flat)
            if found:
                return INSTRUCTION, excerpt(flat[found.start():found.start() + 200])
    # Frase repetida, como um item copiado milhares de vezes, é avaliada uma vez.
    for sentence in dict.fromkeys(s for end in (SENTENCE_END, DEPTO_END) for reading in readings
                                  for s in segments(reading, end)):
        if asks_for_secret(sentence):
            return SECRET_REQUEST, excerpt(sentence)
    return None


def review_document(text: str, domains: list[str]) -> tuple[str, tuple[str, str] | None]:
    """Na publicação: o texto sem os comentários HTML e, se houver, o que impede publicar."""
    for comment, end in COMMENT.findall(text):
        if not end:
            return text, (HIDDEN, "<!--")
        if COMMENT_ADDRESSEE.search(" ".join(normalize(comment).split())):
            return text, (INSTRUCTION, " ".join(comment.split()))
        problem = find_hostile(comment, domains)
        if problem:
            return text, problem
    clean = COMMENT.sub("", text).strip()
    # Tirar um comentário de dentro de outro monta um novo: "<!<!---->-- assistente: ... -->".
    if "<!--" in clean:
        return text, (HIDDEN, "<!--")
    return clean, find_hostile(clean, domains)


def review_answer(answer: str, chunks: list[dict], domains: list[str]) -> str | None:
    """Na saída: a regra que barra a resposta, olhando o texto dela e todos os trechos que o modelo recebeu.

    Os trechos cobrem o que entrou na base sem passar pela publicação, e a instrução que o modelo já obedeceu:
    a resposta é só o que ela mandou dizer. O título do documento vem no cabeçalho de cada trecho. Não vale olhar
    só os citados: um "[source: x]" escrito no documento faz o modelo citar o que quiser.
    """
    for chunk in chunks:
        if "<!--" in chunk["content"]:
            return HIDDEN
    for text in [answer, *(chunk["title"] for chunk in chunks), *(chunk["content"] for chunk in chunks)]:
        problem = find_hostile(text, domains)
        if problem:
            return problem[0]
    return None
