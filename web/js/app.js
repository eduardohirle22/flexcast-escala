// FlexCast Agenda — interface (sem build). Rotas por hash: #/agenda, #/minha, #/disponibilidade, #/equipe, #/config
'use strict';

const $app = document.getElementById('app');
let eu = null;
let modoLogin = 'local'; // local (login e senha por pessoa) | keycloak (BR Conecta)
const LOCAL = () => modoLogin === 'local';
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
  if (r.status === 401) { eu = null; mostrarLogin(); throw new Error('Sessão expirada.'); }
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
// Descrição da reserva (vem do Conexa): sempre escapada; e-mail e telefone viram links depois de escapar.
function linkar(textoEscapado) {
  return textoEscapado
    .replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, m => `<a href="mailto:${m}">${m}</a>`)
    .replace(/(?<![\w@.])(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?!\d)/g,
      m => `<a href="tel:+55${m.replace(/\D/g, '').replace(/^55(?=\d{10,11}$)/, '')}">${m}</a>`);
}
function descricaoHtml(a) {
  const partes = a.descricao || [];
  if (!partes.length && !a.visitantes) return '';
  return `<div class="descricao"><div class="descricao-tit">Descrição da reserva</div>
    ${partes.map(([r, v]) => `<div class="linha">${r ? `<b>${esc(r)}</b> ` : ''}${linkar(esc(v))}</div>`).join('')}
    ${a.visitantes ? `<div class="linha"><b>VISITANTES</b> ${linkar(esc(a.visitantes))}</div>` : ''}</div>`;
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
// Login local: login e senha (o servidor guarda só o hash e a sessão vai num cookie httpOnly).
// Keycloak: o servidor faz o fluxo OIDC com o BR Conecta.
function mostrarLogin() {
  document.getElementById('topbar').hidden = true;
  const topo = `<div class="brand"><img class="brand-logo" src="/static/img/logo-flexcast.png" alt="FlexCast"><span class="brand-app">Agenda</span></div>
      <h1>Agenda de gravações</h1>
      <p class="muted">Agenda dos estúdios e quem opera cada gravação.</p>`;
  if (!LOCAL()) {
    $app.innerHTML = `<div class="login">${topo}
      <a class="btn" href="/auth/login">Entrar com BR Conecta</a>
      <p class="small muted" style="margin-top:16px">Use sua conta corporativa. O acesso é liberado pelo grupo no Keycloak.</p></div>`;
    return;
  }
  $app.innerHTML = `<div class="login">${topo}
    <form id="fl" class="form-login" autocomplete="on">
      <div class="field"><label for="l-login">Login</label>
        <input id="l-login" name="login" autocomplete="username" autocapitalize="none" spellcheck="false" required autofocus></div>
      <div class="field"><label for="l-senha">Senha</label>
        <div class="senha"><input id="l-senha" name="senha" type="password" autocomplete="current-password" required>
        <button type="button" class="btn ghost sm" data-ver>Mostrar</button></div></div>
      <div class="erro" id="l-erro" role="alert"></div>
      <button class="btn">Entrar</button>
    </form>
    <p class="small muted" style="margin-top:16px">Esqueceu a senha? Peça ao admin da operação para redefinir.</p></div>`;
  ligarVerSenha($app);
  const f = $app.querySelector('#fl');
  f.onsubmit = async e => {
    e.preventDefault();
    const erro = f.querySelector('#l-erro'); erro.textContent = '';
    const r = await fetch('/auth/entrar', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ login: f.login.value.trim(), senha: f.senha.value }) });
    if (!r.ok) { erro.textContent = (await r.json().catch(() => ({}))).detail || 'Não foi possível entrar.'; f.senha.select(); return; }
    eu = await api('GET', '/api/me'); iniciar();
  };
}

function ligarVerSenha(raiz) {
  raiz.querySelectorAll('[data-ver]').forEach(b => b.onclick = () => {
    const i = b.previousElementSibling; const ver = i.type === 'password';
    i.type = ver ? 'text' : 'password'; b.textContent = ver ? 'Ocultar' : 'Mostrar';
  });
}

const campoSenha = (nome, rotulo, auto = 'new-password') => `<div class="field"><label>${rotulo}</label>
  <div class="senha"><input name="${nome}" type="password" minlength="8" maxlength="128" autocomplete="${auto}" required>
  <button type="button" class="btn ghost sm" data-ver>Mostrar</button></div></div>`;

function formMinhaSenha() {
  modal(`<h2>Trocar minha senha</h2>
    <form id="fs">${campoSenha('atual', 'Senha atual', 'current-password')}${campoSenha('nova', 'Nova senha (mínimo 8 caracteres)')}
      ${campoSenha('conf', 'Repita a nova senha')}
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Trocar</button></div>
    </form>`, (m, fechar) => {
    ligarVerSenha(m);
    m.querySelector('#cancelar').onclick = fechar;
    m.querySelector('#fs').onsubmit = async e => {
      e.preventDefault(); const f = e.target;
      if (f.nova.value !== f.conf.value) return toast('A confirmação não bate com a nova senha.', true);
      if (await tentar(() => api('POST', '/api/me/senha', { atual: f.atual.value, nova: f.nova.value }))) {
        fechar(); toast('Senha trocada. Os outros aparelhos foram desconectados.');
      }
    };
  });
}

// Meu perfil: a pessoa vê seus dados, troca a foto e corrige e-mail e telefone
// (nome, perfil, nível e login continuam com o admin, em Equipe); Trocar senha e Sair também ficam aqui
function abrirPerfil() {
  const desde = eu.criado_em ? new Date(eu.criado_em).toLocaleDateString('pt-BR', { day: '2-digit', month: 'long', year: 'numeric' }) : '';
  const linha = (rotulo, valor) => `<div><dt>${rotulo}</dt><dd>${valor ? esc(valor) : '<span class="muted">não informado</span>'}</dd></div>`;
  const emailEditavel = LOCAL();
  modal(`<div class="perfil-topo"><span data-foto>${avatarHtml(eu, 'grande')}</span>
      <div><h2>Meu perfil</h2><div class="perfil-nome">${esc(eu.nome)}</div>
        <div class="row perfil-foto">
          <label class="btn ghost sm">${eu.foto ? 'Trocar foto' : 'Pôr foto'}<input type="file" accept="image/jpeg,image/png,image/webp" hidden data-arquivo></label>
          <button class="btn ghost sm" type="button" data-sem-foto ${eu.foto ? '' : 'hidden'}>Remover foto</button>
        </div></div></div>
    <form class="perfil-contato" data-contato>
      <div class="field"><label for="p-email">E-mail</label>
        ${emailEditavel
          ? `<input id="p-email" name="email" type="email" maxlength="200" autocomplete="email" value="${esc(eu.email || '')}">`
          : `<div class="fixo">${esc(eu.email) || '<span class="muted">não informado</span>'} <span class="small muted">(vem do BR Conecta)</span></div>`}</div>
      <div class="field"><label for="p-tel">Telefone (WhatsApp)</label>
        <input id="p-tel" name="telefone" type="tel" maxlength="40" autocomplete="tel" placeholder="62 99999-0000" value="${esc(eu.telefone || '')}"></div>
      <div class="row" style="justify-content:flex-end"><button class="btn sm" data-salvar>Salvar contato</button></div>
    </form>
    <dl class="perfil-dados">
      ${LOCAL() ? linha('Login', eu.login) : ''}
      ${linha('Perfil', eu.papel === 'chefe' ? 'Admin' : 'Operação')}
      ${eu.opera ? linha('Nível', NIVEIS[eu.nivel]) : ''}
      ${linha('Recebe gravações', eu.opera ? 'Sim' : 'Não')}
      ${linha('Na equipe desde', desde)}
    </dl>
    <p class="small muted">Nome, perfil, nível e login: peça ao admin da operação para mudar.</p>
    <div class="row perfil-acoes">
      ${LOCAL() ? '<button class="btn ghost" type="button" data-senha>Trocar senha</button>' : ''}
      <a class="btn ghost" href="/auth/logout">Sair</a>
      <button class="btn" type="button" data-fechar>Fechar</button>
    </div>`, (m, fechar) => {
    m.querySelector('[data-fechar]').onclick = fechar;
    const bs = m.querySelector('[data-senha]');
    if (bs) bs.onclick = () => { fechar(); formMinhaSenha(); };
    const atualizarFoto = () => {
      m.querySelector('[data-foto]').innerHTML = avatarHtml(eu, 'grande');
      m.querySelector('[data-arquivo]').parentElement.firstChild.textContent = eu.foto ? 'Trocar foto' : 'Pôr foto';
      m.querySelector('[data-sem-foto]').hidden = !eu.foto;
      mostrarQuem();
    };
    m.querySelector('[data-arquivo]').onchange = async e => {
      const arq = e.target.files[0]; e.target.value = '';
      if (!arq) return;
      let foto;
      try { foto = await redimensionarFoto(arq); } catch (err) { return toast(err.message, true); }
      const r = await tentar(() => api('PUT', '/api/me/foto', { foto }));
      if (r) { eu.foto = r.foto; atualizarFoto(); toast('Foto atualizada.'); }
    };
    m.querySelector('[data-sem-foto]').onclick = async () => {
      if (await tentar(() => api('DELETE', '/api/me/foto'))) { eu.foto = ''; atualizarFoto(); toast('Foto removida.'); }
    };
    const f = m.querySelector('[data-contato]');
    f.onsubmit = async e => {
      e.preventDefault();
      const b = f.querySelector('[data-salvar]'); b.disabled = true;
      const dados = { telefone: f.telefone.value };
      if (f.email) dados.email = f.email.value;
      const r = await tentar(() => api('PUT', '/api/me', dados));
      b.disabled = false;
      if (r) { eu = { ...eu, ...r }; f.telefone.value = eu.telefone; if (f.email) f.email.value = eu.email; toast('Contato salvo.'); }
    };
  });
}

function rotas() {
  const r = [['minha', 'Minha agenda'], ['disponibilidade', 'Disponibilidade']];
  if (eu.papel === 'chefe') r.unshift(['agenda', 'Agenda'], ['escalas', 'Escala da equipe']), r.push(['equipe', 'Equipe'], ['config', 'Configurações']);
  return r;
}

function iniciais(nome) {
  const p = String(nome || '?').trim().split(/\s+/);
  return ((p[0] || '')[0] + (p.length > 1 ? p[p.length - 1][0] : '')).toUpperCase();
}

// foto de perfil (ou as iniciais, se não tiver); o ?v= troca o endereço quando a foto muda
function avatarHtml(p, classe = '') {
  const ini = esc(iniciais(p.nome));
  return p.foto
    ? `<span class="avatar ${classe}"><img src="/api/usuarios/${p.id}/foto?v=${encodeURIComponent(p.foto)}" alt="">${ini}</span>`
    : `<span class="avatar ${classe}">${ini}</span>`;
}

