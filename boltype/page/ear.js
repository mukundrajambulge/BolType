// Never shown. Hears the words for the live text with TinyASR (Telegram, Apache License 2.0), on this PC only; see boltype/ear.py.
'use strict';
const FILES = 'https://models.lekhani.local/', RATE = 16000, STEP = 1600;
const SURE = [[1, .85], [2, .75], [5, .6], [10, .6], [20, .6]];  // seconds heard, how sure the language has to be by then
const view = window.chrome.webview, models = {}, decoder = new TextDecoder(), encoder = new TextEncoder();
let x, names, listener, piece = null, language = 'mr';

const bytes = () => new Uint8Array(x.memory.buffer);
function text(at) {
  const all = bytes();
  return at ? decoder.decode(all.slice(at, all.indexOf(0, at))) : '';
}
function put(data) {
  const at = x.tinyasr_alloc(data.length);
  bytes().set(data, at);
  return [at, data.length];
}
function lend(data, use) {
  const at = put(data);
  try { return use(...at); } finally { x.tinyasr_dealloc(...at); }
}
const sound = (pcm, use) => lend(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength), at => use(at, pcm.length));
function orError(make) {
  return lend(new Uint8Array(512), (at, n) => {
    const made = make(at, n);
    if (!made) throw new Error(text(at) || 'the live listener did not start');
    return made;
  });
}
async function file(name) {
  const answer = await fetch(FILES + name);
  if (!answer.ok) throw new Error(name + ' is missing');
  return new Uint8Array(await new Response(name.endsWith('.gz') ? answer.body.pipeThrough(new DecompressionStream('gzip')) : answer.body).arrayBuffer());
}

async function load() {
  const [wasm, vad, again, lid, english, indian] = await Promise.all(
    ['tinyasr-relaxed.wasm', 'silero_vad.onnx.gz', 'tinypar.tpar.gz', 'tinylid.bin.gz', 'en-ru-uk.tzf.gz', 'hi-mr-ur.tzf.gz'].map(file));
  x = (await WebAssembly.instantiate(wasm, {env: {now: () => performance.now() / 1000}})).instance.exports;
  for (const [name, data] of [['en', english], ['hi', indian]]) {
    models[name] = lend(data, (a, n) => lend(vad, (v, k) => orError((e, size) => x.tinyasr_load(a, n, v, k, e, size))));
    lend(again, (a, n) => orError((e, size) => x.tinyasr_set_para(models[name], a, n, e, size) || 1));
  }
  listener = lend(lid, (a, n) => x.tinylid_load(a, n));
  names = Array.from({length: x.tinylid_num_languages(listener)}, (_, i) => text(x.tinylid_language(listener, i)));
}

function spoken(pcm) {
  const all = lend(new Uint8Array(names.length * 4), out => {
    sound(pcm, (at, n) => x.tinylid_predict(listener, at, n, RATE, 0, out));
    return new Float32Array(x.memory.buffer, out, names.length).slice();
  });
  const few = ['en', 'hi', 'mr'].map(name => [all[names.indexOf(name)], name]);
  const sum = few.reduce((total, [p]) => total + p, 0);
  const [best, name] = few.sort((a, b) => b[0] - a[0])[0];
  return [name, best / sum];
}

const line = words => words.map(w => (w.join ? '' : ' ') + w.text).join('').trim();
function end() {
  if (piece && piece.session) x.tinyasr_session_free(piece.session);
  if (piece) piece.session = 0;
}
function start(name) {
  end();
  Object.assign(piece, {language: name, words: [], open: [], tail: [], heard: 0,
    session: lend(encoder.encode(name + '\0'), at => orError((e, n) => x.tinyasr_session_new(models[name === 'en' ? 'en' : 'hi'], at, x.tinyasr_clock(), 1, 0, e, n)))});
}
function listen() {
  const all = piece.pcm.subarray(0, piece.n);
  while (piece.heard < all.length) {
    const part = all.subarray(piece.heard, piece.heard + STEP);
    piece.heard += part.length;
    for (const e of JSON.parse(text(sound(part, (at, n) => x.tinyasr_session_push(piece.session, at, n))))) {
      if (e.type === 'commit') piece.words.push(...e.words);
      else if (e.type === 'replace') Object.assign(piece, {words: e.words.slice(), open: [], tail: []});
      else if (e.type === 'partial') Object.assign(piece, {open: e.open || [], tail: e.tail || []});
    }
  }
}
function hear(d) {
  if (!piece || piece.id !== d.id) {
    end();
    piece = {id: d.id, pcm: new Float32Array(RATE * 32), n: 0, step: 0};
    start(d.language || language);
  }
  const raw = atob(d.sound), ints = new Int16Array(Uint8Array.from(raw, c => c.charCodeAt(0)).buffer);
  if (piece.n + ints.length > piece.pcm.length) {
    const more = new Float32Array(2 * (piece.n + ints.length));
    more.set(piece.pcm.subarray(0, piece.n));
    piece.pcm = more;
  }
  for (let i = 0; i < ints.length; i++) piece.pcm[piece.n + i] = ints[i] / 32768;
  piece.n += ints.length;
  let due = -1;
  while (piece.step < SURE.length && piece.n >= SURE[piece.step][0] * RATE) due = piece.step++;
  if (due >= 0 && !d.language) {
    let [name, sure] = spoken(piece.pcm.subarray(0, Math.min(piece.n, 30 * RATE)));
    if (name === 'hi' && d.marathi) name = 'mr';  // somebody who speaks Marathi: Hindi comes out just as well this way
    if (sure >= SURE[due][1]) {
      language = name;
      if (name !== piece.language) start(name);  // hears it again from the beginning
    }
  }
  listen();
  return {id: d.id, final: line(piece.words), open: line(piece.open), language: piece.language};
}

view.addEventListener('message', e => {
  const began = performance.now();
  try {
    view.postMessage({...hear(e.data), ms: performance.now() - began});
  } catch (problem) {
    view.postMessage({problem: String(problem)});
  }
});
load().then(() => view.postMessage('ready'), problem => view.postMessage({problem: String(problem)}));
