// FlexCast Escala — interface (sem build). Rotas por hash: #/agenda, #/minha, #/disponibilidade, #/equipe, #/config
'use strict';

const $app = document.getElementById('app');
let eu = null;
const DIAS = ['Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo'];
const NIVEIS = { 1: 'Nível 1 · iniciante', 2: 'Nível 2 · pleno', 3: 'Nível 3 · sênior' };

// ------------------------------------------------------------ utilidades
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
async function api(metodo, url, corpo) {
  const r = await fetch(url, {
    method: metodo, credentials: 'same-origin',
    headers: corpo !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: corpo !== undefined ? JSON.stringify(corpo) : undefined,
  });
  if (r.status === 401 && url !== '/api/login') { eu = null; mostrarLogin(); throw new Error('Sessão expirada.'); }
  const dados = await r.json().catch(() => ({}));
  if (!r.ok) {
    let msg = dados.detail;
    if (Array.isArray(msg)) msg = msg.map(d => d.msg).join('; ');
    throw new Error(msg || `Erro ${r.status}`);
  }
  return dados;
}
function toast(msg, erro = false) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = 'toast' + (erro ? ' err' : ''); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, erro ? 6000 : 3000);
}
async function tentar(fn) { try { return await fn(); } catch (e) { toast(e.message, true); } }
const hm = iso => iso.slice(11, 16);
const hojeISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
function somaDias(iso, n) { const d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); }
function dataLonga(iso) {
  const t = new Date(iso.slice(0, 10) + 'T12:00:00').toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' });
  return t.charAt(0).toUpperCase() + t.slice(1);
}
function whatsapp(tel, texto) {
  const n = String(tel || '').replace(/\D/g, '');
  if (!n) return '';
  const num = n.length <= 11 ? '55' + n : n;
  return `https://wa.me/${num}?text=${encodeURIComponent(texto)}`;
}
function modal(html, aoMontar) {
  const bg = document.createElement('div');
  bg.className = 'modal-bg';
  bg.innerHTML = `<div class="modal">${html}</div>`;
  bg.addEventListener('click', e => { if (e.target === bg) bg.remove(); });
  document.body.appendChild(bg);
  aoMontar?.(bg.querySelector('.modal'), () => bg.remove());
}

// ------------------------------------------------------------ login e navegação
function mostrarLogin() {
  document.getElementById('topbar').hidden = true;
  $app.innerHTML = `
    <div class="login">
      <img src="/static/img/logo-flexcast.png" alt="FlexCast">
      <h1>Escala de operadores</h1>
      <p class="muted">Agenda dos estúdios e quem opera cada gravação.</p>
      <form id="f">
        <div class="field"><label>E-mail</label><input name="email" type="email" autocomplete="username" required></div>
        <div class="field"><label>Senha</label><input name="senha" type="password" autocomplete="current-password" required></div>
        <div class="erro" id="erro"></div>
        <button class="btn" style="width:100%">Entrar</button>
      </form>
    </div>`;
  document.getElementById('f').onsubmit = async e => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      eu = await api('POST', '/api/login', { email: f.get('email'), senha: f.get('senha') });
      iniciar();
    } catch (err) { document.getElementById('erro').textContent = err.message; }
  };
}

function rotas() {
  const r = [['minha', 'Minha escala'], ['disponibilidade', 'Disponibilidade']];
  if (eu.papel === 'chefe') r.unshift(['agenda', 'Agenda']), r.push(['equipe', 'Equipe'], ['config', 'Configurações']);
  return r;
}

function iniciar() {
  document.getElementById('topbar').hidden = false;
  document.getElementById('quem').textContent = eu.nome;
  document.getElementById('sair').onclick = async () => { await api('POST', '/api/logout'); eu = null; location.hash = ''; mostrarLogin(); };
  navegar();
}