// o navegador reduz a foto (quadrada, 256x256, JPEG) antes de enviar
// foto que não carrega some e deixa as iniciais aparecerem (sem onerror inline: a CSP bloqueia)
document.addEventListener('error', e => { if (e.target.matches?.('.avatar img')) e.target.remove(); }, true);

// lida como data: (a CSP só aceita imagens do próprio site ou data:)
function redimensionarFoto(arquivo, lado = 256) {
  return new Promise((ok, falha) => {
    if (!/^image\/(jpeg|png|webp|gif|heic|heif)$/.test(arquivo.type)) return falha(new Error('Escolha uma foto (JPG, PNG ou WebP).'));
    const leitor = new FileReader(), img = new Image();
    leitor.onerror = () => falha(new Error('Não consegui abrir essa imagem.'));
    leitor.onload = () => { img.src = leitor.result; };
    img.onload = () => {
      const c = document.createElement('canvas'); c.width = c.height = lado;
      const menor = Math.min(img.naturalWidth, img.naturalHeight);
      const g = c.getContext('2d');
      g.fillStyle = '#111111'; g.fillRect(0, 0, lado, lado);
      g.drawImage(img, (img.naturalWidth - menor) / 2, (img.naturalHeight - menor) / 2, menor, menor, 0, 0, lado, lado);
      ok(c.toDataURL('image/jpeg', 0.85));
    };
    img.onerror = () => falha(new Error('Não consegui abrir essa imagem.'));
    leitor.readAsDataURL(arquivo);
  });
}

function mostrarQuem() {
  // nome de quem está logado: completo no computador, só o primeiro nome no celular
  const quem = document.getElementById('quem'), primeiroNome = (eu.nome || '').trim().split(/\s+/)[0];
  quem.innerHTML = `<span class="longo">${esc(eu.nome)}</span><span class="curto">${esc(primeiroNome)}</span>`;
  quem.title = eu.nome;
  document.getElementById('avatar').outerHTML = avatarHtml(eu).replace('<span class="avatar ', '<span id="avatar" class="avatar ');
}

function iniciar() {
  document.getElementById('topbar').hidden = false;
  mostrarQuem();
  document.getElementById('perfil').onclick = abrirPerfil;
  navegar();
}

