#!/usr/bin/env node
// Regression test for assets/js/sh.js dates() runtime sorting and filters on hub pages.
// Runs in Node with a minimal DOM stub (no browser or external packages required).
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');
const shCode = fs.readFileSync(path.join(__dirname, '..', 'assets', 'js', 'sh.js'), 'utf8');

let bad = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) bad++; };

function makeEl(tag, attrs, parent) {
  const classes = new Set((attrs && attrs.class ? attrs.class.split(/\s+/) : []).filter(Boolean));
  const map = Object.assign({}, attrs || {});
  delete map.class;
  const listeners = {};
  const el = {
    tagName: tag.toUpperCase(),
    id: map.id || '',
    hidden: !!map.hidden,
    children: [],
    parentNode: parent || null,
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      contains: c => classes.has(c),
    },
    getAttribute: k => (k in map ? String(map[k]) : null),
    setAttribute: (k, v) => { map[k] = String(v); if (k === 'id') el.id = String(v); },
    hasAttribute: k => k in map,
    appendChild(child) {
      if (child.parentNode) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx >= 0) child.parentNode.children.splice(idx, 1);
      }
      child.parentNode = el;
      el.children.push(child);
      return child;
    },
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    click() { (listeners.click || []).forEach(fn => fn()); },
    querySelectorAll(sel) {
      const out = [];
      (function walk(node) {
        for (const ch of node.children) {
          if (matches(ch, sel)) out.push(ch);
          walk(ch);
        }
      })(el);
      return out;
    },
    querySelector(sel) { return el.querySelectorAll(sel)[0] || null; },
  };
  if (parent) parent.appendChild(el);
  return el;
}