function navegar() {
  if (!eu) return;
  const lista = rotas();
  let atual = (location.hash.match(/^#\/(\w+)/) || [])[1];
  if (!lista.some(([k]) => k === atual)) atual = lista[0][0];
  document.getElementById('tabs').innerHTML = lista.map(([k, n]) => `<a href="#/${k}" class="${k === atual ? 'on' : ''}">${n}</a>`).join('');
  ({ agenda: telaAgenda, minha: telaMinha, disponibilidade: telaDisponibilidade, equipe: telaEquipe, config: telaConfig })[atual]();
}
window.addEventListener('hashchange', navegar);

// ------------------------------------------------------------ AGENDA (chefe)
let diaAgenda = hojeISO();

async function telaAgenda() {
  const m = location.hash.match(/data=(\d{4}-\d{2}-\d{2})/);
  if (m) diaAgenda = m[1];
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const d = await tentar(() => api('GET', `/api/agenda?data=${diaAgenda}`));
  if (!d) return;
  const ativos = d.agendamentos.filter(a => !a.cancelado);
  const semOp = ativos.filter(a => a.atribuicoes.length < a.operadores_necessarios).length;
  const sugeridas = ativos.reduce((n, a) => n + a.atribuicoes.filter(t => t.estado === 'sugerida').length, 0);
  const s = d.sync || {};
  $app.innerHTML = `
    <div class="toolbar">
      <button class="btn ghost" data-dia="-1">◀</button>
      <input type="date" id="dia" value="${diaAgenda}">
      <button class="btn ghost" data-dia="1">▶</button>
      <button class="btn ghost" id="hoje">Hoje</button>
      <span class="sp"></span>
      <button class="btn ghost" id="sync">↻ Puxar do Conexa</button>
      <button class="btn ghost" id="novo">+ Gravação fora do Conexa</button>
    </div>
    <h1>${esc(dataLonga(diaAgenda))}</h1>
    <div class="sync ${s.ultimo_erro ? 'err' : ''}">
      ${s.ultimo_erro ? '⚠ ' + esc(s.ultimo_erro) : s.ultima_sync ? `Conexa sincronizado às ${hm(s.ultima_sync)} · ${s.ultima_qtd} reserva(s) nos próximos dias` : 'Conexa ainda não sincronizado (configure em Configurações).'}
    </div>
    <div class="toolbar">
      <span class="chip">${ativos.length} gravação(ões)</span>
      ${semOp ? `<span class="chip y">${semOp} sem operador</span>` : ativos.length ? '<span class="chip g">todas com operador</span>' : ''}
      ${sugeridas ? `<span class="chip">${sugeridas} sugestão(ões) a confirmar</span>` : ''}
      <span class="sp"></span>
      <button class="btn ghost" id="distribuir">⚡ Sugerir operadores</button>
      <button class="btn ghost" id="refazer" title="Descarta as sugestões ainda não confirmadas e calcula de novo">Refazer sugestões</button>
      <button class="btn" id="confirmar" ${sugeridas ? '' : 'disabled'}>✓ Confirmar sugestões</button>
    </div>
    <div class="layout">
      <section id="lista">${d.agendamentos.length ? d.agendamentos.map(cardAgendamento).join('') : '<div class="vazio">Nenhuma gravação neste dia.</div>'}</section>
      <aside class="side card">
        <h3 style="margin-top:0">Equipe no dia</h3>
        ${d.equipe.map(p => `
          <div class="pessoa">
            <div class="row"><b class="grow">${esc(p.nome)}</b><span class="chip">N${p.nivel}</span></div>
            <div class="small muted">${p.janelas.length ? p.janelas.map(j => j.join('–')).join(' · ') : 'indisponível'}</div>
            <div class="small muted">${(p.minutos_dia / 60).toFixed(1).replace('.', ',')} h escaladas (com preparação)</div>
            <div class="bar"><i style="width:${Math.min(100, p.minutos_dia / 6)}%"></i></div>
          </div>`).join('') || '<p class="muted">Cadastre operadores em Equipe.</p>'}
      </aside>
    </div>`;

  const ir = dia => { diaAgenda = dia; history.replaceState(null, '', `#/agenda?data=${dia}`); telaAgenda(); };
  $app.querySelectorAll('[data-dia]').forEach(b => b.onclick = () => ir(somaDias(diaAgenda, +b.dataset.dia)));
  $app.querySelector('#dia').onchange = e => e.target.value && ir(e.target.value);
  $app.querySelector('#hoje').onclick = () => ir(hojeISO());
  $app.querySelector('#sync').onclick = async e => {
    e.target.disabled = true; e.target.textContent = 'Sincronizando…';
    const r = await tentar(() => api('POST', '/api/conexa/sincronizar'));
    if (r) r.ok ? toast(`Conexa: ${r.total} reserva(s), ${r.novos} nova(s), ${r.alterados} alterada(s), ${r.cancelados} cancelada(s)` +
      (r.atribuidos !== undefined ? ` · ${r.atribuidos} operador(es) sugerido(s)` : '')) : toast(r.erro, true);
    telaAgenda();
  };
  $app.querySelector('#novo').onclick = () => formGravacao();
  const distribuir = async refazer => {
    const r = await tentar(() => api('POST', '/api/distribuir', { data: diaAgenda, refazer }));
    if (r) toast(`${r.atribuidos.length} atribuída(s)` + (r.sem_operador.length ? ` · ${r.sem_operador.length} sem ninguém disponível` : ''), !!r.sem_operador.length);
    telaAgenda();
  };
  $app.querySelector('#distribuir').onclick = () => distribuir(false);
  $app.querySelector('#refazer').onclick = () => distribuir(true);
  $app.querySelector('#confirmar').onclick = async () => {
    const r = await tentar(() => api('POST', '/api/confirmar-sugestoes', { data: diaAgenda }));
    if (r) toast(`${r.confirmadas} confirmada(s). Os operadores já veem em "Minha escala".`);
    telaAgenda();
  };
  ligarCards(d.agendamentos);
}

function cardAgendamento(a) {
  const falta = !a.cancelado && a.atribuicoes.length < a.operadores_necessarios;
  const sug = a.atribuicoes.some(t => t.estado === 'sugerida');
  const cls = a.cancelado ? 'cancel' : falta ? 'falta' : sug ? 'sug' : 'ok';
  const slots = [];
  for (let i = 0; i < Math.max(a.operadores_necessarios, a.atribuicoes.length); i++) slots.push(a.atribuicoes[i] || null);
  const opcoes = sel => `<option value="">— sem operador —</option>` + (a.candidatos || []).map(c =>
    `<option value="${c.id}" ${sel === c.id ? 'selected' : ''}>${c.apto ? '✓' : '✗'} ${esc(c.nome)} (N${c.nivel})${c.motivo ? ' — ' + esc(c.motivo) : ''}</option>`).join('');
  return `
  <div class="card ${cls}" data-id="${a.id}">
    <div class="card-top">
      <span class="hora">${hm(a.inicio)}–${hm(a.fim)}</span>
      <span class="sala">${esc(a.sala || 'Sem sala')}</span>
      <span class="cliente grow">${esc(a.cliente || '(cliente não informado)')}</span>
    </div>
    <div class="chips">
      ${a.cancelado ? `<span class="chip r">Cancelada${a.status_conexa === 'removida' ? ' (removida do Conexa)' : ''}</span>` : ''}
      ${a.tipo ? `<span class="chip">${esc(a.tipo)}</span>` : ''}
      ${a.pessoas ? `<span class="chip">Pessoas: ${esc(a.pessoas)}</span>` : ''}
      <span class="chip ${a.nivel_exigido > 1 ? 'y' : ''}">exige N${a.nivel_exigido}</span>
      <span class="chip">${a.origem === 'conexa' ? 'Conexa #' + a.conexa_id : 'lançada à mão'}</span>
      ${falta ? '<span class="chip y">falta operador</span>' : ''}
      ${sug ? '<span class="chip">sugestão — confirmar</span>' : ''}
    </div>
    ${a.cancelado ? '' : `
    <div class="ops">
      ${slots.map((t, i) => `
        <div class="op">
          <select data-slot="${i}">${opcoes(t ? t.operador_id : null)}</select>
          ${t ? `<span class="chip ${t.estado === 'confirmada' ? 'g' : ''}">${t.estado === 'confirmada' ? 'confirmada' : 'sugerida'}</span>` : ''}
          ${t && t.estado === 'confirmada' ? (t.ciente ? '<span class="chip g">operador ciente</span>' : '<span class="chip">aguardando ciente</span>') : ''}
          ${t && t.telefone ? `<a class="btn ghost sm" target="_blank" rel="noopener" href="${esc(whatsapp(t.telefone, mensagemWhats(a)))}">WhatsApp</a>` : ''}
        </div>`).join('')}
      <div class="row">
        ${sug ? '<button class="btn sm" data-acao="confirmar">✓ Confirmar</button>' : ''}
      </div>
    </div>
    ${a.avisos && a.avisos.length ? `<div class="avisos">⚠ ${a.avisos.map(esc).join(' · ')}</div>` : ''}`}
    <details class="mais"><summary>Detalhes e ajustes</summary>
      ${a.observacoes ? `<div class="det">${esc(a.observacoes)}</div>` : ''}
      <div class="row" style="margin-top:8px">
        <label class="row">Nível exigido <select data-campo="nivel_exigido">${[1, 2, 3].map(n => `<option ${n === a.nivel_exigido ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
        <label class="row">Operadores <select data-campo="operadores_necessarios">${[1, 2, 3, 4].map(n => `<option ${n === a.operadores_necessarios ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      </div>
      <div class="field" style="margin-top:8px"><label>Nota do chefe (o operador vê)</label>
        <textarea data-campo="nota_chefe" rows="2" style="width:100%">${esc(a.nota_chefe)}</textarea></div>
      ${a.origem === 'manual' ? '<button class="btn danger sm" data-acao="apagar">Apagar gravação</button>' : ''}
    </details>
  </div>`;
}

function mensagemWhats(a) {
  return `Olá! Você está escalado(a) na FlexCast: ${dataLonga(a.inicio)} ${hm(a.inicio)}–${hm(a.fim)}, ${a.sala}` +
    `${a.cliente ? ' — ' + a.cliente : ''}${a.tipo ? ' (' + a.tipo + ')' : ''}. Confirme no app de escala, por favor.`;
}

function ligarCards(lista) {
  $app.querySelectorAll('.card[data-id]').forEach(card => {
    const a = lista.find(x => x.id === +card.dataset.id);
    const enviar = async estado => {
      const ids = [...card.querySelectorAll('select[data-slot]')].map(s => +s.value).filter(Boolean);
      if (new Set(ids).size !== ids.length) return toast('O mesmo operador aparece duas vezes.', true);
      const r = await tentar(() => api('PUT', `/api/agendamentos/${a.id}/operadores`, { operador_ids: ids, estado }));
      if (r) telaAgenda();
    };
    card.querySelectorAll('select[data-slot]').forEach(s => s.onchange = () => {
      const c = (a.candidatos || []).find(c => c.id === +s.value);
      if (c && !c.apto && !confirm(`${c.nome}: ${c.motivo}. Escalar mesmo assim?`)) { telaAgenda(); return; }
      enviar('confirmada');
    });
    card.querySelector('[data-acao=confirmar]')?.addEventListener('click', () => enviar('confirmada'));
    card.querySelector('[data-acao=apagar]')?.addEventListener('click', async () => {
      if (!confirm('Apagar esta gravação lançada à mão?')) return;
      if (await tentar(() => api('DELETE', `/api/agendamentos/${a.id}`))) telaAgenda();
    });
    card.querySelectorAll('[data-campo]').forEach(el => el.onchange = async () => {
      const v = el.tagName === 'TEXTAREA' ? el.value : +el.value;
      if (await tentar(() => api('PATCH', `/api/agendamentos/${a.id}`, { [el.dataset.campo]: v }))) {
        el.dataset.campo === 'nota_chefe' ? toast('Nota salva.') : telaAgenda();
      }
    });
  });
}

function formGravacao() {
  modal(`
    <h2>Gravação fora do Conexa</h2>
    <p class="small muted">Eventos do prédio, demandas internas, gravação externa no cliente…</p>
    <form id="fg">
      <div class="field"><label>Local / estúdio</label><input name="sala" required list="salas">
        <datalist id="salas"><option>Studio MesaCast</option><option>Studio HexaCast</option><option>Studio Flex</option><option>Sala Panorama</option><option>Externa</option></datalist></div>
      <div class="field"><label>Cliente / evento</label><input name="cliente"></div>
      <div class="row">
        <div class="field grow"><label>Data</label><input type="date" name="data" value="${diaAgenda}" required></div>
        <div class="field"><label>Início</label><input type="time" name="ini" required></div>
        <div class="field"><label>Fim</label><input type="time" name="fim" required></div>
      </div>
      <div class="field"><label>Tipo (ex.: Gravação, Live, Transmissão)</label><input name="tipo"></div>
      <div class="field"><label>Observações</label><textarea name="obs" rows="3"></textarea></div>
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Salvar</button></div>
    </form>`, (m, fechar) => {
    m.querySelector('#cancelar').onclick = fechar;
    m.querySelector('#fg').onsubmit = async e => {
      e.preventDefault();
      const f = new FormData(e.target);
      const r = await tentar(() => api('POST', '/api/agendamentos', {
        sala: f.get('sala'), cliente: f.get('cliente'), tipo: f.get('tipo'), observacoes: f.get('obs'),
        inicio: `${f.get('data')}T${f.get('ini')}:00`, fim: `${f.get('data')}T${f.get('fim')}:00`,
      }));
      if (r) { fechar(); diaAgenda = f.get('data'); telaAgenda(); }
    };
  });
}

// ------------------------------------------------------------ MINHA ESCALA (todos)
async function telaMinha() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const d = await tentar(() => api('GET', '/api/minha-escala?dias=21'));
  if (!d) return;
  const porDia = {};
  d.agendamentos.forEach(a => (porDia[a.inicio.slice(0, 10)] ||= []).push(a));
  $app.innerHTML = `<h1>Minha escala</h1>
    <p class="muted small">Gravações confirmadas para você nas próximas 3 semanas. Toque em “Estou ciente” para avisar o chefe que viu.</p>
    ${Object.keys(porDia).length ? Object.entries(porDia).map(([dia, ags]) => `
      <div class="dia-titulo">${esc(dataLonga(dia))}${dia === hojeISO() ? ' · hoje' : ''}</div>
      ${ags.map(a => {
        const minha = a.atribuicoes.find(t => t.operador_id === eu.id);
        const colegas = a.atribuicoes.filter(t => t.operador_id !== eu.id).map(t => t.operador);
        return `<div class="card ${a.cancelado ? 'cancel' : 'ok'}">
          <div class="card-top"><span class="hora">${hm(a.inicio)}–${hm(a.fim)}</span><span class="sala">${esc(a.sala)}</span>
            <span class="cliente grow">${esc(a.cliente)}</span></div>
          <div class="chips">
            ${a.cancelado ? '<span class="chip r">Cancelada</span>' : ''}
            ${a.tipo ? `<span class="chip">${esc(a.tipo)}</span>` : ''}
            ${a.pessoas ? `<span class="chip">Pessoas: ${esc(a.pessoas)}</span>` : ''}
            ${colegas.length ? `<span class="chip">com ${esc(colegas.join(', '))}</span>` : ''}
          </div>
          ${a.nota_chefe ? `<div class="det" style="color:var(--yellow)">Chefe: ${esc(a.nota_chefe)}</div>` : ''}
          ${a.observacoes ? `<details class="mais"><summary>Briefing do agendamento</summary><div class="det">${esc(a.observacoes)}</div></details>` : ''}
          ${a.cancelado ? '' : `<div class="row" style="margin-top:10px">${minha && minha.ciente
            ? '<span class="chip g">✓ ciente</span>' : `<button class="btn sm" data-ciente="${a.id}">Estou ciente</button>`}</div>`}
        </div>`;
      }).join('')}`).join('') : '<div class="vazio">Nenhuma gravação confirmada para você ainda.</div>'}`;
  $app.querySelectorAll('[data-ciente]').forEach(b => b.onclick = async () => {
    if (await tentar(() => api('POST', '/api/minha-escala/ciente', { agendamento_id: +b.dataset.ciente }))) telaMinha();
  });
}

// ------------------------------------------------------------ DISPONIBILIDADE (todos; chefe escolhe a pessoa)
let dispUsuario = null;

async function telaDisponibilidade() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  let pessoas = [];
  if (eu.papel === 'chefe') pessoas = (await tentar(() => api('GET', '/api/usuarios')) || []).filter(p => p.ativo && p.opera);
  const alvo = dispUsuario || eu.id;
  const d = await tentar(() => api('GET', `/api/disponibilidade?usuario_id=${alvo}`));
  if (!d) return;
  const porDia = DIAS.map((_, i) => d.semanal.filter(j => j.dia_semana === i));
  $app.innerHTML = `
    <h1>Disponibilidade</h1>
    ${pessoas.length ? `<div class="field"><label>Operador</label><select id="pessoa">${pessoas.map(p =>
      `<option value="${p.id}" ${p.id === alvo ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</select></div>` : ''}
    <div class="layout">
      <section class="card">
        <h3 style="margin-top:0">Semana padrão</h3>
        <p class="small muted">Horários em que normalmente pode operar. Vale toda semana, até você mudar.</p>
        <div class="semana" id="semana">
          ${porDia.map((js, i) => `
            <div class="dia" data-dia="${i}">
              <b>${DIAS[i]}</b>
              <div>
                <div class="jans">${js.map(j => linhaJanela(j.inicio, j.fim)).join('')}</div>
                <button class="btn ghost sm" data-add>+ horário</button>
              </div>
            </div>`).join('')}
        </div>
        <div class="row" style="margin-top:12px"><span class="grow"></span><button class="btn" id="salvarSemana">Salvar semana</button></div>
      </section>
      <aside class="card">
        <h3 style="margin-top:0">Folgas e exceções</h3>
        <p class="small muted">Um dia específico: folga, consulta médica, ou um horário extra.</p>
        <form id="fx">
          <div class="field"><label>Data</label><input type="date" name="data" required min="${hojeISO()}" style="width:100%"></div>
          <div class="field"><label>O que é</label><select name="tipo" style="width:100%">
            <option value="folga">Indisponível o dia todo</option>
            <option value="parcial">Indisponível em um horário</option>
            <option value="extra">Disponível extra</option></select></div>
          <div class="row" id="horas" hidden>
            <div class="field"><label>De</label><input type="time" name="ini"></div>
            <div class="field"><label>Até</label><input type="time" name="fim"></div>
          </div>
          <div class="field"><label>Motivo (opcional)</label><input name="motivo" style="width:100%"></div>
          <button class="btn">Adicionar</button>
        </form>
        <h3>Próximas</h3>
        ${d.excecoes.length ? d.excecoes.map(e => `
          <div class="row" style="padding:6px 0;border-bottom:1px solid var(--line)">
            <span class="grow"><b>${e.data.split('-').reverse().join('/')}</b> ·
              ${e.disponivel ? '<span style="color:var(--green)">disponível</span>' : '<span style="color:var(--yellow)">indisponível</span>'}
              ${e.inicio ? `${e.inicio}–${e.fim}` : 'o dia todo'}${e.motivo ? `<br><span class="small muted">${esc(e.motivo)}</span>` : ''}</span>
            <button class="btn danger sm" data-del="${e.id}">Remover</button>
          </div>`).join('') : '<p class="muted small">Nenhuma.</p>'}
      </aside>
    </div>`;

  $app.querySelector('#pessoa')?.addEventListener('change', e => { dispUsuario = +e.target.value; telaDisponibilidade(); });
  const ligarRemover = root => root.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => b.closest('.jan').remove());
  ligarRemover($app);
  $app.querySelectorAll('[data-add]').forEach(b => b.onclick = () => {
    const box = b.previousElementSibling;
    box.insertAdjacentHTML('beforeend', linhaJanela('07:30', '22:30'));
    ligarRemover(box);
  });
  $app.querySelector('#salvarSemana').onclick = async () => {
    const janelas = [];
    for (const dia of $app.querySelectorAll('#semana .dia')) {
      for (const j of dia.querySelectorAll('.jan')) {
        const [ini, fim] = [...j.querySelectorAll('input')].map(i => i.value);
        if (!ini || !fim) continue;
        if (fim <= ini) return toast(`${DIAS[dia.dataset.dia]}: o fim precisa ser depois do início.`, true);
        janelas.push({ dia_semana: +dia.dataset.dia, inicio: ini, fim });
      }
    }
    if (await tentar(() => api('PUT', `/api/disponibilidade/semanal?usuario_id=${alvo}`, janelas))) toast('Semana salva.');
  };
  const fx = $app.querySelector('#fx');
  fx.tipo.onchange = () => { $app.querySelector('#horas').hidden = fx.tipo.value === 'folga'; };
  fx.onsubmit = async e => {
    e.preventDefault();
    const tipo = fx.tipo.value;
    const corpo = { data: fx.data.value, disponivel: tipo === 'extra', motivo: fx.motivo.value,
      inicio: tipo === 'folga' ? '' : fx.ini.value, fim: tipo === 'folga' ? '' : fx.fim.value };
    if (await tentar(() => api('POST', `/api/disponibilidade/excecoes?usuario_id=${alvo}`, corpo))) { toast('Adicionada.'); telaDisponibilidade(); }
  };
  $app.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
    if (await tentar(() => api('DELETE', `/api/disponibilidade/excecoes/${b.dataset.del}`))) telaDisponibilidade();
  });
}
function linhaJanela(ini, fim) {
  return `<div class="jan"><input type="time" value="${ini}"> até <input type="time" value="${fim}">
    <button class="btn danger sm" data-rm title="Remover">✕</button></div>`;
}

// ------------------------------------------------------------ EQUIPE (chefe)
async function telaEquipe() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const lista = await tentar(() => api('GET', '/api/usuarios'));
  if (!lista) return;
  $app.innerHTML = `
    <div class="toolbar"><h1 style="margin:0">Equipe</h1><span class="sp"></span><button class="btn" id="novo">+ Pessoa</button></div>
    <p class="small muted">O nível define quais gravações a pessoa recebe na sugestão automática (lives e transmissões pedem nível 2 por padrão — ajuste em Configurações).</p>
    <div class="card tablewrap"><table>
      <tr><th>Nome</th><th>E-mail</th><th>Telefone</th><th>Nível</th><th>Papel</th><th>Na escala</th><th>Status</th><th></th></tr>
      ${lista.map(p => `<tr class="${p.ativo ? '' : 'muted'}">
        <td><b>${esc(p.nome)}</b></td><td>${esc(p.email)}</td><td>${esc(p.telefone)}</td>
        <td>${p.nivel}</td><td>${p.papel === 'chefe' ? 'Chefe/gestão' : 'Operador'}</td>
        <td>${p.opera ? 'sim' : 'não'}</td><td>${p.ativo ? 'ativo' : 'desativado'}</td>
        <td><button class="btn ghost sm" data-ed="${p.id}">Editar</button></td></tr>`).join('')}
    </table></div>`;
  $app.querySelector('#novo').onclick = () => formPessoa(null);
  $app.querySelectorAll('[data-ed]').forEach(b => b.onclick = () => formPessoa(lista.find(p => p.id === +b.dataset.ed)));
}

function formPessoa(p) {
  modal(`
    <h2>${p ? 'Editar ' + esc(p.nome) : 'Nova pessoa'}</h2>
    <form id="fp">
      <div class="field"><label>Nome</label><input name="nome" required value="${esc(p?.nome)}"></div>
      <div class="field"><label>E-mail (login)</label><input name="email" type="email" required value="${esc(p?.email)}"></div>
      <div class="field"><label>WhatsApp (com DDD)</label><input name="telefone" value="${esc(p?.telefone)}" placeholder="62 99999-0000"></div>
      <div class="field"><label>${p ? 'Nova senha (deixe vazio para manter)' : 'Senha inicial (mín. 8)'}</label>
        <input name="senha" type="text" ${p ? '' : 'required'} minlength="8" autocomplete="new-password"></div>
      <div class="row">
        <div class="field grow"><label>Nível</label><select name="nivel">${[1, 2, 3].map(n => `<option value="${n}" ${n === (p?.nivel || 1) ? 'selected' : ''}>${NIVEIS[n]}</option>`).join('')}</select></div>
        <div class="field grow"><label>Papel</label><select name="papel">
          <option value="operador">Operador</option><option value="chefe" ${p?.papel === 'chefe' ? 'selected' : ''}>Chefe/gestão</option></select></div>
      </div>
      <div class="field"><label><input type="checkbox" name="opera" ${!p || p.opera ? 'checked' : ''} style="width:auto"> Entra na escala (opera gravações)</label></div>
      ${p ? `<div class="field"><label><input type="checkbox" name="ativo" ${p.ativo ? 'checked' : ''} style="width:auto"> Ativo (desmarque para tirar o acesso)</label></div>` : ''}
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Salvar</button></div>
    </form>`, (m, fechar) => {
    m.querySelector('#cancelar').onclick = fechar;
    m.querySelector('#fp').onsubmit = async e => {
      e.preventDefault();
      const f = e.target;
      const corpo = { nome: f.nome.value, email: f.email.value, telefone: f.telefone.value, nivel: +f.nivel.value,
        papel: f.papel.value, opera: f.opera.checked };
      if (f.senha.value) corpo.senha = f.senha.value;
      if (p) corpo.ativo = f.ativo.checked;
      const r = await tentar(() => p ? api('PATCH', `/api/usuarios/${p.id}`, corpo) : api('POST', '/api/usuarios', corpo));
      if (r) { fechar(); toast(p ? 'Salvo.' : 'Pessoa criada. Disponibilidade padrão: seg–sex 07:30–22:30.'); telaEquipe(); }
    };
  });
}

// ------------------------------------------------------------ CONFIGURAÇÕES (chefe)
async function telaConfig() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const [c, hist] = await Promise.all([tentar(() => api('GET', '/api/config')), tentar(() => api('GET', '/api/historico'))]);
  if (!c) return;
  $app.innerHTML = `
    <h1>Configurações</h1>
    <div class="layout">
    <form class="card" id="fc">
      <h3 style="margin-top:0">Conexa</h3>
      <div class="field"><label>Endereço da API</label>
        <input name="conexa_base_url" style="width:100%" value="${esc(c.conexa_base_url)}" placeholder="https://SUBDOMINIO.conexa.app/index.php/api/v2"></div>
      <div class="field"><label>Token da API (Conexa → Config → Integrações → API / Token)</label>
        <input name="conexa_token" type="password" style="width:100%" autocomplete="off"
          placeholder="${c.conexa_token_do_ambiente ? 'definido no servidor (CONEXA_TOKEN)' : c.conexa_token_configurado ? '•••••• configurado — deixe vazio para manter' : 'cole o token aqui'}"
          ${c.conexa_token_do_ambiente ? 'disabled' : ''}></div>
      <div class="field"><label>IDs das salas que viram gravação (separados por vírgula)</label>
        <input name="conexa_salas" style="width:100%" value="${esc(c.conexa_salas)}"></div>
      <div class="row">
        <div class="field"><label>Sincronizar a cada (min)</label><input name="sync_intervalo_min" type="number" min="2" value="${esc(c.sync_intervalo_min)}"></div>
        <div class="field"><label>Dias à frente</label><input name="sync_dias" type="number" min="0" max="60" value="${esc(c.sync_dias)}"></div>
      </div>
      <h3>Distribuição</h3>
      <div class="field"><label>Modo</label><select name="modo_distribuicao" style="width:100%">
        <option value="sugestao" ${c.modo_distribuicao === 'sugestao' ? 'selected' : ''}>O app sugere, o chefe confirma</option>
        <option value="automatico" ${c.modo_distribuicao === 'automatico' ? 'selected' : ''}>Automático (já entra confirmado)</option></select></div>
      <div class="field"><label><input type="checkbox" name="distribuir_ao_sincronizar" ${c.distribuir_ao_sincronizar === '1' ? 'checked' : ''} style="width:auto">
        Distribuir sozinho as gravações novas que chegarem do Conexa</label></div>
      <div class="row">
        <div class="field"><label>Preparação antes (min)</label><input name="folga_antes_min" type="number" min="0" value="${esc(c.folga_antes_min)}"></div>
        <div class="field"><label>Pós-gravação depois (min)</label><input name="folga_depois_min" type="number" min="0" value="${esc(c.folga_depois_min)}"></div>
      </div>
      <div class="field"><label>Nível mínimo por palavra no tipo/sala (JSON) — ex.: {"live": 2, "transmiss": 2}</label>
        <textarea name="niveis_por_tipo" rows="3" style="width:100%">${esc(c.niveis_por_tipo)}</textarea></div>
      <div class="row"><span class="grow"></span><button class="btn">Salvar</button></div>
      <h3>Minha senha</h3>
      <div class="row">
        <input type="password" id="sa" placeholder="senha atual" autocomplete="current-password">
        <input type="password" id="sn" placeholder="nova senha (mín. 8)" autocomplete="new-password">
        <button type="button" class="btn ghost" id="trocar">Trocar</button>
      </div>
    </form>
    <aside class="card">
      <h3 style="margin-top:0">Histórico</h3>
      ${(hist || []).map(h => `<div class="small" style="padding:5px 0;border-bottom:1px solid var(--line)">
        <span class="muted">${h.quando.slice(8, 10)}/${h.quando.slice(5, 7)} ${hm(h.quando)}</span> ${esc(h.texto)}</div>`).join('') || '<p class="muted small">Nada ainda.</p>'}
    </aside></div>`;
  const f = $app.querySelector('#fc');
  f.onsubmit = async e => {
    e.preventDefault();
    try { JSON.parse(f.niveis_por_tipo.value || '{}'); } catch { return toast('O JSON de níveis está inválido.', true); }
    const corpo = {};
    for (const el of f.elements) {
      if (!el.name) continue;
      corpo[el.name] = el.type === 'checkbox' ? (el.checked ? '1' : '0') : el.value;
    }
    if (await tentar(() => api('PUT', '/api/config', corpo))) { toast('Configurações salvas.'); telaConfig(); }
  };
  $app.querySelector('#trocar').onclick = async () => {
    const r = await tentar(() => api('POST', '/api/me/senha', { atual: $app.querySelector('#sa').value, nova: $app.querySelector('#sn').value }));
    if (r) { toast('Senha trocada.'); $app.querySelector('#sa').value = $app.querySelector('#sn').value = ''; }
  };
}

// ------------------------------------------------------------ início
(async () => {
  try { eu = await api('GET', '/api/me'); iniciar(); } catch { mostrarLogin(); }
})();
