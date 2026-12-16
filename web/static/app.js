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
    const selo = document.getElementById("selo-ambiente");
    if (!selo) return;
    try {
      const saude = await api("/saude");
      selo.textContent = String(saude.ambiente).toUpperCase();
      if (saude.ambiente === "sandbox") selo.classList.add("sandbox");
    } catch (e) {
      selo.textContent = "SEM CONEXÃO";
    }
  }

  // ---------------------------------------------------------------- departamento

  const BOAS_VINDAS =
    "Olá! Para eu localizar o comprovante mais rápido, informe no pedido a data, " +
    "o valor e o favorecido (ou uma descrição do pagamento).";

  function iniciarDepartamento() {
    const seletor = document.getElementById("solicitante");
    const chat = document.getElementById("chat");
    const areaOpcoes = document.getElementById("opcoes");
    const status = document.getElementById("status-conversa");
    const erro = document.getElementById("erro");
    const formulario = document.getElementById("formulario");
    const texto = document.getElementById("texto");
    const enviar = document.getElementById("enviar");
    let conversa = null;

    function solicitanteId() {
      return seletor.value;
    }

    function mostrarErro(mensagem) {
      erro.textContent = mensagem || "";
    }

    function desenhar() {
      limpar(chat);
      chat.appendChild(el("div", { classe: "msg guia", texto: BOAS_VINDAS }));
      if (conversa) {
        conversa.mensagens.forEach(function (m) {
          chat.appendChild(el("div", { classe: "msg " + m.papel, texto: m.texto }));
        });
      }
      chat.scrollTop = chat.scrollHeight;

      limpar(areaOpcoes);
      if (conversa && conversa.status === "aguardando") {
        conversa.opcoes.forEach(function (op) {
          const rotulo = dataBR(op.data) + " · " + brl(op.valor);
          const chip = el("button", { classe: "chip", texto: rotulo, attrs: { type: "button" } });
          chip.addEventListener("click", function () {
            escolher(op.indice);
          });
          areaOpcoes.appendChild(chip);
        });
      }

      const estado = conversa ? conversa.status : "nova";
      status.textContent = estado;
      status.className = "status status-" + estado;
      const bloqueado = conversa !== null && conversa.status !== "aguardando";
      texto.disabled = bloqueado;
      enviar.disabled = bloqueado;
    }

    async function executar(acao) {
      mostrarErro("");
      enviar.disabled = true;
      try {
        conversa = await acao();
      } catch (e) {
        mostrarErro(e.message);
      }
      desenhar();
    }

    function escolher(indice) {
      executar(function () {
        return api("/conversas/" + encodeURIComponent(conversa.id_conversa) + "/escolher", {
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
      executar(function () {
        if (conversa === null) {
          return api("/pedidos", {
            metodo: "POST",
            corpo: { solicitante_id: solicitanteId(), texto: conteudo },
          });
        }
        return api("/conversas/" + encodeURIComponent(conversa.id_conversa) + "/mensagens", {
          metodo: "POST",
          corpo: { texto: conteudo, solicitante_id: solicitanteId() },
        });
      });
    });

    function reiniciar() {
      conversa = null;
      mostrarErro("");
      texto.value = "";
      desenhar();
    }

    document.getElementById("nova").addEventListener("click", reiniciar);
    seletor.addEventListener("change", reiniciar);

    async function recarregarConversa() {
      if (!conversa) return;
      try {
        conversa = await api("/conversas/" + encodeURIComponent(conversa.id_conversa));
        desenhar();
      } catch (e) {
        mostrarErro(e.message);
      }
    }

    abrirWS(
      function (evento) {
        if (
          conversa &&
          evento.tipo === "notificacao_solicitante" &&
          evento.id_pedido === conversa.id_pedido
        ) {
          recarregarConversa();
        }
      },
      function (aberto) {
        // eventos emitidos com o WS fora do ar não voltam: ao reconectar, relê a conversa
        if (aberto) recarregarConversa();
      }
    );

    api("/solicitantes")
      .then(function (itens) {
        itens.forEach(function (s) {
          seletor.appendChild(el("option", { texto: s.nome + " — " + s.area, attrs: { value: s.email } }));
        });
        desenhar();
      })
      .catch(function (e) {
        mostrarErro(e.message);
        desenhar();
      });
  }

  // ---------------------------------------------------------------- financeiro

  function iniciarFinanceiro() {
    const lista = document.getElementById("lista");
    const detalhe = document.getElementById("detalhe");
    const feed = document.getElementById("feed");
    const conexao = document.getElementById("conexao");
    const abas = Array.prototype.slice.call(document.querySelectorAll(".aba"));
    let aba = "aberto";
    let selecionado = null;

    function marcarAba() {
      abas.forEach(function (b) {
        b.classList.toggle("ativa", b.getAttribute("data-aba") === aba);
      });
    }

    let sequenciaLista = 0;

    // Busca primeiro e só então redesenha; recargas concorrentes (vários eventos do WS
    // seguidos) descartam a resposta velha em vez de acrescentar itens duplicados.
    async function carregarLista() {
      const minha = ++sequenciaLista;
      const nos = [];
      try {
        if (aba === "aliases") {
          const aliases = await api("/financeiro/aliases");
          if (aliases.length === 0) nos.push(el("li", { classe: "vazio", texto: "Nenhum apelido confirmado." }));
          aliases.forEach(function (a) {
            nos.push(
              el("li", { classe: "item" }, [
                el("strong", { texto: a.alias_original + " → " + a.fornecedor }),
                el("small", { texto: "confirmado por " + a.confirmado_por }),
              ])
            );
          });
        } else {
          const itens = await api("/financeiro/escalados?status=" + encodeURIComponent(aba));
          if (itens.length === 0) nos.push(el("li", { classe: "vazio", texto: "Nada por aqui." }));
          itens.forEach(function (it) {
            const li = el("li", { classe: "item" + (it.id_escalonamento === selecionado ? " ativo" : "") }, [
              el("strong", { texto: it.id_pedido + " · " + (it.area || "—") }),
              el("small", { texto: it.regra + " — " + it.motivo }),
            ]);
            li.addEventListener("click", function () {
              abrirDetalhe(it.id_escalonamento);
            });
            nos.push(li);
          });
        }
      } catch (e) {
        nos.push(el("li", { classe: "erro", texto: e.message }));
      }
      if (minha !== sequenciaLista) return;
      limpar(lista);
      nos.forEach(function (n) {
        lista.appendChild(n);
      });
    }

    function campo(dl, rotulo, valor) {
      dl.appendChild(el("dt", { texto: rotulo }));
      dl.appendChild(el("dd", { texto: valor === null || valor === undefined || valor === "" ? "—" : valor }));
    }

    function bloco(titulo, conteudo) {
      return [el("strong", { texto: titulo }), el("div", { classe: "bloco", texto: conteudo || "—" })];
    }

    function desenharDetalhe(item) {
      limpar(detalhe);
      const dl = el("dl");
      campo(dl, "Área", item.area);
      campo(dl, "Solicitante", item.solicitante_id);
      campo(dl, "Regra", item.regra);
      campo(dl, "Motivo", item.motivo);
      campo(dl, "Ação sugerida", item.acao_sugerida);
      detalhe.appendChild(dl);
      bloco("Pedido", item.texto_pedido).forEach(function (n) { detalhe.appendChild(n); });
      bloco("Rastro", item.rastro).forEach(function (n) { detalhe.appendChild(n); });
      bloco("Resumo do copiloto", item.resumo_copiloto).forEach(function (n) { detalhe.appendChild(n); });
      bloco("Rascunho do copiloto", item.rascunho_copiloto).forEach(function (n) { detalhe.appendChild(n); });

      if (item.status === "resolvido") {
        const r = el("dl");
        campo(r, "Resolvido por", item.resolvido_por);
        campo(r, "Ação", item.acao_financeiro);
        campo(r, "Protocolo", item.protocolo);
        campo(r, "Justificativa", item.justificativa);
        detalhe.appendChild(el("h2", { texto: "Resolução" }));
        detalhe.appendChild(r);
        return;
      }
      detalhe.appendChild(el("h2", { texto: "Resolver" }));
      detalhe.appendChild(formularioResolucao(item));
    }

    function formularioResolucao(item) {
      const form = el("form", { classe: "resolucao" });
      const msg = el("p", { classe: "erro", attrs: { role: "alert" } });

      const resolvidoPor = el("input", { attrs: { type: "text", name: "resolvido_por", required: "required" } });
      form.appendChild(el("label", { texto: "Resolvido por (obrigatório)" }, [resolvidoPor]));

      const justificativa = el("textarea", { attrs: { name: "justificativa", rows: "2" } });
      form.appendChild(el("label", { texto: "Justificativa" }, [justificativa]));

      const acoes = el("div", { classe: "opcoes-acao" });
      const encerrar = el("input", { attrs: { type: "radio", name: "acao", value: "encerrar", checked: "checked" } });
      acoes.appendChild(el("label", {}, [encerrar, el("span", { texto: "Encerrar sem envio" })]));

      let protocolo = null;
      let alias = null;
      let enviarRadio = null;
      // Espelha a trava do backend: sem permissão, a opção "enviar" nem existe na tela.
      if (item.pode_enviar === true) {
        enviarRadio = el("input", { attrs: { type: "radio", name: "acao", value: "enviar" } });
        acoes.appendChild(el("label", {}, [enviarRadio, el("span", { texto: "Enviar" })]));
        protocolo = el("input", { attrs: { type: "text", name: "protocolo" } });
        alias = el("input", { attrs: { type: "text", name: "alias_aprendido" } });
      }
      form.appendChild(acoes);
      if (protocolo && alias) {
        form.appendChild(el("label", { texto: "Protocolo (para enviar)" }, [protocolo]));
        form.appendChild(el("label", { texto: "Apelido a aprender (opcional)" }, [alias]));
      } else {
        form.appendChild(
          el("div", { classe: "aviso", texto: "Sem permissão: este caso só pode ser encerrado." })
        );
      }

      form.appendChild(el("button", { classe: "botao", texto: "Resolver", attrs: { type: "submit" } }));
      form.appendChild(msg);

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
          justificativa: justificativa.value.trim(),
        };
        if (protocolo && protocolo.value.trim()) corpo.protocolo = protocolo.value.trim();
        if (alias && alias.value.trim()) corpo.alias_aprendido = alias.value.trim();
        try {
          const atualizado = await api(
            "/financeiro/escalados/" + encodeURIComponent(item.id_escalonamento) + "/resolver",
            { metodo: "POST", corpo: corpo }
          );
          desenharDetalhe(atualizado);
          carregarLista();
        } catch (e) {
          msg.textContent = e.message;
        }
      });
      return form;
    }

    async function abrirDetalhe(id) {
      selecionado = id;
      try {
        desenharDetalhe(await api("/financeiro/escalados/" + encodeURIComponent(id)));
      } catch (e) {
        limpar(detalhe);
        detalhe.appendChild(el("p", { classe: "erro", texto: e.message }));
      }
      carregarLista();
    }

    function registrarEvento(ev) {
      const partes = [ev.tipo, ev.departamento, ev.no, ev.regra, ev.uso_llm ? "LLM" : "", ev.detalhe];
      const linha = el("li", { classe: "evento " + ev.tipo }, [
        el("strong", { texto: hora(ev.timestamp) + " · " + ev.tipo }),
        el("div", { texto: partes.slice(1).filter(Boolean).join(" · ") }),
      ]);
      feed.insertBefore(linha, feed.firstChild);
      while (feed.children.length > 100) feed.removeChild(feed.lastChild);
    }

    abas.forEach(function (b) {
      b.addEventListener("click", function () {
        aba = b.getAttribute("data-aba");
        marcarAba();
        carregarLista();
      });
    });

    abrirWS(
      function (evento) {
        registrarEvento(evento);
        if (evento.tipo === "escalado_financeiro" || evento.tipo === "notificacao_solicitante") {
          carregarLista();
        }
      },
      function (aberto) {
        conexao.textContent = aberto ? "ao vivo" : "reconectando…";
        conexao.className = "conexao " + (aberto ? "conexao-on" : "conexao-off");
        if (aberto) carregarLista(); // recupera o que mudou enquanto o WS estava fora do ar
      }
    );

    marcarAba();
    carregarLista();
  }

  // ---------------------------------------------------------------- partida

  carregarSelo();
  const pagina = document.body.getAttribute("data-pagina");
  if (pagina === "departamento") iniciarDepartamento();
  else if (pagina === "financeiro") iniciarFinanceiro();
})();