function navegar() {
  if (!eu) return;
  const lista = rotas();
  let atual = (location.hash.match(/^#\/(\w+)/) || [])[1];
  const gravacao = (location.hash.match(/^#\/gravacao\/(\d+)/) || [])[1];
  if (gravacao) atual = eu.papel === 'chefe' ? 'agenda' : 'minha';
  if (!lista.some(([k]) => k === atual)) atual = lista[0][0];
  const curto = { agenda: 'Agenda', escalas: 'Escalas', minha: 'Minha', disponibilidade: 'Horários', equipe: 'Equipe', config: 'Ajustes' };
  document.getElementById('tabs').innerHTML = lista.map(([k, n]) =>
    `<a href="#/${k}" class="${k === atual ? 'on' : ''}" title="${n}"><span class="l">${n}</span><span class="c">${curto[k] || n}</span></a>`).join('');
  ajustarMenu();
  if (gravacao) return telaGravacao(+gravacao);
  ({ agenda: telaAgenda, escalas: telaEscalas, minha: telaMinha, disponibilidade: telaDisponibilidade, equipe: telaEquipe, config: telaConfig })[atual]();
}
window.addEventListener('hashchange', navegar);

// o menu do topo nunca rola: se não couber com os nomes inteiros, usa os curtos; se ainda não couber, só os ícones
// (o nome inteiro continua no title). No celular o menu fica embaixo, dividido em partes iguais.
function ajustarMenu() {
  const m = document.getElementById('tabs');
  m.classList.remove('compacto', 'icones');
  if (matchMedia('(max-width: 760px)').matches) return;
  for (const c of ['compacto', 'icones']) {
    if (m.scrollWidth <= m.clientWidth) return;
    m.classList.add(c);
  }
}
let _menuTimer;
window.addEventListener('resize', () => { clearTimeout(_menuTimer); _menuTimer = setTimeout(ajustarMenu, 80); });

// ------------------------------------------------------------ GRAVAÇÃO (tela completa + checklist)
function chipChecklist(st) {
  if (!st || st.estado === 'nao_se_aplica') return '';
  const n = `${st.feitos}/${st.total}`;
  return ({
    a_fazer: `<span class="chip">checklist ${n}</span>`,
    andamento: `<span class="chip">checklist ${n}</span>`,
    pendente: `<span class="chip y">checklist pendente · ${n}</span>`,
    atrasada: `<span class="chip r">checklist atrasado · ${n}</span>`,
    concluida: '<span class="chip g">checklist concluído</span>',
  })[st.estado] || '';
}

const PASSOS_GRAVACAO = [
  'Organizar o estúdio com as informações do grupo de WhatsApp (imagem para a TV, cadeiras, microfones e cores dos RGB).',
  'Fazer a captação e, se pedido, a transmissão do cliente.',
  'Colocar os arquivos da gravação no storage.',
  'Enviar ao cliente os arquivos brutos no Drive e compartilhar com os e-mails solicitados.',
  'Enviar ao cliente o e-mail de confirmação do envio.',
  'Apagar os arquivos do disco D (máquina da gravação) para que fiquem só no storage.',
];

// e-mail para o cliente: troca as marcas pelo nome do cliente, a data da gravação e o link do Drive do checklist
function preencherEmail(texto, g) {
  const data = new Date(g.inicio.slice(0, 10) + 'T12:00:00').toLocaleDateString('pt-BR');
  const link = (g.checklist && g.checklist.link_drive) || '[link do Drive]';
  return String(texto || '').replaceAll('{cliente}', g.cliente || 'cliente').replaceAll('{data}', data).replaceAll('{link}', link);
}

async function copiar(texto) {
  try { await navigator.clipboard.writeText(texto); }
  catch {
    const ta = Object.assign(document.createElement('textarea'), { value: texto });
    document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
  }
  toast('Copiado.');
}

async function telaGravacao(id) {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const g = await tentar(() => api('GET', `/api/gravacoes/${id}`));
  if (g) desenharGravacao(g);
}

function desenharGravacao(g) {
  const ck = g.checklist, aplica = ck.estado !== 'nao_se_aplica', fechado = ck.estado === 'concluida';
  const admin = eu.papel === 'chefe';
  const voltar = admin ? `#/agenda?data=${g.inicio.slice(0, 10)}` : '#/minha';
  const ops = g.atribuicoes.filter(t => t.estado === 'confirmada')
    .map(t => esc(t.operador) + (g.turnos.length > 1 ? ` (turno ${t.turno})` : ''));
  const pronto = ck.feitos === ck.total && ck.link_storage && ck.link_drive;
  const pct = ck.total ? Math.round(100 * ck.feitos / ck.total) : 0;
  $app.innerHTML = `
    <a class="voltar" href="${voltar}">← Voltar</a>
    <h1 class="gravacao-tit">${esc(g.cliente || '(cliente não informado)')}</h1>
    <p class="sync">${esc(dataLonga(g.inicio))} · <b>${hm(g.inicio)}–${hm(g.fim)}</b> · ${esc(g.sala || 'Sem sala')}</p>
    <div class="chips">
      ${g.cancelado ? '<span class="chip r">Cancelada</span>' : ''}
      ${g.tipo ? `<span class="chip">${esc(g.tipo)}</span>` : ''}
      ${g.pessoas ? `<span class="chip">Pessoas: ${esc(g.pessoas)}</span>` : ''}
      <span class="chip ${g.nivel_exigido > 1 ? 'y' : ''}">exige N${g.nivel_exigido}</span>
      ${ops.length ? `<span class="chip">Operador: ${ops.join(', ')}</span>` : ''}
      ${chipChecklist(ck)}
    </div>
    ${g.nota_chefe ? `<div class="det" style="color:var(--yellow)">Admin: ${esc(g.nota_chefe)}</div>` : ''}
    ${descricaoHtml(g)}
    ${aplica ? `
    <div class="gravacao-grid">
      <div>
        <section class="card painel">
          <div class="painel-top"><h2>Checklist</h2><span class="sp"></span><b class="rp-num">${ck.feitos}/${ck.total}</b></div>
          <span class="bar"><i style="width:${pct}%"></i></span>
          <ul class="checklist">${ck.itens.map((it, i) => `
            <li class="${it.marcado ? 'feito' : ''}"><label>
              <input type="checkbox" data-item="${i}" ${it.marcado ? 'checked' : ''} ${fechado ? 'disabled' : ''}>
              <span>${esc(it.texto)}${it.marcado && it.por ? `<small>${esc(it.por)} · ${esc(diaCurto(it.em))} ${esc(it.em.slice(11, 16))}</small>` : ''}</span>
            </label></li>`).join('')}</ul>
        </section>
        <section class="card painel">
          <h2>Links do material</h2>
          <div class="field"><label>Link do storage</label>
            <input name="storage" type="url" style="width:100%" placeholder="https://…" value="${esc(ck.link_storage)}" ${fechado ? 'disabled' : ''}></div>
          <div class="field"><label>Link do Drive (enviado ao cliente)</label>
            <input name="drive" type="url" style="width:100%" placeholder="https://drive.google.com/…" value="${esc(ck.link_drive)}" ${fechado ? 'disabled' : ''}></div>
          ${ck.link_storage || ck.link_drive ? `<p class="small">${ck.link_storage ? `<a href="${esc(ck.link_storage)}" target="_blank" rel="noopener">Abrir storage</a>` : ''}
            ${ck.link_drive ? ` · <a href="${esc(ck.link_drive)}" target="_blank" rel="noopener">Abrir Drive</a>` : ''}</p>` : ''}
          ${fechado ? '' : '<div class="row"><span class="grow"></span><button class="btn ghost sm" id="salvar-links">Salvar links</button></div>'}
        </section>
        <section class="card painel concluir">
          ${fechado ? `<p><b>✓ Concluído</b> por ${esc(ck.concluido_por)} em ${esc(dataLonga(ck.concluido_em).toLowerCase())} às ${hm(ck.concluido_em)}.</p>
            ${admin ? '<button class="btn ghost sm" id="reabrir">Reabrir checklist</button>' : ''}`
          : `<p class="small muted">${pronto ? 'Tudo pronto. Ao concluir, os admins veem a gravação como concluída.'
            : 'Para concluir: marque todos os itens e preencha o link do storage e o do Drive.'}</p>
            <button class="btn" id="concluir" ${pronto ? '' : 'disabled'}>Concluir checklist</button>`}
        </section>
      </div>
      <aside>
        <section class="card painel">
          <h2>O que fazer</h2>
          <ol class="passos">${PASSOS_GRAVACAO.map(p => `<li>${esc(p)}</li>`).join('')}</ol>
          <p class="small muted">Ao concluir, coloque o link do storage e o link do Drive acima.</p>
        </section>
        <section class="card painel">
          <h2>E-mail para o cliente</h2>
          ${ck.link_drive ? '' : '<p class="small muted">Coloque o link do Drive no checklist para ele entrar no e-mail.</p>'}
          <div class="email-modelo"><b>Envio</b><p>${esc(preencherEmail(g.email_envio, g))}</p><button class="btn ghost sm" data-copiar="envio">Copiar e-mail de envio</button></div>
          <div class="email-modelo"><b>Lembrete</b><p>${esc(preencherEmail(g.email_lembrete, g))}</p><button class="btn ghost sm" data-copiar="lembrete">Copiar lembrete</button></div>
        </section>
      </aside>
    </div>` : `<div class="note">Esta gravação não tem checklist (cancelada, só espaço ou bloqueio).</div>
      ${ck.link_storage || ck.link_drive || ck.concluido_em ? `<section class="card painel">
        <h2>Material já registrado</h2>
        ${ck.concluido_em ? `<p class="small">Checklist concluído por ${esc(ck.concluido_por)} em ${esc(dataLonga(ck.concluido_em).toLowerCase())}.</p>` : ''}
        <p class="small">${ck.link_storage ? `<a href="${esc(ck.link_storage)}" target="_blank" rel="noopener">Abrir storage</a>` : ''}
          ${ck.link_drive ? ` · <a href="${esc(ck.link_drive)}" target="_blank" rel="noopener">Abrir Drive</a>` : ''}</p></section>` : ''}`}`;
  const acao = async (metodo, url, corpo) => {
    const r = await tentar(() => api(metodo, `/api/gravacoes/${g.id}${url}`, corpo));
    if (r) desenharGravacao(r); else telaGravacao(g.id);
    return r;
  };
  $app.querySelectorAll('[data-item]').forEach(c => c.onchange = () =>
    acao('PUT', `/checklist/${c.dataset.item}`, { marcado: c.checked, texto: ck.itens[+c.dataset.item].texto }));
  const links = () => ({ storage: $app.querySelector('[name=storage]').value.trim(), drive: $app.querySelector('[name=drive]').value.trim() });
  $app.querySelector('#salvar-links')?.addEventListener('click', async () => { if (await acao('PUT', '/links', links())) toast('Links salvos.'); });
  $app.querySelectorAll('[name=storage],[name=drive]').forEach(i => i.onchange = () => acao('PUT', '/links', links()));
  $app.querySelector('#concluir')?.addEventListener('click', async () => { if (await acao('POST', '/concluir')) toast('Checklist concluído.'); });
  $app.querySelector('#reabrir')?.addEventListener('click', async () => {
    if (confirm('Reabrir o checklist desta gravação?')) acao('POST', '/reabrir');
  });
  $app.querySelectorAll('[data-copiar]').forEach(b => b.onclick = () =>
    copiar(b.dataset.copiar === 'envio' ? preencherEmail(g.email_envio, g) : preencherEmail(g.email_lembrete, g)));
}

// ------------------------------------------------------------ prazo do ciente e troca de operador
const quandoCurto = iso => `${diaCurto(iso)} às ${hm(iso)}`;

function chipCiente(at) {
  if (!at || at.estado !== 'confirmada') return '';
  if (at.ciente) return '<span class="chip g">operador ciente</span>';
  if (at.ciente_atrasado) return `<span class="chip r" title="Prazo era ${esc(quandoCurto(at.ciente_prazo))}">sem ciente no prazo</span>`;
  return `<span class="chip">aguardando ciente${at.ciente_prazo ? ' · até ' + esc(quandoCurto(at.ciente_prazo)) : ''}</span>`;
}

// tira quem não deu ciente ou não pode mais fazer a gravação e passa para outra pessoa (o próximo da fila vem sugerido)
async function trocarOperador(atId, depois) {
  const t = await tentar(() => api('GET', `/api/atribuicoes/${atId}/troca`));
  if (!t) return;
  const opcao = c => `<option value="${c.id}" ${c.bloqueado ? 'disabled' : ''} ${t.sugestao && c.id === t.sugestao.id ? 'selected' : ''}>
    ${c.bloqueado ? '⛔ ' : c.apto ? '' : '⚠ '}${esc(c.nome)} (N${c.nivel})${c.bloqueado ? ' — ' + esc(c.outra_sala) : c.apto ? '' : ' — ' + esc(c.motivo)}</option>`;
  modal(`<h2>Trocar operador</h2>
    <p class="muted">${esc(diaCurto(t.inicio))} · ${hm(t.inicio)}–${hm(t.fim)} · ${esc(t.sala || '')}${t.cliente ? ' · ' + esc(t.cliente) : ''}</p>
    <p>Tirar <b>${esc(t.atual)}</b>${t.motivo ? ` (${esc(t.motivo)})` : ''} e passar para:</p>
    ${t.candidatos.length ? `<select id="troca-novo" style="width:100%">${t.sugestao ? '' : '<option value="">— escolha —</option>'}${t.candidatos.map(opcao).join('')}</select>
      <p class="small muted" style="margin-top:8px">${t.sugestao ? `Sugestão: <b>${esc(t.sugestao.nome)}</b>, o próximo da fila que está livre e tem o nível.` : 'Ninguém da fila está livre e com o nível; escolher alguém marcado com ⚠ é por sua conta.'}
      ${esc(t.atual)} recebe o aviso de que saiu da agenda.</p>`
    : '<p class="small muted">Não há outra pessoa na equipe para assumir.</p>'}
    <div class="row" style="margin-top:16px"><span class="grow"></span><button class="btn ghost" data-cancelar>Cancelar</button>
      ${t.candidatos.length ? '<button class="btn" data-trocar>Confirmar troca</button>' : ''}</div>`, (m, fechar) => {
    m.querySelector('[data-cancelar]').onclick = fechar;
    const botao = m.querySelector('[data-trocar]');
    botao?.addEventListener('click', async () => {
      const id = +m.querySelector('#troca-novo').value;
      if (!id) return toast('Escolha quem vai assumir.', true);
      const c = t.candidatos.find(x => x.id === id);
      if (c && !c.apto && !confirm(`${c.nome}: ${c.motivo}. Trocar mesmo assim?`)) return;
      botao.disabled = true;  // evita trocar duas vezes no clique duplo
      const r = await tentar(() => api('POST', `/api/atribuicoes/${atId}/troca`, { operador_id: id }));
      fechar(); depois();
      if (r) toast(`${t.atual} saiu; ${c ? c.nome : 'a nova pessoa'} assumiu.`);
    });
  });
}

// ------------------------------------------------------------ AGENDA (chefe)
let diaAgenda = hojeISO();

async function telaAgenda() {
  const m = location.hash.match(/data=(\d{4}-\d{2}-\d{2})/);
  if (m) diaAgenda = m[1];
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const d = await tentar(() => api('GET', `/api/agenda?data=${diaAgenda}`));
  if (!d) return;
  const ativos = d.agendamentos.filter(a => !a.cancelado);
  const semOp = ativos.filter(a => a.falta_operador).length;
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
      <button class="btn ghost" id="novo">+ Gravação manual</button>
    </div>
    <h1>${esc(dataLonga(diaAgenda))}</h1>
    <div class="sync ${s.ultimo_erro ? 'err' : ''}">
      ${s.ultimo_erro ? '⚠ ' + esc(s.ultimo_erro) : s.ultima_sync ? `Conexa lido às ${hm(s.ultima_sync)} · ${s.ultima_qtd} reserva(s) nos próximos dias` : 'Conexa ainda não lido (veja o status do gwapi em Configurações).'}
      ${s.ultimo_aviso ? '<br>⚠ ' + esc(s.ultimo_aviso) : ''}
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
    e.target.disabled = true; e.target.textContent = 'Atualizando…';
    const r = await tentar(() => api('POST', '/api/conexa/sincronizar'));
    if (r) {
      // o botão sempre divide de novo os próximos dias, mesmo se o Conexa não responder (usa o que já tem)
      const div = r.erro_divisao ? ` · ${r.erro_divisao}` : r.atribuidos !== undefined
        ? ` · divisão: ${r.atribuidos} operador(es) ${d.modo === 'automatico' ? 'escalado(s)' : 'sugerido(s)'}` +
          (r.sem_operador ? `, ${r.sem_operador} sem ninguém disponível` : '') : '';
      r.ok ? toast(`Conexa atualizado: ${r.total} reserva(s), ${r.novos} nova(s), ${r.alterados} alterada(s), ${r.cancelados} cancelada(s)` + div, !!r.erro_divisao)
        : toast(`${r.erro}${div ? ' — dividido com as reservas que já estavam no app' + div : ''}`, true);
    }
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
    if (r) toast(`${r.confirmadas} confirmada(s). Os operadores já veem em "Minha agenda".`);
    telaAgenda();
  };
  ligarCards(d.agendamentos);
}

// ------------------------------------------------------------------ escala da equipe (admin)
let escInicio = hojeISO(), escDias = 7, escPessoa = '';
const horas = min => { const h = Math.floor(min / 60), m = min % 60; return m ? `${h}h${String(m).padStart(2, '0')}` : `${h}h`; };
const diaCurto = iso => new Date(iso.slice(0, 10) + 'T12:00:00').toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit' }).replace('.', '');

async function telaEscalas() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const q = `inicio=${escInicio}&dias=${escDias}` + (escPessoa ? `&pessoa=${escPessoa}` : '');
  const [d, todos] = await Promise.all([tentar(() => api('GET', `/api/escala-equipe?${q}`)),
    escPessoa ? tentar(() => api('GET', `/api/escala-equipe?inicio=${escInicio}&dias=1`)) : null]);
  if (!d) return;
  const lista = (todos || d).pessoas;
  const fim = somaDias(escInicio, escDias - 1);
  const maxMin = Math.max(60, ...d.pessoas.map(p => p.minutos));
  const linha = i => `<tr class="${i.cancelado ? 'cancelada' : ''}">
      <td class="quando"><b>${esc(diaCurto(i.inicio))}</b></td>
      <td class="mono">${hm(i.inicio)}–${hm(i.fim)}${i.total_turnos > 1 ? `<span class="muted"> · turno ${i.turno}/${i.total_turnos}</span>` : ''}</td>
      <td>${esc(i.sala || '—')}</td>
      <td class="cli">${esc(i.cliente || '—')}</td>
      <td>${i.cancelado ? '<span class="chip r">cancelada</span>'
        : i.imprevisto ? `<span class="chip r" title="${esc(i.imprevisto)}">imprevisto · precisa trocar</span>`
        : i.estado !== 'confirmada' ? '<span class="chip">sugerida</span>'
        : i.ciente ? '<span class="chip g">ciente</span>'
        : i.ciente_atrasado ? `<span class="chip r" title="Prazo era ${esc(quandoCurto(i.ciente_prazo))}">sem ciente no prazo</span>`
        : `<span class="chip ${i.aviso ? 'y' : ''}">${i.aviso ? 'mudou · ' : ''}aguardando ciente${i.ciente_prazo ? ' · até ' + esc(quandoCurto(i.ciente_prazo)) : ''}</span>`}</td>
      <td>${chipChecklist(i.checklist) || '<span class="muted">—</span>'}</td>
      <td><a class="btn ghost sm" href="#/gravacao/${i.agendamento_id}">Abrir</a></td>
    </tr>`;
  $app.innerHTML = `
    <div class="toolbar">
      <h1>Escala da equipe</h1><span class="sp"></span>
      <button class="btn ghost" data-mover="-1" title="Período anterior">◀</button>
      <input type="date" id="esc-ini" value="${escInicio}">
      <button class="btn ghost" data-mover="1" title="Próximo período">▶</button>
      <select id="esc-dias">${[[1, 'Um dia'], [7, '7 dias'], [14, '14 dias'], [31, '31 dias']].map(([n, r]) =>
        `<option value="${n}" ${n === escDias ? 'selected' : ''}>${r}</option>`).join('')}</select>
      <select id="esc-pessoa"><option value="">Todas as pessoas</option>${lista.map(p =>
        `<option value="${p.id}" ${String(p.id) === String(escPessoa) ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</select>
    </div>
    <p class="sync">${esc(dataLonga(escInicio))}${escDias > 1 ? ' até ' + esc(dataLonga(fim)).toLowerCase() : ''} · horas confirmadas, sem contar preparação</p>
    ${(d.sem_ciente || []).length ? `<div class="card cancel-alerta painel">
      <h2>Sem ciente no prazo <span class="chip r">${d.sem_ciente.length}</span></h2>
      <p class="small muted">O operador não tocou em “Estou ciente” dentro do prazo. Cobre pelo WhatsApp ou troque — a troca já sugere o próximo da fila.</p>
      <div class="tablewrap"><table><tbody>${d.sem_ciente.map(x => `<tr>
        <td class="quando"><b>${esc(diaCurto(x.inicio))}</b></td><td class="mono">${hm(x.inicio)}–${hm(x.fim)}</td>
        <td>${esc(x.sala || '—')}</td><td class="cli">${esc(x.operador)} · ${esc(x.cliente || '—')}<br><span class="small muted">prazo era ${esc(quandoCurto(x.prazo))}</span></td>
        <td><button class="btn sm" data-troca="${x.atribuicao_id}">Trocar operador</button></td></tr>`).join('')}
      </tbody></table></div></div>` : ''}
    ${d.trocar.length ? `<div class="card cancel-alerta painel">
      <h2>Precisa trocar operador <span class="chip r">${d.trocar.length}</span></h2>
      <p class="small muted">A reserva mudou no Conexa (horário, estúdio ou tipo) ou a pessoa lançou um imprevisto, e ela não pode mais fazer a gravação. Continua escalada até você trocar — a troca já sugere o próximo da fila.</p>
      <div class="tablewrap"><table><tbody>${d.trocar.map(x => `<tr>
        <td class="quando"><b>${esc(diaCurto(x.inicio))}</b></td><td class="mono">${hm(x.inicio)}–${hm(x.fim)}</td>
        <td>${esc(x.sala || '—')}</td><td class="cli">${esc(x.operador)} · ${esc(x.cliente || '—')}<br><span class="small muted">${esc(x.motivo)}</span></td>
        <td><button class="btn sm" data-troca="${x.atribuicao_id}">Trocar operador</button></td></tr>`).join('')}
      </tbody></table></div></div>` : ''}
    ${d.sem_operador.length ? `<div class="card falta painel">
      <h2>Sem operador <span class="chip y">${d.sem_operador.length}</span></h2>
      <div class="tablewrap"><table><tbody>${d.sem_operador.map(x => `<tr>
        <td class="quando"><b>${esc(diaCurto(x.inicio))}</b></td><td class="mono">${hm(x.inicio)}–${hm(x.fim)}</td>
        <td>${esc(x.sala || '—')}</td><td class="cli">${esc(x.cliente || '—')}</td>
        <td>${x.total_turnos > 1 ? `<span class="chip y">turno ${x.turnos_faltando.join(', ')}</span>` : ''}
          <a class="btn ghost sm" href="#/agenda?data=${x.inicio.slice(0, 10)}">Abrir na agenda</a></td></tr>`).join('')}
      </tbody></table></div></div>` : ''}
    ${(d.checklist_pendente || []).length ? `<div class="card falta painel">
      <h2>Checklist pendente <span class="chip y">${d.checklist_pendente.length}</span></h2>
      <p class="small muted">Gravações que já acabaram e ainda não tiveram o checklist concluído (com os links do material).</p>
      <div class="tablewrap"><table><tbody>${d.checklist_pendente.map(x => `<tr>
        <td class="quando"><b>${esc(diaCurto(x.inicio))}</b></td><td class="mono">${hm(x.inicio)}–${hm(x.fim)}</td>
        <td>${esc(x.sala || '—')}</td><td class="cli">${esc(x.operadores.join(', ') || 'sem operador')} · ${esc(x.cliente || '—')}</td>
        <td>${chipChecklist(x.checklist)} <a class="btn ghost sm" href="#/gravacao/${x.agendamento_id}">Abrir</a></td></tr>`).join('')}
      </tbody></table></div></div>` : ''}
    <div class="resumo-equipe">${d.pessoas.map(p => `
      <a class="resumo-pessoa" href="#pessoa-${p.id}">
        ${avatarHtml(p, 'sm')}
        <span class="rp-nome">${esc(p.nome)}${p.papel === 'chefe' ? ' <span class="chip">admin</span>' : ''}</span>
        <span class="rp-num">${horas(p.minutos)}</span>
        <span class="rp-sub">${p.itens.filter(i => !i.cancelado).length} gravação(ões)</span>
        <span class="bar"><i style="width:${Math.round(100 * p.minutos / maxMin)}%"></i></span>
      </a>`).join('')}</div>
    ${d.pessoas.map(p => `
      <section class="card painel" id="pessoa-${p.id}">
        <div class="painel-top">${avatarHtml(p, 'sm')}
          <h2>${esc(p.nome)}</h2><span class="muted small">Nível ${p.nivel}${p.papel === 'chefe' ? ' · admin' : ''}</span>
          <span class="sp"></span><b class="rp-num">${horas(p.minutos)}</b></div>
        ${p.itens.length ? `<div class="tablewrap"><table>
          <thead><tr><th>Dia</th><th>Horário</th><th>Estúdio</th><th>Cliente</th><th>Situação</th><th>Checklist</th><th></th></tr></thead>
          <tbody>${p.itens.map(linha).join('')}</tbody></table></div>`
        : '<p class="vazio-linha">Nenhuma gravação no período.</p>'}
      </section>`).join('')}`;
  const ir = () => telaEscalas();
  $app.querySelectorAll('[data-troca]').forEach(b => b.onclick = () => trocarOperador(+b.dataset.troca, ir));
  $app.querySelectorAll('[data-mover]').forEach(b => b.onclick = () => { escInicio = somaDias(escInicio, escDias * +b.dataset.mover); ir(); });
  $app.querySelector('#esc-ini').onchange = e => { if (e.target.value) { escInicio = e.target.value; ir(); } };
  $app.querySelector('#esc-dias').onchange = e => { escDias = +e.target.value; ir(); };
  $app.querySelector('#esc-pessoa').onchange = e => { escPessoa = e.target.value; ir(); };
  $app.querySelectorAll('.resumo-pessoa').forEach(a => a.onclick = ev => {
    ev.preventDefault(); document.getElementById(a.getAttribute('href').slice(1)).scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
}

const MOTIVO_SEM_OP = { espaco: 'Só espaço · sem operador', bloqueio: 'Bloqueio · ausência da equipe' };

function cardAgendamento(a) {
  const semOp = !a.cancelado && a.sem_operador_motivo && !a.forcar_operador;
  const falta = !!a.falta_operador;
  const sug = a.atribuicoes.some(t => t.estado === 'sugerida');
  const cls = a.cancelado ? 'cancel' : semOp ? 'semop' : falta ? 'falta' : sug ? 'sug' : 'ok';
  const turnos = a.turnos && a.turnos.length ? a.turnos : [{ indice: 1, total: 1, inicio: a.inicio, fim: a.fim, atribuicoes: a.atribuicoes, candidatos: a.candidatos }];
  const opcoes = (cands, sel) => `<option value="">— sem operador —</option>` + (cands || []).map(c =>
    `<option value="${c.id}" ${sel === c.id ? 'selected' : ''} ${c.bloqueado && sel !== c.id ? 'disabled' : ''}>${c.bloqueado ? '⛔' : c.apto ? '✓' : '✗'} ${esc(c.nome)} (N${c.nivel})${c.bloqueado ? ' — ' + esc(c.outra_sala) : c.motivo ? ' — ' + esc(c.motivo) : ''}</option>`).join('');
  const blocoTurno = tr => {
    const slots = [];
    for (let i = 0; i < Math.max(a.necessarios, tr.atribuicoes.length); i++) slots.push(tr.atribuicoes[i] || null);
    return `<div class="turno" data-turno="${tr.indice}">
      ${tr.total > 1 ? `<div class="turno-tit">Turno ${tr.indice} de ${tr.total} · ${hm(tr.inicio)}–${hm(tr.fim)}</div>` : ''}
      ${slots.map((at, i) => `
        <div class="op">
          <select data-slot="${i}">${opcoes(tr.candidatos, at ? at.operador_id : null)}</select>
          ${at ? `<span class="chip ${at.estado === 'confirmada' ? 'g' : ''}">${at.estado === 'confirmada' ? 'confirmada' : 'sugerida'}</span>` : ''}
          ${chipCiente(at)}
          ${at && at.ciente_atrasado ? `<button class="btn sm" data-troca="${at.id}">Trocar operador</button>` : ''}
          ${at && at.aviso ? `<span class="chip y" title="${esc(at.aviso)}">avisado da mudança</span>` : ''}
          ${at && at.imprevisto ? `<span class="chip r" title="${esc(at.imprevisto)}">imprevisto · precisa trocar</span>` : ''}
          ${at && at.telefone ? `<a class="btn ghost sm" target="_blank" rel="noopener" href="${esc(whatsapp(at.telefone, mensagemWhats(a)))}">WhatsApp</a>` : ''}
        </div>`).join('')}</div>`;
  };
  return `
  <div class="card ${cls}" data-id="${a.id}">
    <div class="card-top">
      <span class="hora">${hm(a.inicio)}–${hm(a.fim)}</span>
      <span class="sala">${esc(a.sala || 'Sem sala')}</span>
      <span class="cliente grow">${esc(a.cliente || '(cliente não informado)')}</span>
    </div>
    <div class="chips">
      ${semOp ? `<span class="chip semop">${MOTIVO_SEM_OP[a.sem_operador_motivo] || 'Sem operador'}</span>` : ''}
      ${a.cancelado ? `<span class="chip r">Cancelada${a.status_conexa === 'removida' ? ' (removida do Conexa)' : ''}</span>` : ''}
      ${a.tipo ? `<span class="chip">${esc(a.tipo)}</span>` : ''}
      ${a.pessoas ? `<span class="chip">Pessoas: ${esc(a.pessoas)}</span>` : ''}
      <span class="chip ${a.nivel_exigido > 1 ? 'y' : ''}">exige N${a.nivel_exigido}</span>
      <span class="chip">${a.origem === 'conexa' ? 'Conexa #' + a.conexa_id : 'lançada à mão'}</span>
      ${falta ? '<span class="chip y">falta operador</span>' : ''}
      ${sug ? '<span class="chip">sugestão — confirmar</span>' : ''}
      ${chipChecklist(a.checklist)}
      <a class="btn ghost sm" href="#/gravacao/${a.id}">Abrir gravação</a>
    </div>
    ${semOp ? `<div class="row"><span class="small muted">A descrição da reserva dispensa operador.</span>
      <button class="btn ghost sm" data-forcar="1">Precisa de operador</button></div>` : ''}
    ${a.cancelado || semOp ? '' : `
    <div class="ops">
      ${turnos.length > 1 ? `<div class="small muted">Reserva longa: ${turnos.length} turnos em revezamento.</div>` : ''}
      ${turnos.map(blocoTurno).join('')}
      <div class="row">
        ${sug ? '<button class="btn sm" data-acao="confirmar">✓ Confirmar</button>' : ''}
      </div>
    </div>
    ${a.avisos && a.avisos.length ? `<div class="avisos">⚠ ${a.avisos.map(esc).join(' · ')}</div>` : ''}`}
    ${descricaoHtml(a)}
    <details class="mais"><summary>Detalhes e ajustes</summary>

      <div class="row" style="margin-top:8px">
        <label class="row">Nível exigido <select data-campo="nivel_exigido">${[1, 2, 3].map(n => `<option ${n === a.nivel_exigido ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
        <label class="row">Operadores <select data-campo="operadores_necessarios">${[1, 2, 3, 4].map(n => `<option ${n === a.operadores_necessarios ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      </div>
      <p class="small muted" style="margin:6px 0 0">Nível exigido: 1 = qualquer operador · 2 = pleno ou sênior · 3 = só sênior.</p>
      <div class="field" style="margin-top:8px"><label>Nota do admin (o operador vê)</label>
        <textarea data-campo="nota_chefe" rows="2" style="width:100%">${esc(a.nota_chefe)}</textarea></div>
      ${a.origem === 'manual' ? '<div class="row" style="margin-top:8px"><button class="btn sm" data-acao="editar">Editar gravação</button><button class="btn danger sm" data-acao="apagar">Apagar gravação</button></div>' : ''}
    </details>
  </div>`;
}

function mensagemWhats(a) {
  return `Olá! Você tem uma gravação na FlexCast: ${dataLonga(a.inicio)} ${hm(a.inicio)}–${hm(a.fim)}, ${a.sala}` +
    `${a.cliente ? ' — ' + a.cliente : ''}${a.tipo ? ' (' + a.tipo + ')' : ''}. Confirme no app, por favor.`;
}

function ligarCards(lista) {
  $app.querySelectorAll('.card[data-id]').forEach(card => {
    const a = lista.find(x => x.id === +card.dataset.id);
    const enviarTurno = async (bloco, estado) => {
      const ids = [...bloco.querySelectorAll('select[data-slot]')].map(s => +s.value).filter(Boolean);
      if (new Set(ids).size !== ids.length) { toast('O mesmo operador aparece duas vezes.', true); return false; }
      return !!(await tentar(() => api('PUT', `/api/agendamentos/${a.id}/operadores`,
        { operador_ids: ids, estado, turno: +bloco.dataset.turno })));
    };
    card.querySelectorAll('.turno').forEach(bloco => bloco.querySelectorAll('select[data-slot]').forEach(s => s.onchange = async () => {
      const tr = (a.turnos || []).find(x => x.indice === +bloco.dataset.turno) || a;
      const c = (tr.candidatos || []).find(c => c.id === +s.value);
      // duas salas ao mesmo tempo nunca: o servidor também recusa
      if (c && c.bloqueado) { toast(`${c.nome} ${c.outra_sala}: ninguém opera duas salas ao mesmo tempo.`, true); telaAgenda(); return; }
      if (c && !c.apto && !confirm(`${c.nome}: ${c.motivo}. Escalar mesmo assim?`)) { telaAgenda(); return; }
      await enviarTurno(bloco, 'confirmada'); telaAgenda();
    }));
    card.querySelector('[data-acao=confirmar]')?.addEventListener('click', async () => {
      for (const bloco of card.querySelectorAll('.turno')) if (!(await enviarTurno(bloco, 'confirmada'))) break;
      telaAgenda();
    });
    card.querySelectorAll('[data-troca]').forEach(b => b.onclick = () => trocarOperador(+b.dataset.troca, telaAgenda));
    card.querySelector('[data-forcar]')?.addEventListener('click', async () => {
      if (await tentar(() => api('PATCH', `/api/agendamentos/${a.id}`, { forcar_operador: true }))) telaAgenda();
    });
    card.querySelector('[data-acao=editar]')?.addEventListener('click', () => formGravacao(a));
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

// Gravação manual (fora do Conexa): criar (a = null) ou editar uma já lançada.
async function formGravacao(a = null) {
  const estudios = await tentar(() => api('GET', '/api/estudios'));
  if (!estudios) return;
  const outro = a ? a.sala_id == null : false;
  const dataIni = a ? a.inicio.slice(0, 10) : diaAgenda;
  // estúdio da gravação que não aparece mais nas reservas do Conexa: continua como opção (nada troca sozinho)
  if (a && a.sala_id != null && !estudios.some(e => e.id === a.sala_id)) estudios.push({ id: a.sala_id, nome: a.sala });
  const opEstudio = estudios.map(e => `<option value="${e.id}" ${a && a.sala_id === e.id ? 'selected' : ''}>${esc(e.nome)}</option>`).join('');
  modal(`
    <h2>${a ? 'Editar gravação manual' : 'Nova gravação manual'}</h2>
    <p class="small muted">Gravações fora do Conexa: eventos do prédio, demandas internas, gravação externa no cliente… Entram na divisão automática como as outras.</p>
    <form id="fg">
      <div class="field"><label>Estúdio / local</label>
        <select name="estudio" required>
          <option value="" ${a ? '' : 'selected'} disabled>Escolha…</option>
          ${opEstudio}
          <option value="outro" ${outro ? 'selected' : ''}>Outro local (externa, auditório…)</option>
        </select></div>
      <div class="field" id="f-outro" ${outro ? '' : 'hidden'}><label>Qual local?</label><input name="outro" maxlength="120" value="${outro ? esc(a.sala) : ''}"></div>
      <div class="field"><label>Cliente / evento</label><input name="cliente" maxlength="200" value="${a ? esc(a.cliente) : ''}"></div>
      <div class="row">
        <div class="field grow"><label>Data</label><input type="date" name="data" value="${dataIni}" required></div>
        <div class="field"><label>Início</label><input type="time" name="ini" value="${a ? hm(a.inicio) : ''}" required></div>
        <div class="field"><label>Fim</label><input type="time" name="fim" value="${a ? hm(a.fim) : ''}" required></div>
      </div>
      <p class="small muted" id="f-virada" hidden>Termina no dia seguinte (passa da meia-noite).</p>
      <div class="row">
        <div class="field grow"><label>Tipo (ex.: Gravação, Live, Transmissão)</label><input name="tipo" maxlength="80" value="${a ? esc(a.tipo) : ''}"></div>
        <div class="field"><label>Nível exigido</label><select name="nivel">
          ${a ? '' : '<option value="">Automático</option>'}
          ${[1, 2, 3].map(n => `<option value="${n}" ${a && a.nivel_exigido === n ? 'selected' : ''}>N${n}</option>`).join('')}</select></div>
        <div class="field"><label>Operadores</label><select name="ops">
          ${[1, 2, 3, 4].map(n => `<option ${(a ? a.operadores_necessarios : 1) === n ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      </div>
      <p class="small muted" style="margin-top:0">Nível: 1 = qualquer operador · 2 = pleno ou sênior · 3 = só sênior. Automático usa a regra do tipo.</p>
      <div class="field"><label>Descrição / briefing (o operador vê)</label><textarea name="obs" rows="4">${a ? esc(a.observacoes) : ''}</textarea></div>
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">${a ? 'Salvar alterações' : 'Lançar gravação'}</button></div>
    </form>`, (m, fechar) => {
    const form = m.querySelector('#fg');
    const virada = () => {
      const ini = form.ini.value, fim = form.fim.value;
      m.querySelector('#f-virada').hidden = !(ini && fim && fim <= ini);
    };
    form.estudio.onchange = () => {
      const o = form.estudio.value === 'outro';
      m.querySelector('#f-outro').hidden = !o; form.outro.required = o;
      if (o) form.outro.focus();
    };
    form.outro.required = outro;
    form.ini.oninput = form.fim.oninput = virada;
    virada();
    m.querySelector('#cancelar').onclick = fechar;
    form.onsubmit = async e => {
      e.preventDefault();
      const f = new FormData(form);
      const o = f.get('estudio') === 'outro';
      const sala_id = o ? null : +f.get('estudio');
      const sala = o ? f.get('outro').trim() : form.estudio.selectedOptions[0].textContent;
      const ini = f.get('ini'), fimH = f.get('fim'), data = f.get('data');
      const inicio = `${data}T${ini}:00`, fim = `${fimH <= ini ? somaDias(data, 1) : data}T${fimH}:00`;
      const q = new URLSearchParams({ inicio, fim, sala });
      if (sala_id != null) q.set('sala_id', sala_id);
      if (a) q.set('ignorar', a.id);
      const ocupado = await tentar(() => api('GET', `/api/estudio-ocupado?${q}`));
      if (!ocupado) return;
      if (ocupado.length && !confirm(`${sala} já tem neste horário:\n` + ocupado.map(x =>
        `• ${x.cliente || 'sem cliente'} das ${hm(x.inicio)} às ${hm(x.fim)}${x.origem === 'manual' ? ' (lançada à mão)' : ''}`).join('\n') +
        '\n\nSalvar mesmo assim?')) return;
      const corpo = { sala, sala_id, cliente: f.get('cliente'), tipo: f.get('tipo'), observacoes: f.get('obs'),
        inicio, fim, operadores_necessarios: +f.get('ops') };
      if (f.get('nivel')) corpo.nivel_exigido = +f.get('nivel');
      const r = await tentar(() => a ? api('PATCH', `/api/agendamentos/${a.id}`, corpo) : api('POST', '/api/agendamentos', corpo));
      if (r) { fechar(); toast(a ? 'Gravação atualizada.' : 'Gravação lançada.'); diaAgenda = data; telaAgenda(); }
    };
  });
}

// ------------------------------------------------------------ MINHA AGENDA (todos; operadores são PJ: "agenda", não "escala")
async function telaMinha() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const d = await tentar(() => api('GET', '/api/minha-escala?dias=21'));
  if (!d) return;
  const porDia = {};
  d.agendamentos.forEach(a => (porDia[a.inicio.slice(0, 10)] ||= []).push(a));
  $app.innerHTML = `<h1>Minha agenda</h1>
    <p class="muted small">Gravações confirmadas para você nas próximas 3 semanas. Toque numa gravação para ver tudo e preencher o checklist; “Estou ciente” avisa o admin que você viu.</p>
    ${(d.checklist_pendente || []).length ? `<div class="card falta painel">
      <h2>Checklist pendente <span class="chip y">${d.checklist_pendente.length}</span></h2>
      <p class="small muted">Gravações suas que já acabaram e ainda não tiveram o checklist concluído.</p>
      ${d.checklist_pendente.map(x => `<a class="pendente-linha" href="#/gravacao/${x.id}">
        <b>${esc(diaCurto(x.inicio))} ${hm(x.inicio)}–${hm(x.fim)}</b> <span>${esc(x.sala)} · ${esc(x.cliente || '—')}</span>
        ${chipChecklist(x.checklist)}</a>`).join('')}</div>` : ''}
    ${(d.saidas || []).map(x => `<div class="aviso-mudanca saida"><b>Saiu da agenda</b> ${esc(x.texto)}
      <button class="btn sm" data-saida="${x.id}">Entendi</button></div>`).join('')}
    ${Object.keys(porDia).length ? Object.entries(porDia).map(([dia, ags]) => `
      <div class="dia-titulo">${esc(dataLonga(dia))}${dia === hojeISO() ? ' · hoje' : ''}</div>
      ${ags.map(a => {
        const minha = a.atribuicoes.find(t => t.operador_id === eu.id);
        const colegas = a.atribuicoes.filter(t => t.operador_id !== eu.id).map(t => t.operador);
        return `<div class="card clicavel ${a.cancelado ? 'cancel' : 'ok'}" data-abrir="${a.id}">
          <div class="card-top"><span class="hora">${hm(a.inicio)}–${hm(a.fim)}</span><span class="sala">${esc(a.sala)}</span>
            <span class="cliente grow">${esc(a.cliente)}</span></div>
          <div class="chips">
            ${a.cancelado ? '<span class="chip r">Cancelada</span>' : ''}
            ${a.tipo ? `<span class="chip">${esc(a.tipo)}</span>` : ''}
            ${a.pessoas ? `<span class="chip">Pessoas: ${esc(a.pessoas)}</span>` : ''}
            ${colegas.length && !a.meu_turno ? `<span class="chip">com ${esc(colegas.join(', '))}</span>` : ''}
            ${chipChecklist(a.checklist)}
          </div>
          ${a.meu_aviso ? `<div class="aviso-mudanca"><b>${a.cancelado ? 'Cancelada' : 'Mudou'}</b> ${esc(a.meu_aviso)}</div>` : ''}
          ${minha && minha.imprevisto ? `<div class="aviso-mudanca imprevisto"><b>Imprevisto</b> Você marcou ${esc(minha.imprevisto)}. O admin foi avisado; até ele trocar, a gravação continua com você.</div>` : ''}
          ${(a.meus_turnos || []).filter(t => t.total > 1).map(t => `<div class="turno-meu">
            <b>Seu turno: ${t.indice} de ${t.total} · ${hm(t.inicio)}–${hm(t.fim)}</b>
            ${t.recebe_de ? `<span>recebe de ${esc(t.recebe_de)} às ${hm(t.inicio)}</span>` : '<span>abre o estúdio</span>'}
            ${t.passa_para ? `<span>passa para ${esc(t.passa_para)} às ${hm(t.passa_as || t.fim)}</span>` : '<span>fecha o estúdio</span>'}
          </div>`).join('')}
          ${a.nota_chefe ? `<div class="det" style="color:var(--yellow)">Admin: ${esc(a.nota_chefe)}</div>` : ''}
          ${descricaoHtml(a)}
          <div class="row" style="margin-top:10px">${minha && minha.ciente
            ? '<span class="chip g">✓ ciente</span>'
            : `<button class="btn sm" data-ciente="${a.id}">${a.cancelado ? 'Entendi, está cancelada' : 'Estou ciente'}</button>
              ${a.meu_ciente && a.meu_ciente.prazo ? `<span class="prazo-ciente ${a.meu_ciente.atrasado ? 'atrasado' : ''}">${a.meu_ciente.atrasado
                ? `Prazo passou (${esc(quandoCurto(a.meu_ciente.prazo))}) — confirme agora`
                : `Confirme até ${esc(quandoCurto(a.meu_ciente.prazo))}`}</span>` : ''}`}
            ${a.cancelado ? '' : `<a class="btn ghost sm" href="#/gravacao/${a.id}">Abrir gravação e checklist</a>`}</div>
        </div>`;
      }).join('')}`).join('') : '<div class="vazio">Nenhuma gravação confirmada para você ainda.</div>'}`;
  $app.querySelectorAll('[data-saida]').forEach(b => b.onclick = async () => {
    if (await tentar(() => api('POST', `/api/minha-escala/saidas/${b.dataset.saida}/visto`))) telaMinha();
  });
  $app.querySelectorAll('[data-ciente]').forEach(b => b.onclick = async () => {
    if (await tentar(() => api('POST', '/api/minha-escala/ciente', { agendamento_id: +b.dataset.ciente }))) telaMinha();
  });
  // tocar no cartão (fora de botões e links) abre a gravação inteira
  $app.querySelectorAll('[data-abrir]').forEach(c => c.onclick = e => {
    if (e.target.closest('a, button, input, select, textarea') || getSelection().toString()) return;
    if (!c.classList.contains('cancel')) location.hash = `#/gravacao/${c.dataset.abrir}`;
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
    const r = await tentar(() => api('POST', `/api/disponibilidade/excecoes?usuario_id=${alvo}`, corpo));
    if (!r) return;
    telaDisponibilidade();
    if (!r.conflitos || !r.conflitos.length) return toast('Adicionada.');
    const proprio = alvo === eu.id;
    modal(`<h2>${proprio ? 'Você já tem gravação nesse horário' : 'A pessoa já está escalada nesse horário'}</h2>
      <p class="muted">${r.conflitos.length > 1 ? 'Estas gravações confirmadas batem' : 'Esta gravação confirmada bate'} com o imprevisto:</p>
      ${r.conflitos.map(c => `<div class="aviso-mudanca"><b>${esc(diaCurto(c.inicio))} · ${hm(c.inicio)}–${hm(c.fim)}</b>
        ${esc(c.sala || '')} · ${esc(c.cliente || '')}</div>`).join('')}
      <p class="small" style="margin-top:14px">${proprio
        ? 'O admin já foi avisado e vai decidir a troca. Até ele trocar, a gravação continua com você — se puder, fale com ele também.'
        : 'Ela continua escalada até você trocar o operador na Agenda.'}</p>
      <div class="row" style="margin-top:16px"><span class="grow"></span><button class="btn" data-ok>Entendi</button></div>`,
      (m, fechar) => { m.querySelector('[data-ok]').onclick = fechar; });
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
// Login local: o chefe cadastra cada pessoa com login e senha e pode redefinir a senha.
// Keycloak: pessoas e papéis vêm dos grupos; o chefe ajusta só o que é da escala.
async function telaEquipe() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const lista = await tentar(() => api('GET', '/api/usuarios'));
  if (!lista) return;
  const naFila = p => p.ativo && p.opera;
  const fila = lista.filter(naFila);  // já vem na ordem da fila
  const nota = LOCAL()
    ? 'Cadastre cada pessoa com um login e uma senha inicial e passe para ela pessoalmente. Ela troca a senha, a foto, o e-mail e o telefone no “Meu perfil” (tocando no nome, no topo); se esquecer, use “Senha” para definir outra. Admins também têm login próprio.'
    : 'Para incluir alguém, coloque a pessoa no grupo do app no Keycloak (BR Conecta): ela aparece aqui no primeiro login. Admin ou operador também é definido lá.';
  $app.innerHTML = `
    <div class="toolbar"><h1>Equipe</h1><span class="grow"></span>${LOCAL() ? '<button class="btn" id="nova">+ Nova pessoa</button>' : ''}</div>
    <div class="note">${nota}</div>
    <div class="card tablewrap"><table>
      <tr><th title="Fila de prioridade: o 1º recebe primeiro">Fila</th><th>Nome</th><th>${LOCAL() ? 'Login' : 'E-mail'}</th><th>WhatsApp</th><th>Nível</th><th>Papel</th><th>Na escala</th><th>Status</th><th></th></tr>
      ${lista.map(p => `<tr class="${p.ativo ? '' : 'muted'}">
        <td class="fila">${naFila(p) ? `<b>${fila.indexOf(p) + 1}º</b>
          <button class="btn ghost sm" data-sobe="${p.id}" title="Subir na fila" ${fila.indexOf(p) === 0 ? 'disabled' : ''}>↑</button>
          <button class="btn ghost sm" data-desce="${p.id}" title="Descer na fila" ${fila.indexOf(p) === fila.length - 1 ? 'disabled' : ''}>↓</button>` : '<span class="muted">—</span>'}</td>
        <td><span class="pessoa-nome">${avatarHtml(p, 'sm')}<b>${esc(p.nome)}</b>${p.id === eu.id ? ' <span class="small muted">(você)</span>' : ''}</span></td>
        <td class="mono">${LOCAL() ? (esc(p.login) || '<span class="muted">sem login</span>') : esc(p.email)}</td>
        <td>${esc(p.telefone) || '<span class="muted">—</span>'}</td>
        <td>${p.nivel}</td><td>${p.papel === 'chefe' ? '<span class="chip g">Admin</span>' : 'Operação'}</td>
        <td>${p.opera ? 'sim' : 'não'}</td>
        <td><span class="chip ${p.ativo ? 'g' : 'r'}">${p.ativo ? 'Ativo' : 'Desativado'}</span></td>
        <td class="acoes"><button class="btn ghost sm" data-ed="${p.id}">Editar</button>
          ${LOCAL() ? `<button class="btn ghost sm" data-senha="${p.id}">${p.login ? 'Senha' : 'Criar login'}</button>` : ''}</td></tr>`).join('')}
    </table></div>
    <p class="small muted"><b>Fila:</b> na sugestão automática, o 1º recebe as gravações que puder; o seguinte só o que o anterior não pode, e assim por diante. Ninguém recebe sozinho além do teto de horas do dia (Configurações): sem ninguém livre, a gravação fica “falta operador” para você decidir. Admins que também operam vêm sempre depois de todos os operadores.</p>
    <p class="small muted">O nível define quais gravações a pessoa recebe na divisão automática: <b>1 · iniciante</b> só as comuns, <b>2 · pleno</b> também lives, transmissões e verticais, <b>3 · sênior</b> todas, inclusive externas (regras em Configurações → Nível mínimo por palavra). Toque em Editar para ver a explicação de cada nível.</p>`;
  const achar = id => lista.find(p => p.id === +id);
  $app.querySelectorAll('[data-ed]').forEach(b => b.onclick = () => formPessoa(achar(b.dataset.ed)));
  $app.querySelectorAll('[data-senha]').forEach(b => b.onclick = () => formRedefinirSenha(achar(b.dataset.senha)));
  $app.querySelector('#nova')?.addEventListener('click', formNovaPessoa);
  const mover = async (id, passo) => {
    const ordem = fila.map(p => p.id), i = ordem.indexOf(+id), j = i + passo;
    if (j < 0 || j >= ordem.length) return;
    [ordem[i], ordem[j]] = [ordem[j], ordem[i]];
    if (await tentar(() => api('PUT', '/api/equipe/ordem', { ids: ordem }))) telaEquipe();
  };
  $app.querySelectorAll('[data-sobe]').forEach(b => b.onclick = () => mover(b.dataset.sobe, -1));
  $app.querySelectorAll('[data-desce]').forEach(b => b.onclick = () => mover(b.dataset.desce, 1));
}

const opcoesNivel = sel => [1, 2, 3].map(n => `<option value="${n}" ${n === sel ? 'selected' : ''}>${NIVEIS[n]}</option>`).join('');

// O que cada nível significa, a partir das regras de Configurações ("Nível mínimo por palavra")
const NOME_PALAVRA = { live: 'Live', transmiss: 'Transmissão', vertical: 'Vertical', externa: 'Externa' };
const REGRAS_NIVEL_PADRAO = { live: 2, transmiss: 2, vertical: 2, externa: 3 };
let regrasNivelCache = null;
async function regrasNivel() {
  if (!regrasNivelCache) {
    try { regrasNivelCache = JSON.parse((await api('GET', '/api/config')).niveis_por_tipo || '{}'); } catch { return REGRAS_NIVEL_PADRAO; }
  }
  return regrasNivelCache;
}
function textosNiveis(regras) {
  const por = { 2: [], 3: [] };
  for (const [palavra, n] of Object.entries(regras || {})) {
    if (+n === 2 || +n === 3) por[+n].push(NOME_PALAVRA[palavra.toLowerCase()] || palavra);
  }
  return {
    1: 'Gravações comuns: tudo o que não pede nível maior (podcast, vídeo gravado, aula…).',
    2: `Tudo do nível 1${por[2].length ? ` e também ${por[2].join(', ')}` : ''}.`,
    3: `Todas as gravações${por[3].length ? `, inclusive ${por[3].join(', ')}` : ''}. Fica guardado para as mais difíceis.`,
  };
}
// Lista os três níveis embaixo do <select name="nivel"> e destaca o escolhido
async function ligarAjudaNivel(raiz) {
  const sel = raiz.querySelector('select[name="nivel"]'), caixa = raiz.querySelector('[data-ajuda-nivel]');
  if (!sel || !caixa) return;
  const textos = textosNiveis(await regrasNivel());
  const desenhar = () => {
    caixa.innerHTML = [1, 2, 3].map(n => `<li class="${n === +sel.value ? 'atual' : ''}"><b>${NIVEIS[n]}</b> — ${esc(textos[n])}</li>`).join('');
  };
  sel.addEventListener('change', desenhar);
  desenhar();
}

function formNovaPessoa() {
  modal(`<h2>Nova pessoa</h2>
    <form id="fn" autocomplete="off">
      <div class="field"><label>Nome</label><input name="nome" required maxlength="120"></div>
      <div class="field"><label>Login (para entrar no app)</label>
        <input name="login" required autocapitalize="none" spellcheck="false" placeholder="ex.: ana.silva">
        <div class="small muted">3 a 40 letras minúsculas, números, ponto, hífen ou sublinhado.</div></div>
      ${campoSenha('senha', 'Senha inicial (mínimo 8 caracteres)')}
      <div class="field"><label>Papel</label><select name="papel">
        <option value="operador">Operação — vê a própria agenda e a disponibilidade</option>
        <option value="chefe">Admin — monta a escala e cadastra a equipe</option></select></div>
      <div class="field"><label>Nível</label><select name="nivel">${opcoesNivel(1)}</select>
        <ul class="niveis-ajuda" data-ajuda-nivel></ul></div>
      <div class="field"><label>WhatsApp (com DDD)</label><input name="telefone" placeholder="62 99999-0000"></div>
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Cadastrar</button></div>
    </form>`, (m, fechar) => {
    ligarVerSenha(m);
    ligarAjudaNivel(m);
    const f = m.querySelector('#fn');
    f.nome.oninput = () => { if (!f.login.dataset.mexeu) f.login.value = sugerirLogin(f.nome.value); };
    f.login.oninput = () => { f.login.dataset.mexeu = '1'; f.login.value = f.login.value.toLowerCase(); };
    m.querySelector('#cancelar').onclick = fechar;
    f.onsubmit = async e => {
      e.preventDefault();
      const corpo = { nome: f.nome.value.trim(), login: f.login.value.trim(), senha: f.senha.value, papel: f.papel.value,
        nivel: +f.nivel.value, telefone: f.telefone.value };
      const r = await tentar(() => api('POST', '/api/usuarios', corpo));
      if (r) { fechar(); toast(`${r.nome} cadastrado. Login: ${r.login}`); telaEquipe(); }
    };
  });
}

function sugerirLogin(nome) {
  const p = nome.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9 ]/g, '').trim().split(/\s+/).filter(Boolean);
  return p.length > 1 ? `${p[0]}.${p[p.length - 1]}` : (p[0] || '');
}

function formRedefinirSenha(p) {
  const novo = !p.login;
  modal(`<h2>${novo ? 'Criar login' : 'Redefinir senha'}</h2>
    <p class="small muted" style="margin-top:-8px">${esc(p.nome)}${novo ? '' : ` · login <span class="mono">${esc(p.login)}</span>`}</p>
    <form id="fr" autocomplete="off">
      ${novo ? `<div class="field"><label>Login</label><input name="login" required autocapitalize="none" spellcheck="false" value="${esc(sugerirLogin(p.nome))}"></div>` : ''}
      ${campoSenha('senha', novo ? 'Senha inicial (mínimo 8 caracteres)' : 'Nova senha (mínimo 8 caracteres)')}${campoSenha('conf', 'Repita a nova senha')}
      <p class="small muted">${p.id === eu.id ? 'É a sua própria senha.' : 'A pessoa será desconectada e precisará entrar com a senha nova.'}</p>
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Redefinir</button></div>
    </form>`, (m, fechar) => {
    ligarVerSenha(m);
    m.querySelector('#cancelar').onclick = fechar;
    m.querySelector('#fr').onsubmit = async e => {
      e.preventDefault(); const f = e.target;
      if (f.senha.value !== f.conf.value) return toast('As duas senhas não são iguais.', true);
      const corpo = { senha: f.senha.value };
      if (novo) corpo.login = f.login.value.trim().toLowerCase();
      if (await tentar(() => api('POST', `/api/usuarios/${p.id}/senha`, corpo))) {
        fechar(); toast(novo ? `Login de ${p.nome} criado: ${corpo.login}` : `Senha de ${p.nome} redefinida.`);
        if (novo) telaEquipe();
      }
    };
  });
}

function formPessoa(p) {
  modal(`
    <h2>${esc(p.nome)}</h2>
    ${LOCAL() ? `<p class="small muted" style="margin-top:-8px">login <span class="mono">${esc(p.login) || '—'}</span></p>`
    : `<p class="small muted" style="margin-top:-8px">${esc(p.email)} · ${p.papel === 'chefe' ? 'Admin' : 'Operação'} (definido no Keycloak)</p>`}
    <form id="fp">
      ${LOCAL() ? `<div class="field"><label>Nome</label><input name="nome" value="${esc(p.nome)}" required maxlength="120"></div>
      <div class="field"><label>Papel</label><select name="papel" ${p.id === eu.id ? 'disabled' : ''}>
        <option value="operador" ${p.papel === 'operador' ? 'selected' : ''}>Operação</option>
        <option value="chefe" ${p.papel === 'chefe' ? 'selected' : ''}>Admin</option></select></div>` : ''}
      <div class="field"><label>WhatsApp (com DDD)</label><input name="telefone" value="${esc(p.telefone)}" placeholder="62 99999-0000"></div>
      <div class="field"><label>Nível</label><select name="nivel">${opcoesNivel(p.nivel)}</select>
        <ul class="niveis-ajuda" data-ajuda-nivel></ul></div>
      <div class="field"><label><input type="checkbox" name="opera" ${p.opera ? 'checked' : ''}> Entra na escala (opera gravações)</label></div>
      <div class="field"><label><input type="checkbox" name="ativo" ${p.ativo ? 'checked' : ''} ${p.id === eu.id ? 'disabled' : ''}> Ativo (desmarque para tirar o acesso a este app)</label></div>
      <div class="row"><span class="grow"></span><button type="button" class="btn ghost" id="cancelar">Cancelar</button><button class="btn">Salvar</button></div>
    </form>`, (m, fechar) => {
    ligarAjudaNivel(m);
    m.querySelector('#cancelar').onclick = fechar;
    m.querySelector('#fp').onsubmit = async e => {
      e.preventDefault();
      const f = e.target;
      const corpo = { telefone: f.telefone.value, nivel: +f.nivel.value, opera: f.opera.checked };
      if (p.id !== eu.id) corpo.ativo = f.ativo.checked;
      if (LOCAL()) { corpo.nome = f.nome.value.trim(); if (p.id !== eu.id) corpo.papel = f.papel.value; }
      if (await tentar(() => api('PATCH', `/api/usuarios/${p.id}`, corpo))) { fechar(); toast('Salvo.'); telaEquipe(); }
    };
  });
}

// ------------------------------------------------------------ CONFIGURAÇÕES (chefe)
async function telaConfig() {
  $app.innerHTML = '<p class="muted">Carregando…</p>';
  const [c, hist] = await Promise.all([tentar(() => api('GET', '/api/config')), tentar(() => api('GET', '/api/historico'))]);
  if (!c) return;
  const g = c.gwapi || {};
  const fonte = c.fonte || { tipo: 'gwapi', configurado: g.configurado };
  const s = c.sync || {};
  const d = c.distribuicao || {};
  $app.innerHTML = `
    <h1>Configurações</h1>
    <div class="layout">
    <div>
    <div class="card">
      <h2>Conexa ${fonte.tipo === 'api' ? '(API direta)' : fonte.tipo === 'nenhuma' ? '(desligado)' : '(pelo gwapi)'}</h2>
      ${fonte.tipo === 'nenhuma' ? '<div class="note">A leitura do Conexa está desligada neste servidor (CONEXA_FONTE=nenhuma). A agenda mostra só as gravações cadastradas à mão até a liberação do gwapi ou do token.</div>' : ''}
      ${fonte.configurado || fonte.tipo === 'nenhuma' ? '' : `<div class="note err">A leitura do Conexa não está configurada neste servidor (${fonte.tipo === 'api'
        ? 'CONEXA_BASE_URL e CONEXA_TOKEN' : 'GWAPI_BASE_URL, GWAPI_CLIENT e GWAPI_SECRET_HEX'} no .env). Sem ela, só as gravações cadastradas à mão aparecem.</div>`}
      <table>
        ${fonte.tipo === 'api' ? `
        <tr><td class="muted">Endereço</td><td class="mono">${esc(fonte.conexa_base_url) || '—'}</td></tr>
        <tr><td class="muted">Token</td><td>${fonte.configurado ? 'configurado no servidor' : 'não configurado'}</td></tr>` : `
        <tr><td class="muted">Gateway</td><td class="mono">${esc(g.base_url) || '—'}</td></tr>
        <tr><td class="muted">Cliente</td><td class="mono">${esc(g.cliente) || '—'}</td></tr>
        <tr><td class="muted">Operações</td><td class="mono">${esc(g.op_reservas)}<br>${esc(g.op_cliente)}</td></tr>`}
        <tr><td class="muted">Última leitura</td><td>${s.ultima_sync ? `${dataLonga(s.ultima_sync)} ${hm(s.ultima_sync)} · ${s.ultima_qtd ?? 0} reservas` : 'ainda não'}</td></tr>
        ${s.ultimo_request_id ? `<tr><td class="muted">Request-id</td><td class="mono">${esc(s.ultimo_request_id)}</td></tr>` : ''}
        ${s.ultimo_erro ? `<tr><td class="muted">Erro</td><td style="color:var(--error)">${esc(s.ultimo_erro)}</td></tr>` : ''}
        ${s.ultimo_aviso ? `<tr><td class="muted">Aviso</td><td style="color:var(--warning-dark)">${esc(s.ultimo_aviso)}</td></tr>` : ''}
      </table>
      <p class="small muted">${fonte.tipo === 'api' ? 'O token do Conexa' : 'A chave HMAC'} fica só no servidor (variável de ambiente), nunca nesta tela. Para trocar, fale com quem administra o deploy.</p>
      <h3>Divisão automática</h3>
      <table>
        <tr><td class="muted">Situação</td><td>${c.distribuir_ao_sincronizar !== '1' ? 'desligada'
          : c.modo_distribuicao === 'automatico' ? 'ligada · já entra confirmada' : 'ligada · fica como sugestão para o admin confirmar'}</td></tr>
        <tr><td class="muted">Última divisão</td><td>${d.ultima ? `${dataLonga(d.ultima)} ${hm(d.ultima)} · ${d.atribuidos} escalada(s), ${d.sem_operador} sem operador` : 'ainda não rodou desde que o servidor subiu'}</td></tr>
        ${d.erro ? `<tr><td class="muted">Erro</td><td style="color:var(--error)">${esc(d.erro)}</td></tr>` : ''}
      </table>
      <p class="small muted">O servidor divide sozinho os próximos dias a cada leitura do Conexa, mesmo se ele não responder (usa as reservas já salvas). Quem já está escalado não é trocado.</p>
    </div>
    <form class="card" id="fc">
      <h2>Leitura das reservas</h2>
      <div class="field"><label>IDs das salas que viram gravação (separados por vírgula — precisam estar liberadas no grant do gwapi)</label>
        <input name="conexa_salas" style="width:100%" value="${esc(c.conexa_salas)}"></div>
      <div class="row">
        <div class="field"><label>Ler a cada (min)</label><input name="sync_intervalo_min" type="number" min="2" value="${esc(c.sync_intervalo_min)}"></div>
        <div class="field"><label>Dias à frente</label><input name="sync_dias" type="number" min="0" max="60" value="${esc(c.sync_dias)}"></div>
      </div>
      <h3>Distribuição</h3>
      <div class="field"><label>Modo</label><select name="modo_distribuicao" style="width:100%">
        <option value="sugestao" ${c.modo_distribuicao === 'sugestao' ? 'selected' : ''}>O app sugere, o admin confirma</option>
        <option value="automatico" ${c.modo_distribuicao === 'automatico' ? 'selected' : ''}>Automático (já entra confirmado)</option></select></div>
      <div class="field"><label><input type="checkbox" name="distribuir_ao_sincronizar" ${c.distribuir_ao_sincronizar === '1' ? 'checked' : ''}>
        Distribuir sozinho as gravações novas que chegarem do Conexa</label></div>
      <div class="row">
        <div class="field"><label>Preparação antes (min)</label><input name="folga_antes_min" type="number" min="0" value="${esc(c.folga_antes_min)}"></div>
        <div class="field"><label>Pós-gravação depois (min)</label><input name="folga_depois_min" type="number" min="0" value="${esc(c.folga_depois_min)}"></div>
      </div>
      <h3>Revezamento em turnos</h3>
      <div class="row">
        <div class="field"><label>Horas por turno (0 desliga)</label><input name="turno_max_horas" type="number" min="0" step="0.5" value="${esc(c.turno_max_horas)}"></div>
        <div class="field"><label>Passagem entre turnos (min)</label><input name="turno_passagem_min" type="number" min="0" value="${esc(c.turno_passagem_min)}"></div>
      </div>
      <div class="field"><label>Teto de horas por pessoa no dia (0 desliga)</label><input name="teto_horas_dia" type="number" min="0" max="24" step="0.5" value="${esc(c.teto_horas_dia)}"></div>
      <p class="small muted">Ninguém é escalado automaticamente além do teto: a gravação vai para o próximo da fila (Equipe) e, se ninguém couber, fica “falta operador”. Escalar acima do teto só à mão, com confirmação.</p>
      <div class="field"><label>Equilíbrio na semana, em horas (0 desliga)</label><input name="equilibrio_semana_horas" type="number" min="0" max="60" step="0.5" value="${esc(c.equilibrio_semana_horas)}"></div>
      <p class="small muted">Quem já tem essas horas a mais na semana do que o colega disponível com menos horas passa a vez. Entre os que estão equilibrados, vale a ordem da fila.</p>
      <div class="field"><label>Prazo para o operador dar “Estou ciente”, em horas (0 desliga)</label><input name="prazo_ciente_horas" type="number" min="0" max="168" step="1" value="${esc(c.prazo_ciente_horas)}"></div>
      <p class="small muted">Conta de quando a gravação é confirmada para a pessoa (ou de quando a reserva muda) e nunca passa do início. Passou, ela aparece em “Sem ciente no prazo” na Escala da equipe, com o botão de troca.</p>
      <p class="small muted">Reserva mais longa que isso é dividida em turnos de tamanho parecido, cada um com um operador. Ninguém pega dois turnos seguidos.</p>
      <h3>Reservas sem operador</h3>
      <div class="field"><label>Palavras na descrição que indicam “só espaço” (separadas por vírgula)</label>
        <input name="palavras_so_espaco" style="width:100%" value="${esc(c.palavras_so_espaco)}"></div>
      <div class="field"><label>Palavras que indicam bloqueio da equipe</label>
        <input name="palavras_bloqueio" style="width:100%" value="${esc(c.palavras_bloqueio)}"></div>
      <div class="field"><label>Nível mínimo por palavra no tipo/sala (JSON) — ex.: {"live": 2, "transmiss": 2}</label>
        <textarea name="niveis_por_tipo" rows="3" style="width:100%">${esc(c.niveis_por_tipo)}</textarea></div>
      <h3>Checklist da gravação</h3>
      <div class="field"><label>Itens do checklist (um por linha)</label>
        <textarea name="checklist_itens" rows="12" style="width:100%">${esc((() => { try { return JSON.parse(c.checklist_itens || '[]').join('\n'); } catch { return ''; } })())}</textarea></div>
      <p class="small muted">Mudar a lista vale para as próximas gravações; checklist já começado mantém os itens que tinha.</p>
      <div class="field"><label>E-mail de envio do material (botão “Copiar e-mail” na gravação)</label>
        <textarea name="email_envio" rows="9" style="width:100%">${esc(c.email_envio)}</textarea></div>
      <div class="field"><label>E-mail de lembrete</label>
        <textarea name="email_lembrete" rows="9" style="width:100%">${esc(c.email_lembrete)}</textarea></div>
      <p class="small muted">Ao copiar na tela da gravação, {cliente}, {data} e {link} viram o nome do cliente, a data da gravação e o link do Drive do checklist.</p>
      <div class="row"><span class="grow"></span><button class="btn">Salvar</button></div>
    </form>
    </div>
    <aside class="card side">
      <h2>Histórico</h2>
      ${(hist || []).map(h => `<div class="small pessoa">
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
    if (await tentar(() => api('PUT', '/api/config', corpo))) { regrasNivelCache = null; toast('Configurações salvas.'); telaConfig(); }
  };
}

// ------------------------------------------------------------ início
(async () => {
  const erro = new URLSearchParams(location.search).get('erro');
  if (erro) toast(erro, true);
  try { modoLogin = (await (await fetch('/api/auth/modo')).json()).modo || 'local'; } catch { /* mantém local */ }
  try { eu = await api('GET', '/api/me'); iniciar(); } catch { mostrarLogin(); }
})();
