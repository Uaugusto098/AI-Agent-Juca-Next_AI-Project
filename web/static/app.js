/* Interface Web do Agente de Comprovantes.
 *
 * Vanilla, sem dependências, funciona offline. Toda decisão (permissão, mascaramento,
 * desambiguação, pode_enviar) vem pronta do backend; aqui só se renderiza e se envia.
 * Textos dinâmicos entram sempre via textContent / nós DOM.
 */
(function () {
  "use strict";

  // ---------------------------------------------------------------- utilidades

  function el(tag, opcoes, filhos) {
    const no = document.createElement(tag);
    const o = opcoes || {};
    if (o.classe) no.className = o.classe;
    if (o.texto !== undefined && o.texto !== null) no.textContent = String(o.texto);
    if (o.attrs) {
      Object.keys(o.attrs).forEach(function (k) {
        no.setAttribute(k, o.attrs[k]);
      });
    }
    (filhos || []).forEach(function (f) {
      if (f) no.appendChild(f);
    });
    return no;
  }

  function limpar(no) {
    while (no.firstChild) no.removeChild(no.firstChild);
  }

  async function api(caminho, opcoes) {
    const o = opcoes || {};
    const pedido = { method: o.metodo || "GET", headers: {} };
    if (o.corpo !== undefined) {
      pedido.headers["Content-Type"] = "application/json";
      pedido.body = JSON.stringify(o.corpo);
    }
    const resposta = await fetch(window.location.origin + caminho, pedido);
    let dados = null;
    try {
      dados = await resposta.json();
    } catch (e) {
      dados = null;
    }
    if (!resposta.ok) {
      const detalhe = dados && dados.detail !== undefined ? dados.detail : resposta.statusText;
      throw new Error(typeof detalhe === "string" ? detalhe : JSON.stringify(detalhe));
    }
    return dados;
  }

  const formatoBRL = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

  function brl(valor) {
    return formatoBRL.format(Number(valor));
  }

  function dataBR(iso) {
    const p = String(iso).slice(0, 10).split("-");
    return p.length === 3 ? p[2] + "/" + p[1] + "/" + p[0] : String(iso);
  }

  function hora(iso) {
    const t = String(iso || "");
    return t.length >= 19 ? t.slice(11, 19) : t;
  }

  function semAcento(texto) {
    return String(texto || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  function abrirWS(aoEvento, aoEstado) {
    const url =
      (window.location.protocol === "https:" ? "wss:" : "ws:") +
      "//" +
      window.location.host +
      "/ws/eventos";
    function conectar() {
      const ws = new WebSocket(url);
      ws.onopen = function () {
        aoEstado(true);
      };
      ws.onclose = function () {
        aoEstado(false);
        window.setTimeout(conectar, 2000);
      };
      ws.onerror = function () {
        ws.close();
      };
      ws.onmessage = function (m) {
        try {
          aoEvento(JSON.parse(m.data));
        } catch (e) {
          /* mensagem fora do contrato: ignora */
        }
      };
    }
    conectar();
  }

  async function carregarSelo() {
    const selos = document.querySelectorAll("#selo-ambiente, .selo-ambiente");
    const seloLlm = document.getElementById("selo-llm");
    if (selos.length === 0 && !seloLlm) return;
    let rotulo = "SEM CONEXÃO";
    let rotuloLlm = "LLM: —";
    let sandbox = false;
    let llmAtiva = false;
    try {
      const saude = await api("/saude");
      rotulo = String(saude.ambiente).toUpperCase();
      sandbox = saude.ambiente === "sandbox";
      llmAtiva = saude.com_llm === true;
      rotuloLlm = llmAtiva ? "LLM: ATIVA" : "LLM: DESLIGADA";
    } catch (e) {
      /* mantém o rótulo de falha */
    }
    Array.prototype.forEach.call(selos, function (selo) {
      selo.textContent = rotulo;
      if (sandbox) selo.classList.add("sandbox");
    });
    if (seloLlm) {
      seloLlm.textContent = rotuloLlm;
      if (llmAtiva) seloLlm.classList.add("ativa");
    }
  }

  // ---------------------------------------------------------------- tradução humana
  // Nenhum código interno chega à tela: tudo passa por estas tabelas.

  const NOS = {
    "identificar": "Identificação do solicitante",
    "extrair": "Leitura do pedido",
    "verificar_info": "Dados mínimos",
    "buscar": "Busca na base",
    "permissao": "Verificação de permissão",
    "ambiguidade": "Checagem de ambiguidade",
    "responder": "Emissão do comprovante",
  };

  const TIPOS_EVENTO = {
    "no_grafo": "Etapa do agente",
    "escalado_financeiro": "Novo caso escalado",
    "notificacao_solicitante": "Retorno ao departamento",
  };

  const REGRAS = {
    "regra_1_folha_restrito": "Folha de pagamento (restrito)",
    "regra_2_area_dona": "Pagamento de outra área",
    "regra_3_mais_de_um_pagamento": "Mais de um pagamento",
    "regra_5_sem_comprovante": "Comprovante não encontrado",
    "regra_6_informacao_minima": "Informação insuficiente",
    "solicitante_desconhecido": "Solicitante não identificado",
    "caso_inedito": "Caso fora do padrão",
    "envio_permitido": "Envio autorizado",
    "resolucao_financeiro": "Resolvido pelo Financeiro",
    "cortesia": "Cortesia (sem pedido)",
  };

  const ACOES = {
    "enviar": "Enviar",
    "escalar": "Escalar ao financeiro",
    "pedir_informacao": "Pedir informação",
    "encerrar": "Encerrar sem envio",
    "encerrar_sem_envio": "Encerrar sem enviar",
    "localizar_e_enviar": "Localizar o pagamento e enviar",
  };

  const ORIGENS = { "llm": "LLM", "template": "Template" };

  const STATUS = {
    "nova": "Nova",
    "aguardando": "Aguardando você",
    "escalada": "Escalada ao financeiro",
    "concluida": "Concluída",
  };

  function traduzir(tabela, codigo, padrao) {
    return Object.prototype.hasOwnProperty.call(tabela, codigo) ? tabela[codigo] : padrao;
  }

  // Só códigos de regra entram aqui; nós do grafo são traduzidos apenas nos campos estruturados.
  // Troca qualquer código conhecido por rótulo legível; o que sobrar de regra_* vira texto genérico.
  function humanizar(texto) {
    let t = String(texto === null || texto === undefined ? "" : texto);
    Object.keys(REGRAS).forEach(function (codigo) {
      // palavras comuns isoladas (ex.: "cortesia") não são trocadas no meio de frases
      if (!codigo.includes("_")) return;
      t = t.replace(new RegExp("\\b" + codigo + "\\b", "g"), REGRAS[codigo]);
    });
    t = t.replace(/regra_\w+/g, "regra da política");
    t = t.replace(/\b(pedir_informacao|escalar|enviar)\s*\(([^)]*)\)/g, function (m, acao, motivo) {
      return traduzir(ACOES, acao, "Decisão") + " — " + motivo;
    });
    return t;
  }

  // ---------------------------------------------------------------- departamento

  const BOAS_VINDAS =
    "Olá! Para eu localizar o comprovante mais rápido, informe no pedido a data, " +
    "o valor e o favorecido (ou uma descrição do pagamento).";

  function ehFinancas(area) {
    const n = semAcento(area).trim().toLowerCase();
    return n === "financas" || n === "financeiro";
  }

  function iniciarDepartamento() {
    const seletor = document.getElementById("solicitante");
    const chat = document.getElementById("chat");
    const areaOpcoes = document.getElementById("opcoes");
    const status = document.getElementById("status-conversa");
    const erro = document.getElementById("erro");
    const formulario = document.getElementById("formulario");
    const texto = document.getElementById("texto");
    const enviar = document.getElementById("enviar");
    // Histórico contínuo da sessão: ids de pedido em ordem + a última versão de cada conversa.
    const historico = [];
    const conversasPorPedido = new Map();

    function solicitanteId() {
      return seletor.value;
    }

    function conversaAtiva() {
      return historico.length > 0 ? conversasPorPedido.get(historico[historico.length - 1]) : null;
    }

    function guardar(conversa) {
      if (!conversasPorPedido.has(conversa.id_pedido)) historico.push(conversa.id_pedido);
      conversasPorPedido.set(conversa.id_pedido, conversa);
    }

    function mostrarErro(mensagem) {
      erro.textContent = mensagem || "";
    }

    function desenhar() {
      limpar(chat);
      chat.appendChild(el("div", { classe: "msg guia", texto: BOAS_VINDAS }));
      historico.forEach(function (idPedido, i) {
        const c = conversasPorPedido.get(idPedido);
        if (i > 0) chat.appendChild(el("div", { classe: "separador", texto: "Nova solicitação" }));
        c.mensagens.forEach(function (m) {
          chat.appendChild(el("div", { classe: "msg " + m.papel, texto: m.texto }));
        });
      });
      chat.scrollTop = chat.scrollHeight;

      const ativa = conversaAtiva();
      limpar(areaOpcoes);
      if (ativa && ativa.status === "aguardando") {
        ativa.opcoes.forEach(function (op) {
          const rotulo = dataBR(op.data) + " · " + brl(op.valor);
          const chip = el("button", { classe: "chip", texto: rotulo, attrs: { type: "button" } });
          chip.addEventListener("click", function () {
            const grupo = Array.prototype.slice.call(areaOpcoes.querySelectorAll(".chip"));
            grupo.forEach(function (c) {
              c.disabled = true;
            });
            escolher(op.indice).finally(function () {
              grupo.forEach(function (c) {
                c.disabled = false;
              });
            });
          });
          areaOpcoes.appendChild(chip);
        });
      }

      const estado = ativa ? ativa.status : "nova";
      status.textContent = traduzir(STATUS, estado, estado);
      status.className = "status status-" + estado;
      const semSolicitante = !solicitanteId();
      texto.disabled = semSolicitante;
      enviar.disabled = semSolicitante;
    }

    async function executar(acao, restaurar) {
      mostrarErro("");
      enviar.disabled = true;
      try {
        guardar(await acao());
      } catch (e) {
        mostrarErro(e.message);
        if (restaurar && !texto.value) texto.value = restaurar;
      }
      desenhar();
    }

    function escolher(indice) {
      const ativa = conversaAtiva();
      if (!ativa) return Promise.resolve();
      return executar(function () {
        return api("/conversas/" + encodeURIComponent(ativa.id_conversa) + "/escolher", {
          metodo: "POST",
          corpo: { indice: indice, solicitante_id: solicitanteId() },
        });
      });
    }

    formulario.addEventListener("submit", function (ev) {
      ev.preventDefault();
      const conteudo = texto.value.trim();
      if (!conteudo || !solicitanteId()) return;
      texto.value = "";
      // Só roteia: conversa aguardando continua; qualquer outra situação abre um novo pedido.
      const ativa = conversaAtiva();
      const continua = ativa !== null && ativa.status === "aguardando";
      executar(function () {
        if (continua) {
          return api("/conversas/" + encodeURIComponent(ativa.id_conversa) + "/mensagens", {
            metodo: "POST",
            corpo: { texto: conteudo, solicitante_id: solicitanteId() },
          });
        }
        return api("/pedidos", {
          metodo: "POST",
          corpo: { solicitante_id: solicitanteId(), texto: conteudo },
        });
      }, conteudo);
    });

    function reiniciar() {
      historico.length = 0;
      conversasPorPedido.clear();
      mostrarErro("");
      texto.value = "";
      desenhar();
    }

    document.getElementById("limpar").addEventListener("click", reiniciar);
    seletor.addEventListener("change", reiniciar);

    async function recarregarConversa(idPedido) {
      const atual = conversasPorPedido.get(idPedido);
      if (!atual) return;
      try {
        guardar(await api("/conversas/" + encodeURIComponent(atual.id_conversa)));
        desenhar();
      } catch (e) {
        mostrarErro(e.message);
      }
    }

    function recarregarAbertas() {
      historico.slice().forEach(function (idPedido) {
        const c = conversasPorPedido.get(idPedido);
        if (c && c.status !== "concluida") recarregarConversa(idPedido);
      });
    }

    abrirWS(
      function (evento) {
        if (evento.tipo !== "notificacao_solicitante") return;
        // Resposta do Financeiro a qualquer pedido da sessão entra no histórico.
        if (conversasPorPedido.has(evento.id_pedido)) {
          recarregarConversa(evento.id_pedido);
        } else if (String(evento.id_pedido).indexOf("*") !== -1) {
          // o evento mascara ids com 5+ dígitos seguidos: sem como casar, relê as conversas abertas
          recarregarAbertas();
        }
      },
      function (aberto) {
        // eventos emitidos com o WS fora do ar não voltam: ao reconectar, relê o que ainda estava aberto
        if (aberto) recarregarAbertas();
      }
    );

    api("/solicitantes")
      .then(function (itens) {
        // Finanças só tem exceção para folha: vai ao fim da lista, com o papel explícito.
        const comuns = itens.filter(function (s) {
          return !ehFinancas(s.area);
        });
        const financas = itens.filter(function (s) {
          return ehFinancas(s.area);
        });
        comuns.forEach(function (s) {
          seletor.appendChild(el("option", { texto: s.nome + " — " + s.area, attrs: { value: s.email } }));
        });
        financas.forEach(function (s) {
          seletor.appendChild(
            el("option", { texto: s.nome + " — Finanças (exceção: apenas folha)", attrs: { value: s.email } })
          );
        });
        desenhar();
      })
      .catch(function (e) {
        mostrarErro(e.message);
        desenhar();
      });
  }

  // ---------------------------------------------------------------- financeiro

  const MSG_SEM_ESCALADO_ELEGIVEL =
    "Selecione primeiro, na aba Escalados, um caso aberto que permita envio.";
  const PADRAO_PROTOCOLO = /PAG-\d{4}-\d{6}/;

  function iniciarFinanceiro() {
    const lista = document.getElementById("lista");
    const detalhe = document.getElementById("detalhe");
    const feed = document.getElementById("feed");
    const conexao = document.getElementById("conexao");
    const listaAliases = document.getElementById("lista-aliases");
    const tabelaBase = document.getElementById("tabela-base");
    const buscaTermo = document.getElementById("busca-termo");
    const contextoBase = document.getElementById("contexto-base");
    const msgBase = document.getElementById("msg-base");
    const abasPrincipais = Array.prototype.slice.call(
      document.querySelectorAll("button[data-painel]")
    );
    const paineis = Array.prototype.slice.call(document.querySelectorAll("section[data-painel]"));
    const abasFiltro = Array.prototype.slice.call(document.querySelectorAll("button[data-filtro]"));
    let painel = "escalados";
    let filtro = "aberto";
    let selecionado = null;
    let itemAtual = null;
    let temporizadorBusca = null;

    // ---- abas principais

    function trocarPainel(nome) {
      painel = nome;
      abasPrincipais.forEach(function (b) {
        const ativa = b.getAttribute("data-painel") === nome;
        b.classList.toggle("ativa", ativa);
        b.setAttribute("aria-selected", ativa ? "true" : "false");
      });
      paineis.forEach(function (p) {
        p.hidden = p.getAttribute("data-painel") !== nome;
      });
      if (nome === "base") buscarBase();
      if (nome === "aliases") carregarAliases();
    }

    function marcarFiltro() {
      abasFiltro.forEach(function (b) {
        b.classList.toggle("ativa", b.getAttribute("data-filtro") === filtro);
      });
    }

    // ---- fila de escalados

    let sequenciaLista = 0;

    // Busca primeiro e só então redesenha; recargas concorrentes (vários eventos do WS
    // seguidos) descartam a resposta velha em vez de acrescentar itens duplicados.
    async function carregarLista() {
      const minha = ++sequenciaLista;
      const nos = [];
      try {
        const itens = await api("/financeiro/escalados?status=" + encodeURIComponent(filtro));
        if (itens.length === 0) nos.push(el("li", { classe: "vazio", texto: "Nada por aqui." }));
        itens.forEach(function (it) {
          const motivo =
            traduzir(REGRAS, it.regra, "Motivo não classificado") + " — " + humanizar(it.motivo);
          const li = el("li", { classe: "item" + (it.id_escalonamento === selecionado ? " ativo" : "") }, [
            el("strong", { texto: it.id_pedido + " · " + (it.area || "—") }),
            el("small", { texto: motivo }),
          ]);
          li.addEventListener("click", function () {
            abrirDetalhe(it.id_escalonamento);
          });
          nos.push(li);
        });
      } catch (e) {
        nos.push(el("li", { classe: "erro", texto: e.message }));
      }
      if (minha !== sequenciaLista) return;
      limpar(lista);
      nos.forEach(function (n) {
        lista.appendChild(n);
      });
    }

    // ---- apelidos

    let sequenciaAliases = 0;

    async function carregarAliases() {
      const minha = ++sequenciaAliases;
      const nos = [];
      try {
        const aliases = await api("/financeiro/aliases");
        if (aliases.length === 0) nos.push(el("li", { classe: "vazio", texto: "Nenhum apelido confirmado." }));
        aliases.forEach(function (a) {
          nos.push(
            el("li", { classe: "item sem-clique" }, [
              el("strong", { texto: a.alias_original + " → " + a.fornecedor }),
              el("small", { texto: "confirmado por " + a.confirmado_por }),
            ])
          );
        });
      } catch (e) {
        nos.push(el("li", { classe: "erro", texto: e.message }));
      }
      if (minha !== sequenciaAliases) return;
      limpar(listaAliases);
      nos.forEach(function (n) {
        listaAliases.appendChild(n);
      });
    }

    // ---- base de comprovantes

    let sequenciaBase = 0;

    function celula(conteudo) {
      return el("td", { texto: conteudo === null || conteudo === undefined || conteudo === "" ? "—" : conteudo });
    }

    function linhaBase(p) {
      const area = el("td", { texto: (p.area_dona || "—") + " · " + p.centro_custo }, [
        p.restrito === true ? el("span", { classe: "selo-restrito", texto: "Restrito" }) : null,
      ]);
      const usar = el("button", {
        classe: "botao secundario pequeno",
        texto: "Usar protocolo",
        attrs: { type: "button" },
      });
      usar.addEventListener("click", function () {
        usarProtocolo(p.protocolo);
      });
      return el("tr", {}, [
        celula(p.protocolo),
        celula(p.fornecedor),
        celula(dataBR(p.data)),
        celula(brl(p.valor)),
        area,
        celula(p.forma),
        celula(p.conta_mascarada),
        el("td", {}, [usar]),
      ]);
    }

    function linhaMensagem(classe, mensagem) {
      return el("tr", {}, [el("td", { classe: classe, texto: mensagem, attrs: { colspan: "8" } })]);
    }

    async function buscarBase() {
      const minha = ++sequenciaBase;
      const termo = buscaTermo.value.trim();
      const linhas = [];
      try {
        const itens = await api(
          "/financeiro/pagamentos?q=" + encodeURIComponent(termo) + "&limite=50"
        );
        if (itens.length === 0) linhas.push(linhaMensagem("vazio", "Nenhum pagamento encontrado."));
        itens.forEach(function (p) {
          linhas.push(linhaBase(p));
        });
      } catch (e) {
        linhas.push(linhaMensagem("erro", e.message));
      }
      if (minha !== sequenciaBase) return;
      limpar(tabelaBase);
      linhas.forEach(function (l) {
        tabelaBase.appendChild(l);
      });
    }

    buscaTermo.addEventListener("input", function () {
      window.clearTimeout(temporizadorBusca);
      temporizadorBusca = window.setTimeout(buscarBase, 300);
    });

    // A trava real é do backend; aqui só se evita oferecer o atalho a quem não pode receber envio.
    function usarProtocolo(protocolo) {
      if (itemAtual && itemAtual.status === "aberto" && itemAtual.pode_enviar === true) {
        msgBase.textContent = "";
        trocarPainel("escalados");
        desenharDetalhe(itemAtual, protocolo);
      } else {
        msgBase.textContent = MSG_SEM_ESCALADO_ELEGIVEL;
      }
    }

    function pesquisarNaBase(item) {
      const achado = PADRAO_PROTOCOLO.exec(item.texto_pedido || "");
      buscaTermo.value = achado ? achado[0] : "";
      contextoBase.textContent = "Pedido em análise: " + (item.texto_pedido || "—");
      contextoBase.hidden = false;
      msgBase.textContent = "";
      trocarPainel("base");
    }

    // ---- detalhe do escalado

    function campo(dl, rotulo, valor) {
      dl.appendChild(el("dt", { texto: rotulo }));
      dl.appendChild(el("dd", { texto: valor === null || valor === undefined || valor === "" ? "—" : valor }));
    }

    function bloco(titulo, conteudo) {
      return [el("strong", { texto: titulo }), el("div", { classe: "bloco", texto: conteudo || "—" })];
    }

    function passosDoRastro(rastro) {
      const passos = String(rastro || "")
        .split("->")
        .map(function (p) {
          return p.trim();
        })
        .filter(Boolean);
      const ol = el("ol", { classe: "passos" });
      if (passos.length === 0) ol.appendChild(el("li", { texto: "Sem etapas registradas." }));
      passos.forEach(function (no) {
        ol.appendChild(el("li", { texto: traduzir(NOS, no, "Etapa do agente") }));
      });
      return [el("strong", { texto: "Rastro do atendimento" }), ol];
    }

    function desenharDetalhe(item, protocoloInicial) {
      itemAtual = item;
      limpar(detalhe);
      const dl = el("dl");
      campo(dl, "Área", item.area);
      campo(dl, "Solicitante", item.solicitante_id);
      campo(dl, "Motivo", traduzir(REGRAS, item.regra, "Motivo não classificado"));
      campo(dl, "Detalhe", humanizar(item.motivo));
      campo(dl, "Ação sugerida", traduzir(ACOES, item.acao_sugerida, "—"));
      detalhe.appendChild(dl);
      bloco("Pedido", item.texto_pedido).forEach(function (n) { detalhe.appendChild(n); });
      passosDoRastro(item.rastro).forEach(function (n) { detalhe.appendChild(n); });
      bloco("Resumo do copiloto", humanizar(item.resumo_copiloto)).forEach(function (n) { detalhe.appendChild(n); });
      bloco("Rascunho do copiloto", item.rascunho_copiloto).forEach(function (n) { detalhe.appendChild(n); });

      const pesquisar = el("button", {
        classe: "botao secundario",
        texto: "Pesquisar na base",
        attrs: { type: "button" },
      });
      pesquisar.addEventListener("click", function () {
        pesquisarNaBase(item);
      });
      detalhe.appendChild(pesquisar);

      if (item.status === "resolvido") {
        const r = el("dl");
        campo(r, "Resolvido por", item.resolvido_por);
        campo(r, "Ação", traduzir(ACOES, item.acao_financeiro, "—"));
        campo(r, "Protocolo", item.protocolo);
        campo(r, "Justificativa interna", item.justificativa);
        detalhe.appendChild(el("h2", { texto: "Resolução" }));
        detalhe.appendChild(r);
        return;
      }
      detalhe.appendChild(el("h2", { texto: "Resolver" }));
      detalhe.appendChild(formularioResolucao(item, protocoloInicial));
    }

    function formularioResolucao(item, protocoloInicial) {
      const form = el("form", { classe: "resolucao" });
      const msg = el("p", { classe: "erro", attrs: { role: "alert" } });

      const resolvidoPor = el("input", { attrs: { type: "text", name: "resolvido_por", required: "required" } });
      form.appendChild(el("label", { texto: "Resolvido por (obrigatório)" }, [resolvidoPor]));

      // Auditoria interna: nunca vai ao solicitante.
      const justificativa = el("textarea", { attrs: { name: "justificativa_interna", rows: "2" } });
      form.appendChild(el("label", { texto: "Justificativa interna (auditoria)" }, [justificativa]));

      const acoes = el("div", { classe: "opcoes-acao" });
      const encerrarAttrs = { type: "radio", name: "acao", value: "encerrar" };
      if (!protocoloInicial) encerrarAttrs.checked = "checked";
      const encerrar = el("input", { attrs: encerrarAttrs });
      acoes.appendChild(el("label", {}, [encerrar, el("span", { texto: "Encerrar sem envio" })]));

      let protocolo = null;
      let alias = null;
      let enviarRadio = null;
      let rotuloProtocolo = null;
      let rotuloAlias = null;
      let botaoAlias = null;
      // Espelha a trava do backend: sem permissão, a opção "enviar" nem existe na tela.
      if (item.pode_enviar === true) {
        const enviarAttrs = { type: "radio", name: "acao", value: "enviar" };
        if (protocoloInicial) enviarAttrs.checked = "checked";
        enviarRadio = el("input", { attrs: enviarAttrs });
        acoes.appendChild(el("label", {}, [enviarRadio, el("span", { texto: "Enviar" })]));
        protocolo = el("input", { attrs: { type: "text", name: "protocolo" } });
        if (protocoloInicial) protocolo.value = protocoloInicial;
        alias = el("input", { attrs: { type: "text", name: "alias_aprendido" } });
      }
      form.appendChild(acoes);
      const listaCandidatos = el("ul", { classe: "candidatos" });
      const notaAlias = el("div", { classe: "nota-info" });
      notaAlias.hidden = true;
      if (protocolo && alias) {
        rotuloProtocolo = el("label", { texto: "Protocolo (para enviar)" }, [protocolo]);
        rotuloAlias = el("label", { texto: "Apelido a aprender (opcional)" }, [alias]);
        botaoAlias = el("button", {
          classe: "botao secundario pequeno",
          texto: "Sugerir apelido",
          attrs: { type: "button" },
        });
        form.appendChild(rotuloProtocolo);
        form.appendChild(rotuloAlias);
        form.appendChild(botaoAlias);
        form.appendChild(listaCandidatos);
        form.appendChild(notaAlias);
      } else {
        form.appendChild(
          el("div", { classe: "aviso", texto: "Sem permissão: este caso só pode ser encerrado." })
        );
      }

      // Mensagem ao solicitante: pré-preenchida com o rascunho do copiloto. Com permissão, o rascunho
      // é um aviso de espera; ao marcar "Enviar", enquanto intacto, o campo esvazia e vale o
      // comprovante padrão do backend. Texto editado pelo analista nunca é sobrescrito.
      const rascunho = item.rascunho_copiloto || "";
      let mensagemIntacta = true;
      const mensagem = el("textarea", {
        attrs: { name: "mensagem_solicitante", rows: "5", maxlength: "1000" },
      });
      mensagem.addEventListener("input", function () {
        mensagemIntacta = false;
      });
      function ajustarMensagem() {
        if (!mensagemIntacta) return;
        mensagem.value = enviarRadio && enviarRadio.checked ? "" : rascunho;
      }
      // Protocolo, apelido e sugestão de apelido só valem com a ação "enviar" marcada.
      function sincronizarEnvio() {
        if (!enviarRadio) return;
        const ativo = enviarRadio.checked;
        [rotuloProtocolo, rotuloAlias, botaoAlias].forEach(function (n) {
          n.hidden = !ativo;
        });
        protocolo.disabled = !ativo;
        alias.disabled = !ativo;
        botaoAlias.disabled = !ativo;
        if (!ativo) {
          limpar(listaCandidatos);
          notaAlias.hidden = true;
        }
      }
      function aoTrocarAcao() {
        ajustarMensagem();
        sincronizarEnvio();
      }
      aoTrocarAcao();
      encerrar.addEventListener("change", aoTrocarAcao);
      if (enviarRadio) enviarRadio.addEventListener("change", aoTrocarAcao);
      form.appendChild(el("label", { texto: "Mensagem ao solicitante (editável)" }, [mensagem]));
      const botaoRascunho = el("button", {
        classe: "botao secundario pequeno",
        texto: "Sugerir rascunho",
        attrs: { type: "button" },
      });
      form.appendChild(botaoRascunho);
      const notaRascunho = el("div", { classe: "nota-info" });
      notaRascunho.hidden = true;
      form.appendChild(notaRascunho);
      form.appendChild(
        el("div", {
          classe: "nota-info",
          texto:
            "Em branco, vale o texto padrão. Protocolos, valores e contas são removidos; máximo de 5 linhas.",
        })
      );

      const botaoResolver = el("button", { classe: "botao", texto: "Resolver", attrs: { type: "submit" } });
      form.appendChild(botaoResolver);
      form.appendChild(msg);

      const rotaSugestao = "/financeiro/escalados/" + encodeURIComponent(item.id_escalonamento);

      // Sugestões só sob clique do analista; nada é enviado nem gravado aqui.
      botaoRascunho.addEventListener("click", async function () {
        msg.textContent = "";
        botaoRascunho.disabled = true;
        try {
          const r = await api(rotaSugestao + "/sugerir-rascunho", {
            metodo: "POST",
            corpo: { topicos_analista: justificativa.value.trim() },
          });
          mensagem.value = r.rascunho;
          mensagemIntacta = false;
          notaRascunho.textContent = "Origem do rascunho: " + traduzir(ORIGENS, r.origem, "Template");
          notaRascunho.hidden = false;
        } catch (e) {
          msg.textContent = e.message;
        } finally {
          botaoRascunho.disabled = false;
        }
      });

      if (botaoAlias) {
        botaoAlias.addEventListener("click", async function () {
          msg.textContent = "";
          botaoAlias.disabled = true;
          const seqDetalhe = sequenciaDetalhe;
          try {
            const r = await api(rotaSugestao + "/sugerir-alias", {
              metodo: "POST",
              corpo: { termo: alias.value.trim() || null },
            });
            if (seqDetalhe !== sequenciaDetalhe || !enviarRadio.checked) return;
            limpar(listaCandidatos);
            r.candidatos.slice(0, 5).forEach(function (c) {
              listaCandidatos.appendChild(
                el("li", { texto: c.fornecedor + " — pontuação " + Number(c.pontuacao).toFixed(1) })
              );
            });
            notaAlias.textContent =
              (r.candidatos.length === 0 ? "Nenhum candidato. " : "") +
              "A gravação só ocorre ao clicar em Resolver.";
            notaAlias.hidden = false;
          } catch (e) {
            if (seqDetalhe !== sequenciaDetalhe || !enviarRadio.checked) return;
            msg.textContent = e.message;
          } finally {
            sincronizarEnvio();
          }
        });
      }

      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        msg.textContent = "";
        const quem = resolvidoPor.value.trim();
        if (!quem) {
          msg.textContent = "Informe quem está resolvendo.";
          return;
        }
        const corpo = {
          acao_financeiro: enviarRadio && enviarRadio.checked ? "enviar" : "encerrar",
          resolvido_por: quem,
        };
        if (justificativa.value.trim()) corpo.justificativa_interna = justificativa.value.trim();
        if (mensagem.value.trim()) corpo.mensagem_solicitante = mensagem.value.trim();
        if (corpo.acao_financeiro === "enviar") {
          if (protocolo && protocolo.value.trim()) corpo.protocolo = protocolo.value.trim();
          if (alias && alias.value.trim()) corpo.alias_aprendido = alias.value.trim();
        }
        botaoResolver.disabled = true;
        try {
          const atualizado = await api(
            "/financeiro/escalados/" + encodeURIComponent(item.id_escalonamento) + "/resolver",
            { metodo: "POST", corpo: corpo }
          );
          desenharDetalhe(atualizado);
          carregarLista();
        } catch (e) {
          msg.textContent = e.message;
        } finally {
          botaoResolver.disabled = false;
        }
      });
      return form;
    }

    let sequenciaDetalhe = 0;

    async function abrirDetalhe(id) {
      const minhaSeq = ++sequenciaDetalhe;
      selecionado = id;
      contextoBase.hidden = true;
      try {
        const item = await api("/financeiro/escalados/" + encodeURIComponent(id));
        if (minhaSeq !== sequenciaDetalhe) return;
        desenharDetalhe(item);
      } catch (e) {
        if (minhaSeq !== sequenciaDetalhe) return;
        itemAtual = null;
        limpar(detalhe);
        detalhe.appendChild(el("p", { classe: "erro", texto: e.message }));
      }
      carregarLista();
    }

    // ---- feed ao vivo

    function registrarEvento(ev) {
      const tipo = traduzir(TIPOS_EVENTO, ev.tipo, "Evento");
      const etapa = ev.no ? traduzir(NOS, ev.no, "Etapa do agente") : "";
      const regra = ev.regra ? traduzir(REGRAS, ev.regra, "Motivo não classificado") : "";
      const texto = humanizar(ev.detalhe);
      const partes = [
        ev.departamento,
        etapa,
        regra && texto.indexOf(regra) === -1 ? regra : "",
        texto,
        ev.uso_llm ? "usou IA" : "",
      ];
      const linha = el("li", { classe: "evento " + ev.tipo }, [
        el("strong", { texto: hora(ev.timestamp) + " · " }, [el("span", { classe: "badge", texto: tipo })]),
        el("div", { texto: partes.filter(Boolean).join(" · ") }),
      ]);
      feed.insertBefore(linha, feed.firstChild);
      while (feed.children.length > 100) feed.removeChild(feed.lastChild);
    }

    // ---- ligações

    abasPrincipais.forEach(function (b) {
      b.addEventListener("click", function () {
        trocarPainel(b.getAttribute("data-painel"));
      });
    });

    abasFiltro.forEach(function (b) {
      b.addEventListener("click", function () {
        filtro = b.getAttribute("data-filtro");
        marcarFiltro();
        carregarLista();
      });
    });

    abrirWS(
      function (evento) {
        registrarEvento(evento);
        if (evento.tipo === "escalado_financeiro" || evento.tipo === "notificacao_solicitante") {
          carregarLista();
          if (painel === "aliases") carregarAliases();
        }
      },
      function (aberto) {
        conexao.textContent = aberto ? "ao vivo" : "reconectando…";
        conexao.className = "conexao " + (aberto ? "conexao-on" : "conexao-off");
        if (aberto) carregarLista(); // recupera o que mudou enquanto o WS estava fora do ar
      }
    );

    marcarFiltro();
    trocarPainel("escalados");
    carregarLista();
  }

  // ---------------------------------------------------------------- partida

  carregarSelo();
  const pagina = document.body.getAttribute("data-pagina");
  if (pagina === "departamento") iniciarDepartamento();
  else if (pagina === "financeiro") iniciarFinanceiro();
})();
