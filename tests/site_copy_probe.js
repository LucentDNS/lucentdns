// 订阅页“复制订阅地址”交互探针（Node，无第三方依赖）
//
// 目的：直接执行 index.html 里那段**真实的内联脚本**，而不是复制一份逻辑来测，
// 并且用真实 HTML 里的卡片结构（data-copy 按钮 + data-fallback 兜底框）构建伪 DOM，
// 这样“按钮文案、复制的字符串、兜底输入框的值”三者的一致性就被真的跑到了。
//
// 用法：node tests/site_copy_probe.js <index.html 路径> <base url>
// 输出：一行 JSON，由 tests/site_page.py 断言。
'use strict';

const fs = require('fs');
const vm = require('vm');

const htmlPath = process.argv[2];
const baseUrl = process.argv[3];
const html = fs.readFileSync(htmlPath, 'utf8');

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
if (!scriptMatch) {
  console.log(JSON.stringify({ error: '页面里没有内联脚本' }));
  process.exit(0);
}
const code = scriptMatch[1];

// ---- 从真实 HTML 里取每张卡的 (按钮地址, 兜底输入框地址)
function decode(s) {
  return s
    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&#39;/g, "'");
}

const cards = [];
const articleRe = /<article[^>]*data-sub[^>]*>([\s\S]*?)<\/article>/g;
let m;
while ((m = articleRe.exec(html)) !== null) {
  const body = m[1];
  const btnMatch = body.match(/<button[^>]*data-copy="([^"]*)"/);
  if (!btnMatch) { continue; }
  const fbIdx = body.indexOf('data-fallback');
  let inputValue = null;
  if (fbIdx >= 0) {
    const tail = body.slice(fbIdx);
    const inMatch = tail.match(/<input[^>]*value="([^"]*)"/);
    if (inMatch) { inputValue = decode(inMatch[1]); }
  }
  cards.push({ url: decode(btnMatch[1]), fallbackValue: inputValue });
}

function makeEl(extra) {
  const el = {
    attrs: {},
    dataset: {},
    children: [],
    listeners: [],
    hidden: false,
    textContent: '',
    value: '',
    style: {},
    className: '',
    classList: {
      added: [],
      removed: [],
      add(...c) { this.added.push(...c); el.className = (el.className + ' ' + c.join(' ')).trim(); },
      remove(...c) { this.removed.push(...c); },
    },
    addEventListener(type, fn) { if (type === 'click') { el.listeners.push(fn); } },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(el.attrs, k) ? el.attrs[k] : null; },
    setAttribute(k, v) { el.attrs[k] = v; },
    focus() { el.focused = true; },
    select() { el.selected = true; },
    appendChild(c) { el.children.push(c); return c; },
    removeChild(c) { el.children = el.children.filter((x) => x !== c); return c; },
    querySelector(sel) {
      if (sel === 'input') { return el.input || null; }
      return null;
    },
  };
  return Object.assign(el, extra || {});
}

function buildDom() {
  const buttons = [];
  const cardsDom = [];
  cards.forEach((c) => {
    buttons.push(makeEl({ attrs: { 'data-copy': c.url } }));
    cardsDom.push({
      url: c.url,
      fallbackValue: c.fallbackValue,
      input: makeEl({ value: '' }),
      box: null,
    });
  });
  cardsDom.forEach((c, i) => {
    c.box = makeEl({ hidden: true, input: c.input });
    // 卡片本身只承担“找到兜底框”的职责
    const card = makeEl({});
    card.querySelector = (sel) => (sel === '[data-fallback]' ? c.box : null);
    buttons[i].closest = (sel) => (sel === '[data-sub]' ? card : null);
  });

  const doc = {
    _created: [],
    querySelectorAll(sel) {
      if (sel === '[data-copy]') { return buttons; }
      return [];
    },
    createElement(tag) {
      const el = makeEl({ tagName: tag });
      doc._created.push(el);
      return el;
    },
    body: makeEl({}),
    execCommand: () => true,
  };
  return { doc, buttons, cardsDom };
}

function runScenario(mode, base) {
  const { doc, buttons, cardsDom } = buildDom();
  const copied = [];
  const navigator = {
    clipboard: {
      writeText(text) {
        copied.push({ via: 'clipboard', text });
        const reject = mode === 'clipboard-rejects' || mode === 'both-fail';
        return reject ? Promise.reject(new Error('denied')) : Promise.resolve();
      },
    },
  };
  if (mode === 'clipboard-missing') { navigator.clipboard = undefined; }
  if (mode === 'both-fail') {
    doc.execCommand = () => false;
  }
  const legacyValues = [];
  const origCreate = doc.createElement;
  doc.createElement = (tag) => {
    const el = origCreate(tag);
    let stored = '';
    Object.defineProperty(el, 'value', {
      get() { return stored; },
      set(v) { stored = v; legacyValues.push({ tag, value: v }); },
    });
    return el;
  };

  const sandbox = {
    document: doc,
    navigator,
    window: {},
    setTimeout: () => 0,
    Promise,
    Array,
    Error,
    console,
  };
  vm.runInNewContext(code, sandbox, { filename: 'site-inline.js' });

  const results = [];
  const clicks = buttons.map((btn, i) => {
    const fn = btn.listeners[0];
    const ret = fn ? fn() : null;
    return Promise.resolve(ret).then(() => {
      const card = cardsDom[i];
      results[i] = {
        url: btn.getAttribute('data-copy'),
        state: btn.dataset.state || '',
        text: btn.textContent,
        fallbackHidden: card.box.hidden,
        fallbackValue: card.input.value,
        expectedFallback: card.fallbackValue,
        focused: !!card.input.focused,
      };
    });
  });
  return Promise.all(clicks).then(() => ({
    mode,
    base,
    buttonCount: buttons.length,
    copied,
    legacyValues: legacyValues.filter((x) => x.tag === 'textarea'),
    results,
  }));
}

Promise.all([
  runScenario('clipboard-ok', baseUrl),
  runScenario('clipboard-rejects', baseUrl),
  runScenario('clipboard-missing', baseUrl),
  runScenario('both-fail', baseUrl),
]).then((all) => {
  console.log(JSON.stringify({ cards, scenarios: all }));
}).catch((e) => {
  console.log(JSON.stringify({ error: String(e && e.stack || e) }));
});