function matches(el, sel) {
  if (sel === 'button') return el.tagName === 'BUTTON';
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  const m = sel.match(/^\[([a-z0-9-]+)(?:="([^"]*)")?\]$/i);
  if (m) return el.hasAttribute(m[1]) && (m[2] === undefined || el.getAttribute(m[1]) === m[2]);
  return false;
}

function makeDoc(readyState) {
  const root = makeEl('body', {}, null);
  const listeners = {};
  const doc = {
    readyState: readyState || 'complete',
    body: root,
    addEventListener(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    dispatch(ev) { (listeners[ev] || []).forEach(fn => fn()); },
    querySelectorAll: sel => root.querySelectorAll(sel),
    querySelector: sel => root.querySelector(sel),
    getElementById(id) {
      let found = null;
      (function walk(node) {
        for (const ch of node.children) {
          if (ch.id === id) { found = ch; return; }
          walk(ch);
          if (found) return;
        }
      })(root);
      return found;
    },
  };
  return doc;
}

function addRow(list, title, date) {
  const li = makeEl('li', { 'data-title': title }, list);
  const a = makeEl('a', { class: 'sh-row sh-reveal', 'data-date': date }, li);
  if (date) makeEl('span', { class: 'sh-chip' }, a);
  return { li, a };
}

function runSH(doc, nowIso) {
  const RealDate = Date;
  function FakeDate(arg) {
    if (!(this instanceof FakeDate)) return new FakeDate(arg);
    return arguments.length === 0 ? new RealDate(nowIso) : new RealDate(arg);
  }
  FakeDate.prototype = RealDate.prototype;
  const ctx = {
    document: doc,
    window: { addEventListener() {} },
    location: { hash: '' },
    Date: FakeDate,
    Array, Object, String, RegExp, Math, JSON,
  };
  vm.createContext(ctx);
  vm.runInContext(shCode, ctx);
  return ctx;
}

// 1. Subject hub: past-dated rows move below upcoming and undated rows, preserving relative order in each group
{
  const doc = makeDoc('complete');
  const bar = makeEl('div', { class: 'sh-seg', 'data-sh-filter': 'list' }, doc.body);
  const btnAll = makeEl('button', { 'data-f': 'all', 'aria-selected': 'true' }, bar);
  const btnSoon = makeEl('button', { 'data-f': 'soon', 'aria-selected': 'false' }, bar);
  const btnPast = makeEl('button', { 'data-f': 'past', 'aria-selected': 'false' }, bar);
  const btnNone = makeEl('button', { 'data-f': 'none', 'aria-selected': 'false' }, bar);

  const sec = makeEl('section', {}, doc.body);
  const list = makeEl('ul', { class: 'sh-list', id: 'list' }, sec);
  const empty = makeEl('p', { class: 'sh-empty', hidden: true }, sec);

  // Build-time order: dated rows (past then upcoming) ahead of undated rows
  addRow(list, 'Ch 8', '2026-10-01');
  addRow(list, 'Ch 9', '2026-10-15');
  addRow(list, 'Ch 10', '2026-11-01');
  addRow(list, 'Ch 11', '2026-11-15');
  addRow(list, 'Ch 14', '2026-12-15'); // today -> soon
  addRow(list, 'Ch 15', '2026-12-20'); // future -> soon
  addRow(list, 'Ch 12', '');           // undated -> none
  addRow(list, 'Ch 13', '');           // undated -> none

  runSH(doc, '2026-12-15T12:00:00');

  const titles = list.children.map(li => li.getAttribute('data-title'));
  const want = ['Ch 14', 'Ch 15', 'Ch 12', 'Ch 13', 'Ch 8', 'Ch 9', 'Ch 10', 'Ch 11'];
  ok(JSON.stringify(titles) === JSON.stringify(want), 'past rows moved after upcoming and undated rows in relative order');

  const ch14Chip = list.children[0].querySelector('.sh-chip');
  const ch8Chip = list.children[4].querySelector('.sh-chip');
  ok(ch14Chip.classList.contains('sh-chip--soon') && !ch8Chip.classList.contains('sh-chip--soon'), 'sh-chip--soon applied only to non-past dated rows');

  // Done filter shows only past rows in relative order
  btnPast.click();
  const visiblePast = list.children.filter(li => !li.querySelector('[data-when]').hidden).map(li => li.getAttribute('data-title'));
  ok(JSON.stringify(visiblePast) === JSON.stringify(['Ch 8', 'Ch 9', 'Ch 10', 'Ch 11']) && empty.hidden, 'Done filter shows only past rows');

  // Coming up filter shows only upcoming rows
  btnSoon.click();
  const visibleSoon = list.children.filter(li => !li.querySelector('[data-when]').hidden).map(li => li.getAttribute('data-title'));
  ok(JSON.stringify(visibleSoon) === JSON.stringify(['Ch 14', 'Ch 15']) && empty.hidden, 'Coming up filter shows only upcoming rows');

  // Any time filter shows only undated rows
  btnNone.click();
  const visibleNone = list.children.filter(li => !li.querySelector('[data-when]').hidden).map(li => li.getAttribute('data-title'));
  ok(JSON.stringify(visibleNone) === JSON.stringify(['Ch 12', 'Ch 13']) && empty.hidden, 'Any time filter shows only undated rows');

  // All filter restores all rows with past rows at the bottom
  btnAll.click();
  const visibleAll = list.children.filter(li => !li.querySelector('[data-when]').hidden).map(li => li.getAttribute('data-title'));
  ok(JSON.stringify(visibleAll) === JSON.stringify(want) && empty.hidden, 'All filter shows all rows with past rows last');
}

// 2. sh-hide-past behavior on Home / Grade hubs
{
  const doc = makeDoc('complete');
  const sec1 = makeEl('div', {}, doc.body);
  const soonWithUpcoming = makeEl('ul', { class: 'sh-list sh-hide-past', id: 'soon1' }, sec1);
  const empty1 = makeEl('p', { class: 'sh-empty', 'data-sh-empty': '', hidden: true }, sec1);
  addRow(soonWithUpcoming, 'Old', '2026-10-01');
  addRow(soonWithUpcoming, 'Next', '2026-12-20');

  const sec2 = makeEl('div', {}, doc.body);
  const soonAllPast = makeEl('ul', { class: 'sh-list sh-hide-past', id: 'soon2' }, sec2);
  const empty2 = makeEl('p', { class: 'sh-empty', 'data-sh-empty': '', hidden: true }, sec2);
  addRow(soonAllPast, 'Old 1', '2026-10-01');
  addRow(soonAllPast, 'Old 2', '2026-11-01');

  runSH(doc, '2026-12-15T12:00:00');

  ok(empty1.hidden === true, 'sh-hide-past keeps empty message hidden when upcoming rows exist');
  ok(empty2.hidden === false, 'sh-hide-past shows empty message when all rows are past');
}

// 3. Deferred DOMContentLoaded (e.g. script parsed while document.readyState === 'loading')
{
  const doc = makeDoc('loading');
  const list = makeEl('ul', { class: 'sh-list', id: 'list' }, doc.body);
  addRow(list, 'Past', '2026-10-01');
  addRow(list, 'Undated', '');

  runSH(doc, '2026-12-15T12:00:00');
  ok(list.children[0].getAttribute('data-title') === 'Past', 'does not sort before DOMContentLoaded when readyState is loading');

  doc.readyState = 'interactive';
  doc.dispatch('DOMContentLoaded');
  ok(list.children[0].getAttribute('data-title') === 'Undated' && list.children[1].getAttribute('data-title') === 'Past', 'sorts after DOMContentLoaded fires');
}

// 4. CSS: .sh-row[hidden]{display:none} overrides .sh-row{display:flex} so filtered-out rows actually hide
{
  const css = fs.readFileSync(path.join(__dirname, '..', 'assets', 'css', 'sh.css'), 'utf8');
  const flexIdx = css.search(/\.sh-row\s*\{[^}]*display\s*:\s*flex/);
  const hiddenIdx = css.search(/\.sh-row\[hidden\]\s*\{[^}]*display\s*:\s*none/);
  ok(flexIdx >= 0 && hiddenIdx > flexIdx, 'sh.css sets .sh-row[hidden]{display:none} after .sh-row{display:flex}');
}

console.log('sh dates test: ' + bad + ' failed');
process.exitCode = bad ? 1 : 0;
